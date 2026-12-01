"""The budgeted, resumable runner.

A run opens passes. A pass starts with `sync_ledger`, then settles the
deterministic work that is due and asks the pending questions one request at a
time until nothing is pending. The run ends when a new pass would add no
question and leave nothing to ask; a last pass first asks again each question that
invalid replies hold (see `fresh_pass`). Each budget stops the run incomplete, with
`budget_exhausted` set, and a stopped run resumes where it stopped: a snapshot
that holds an open pass skips the sync that opened it.

The runner writes nothing. It holds no state of its own either: every function
takes a snapshot and returns the next one. A caller may pass an observer to
`run`, `resume`, `run_pass` and `ask`. The runner calls it once for each model
request, after the request ends, with the facts of that request; what the
observer does with them is its own business.
"""

import math

from asago_stpa.acquire.protocol import Acquirer, Submission, TransportError
from asago_stpa.acquire.replay import ReplayMiss
from asago_stpa.core import (
    PreparedRequest,
    WorkItem,
    apply,
    batch_group,
    check,
    compile_submission,
    deterministic_items,
    failure_delta,
    pending_work,
    prepare,
    run_deterministic,
    split_rejected,
)
from asago_stpa.diagnostics import Observer, failed_event, settled_event
from asago_stpa.invariants import InvariantError
from asago_stpa.ledger.generate import (
    completed_steps,
    deferred_count,
    reopen_for_fresh_ask,
    sync_ledger,
)
from asago_stpa.logic.ledger_state import discharge_scheduled
from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.model.base import Frozen
from asago_stpa.model.inputs import AnalysisInput
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.replies.compile import DecodeFailure

# The fewest characters per input token measured over the local models' runs
# (the lowest was 2.0 on the worst model, with a median of 2.9). A request is
# sized by this floor, so the estimate errs towards splitting.
CHARS_PER_TOKEN = 2.0


class RunAborted(RuntimeError):
    """The acquirer failed: a transport error, or a replay with no reply.

    `snapshot` is the last state the run reached before the failing request.
    """

    def __init__(self, message: str, snapshot: Snapshot) -> None:
        super().__init__(message)
        self.snapshot = snapshot


class RunResult(Frozen):
    """The snapshot a run ended with. Questions and model calls are counted
    apart: a call covers a batch of questions."""

    snapshot: Snapshot

    @property
    def requests(self) -> int:
        """The number of model calls the run made."""
        return len(self.snapshot.requests)

    @property
    def questions(self) -> int:
        """The number of questions the ledger holds."""
        return len(self.snapshot.questions)


def initial_snapshot(inp: AnalysisInput) -> Snapshot:
    """The snapshot of a run before any work: the input and nothing else. The
    spans, tool elements and seeds come from the deterministic actions."""
    return Snapshot(input=inp)


def over_budget(snap: Snapshot, budgets: Budgets) -> bool:
    """Whether the next model call would pass a cap: the calls made reach
    `max_requests`, or the input and output tokens the calls reported reach
    `max_tokens`. A call that reported no usage adds no tokens, and the request
    cap still bounds the run. Transport retries are no requests."""
    tokens = sum(r.input_tokens + r.output_tokens for r in snap.requests)
    return len(snap.requests) >= budgets.max_requests or tokens >= budgets.max_tokens


def spent_cap(snap: Snapshot, budgets: Budgets) -> str | None:
    """The first cap that `budgets` leaves no room under, with what the run used,
    or None when each of the requests, the tokens and the passes has room. A cap
    on new subjects per pass defers questions to a later pass and stops nothing."""
    made = len(snap.requests)
    tokens = sum(r.input_tokens + r.output_tokens for r in snap.requests)
    left = budgets.max_passes - snap.pass_index + snap.pass_open
    if made >= budgets.max_requests:
        return f"the request cap of {budgets.max_requests} is spent ({made} made)"
    if tokens >= budgets.max_tokens:
        return f"the token cap of {budgets.max_tokens} is spent ({tokens} used)"
    if left <= 0:
        return f"the pass cap of {budgets.max_passes} is spent ({snap.pass_index} run)"
    return None


def reopened(snap: Snapshot, budgets: Budgets) -> Snapshot:
    """The snapshot of a stopped run with its exhaustion cleared when `budgets`
    leave room under every cap, so that a run a budget stopped continues under
    higher caps. Under the caps that stopped it, it stays stopped."""
    if snap.budget_exhausted and spent_cap(snap, budgets) is None:
        return snap.model_copy(update={"budget_exhausted": False})
    return snap


def mark_exhausted(snap: Snapshot) -> Snapshot:
    """The snapshot of a run that a budget stopped, with work left."""
    return snap.model_copy(update={"budget_exhausted": True})


def settle_bound() -> int:
    """The steps that settle every deterministic action: their `requires` form
    a DAG, so settling takes at most one round per deterministic action, and a
    round runs each due action at most once."""
    count = sum(spec.kind == "deterministic" for spec in ACTION_SPECS)
    return count**2


def settle_deterministic(
    snap: Snapshot, bound: int, max_corrections: int = Budgets().max_corrections
) -> Snapshot:
    """The snapshot with every due deterministic item run, in method order. A
    check that reopens a question for a correction does so `max_corrections` times
    at most.

    Raises `InvariantError` when an item is still due after `bound` steps.
    """
    for _ in range(bound):
        items = deterministic_items(snap)
        if not items:
            return snap
        delta = run_deterministic(snap, items[0], max_corrections=max_corrections)
        snap = apply(snap, delta)
    items = deterministic_items(snap)
    if items:
        raise InvariantError(
            f"deterministic work did not settle after {bound} steps: {items[0].action}"
        )
    return snap


def settle(
    snap: Snapshot,
    prepared: PreparedRequest,
    submission: Submission,
    budgets: Budgets,
) -> Snapshot:
    """The snapshot with a reply applied. A reply that holds no children reopens
    every question of the request. Any other reply is checked, the children
    whose output a blocking finding names are split off, and the rest apply.
    A check with no blocking finding splits off nothing."""
    compiled = compile_submission(snap, prepared, submission, budgets.max_corrections)
    if isinstance(compiled, DecodeFailure):
        failure = failure_delta(
            snap, prepared, compiled, submission, budgets.max_corrections
        )
        return apply(snap, failure)
    report = check(snap, compiled)
    return apply(snap, split_rejected(snap, compiled, report, budgets.max_corrections))


def children_to_ask(
    children: tuple[QuestionKey, ...], characters: int, room: int | None
) -> tuple[QuestionKey, ...]:
    """The children one request asks. All of them when the profile declares no
    room, when only one child is left, or when the estimate of the request
    (`characters` at `CHARS_PER_TOKEN`) fits in `room` tokens, a request that
    reaches the room exactly included. Otherwise the first half, rounded up, in
    order; the rest stay askable for later requests."""
    if room is None or len(children) < 2 or characters / CHARS_PER_TOKEN <= room:
        return children
    return children[: math.ceil(len(children) / 2)]


def prepare_within(snap: Snapshot, item: WorkItem, room: int | None) -> PreparedRequest:
    """The request of `item`, with its children halved until the estimate fits
    in `room` or one child is left. Each pass halves, so the loop ends after
    log2(children) passes. A request that fits is the one `prepare` gives."""
    while True:
        prepared = prepare(snap, item)
        kept = children_to_ask(
            item.children, len(prepared.system) + len(prepared.user), room
        )
        if kept == item.children:
            return prepared
        item = item.model_copy(update={"children": kept})


async def ask(
    snap: Snapshot,
    item: WorkItem,
    acquirer: Acquirer,
    budgets: Budgets,
    observer: Observer | None = None,
) -> Snapshot:
    """The snapshot after one model call that asks the questions of `item`.

    Every call adds exactly one request record. When the acquirer declares an
    `input_room_tokens`, the children of a request that would pass it are split
    across requests (see `prepare_within`). Raises `RunAborted` when the
    acquirer fails. The observer, when there is one, gets one event after the
    reply is settled, or one event for the failure just before `RunAborted`.
    """
    room = getattr(acquirer, "input_room_tokens", None)
    prepared = prepare_within(snap, item, room)
    try:
        submission = await acquirer.acquire(prepared.rendered())
    except (TransportError, ReplayMiss) as error:
        if observer is not None:
            observer(failed_event(prepared, snap, error))
        raise RunAborted(str(error), snap) from error
    settled = settle(snap, prepared, submission, budgets)
    if observer is not None:
        observer(settled_event(prepared, submission, snap, settled))
    return settled


def pass_bound(snap: Snapshot, budgets: Budgets) -> int:
    """The steps a correct pass takes at most: one for each request the budget
    leaves, and the step that finds the budget spent. A snapshot that already
    holds more requests than the budget allows leaves none."""
    return max(budgets.max_requests - len(snap.requests), 0) + 1


async def run_pass(
    snap: Snapshot,
    acquirer: Acquirer,
    budgets: Budgets,
    bound: int | None = None,
    observer: Observer | None = None,
) -> Snapshot:
    """The snapshot at the end of one pass, or stopped by a budget.

    Each step settles the deterministic work, then ends the pass when no
    question is pending, stops the run when the next call would pass a budget,
    and else asks the first pending item. A call adds one request, so the
    request budget ends a correct pass before `bound` steps (see `pass_bound`).
    Raises `InvariantError` when a question is still pending after `bound` asks.
    """
    steps = pass_bound(snap, budgets) if bound is None else bound
    for _ in range(steps):
        snap = settle_deterministic(snap, settle_bound(), budgets.max_corrections)
        items = pending_work(snap, budgets)
        if not items:
            return snap.model_copy(update={"pass_open": False})
        if over_budget(snap, budgets):
            return mark_exhausted(snap)
        snap = await ask(snap, items[0], acquirer, budgets, observer)
    snap = settle_deterministic(snap, settle_bound(), budgets.max_corrections)
    if pending_work(snap, budgets):
        raise InvariantError(f"pass did not end after {steps} asks")
    return snap.model_copy(update={"pass_open": False})


def fresh_pass(opened: Snapshot, budgets: Budgets) -> Snapshot | None:
    """The snapshot of the last pass, which asks again each question that invalid
    replies hold, or None when there is none to ask or no budget to ask it.

    It runs only when the run would end otherwise: a question that is asked while
    other work goes on may never be needed, and a run that a budget stops keeps
    the held question as it is."""
    if over_budget(opened, budgets):
        return None
    reopened = reopen_for_fresh_ask(opened, budgets)
    if reopened is opened or not pending_work(reopened, budgets):
        return None
    return reopened.model_copy(update={"pass_open": True})


def _idle(before: Snapshot, opened: Snapshot, budgets: Budgets) -> bool:
    """Whether the sync that made `opened` added no question and left nothing
    pending."""
    return len(opened.questions) == len(before.questions) and not pending_work(
        opened, budgets
    )


def next_pass(snap: Snapshot, budgets: Budgets) -> Snapshot | None:
    """The snapshot that opens the next pass, or None when that pass would add
    no question and leave nothing pending and no held question is left to ask
    again (see `fresh_pass`).

    A sync that only reopens deferred questions no action enumerates yet adds
    nothing to ask, but the deferred questions behind them may be askable, so
    the next sync follows while the syncs still reopen some and the pass budget
    allows. Each sync counts as a pass."""
    opened = sync_ledger(snap, budgets, batch_group)
    while _idle(snap, opened, budgets) and deferred_count(opened) < deferred_count(
        snap
    ):
        if opened.pass_index >= budgets.max_passes:
            return opened.model_copy(update={"pass_open": True})
        snap, opened = opened, sync_ledger(opened, budgets, batch_group)
    if _idle(snap, opened, budgets):
        return fresh_pass(opened, budgets)
    return opened.model_copy(update={"pass_open": True})


def finish(snap: Snapshot) -> Snapshot:
    """The snapshot of a run that ended on its own: each scheduled question
    whose destination is done is discharged. A run a budget stopped is not,
    because a discharge reads the state at the end and a resumed run must reach
    the same one as an uninterrupted run."""
    return discharge_scheduled(snap, completed_steps(snap))


def out_of_passes(snap: Snapshot, budgets: Budgets) -> Snapshot:
    """The snapshot of a run that used every pass it may: stopped as a budget
    does when work is left, else ended."""
    if snap.pass_open or next_pass(snap, budgets) is not None:
        return mark_exhausted(snap)
    return finish(snap)


async def resume(
    snap: Snapshot,
    acquirer: Acquirer,
    budgets: Budgets,
    observer: Observer | None = None,
) -> RunResult:
    """Continue a run from `snap` until it ends or a budget stops it.

    A snapshot with an open pass continues that pass without a new sync, and
    that pass does not count against `max_passes` a second time. At most
    `max_passes` passes run in all; reaching that with work left stops the run as
    a budget does.
    """
    snap = reopened(snap, budgets)
    for _ in range(budgets.max_passes - snap.pass_index + snap.pass_open):
        if snap.budget_exhausted:
            return RunResult(snapshot=snap)
        opened = snap if snap.pass_open else next_pass(snap, budgets)
        if opened is None:
            return RunResult(snapshot=finish(snap))
        snap = await run_pass(opened, acquirer, budgets, observer=observer)
    return RunResult(snapshot=out_of_passes(snap, budgets))


async def run(
    inp: AnalysisInput,
    acquirer: Acquirer,
    budgets: Budgets,
    observer: Observer | None = None,
) -> RunResult:
    """A whole run over `inp`, from the initial snapshot."""
    return await resume(initial_snapshot(inp), acquirer, budgets, observer)
