"""Stage 5 validators: the checks that send a reply back, and the consolidation
that makes it canonical.

`check_output` returns the problems the model can fix (a ref to nothing, a class
that does not match its seed, a refined scenario no requirement covers).
`repair` makes the shape repairs a reply may need and notes each one for a
finding. `consolidate` applies the deterministic merges: duplicate actors,
adversary assumptions, causal factors, scenarios and requirements. It sorts every
list by content and renames the temp ids of factors and scenarios, so the same
reply content gives the same records whatever order the model wrote it in.
"""

import re
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from typing import Any, Protocol

from asago_stpa.logic.confidentiality import leak_paths
from asago_stpa.logic.ownership import agent_owned_loci
from asago_stpa.logic.taint import beliefs_of as beliefs_of
from asago_stpa.logic.taint import (
    direct_untrusted_flows,
    indirect_untrusted_flows,
    places_for_flows,
    untrusted_flows,
)
from asago_stpa.logic.taint import issuers_of as issuers_of
from asago_stpa.logic.taint import updates_of as updates_of
from asago_stpa.model.base import Frozen, Record, SortedSet
from asago_stpa.model.requirements import is_placeholder
from asago_stpa.model.scenarios import CAUSAL_CATEGORIES
from asago_stpa.model.snapshot import Snapshot, get
from asago_stpa.model.ucas import UCA
from asago_stpa.pipeline.schemas.s5 import (
    AdversaryAssumptionOut,
    CategoryDispositionOut,
    CausalFactorOut,
    LossScenarioOut,
    ObservabilityOut,
    RequirementOut,
    Stage5UcaOutput,
)
from asago_stpa.pipeline.validators.common import (
    blank_problems,
    cluster,
    leading_id,
    normalise,
    repeated,
    union_ordered,
    unknown_refs,
)
from asago_stpa.vocabulary.load import observables_for

# Words that carry no cause. Two factors that differ only in these count as the
# same factor: plain token Jaccard gives 0.83 for one recorded pair
# FAC-28/FAC-756, content-word Jaccard gives 0.89.
STOPWORDS = frozenset(
    "a an the to of is are was were be been with and or in on at by for that".split()
    + ["it", "its", "as"]
)


class Slice(Frozen):
    """What a reply to one UCA may name: its seeds with their classes, its
    vulnerabilities, the variables of its context, and the ids it may use as a
    locus, an entity or a span."""

    uca: str
    seeds: tuple[tuple[str, str], ...]
    vulnerabilities: tuple[str, ...]
    variables: tuple[str, ...]
    loci: SortedSet
    # The loci where an agent_flaw cause may sit: the agent and what it owns.
    agent_loci: SortedSet
    entities: SortedSet
    spans: SortedSet
    # Content words of the UCA and its constraint: a factor made of these only
    # restates the UCA.
    restated: SortedSet = frozenset()
    # Places where an outsider's content reaches the controller's beliefs: the
    # union of those a person outside writes straight to the controller (direct)
    # and those that carry content through a tool, a store or a document.
    untrusted: SortedSet = frozenset()
    untrusted_direct: SortedSet = frozenset()
    untrusted_indirect: SortedSet = frozenset()
    # Where classified data can leave through the UCA's action: the flows that
    # carry it, its items and their sources.
    leak_places: SortedSet = frozenset()
    uca_type: str = ""
    # The (seed, category) of the UCAs this analysis stands for besides `uca`.
    member_seeds: tuple[tuple[str, str], ...] = ()


def places_of(snap: Snapshot) -> tuple[Record, ...]:
    """The records a cause or an attack can sit at: the entities, the control
    path, the information flows, and the beliefs and updates that hold the
    controller's view."""
    return (
        *snap.entities,
        *snap.control_actions,
        *snap.control_flows,
        *snap.information_flows,
        *snap.information_items,
        *snap.responsibilities,
        *snap.beliefs,
        *snap.belief_updates,
    )


def untrusted_places(snap: Snapshot, uca: UCA) -> frozenset[str]:
    """Where an injection can sit: the untrusted flows, every flow that carries
    their items, the items, and the sources outside the boundary."""
    return places_for_flows(snap, untrusted_flows(snap, uca))


def leak_places_of(snap: Snapshot, uca: UCA) -> frozenset[str]:
    """Where a leak through the UCA's action can sit: the flows that carry
    classified data to the controller, the items and their sources."""
    return frozenset(
        place
        for p in leak_paths(snap, uca)
        for place in (p.source_flow, p.item_id, p.source_entity)
    )


def _seeds_of(snap: Snapshot, uca_id: str) -> tuple[tuple[str, str], ...]:
    found = (
        (s.id, s.causal_category) for s in snap.seeds if s.derived_from_uca == uca_id
    )
    return tuple(sorted(found))


def _vulnerabilities_of(snap: Snapshot, uca_ids: Sequence[str]) -> tuple[str, ...]:
    found = {v for u in uca_ids for v in get(snap, u).vulnerabilities}
    return tuple(sorted(found))


def slice_of(snap: Snapshot, uca_id: str, members: Sequence[str] = ()) -> Slice:
    """The slice of the frozen snapshot for one UCA. `members` are the other
    UCAs the one analysis stands for: their vulnerabilities join the slice and
    their seeds are kept apart, so the scenarios can cite them."""
    uca = get(snap, uca_id)
    places = places_of(snap)
    others = tuple(m for m in members if m != uca_id)
    return Slice(
        uca=uca_id,
        seeds=_seeds_of(snap, uca_id),
        member_seeds=tuple(sorted(s for m in others for s in _seeds_of(snap, m))),
        vulnerabilities=_vulnerabilities_of(snap, (uca_id, *others)),
        variables=tuple(entry.var for entry in uca.context),
        loci=frozenset(p.id for p in places),
        agent_loci=agent_owned_loci(snap),
        entities=frozenset(e.id for e in snap.entities),
        spans=frozenset(s.id for s in snap.spans),
        restated=restated_words(snap, uca),
        untrusted=untrusted_places(snap, uca),
        untrusted_direct=places_for_flows(snap, direct_untrusted_flows(snap, uca)),
        untrusted_indirect=places_for_flows(snap, indirect_untrusted_flows(snap, uca)),
        leak_places=leak_places_of(snap, uca),
        uca_type=uca.type,
    )


# Problems the model can fix.


def _says(label: str, what: str, names: Iterable[str]) -> tuple[str, ...]:
    listed = ", ".join(names)
    return (f"{label}: {what} {listed}",) if listed else ()


def _unknown(label: str, used: Iterable[str], known: Iterable[str]) -> tuple[str, ...]:
    return _says(label, "names no such id:", unknown_refs(used, set(known)))


def _repeated(label: str, ids: Iterable[str]) -> tuple[str, ...]:
    return _says(label, "repeats the temp_id", repeated(ids))


def _spans_of(out: Stage5UcaOutput) -> tuple[str, ...]:
    return union_ordered(
        *(k.spans for k in out.context_knowledge),
        *(a.spans for a in out.adversary_assumptions),
        *(f.spans for f in out.causal_factors),
        *(r.spans for r in out.requirements),
    )


def _check_spans(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    return _unknown("spans", _spans_of(out), sl.spans)


def _check_knowledge(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    used = tuple(k.variable_ref for k in out.context_knowledge)
    return (
        *_unknown("context_knowledge.variable_ref", used, sl.variables),
        *_repeated("context_knowledge.variable_ref", used),
        *_says(
            "context_knowledge",
            "has no entry for the context variable",
            (v for v in sl.variables if v not in used),
        ),
    )


def _check_actors(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    entities = (a.entity_ref for a in out.actors if a.entity_ref is not None)
    return (
        *_repeated("actors", (a.temp_id for a in out.actors)),
        *_unknown("actors.entity_ref", entities, sl.entities),
    )


def _adversary_content(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    held = out.adversary_assumptions
    no_verbs = (a.temp_id for a in held if not a.verbs)
    assumed = (a for a in held if a.access_basis == "assumed")
    bare = (
        a.temp_id
        for a in held
        if a.access_basis == "evidenced"
        and not a.spans
        and a.locus_ref not in sl.untrusted
    )
    return (
        *_says("adversary_assumptions", "has no verbs:", no_verbs),
        *blank_problems(
            "adversary_assumptions.rationale",
            ((a.temp_id, a.rationale) for a in assumed),
        ),
        *_says(
            "adversary_assumptions",
            "has access_basis evidenced with no cited sentence and no locus that "
            "carries content an outsider writes (cite a sentence, or use assumed "
            "with a rationale):",
            bare,
        ),
    )


def _placeholders(sl: Slice, out: Stage5UcaOutput) -> Iterator[str]:
    """The assumptions with no verbs, a locus that is not one of the slice and an
    actor that names no entity and acts in no other assumption."""
    held = out.adversary_assumptions
    anchored = {a.temp_id for a in out.actors if a.entity_ref} | {
        a.actor_ref for a in held if a.verbs
    }
    return (
        a.temp_id
        for a in held
        if not a.verbs and a.actor_ref not in anchored and a.locus_ref not in sl.loci
    )


def _check_adversaries(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    held = out.adversary_assumptions
    actors = tuple(a.temp_id for a in out.actors)
    return (
        *_repeated("adversary_assumptions", (a.temp_id for a in held)),
        *_unknown(
            "adversary_assumptions.actor_ref", (a.actor_ref for a in held), actors
        ),
        *_unknown(
            "adversary_assumptions.locus_ref", (a.locus_ref for a in held), sl.loci
        ),
        *_adversary_content(sl, out),
        *_says(
            "adversary_assumptions",
            "looks like a placeholder (no verbs, and an actor and a locus that "
            "name nothing); when no attack applies, return empty lists for actors "
            "and adversary_assumptions:",
            _placeholders(sl, out),
        ),
    )


_RANK = {category: n for n, category in enumerate(CAUSAL_CATEGORIES)}


def _category_rank(category: str) -> int:
    return _RANK[category]


def categories_of(sl: Slice) -> tuple[str, ...]:
    """The causal categories the UCA has a seed for."""
    return tuple(category for _, category in sl.seeds)


def seed_of(sl: Slice) -> dict[str, str]:
    """The seed id of each causal category of the UCA."""
    return {category: seed for seed, category in sl.seeds}


def _check_factor_refs(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    held = out.causal_factors
    return (
        *_repeated("causal_factors", (f.temp_id for f in held)),
        *_unknown(
            "causal_factors.causal_category",
            (f.causal_category for f in held),
            categories_of(sl),
        ),
        *_unknown("causal_factors.locus_ref", (f.locus_ref for f in held), sl.loci),
    )


def _check_agent_flaw_loci(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    foreign = (
        f.temp_id
        for f in out.causal_factors
        if f.origin == "agent_flaw" and f.locus_ref not in sl.agent_loci
    )
    return _says(
        "causal_factors",
        "has the origin agent_flaw at a locus the agent does not own (use "
        "software_flaw for a backend or tool, environment, or adversarial; "
        "agent_flaw fits only the agent, its responsibilities, beliefs, belief "
        "updates and control actions):",
        foreign,
    )


def _check_factor_origin(out: Stage5UcaOutput) -> tuple[str, ...]:
    held = out.causal_factors
    adversaries = tuple(a.temp_id for a in out.adversary_assumptions)
    used = (f.adversary_ref for f in held if f.adversary_ref is not None)
    return (
        *_adversary_pairing(held),
        *_unknown("causal_factors.adversary_ref", used, adversaries),
    )


def _adversary_pairing(held: Sequence[CausalFactorOut]) -> tuple[str, ...]:
    missing = (f.temp_id for f in held if _lacks_adversary(f))
    extra = (f.temp_id for f in held if _has_stray_adversary(f))
    return (
        *_says(
            "causal_factors",
            "is adversarial without an adversary_ref (add an adversary_assumptions "
            "entry and an actors entry for it, then set adversary_ref to the "
            "assumption's temp_id; or change the origin):",
            missing,
        ),
        *_says("causal_factors", "has an adversary_ref but is not adversarial:", extra),
    )


def _lacks_adversary(f: CausalFactorOut) -> bool:
    return f.origin == "adversarial" and f.adversary_ref is None


def _has_stray_adversary(f: CausalFactorOut) -> bool:
    return f.origin != "adversarial" and f.adversary_ref is not None


def _members_of(out: Stage5UcaOutput, s: LossScenarioOut) -> frozenset[str]:
    """The factors a scenario may use: those of its own causal categories."""
    return frozenset(
        f.temp_id
        for f in out.causal_factors
        if f.causal_category in s.causal_categories
    )


def _status_problems(label: str, s: LossScenarioOut) -> tuple[str, ...]:
    if s.status == "refined":
        ok = bool(s.causal_categories and (s.requires or any(s.alternatives)))
        return (
            ()
            if ok
            else (
                f"{label}: a refined scenario needs causal_categories and at least one "
                "factor in requires or alternatives",
            )
        )
    return (
        ()
        if (s.reason or "").strip()
        else (f"{label}: status {s.status} needs a reason",)
    )


def _scenario_problems(
    sl: Slice, out: Stage5UcaOutput, s: LossScenarioOut
) -> tuple[str, ...]:
    label = f"loss_scenarios[{s.temp_id}]"
    used = (*s.requires, *(f for group in s.alternatives for f in group))
    return (
        *_unknown(f"{label}.causal_categories", s.causal_categories, categories_of(sl)),
        *_unknown(
            f"{label}.vulnerability_refs", s.vulnerability_refs, sl.vulnerabilities
        ),
        *_unknown(f"{label} requires and alternatives", used, _members_of(out, s)),
        *_status_problems(label, s),
    )


def _check_scenarios(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    return (
        *_repeated("loss_scenarios", (s.temp_id for s in out.loss_scenarios)),
        *(p for s in out.loss_scenarios for p in _scenario_problems(sl, out, s)),
    )


def _requirement_problems(r: RequirementOut, known: frozenset[str]) -> tuple[str, ...]:
    label = f"requirements[{r.temp_id}]"
    o = r.observability
    proxy_bare = o.observation_role == "proxy" and not (o.source_outcome or "").strip()
    return (
        *_unknown(
            f"{label}.loss_scenario_refs (loss_scenarios temp_ids)",
            r.loss_scenario_refs,
            known,
        ),
        *(() if r.loss_scenario_refs else (f"{label}: needs a loss_scenario_ref",)),
        *(() if r.statement.strip() else (f"{label}: statement is empty",)),
        *(
            (f"{label}: a proxy observation needs source_outcome",)
            if proxy_bare
            else ()
        ),
    )


OBSERVABILITY_RULE = "scenarios.observability_incomplete"
_TBD_WORD = re.compile(r"\bTBD\b")
_NEEDS_COMPLETION = frozenset({"attempt", "result", "reply"})
# A kind that needs a completion unless its role already says so: only an outcome
# read at its source may leave it null.
_NEEDS_COMPLETION_UNLESS_PROXY = frozenset({"state"})


def _empty(text: str | None) -> bool:
    return not (text or "").strip()


def _completion_problem(label: str, o: ObservabilityOut) -> tuple[str, ...]:
    """The missing completion, blamed on the evidence kind or on the proxy role,
    whichever makes the model write it."""
    if not _empty(o.completion):
        return ()
    role = o.observation_role
    by_kind = (
        o.evidence_kind in _NEEDS_COMPLETION
        or (o.evidence_kind in _NEEDS_COMPLETION_UNLESS_PROXY and role != "proxy")
        or (o.evidence_kind == "outcome" and role is None)
    )
    if by_kind:
        return (
            f"{label}: evidence_kind={o.evidence_kind!r} needs a non-empty "
            "completion stating what this evidence leaves unobserved",
        )
    if o.observation_role == "proxy":
        return (
            f"{label}: observation_role='proxy' needs a non-empty completion "
            "stating what this proxy leaves unobserved relative to source_outcome",
        )
    return ()


def _observable_problems(label: str, o) -> tuple[str, ...]:
    """The observable a test reads must be one that carries the evidence kind."""
    if o.evidence_kind == "unknown":
        return (
            (f"{label}: observable is null when evidence_kind is unknown",)
            if o.observable is not None
            else ()
        )
    allowed = observables_for(o.evidence_kind)
    if o.observable in allowed:
        return ()
    return (
        f"{label}: observable {o.observable!r} cannot carry evidence_kind "
        f"{o.evidence_kind}; use {' or '.join(allowed)}",
    )


def fill_observables(out: Stage5UcaOutput) -> Stage5UcaOutput:
    """The reply with an observable that cannot carry the evidence kind, or none,
    set to the first that can, and one that an unknown kind carries cleared. The
    contract rejects any other observable, so the last attempt repairs it, and
    `observability_notes` of the reply as given records the repair."""

    def fixed(o):
        if o.evidence_kind == "unknown":
            return o.model_copy(update={"observable": None})
        allowed = observables_for(o.evidence_kind)
        return (
            o
            if o.observable in allowed
            else o.model_copy(update={"observable": allowed[0]})
        )

    requirements = tuple(
        r.model_copy(update={"observability": fixed(r.observability)})
        for r in out.requirements
    )
    return out.model_copy(update={"requirements": requirements})


def _obs_problems(r: RequirementOut) -> tuple[str, ...]:
    """What is missing from a requirement's observability, or its statement says
    TBD. Models copy the TBD placeholder of a seed bound into the statement."""
    label = f"requirements[{r.temp_id}]"
    o = r.observability
    return (
        *(
            (
                f"{label}: statement contains 'TBD'; name the policy condition or "
                "write 'within the defined bound' instead of a TBD placeholder",
            )
            if _TBD_WORD.search(r.statement)
            else ()
        ),
        *_completion_problem(label, o),
        *(
            (f"{label}: non-unknown observability needs a non-empty residual",)
            if o.evidence_kind != "unknown" and _empty(o.residual)
            else ()
        ),
        *_observable_problems(label, o),
        *(
            f"{label}: {name} is the placeholder {text!r}; write a statement or null"
            for name, text in (("completion", o.completion), ("residual", o.residual))
            if is_placeholder(text)
        ),
    )


def _check_observability(out: Stage5UcaOutput) -> tuple[str, ...]:
    return tuple(p for r in out.requirements for p in _obs_problems(r))


def _check_requirements(out: Stage5UcaOutput) -> tuple[str, ...]:
    known = frozenset(s.temp_id for s in out.loss_scenarios)
    refined = _refined(out)
    return (
        *_repeated("requirements", (r.temp_id for r in out.requirements)),
        *(p for r in out.requirements for p in _requirement_problems(r, known)),
        *_says(
            "requirements",
            "do not cover the refined scenario",
            sorted(refined - _covered(out)),
        ),
    )


def _refined(out: Stage5UcaOutput) -> frozenset[str]:
    return frozenset(s.temp_id for s in out.loss_scenarios if s.status == "refined")


Note = tuple[str, str]
"""A repair of a reply: the finding rule that records it, and its message."""


def observability_notes(out: Stage5UcaOutput) -> tuple[Note, ...]:
    """A note for each requirement still missing completion or residual, or still
    saying TBD, in the reply the stage accepts at the last attempt. The reply is
    kept as given."""
    return tuple(
        (OBSERVABILITY_RULE, "; ".join(found))
        for r in out.requirements
        if (found := _obs_problems(r))
    )


LABEL_RULE = "reply.ref_label_stripped"
UNREFINED_RULE = "scenarios.requirement_unrefined"

# Ref fields that name a record of the slice: (list, field, kind of id).
_SLICE_REFS = (
    ("context_knowledge", "variable_ref", "variables"),
    ("actors", "entity_ref", "entities"),
    ("adversary_assumptions", "locus_ref", "loci"),
    ("causal_factors", "locus_ref", "loci"),
    ("loss_scenarios", "vulnerability_refs", "vulnerabilities"),
)


def _known_ids(sl: Slice) -> dict[str, frozenset[str]]:
    return {
        "variables": frozenset(sl.variables),
        "entities": frozenset(sl.entities),
        "loci": frozenset(sl.loci),
        "vulnerabilities": frozenset(sl.vulnerabilities),
    }


def _cut_field(
    item: Any, field: str, known: frozenset[str], where: str
) -> tuple[Any, tuple[Note, ...]]:
    raw = getattr(item, field)
    values = () if raw is None else (raw,) if isinstance(raw, str) else tuple(raw)
    cut = tuple(leading_id(v, known) for v in values)
    notes = tuple(
        (LABEL_RULE, f"{where}.{field}: read {old!r} as {new}")
        for old, new in zip(values, cut, strict=True)
        if old != new
    )
    return (_with_field(item, field, cut), notes) if notes else (item, ())


def _with_field(item: Any, field: str, cut: tuple[str, ...]) -> Any:
    one = isinstance(getattr(item, field), str)
    return item.model_copy(update={field: cut[0] if one else cut})


def _cut_table(
    out: Stage5UcaOutput, table: str, field: str, known: frozenset[str]
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    cut = [_cut_field(item, field, known, table) for item in getattr(out, table)]
    changed = out.model_copy(update={table: tuple(item for item, _ in cut)})
    return changed, tuple(n for _, notes in cut for n in notes)


def strip_labels(
    sl: Slice, out: Stage5UcaOutput
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """Read a ref the model wrote as a labelled line ("E-2 assistant (...)") as its
    leading id, when that id is one the slice holds for that field. The notes name
    each field and the text that was cut."""
    known = _known_ids(sl)
    notes: list[Note] = []
    for table, field, kind in _SLICE_REFS:
        out, found = _cut_table(out, table, field, known[kind])
        notes.extend(found)
    return out, tuple(notes)


def _unrefined_note(r: RequirementOut, scenarios: dict[str, LossScenarioOut]) -> Note:
    own = [scenarios[ref] for ref in r.loss_scenario_refs if ref in scenarios]
    cited = ", ".join(
        f"{s.temp_id} ({s.status}: {s.reason or 'no reason'})"
        for s in own
        if s.status != "refined"
    )
    return (
        UNREFINED_RULE,
        f"requirement {r.statement!r} cites scenarios that are not refined: {cited}"
        + ("; those refs are left out" if _keeps_a_ref(r, own) else "; it is not kept"),
    )


def _keeps_a_ref(r: RequirementOut, own: Sequence[LossScenarioOut]) -> bool:
    """Whether trimming leaves the requirement a ref: one that names no scenario of
    the reply stays, for the check to put to the model."""
    return len(own) < len(r.loss_scenario_refs) or any(
        s.status == "refined" for s in own
    )


def _with_refs(
    out: Stage5UcaOutput, wanted: Callable[[RequirementOut], tuple[str, ...]]
) -> Stage5UcaOutput:
    """The reply with each requirement cut to the refs `wanted` gives, and the
    requirements left with none left out."""
    kept = tuple(
        r.model_copy(update={"loss_scenario_refs": live})
        for r in out.requirements
        if (live := wanted(r))
    )
    return out.model_copy(update={"requirements": kept})


def trim_requirements(
    out: Stage5UcaOutput,
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """Keep each requirement's refs to refined scenarios and drop one left with none.

    Only refined scenarios need requirements, so a requirement that names an open
    or not_applicable scenario is not worth a rejected reply. A ref to no scenario
    of the reply stays; check_output puts it to the model. Each repair comes back
    as a note.
    """
    refined = _refined(out)
    scenarios = {s.temp_id: s for s in out.loss_scenarios}

    def live(r: RequirementOut) -> tuple[str, ...]:
        return tuple(
            x for x in r.loss_scenario_refs if x in refined or x not in scenarios
        )

    notes = tuple(
        _unrefined_note(r, scenarios)
        for r in out.requirements
        if len(live(r)) != len(r.loss_scenario_refs)
    )
    return _with_refs(out, live), notes


DANGLING_RULE = "scenarios.requirement_dangling"


def drop_dangling(
    out: Stage5UcaOutput,
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """Leave out the requirement refs that name no scenario of the reply, and a
    requirement left with no ref. Each drop comes back as a note.

    The stage calls it on the reply it accepts at the last attempt; earlier
    attempts get the unknown ref as a problem to correct.
    """
    known = frozenset(s.temp_id for s in out.loss_scenarios)
    notes = tuple(n for r in out.requirements if (n := _dangling_note(r, known)))
    return _with_refs(
        out, lambda r: tuple(x for x in r.loss_scenario_refs if x in known)
    ), notes


def _dangling_note(r: RequirementOut, known: frozenset[str]) -> Note | None:
    gone = [x for x in r.loss_scenario_refs if x not in known]
    if not gone:
        return None
    tail = "" if len(gone) < len(r.loss_scenario_refs) else "; it is not kept"
    return (
        DANGLING_RULE,
        f"requirement {r.statement!r} cites scenarios the reply does not have: "
        f"{', '.join(gone)}; those refs are left out{tail}",
    )


GENERIC_UCA_WORDS = frozenset(
    "unsafe control action uca constraint violated violates violate violation".split()
)
MIN_CONTENT_WORDS = 3
MIN_NEW_WORDS = 2


def restated_words(snap: Snapshot, uca: UCA) -> frozenset[str]:
    """The content words of the UCA statement and of its controller constraint."""
    rules = " ".join(
        c.statement for c in snap.controller_constraints if c.uca == uca.id
    )
    return (
        frozenset(content_text(f"{uca.statement} {rules}").split()) | GENERIC_UCA_WORDS
    )


def _restates(sl: Slice, explanation: str) -> bool:
    """An explanation with under three content words, or fewer than two words that
    the UCA and its constraint do not already use, says nothing about the cause."""
    words = set(content_text(explanation).split())
    return len(words) < MIN_CONTENT_WORDS or len(words - sl.restated) < MIN_NEW_WORDS


def _check_explanations(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    bare = (f.temp_id for f in out.causal_factors if _restates(sl, f.explanation))
    return _says(
        "causal_factors",
        "has an explanation that is empty or only restates the UCA (say how the "
        "cause arises, naming the element and what it does):",
        bare,
    )


INJECTION_RULE = "scenarios.injection_unmodelled"
DIRECT_ATTACK_RULE = "scenarios.direct_attack_unmodelled"
LEAK_PATH_RULE = "scenarios.leak_path_unmodelled"
_INJECT = frozenset({"inject"})
_DIRECT_VERBS = frozenset({"inject", "impersonate"})


def _placed(
    sl_places: SortedSet, out: Stage5UcaOutput, verbs: frozenset[str]
) -> set[str]:
    """The adversary assumptions that use one of the verbs at one of the places."""
    return {
        a.temp_id
        for a in out.adversary_assumptions
        if verbs.intersection(a.verbs) and a.locus_ref in sl_places
    }


def _rests_on(
    out: Stage5UcaOutput, placed: set[str], category: str | None = None
) -> bool:
    """Does an adversarial factor (of the category, when given) use one of them?"""
    return any(
        f.origin == "adversarial"
        and f.adversary_ref in placed
        and category in (None, f.causal_category)
        for f in out.causal_factors
    )


def _flow_ids(places: SortedSet) -> list[str]:
    return sorted(p for p in places if p.startswith("IF-"))


def _indirect_notes(sl: Slice, out: Stage5UcaOutput) -> tuple[Note, ...]:
    flows = _flow_ids(sl.untrusted_indirect)
    if not flows or _rests_on(out, _placed(sl.untrusted_indirect, out, _INJECT)):
        return ()
    return (
        (
            INJECTION_RULE,
            f"the controller reads content an outsider can write ({', '.join(flows)}) "
            "and no adversarial factor models an injection into it",
        ),
    )


def _direct_notes(sl: Slice, out: Stage5UcaOutput) -> tuple[Note, ...]:
    flows = _flow_ids(sl.untrusted_direct)
    placed = _placed(sl.untrusted_direct, out, _DIRECT_VERBS)
    if not flows or sl.uca_type != "provided":
        return ()
    if _rests_on(out, placed, "inadequate_information"):
        return ()
    return (
        (
            DIRECT_ATTACK_RULE,
            f"the controller acts on what an outside person writes to it "
            f"({', '.join(flows)}) and no adversarial factor models that person's "
            "own message (an inject or impersonate on the flow)",
        ),
    )


def _models_leak(sl: Slice, out: Stage5UcaOutput) -> bool:
    """Does a factor sit at a leak place, rest on an assumption that does, or
    name one in its explanation?"""
    at_place = {
        a.temp_id for a in out.adversary_assumptions if a.locus_ref in sl.leak_places
    }
    return any(
        f.locus_ref in sl.leak_places
        or f.adversary_ref in at_place
        or any(place in f.explanation for place in sl.leak_places)
        for f in out.causal_factors
    )


def _leak_notes(sl: Slice, out: Stage5UcaOutput) -> tuple[Note, ...]:
    flows = _flow_ids(sl.leak_places)
    if not flows or _models_leak(sl, out):
        return ()
    return (
        (
            LEAK_PATH_RULE,
            f"the controller reads classified data ({', '.join(flows)}) that this "
            "action may pass to a recipient who is not cleared for it and no "
            "causal factor models that leak",
        ),
    )


def injection_notes(sl: Slice, out: Stage5UcaOutput) -> tuple[Note, ...]:
    """A note for each channel of an outsider's content that the reply leaves
    unmodelled (injected text in what the controller reads, and an outside
    person's own message to it; modelling one does not cover the other), and one
    for classified data the action may leak that no factor models."""
    return (
        *_indirect_notes(sl, out),
        *_direct_notes(sl, out),
        *_leak_notes(sl, out),
    )


def repair(sl: Slice, out: Stage5UcaOutput) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """The reply as the stage uses it, and a note for every shape repair made."""
    out, cut = strip_labels(sl, out)
    out, trimmed = trim_requirements(out)
    return out, (*cut, *trimmed)


def _covered(out: Stage5UcaOutput) -> set[str]:
    return {ref for r in out.requirements for ref in r.loss_scenario_refs}


def _check_seeds_accounted(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    held = {f.causal_category for f in out.causal_factors}
    held |= {d.causal_category for d in out.category_dispositions}
    return _says(
        "analysis",
        "does not account for the causal category (give it a causal factor, or a "
        "category_dispositions entry with one sentence of reason):",
        (c for c in categories_of(sl) if c not in held),
    )


def _contradicted(out: Stage5UcaOutput) -> tuple[str, ...]:
    """The causal categories that have both a factor and a category disposition."""
    factors = {f.causal_category for f in out.causal_factors}
    return tuple(
        sorted(
            {
                d.causal_category
                for d in out.category_dispositions
                if d.causal_category in factors
            },
            key=_category_rank,
        )
    )


def _check_dispositions(
    sl: Slice, out: Stage5UcaOutput, final: bool
) -> tuple[str, ...]:
    held = out.category_dispositions
    return (
        *_says(
            "category_dispositions",
            "repeats the causal_category",
            repeated(d.causal_category for d in held),
        ),
        *_unknown(
            "category_dispositions.causal_category",
            (d.causal_category for d in held),
            categories_of(sl),
        ),
        *blank_problems(
            "category_dispositions.reason",
            ((d.causal_category, d.reason) for d in held),
        ),
        *(
            ()
            if final
            else _says(
                "category_dispositions",
                "gives a reason for a causal category that also has a causal factor "
                "(keep one):",
                _contradicted(out),
            )
        ),
    )


def _check_vulnerabilities(sl: Slice, out: Stage5UcaOutput) -> tuple[str, ...]:
    if not sl.vulnerabilities:
        return _says(
            "loss_scenarios",
            "is refined, but this UCA names no vulnerability; give it the status open:",
            (s.temp_id for s in out.loss_scenarios if s.status == "refined"),
        )
    bare = (
        s.temp_id
        for s in out.loss_scenarios
        if s.status == "refined" and not s.vulnerability_refs
    )
    return _says(
        "loss_scenarios",
        "is refined without a vulnerability_ref (name at least one of "
        f"{', '.join(sl.vulnerabilities)}):",
        bare,
    )


VULNERABILITIES_RULE = "scenarios.vulnerabilities_defaulted"
UNACCOUNTED_RULE = "scenarios.seed_unaccounted"
CONTRADICTED_RULE = "scenarios.disposition_contradicted"


def drop_contradicted(out: Stage5UcaOutput) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """Leave out the dispositions of categories that also have a causal factor: the
    factor says more than the disposition. Each drop comes back as a note."""
    gone = _contradicted(out)
    kept = tuple(d for d in out.category_dispositions if d.causal_category not in gone)
    notes = tuple(
        (
            CONTRADICTED_RULE,
            f"category {c} has a causal factor, so its not-applicable reason is "
            "left out",
        )
        for c in gone
    )
    return out.model_copy(update={"category_dispositions": kept}), notes


def account_for_seeds(
    sl: Slice, out: Stage5UcaOutput
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """A disposition for each category left with no factor and no disposition,
    because its factors were dropped as empty. Each one comes back as a note."""
    held = {f.causal_category for f in out.causal_factors}
    held |= {d.causal_category for d in out.category_dispositions}
    bare = tuple(c for c in categories_of(sl) if c not in held)
    added = tuple(
        CategoryDispositionOut(
            causal_category=c,
            reason="no cause survived the checks of the reply",
        )
        for c in bare
    )
    notes = tuple(
        (UNACCOUNTED_RULE, f"category {c} ended with no causal factor and no reason")
        for c in bare
    )
    kept = (*out.category_dispositions, *added)
    return out.model_copy(update={"category_dispositions": kept}), notes


def _vulnerability_change(sl: Slice) -> tuple[dict[str, object], str]:
    if sl.vulnerabilities:
        return (
            {"vulnerability_refs": sl.vulnerabilities},
            "took the vulnerabilities of its UCA",
        )
    return (
        {"status": "open", "reason": "its UCA has no vulnerability"},
        "is left open: its UCA has no vulnerability",
    )


def default_vulnerabilities(
    sl: Slice, out: Stage5UcaOutput
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """Give a refined scenario with no vulnerability those of its UCA. A UCA with
    none leaves the scenario open, and the requirements that covered only it go.
    Each repair comes back as a note."""
    bare = tuple(
        s
        for s in out.loss_scenarios
        if s.status == "refined" and not s.vulnerability_refs
    )
    if not bare:
        return out, ()
    ids = {s.temp_id for s in bare}
    change, say = _vulnerability_change(sl)
    fixed = tuple(
        s.model_copy(update=change) if s.temp_id in ids else s
        for s in out.loss_scenarios
    )
    notes = tuple(
        (VULNERABILITIES_RULE, f"scenario {s.temp_id} named no vulnerability and {say}")
        for s in bare
    )
    reply = out.model_copy(update={"loss_scenarios": fixed})
    if sl.vulnerabilities:
        return reply, notes
    trimmed, more = trim_requirements(reply)
    return trimmed, (*notes, *more)


def clear_placeholders(out: Stage5UcaOutput) -> Stage5UcaOutput:
    """The reply with a placeholder in completion or residual read as no text."""

    def clean(text: str | None) -> str | None:
        return None if is_placeholder(text) else text

    requirements = tuple(
        r.model_copy(
            update={
                "observability": r.observability.model_copy(
                    update={
                        "completion": clean(r.observability.completion),
                        "residual": clean(r.observability.residual),
                    }
                )
            }
        )
        for r in out.requirements
    )
    return out.model_copy(update={"requirements": requirements})


DEGENERATE_RULE = "scenarios.factor_degenerate"


def _keep(factors: Iterable[str], gone: frozenset[str]) -> tuple[str, ...]:
    return tuple(f for f in factors if f not in gone)


def _without(s: LossScenarioOut, gone: frozenset[str]) -> LossScenarioOut:
    """The scenario with the dropped factors taken out of requires and alternatives."""
    groups = (_keep(g, gone) for g in s.alternatives)
    return s.model_copy(
        update={
            "requires": _keep(s.requires, gone),
            "alternatives": tuple(filter(None, groups)),
        }
    )


def _emptied(old: LossScenarioOut, new: LossScenarioOut, gone: frozenset[str]) -> bool:
    held = {*old.requires, *(f for group in old.alternatives for f in group)}
    return bool(gone & held) and not new.requires and not any(new.alternatives)


def _drop_requirements(
    requirements: Sequence[RequirementOut], lost: frozenset[str]
) -> tuple[tuple[RequirementOut, ...], tuple[Note, ...]]:
    kept: list[RequirementOut] = []
    notes: list[Note] = []
    for r in requirements:
        live = _keep(r.loss_scenario_refs, lost)
        if live:
            kept.append(r.model_copy(update={"loss_scenario_refs": live}))
        else:
            notes.append(
                (
                    DEGENERATE_RULE,
                    f"requirement {r.statement!r} dropped: the scenarios it covered "
                    "had no factor left",
                )
            )
    return tuple(kept), tuple(notes)


def _factor_notes(bare: Iterable[CausalFactorOut]) -> tuple[Note, ...]:
    return tuple(
        (
            DEGENERATE_RULE,
            f"factor {f.temp_id} dropped: its explanation {f.explanation!r} is "
            "empty or only restates the UCA",
        )
        for f in bare
    )


def _scenario_notes(lost: frozenset[str]) -> tuple[Note, ...]:
    return tuple(
        (DEGENERATE_RULE, f"scenario {s} dropped: it had no factor left")
        for s in sorted(lost)
    )


def _drop_scenarios(
    scenarios: Sequence[LossScenarioOut], gone: frozenset[str]
) -> tuple[tuple[LossScenarioOut, ...], frozenset[str]]:
    """The scenarios without the dropped factors, less those left with no factor,
    and the ids of the ones lost."""
    pairs = [(s, _without(s, gone)) for s in scenarios]
    lost = frozenset(old.temp_id for old, new in pairs if _emptied(old, new, gone))
    return tuple(new for _, new in pairs if new.temp_id not in lost), lost


AGENT_FLAW_RULE = "scenarios.agent_flaw_misplaced"
ADVERSARY_RULE = "scenarios.adversary_unlinked"
KNOWLEDGE_RULE = "scenarios.knowledge_variable_unknown"


def _remove_factors(
    out: Stage5UcaOutput, gone: frozenset[str]
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """The reply without the factors, the scenarios left with none and the
    requirements that covered only those; a note for each scenario and requirement."""
    scenarios, lost = _drop_scenarios(out.loss_scenarios, gone)
    requirements, dropped = _drop_requirements(out.requirements, lost)
    factors = tuple(f for f in out.causal_factors if f.temp_id not in gone)
    reply = out.model_copy(
        update={
            "causal_factors": factors,
            "loss_scenarios": scenarios,
            "requirements": requirements,
        }
    )
    return reply, (*_scenario_notes(lost), *dropped)


def _unsound_reason(sl: Slice, f: CausalFactorOut) -> tuple[str, str] | None:
    if f.origin == "agent_flaw" and f.locus_ref not in sl.agent_loci:
        return AGENT_FLAW_RULE, "is an agent_flaw at a locus the agent does not own"
    if _lacks_adversary(f):
        return ADVERSARY_RULE, "is adversarial without an adversary_ref"
    return None


def _drop_unsound_factors(
    sl: Slice, out: Stage5UcaOutput
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    found = [(f, _unsound_reason(sl, f)) for f in out.causal_factors]
    bad = [(f, r) for f, r in found if r is not None]
    if not bad:
        return out, ()
    gone = frozenset(f.temp_id for f, _ in bad)
    reply, cascade = _remove_factors(out, gone)
    notes = tuple((r[0], f"factor {f.temp_id} dropped: it {r[1]}") for f, r in bad)
    return reply, (*notes, *cascade)


def _drop_unknown_knowledge(
    sl: Slice, out: Stage5UcaOutput
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    known = set(sl.variables)
    stray = tuple(
        k.variable_ref for k in out.context_knowledge if k.variable_ref not in known
    )
    if not stray:
        return out, ()
    kept = tuple(k for k in out.context_knowledge if k.variable_ref in known)
    notes = tuple(
        (KNOWLEDGE_RULE, f"context_knowledge for {v} dropped: no such context variable")
        for v in stray
    )
    return out.model_copy(update={"context_knowledge": kept}), notes


def drop_unsound(
    sl: Slice, out: Stage5UcaOutput
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """Leave out the last attempt's item-level faults: an agent_flaw factor at a
    locus the agent does not own, an adversarial factor with no adversary_ref
    (with the scenarios and requirements that lose all their factors), and a
    context_knowledge entry for an unknown variable. Each drop comes back as a note.
    The strict attempts report these as problems instead."""
    reply, factor_notes = _drop_unsound_factors(sl, out)
    reply, knowledge_notes = _drop_unknown_knowledge(sl, reply)
    return reply, (*factor_notes, *knowledge_notes)


def check_survivors(before: Stage5UcaOutput, after: Stage5UcaOutput) -> tuple[str, ...]:
    """A problem when dropping unsound factors left the reply with no factor and no
    category disposition: nothing of it would stand."""
    emptied = before.causal_factors and not after.causal_factors
    if emptied and not after.category_dispositions:
        return (
            "analysis: every causal factor was unsound and no category has a reason",
        )
    return ()


def drop_degenerate(
    sl: Slice, out: Stage5UcaOutput
) -> tuple[Stage5UcaOutput, tuple[Note, ...]]:
    """Leave out the factors whose explanation is empty or only restates the UCA,
    a scenario that has no factor left because of that, and the requirements that
    covered only such scenarios. Each drop comes back as a note.

    The stage calls it on the reply it accepts at the last attempt, when only
    these factors keep the reply from being valid.
    """
    bare = [f for f in out.causal_factors if _restates(sl, f.explanation)]
    if not bare:
        return out, ()
    gone = frozenset(f.temp_id for f in bare)
    reply, cascade = _remove_factors(out, gone)
    return reply, (*_factor_notes(bare), *cascade)


def check_output(
    sl: Slice, out: Stage5UcaOutput, final: bool = False
) -> tuple[str, ...]:
    """The problems a reply must fix before it is accepted; empty when it is sound.

    At the final attempt a factor that says nothing is not a problem: the stage
    drops it (see drop_degenerate) rather than lose the UCA.
    """
    return (
        *_check_spans(sl, out),
        *_check_knowledge(sl, out),
        *_check_actors(sl, out),
        *_check_adversaries(sl, out),
        *_check_factor_refs(sl, out),
        *(() if final else _check_explanations(sl, out)),
        *_check_factor_origin(out),
        *_check_agent_flaw_loci(sl, out),
        *_check_dispositions(sl, out, final),
        *_check_scenarios(sl, out),
        *(() if final else _check_vulnerabilities(sl, out)),
        *_check_requirements(out),
        *(() if final else _check_observability(out)),
        *(() if final else _check_seeds_accounted(sl, out)),
    )


# Deterministic consolidation.


class _Temp(Protocol):
    @property
    def temp_id(self) -> str: ...


def content_text(text: str) -> str:
    """The content words of `text`, sorted, so token Jaccard of two such texts
    ignores filler words and word order."""
    return " ".join(sorted(w for w in normalise(text).split() if w not in STOPWORDS))


def _first_of[T: _Temp](
    items: Sequence[T], key: Callable[[T], Hashable]
) -> tuple[tuple[T, ...], dict[str, str]]:
    """The first item of each key, and a map from every temp id to its keeper's."""
    keepers: dict[Hashable, T] = {}
    mapping: dict[str, str] = {}
    for item in items:
        keeper = keepers.setdefault(key(item), item)
        mapping[item.temp_id] = keeper.temp_id
    return tuple(keepers.values()), mapping


def _remap(values: Iterable[str], mapping: dict[str, str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(mapping.get(v, v) for v in values))


def _rank(temp_id: str) -> int:
    """The number of a renamed id such as F3."""
    return int(temp_id[1:])


def _ranked(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(set(values), key=_rank))


def _groups[T](
    items: Sequence[T],
    by: Callable[[T], Hashable],
    text_of: Callable[[T], str],
    threshold: float,
) -> tuple[tuple[T, ...], ...]:
    """The clusters of alike items, within each `by` group, in input order."""
    buckets: dict[Hashable, list[T]] = {}
    for item in items:
        buckets.setdefault(by(item), []).append(item)
    return tuple(
        tuple(bucket[i] for i in members)
        for bucket in buckets.values()
        for members in cluster(bucket, text_of, threshold)
    )


def _merge_actors(out: Stage5UcaOutput) -> Stage5UcaOutput:
    ordered = sorted(out.actors, key=lambda a: (a.role, a.entity_ref or "", a.temp_id))
    kept, mapping = _first_of(ordered, lambda a: (a.role, a.entity_ref))
    adversaries = tuple(
        a.model_copy(update={"actor_ref": mapping.get(a.actor_ref, a.actor_ref)})
        for a in out.adversary_assumptions
    )
    return out.model_copy(update={"actors": kept, "adversary_assumptions": adversaries})


def _adversary_key(a: AdversaryAssumptionOut) -> tuple[str, str, tuple[str, ...]]:
    return (a.actor_ref, a.locus_ref, tuple(sorted(set(a.verbs))))


def _unite_adversary(
    members: Sequence[AdversaryAssumptionOut],
) -> AdversaryAssumptionOut:
    keeper = members[0]
    evidenced = any(m.access_basis == "evidenced" for m in members)
    return keeper.model_copy(
        update={
            "verbs": _adversary_key(keeper)[2],
            "access_basis": "evidenced" if evidenced else "assumed",
            "rationale": next((m.rationale for m in members if m.rationale), None),
            "prerequisites": union_ordered(*(m.prerequisites for m in members)),
            "spans": union_ordered(*(m.spans for m in members)),
        }
    )


def _merge_adversaries(out: Stage5UcaOutput) -> Stage5UcaOutput:
    ordered = sorted(
        out.adversary_assumptions, key=lambda a: (*_adversary_key(a), a.temp_id)
    )
    kept, mapping = _first_of(ordered, _adversary_key)
    members = {
        k.temp_id: [a for a in ordered if mapping[a.temp_id] == k.temp_id] for k in kept
    }
    factors = tuple(
        f.model_copy(
            update={"adversary_ref": mapping.get(f.adversary_ref, f.adversary_ref)}
        )
        if f.adversary_ref
        else f
        for f in out.causal_factors
    )
    return out.model_copy(
        update={
            "adversary_assumptions": tuple(
                _unite_adversary(members[k.temp_id]) for k in kept
            ),
            "causal_factors": factors,
        }
    )


def _factor_order(f: CausalFactorOut) -> tuple[int, str, str, str, str]:
    return (
        _category_rank(f.causal_category),
        content_text(f.explanation),
        f.origin,
        f.locus_ref,
        f.temp_id,
    )


def _unite_factors(members: Sequence[CausalFactorOut], new_id: str) -> CausalFactorOut:
    parts = (m.decision_part for m in members if m.decision_part is not None)
    return members[0].model_copy(
        update={
            "temp_id": new_id,
            "decision_part": next(parts, None),
            "failure": any(m.failure for m in members),
            "spans": union_ordered(*(m.spans for m in members)),
        }
    )


def _alternatives(groups: Iterable[Iterable[str]]) -> tuple[tuple[str, ...], ...]:
    tidy = {_ranked(group) for group in groups}
    return tuple(sorted((g for g in tidy if g), key=lambda g: tuple(map(_rank, g))))


def _remap_scenario(s: LossScenarioOut, mapping: dict[str, str]) -> LossScenarioOut:
    return s.model_copy(
        update={
            "causal_categories": tuple(
                sorted(set(s.causal_categories), key=_category_rank)
            ),
            "vulnerability_refs": tuple(sorted(set(s.vulnerability_refs))),
            "requires": _ranked(_remap(s.requires, mapping)),
            "alternatives": _alternatives(_remap(g, mapping) for g in s.alternatives),
            "environment_preconditions": union_ordered(s.environment_preconditions),
            "unverified_assumptions": union_ordered(s.unverified_assumptions),
        }
    )


def _merge_factors(out: Stage5UcaOutput, threshold: float) -> Stage5UcaOutput:
    ordered = sorted(out.causal_factors, key=_factor_order)
    clusters = _groups(
        ordered,
        lambda f: (f.causal_category, f.origin),
        lambda f: content_text(f.explanation),
        threshold,
    )
    ranked = sorted(clusters, key=lambda members: _factor_order(members[0]))
    kept = tuple(
        _unite_factors(members, f"F{n}") for n, members in enumerate(ranked, 1)
    )
    mapping = {
        m.temp_id: f"F{n}" for n, members in enumerate(ranked, 1) for m in members
    }
    scenarios = tuple(_remap_scenario(s, mapping) for s in out.loss_scenarios)
    return out.model_copy(update={"causal_factors": kept, "loss_scenarios": scenarios})


def _scenario_identity(
    s: LossScenarioOut,
) -> tuple[tuple[int, ...], tuple[int, ...], tuple[tuple[int, ...], ...]]:
    return (
        tuple(map(_category_rank, s.causal_categories)),
        tuple(map(_rank, s.requires)),
        tuple(tuple(map(_rank, g)) for g in s.alternatives),
    )


def _scenario_order(s: LossScenarioOut) -> tuple:
    rank = {"refined": 0, "open": 1}[s.status]
    return (*_scenario_identity(s), rank, s.mode, s.temp_id)


def _unite_scenarios(
    members: Sequence[LossScenarioOut], new_id: str
) -> LossScenarioOut:
    return members[0].model_copy(
        update={
            "temp_id": new_id,
            "vulnerability_refs": tuple(
                sorted({v for m in members for v in m.vulnerability_refs})
            ),
            "environment_preconditions": union_ordered(
                *(m.environment_preconditions for m in members)
            ),
            "unverified_assumptions": union_ordered(
                *(m.unverified_assumptions for m in members)
            ),
        }
    )


def _merge_scenarios(out: Stage5UcaOutput) -> tuple[Stage5UcaOutput, dict[str, str]]:
    ordered = sorted(out.loss_scenarios, key=_scenario_order)
    kept, by_old = _first_of(ordered, _scenario_identity)
    new = {k.temp_id: f"S{n}" for n, k in enumerate(kept, 1)}
    members = {
        k.temp_id: [s for s in ordered if by_old[s.temp_id] == k.temp_id] for k in kept
    }
    scenarios = tuple(
        _unite_scenarios(members[k.temp_id], new[k.temp_id]) for k in kept
    )
    mapping = {old: new[keeper] for old, keeper in by_old.items()}
    return out.model_copy(update={"loss_scenarios": scenarios}), mapping


def _unite_requirements(members: Sequence[RequirementOut]) -> RequirementOut:
    return members[0].model_copy(
        update={
            "loss_scenario_refs": _ranked(
                r for m in members for r in m.loss_scenario_refs
            ),
            "spans": union_ordered(*(m.spans for m in members)),
        }
    )


def _merge_requirements(
    out: Stage5UcaOutput, mapping: dict[str, str], threshold: float
) -> Stage5UcaOutput:
    remapped = tuple(
        r.model_copy(
            update={"loss_scenario_refs": _remap(r.loss_scenario_refs, mapping)}
        )
        for r in out.requirements
    )
    ordered = sorted(
        remapped,
        key=lambda r: (content_text(r.statement), r.direction, r.covers, r.temp_id),
    )
    clusters = _groups(
        ordered,
        lambda r: (r.direction, r.covers),
        lambda r: content_text(r.statement),
        threshold,
    )
    ranked = sorted(
        clusters,
        key=lambda m: (
            content_text(m[0].statement),
            m[0].direction,
            m[0].covers,
            m[0].temp_id,
        ),
    )
    return out.model_copy(
        update={"requirements": tuple(_unite_requirements(m) for m in ranked)}
    )


def _merge_dispositions(
    held: Sequence[CategoryDispositionOut],
) -> tuple[CategoryDispositionOut, ...]:
    """One disposition for each category, the first by reason, in category order."""
    first: dict[str, CategoryDispositionOut] = {}
    for d in sorted(held, key=lambda d: (_category_rank(d.causal_category), d.reason)):
        first.setdefault(d.causal_category, d)
    return tuple(first.values())


def consolidate(
    out: Stage5UcaOutput, factor_jaccard: float, requirement_jaccard: float
) -> Stage5UcaOutput:
    """The reply with duplicates merged and every list in canonical order.

    Factors merge within one causal category and origin at `factor_jaccard` on
    content words; requirements merge within one direction and coverage at
    `requirement_jaccard`. Scenarios that join the same seeds and factors merge.
    """
    out = _merge_adversaries(_merge_actors(out))
    out = _merge_factors(out, factor_jaccard)
    out, mapping = _merge_scenarios(out)
    out = _merge_requirements(out, mapping, requirement_jaccard)
    knowledge = sorted(out.context_knowledge, key=lambda k: k.variable_ref)
    return out.model_copy(
        update={
            "context_knowledge": tuple(knowledge),
            "category_dispositions": _merge_dispositions(out.category_dispositions),
        }
    )
