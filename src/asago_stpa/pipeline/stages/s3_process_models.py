"""Stage 3: process models, beliefs, updates, claims and the conflict checkpoint.

One call per controller runs concurrently and writes variables, beliefs, belief
updates, loop assessments and the claims that state their freshness and domain.
A coordination call follows when controllers share responsibilities, variables
or recipients. `logic.claim_state` then finds the claim conflicts; the runner's
checkpoint stops the run while one is open.
"""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations

from asago_stpa.logic.claim_state import find_conflicts
from asago_stpa.logic.compatibility import freshness_values_differ
from asago_stpa.model.base import EvidenceRef, ProvenanceRef, cube
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue, FreshnessValue
from asago_stpa.model.findings import PROCESS_MODEL_RULE, RULES, SEVERITIES, Finding
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot, all_records, with_added
from asago_stpa.model.structure import (
    ActionTransition,
    Belief,
    BeliefUpdate,
    CoordinationAssessment,
    DomainConstraint,
    LoopConditionAssessment,
    ValueOrder,
    VarEffect,
    Variable,
)
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.calls import Call, CallResult, ask, record_calls
from asago_stpa.pipeline.prompts.s3 import coordination_prompt, process_model_prompt
from asago_stpa.pipeline.schemas.s3 import (
    BeliefUpdateOut,
    CoordinationAssessmentOut,
    FreshnessClaimOut,
    Stage3CoordinationOutput,
    Stage3ProcessModelOutput,
    StateOut,
)
from asago_stpa.pipeline.stage import (
    Limits,
    StageContext,
    StageSpec,
    has_open_conflicts,
)
from asago_stpa.pipeline.stages.s3_conflicts import consolidate_freshness
from asago_stpa.pipeline.validators.s3 import (
    FLOW_STATUSES,
    actions_issued_by,
    cleaned_names,
    consolidate,
    controllers_by_ref,
    controllers_of,
    coordination_check,
    demoted,
    flows_of,
    frame_of,
    needs_coordination,
    process_model_check,
    single_controller,
    unbacked_updates,
    untyped_groups,
)
from asago_stpa.pipeline.validators.s3_structure import (
    merged,
    structure_problems,
    without_structure,
)

GAP_RULE = "structure.feedback_undocumented"
NOTE_RULE = "claim.reanchored"
WIDENED_RULE = "claim.scope_widened"
UNTYPED_RULE = "claim.cadence_untyped"
NAME_RULE = "structure.variable_name_cleaned"
UNBACKED_RULE = "structure.update_unbacked"
INCONSISTENT_RULE = "coordination.models_inconsistent"
DROPPED_RULE = "coordination.assessment_dropped"
FOLDED_RULE = "claim.folded"
STRUCTURE_RULE = "structure.review_note"
LOOP_STATUS = {
    "adequate": "satisfied",
    "missing": "not_satisfied",
    "delayed": "not_satisfied",
    "unreliable": "not_satisfied",
    "unstated": "not_assessable",
}
UNDOCUMENTED = ("stated_absent", "unstated")


@dataclass(frozen=True)
class Build:
    """What the writers of one controller's records share."""

    controller: str
    out: Stage3ProcessModelOutput
    origin: tuple[ProvenanceRef, ...]


@dataclass(frozen=True)
class Written:
    """The ids the writers made: temp id to canonical id, per record kind."""

    variables: dict[str, str]
    beliefs: dict[str, tuple[str, ...]]
    updates: dict[str, tuple[str, str]]


def evidence_of(spans: tuple[str, ...]) -> tuple[EvidenceRef, ...]:
    return tuple(EvidenceRef(kind="span", ref=s) for s in spans)


def basis_of(spans: tuple[str, ...]) -> str:
    return "source" if spans else "inference"


def finding_of(
    finding_id: str,
    rule: str,
    subjects: tuple[str, ...],
    message: str,
    origin: tuple[ProvenanceRef, ...],
) -> Finding:
    kind = next(r.kind for r in RULES if r.name == rule)
    return Finding(
        id=finding_id,
        rule=rule,
        kind=kind,
        severity=dict(SEVERITIES)[kind],
        subjects=subjects,
        status="open",
        message=message,
        derived_from=origin,
    )


def with_findings(
    snap: Snapshot,
    rule: str,
    gaps: list[tuple[tuple[str, ...], str]],
    origin: tuple[ProvenanceRef, ...],
) -> Snapshot:
    """The snapshot with one open finding of `rule` for each (subjects, message)."""
    ids = new_ids(snap, "Finding", len(gaps))
    found = (
        finding_of(i, rule, subjects, message, origin)
        for i, (subjects, message) in zip(ids, gaps, strict=True)
    )
    return with_added(snap, *found)


# Variables, beliefs and updates.


def add_variables(snap: Snapshot, b: Build) -> tuple[Snapshot, dict[str, str]]:
    ids = new_ids(snap, "Variable", len(b.out.variables))
    records = [
        Variable(
            id=i,
            subject=b.controller,
            name=v.name.strip(),
            computed_from_variables=(),
            basis=basis_of(v.spans),
            evidence=evidence_of(v.spans),
            derived_from=b.origin,
        )
        for i, v in zip(ids, b.out.variables, strict=True)
    ]
    mapping = {v.temp_id: i for i, v in zip(ids, b.out.variables, strict=True)}
    return with_added(snap, *records), mapping


def add_beliefs(
    snap: Snapshot, b: Build, variables: dict[str, str]
) -> tuple[Snapshot, dict[str, tuple[str, ...]]]:
    """One belief per (responsibility, variable); a temp id maps to the beliefs
    it expands to, the one under the lowest responsibility first."""
    pairs = [(o, r) for o in b.out.beliefs for r in sorted(set(o.responsibility_refs))]
    ids = new_ids(snap, "Belief", len(pairs))
    records = [
        Belief(
            id=i,
            holder=r,
            represents=(variables[o.variable_ref],),
            category=o.category,
            basis=basis_of(o.spans),
            evidence=evidence_of(o.spans),
            derived_from=b.origin,
        )
        for i, (o, r) in zip(ids, pairs, strict=True)
    ]
    mapping: dict[str, tuple[str, ...]] = {}
    for i, (o, _) in zip(ids, pairs, strict=True):
        mapping[o.temp_id] = (*mapping.get(o.temp_id, ()), i)
    return with_added(snap, *records), mapping


def flow_backed(b: Build) -> tuple[BeliefUpdateOut, ...]:
    return tuple(u for u in b.out.belief_updates if u.evidence_status in FLOW_STATUSES)


def add_updates(
    snap: Snapshot, b: Build, beliefs: dict[str, tuple[str, ...]]
) -> tuple[Snapshot, dict[str, tuple[str, str]]]:
    """One update per belief an update expands to. The map holds, per temp id,
    the update of the first belief and that belief; the claims attach there."""
    pairs = [(u, bid) for u in flow_backed(b) for bid in beliefs[u.belief_ref]]
    ids = new_ids(snap, "BeliefUpdate", len(pairs))
    records = [
        BeliefUpdate(id=i, flow=u.flow_ref or "", belief=bid, derived_from=b.origin)
        for i, (u, bid) in zip(ids, pairs, strict=True)
    ]
    first: dict[str, tuple[str, str]] = {}
    for i, (u, bid) in zip(ids, pairs, strict=True):
        first.setdefault(u.temp_id, (i, bid))
    return with_added(snap, *records), first


# Claims.


def domain_claim(
    b: Build,
    variable: str,
    spans: tuple[str, ...],
    values: tuple[str, ...],
    claim_id: str,
) -> Claim:
    return Claim(
        id=claim_id,
        subject=variable,
        attribute="domain",
        scope=ClaimScope(items=frozenset(values), exhaustive=True),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="source" if spans else "assumption",
        evidence=evidence_of(spans),
        rationale=None if spans else "The model proposed this domain.",
        derived_from=b.origin,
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


def freshness_claim(
    b: Build,
    u: BeliefUpdateOut,
    place: tuple[str, str],
    stated: FreshnessClaimOut,
    claim_id: str,
) -> Claim:
    """One reading of how fresh the belief's information must be, on the subject
    `place[0]` and in the scope of the belief `place[1]`. It cites the sentence
    that states it."""
    evidenced = u.evidence_status == "evidenced"
    return Claim(
        id=claim_id,
        subject=place[0],
        attribute="freshness",
        scope=ClaimScope(items=frozenset({place[1]})),
        polarity="asserts",
        value=freshness_value(stated),
        basis="source" if evidenced else "inference",
        evidence=evidence_of(stated.spans),
        rationale=None if evidenced else (u.mechanism.strip() or stated.statement),
        derived_from=b.origin,
    )


def anchor_of(b: Build, written: Written, belief: str) -> str:
    """Where the readings of one belief meet: the update of its first flow-backed
    update in the reply, else the belief itself. Two updates of a belief carry
    different flows, so only this subject lets claim_state compare them."""
    own = next(
        (
            written.updates[u.temp_id][0]
            for u in flow_backed(b)
            if u.belief_ref == belief
        ),
        None,
    )
    return own or written.beliefs[belief][0]


Reading = tuple[BeliefUpdateOut, FreshnessClaimOut]


def readings_differ(a: Reading, b: Reading) -> bool:
    """Whether two readings of one belief differ on a field both state. How the
    information arrives belongs to its flow, so two updates on different flows
    may differ in update_guarantee (a lookup polls, a webhook pushes) without a
    clash. Sentences about one flow, or about no flow, still clash."""
    first, second = freshness_value(a[1]), freshness_value(b[1])
    if None not in (a[0].flow_ref, b[0].flow_ref) and a[0].flow_ref != b[0].flow_ref:
        both = {"update_guarantee": "unknown"}
        first, second = first.model_copy(update=both), second.model_copy(update=both)
    return freshness_values_differ(first, second)


def clashing_beliefs(readings: list[Reading]) -> set[str]:
    """The beliefs whose readings, over all their updates, differ on a field two
    of them state."""
    by_belief: dict[str, list[Reading]] = {}
    for reading in readings:
        by_belief.setdefault(reading[0].belief_ref, []).append(reading)
    return {
        belief
        for belief, held in by_belief.items()
        if any(readings_differ(x, y) for x, y in combinations(held, 2))
    }


def reading_places(
    b: Build,
    written: Written,
    readings: list[tuple[BeliefUpdateOut, FreshnessClaimOut]],
) -> list[tuple[str, str]]:
    """The (subject, belief) of each reading. A reading sits on its own update
    when it has one; one with no flow-backed update, or any reading of a belief
    whose readings clash, sits on the belief's anchor."""
    clash = clashing_beliefs(readings)
    places = []
    for u, _ in readings:
        belief = written.beliefs[u.belief_ref][0]
        own = written.updates.get(u.temp_id, (None,))[0]
        if own is None or u.belief_ref in clash:
            places.append((anchor_of(b, written, u.belief_ref), belief))
        else:
            places.append((own, belief))
    return places


def moved_note(
    written: Written, u: BeliefUpdateOut, claim_id: str, subject: str
) -> tuple[tuple[str, ...], str] | None:
    """The finding for a reading that sits on `subject` and not where the model
    put it, or None when it stayed."""
    own = written.updates.get(u.temp_id, (None,))[0]
    if own == subject:
        return None
    where = f"update {own} on flow {u.flow_ref}" if own else "an update with no flow"
    return (
        (claim_id, subject),
        f"The model put freshness claim {claim_id} on {where}. The pipeline "
        f"moved it to {subject}, the anchor of the belief, so the readings of "
        "the belief meet on one subject.",
    )


def add_claims(snap: Snapshot, b: Build, written: Written) -> Snapshot:
    """The domain claim of each variable that lists values, and a freshness claim
    for each reading of each update, in reply order. A finding records each
    reading that moved to its belief's anchor."""
    domains = [
        (v, written.variables[v.temp_id]) for v in b.out.variables if v.domain_values
    ]
    readings = [(u, c) for u in b.out.belief_updates for c in u.freshness_claims]
    ids = new_ids(snap, "Claim", len(domains) + len(readings))
    made = [
        domain_claim(b, var, v.spans, v.domain_values, i)
        for (v, var), i in zip(domains, ids, strict=False)
    ]
    snap = with_added(snap, *made)
    return add_readings(snap, b, written, readings, ids[len(domains) :])


def add_readings(
    snap: Snapshot,
    b: Build,
    written: Written,
    readings: list[tuple[BeliefUpdateOut, FreshnessClaimOut]],
    ids: tuple[str, ...],
) -> Snapshot:
    """The freshness claims of the readings, and a finding for each one moved."""
    places = reading_places(b, written, readings)
    rows = list(zip(readings, places, ids, strict=True))
    claims = [freshness_claim(b, u, place, c, i) for (u, c), place, i in rows]
    notes = [moved_note(written, u, i, place[0]) for (u, _), place, i in rows]
    moved = [n for n in notes if n is not None]
    return with_findings(with_added(snap, *claims), NOTE_RULE, moved, b.origin)


# Constraints, orders and transitions.


def _state_cube(written: Written, states: tuple[StateOut, ...]):
    return cube({written.variables[v]: vs for v, vs in merged(states).items()})


def add_constraints(snap: Snapshot, b: Build, written: Written) -> Snapshot:
    """One domain constraint per constraint of the reply."""
    ids = new_ids(snap, "DomainConstraint", len(b.out.domain_constraints))
    records = [
        DomainConstraint(
            id=i,
            controller=b.controller,
            forbids=_state_cube(written, c.forbids),
            reason=c.reason.strip(),
            basis=basis_of(c.spans),
            evidence=evidence_of(c.spans),
            derived_from=b.origin,
        )
        for i, c in zip(ids, b.out.domain_constraints, strict=True)
    ]
    return with_added(snap, *records)


def add_orders(snap: Snapshot, b: Build, written: Written) -> Snapshot:
    """One value order per order of the reply."""
    ids = new_ids(snap, "ValueOrder", len(b.out.value_orders))
    records = [
        ValueOrder(
            id=i,
            variable=written.variables[o.variable_ref],
            ordered_values=tuple(dict.fromkeys(o.ordered_values)),
            scale=o.scale.strip(),
            basis=basis_of(o.spans),
            evidence=evidence_of(o.spans),
            derived_from=b.origin,
        )
        for i, o in zip(ids, b.out.value_orders, strict=True)
    ]
    return with_added(snap, *records)


def add_transitions(snap: Snapshot, b: Build, written: Written) -> Snapshot:
    """One action transition per transition of the reply."""
    ids = new_ids(snap, "ActionTransition", len(b.out.action_transitions))
    records = [
        ActionTransition(
            id=i,
            action=t.action_ref,
            requires_state=_state_cube(written, t.requires_state),
            produces=tuple(
                VarEffect(variable=written.variables[v], values=vs)
                for v, vs in sorted(merged(t.produces).items())
            ),
            precedes=tuple(dict.fromkeys(t.precedes)),
            terminal=t.terminal,
            deadline_after=tuple(dict.fromkeys(t.deadline_after)),
            basis=basis_of(t.spans),
            evidence=evidence_of(t.spans),
            derived_from=b.origin,
        )
        for i, t in zip(ids, b.out.action_transitions, strict=True)
    ]
    return with_added(snap, *records)


def add_structure(snap: Snapshot, b: Build, written: Written) -> Snapshot:
    snap = add_constraints(snap, b, written)
    snap = add_orders(snap, b, written)
    return add_transitions(snap, b, written)


def structure_gaps(
    controller: str, problems: tuple[str, ...]
) -> list[tuple[tuple[str, ...], str]]:
    """A note when the constraints, orders and transitions of a reply stayed
    invalid after every correction and were left out."""
    if not problems:
        return []
    return [
        (
            (controller,),
            f"The constraints, value orders and action transitions of {controller} "
            f"were left out, as they stayed invalid: {'; '.join(problems)}",
        )
    ]


def checked_structure(
    snap: Snapshot, controller: str, out: Stage3ProcessModelOutput
) -> tuple[Stage3ProcessModelOutput, tuple[str, ...]]:
    """The reply, with its constraints, orders and transitions left out when any
    is invalid, and the problems that led to it."""
    actions = frozenset(a.id for a in snap.control_actions)
    events = actions | {i.id for i in snap.information_items}
    own = actions_issued_by(snap, controller)
    problems = structure_problems(out, controller, own, (actions, events))
    return (without_structure(out) if problems else out), problems


# Loop assessments and gaps.


def update_flows(b: Build) -> dict[str, tuple[str, ...]]:
    """The flows of the flow-backed updates of each belief, sorted."""
    found: dict[str, set[str]] = {}
    for u in flow_backed(b):
        found.setdefault(u.belief_ref, set()).add(u.flow_ref or "")
    return {belief: tuple(sorted(flows)) for belief, flows in found.items()}


def add_loops(snap: Snapshot, b: Build, written: Written) -> Snapshot:
    """One observability assessment per loop assessment of the reply. A loop
    the reply calls adequate lists the flows of its updates."""
    flows = update_flows(b)
    variables = {o.temp_id: written.variables[o.variable_ref] for o in b.out.beliefs}
    ids = new_ids(snap, "LoopConditionAssessment", len(b.out.loop_assessments))
    records = [
        LoopConditionAssessment(
            id=i,
            variable=variables[a.belief_ref],
            condition="observability",
            satisfied_by=flows.get(a.belief_ref, ()) if a.status == "adequate" else (),
            status=LOOP_STATUS[a.status],
            evidence=evidence_of(a.spans),
            derived_from=b.origin,
        )
        for i, a in zip(ids, b.out.loop_assessments, strict=True)
    ]
    return with_added(snap, *records)


def unrefreshed(b: Build) -> set[str]:
    """The temp ids of the beliefs that no flow-backed update refreshes or whose
    loop the reply calls missing or unstated."""
    updated = {u.belief_ref for u in flow_backed(b)}
    weak = {
        a.belief_ref
        for a in b.out.loop_assessments
        if a.status in ("missing", "unstated")
    }
    return {o.temp_id for o in b.out.beliefs} - (updated - weak)


def belief_gaps(b: Build, written: Written) -> list[tuple[tuple[str, ...], str]]:
    """A gap for each belief in `unrefreshed`, reported once."""
    needy = unrefreshed(b)
    names = {v.temp_id: v.name for v in b.out.variables}
    return [
        (
            (written.beliefs[o.temp_id][0],),
            f"{b.controller} has no documented way to keep its belief about "
            f"'{names[o.variable_ref]}' up to date.",
        )
        for o in b.out.beliefs
        if o.temp_id in needy
    ]


def profile_gaps(b: Build) -> list[tuple[tuple[str, ...], str]]:
    profile = b.out.controller_profile
    rows = [
        name
        for name in ("algorithm", "process_model", "inputs", "outputs")
        if getattr(profile, name).evidence_status in UNDOCUMENTED
    ]
    if not rows:
        return []
    return [
        (
            (b.controller,),
            f"The sources leave {', '.join(rows)} of {b.controller} undocumented.",
        )
    ]


def name_gaps(
    raw: Stage3ProcessModelOutput, written: Written
) -> list[tuple[tuple[str, ...], str]]:
    """A note for each variable whose name lost a value list; the answer keeps
    the name as the reply gave it."""
    return [
        (
            (written.variables[v.temp_id],),
            f"The name of variable {written.variables[v.temp_id]} was cleaned from "
            f"'{v.name.strip()}' to '{name}': a trailing list of values is a "
            "domain, not part of the name.",
        )
        for v, name in zip(raw.variables, cleaned_names(raw), strict=True)
        if v.temp_id in written.variables and name != v.name.strip()
    ]


def untyped_gaps(b: Build, written: Written) -> list[tuple[tuple[str, ...], str]]:
    """A gap for each belief whose readings kept their cadences in the
    statements, so no conflict between them could be computed."""
    return [
        (
            (written.beliefs[belief][0],),
            f"The readings of {b.controller} for belief {written.beliefs[belief][0]} "
            f"cite {', '.join(spans)} and state their cadences in words only; the "
            "cadences stayed untyped after the correction, so no conflict between "
            "them could be computed.",
        )
        for belief, spans in untyped_groups(b.out)
    ]


def unbacked_gaps(
    controller: str,
    raw: Stage3ProcessModelOutput,
    flows: tuple[str, ...],
    written: Written,
) -> list[tuple[tuple[str, ...], str]]:
    """A gap for each update that named no listed flow and was kept as unstated."""
    gone = set(unbacked_updates(raw, flows))
    return [
        (
            (written.beliefs[u.belief_ref][0],),
            f"{controller} named no listed flow for belief "
            f"{written.beliefs[u.belief_ref][0]}, so the update that tells it is "
            "recorded as unstated.",
        )
        for u in raw.belief_updates
        if u.temp_id in gone and u.belief_ref in written.beliefs
    ]


# One controller, and the run.


def answer_ref(snap: Snapshot, key: QuestionKey) -> tuple[ProvenanceRef, ...]:
    answer = next(a for a in snap.answers if a.question == key)
    return (ProvenanceRef(kind="answer", ref=answer.id, rev=0),)


def write_controller(snap: Snapshot, result: CallResult, limits: Limits) -> Snapshot:
    """The records of one controller's reply, or one finding when it failed."""
    controller = result.call.subjects[0]
    if not isinstance(result.output, Stage3ProcessModelOutput):
        message = f"The process model of {controller} was not obtained: {result.reason}"
        return with_findings(snap, PROCESS_MODEL_RULE, [((controller,), message)], ())
    flows = flows_of(snap, controller)
    merged_out = consolidate(demoted(result.output, flows), limits.dedup_jaccard)
    out, bad = checked_structure(snap, controller, merged_out)
    b = Build(controller, out, answer_ref(snap, result.call.key))
    snap, variables = add_variables(snap, b)
    snap, beliefs = add_beliefs(snap, b, variables)
    snap, updates = add_updates(snap, b, beliefs)
    written = Written(variables, beliefs, updates)
    snap = add_claims(snap, b, written)
    snap = add_loops(snap, b, written)
    snap = add_structure(snap, b, written)
    snap = with_findings(
        snap, STRUCTURE_RULE, structure_gaps(controller, bad), b.origin
    )
    gaps = [*belief_gaps(b, written), *profile_gaps(b)]
    snap = with_findings(snap, GAP_RULE, gaps, b.origin)
    snap = with_findings(snap, UNTYPED_RULE, untyped_gaps(b, written), b.origin)
    unbacked = unbacked_gaps(controller, result.output, flows, written)
    snap = with_findings(snap, UNBACKED_RULE, unbacked, b.origin)
    return with_findings(snap, NAME_RULE, name_gaps(result.output, written), b.origin)


# Coordination.


def coordination_records(
    snap: Snapshot, out: Stage3CoordinationOutput, origin: tuple[ProvenanceRef, ...]
) -> Snapshot:
    """One assessment for each distinct (kind, subjects) of the reply, in reply
    order, and a finding for each one the reply calls inconsistent."""
    chosen = {}
    for a in out.assessments:
        chosen.setdefault((a.subject_kind, tuple(sorted(set(a.subject_refs)))), a)
    picked = tuple(chosen.items())
    ids = new_ids(snap, "CoordinationAssessment", len(picked))
    records = [
        CoordinationAssessment(
            id=i,
            subject_kind=kind,
            subjects=subjects,
            answer=a.answer,
            reason=a.reason,
            evidence=evidence_of(a.spans),
            derived_from=origin,
        )
        for i, ((kind, subjects), a) in zip(ids, picked, strict=True)
    ]
    gaps = [
        (subjects, f"{kind} {', '.join(subjects)} is inconsistent: {a.reason}")
        for (kind, subjects), a in picked
        if a.answer == "inconsistent"
    ]
    return with_findings(with_added(snap, *records), INCONSISTENT_RULE, gaps, origin)


def split_single_controller(
    out: Stage3CoordinationOutput, holders: Mapping[str, frozenset[str]]
) -> tuple[Stage3CoordinationOutput, tuple[CoordinationAssessmentOut, ...]]:
    """The reply without the assessments of a cross-controller kind that name
    records of fewer than two controllers, and those assessments."""
    dropped = tuple(a for a in out.assessments if single_controller(a, holders))
    kept = tuple(a for a in out.assessments if not single_controller(a, holders))
    return out.model_copy(update={"assessments": kept}), dropped


def dropped_notes(
    dropped: tuple[CoordinationAssessmentOut, ...],
) -> list[tuple[tuple[str, ...], str]]:
    """A note for each assessment left out; the answer keeps it as given."""
    return [
        (
            tuple(sorted(set(a.subject_refs))),
            f"The coordination reply gave a {a.subject_kind} assessment "
            f"({a.answer}) over records that belong to fewer than two "
            f"controllers, so no record was made of it: {a.reason}",
        )
        for a in dropped
    ]


async def coordinate(
    snap: Snapshot, ctx: StageContext, controllers: tuple[str, ...]
) -> Snapshot:
    """The coordination call, when there are several controllers to compare."""
    if not needs_coordination(controllers):
        return snap
    system, user = coordination_prompt(snap, controllers)
    key = QuestionKey(action="stage3_coordination", subject="doc-use-case", scope="")
    call = Call(key, system, user, Stage3CoordinationOutput, controllers)
    known = {r.id for r in all_records(snap)}
    spans = {s.id for s in snap.spans}
    holders = controllers_by_ref(snap, controllers)
    result = await ask(
        ctx,
        call,
        coordination_check(known, spans, holders),
        coordination_check(known, spans, holders, final=True),
    )
    snap = record_calls(snap, [result])
    if not isinstance(result.output, Stage3CoordinationOutput):
        message = f"The coordination check was not obtained: {result.reason}"
        return with_findings(snap, GAP_RULE, [(controllers, message)], ())
    origin = answer_ref(snap, key)
    kept, dropped = split_single_controller(result.output, holders)
    snap = coordination_records(snap, kept, origin)
    return with_findings(snap, DROPPED_RULE, dropped_notes(dropped), origin)


# The run.


def process_model_call(snap: Snapshot, controller: str, limits: Limits) -> Call:
    system, user = process_model_prompt(snap, controller, limits)
    key = QuestionKey(action="stage3_process_model", subject=controller, scope="")
    return Call(key, system, user, Stage3ProcessModelOutput, (controller,))


async def run(snap: Snapshot, ctx: StageContext) -> Snapshot:
    """Return `snap` with the tables of stage 3 filled."""
    controllers = controllers_of(snap)
    calls = [process_model_call(snap, c, ctx.limits) for c in controllers]
    frames = [frame_of(snap, c, ctx.limits) for c in controllers]
    results = await asyncio.gather(
        *(
            ask(ctx, c, process_model_check(f), process_model_check(f, final=True))
            for c, f in zip(calls, frames, strict=True)
        )
    )
    ordered = sorted(results, key=lambda r: r.call.key.text())
    snap = record_calls(snap, ordered)
    for result in ordered:
        snap = write_controller(snap, result, ctx.limits)
    snap = await coordinate(snap, ctx, controllers)
    snap, moved, widened, folded = consolidate_freshness(snap)
    snap = with_findings(snap, NOTE_RULE, moved, ())
    snap = with_findings(snap, WIDENED_RULE, widened, ())
    snap = with_findings(snap, FOLDED_RULE, folded, ())
    return with_added(snap, *find_conflicts(snap))


STAGE = StageSpec(
    number=3, name="stage3_process_models", run=run, checkpoint=has_open_conflicts
)
