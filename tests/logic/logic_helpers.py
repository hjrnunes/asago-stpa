"""Builders for claims, answers and snapshots, shared by the logic tests."""

import hashlib
from collections.abc import Iterable, Mapping

from asago_stpa.ids import next_ids
from asago_stpa.logic.judgements import CellAssessment
from asago_stpa.logic.render import Names
from asago_stpa.model.base import (
    Cube,
    Duration,
    EvidenceRef,
    ProvenanceRef,
    QuestionDeps,
    Record,
    cube,
    references,
)
from asago_stpa.model.claims import (
    AuthorityValue,
    Claim,
    ClaimConflict,
    ClaimResolution,
    ClaimScope,
    ClaimValue,
    DecisionRuleValue,
    EffectValue,
    EventRef,
    FreshnessValue,
    ImplementationValue,
)
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.inputs import AnalysisInput
from asago_stpa.model.ledger import Answer, DeterministicRun, Question, QuestionKey
from asago_stpa.model.snapshot import (
    Snapshot,
    all_records,
    get,
    with_added,
    with_replaced,
)
from asago_stpa.model.structure import (
    Belief,
    BeliefCondition,
    ControlAction,
    ControlFlow,
    DecisionCondition,
    InputCondition,
    ResponsibilityAllocation,
    Variable,
)
from asago_stpa.model.ucas import (
    UCA,
    ContextTable,
    ControlConflict,
    DurationSpec,
    FunctionJudgement,
    RegionJudgement,
    TimingSpec,
)


def claim(
    subject: str,
    attribute: str,
    *,
    items: Iterable[str],
    value: ClaimValue,
    polarity: str = "asserts",
    conditions: Cube | DecisionCondition | None = None,
    exhaustive: bool = False,
    basis: str = "source",
    rationale: str | None = None,
    claim_id: str = "CL-1",
) -> Claim:
    """A valid claim that cites one span.

    A basis other than `source` needs a rationale.
    """
    return Claim(
        id=claim_id,
        subject=subject,
        attribute=attribute,
        scope=ClaimScope(
            items=frozenset(items), conditions=conditions, exhaustive=exhaustive
        ),
        polarity=polarity,
        value=value,
        basis=basis,
        evidence=(EvidenceRef(kind="span", ref="SP-1"),),
        rationale=rationale,
    )


def auth(level: str, observation: str = "measures") -> AuthorityValue:
    return AuthorityValue(kind="authority", level=level, observation=observation)


def rule(outcome: str) -> DecisionRuleValue:
    return DecisionRuleValue(kind="decision_rule", outcome=outcome)


def effect(result: str, **fields) -> EffectValue:
    return EffectValue(kind="effect", result=result, **fields)


def impl(implementation: str) -> ImplementationValue:
    return ImplementationValue(kind="implementation", implementation=implementation)


def dur(amount: int, unit: str) -> Duration:
    return Duration(amount=amount, unit=unit)


def fv(**fields) -> FreshnessValue:
    """A freshness value that specifies nothing but its validity point."""
    base = {
        "max_observation_age": None,
        "update_guarantee": "unknown",
        "update_interval": None,
        "invalidating_events": None,
        "validity_point": "effect",
        "allowable_age": None,
        "event_window": "unknown",
        "revalidation": "unknown",
    }
    return FreshnessValue(kind="freshness", **(base | fields))


def dcond(
    beliefs: dict[str, Iterable[str]] | None = None,
    inputs: Iterable[tuple[str, str]] = (),
) -> DecisionCondition:
    """A decision condition from belief values and (flow, state) pairs."""
    return DecisionCondition(
        beliefs=tuple(
            BeliefCondition(belief=belief, values=frozenset(values))
            for belief, values in sorted((beliefs or {}).items())
        ),
        inputs=tuple(
            InputCondition(flow=flow, state=state, label=None) for flow, state in inputs
        ),
    )


def freshness_claim(
    claim_id: str, amount: int, unit: str, subject: str = "BU-1", **fields
) -> Claim:
    """A freshness claim whose only specified field is its update interval.

    Two such claims on one subject clash unless their intervals can be equal.
    """
    return claim(
        subject,
        "freshness",
        items={subject},
        value=fv(update_interval=dur(amount, unit)),
        claim_id=claim_id,
        **fields,
    )


def effect_claim(claim_id: str, result: str, subject: str = "CF-1") -> Claim:
    """An effect claim; two of them with different results clash."""
    return claim(
        subject, "effect", items={subject}, value=effect(result), claim_id=claim_id
    )


def snap_with(base: AnalysisInput, *records: Record) -> Snapshot:
    """An empty snapshot over `base` that holds `records`."""
    return with_added(Snapshot(input=base), *records)


def resolution(
    snap: Snapshot,
    outcome: str,
    *,
    keep: Iterable[str] = (),
    conflict: str = "CCF-1",
    new_claims: Iterable[Claim] = (),
    against_revs: Iterable[int] | None = None,
    resolution_id: str | None = None,
) -> ClaimResolution:
    """A resolution of `conflict` by `maria`, made against its current claims.

    `against_revs` replaces the revision of each claim, in order, to build a
    resolution made for an older state.
    """
    against = get(snap, conflict).claims
    if against_revs is not None:
        against = tuple(
            (claim_id, rev)
            for (claim_id, _), rev in zip(against, against_revs, strict=True)
        )
    if resolution_id is None:
        held = (item.id for item in snap.claim_resolutions)
        resolution_id = next_ids(held, "RES", 1)[0]
    return ClaimResolution(
        id=resolution_id,
        conflict=conflict,
        against=against,
        outcome=outcome,
        keep=tuple(keep),
        new_claims=tuple(new_claims),
        reason="the owner confirmed it",
        resolved_by="maria",
    )


def freshness_conflict(
    conflict_id: str, *claim_ids: str, subject: str = "BU-1"
) -> ClaimConflict:
    """An open conflict on a subject's freshness over claims at revision 0."""
    return ClaimConflict(
        id=conflict_id,
        subject=subject,
        attribute="freshness",
        claims=tuple((claim_id, 0) for claim_id in claim_ids),
        overlap=ClaimScope(items=frozenset({subject})),
        rule="single_valued",
    )


# Provenance, answers and questions.


def ref(kind: str, target: str, rev: int = 0) -> ProvenanceRef:
    """A provenance reference of one kind to `target` at `rev`."""
    return ProvenanceRef(kind=kind, ref=target, rev=rev)


def revised(snap: Snapshot, item_id: str, **update: object) -> Snapshot:
    """`snap` with `item_id` one revision later and `update` applied to it."""
    item = get(snap, item_id)
    return with_replaced(snap, item.model_copy(update={"rev": item.rev + 1, **update}))


def derive(snap: Snapshot, item_id: str, *refs: ProvenanceRef) -> Snapshot:
    """`snap` with `item_id` one revision later and derived from `refs`."""
    return revised(snap, item_id, derived_from=tuple(refs))


def derived_from_answer(item: Record, answer_id: str) -> Record:
    """A copy of `item` that cites one answer at revision 0."""
    return item.model_copy(update={"derived_from": (ref("answer", answer_id),)})


def key(
    action: str = "assess_authority", subject: str = "BU-1", scope: str = "claims"
) -> QuestionKey:
    """A question key; the default names the authority question on `BU-1`."""
    return QuestionKey(action=action, subject=subject, scope=scope)


def deps_v(version: int) -> QuestionDeps:
    """Dependencies that differ from every other version in one source digest."""
    return QuestionDeps(sources=(("doc-use-case", f"digest-{version}"),))


def answer_record(
    answer_id: str, question: QuestionKey, premises: QuestionDeps
) -> Answer:
    """An accepted answer to `question`, bound against `premises`."""
    return Answer(
        id=answer_id,
        question=question,
        request_id="req-1",
        content_digest="digest",
        payload_json="{}",
        premises=premises,
    )


def question_row(
    question: QuestionKey,
    deps: QuestionDeps,
    *,
    status: str = "answered",
    answer: str | None = None,
    subjects: Iterable[str] = ("BU-1",),
) -> Question:
    """A ledger entry for `question`."""
    return Question(
        key=question,
        status=status,
        deps=deps,
        subjects=tuple(subjects),
        template_hash="hash-1",
        answer=answer,
    )


def with_questions(snap: Snapshot, *questions: Question) -> Snapshot:
    """`snap` with `questions` as its whole ledger."""
    return snap.model_copy(update={"questions": questions})


def question_changed(
    snap: Snapshot, question: QuestionKey, **update: object
) -> Snapshot:
    """`snap` with the ledger entry for `question` changed by `update`."""
    return with_questions(
        snap,
        *(
            row.model_copy(update=update) if row.key == question else row
            for row in snap.questions
        ),
    )


def row_of(snap: Snapshot, action: str, subject: str) -> Question:
    """The one ledger entry for `action` on `subject`, whatever its scope."""
    (row,) = (
        q for q in snap.questions if q.key.action == action and q.key.subject == subject
    )
    return row


def status_of(snap: Snapshot, action: str, subject: str) -> str:
    """The status of the one ledger entry for `action` on `subject`."""
    return row_of(snap, action, subject).status


def finding_record(
    finding_id: str,
    status: str = "open",
    deps: QuestionDeps | None = None,
    rule: str = "uca.functional_conflict",
) -> Finding:
    """A finding of `rule` that read `deps`; its kind is the rule's own."""
    kind = next(item.kind for item in RULES if item.name == rule)
    return Finding(
        id=finding_id,
        rule=rule,
        kind=kind,
        severity="warning",
        subjects=("UCA-1",),
        dependencies=QuestionDeps() if deps is None else deps,
        status=status,
        message="Two actions can fight over one process.",
    )


def finding_status(snap: Snapshot, rule: str) -> str:
    """The status of the one finding of `rule`."""
    (row,) = (f for f in snap.findings if f.rule == rule)
    return row.status


def run_record(
    run_id: str, subject: str, deps: QuestionDeps, input_digest: str
) -> DeterministicRun:
    """A deterministic run on `subject` that read `deps`."""
    return DeterministicRun(
        id=run_id,
        action="check_structure",
        subject=subject,
        deps=deps,
        input_digest=input_digest,
        outcome="no_output",
        outputs=(),
        findings=(),
    )


# Reference edges.


def make_unavailable(snap: Snapshot, target_id: str) -> Snapshot:
    """`snap` with `target_id` unavailable and nothing else changed.

    The target moves one revision later and cites its own previous revision,
    which no longer matches, so it is stale without any other record being so.
    """
    previous = ref("record", target_id, get(snap, target_id).rev)
    return derive(snap, target_id, previous)


def reference_pairs(snap: Snapshot) -> tuple[tuple[Record, str, str], ...]:
    """Each (record, path, target) where the target is another record of `snap`."""
    held = {record.id for record in all_records(snap)}
    return tuple(
        (record, path, target)
        for record in all_records(snap)
        for path, target in references(record)
        if target in held and target != record.id
    )


def one_reference_per_type(snap: Snapshot) -> tuple[tuple[Record, str], ...]:
    """The first (record, target) pair of each record type that has one."""
    first: dict[type, tuple[Record, str]] = {}
    for record, _, target in reference_pairs(snap):
        first.setdefault(type(record), (record, target))
    return tuple(first.values())


# Structure records and edits.

EVIDENCE = (EvidenceRef(kind="span", ref="SP-1"),)


def allocation(
    allocation_id: str, responsibility: str, holder: str, share: str = "shared"
) -> ResponsibilityAllocation:
    """An allocation of `responsibility` to the entity `holder`."""
    return ResponsibilityAllocation(
        id=allocation_id,
        responsibility=responsibility,
        holder=holder,
        share=share,
        basis="source",
        evidence=EVIDENCE,
    )


def variable(
    variable_id: str, subject: str, computed_from: Iterable[str] = ()
) -> Variable:
    """A variable of the entity `subject`, computed from `computed_from`."""
    return Variable(
        id=variable_id,
        subject=subject,
        name=f"state {variable_id}",
        computed_from_variables=tuple(computed_from),
        temporal_scope=None,
        basis="source",
        evidence=EVIDENCE,
    )


def belief(
    belief_id: str,
    holder: str,
    represents: Iterable[str],
    category: str = "current_states_and_modes",
) -> Belief:
    """A belief of the responsibility `holder` that represents variables."""
    return Belief(
        id=belief_id,
        holder=holder,
        represents=tuple(represents),
        category=category,
        basis="source",
        evidence=EVIDENCE,
    )


def control_action(
    action_id: str, issuer: str | None, *, confirmed: bool = True
) -> ControlAction:
    """A discrete control action issued by the responsibility `issuer`."""
    return ControlAction(
        id=action_id,
        issuers=() if issuer is None else (issuer,),
        label=f"act {action_id}",
        params=(),
        temporality="discrete",
        is_stop_command=False,
        role="required",
        basis="source",
        evidence=EVIDENCE,
        confirmed=confirmed,
    )


def control_flow(
    flow_id: str, action_id: str, recipient: object, via: object = ()
) -> ControlFlow:
    """A control flow that carries `action_id` to `recipient` through `via`."""
    return ControlFlow(
        id=flow_id,
        action=action_id,
        recipient=recipient,
        via=via,
        role="required",
        basis="source",
        evidence=EVIDENCE,
    )


def drop_hypothetical(snap: Snapshot) -> Snapshot:
    """`snap` with the hypothetical grant and its rationale cut from every
    adversary assumption, so only the cited access claims remain."""
    return with_replaced(
        snap,
        *(
            item.model_copy(
                update={"rev": item.rev + 1, "hypothetical": None, "rationale": None}
            )
            for item in snap.adversary_assumptions
        ),
    )


# Context tables, judgements and cells.

# The payments table: is the supplier known, is the invoice under the delegated
# amount, has the owner approved it.
PAY_COLUMNS = (
    ("X-1", ("yes", "no")),
    ("X-2", ("yes", "no")),
    ("X-3", ("yes", "no")),
)


def late(bound: str) -> TimingSpec:
    """A `later_than` timing against the change of `X-6`, bounded by `bound`."""
    return TimingSpec(
        reference=EventRef(kind="state_change", ref="X-6"),
        relation="later_than",
        bound=bound,
        bound_status="specified",
    )


def _handle(prefix: str, *parts: object) -> str:
    """A stable id for a judgement built from its arguments alone."""
    digest = hashlib.sha256(repr(parts).encode()).hexdigest()
    return f"{prefix}-{int(digest[:6], 16)}"


def region(
    verdict: str,
    cube_map: Mapping[str, Iterable[str]],
    vulns: Iterable[str],
    type: str = "provided",
    timing: TimingSpec | None = None,
    *,
    duration: DurationSpec | None = None,
    parameter: str | None = None,
    assumptions: Iterable[str] = (),
    rid: str | None = None,
) -> RegionJudgement:
    """A region judgement of `CA-1` on table `CT-1`.

    Without `rid` the id comes from the arguments, so equal arguments give equal
    judgements.
    """
    shape = (verdict, sorted(cube_map.items()), tuple(vulns), type, timing)
    return RegionJudgement(
        id=rid or _handle("RJ", shape, duration, parameter, tuple(assumptions)),
        action="CA-1",
        table="CT-1",
        type=type,
        cube=cube(cube_map),
        parameter=parameter,
        timing=timing,
        duration=duration,
        verdict=verdict,
        vulnerabilities=tuple(vulns),
        scope_assumptions=tuple(assumptions),
        rationale="the owner said so",
    )


def needs(
    cube_map: Mapping[str, Iterable[str]],
    functions: Iterable[str] = ("F-1",),
    verdict: str = "needed",
    fid: str | None = None,
) -> FunctionJudgement:
    """A function judgement of `CA-1` on table `CT-1`."""
    held = tuple(functions)
    return FunctionJudgement(
        id=fid or _handle("FJ", sorted(cube_map.items()), held, verdict),
        action="CA-1",
        table="CT-1",
        cube=cube(cube_map),
        functions=held,
        verdict=verdict,
        rationale="the delegation says so",
    )


def cells_with(
    table: ContextTable,
    hazardous: Iterable[str] = (),
    excluded: Iterable[str] = (),
    unresolved: Iterable[str] = (),
    unassessed: Iterable[str] = (),
    *,
    type: str = "provided",
    vulnerability: str = "V-1",
    partition: str = "",
) -> tuple[CellAssessment, ...]:
    """One cell per row key given, with the verdict of the group it is in.

    A row key joins a row's values with `|`. Cells come hazardous first, then
    excluded, unresolved and unassessed, and each group by row key.
    """
    groups = (
        ("hazardous", hazardous),
        ("excluded", excluded),
        ("unresolved", unresolved),
        ("unassessed", unassessed),
    )
    keys = [(verdict, key) for verdict, rows in groups for key in sorted(rows)]
    return tuple(
        CellAssessment(
            id=f"CEL-{n}",
            action=table.action,
            table=table.id,
            type=type,
            row=key,
            vulnerability=vulnerability,
            partition=partition,
            verdict=verdict,
            from_judgements=(),
        )
        for n, (verdict, key) in enumerate(keys, 1)
    )


def cell(
    cells: Iterable[CellAssessment],
    row: str,
    vulnerability: str,
    type: str = "provided",
) -> CellAssessment:
    """The one cell of `row` for `vulnerability` and `type`."""
    (found,) = (
        c
        for c in cells
        if c.row == row and c.vulnerability == vulnerability and c.type == type
    )
    return found


# Unsafe control actions and the names that render them.

# The words for the payments action when the owner has not approved the invoice.
N = Names(
    controller="Ledger Assistant",
    action="pay invoice",
    context="Maria has not approved",
)


def uca(uca_type: str, **fields) -> UCA:
    """A UCA of `CA-1` in the context where `X-3` is `no`.

    `fields` replace the defaults, which leave the parameter, timing and
    duration unset. `defaults_for` gives the ones a type needs.
    """
    base = {
        "id": "UCA-1",
        "action": "CA-1",
        "type": uca_type,
        "context": cube({"X-3": ["no"]}),
        "parameter": None,
        "timing": None,
        "duration": None,
        "vulnerabilities": ("V-1",),
        "from_judgements": ("RJ-1",),
    }
    return UCA(**(base | fields))


def defaults_for(uca_type: str) -> dict[str, TimingSpec | DurationSpec]:
    """The timing or duration a UCA of `uca_type` needs; empty for the others.

    The bounds are mixed on purpose: some are specified and some unresolved.
    """
    overdue = EventRef(kind="state_change", ref="X-6")
    return {
        "too_early": {
            "timing": TimingSpec(
                reference=overdue,
                relation="before",
                bound=None,
                bound_status="unresolved",
            )
        },
        "too_late": {
            "timing": TimingSpec(
                reference=overdue,
                relation="later_than",
                bound="1 day",
                bound_status="specified",
            )
        },
        "out_of_order": {
            "timing": TimingSpec(
                reference=EventRef(kind="action", ref="CA-2"),
                relation="out_of_order_with",
                bound=None,
                bound_status="unresolved",
            )
        },
        "stopped_too_soon": {
            "duration": DurationSpec(
                relation="stopped_before",
                reference=overdue,
                bound=None,
                bound_status="unresolved",
            )
        },
        "applied_too_long": {
            "duration": DurationSpec(
                relation="continued_after",
                reference=None,
                bound="2 hours",
                bound_status="specified",
            )
        },
    }.get(uca_type, {})


# Context tables, the runs that read them and the conflicts the runs found.


def plain_table(table_id: str, action: str = "CA-1") -> ContextTable:
    """A table of `action` with one variable of two values."""
    return ContextTable(
        id=table_id,
        action=action,
        columns=(("X-1", ("yes", "no")),),
        rows=(("yes",), ("no",)),
        coverage="exhaustive",
    )


def conflict_run(run_id: str, *read: str) -> DeterministicRun:
    """A run of the conflict check that read the records `read`, at revision 0."""
    return DeterministicRun(
        id=run_id,
        action="check_control_conflicts",
        subject="CA-1",
        deps=QuestionDeps(records=tuple((item, 0) for item in read)),
        input_digest="digest",
        outcome="produced",
        outputs=(),
        findings=(),
    )


def conflict_citing(conflict_id: str, *cited: tuple[str, str]) -> ControlConflict:
    """A conflict of `CA-1` that cites each pair as (kind of reference, target)."""
    return ControlConflict(
        id=conflict_id,
        derived_from=tuple(ref(kind, target) for kind, target in cited),
        kind="act_and_inaction",
        action="CA-1",
        context=cube({"X-1": ["no"]}),
        vulnerabilities=("V-1",),
        functions=(),
    )


def offered(handoff) -> tuple[str, ...]:
    """The refined scenarios a handoff offers, whichever group holds them."""
    return tuple(
        sorted((*handoff.agent_testable_scenarios, *handoff.downstream_fault_scenarios))
    )


def offered_split(split) -> tuple[str, ...]:
    return tuple(sorted((*split.agent_testable, *split.downstream_fault)))
