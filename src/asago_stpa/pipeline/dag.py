"""The stage runner: five forward-only stages, a checkpoint and a resume.

`run_pipeline` runs the stages that have no freeze marker yet, in order. Each
stage returns a new snapshot; the runner checks that it changed only its own
tables (`freeze.py`), adds the request records the stage's calls made, writes
the freeze marker and asks the stage's checkpoint. A run stops cleanly at the
checkpoint of stage 3 when claim conflicts are open, and a later call on the
resolved snapshot continues at stage 4: the markers of stages 1 to 3 are in the
snapshot, so nothing is asked again.

Stage code never raises across tasks. A spent budget or a failed transport sets a
flag on the meter; the runner reads it after the stage and discards the stage's
snapshot (the requests it made are still recorded).
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from asago_stpa.acquire.protocol import Acquirer
from asago_stpa.model.base import Frozen, QuestionDeps
from asago_stpa.model.ledger import Budgets, DeterministicRun, Question, QuestionKey
from asago_stpa.model.snapshot import Snapshot, all_records, with_added
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.freeze import check_frozen, frozen_digest
from asago_stpa.pipeline.stage import (
    DEFAULT_LIMITS,
    Limits,
    Meter,
    Observer,
    StageBlocked,
    StageContext,
    StageSpec,
)
from asago_stpa.pipeline.stages import (
    s1_purpose,
    s2_structure,
    s3_process_models,
    s4_ucas,
    s5_scenarios,
)
from asago_stpa.pipeline.status import completed_stages, marker_action

Stopped = Literal["done", "checkpoint", "budget", "blocked"]

STAGES: tuple[StageSpec, ...] = (
    s1_purpose.STAGE,
    s2_structure.STAGE,
    s3_process_models.STAGE,
    s4_ucas.STAGE,
    s5_scenarios.STAGE,
)


class PipelineAborted(RuntimeError):
    """The acquirer failed (a transport error or a replay miss). `snapshot` is
    the last frozen state, with the requests made so far."""

    def __init__(
        self, message: str, snapshot: Snapshot, *, transport: bool = False
    ) -> None:
        super().__init__(message)
        self.snapshot = snapshot
        self.transport = transport


class PipelineResult(Frozen):
    """The snapshot a run ended with, why it stopped and at which stage."""

    snapshot: Snapshot
    stopped: Stopped
    stage: int | None = None

    @property
    def requests(self) -> int:
        return len(self.snapshot.requests)

    @property
    def questions(self) -> int:
        return len(self.snapshot.questions)


def make_context(
    snap: Snapshot,
    acquirer: Acquirer,
    budgets: Budgets,
    limits: Limits,
    observer: Observer | None,
) -> StageContext:
    """The context of one run. The meter starts from what `snap` already spent,
    so a resumed run counts the requests of the earlier run against the budget."""
    meter = Meter(
        budgets=budgets,
        requests=len(snap.requests),
        tokens=sum(r.input_tokens + r.output_tokens for r in snap.requests),
    )
    return StageContext(
        acquirer=acquirer,
        meter=meter,
        semaphore=asyncio.Semaphore(limits.concurrency),
        limits=limits,
        observer=observer,
    )


def with_requests(snap: Snapshot, ctx: StageContext) -> Snapshot:
    """The snapshot with the meter's request records it does not hold yet, sorted
    by request id so the order never depends on completion order."""
    held = {r.request_id for r in snap.requests}
    fresh = sorted(
        (r for r in ctx.meter.records.values() if r.request_id not in held),
        key=lambda r: r.request_id,
    )
    return snap.model_copy(update={"requests": (*snap.requests, *fresh)})


def with_marker(before: Snapshot, after: Snapshot, stage: int) -> Snapshot:
    """The snapshot with the deterministic run that marks `stage` frozen. It lists
    the ids the stage produced and pins the tables it wrote by digest."""
    held = {r.id for r in all_records(before)}
    produced = tuple(r.id for r in all_records(after) if r.id not in held)
    (run_id,) = new_ids(after, "DeterministicRun", 1)
    marker = DeterministicRun(
        id=run_id,
        action=marker_action(stage),
        subject="",
        scope="",
        deps=QuestionDeps(),
        input_digest=frozen_digest(after, stage),
        outcome="produced" if produced else "no_output",
        outputs=produced,
        findings=(),
    )
    return with_added(after, marker)


def blocked(snap: Snapshot, spec: StageSpec, reason: str) -> Snapshot:
    """The snapshot with an open question that carries why the stage stopped, so
    the run status is `incomplete`."""
    key = QuestionKey(action=spec.name, subject="doc-use-case", scope="")
    question = Question(
        key=key,
        status="open",
        deps=QuestionDeps(),
        subjects=(),
        template_hash="",
        reason=reason,
    )
    return snap.model_copy(update={"questions": (*snap.questions, question)})


def at_checkpoint(snap: Snapshot, spec: StageSpec) -> bool:
    """Whether the stage has a checkpoint that still holds on `snap`."""
    return spec.checkpoint is not None and spec.checkpoint(snap)


@dataclass(frozen=True)
class Step:
    snapshot: Snapshot
    stopped: Stopped | None


async def run_stage(snap: Snapshot, spec: StageSpec, ctx: StageContext) -> Step:
    """One stage: run it, then apply the runner's rules to what it returned."""
    try:
        after = await spec.run(snap, ctx)
    except StageBlocked as error:
        return Step(blocked(with_requests(snap, ctx), spec, str(error)), "blocked")
    if ctx.meter.aborted is not None:
        raise PipelineAborted(
            ctx.meter.aborted,
            with_requests(snap, ctx),
            transport=ctx.meter.transport_failed,
        )
    if ctx.meter.exhausted:
        stopped = with_requests(snap, ctx).model_copy(update={"budget_exhausted": True})
        return Step(stopped, "budget")
    check_frozen(snap, after, spec.number)
    frozen = with_requests(with_marker(snap, after, spec.number), ctx)
    return Step(frozen, "checkpoint" if at_checkpoint(frozen, spec) else None)


async def run_pipeline(
    snap: Snapshot,
    acquirer: Acquirer,
    budgets: Budgets,
    limits: Limits = DEFAULT_LIMITS,
    observer: Observer | None = None,
    stages: Sequence[StageSpec] = STAGES,
) -> PipelineResult:
    """Run the stages `snap` has no freeze marker for, in order.

    Raises `PipelineAborted` when the acquirer fails and `FreezeViolation` when
    a stage changes a table that is not its own.
    """
    snap = snap.model_copy(update={"budget_exhausted": False})
    ctx = make_context(snap, acquirer, budgets, limits, observer)
    done = completed_stages(snap)
    for spec in stages:
        if spec.number in done:
            if at_checkpoint(snap, spec):
                return PipelineResult(
                    snapshot=snap, stopped="checkpoint", stage=spec.number
                )
            continue
        step = await run_stage(snap, spec, ctx)
        snap = step.snapshot
        if step.stopped is not None:
            return PipelineResult(
                snapshot=snap, stopped=step.stopped, stage=spec.number
            )
    return PipelineResult(snapshot=snap, stopped="done")
