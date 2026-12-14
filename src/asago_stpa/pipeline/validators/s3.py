"""Stage 3 validators: who the controllers are, what a process-model reply must
get right, and the deterministic merges that follow."""

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple, cast

from pydantic import BaseModel

from asago_stpa.logic.compatibility import freshness_values_differ
from asago_stpa.logic.ownership import agent_entities
from asago_stpa.model.claims import FreshnessValue
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.schemas.common import MAX_VALUES
from asago_stpa.pipeline.schemas.s3 import (
    BeliefOut,
    BeliefUpdateOut,
    CoordinationAssessmentOut,
    FreshnessClaimOut,
    LoopAssessmentOut,
    Stage3CoordinationOutput,
    Stage3ProcessModelOutput,
    VariableOut,
)
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.validators.common import (
    blank_problems,
    check_spans,
    cluster,
    normalise,
    repeated,
    union_ordered,
    unknown_refs,
)

# A reply that carries a flow-backed update says one of these.
FLOW_STATUSES = ("evidenced", "inferred")


@dataclass(frozen=True)
class Frame:
    """What one controller's reply may refer to: the frozen records of earlier
    stages that belong to it."""

    controller: str
    responsibilities: frozenset[str]
    flows: frozenset[str]
    spans: frozenset[str]
    max_variables: int
    dedup_jaccard: float


def controllers_of(snap: Snapshot) -> tuple[str, ...]:
    """The entities under test that hold a responsibility some control action
    names as its issuer, sorted; every holder of a responsibility when no action
    has an issuer yet. Entities scoped as environment or outside are not
    modelled: a test never plays their decisions."""
    issuing = {r for action in snap.control_actions for r in action.issuers}
    holders = {a.holder for a in snap.allocations if a.responsibility in issuing}
    holders = holders or {a.holder for a in snap.allocations}
    return tuple(sorted(holders & agent_entities(snap)))


def responsibilities_of(snap: Snapshot, controller: str) -> tuple[str, ...]:
    """The responsibilities `controller` holds, in id order."""
    held = {a.responsibility for a in snap.allocations if a.holder == controller}
    return tuple(sorted(held))


def flows_of(snap: Snapshot, controller: str) -> tuple[str, ...]:
    """The information flows that reach `controller`."""
    return tuple(sorted(f.id for f in snap.information_flows if f.sink == controller))


def actions_issued_by(snap: Snapshot, controller: str) -> frozenset[str]:
    """The control actions issued under a responsibility `controller` holds."""
    held = set(responsibilities_of(snap, controller))
    return frozenset(a.id for a in snap.control_actions if held & set(a.issuers))


def frame_of(snap: Snapshot, controller: str, limits: Limits) -> Frame:
    return Frame(
        controller=controller,
        responsibilities=frozenset(responsibilities_of(snap, controller)),
        flows=frozenset(flows_of(snap, controller)),
        spans=frozenset(s.id for s in snap.spans),
        max_variables=limits.max_variables,
        dedup_jaccard=limits.dedup_jaccard,
    )


def duplicate_problems(out: Stage3ProcessModelOutput) -> tuple[str, ...]:
    ids = (
        *(v.temp_id for v in out.variables),
        *(b.temp_id for b in out.beliefs),
        *(u.temp_id for u in out.belief_updates),
    )
    return tuple(f"temp_id {i} is used twice" for i in repeated(ids))


def wide_domains(out: Stage3ProcessModelOutput) -> tuple[str, ...]:
    """The variables with more domain values than a later stage reads."""
    return tuple(
        f"variable {v.temp_id} has {len(v.domain_values)} domain_values; give at "
        f"most {MAX_VALUES}, merging finer values into coarse states"
        for v in out.variables
        if len(v.domain_values) > MAX_VALUES
    )


def variable_problems(
    out: Stage3ProcessModelOutput, frame: Frame, capped: bool = True
) -> tuple[str, ...]:
    count = (
        (
            f"{len(out.variables)} variables; keep the {frame.max_variables} "
            "that matter most for the control actions",
        )
        if len(out.variables) > frame.max_variables
        else ()
    )
    blank = blank_problems(
        "variables.name", ((v.temp_id, v.name) for v in out.variables)
    )
    cited = tuple(
        p
        for v in out.variables
        for p in check_spans(f"variable {v.temp_id}", v.spans, frame.spans)
    )
    return (*count, *blank, *cited, *(wide_domains(out) if capped else ()))


def belief_problems(out: Stage3ProcessModelOutput, frame: Frame) -> tuple[str, ...]:
    variables = {v.temp_id for v in out.variables}
    problems: list[str] = []
    for b in out.beliefs:
        if b.variable_ref not in variables:
            problems.append(f"belief {b.temp_id}: unknown variable {b.variable_ref}")
        outside = unknown_refs(b.responsibility_refs, frame.responsibilities)
        if outside or not b.responsibility_refs:
            problems.append(
                f"belief {b.temp_id}: name at least one responsibility of "
                f"{frame.controller} from the list; not {', '.join(outside) or 'none'}"
            )
        problems.extend(check_spans(f"belief {b.temp_id}", b.spans, frame.spans))
    return tuple(problems)


# A sentence that gives a cadence or an age: a period word, or a unit of time
# after a word that makes it one ("once a month", "every night", "next morning").
CADENCE = re.compile(
    r"\b(?:daily|nightly|weekly|monthly|hourly|(?:every|each|once an?|once per|per"
    r"|an?|next|within|after|\d+)\s+(?:\d+\s+)?"
    r"(?:second|minute|hour|day|night|morning|week|month)s?)\b",
    re.IGNORECASE,
)


def states_cadence_untyped(claim: FreshnessClaimOut) -> bool:
    """Whether the statement gives a cadence or an age but neither typed field
    carries it, so no claim comparison can read it."""
    typed = claim.update_interval or claim.max_observation_age
    return not typed and bool(CADENCE.search(claim.statement))


def _untyped_by_belief(
    out: Stage3ProcessModelOutput,
) -> dict[str, list[FreshnessClaimOut]]:
    found: dict[str, list[FreshnessClaimOut]] = {}
    for u in out.belief_updates:
        found.setdefault(u.belief_ref, []).extend(
            c for c in u.freshness_claims if states_cadence_untyped(c)
        )
    return found


def _sentences(claims: list[FreshnessClaimOut]) -> tuple[str, ...]:
    return tuple(sorted({s for c in claims for s in c.spans}))


def untyped_groups(
    out: Stage3ProcessModelOutput,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The beliefs that have readings of a cadence in two or more different
    sentences and no typed value on them, each with the sentences: the pipeline
    cannot tell whether the sentences agree."""
    return tuple(
        (belief, _sentences(claims))
        for belief, claims in sorted(_untyped_by_belief(out).items())
        if len({c.spans for c in claims}) > 1
    )


def untyped_readings(out: Stage3ProcessModelOutput) -> tuple[str, ...]:
    """A problem for each belief of `untyped_groups`."""
    return tuple(
        f"belief {belief}: freshness claims on {', '.join(spans)} give a cadence "
        "or an age in their statements only; state each in update_interval "
        "(how often the information is refreshed) or max_observation_age (how "
        "old it may be), as an amount and a unit"
        for belief, spans in untyped_groups(out)
    )


def freshness_value(stated: FreshnessClaimOut) -> FreshnessValue:
    return FreshnessValue(
        kind="freshness",
        max_observation_age=stated.max_observation_age,
        update_guarantee=stated.update_guarantee,
        update_interval=stated.update_interval,
        invalidating_events=None,
        validity_point="decision",
        allowable_age=None,
    )


def _untyped_clash(a: FreshnessClaimOut, b: FreshnessClaimOut) -> bool:
    """Whether two claims differ and neither gives an interval or an age. A
    cadence typed in a sentence is a figure the sources state, so a difference in
    figures is not settled here."""
    typed = (a.update_interval, a.max_observation_age, b.update_interval)
    return (
        not any(typed)
        and not b.max_observation_age
        and freshness_values_differ(freshness_value(a), freshness_value(b))
    )


def _kept_readings(
    claims: tuple[FreshnessClaimOut, ...],
) -> tuple[FreshnessClaimOut, ...]:
    """The claims in order, each unless it clashes with one already kept."""
    kept: list[FreshnessClaimOut] = []
    for claim in claims:
        if not any(_untyped_clash(k, claim) for k in kept):
            kept.append(claim)
    return tuple(kept)


def self_conflicting(update: BeliefUpdateOut) -> bool:
    """Whether an update that is not evidenced, so its claims are inferences,
    carries readings that differ with no cadence typed on them. An evidenced
    update states what the sources say, and sentences that give different
    cadences stay a conflict for the checkpoint."""
    return update.evidence_status != "evidenced" and len(
        _kept_readings(update.freshness_claims)
    ) < len(update.freshness_claims)


def self_conflict_problems(out: Stage3ProcessModelOutput) -> tuple[str, ...]:
    return tuple(
        f"update {u.temp_id}: its inferred freshness claims contradict each "
        "other (they differ in update_guarantee and give no interval or age). "
        "Give one consistent reading per update; keep two only when two "
        "sentences of the sources say different things"
        for u in out.belief_updates
        if self_conflicting(u)
    )


def collapsed(
    out: Stage3ProcessModelOutput,
) -> tuple[Stage3ProcessModelOutput, tuple[BeliefUpdateOut, ...]]:
    """The reply with each self-conflicting update reduced to the readings that
    agree with its first one, and the updates as the reply gave them."""
    found = tuple(u for u in out.belief_updates if self_conflicting(u))
    updates = tuple(
        u.model_copy(update={"freshness_claims": _kept_readings(u.freshness_claims)})
        if self_conflicting(u)
        else u
        for u in out.belief_updates
    )
    return out.model_copy(update={"belief_updates": updates}), found


def _claim_problems(update: BeliefUpdateOut, frame: Frame) -> tuple[str, ...]:
    problems = []
    for number, claim in enumerate(update.freshness_claims, 1):
        where = f"update {update.temp_id} freshness claim {number}"
        if not claim.spans:
            problems.append(f"{where}: cite the span that states it")
        problems.extend(check_spans(where, claim.spans, frame.spans))
    return tuple(problems)


def _is_unbacked(update: BeliefUpdateOut, flows: Collection[str]) -> bool:
    """An update that claims a flow but names none of the listed ones."""
    return update.evidence_status in FLOW_STATUSES and update.flow_ref not in flows


def unbacked_updates(
    out: Stage3ProcessModelOutput, flows: Collection[str]
) -> tuple[str, ...]:
    """The temp ids of the updates that claim a flow no listed flow backs."""
    return tuple(u.temp_id for u in out.belief_updates if _is_unbacked(u, flows))


def demoted(
    out: Stage3ProcessModelOutput, flows: Collection[str]
) -> Stage3ProcessModelOutput:
    """The reply with each unbacked update read as unstated: the model named no
    listed flow, so the sources and the flows give it no way to learn the fact."""
    kept = tuple(
        u.model_copy(
            update={"evidence_status": "unstated", "flow_ref": None, "mechanism": ""}
        )
        if _is_unbacked(u, flows)
        else u
        for u in out.belief_updates
    )
    return out.model_copy(update={"belief_updates": kept})


def _update_problems(
    update: BeliefUpdateOut, beliefs: Collection[str], frame: Frame, final: bool
) -> tuple[str, ...]:
    where = f"update {update.temp_id}"
    problems = []
    if update.belief_ref not in beliefs:
        problems.append(f"{where}: unknown belief {update.belief_ref}")
    if update.evidence_status in FLOW_STATUSES and not (
        final and _is_unbacked(update, frame.flows)
    ):
        if update.flow_ref not in frame.flows:
            problems.append(
                f"{where}: {update.evidence_status} needs flow_ref from the flow "
                "list; use unstated when no listed flow carries it"
            )
        if not update.mechanism.strip():
            problems.append(f"{where}: describe the mechanism")
    problems.extend(check_spans(where, update.spans, frame.spans))
    blank = blank_problems(
        f"{where}: freshness_claims.statement",
        ((str(n), c.statement) for n, c in enumerate(update.freshness_claims, 1)),
    )
    return (*problems, *blank, *_claim_problems(update, frame))


def update_problems(
    out: Stage3ProcessModelOutput, frame: Frame, final: bool = False
) -> tuple[str, ...]:
    beliefs = {b.temp_id for b in out.beliefs}
    loops = tuple(
        f"loop assessment: unknown belief {a.belief_ref}"
        for a in out.loop_assessments
        if a.belief_ref not in beliefs
    )
    updates = tuple(
        p
        for u in out.belief_updates
        for p in _update_problems(u, beliefs, frame, final)
    )
    return (*updates, *loops)


def process_model_problems(
    out: Stage3ProcessModelOutput, frame: Frame, final: bool = False
) -> tuple[str, ...]:
    """Everything the model can fix in a process-model reply. On the final
    attempt readings with untyped cadences and variables with too many domain
    values are not a problem, nor is an update that names no listed flow or
    one whose inferred readings contradict each other: the stage keeps what it
    can and records the rest."""
    return (
        *duplicate_problems(out),
        *variable_problems(out, frame, capped=not final),
        *belief_problems(out, frame),
        *update_problems(out, frame, final),
        *(() if final else self_conflict_problems(out)),
        *(() if final else untyped_readings(out)),
    )


def process_model_check(
    frame: Frame, final: bool = False
) -> Callable[[BaseModel], tuple[str, ...]]:
    """The `check` of `ask` for one controller's call; with `final` it is the
    `last` check. Untyped cadences are a problem until the final attempt, so a
    model that does not type them after its corrections keeps its process model
    and the stage records a finding instead."""

    def check(out: BaseModel) -> tuple[str, ...]:
        return process_model_problems(
            cast(Stage3ProcessModelOutput, out), frame, final=final
        )

    return check


# The kinds that compare the models of different controllers. The other kinds
# judge one controller's own actions, so one controller is enough for them.
CROSS_CONTROLLER_KINDS = ("shared_responsibility", "shared_process_model")


def _variable_controllers(
    snap: Snapshot, belief_controllers: Mapping[str, frozenset[str]]
) -> dict[str, frozenset[str]]:
    by_variable: dict[str, set[str]] = {}
    for b in snap.beliefs:
        for var in b.represents:
            by_variable.setdefault(var, set()).update(belief_controllers[b.id])
    return {var: frozenset(cs) for var, cs in by_variable.items()}


def _action_controllers(
    snap: Snapshot, responsibilities: Mapping[str, frozenset[str]]
) -> dict[str, frozenset[str]]:
    """A control action belongs to the controllers that issue it."""
    return {
        ca.id: frozenset().union(
            *(responsibilities.get(r, frozenset()) for r in ca.issuers)
        )
        for ca in snap.control_actions
    }


def _ends(held: frozenset[str], *ends: object) -> frozenset[str]:
    """The ends of a flow that are controllers; a placeholder is none."""
    return frozenset(e for e in ends if isinstance(e, str)) & held


def _flow_controllers(
    snap: Snapshot, held: frozenset[str], actions: Mapping[str, frozenset[str]]
) -> dict[str, frozenset[str]]:
    """A control flow belongs to the issuers of its action and to its recipient;
    an information flow to its source and sink; each only where a controller."""
    flows = {
        f.id: actions.get(f.action, frozenset()) | _ends(held, f.recipient)
        for f in snap.control_flows
    }
    flows.update({f.id: _ends(held, f.source, f.sink) for f in snap.information_flows})
    return flows


def controllers_by_ref(
    snap: Snapshot, controllers: Collection[str]
) -> Mapping[str, frozenset[str]]:
    """The controllers each id of the snapshot belongs to: an entity is itself, a
    responsibility its holders, a belief the holders of its responsibility, a
    variable the controllers whose beliefs represent it, a control action its
    issuers, a flow its endpoints that are controllers, a source sentence none
    (it belongs to no controller, and does not make a subject unknown). An id of
    another kind has no entry, so its controllers are unknown."""
    held = frozenset(controllers)
    holders: dict[str, set[str]] = {}
    for al in snap.allocations:
        holders.setdefault(al.responsibility, set()).add(al.holder)
    refs: dict[str, frozenset[str]] = {c: frozenset({c}) for c in held}
    refs.update({r: frozenset(hs) & held for r, hs in holders.items()})
    beliefs = {b.id: frozenset(holders.get(b.holder, ())) & held for b in snap.beliefs}
    actions = _action_controllers(snap, refs)
    return {
        **dict.fromkeys((s.id for s in snap.spans), frozenset[str]()),
        **refs,
        **beliefs,
        **_variable_controllers(snap, beliefs),
        **actions,
        **_flow_controllers(snap, held, actions),
    }


def single_controller(
    a: CoordinationAssessmentOut, holders: Mapping[str, frozenset[str]]
) -> bool:
    """Whether an assessment of a cross-controller kind names records of fewer
    than two controllers. A subject whose controllers are unknown stops the
    judgement: the assessment is not rejected on the count."""
    if a.subject_kind not in CROSS_CONTROLLER_KINDS:
        return False
    if any(r not in holders for r in a.subject_refs):
        return False
    involved = frozenset().union(*(holders[r] for r in a.subject_refs))
    return len(involved) < 2


def _reference_problems(
    number: int,
    a: CoordinationAssessmentOut,
    known: Collection[str],
    spans: Collection[str],
) -> tuple[str, ...]:
    where = f"assessment {number}"
    unknown = unknown_refs(a.subject_refs, known)
    problems = []
    if unknown or not a.subject_refs:
        problems.append(
            f"{where}: subject_refs must name ids from the lists; "
            f"not {', '.join(unknown) or 'none'}"
        )
    bad = unknown_refs(a.spans, spans)
    if bad:
        problems.append(f"{where}: unknown spans {', '.join(bad)}")
    return tuple(problems)


def coordination_problems(
    out: Stage3CoordinationOutput,
    known: Collection[str],
    spans: Collection[str],
    holders: Mapping[str, frozenset[str]],
    final: bool = False,
) -> tuple[str, ...]:
    """Problems of a coordination reply: unknown subjects or spans, no subject,
    and, unless `final`, an assessment of a cross-controller kind whose subjects
    belong to fewer than two controllers."""
    problems: list[str] = []
    for number, a in enumerate(out.assessments, 1):
        problems.extend(_reference_problems(number, a, known, spans))
        if not final and single_controller(a, holders):
            problems.append(
                f"assessment {number}: a {a.subject_kind} compares the models of "
                "two or more controllers; its subjects belong to fewer than two. "
                "Name ids that different controllers hold or represent, or leave "
                "the assessment out"
            )
    return tuple(problems)


def coordination_check(
    known: Collection[str],
    spans: Collection[str],
    holders: Mapping[str, frozenset[str]],
    final: bool = False,
) -> Callable[[BaseModel], tuple[str, ...]]:
    def check(out: BaseModel) -> tuple[str, ...]:
        return coordination_problems(
            cast(Stage3CoordinationOutput, out), known, spans, holders, final
        )

    return check


# Variable names.

_TRAILING_PAREN = re.compile(r"\s*\(([^()]+)\)\s*$")
_TRAILING_COLON = re.compile(r"\s*:\s*([^:]+)$")
_SEPARATOR = re.compile(r"\||/|\bvs\.?\b", re.IGNORECASE)


def _lists_values(tail: str, domain_values: Sequence[str]) -> bool:
    """Whether `tail` lists the variable's own values: it has a separator and one
    of the values, or it holds two of them. A clause with unrelated values stays."""
    held = tail.lower()
    count = sum(1 for v in domain_values if v.strip() and v.lower() in held)
    return count >= 2 or (count == 1 and bool(_SEPARATOR.search(tail)))


def clean_variable_name(name: str, domain_values: Sequence[str]) -> str:
    """The name without a trailing value list: a parenthetical or a colon clause
    that lists the variable's own values. A clause that only qualifies, such as a
    unit or values the variable does not have, stays."""
    cleaned = name.strip()
    for pattern in (_TRAILING_PAREN, _TRAILING_COLON):
        found = pattern.search(cleaned)
        if found and _lists_values(found.group(1), domain_values):
            cleaned = cleaned[: found.start()].strip() or cleaned
    return cleaned


def cleaned_names(out: Stage3ProcessModelOutput) -> tuple[str, ...]:
    """The cleaned name of each variable of the reply, in order."""
    return tuple(clean_variable_name(v.name, v.domain_values) for v in out.variables)


def cleaned_variables(
    variables: tuple[VariableOut, ...],
) -> tuple[VariableOut, ...]:
    return tuple(
        v.model_copy(update={"name": clean_variable_name(v.name, v.domain_values)})
        for v in variables
    )


# Deterministic merges.


def _merged_variables(
    variables: tuple[VariableOut, ...], threshold: float
) -> tuple[tuple[VariableOut, ...], Mapping[str, str]]:
    groups = cluster(variables, lambda v: v.name, threshold)
    kept: list[VariableOut] = []
    remap: dict[str, str] = {}
    for group in groups:
        first = variables[group[0]]
        members = [variables[i] for i in group]
        kept.append(
            first.model_copy(
                update={
                    "domain_values": union_ordered(*(m.domain_values for m in members)),
                    "spans": union_ordered(*(m.spans for m in members)),
                }
            )
        )
        remap.update({m.temp_id: first.temp_id for m in members})
    return tuple(kept), remap


def _merged_beliefs(
    beliefs: tuple[BeliefOut, ...], remap: Mapping[str, str]
) -> tuple[tuple[BeliefOut, ...], Mapping[str, str]]:
    by_variable: dict[str, list[BeliefOut]] = {}
    for b in beliefs:
        by_variable.setdefault(remap[b.variable_ref], []).append(b)
    kept: list[BeliefOut] = []
    renamed: dict[str, str] = {}
    for variable, members in by_variable.items():
        first = members[0]
        kept.append(
            first.model_copy(
                update={
                    "variable_ref": variable,
                    "responsibility_refs": union_ordered(
                        *(m.responsibility_refs for m in members)
                    ),
                    "spans": union_ordered(*(m.spans for m in members)),
                }
            )
        )
        renamed.update({m.temp_id: first.temp_id for m in members})
    return tuple(kept), renamed


def _merged_updates(
    updates: tuple[BeliefUpdateOut, ...], renamed: Mapping[str, str]
) -> tuple[BeliefUpdateOut, ...]:
    by_key: dict[tuple[str, str | None], list[BeliefUpdateOut]] = {}
    for u in updates:
        by_key.setdefault((renamed[u.belief_ref], u.flow_ref), []).append(u)
    return tuple(
        members[0].model_copy(
            update={
                "belief_ref": belief,
                "freshness_claims": tuple(
                    c for m in members for c in m.freshness_claims
                ),
                "spans": union_ordered(*(m.spans for m in members)),
            }
        )
        for (belief, _), members in by_key.items()
    )


def _merged_loops(
    loops: tuple[LoopAssessmentOut, ...], renamed: Mapping[str, str]
) -> tuple[LoopAssessmentOut, ...]:
    first: dict[str, LoopAssessmentOut] = {}
    for a in loops:
        first.setdefault(
            renamed[a.belief_ref],
            a.model_copy(update={"belief_ref": renamed[a.belief_ref]}),
        )
    return tuple(first.values())


def consolidate(
    out: Stage3ProcessModelOutput, threshold: float
) -> Stage3ProcessModelOutput:
    """The reply with alike variables merged, one belief per variable, one
    update per (belief, flow) and one loop assessment per belief. A merge keeps
    the first record's id and unions the rest. Call it on a reply that passed
    `process_model_problems`."""
    variables, by_variable = _merged_variables(
        cleaned_variables(out.variables), threshold
    )
    beliefs, renamed = _merged_beliefs(out.beliefs, by_variable)
    return out.model_copy(
        update={
            "variables": variables,
            "beliefs": beliefs,
            "belief_updates": _merged_updates(out.belief_updates, renamed),
            "loop_assessments": _merged_loops(out.loop_assessments, renamed),
        }
    )


class Candidates(NamedTuple):
    """The subjects a coordination call may assess, each with what it needs:
    responsibilities with their holders, facts with their variables and owners,
    and controllers with the control flows that reach different recipients."""

    responsibilities: tuple[tuple[str, tuple[str, ...]], ...]
    facts: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]
    processes: tuple[tuple[str, tuple[str, ...]], ...]


def _shared_responsibilities(
    snap: Snapshot, held: frozenset[str]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    holders: dict[str, set[str]] = {}
    for a in snap.allocations:
        if a.holder in held:
            holders.setdefault(a.responsibility, set()).add(a.holder)
    return tuple(
        (r, tuple(sorted(hs))) for r, hs in sorted(holders.items()) if len(hs) > 1
    )


def _shared_facts(
    snap: Snapshot, held: frozenset[str], by_ref: Mapping[str, frozenset[str]]
) -> tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]:
    """Variables alike in name, with the controllers that own them: a fact two
    or more controllers model, each under its own variable id."""
    groups: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    owners: dict[str, set[str]] = {}
    for v in snap.variables:
        key = normalise(v.name)
        groups.setdefault(key, []).append(v.id)
        names.setdefault(key, v.name)
        owners.setdefault(key, set()).update(
            ({v.subject} & held) | by_ref.get(v.id, frozenset())
        )
    return tuple(
        (names[k], tuple(ids), tuple(sorted(owners[k])))
        for k, ids in groups.items()
        if len(owners[k]) > 1
    )


def _multi_process(
    snap: Snapshot, controllers: tuple[str, ...], by_ref: Mapping[str, frozenset[str]]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    found = []
    for c in controllers:
        flows = [f for f in snap.control_flows if c in by_ref.get(f.action, ())]
        if len({str(f.recipient) for f in flows}) > 1:
            found.append((c, tuple(f.id for f in flows)))
    return tuple(found)


def coordination_candidates(snap: Snapshot, controllers: tuple[str, ...]) -> Candidates:
    """What the coordination call may assess: the responsibilities that two or
    more controllers hold, the facts that two or more model, and the controllers
    whose actions reach more than one recipient. One controller alone has none
    to compare."""
    if len(controllers) < 2:
        return Candidates((), (), ())
    held = frozenset(controllers)
    by_ref = controllers_by_ref(snap, controllers)
    return Candidates(
        _shared_responsibilities(snap, held),
        _shared_facts(snap, held, by_ref),
        _multi_process(snap, controllers, by_ref),
    )


def needs_coordination(controllers: tuple[str, ...]) -> bool:
    """Whether the coordination call is made: two or more controllers have models
    to compare."""
    return len(controllers) > 1
