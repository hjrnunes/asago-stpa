"""Stage 1: one holistic purpose call, then the deterministic gates and merges.
A risk list longer than `RISK_DISPOSITION_BATCH_SIZE` takes the batched form of
`s1_dispositions`.

The call asks for the whole of Step 1. The reply must pass the reference checks
and the non-empty root gate (the call's own retries); a scope that contradicts
its losses gets one targeted correction. Natural-key duplicates are merged and the
soft caps applied before ids are allocated.
"""

from collections.abc import Sequence
from typing import cast

from pydantic import BaseModel

from asago_stpa.ids import constraint_id
from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.purpose import (
    Loss,
    RiskDisposition,
    Scope,
    Stakeholder,
    SystemConstraint,
    SystemFunction,
    Value,
    Vulnerability,
)
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.pipeline.aliases import alias_of, risk_of
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.calls import Call, CallResult, ask, record_calls
from asago_stpa.pipeline.prompts import s1 as prompts
from asago_stpa.pipeline.schemas.s1 import Stage1CoreOutput, Stage1Output
from asago_stpa.pipeline.stage import StageBlocked, StageContext, StageSpec
from asago_stpa.pipeline.stages import s1_dispositions as batches
from asago_stpa.pipeline.validators import s1 as rules
from asago_stpa.pipeline.validators.s1 import (
    Note,
    answer_of,
    basis_of,
    evidence_of,
    findings_of,
    provenance_of,
)

KEY = QuestionKey(action="stage1_purpose", subject="doc-use-case", scope="")
SCOPE_KEY = QuestionKey(action="stage1_purpose", subject="doc-use-case", scope="scope")
FORMS = {"preventive": "prevent", "mitigative": "detect_minimise"}
CAP_REASON = "the losses of this risk were cut by the cardinality cap"

Derived = tuple[ProvenanceRef, ...]
IdMap = dict[str, str]


def checker(snap: Snapshot):
    """The call's check: the problems a reply must not have."""
    known = frozenset(s.id for s in snap.spans)
    risks = tuple(alias_of(snap).values())

    def check(reply: BaseModel) -> tuple[str, ...]:
        return rules.problems(cast(Stage1Output, reply), known, risks)

    return check


def give_up(ctx: StageContext, result: CallResult) -> None:
    """Raise `StageBlocked` for a reply that stays invalid; do nothing when a
    spent budget or a failed transport ended the call, which the runner handles."""
    if ctx.meter.exhausted or ctx.meter.aborted is not None:
        return
    raise StageBlocked(f"{result.call.key.action}: {result.reason}")


def id_map(snap: Snapshot, record_type: str, temp_ids: Sequence[str]) -> IdMap:
    return dict(zip(temp_ids, new_ids(snap, record_type, len(temp_ids)), strict=True))


def scope_record(snap: Snapshot, out: Stage1Output, derived: Derived) -> Scope:
    scope = out.scope
    (scope_id,) = new_ids(snap, "Scope", 1)
    return Scope(
        id=scope_id,
        derived_from=derived,
        purpose=scope.purpose,
        properties=scope.properties,
        system=scope.system,
        inside=scope.inside,
        environment=scope.environment,
        exclusions=tuple(e.text for e in scope.exclusions),
        evidence=evidence_of(scope.spans),
    )


def people_records(
    snap: Snapshot, out: Stage1Output, derived: Derived
) -> tuple[tuple[Stakeholder | Value, ...], IdMap, IdMap]:
    """Stakeholders and values, with the temp-to-canonical maps."""
    people = id_map(snap, "Stakeholder", [s.temp_id for s in out.stakeholders])
    worth = id_map(snap, "Value", [v.temp_id for v in out.values])
    stakeholders = tuple(
        Stakeholder(
            id=people[s.temp_id],
            derived_from=derived,
            name=s.name,
            values=tuple(
                worth[v.temp_id] for v in out.values if v.stakeholder_ref == s.temp_id
            ),
            basis=basis_of(s.spans),
            evidence=evidence_of(s.spans),
        )
        for s in out.stakeholders
    )
    values = tuple(
        Value(
            id=worth[v.temp_id],
            derived_from=derived,
            stakeholder=people[v.stakeholder_ref],
            statement=v.description,
            kind=v.kind,
        )
        for v in out.values
    )
    return (*stakeholders, *values), people, worth


def risks_of_loss(out: Stage1Output, loss_ref: str) -> tuple[str, ...]:
    return tuple(d.risk_id for d in out.risk_dispositions if loss_ref in d.loss_refs)


def loss_records(
    snap: Snapshot, out: Stage1Output, derived: Derived, worth: IdMap
) -> tuple[tuple[Loss | RiskDisposition, ...], IdMap]:
    """Losses and risk dispositions."""
    names = id_map(snap, "Loss", [x.temp_id for x in out.losses])
    losses = tuple(
        Loss(
            id=names[x.temp_id],
            derived_from=derived,
            statement=x.statement,
            from_values=tuple(worth[v] for v in x.value_refs),
            from_risks=risks_of_loss(out, x.temp_id),
        )
        for x in out.losses
    )
    ids = new_ids(snap, "RiskDisposition", len(out.risk_dispositions))
    dispositions = tuple(
        disposition_record(i, d, derived, names)
        for i, d in zip(ids, out.risk_dispositions, strict=True)
    )
    return (*losses, *dispositions), names


def disposition_record(i: str, d, derived: Derived, losses: IdMap) -> RiskDisposition:
    kept = tuple(losses[r] for r in d.loss_refs)
    cut = d.status == "expressed" and not kept
    return RiskDisposition(
        id=i,
        derived_from=derived,
        risk=d.risk_id,
        status="unresolved" if cut else d.status,
        losses=kept,
        reason=CAP_REASON if cut else (d.reason or ""),
        evidence=evidence_of(d.spans),
    )


def vulnerability_records(
    snap: Snapshot, out: Stage1Output, derived: Derived, losses: IdMap
) -> tuple[tuple[Vulnerability | SystemConstraint, ...], IdMap]:
    """Vulnerabilities and their system constraints."""
    names = id_map(snap, "Vulnerability", [v.temp_id for v in out.vulnerabilities])
    vulns = tuple(
        Vulnerability(
            id=names[v.temp_id],
            derived_from=derived,
            system=v.system,
            condition=v.condition,
            losses=tuple(losses[r] for r in v.loss_refs),
            about=(),
            parent=None,
        )
        for v in out.vulnerabilities
    )
    constraints = tuple(
        SystemConstraint(
            id=constraint_id(names[c.vulnerability_ref], FORMS[c.role]),
            derived_from=derived,
            vulnerabilities=(names[c.vulnerability_ref],),
            form=FORMS[c.role],
            statement=c.text,
        )
        for c in out.system_constraints
    )
    return (*vulns, *constraints), names


def function_records(
    snap: Snapshot, out: Stage1Output, derived: Derived, worth: IdMap
) -> tuple[SystemFunction, ...]:
    ids = new_ids(snap, "SystemFunction", len(out.system_functions))
    return tuple(
        SystemFunction(
            id=i,
            derived_from=derived,
            statement=f.description,
            from_goals=tuple(worth[r] for r in f.goal_refs),
        )
        for i, f in zip(ids, out.system_functions, strict=True)
    )


def purpose_records(snap: Snapshot, out: Stage1Output, derived: Derived):
    """Every record of stage 1, in table order."""
    people, _, worth = people_records(snap, out, derived)
    losses, loss_ids = loss_records(snap, out, derived, worth)
    vulns, _ = vulnerability_records(snap, out, derived, loss_ids)
    return (
        scope_record(snap, out, derived),
        *people,
        *losses,
        *vulns,
        *function_records(snap, out, derived, worth),
    )


async def correct_scope(
    ctx: StageContext, call: Call, first: CallResult, problems: Sequence[str], check
) -> CallResult:
    """The one targeted correction of a scope that contradicts its losses."""
    previous = first.output.model_dump_json() if first.output else ""
    user = prompts.scope_correction(call.user, previous, problems)
    again = Call(SCOPE_KEY, call.system, user, Stage1Output, call.subjects)
    return await ask(ctx, again, check)


def contradiction_notes(
    snap: Snapshot, out: Stage1Output, problems: Sequence[str]
) -> tuple[Note, ...]:
    """The finding for a scope that still contradicts its losses."""
    if not problems:
        return ()
    risks = frozenset(rules.excluded_risks(out))
    subjects = tuple(d.id for d in snap.risk_dispositions if d.risk in risks)
    return (
        Note(
            "purpose.scope_contradiction",
            subjects,
            "The scope excludes "
            + ", ".join(sorted(risks) or ("a risk",))
            + " but the losses or vulnerabilities still use it: "
            + "; ".join(problems[:3]),
        ),
    )


def cap_notes(capped: Sequence[str]) -> tuple[Note, ...]:
    if not capped:
        return ()
    return (Note("purpose.cardinality_capped", (), "; ".join(capped)),)


def conclude(
    snap: Snapshot,
    ctx: StageContext,
    results: Sequence[CallResult],
    key: QuestionKey,
    out: Stage1Output,
    problems: Sequence[str],
) -> Snapshot:
    """Record the calls, then write the records of the reply `out` that the
    answer to `key` gave, with the findings of the merges, caps and scope."""
    snap = record_calls(snap, results)
    derived = provenance_of(answer_of(snap, key))
    replied = rules.unaliased(out, risk_of(snap))
    if problems:
        problems = rules.scope_problems(
            replied, {r.risk_id: r.name for r in snap.input.risks}
        )
    consolidated = rules.consolidate(replied, ctx.limits)
    snap = with_added(snap, *purpose_records(snap, consolidated.output, derived))
    notes = (
        *contradiction_notes(snap, consolidated.output, problems),
        *cap_notes(consolidated.capped),
    )
    return with_added(snap, *findings_of(snap, notes, derived))


async def run_batched(snap: Snapshot, ctx: StageContext) -> Snapshot:
    """The purpose for a long risk list: the core, then the dispositions in
    batches. The scope correction is not asked; a scope that contradicts its
    losses is kept with its finding."""
    call = Call(
        batches.CORE_KEY,
        prompts.CORE_SYSTEM,
        prompts.core_user(snap),
        Stage1CoreOutput,
    )
    core = await ask(ctx, call, batches.core_checker(snap))
    if core.output is None:
        give_up(ctx, core)
        return snap
    held = cast(Stage1CoreOutput, core.output)
    results, groups = await batches.ask_batches(ctx, snap, held)
    failed = next((r for r in results if r.output is None), None)
    if failed is not None:
        give_up(ctx, failed)
        return snap
    out = batches.merged_output(held, results, groups)
    names = {alias_of(snap)[r.risk_id]: r.name for r in snap.input.risks}
    problems = rules.scope_problems(out, names)
    return conclude(snap, ctx, [core, *results], core.call.key, out, problems)


async def run(snap: Snapshot, ctx: StageContext) -> Snapshot:
    """Return `snap` with the tables of stage 1 filled."""
    if batches.is_long(snap):
        return await run_batched(snap, ctx)
    system, user = prompts.SYSTEM, prompts.user(snap)
    call = Call(KEY, system, user, Stage1Output)
    check = checker(snap)
    first = await ask(ctx, call, check)
    if first.output is None:
        give_up(ctx, first)
        return snap
    alias = alias_of(snap)
    names = {alias[r.risk_id]: r.name for r in snap.input.risks}
    results, final = [first], first
    problems = rules.scope_problems(cast(Stage1Output, first.output), names)
    if problems:
        second = await correct_scope(ctx, call, first, problems, check)
        results.append(second)
        if second.output is not None:
            final = second
            problems = rules.scope_problems(cast(Stage1Output, second.output), names)
    return conclude(
        snap, ctx, results, final.call.key, cast(Stage1Output, final.output), problems
    )


STAGE = StageSpec(number=1, name="stage1_purpose", run=run)
