"""Stage 2: the control structure in two calls and a set of deterministic gates.

The build call lists entities, responsibilities and control actions. Code merges
the entities into a registry, enforces the tool-role invariant and the zero-orphan
tool gate (one targeted correction, then a finding) and merges control actions by
natural key. The review call adds records and the feedback and enforcement
assessments; it never renames. `logic/trace.py` runs once over the result.
"""

import hashlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from pydantic import BaseModel

from asago_stpa.logic.trace import risk_branches
from asago_stpa.model.base import EvidenceRef, ProvenanceRef, QuestionDeps
from asago_stpa.model.ledger import DeterministicRun, QuestionKey
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import (
    ConstraintActionAssessment,
    ControlAction,
    ControlFlow,
    Entity,
    InformationFlow,
    InformationItem,
    Param,
    Responsibility,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
)
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.calls import Call, CallResult, ask, record_calls
from asago_stpa.pipeline.prompts import s2 as prompts
from asago_stpa.pipeline.schemas.s2 import (
    ConstraintAssessmentOut,
    ControlActionOut,
    InformationFlowOut,
    Stage2AdditionsOut,
    Stage2BuildOutput,
    Stage2ReviewOutput,
)
from asago_stpa.pipeline.stage import StageContext, StageSpec
from asago_stpa.pipeline.stages.s1_purpose import give_up
from asago_stpa.pipeline.stages.s2_scope import (
    NO_SOURCE,
    lacks_agent_scope,
    scope_structure,
)
from asago_stpa.pipeline.validators import s2 as rules
from asago_stpa.pipeline.validators import s2_checks as checks
from asago_stpa.pipeline.validators.s1 import (
    Note,
    answer_of,
    basis_of,
    evidence_of,
    findings_of,
    provenance_of,
)
from asago_stpa.pipeline.validators.s2 import Frame

BUILD_KEY = QuestionKey(
    action="stage2_build_structure", subject="doc-use-case", scope=""
)
FIX_KEY = QuestionKey(
    action="stage2_build_structure", subject="doc-use-case", scope="fix"
)
REVIEW_KEY = QuestionKey(
    action="stage2_review_structure", subject="doc-use-case", scope=""
)
TRACE_ACTION = "trace_risk_branches"
EMPTY_REVIEW = Stage2ReviewOutput(
    additions=Stage2AdditionsOut(
        responsibilities=(), responsibility_constraints=(), control_actions=()
    ),
    information_items=(),
    information_flows=(),
    constraint_assessments=(),
    review_notes=(),
)

Derived = tuple[ProvenanceRef, ...]
DerivedOf = Callable[[str], Derived]


@dataclass(frozen=True)
class Built:
    """The build calls and the structure they leave after the gates."""

    results: tuple[CallResult, ...]
    final: CallResult
    out: Stage2BuildOutput
    notes: tuple[Note, ...]


def role_of(spans: Sequence[str]) -> str:
    return "descriptive" if spans else "proposed"


def build_checker(frame: Frame, final: bool = False):
    def check(reply: BaseModel) -> tuple[str, ...]:
        return rules.build_problems(cast(Stage2BuildOutput, reply), frame, final)

    return check


def review_checker(frame: Frame, out: Stage2BuildOutput, final: bool = False):
    def check(reply: BaseModel) -> tuple[str, ...]:
        return rules.review_problems(cast(Stage2ReviewOutput, reply), out, frame, final)

    return check


async def build_structure(
    ctx: StageContext, snap: Snapshot, frame: Frame
) -> Built | None:
    """The build call, its one targeted correction and the repairs."""
    call = Call(
        BUILD_KEY, prompts.BUILD_SYSTEM, prompts.build_user(snap), Stage2BuildOutput
    )
    check, last = build_checker(frame), build_checker(frame, final=True)
    first = await ask(ctx, call, check, last)
    if first.output is None:
        give_up(ctx, first)
        return None
    results, final = (first,), first
    reply, swaps = rules.read_tool_names(cast(Stage2BuildOutput, first.output), frame)
    out = rules.registry(reply)
    problems = rules.gate_problems(out, frame)
    if problems:
        user = prompts.fix_user(call.user, reply.model_dump_json(), problems)
        fix = await ask(
            ctx, Call(FIX_KEY, call.system, user, Stage2BuildOutput), check, last
        )
        results = (first, fix)
        if fix.output is not None:
            final = fix
            reply, swaps = rules.read_tool_names(
                cast(Stage2BuildOutput, fix.output), frame
            )
            out = rules.registry(reply)
    out, notes = rules.repair(out, frame)
    return Built(results, final, out, (*swaps, *notes))


# Records.


def entity_records(out: Stage2BuildOutput, derived_of: DerivedOf) -> tuple[Entity, ...]:
    return tuple(
        Entity(
            id=e.temp_id,
            derived_from=derived_of(e.temp_id),
            name=e.name,
            kind=e.kind,
            in_boundary=e.in_boundary and e.kind != "external_service",
            role=role_of(e.spans),
            basis=basis_of(e.spans),
            evidence=evidence_of(e.spans),
        )
        for e in out.entities
    )


def responsibility_records(
    snap: Snapshot, out: Stage2BuildOutput, derived_of: DerivedOf
) -> tuple[Responsibility | ResponsibilityAllocation | ResponsibilityConstraint, ...]:
    """Responsibilities, their allocations and their constraints."""
    resps = tuple(
        Responsibility(
            id=r.temp_id,
            derived_from=derived_of(r.temp_id),
            statement=r.text,
            traces_to=r.constraint_refs,
            serves=(),
            role="required",
            basis=basis_of(r.spans),
            evidence=evidence_of(r.spans),
        )
        for r in out.responsibilities
    )
    alloc_ids = new_ids(snap, "ResponsibilityAllocation", len(out.responsibilities))
    allocations = tuple(
        ResponsibilityAllocation(
            id=i,
            derived_from=derived_of(r.temp_id),
            responsibility=r.temp_id,
            holder=r.holder_ref,
            share="sole",
            basis=basis_of(r.spans),
            evidence=evidence_of(r.spans),
        )
        for i, r in zip(alloc_ids, out.responsibilities, strict=True)
    )
    constraints = tuple(
        ResponsibilityConstraint(
            id=c.temp_id,
            derived_from=derived_of(c.temp_id),
            responsibility=c.responsibility_ref,
            statement=c.text,
            basis=basis_of(c.spans),
            evidence=evidence_of(c.spans),
        )
        for c in out.responsibility_constraints
    )
    return (*resps, *allocations, *constraints)


def params_of(snap: Snapshot, tool: str) -> tuple[Param, ...]:
    return tuple(
        Param(name=e.name, tool_arg=e.id)
        for e in snap.tool_elements
        if e.kind == "tool_arg" and e.tool == tool
    )


def declared_params(a: ControlActionOut) -> tuple[Param, ...]:
    return tuple(Param(name=p, tool_arg=None) for p in a.parameters)


def action_record(
    snap: Snapshot, a: ControlActionOut, tools: Mapping[str, str], derived: Derived
) -> ControlAction:
    tool = tools.get(a.tool_id) if a.tool_id else None
    proof = (EvidenceRef(kind="tool", ref=a.tool_id),) if a.tool_id else ()
    return ControlAction(
        id=a.temp_id,
        derived_from=derived,
        issuers=a.issuer_responsibility_refs,
        label=tool or a.label,
        params=params_of(snap, tool) if tool else declared_params(a),
        temporality="discrete",
        is_stop_command=False,
        role="descriptive" if a.tool_id else role_of(a.spans),
        basis="source" if a.tool_id else basis_of(a.spans),
        evidence=(*proof, *evidence_of(a.spans)),
        confirmed=bool(a.issuer_responsibility_refs),
        seeded_from=a.tool_id,
    )


def action_records(
    snap: Snapshot, out: Stage2BuildOutput, frame: Frame, derived_of: DerivedOf
) -> tuple[ControlAction | ControlFlow, ...]:
    """Control actions and the flow that carries each to its target."""
    actions = tuple(
        action_record(snap, a, frame.tools, derived_of(a.temp_id))
        for a in out.control_actions
    )
    flow_ids = new_ids(snap, "ControlFlow", len(out.control_actions))
    flows = tuple(
        ControlFlow(
            id=i,
            derived_from=derived_of(a.temp_id),
            action=a.temp_id,
            recipient=a.target_ref,
            via=(),
            role=role_of(a.spans),
            basis=basis_of(a.spans),
            evidence=evidence_of(a.spans),
        )
        for i, a in zip(flow_ids, out.control_actions, strict=True)
    )
    return (*actions, *flows)


def flow_basis(f: InformationFlowOut) -> str:
    if f.evidence_status == "evidenced" and f.spans:
        return "source"
    return (
        "inference" if f.evidence_status in ("evidenced", "inferred") else "assumption"
    )


def flow_records(
    snap: Snapshot, rev: Stage2ReviewOutput, derived: Derived
) -> tuple[InformationItem | InformationFlow, ...]:
    """Information items and flows. `describes` stays empty: variables arrive in
    stage 3, after this stage froze."""
    item_ids = new_ids(snap, "InformationItem", len(rev.information_items))
    named = dict(zip((i.temp_id for i in rev.information_items), item_ids, strict=True))
    items = tuple(
        InformationItem(
            id=named[i.temp_id], derived_from=derived, label=i.label, describes=()
        )
        for i in rev.information_items
    )
    flow_ids = new_ids(snap, "InformationFlow", len(rev.information_flows))
    flows = tuple(
        InformationFlow(
            id=i,
            derived_from=derived,
            item=named[f.item_ref],
            source=f.source_ref or NO_SOURCE,
            sink=f.sink_ref,
            role="descriptive" if f.evidence_status == "evidenced" else "proposed",
            basis=flow_basis(f),
            evidence=evidence_of(f.spans),
        )
        for i, f in zip(flow_ids, rev.information_flows, strict=True)
    )
    return (*items, *flows)


def chosen_assessments(
    rev: Stage2ReviewOutput, out: Stage2BuildOutput, renamed: rules.Renamed
) -> tuple[ConstraintAssessmentOut, ...]:
    first = {a.constraint_ref: a for a in reversed(rev.constraint_assessments)}
    served = rules.served_by(out)
    return tuple(
        rules.graded(a, served, renamed)
        for a in rev.constraint_assessments
        if first[a.constraint_ref] is a
    )


def assessment_records(
    snap: Snapshot,
    rev: Stage2ReviewOutput,
    renamed: rules.Renamed,
    derived: Derived,
    out: Stage2BuildOutput,
) -> tuple[ConstraintActionAssessment, ...]:
    """One assessment per constraint, the first the review gave."""
    chosen = chosen_assessments(rev, out, renamed)
    ids = new_ids(snap, "ConstraintActionAssessment", len(chosen))
    return tuple(
        ConstraintActionAssessment(
            id=i,
            derived_from=derived,
            constraint=a.constraint_ref,
            actions=union(renamed.of(r) for r in a.action_refs),
            status=a.status,
            reason=a.reason,
            evidence=evidence_of(a.spans),
        )
        for i, a in zip(ids, chosen, strict=True)
    )


def union(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


# Findings.


def tool_notes(out: Stage2BuildOutput, frame: Frame) -> tuple[Note, ...]:
    """Tools bound to nothing, and tools left unbound with a reason."""
    issued = {a.tool_id for a in out.control_actions if a.issuer_responsibility_refs}
    declared = tuple(
        Note(
            "structure.review_note",
            (u.tool_id,),
            f"Tool {frame.tools[u.tool_id]} is not bound to a control action: "
            f"{u.reason}",
        )
        for u in out.unbound_tools
        if u.tool_id not in issued
    )
    orphans = tuple(
        Note(
            "structure.tool_unbound",
            (t,),
            f"Tool {frame.tools[t]} is bound to no control action with an issuer "
            "and the reply gave no reason.",
        )
        for t in rules.orphan_tools(out, frame)
    )
    return (*declared, *orphans)


def compound_notes(out: Stage2BuildOutput) -> tuple[Note, ...]:
    """Compound non-tool actions the final attempt kept as the model wrote them."""
    return tuple(
        Note(
            "structure.review_note",
            (action_id,),
            f"Control action {action_id} ({label}) is compound: {why}. It is kept "
            "as written.",
        )
        for action_id, label, why in checks.compound_actions(out.control_actions)
    )


def assessment_notes(
    assessments: Iterable[ConstraintActionAssessment],
) -> tuple[Note, ...]:
    rule = {
        "no_action": "structure.constraint_unenforced",
        "not_assessable": "structure.enforcement_undocumented",
    }
    return tuple(
        Note(rule[a.status], (a.constraint,), a.reason)
        for a in assessments
        if a.status in rule
    )


def feedback_notes(
    out: Stage2BuildOutput, flows: Iterable[InformationFlow], gaps: Iterable[str]
) -> tuple[Note, ...]:
    """Controllers no information reaches, and flows the sources leave open."""
    return (*silent_controllers(out, flows), *open_flow_notes(out, gaps))


def silent_controllers(
    out: Stage2BuildOutput, flows: Iterable[InformationFlow]
) -> tuple[Note, ...]:
    fed = {f.sink for f in flows}
    holders = {r.holder_ref for r in out.responsibilities}
    return tuple(
        Note(
            "structure.feedback_undocumented",
            (e.temp_id,),
            f"No information flow reaches {e.name}, a controller: its feedback is "
            "not documented.",
        )
        for e in out.entities
        if e.temp_id in holders and e.temp_id not in fed
    )


def open_flow_notes(out: Stage2BuildOutput, gaps: Iterable[str]) -> tuple[Note, ...]:
    names = {e.temp_id: e.name for e in out.entities}
    return tuple(
        Note(
            "structure.feedback_undocumented",
            (sink,),
            f"An information flow to {names.get(sink, sink)} is {why} in the sources.",
        )
        for sink, why in gaps
    )


def flow_gaps(rev: Stage2ReviewOutput) -> tuple[tuple[str, str], ...]:
    why = {"unstated": "unstated", "stated_absent": "stated as absent"}
    return tuple(
        (f.sink_ref, why[f.evidence_status])
        for f in rev.information_flows
        if f.evidence_status in why
    )


def review_notes(rev: Stage2ReviewOutput) -> tuple[Note, ...]:
    return tuple(Note("structure.review_note", (), n.text) for n in rev.review_notes)


def trace_run(snap: Snapshot, finding_ids: tuple[str, ...]) -> DeterministicRun:
    """The one `logic/trace.py` run, recorded with a digest of the branches."""
    branches = risk_branches(snap)
    text = "\n".join(b.model_dump_json() for b in branches)
    (run_id,) = new_ids(snap, "DeterministicRun", 1)
    return DeterministicRun(
        id=run_id,
        action=TRACE_ACTION,
        subject="doc-use-case",
        deps=QuestionDeps(),
        input_digest=hashlib.sha256(text.encode()).hexdigest(),
        outcome="produced" if finding_ids else "no_output",
        outputs=(),
        findings=finding_ids,
    )


def untraced_notes(snap: Snapshot) -> tuple[Note, ...]:
    """Risks whose branch ends at the risk itself."""
    by_risk = {d.risk: d.id for d in snap.risk_dispositions}
    return tuple(
        Note(
            "risks.untraced",
            (by_risk[b.risk_id],),
            f"Risk {b.risk_id} reaches no loss in the structure.",
        )
        for b in risk_branches(snap)
        if len(b.path) == 1
        and b.status in ("open", "unresolved")
        and b.risk_id in by_risk
    )


# The stage.


async def review_structure(
    ctx: StageContext, snap: Snapshot, frame: Frame, out: Stage2BuildOutput
) -> CallResult:
    call = Call(
        REVIEW_KEY,
        prompts.REVIEW_SYSTEM,
        prompts.review_user(snap, out),
        Stage2ReviewOutput,
    )
    return await ask(
        ctx, call, review_checker(frame, out), review_checker(frame, out, final=True)
    )


def record_structure(
    snap: Snapshot,
    notes: tuple[Note, ...],
    numbered: Stage2BuildOutput,
    review: tuple[Stage2BuildOutput, Stage2ReviewOutput, rules.Renamed],
    derived: tuple[Derived, Derived],
) -> Snapshot:
    """Add every record of the stage and the notes that become findings."""
    out, rev, renamed = review
    frame = Frame.of(snap)
    added = frozenset(record_ids(out)) - frozenset(record_ids(numbered))

    def derived_of(record_id: str) -> Derived:
        return derived[1] if record_id in added else derived[0]

    snap = with_added(
        snap,
        *entity_records(out, derived_of),
        *responsibility_records(snap, out, derived_of),
        *action_records(snap, out, frame, derived_of),
    )
    snap = with_added(snap, *flow_records(snap, rev, derived[1]))
    assessments = assessment_records(snap, rev, renamed, derived[1], out)
    snap = with_added(snap, *assessments)
    notes = (
        *notes,
        *tool_notes(out, frame),
        *assessment_notes(assessments),
        *compound_notes(out),
        *review_notes(rev),
        *untraced_notes(snap),
    )
    snap = with_added(snap, *findings_of(snap, notes, derived[0]))
    traced = tuple(f.id for f in snap.findings if f.rule == "risks.untraced")
    return with_added(snap, trace_run(snap, traced))


def record_feedback(
    snap: Snapshot,
    out: Stage2BuildOutput,
    gaps: Iterable[tuple[str, str]],
    derived: Derived,
) -> Snapshot:
    """The feedback findings, decided on the flows that stand after the scope
    step, which can add a flow into an agent."""
    notes = feedback_notes(out, snap.information_flows, gaps)
    return with_added(snap, *findings_of(snap, notes, derived))


def record_ids(out: Stage2BuildOutput) -> tuple[str, ...]:
    return (
        *(r.temp_id for r in out.responsibilities),
        *(c.temp_id for c in out.responsibility_constraints),
        *(a.temp_id for a in out.control_actions),
    )


async def run(snap: Snapshot, ctx: StageContext) -> Snapshot:
    """Return `snap` with the tables of stage 2 filled."""
    frame = Frame.of(snap)
    built = await build_structure(ctx, snap, frame)
    if built is None:
        return snap
    numbered = rules.renumber(built.out, snap)
    review = await review_structure(ctx, snap, frame, numbered)
    if review.output is None and (ctx.meter.exhausted or ctx.meter.aborted is not None):
        return snap
    rev = cast(Stage2ReviewOutput, review.output) if review.output else EMPTY_REVIEW
    rev, swaps = rules.read_review_tool_names(rev, frame)
    out, renamed = rules.extend(numbered, rev.additions)
    out, renamed, merges = rules.merge_reply_actions(out, renamed)
    recorded = record_calls(snap, (*built.results, review))
    build_derived = provenance_of(answer_of(recorded, built.final.call.key))
    review_derived = provenance_of(answer_of(recorded, REVIEW_KEY)) or build_derived
    structured = record_structure(
        recorded,
        (*built.notes, *swaps, *merges),
        numbered,
        (out, rev, renamed),
        (build_derived, review_derived),
    )
    scoped = await scope_structure(ctx, structured)
    return record_feedback(scoped, out, flow_gaps(rev), build_derived)


STAGE = StageSpec(
    number=2, name="stage2_structure", run=run, checkpoint=lacks_agent_scope
)
