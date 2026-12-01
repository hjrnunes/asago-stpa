"""The runner: the initial snapshot, the budgets, aborts and resuming a run."""

import asyncio
import json
import re
from functools import cache

import pytest
from runner_helpers import (
    RISK_IDS,
    ConstantAcquirer,
    CountingAcquirer,
    FailingAcquirer,
    RelatingAcquirer,
    payments_run_input,
)

import asago_stpa.runner as runner
from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest, TransportError
from asago_stpa.acquire.replay import ReplayAcquirer, ReplayMiss
from asago_stpa.core import deterministic_items, pending_work
from asago_stpa.invariants import InvariantError
from asago_stpa.ledger.generate import completed_steps, held_questions, run_status_of
from asago_stpa.logic.ledger_state import ended_on_invalid_replies
from asago_stpa.model.ledger import (
    INVALID_AFTER_CORRECTIONS,
    Budgets,
    QuestionKey,
    RequestRecord,
)
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.replies.compile import DecodeFailure
from asago_stpa.runner import (
    RunAborted,
    RunResult,
    initial_snapshot,
    mark_exhausted,
    next_pass,
    over_budget,
    pass_bound,
    resume,
    run,
    run_pass,
    settle_bound,
    settle_deterministic,
)
from asago_stpa.testing.scripted import ScriptedAcquirer, ScriptEntry

# The plan's own tests.


def test_unscripted_run_ends_with_unknowns(pay_input):
    res = asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets()))
    assert run_status_of(res.snapshot) in ("closed_with_unknowns", "incomplete")
    assert res.requests > 0 and res.questions > res.requests


def test_request_budget_stops_incomplete(pay_input):
    res = asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets(max_requests=3)))
    assert res.snapshot.budget_exhausted and run_status_of(res.snapshot) == "incomplete"
    assert res.requests == 3


def test_token_budget(pay_input):
    res = asyncio.run(
        run(pay_input, CountingAcquirer(tokens_per_call=600), Budgets(max_tokens=1000))
    )
    assert res.requests == 2 and res.snapshot.budget_exhausted


def test_garbage_replies_end_unknown_after_two_calls_per_batch(pay_input):
    res = asyncio.run(
        run(pay_input, ConstantAcquirer("not json"), Budgets(max_requests=4))
    )
    first = res.snapshot.requests[:2]
    assert [r.outcome for r in first] == ["decode_failed", "identical_failure"]


def test_transport_error_aborts(pay_input):
    with pytest.raises(RunAborted):
        asyncio.run(run(pay_input, FailingAcquirer(), Budgets()))


def test_resume_equals_uninterrupted(pay_input):
    full = asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets()))
    half = asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets(max_requests=2)))
    resumed = asyncio.run(
        resume(
            half.snapshot.model_copy(update={"budget_exhausted": False}),
            ScriptedAcquirer(()),
            Budgets(),
        )
    )
    assert resumed.snapshot.model_dump_json() == full.snapshot.model_dump_json()


def test_pass_budget_exhaustion_is_reported(pay_input):
    res = asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets(max_passes=1)))
    assert res.snapshot.pass_index == 1 and res.snapshot.budget_exhausted
    assert run_status_of(res.snapshot) == "incomplete"


def test_settle_bound():
    assert settle_bound() == 21**2


def test_unsettled_deterministic_work_raises(pay_input):
    with pytest.raises(InvariantError, match="did not settle after 0 steps"):
        settle_deterministic(initial_snapshot(pay_input), bound=0)


def test_pass_outliving_its_bound_raises(pay_input):
    half = asyncio.run(
        run(pay_input, ScriptedAcquirer(()), Budgets(max_requests=2))
    )  # stopped with work pending
    snap = half.snapshot.model_copy(update={"budget_exhausted": False})
    with pytest.raises(InvariantError, match="after 0 asks"):
        asyncio.run(run_pass(snap, ScriptedAcquirer(()), Budgets(), bound=0))


# Every run here reads a root non-answer as final: the cached runs below are
# made under whichever test asks first.
pytestmark = pytest.mark.usefixtures("no_roots")


# Runs that other tests compare against. A run is deterministic and a snapshot
# is immutable, so each is made once.


@cache
def _full() -> RunResult:
    """The uninterrupted run over the payments input, with an empty script."""
    return asyncio.run(run(payments_run_input(), ScriptedAcquirer(()), Budgets()))


@cache
def _stopped(requests: int) -> RunResult:
    """The run that the request budget stopped after `requests` calls."""
    budgets = Budgets(max_requests=requests)
    return asyncio.run(run(payments_run_input(), ScriptedAcquirer(()), budgets))


def _cleared(res: RunResult) -> Snapshot:
    """The snapshot of a stopped run, ready to resume under a larger budget."""
    return res.snapshot.model_copy(update={"budget_exhausted": False})


def _json(res: RunResult) -> str:
    return res.snapshot.model_dump_json()


def _spent(input_, *usage: tuple[int, int], retries: int = 0) -> Snapshot:
    """A snapshot that holds one request record for each (input, output) pair."""
    records = tuple(
        RequestRecord(
            request_id=f"r{number}",
            family="define_purpose",
            children=(),
            attempt=0,
            acquirer="scripted",
            model_profile=None,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            transport_retries=retries,
            outcome="applied",
            reply_digest="d",
        )
        for number, (tokens_in, tokens_out) in enumerate(usage)
    )
    return Snapshot(input=input_).model_copy(update={"requests": records})


# The snapshot and the result.


def test_a_snapshot_holds_no_open_pass_by_default(pay_input):
    snap = Snapshot(input=pay_input)
    assert snap.pass_open is False
    assert json.loads(snap.model_dump_json())["pass_open"] is False


def test_the_initial_snapshot_holds_the_input_and_nothing_else(pay_input):
    snap = initial_snapshot(pay_input)
    assert snap == Snapshot(input=pay_input)
    assert (snap.rev, snap.pass_index, snap.pass_open) == (0, 0, False)
    assert snap.spans == () and snap.tool_elements == () and snap.seeds == ()


def test_a_result_counts_requests_and_questions_apart(pay_input):
    snap = _spent(pay_input, (1, 1), (2, 2))
    res = RunResult(snapshot=snap)
    assert (res.requests, res.questions) == (2, 0)
    full = _full()
    assert full.requests == len(full.snapshot.requests)
    assert full.questions == len(full.snapshot.questions)


def test_mark_exhausted_changes_only_the_flag(pay_input):
    snap = Snapshot(input=pay_input)
    assert mark_exhausted(snap) == snap.model_copy(update={"budget_exhausted": True})
    assert snap.budget_exhausted is False


# The budgets.


@pytest.mark.parametrize(
    ("usage", "budgets", "expected"),
    [
        ((), {}, False),
        (((0, 0),), {"max_requests": 2}, False),
        (((0, 0), (0, 0)), {"max_requests": 2}, True),
        (((0, 0), (0, 0), (0, 0)), {"max_requests": 2}, True),
        (((300, 300),), {"max_tokens": 1000}, False),
        (((300, 300), (300, 300)), {"max_tokens": 1000}, True),
        (((250, 250), (250, 250)), {"max_tokens": 1000}, True),
        (((250, 249), (250, 250)), {"max_tokens": 1000}, False),
        (((1000, 0),), {"max_tokens": 1000}, True),
        (((0, 1000),), {"max_tokens": 1000}, True),
    ],
)
def test_over_budget(pay_input, usage, budgets, expected):
    assert over_budget(_spent(pay_input, *usage), Budgets(**budgets)) is expected


def test_transport_retries_are_no_requests(pay_input):
    snap = _spent(pay_input, (0, 0), retries=5)
    assert over_budget(snap, Budgets(max_requests=2)) is False


def test_a_request_budget_stops_the_run_at_its_cap(pay_input):
    res = asyncio.run(run(pay_input, CountingAcquirer(), Budgets(max_requests=5)))
    assert res.requests == 5 and res.snapshot.budget_exhausted


def test_a_token_budget_that_the_calls_reach_stops_the_run(pay_input):
    acq = CountingAcquirer(tokens_per_call=500)
    res = asyncio.run(run(pay_input, acq, Budgets(max_tokens=1000)))
    assert res.requests == 2 and res.snapshot.budget_exhausted


def test_a_token_budget_that_the_calls_stay_under_lets_the_run_go_on(pay_input):
    acq = CountingAcquirer(tokens_per_call=499)
    res = asyncio.run(run(pay_input, acq, Budgets(max_tokens=1000)))
    assert res.requests == 3 and res.snapshot.budget_exhausted


def test_a_provider_that_reports_no_usage_leaves_the_request_cap(pay_input):
    acq = CountingAcquirer(tokens_per_call=0)
    res = asyncio.run(run(pay_input, acq, Budgets(max_tokens=1, max_requests=4)))
    assert res.requests == 4 and res.snapshot.budget_exhausted


def test_transport_retries_are_counted_apart_from_requests(pay_input):
    acq = CountingAcquirer(transport_retries=1)
    res = asyncio.run(run(pay_input, acq, Budgets(max_requests=3)))
    assert res.requests == 3 == len(acq.calls)
    assert [r.transport_retries for r in res.snapshot.requests] == [1, 1, 1]


def test_a_run_that_ends_on_its_request_cap_is_not_stopped(pay_input):
    full = _full()
    exact = asyncio.run(
        run(pay_input, ScriptedAcquirer(()), Budgets(max_requests=full.requests))
    )
    assert _json(exact) == _json(full)
    assert not exact.snapshot.budget_exhausted


def test_a_pass_budget_that_a_run_needs_is_no_exhaustion(pay_input):
    full = _full()
    passes = full.snapshot.pass_index
    exact = asyncio.run(
        run(pay_input, ScriptedAcquirer(()), Budgets(max_passes=passes))
    )
    assert _json(exact) == _json(full)


def test_the_default_pass_budget_lets_a_run_go_on_past_twelve_passes():
    late = _cleared(_stopped(2)).model_copy(
        update={"pass_index": 12, "pass_open": False}
    )
    acq = CountingAcquirer()
    res = asyncio.run(resume(late, acq, Budgets()))
    assert acq.calls and res.snapshot.pass_index > 12


def test_a_pass_budget_one_short_stops_the_run(pay_input):
    passes = _full().snapshot.pass_index
    short = asyncio.run(
        run(pay_input, ScriptedAcquirer(()), Budgets(max_passes=passes - 1))
    )
    assert short.snapshot.pass_index == passes - 1
    assert short.snapshot.budget_exhausted
    assert run_status_of(short.snapshot) == "incomplete"


@pytest.mark.parametrize(
    ("max_corrections", "status"), [(0, "unknown"), (1, "open"), (2, "open")]
)
def test_the_correction_bound_reaches_a_reply_with_no_children(
    pay_input, max_corrections, status
):
    budgets = Budgets(max_requests=1, max_corrections=max_corrections)
    res = asyncio.run(run(pay_input, ConstantAcquirer('{"children": {}}'), budgets))
    held = {q.key.action: q.status for q in res.snapshot.questions}
    assert held["define_scope"] == status


@pytest.mark.parametrize(
    ("max_corrections", "status"), [(0, "unknown"), (1, "open"), (2, "open")]
)
def test_the_correction_bound_reaches_a_reply_that_is_no_json(
    pay_input, max_corrections, status
):
    budgets = Budgets(max_requests=1, max_corrections=max_corrections)
    res = asyncio.run(run(pay_input, ConstantAcquirer("not json"), budgets))
    held = {q.key.action: q.status for q in res.snapshot.questions}
    assert held["define_scope"] == status


# A child that a blocking finding names.


def _dangling(delta):
    """The delta whose first risk disposition names a loss that does not exist."""

    def broken(new):
        if new.handle != "n2":
            return new
        record = new.record.model_copy(update={"losses": ("L-999",)})
        return new.model_copy(update={"record": record})

    return delta.model_copy(update={"new": tuple(broken(n) for n in delta.new)})


def test_a_child_that_a_blocking_finding_names_is_reopened(pay_input, monkeypatch):
    compile_submission = runner.compile_submission

    def compiled(snap, prepared, submission, max_corrections):
        delta = compile_submission(snap, prepared, submission, max_corrections)
        if prepared.children[0].action == "relate_risks_to_losses":
            return _dangling(delta)
        return delta

    monkeypatch.setattr(runner, "compile_submission", compiled)
    res = asyncio.run(run(pay_input, RelatingAcquirer(), Budgets(max_requests=2)))
    snap = res.snapshot
    held = {q.key: q for q in snap.questions}
    first, *rest = (held[key] for key in snap.requests[1].children)
    assert (first.status, first.attempts, first.answer) == ("open", 1, None)
    assert first.correction is not None and "L-999" in first.correction
    assert [q.status for q in rest] == ["answered"] * 3
    assert snap.requests[1].outcome == "partial"
    assert len(snap.losses) == 3


def _always_dangling(monkeypatch):
    """Make every record that names losses name one that does not exist, so a
    model that repeats its reply is blocked each time."""
    compile_submission = runner.compile_submission

    def broken(new):
        if not hasattr(new.record, "losses"):
            return new
        record = new.record.model_copy(update={"losses": ("L-999",)})
        return new.model_copy(update={"record": record})

    def compiled(snap, prepared, submission, max_corrections):
        delta = compile_submission(snap, prepared, submission, max_corrections)
        if isinstance(delta, DecodeFailure):
            return delta
        return delta.model_copy(update={"new": tuple(broken(n) for n in delta.new)})

    monkeypatch.setattr(runner, "compile_submission", compiled)


def _asks(snap, key):
    return sum(key in request.children for request in snap.requests)


@pytest.mark.parametrize("max_corrections", [0, 1, 2, 3])
def test_a_reply_that_a_finding_keeps_blocking_ends_unknown_at_the_bound(
    pay_input, monkeypatch, max_corrections
):
    _always_dangling(monkeypatch)
    budgets = Budgets(max_requests=12, max_corrections=max_corrections)
    snap = asyncio.run(run(pay_input, RelatingAcquirer(), budgets)).snapshot
    keys = [q.key for q in snap.questions if q.key.action == "relate_risks_to_losses"]
    ended = [q for q in snap.questions if q.key in keys and q.status == "unknown"]
    assert ended
    ended_at = 2 * max_corrections + 1 if max_corrections else 0
    for question in ended:
        assert question.reason.startswith(f"{INVALID_AFTER_CORRECTIONS}: ")
        assert "L-999" in question.reason
        assert question.attempts == ended_at
        assert _asks(snap, question.key) == ended_at + 1
    assert all(q.status != "open" for q in snap.questions if q.key in keys)


def test_a_question_that_a_finding_blocked_counts_as_one_that_ended_invalid(
    pay_input, monkeypatch
):
    _always_dangling(monkeypatch)
    snap = asyncio.run(
        run(pay_input, RelatingAcquirer(), Budgets(max_requests=12))
    ).snapshot
    invalid = [
        q
        for q in snap.questions
        if q.key.action == "relate_risks_to_losses" and q.status == "unknown"
    ]
    assert invalid
    assert all(ended_on_invalid_replies(q) for q in invalid)


def test_a_delta_that_no_finding_blocks_applies_whole(pay_input):
    res = asyncio.run(run(pay_input, RelatingAcquirer(), Budgets(max_requests=2)))
    snap = res.snapshot
    held = {q.key: q for q in snap.questions}
    assert [held[key].status for key in snap.requests[1].children] == ["answered"] * 4
    assert snap.requests[1].outcome == "applied"
    assert len(snap.losses) == 4


# An acquirer that fails.


def test_run_aborted_carries_the_last_snapshot(pay_input):
    with pytest.raises(RunAborted, match="the transport failed") as caught:
        asyncio.run(run(pay_input, FailingAcquirer(after=2), Budgets()))
    assert isinstance(caught.value.__cause__, TransportError)
    assert caught.value.snapshot == _cleared(_stopped(2))
    assert caught.value.snapshot.pass_open is True
    assert len(caught.value.snapshot.requests) == 2


def test_a_run_that_fails_at_once_aborts_before_any_request(pay_input):
    with pytest.raises(RunAborted) as caught:
        asyncio.run(run(pay_input, FailingAcquirer(), Budgets()))
    assert caught.value.snapshot.requests == ()
    assert caught.value.snapshot.pass_open is True


def test_a_replay_with_no_reply_aborts(pay_input, tmp_path):
    path = tmp_path / "replay.jsonl"
    path.write_text("")
    with pytest.raises(RunAborted, match="no recorded reply for a define_purpose"):
        asyncio.run(run(pay_input, ReplayAcquirer(path), Budgets()))


def test_a_replay_miss_is_the_cause_of_the_abort(pay_input, tmp_path):
    path = tmp_path / "replay.jsonl"
    path.write_text("")
    with pytest.raises(RunAborted) as caught:
        asyncio.run(run(pay_input, ReplayAcquirer(path), Budgets()))
    assert isinstance(caught.value.__cause__, ReplayMiss)


def test_the_runner_writes_nothing(pay_input, tmp_path, monkeypatch):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets()))
    assert list(cwd.iterdir()) == []


# Resuming.


@pytest.mark.parametrize("k", [1, 2, 5])
def test_resuming_after_k_requests_equals_the_uninterrupted_run(k):
    full, part = _full(), _stopped(k)
    assert k < full.requests
    assert part.requests == k and part.snapshot.budget_exhausted
    resumed = asyncio.run(resume(_cleared(part), ScriptedAcquirer(()), Budgets()))
    assert _json(resumed) == _json(full)


def test_a_run_stopped_inside_a_pass_holds_it_open():
    assert _stopped(2).snapshot.pass_open is True
    assert _full().snapshot.pass_open is False


def test_a_run_made_twice_gives_the_same_json(pay_input):
    again = asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets()))
    assert _json(again) == _json(_full())


def test_an_unscripted_run_makes_more_than_five_requests():
    assert _full().requests > 5


def test_a_resumed_open_pass_is_not_synced_again(monkeypatch):
    part = _cleared(_stopped(2))
    full = _full()
    synced: list[int] = []
    sync_ledger = runner.sync_ledger

    def counting(snap, budgets, group_of):
        synced.append(snap.pass_index)
        return sync_ledger(snap, budgets, group_of)

    monkeypatch.setattr(runner, "sync_ledger", counting)
    asyncio.run(resume(part, ScriptedAcquirer(()), Budgets()))
    assert synced == [2, 3]
    synced.clear()
    asyncio.run(run(payments_run_input(), ScriptedAcquirer(()), Budgets()))
    assert synced == list(range(full.snapshot.pass_index + 1))


def test_a_pass_that_resumes_counts_once_against_the_pass_budget():
    full = _full()
    part = _cleared(_stopped(2))
    passes = full.snapshot.pass_index
    resumed = asyncio.run(
        resume(part, ScriptedAcquirer(()), Budgets(max_passes=passes))
    )
    assert _json(resumed) == _json(full)


def test_a_run_that_a_budget_stopped_does_not_continue_under_the_same_budget():
    stopped = _stopped(2)
    acq = CountingAcquirer()
    res = asyncio.run(resume(stopped.snapshot, acq, Budgets(max_requests=2)))
    assert res.snapshot == stopped.snapshot and acq.calls == []


def test_a_run_that_a_request_cap_stopped_continues_under_a_higher_cap():
    stopped = _stopped(2)
    assert stopped.snapshot.budget_exhausted
    resumed = asyncio.run(resume(stopped.snapshot, ScriptedAcquirer(()), Budgets()))
    assert not resumed.snapshot.budget_exhausted
    assert _json(resumed) == _json(_full())


def test_an_open_pass_beyond_the_pass_budget_stops_the_run():
    part = _cleared(_stopped(2))
    acq = CountingAcquirer()
    res = asyncio.run(resume(part, acq, Budgets(max_passes=1)))
    assert res.snapshot == mark_exhausted(part) and acq.calls == []


def test_a_finished_run_resumes_to_itself():
    full = _full()
    acq = CountingAcquirer()
    res = asyncio.run(resume(full.snapshot, acq, Budgets()))
    assert _json(res) == _json(full) and acq.calls == []


def test_a_resumed_run_may_spend_less_than_the_snapshot_already_has():
    part = _cleared(_stopped(3))
    acq = CountingAcquirer()
    res = asyncio.run(resume(part, acq, Budgets(max_requests=2)))
    assert res.snapshot.budget_exhausted and res.requests == 3 and acq.calls == []


# Scheduled questions are discharged once, when a run ends on its own.


def _discharges(monkeypatch) -> list[tuple[Snapshot, frozenset[str]]]:
    seen: list[tuple[Snapshot, frozenset[str]]] = []

    def discharge(snap, steps):
        seen.append((snap, steps))
        return snap

    monkeypatch.setattr(runner, "discharge_scheduled", discharge)
    return seen


def test_a_run_that_ends_on_its_own_discharges_scheduled_questions(
    pay_input, monkeypatch
):
    seen = _discharges(monkeypatch)
    res = asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets()))
    assert len(seen) == 1
    assert seen[0][0] is res.snapshot
    assert seen[0][1] == completed_steps(res.snapshot)


@pytest.mark.parametrize(
    "budgets", [Budgets(max_requests=3), Budgets(max_passes=1), Budgets(max_tokens=1)]
)
def test_a_run_that_a_budget_stopped_discharges_nothing(
    pay_input, monkeypatch, budgets
):
    seen = _discharges(monkeypatch)
    res = asyncio.run(run(pay_input, CountingAcquirer(tokens_per_call=2), budgets))
    assert res.snapshot.budget_exhausted and seen == []


def test_a_run_that_used_its_last_pass_to_finish_discharges(pay_input, monkeypatch):
    passes = _full().snapshot.pass_index
    seen = _discharges(monkeypatch)
    asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets(max_passes=passes)))
    assert len(seen) == 1


# The loops and their bounds.


def test_the_unsettled_work_is_named_at_the_bound(pay_input):
    start = initial_snapshot(pay_input)
    due = [item.action for item in deterministic_items(start)]
    assert due[:2] == ["segment_sources", "seed_from_tool_schemas"]
    with pytest.raises(InvariantError, match="after 0 steps: segment_sources$"):
        settle_deterministic(start, bound=0)
    with pytest.raises(InvariantError, match="after 1 steps: seed_from_tool_schemas$"):
        settle_deterministic(start, bound=1)


def test_settling_runs_every_due_item(pay_input):
    settled = settle_deterministic(initial_snapshot(pay_input), settle_bound())
    assert deterministic_items(settled) == ()
    assert settled.spans and settled.tool_elements and settled.rev > 0
    assert settle_deterministic(settled, 0) is settled


def test_a_run_pass_bound_is_the_requests_the_budget_leaves_plus_one(pay_input):
    none = Snapshot(input=pay_input)
    assert pass_bound(none, Budgets(max_requests=3)) == 4
    assert pass_bound(_spent(pay_input, (0, 0), (0, 0)), Budgets(max_requests=3)) == 2
    assert pass_bound(_spent(pay_input, (0, 0)), Budgets(max_requests=1)) == 1
    assert pass_bound(_spent(pay_input, (0, 0), (0, 0)), Budgets(max_requests=1)) == 1


def test_a_pass_that_adds_no_request_ends_in_an_error(monkeypatch):
    async def stalled(snap, item, acquirer, budgets, observer=None):
        return snap

    part = _cleared(_stopped(2))
    monkeypatch.setattr(runner, "ask", stalled)
    with pytest.raises(InvariantError, match="pass did not end after 2 asks"):
        asyncio.run(run_pass(part, ScriptedAcquirer(()), Budgets(max_requests=3)))


def test_a_pass_with_nothing_pending_closes_whatever_its_bound():
    full = _full()
    assert pending_work(full.snapshot, Budgets()) == ()
    open_pass = full.snapshot.model_copy(update={"pass_open": True})
    acq = CountingAcquirer()
    for bound in (None, 0):
        closed = asyncio.run(run_pass(open_pass, acq, Budgets(), bound=bound))
        assert closed == full.snapshot
    assert acq.calls == []


def test_a_spent_budget_stops_a_pass_instead_of_failing_it():
    part = _cleared(_stopped(3))
    acq = CountingAcquirer()
    stopped = asyncio.run(run_pass(part, acq, Budgets(max_requests=2)))
    assert stopped == mark_exhausted(part) and acq.calls == []


def test_a_pass_opens_for_pending_work_though_its_sync_adds_no_question():
    held = _cleared(_stopped(2)).model_copy(update={"pass_open": False})
    assert pending_work(held, Budgets())
    opened = next_pass(held, Budgets())
    assert opened is not None and opened.pass_open
    assert len(opened.questions) == len(held.questions)


def test_a_pass_opens_for_the_questions_its_sync_adds(pay_input):
    start = settle_deterministic(initial_snapshot(pay_input), settle_bound())
    opened = next_pass(start, Budgets())
    assert opened is not None and opened.pass_open
    assert len(opened.questions) > len(start.questions)


def test_no_pass_opens_that_adds_no_question_and_leaves_nothing_pending():
    assert next_pass(_full().snapshot, Budgets()) is None


def _decoy(snap: Snapshot, number: int):
    """A deferred question that no action enumerates: the question of a subject
    that does not exist."""
    donor = next(q for q in snap.questions if q.key.action == "classify_source_spans")
    key = donor.key.model_copy(update={"subject": f"gone-{number}"})
    return donor.model_copy(
        update={"key": key, "status": "deferred", "answer": None, "attempts": 0}
    )


def _behind_decoys(decoys: int, waits: bool = True) -> tuple[Snapshot, Budgets]:
    """A finished run with `decoys` deferred questions that no action enumerates
    ahead of the ledger and, when `waits`, one deferred question that is askable
    at its end; the cap reopens three questions a pass."""
    done = _full().snapshot
    wanted = next(q for q in done.questions if q.key.action == "classify_source_spans")
    reset = {"status": "deferred", "answer": None, "attempts": 0}
    waiting = wanted.model_copy(update=reset) if waits else wanted
    others = tuple(q for q in done.questions if q.key != wanted.key)
    held = tuple(_decoy(done, n) for n in range(decoys))
    snap = done.model_copy(update={"questions": (*held, waiting, *others)})
    return snap, Budgets(max_new_subjects_per_pass=3)


def test_a_pass_goes_on_past_deferred_questions_that_nothing_enumerates():
    snap, budgets = _behind_decoys(10)
    opened = next_pass(snap, budgets)
    assert opened is not None and opened.pass_open
    asked = [key for item in pending_work(opened, budgets) for key in item.children]
    assert [(k.action, k.subject) for k in asked] == [
        ("classify_source_spans", asked[0].subject)
    ]
    assert not asked[0].subject.startswith("gone-")
    assert opened.pass_index == snap.pass_index + 4


def test_the_syncs_that_find_nothing_to_ask_count_against_the_pass_budget():
    snap, budgets = _behind_decoys(10)
    limited = budgets.model_copy(update={"max_passes": snap.pass_index + 2})
    opened = next_pass(snap, limited)
    assert opened is not None and opened.pass_open
    assert opened.pass_index == snap.pass_index + 2
    assert not pending_work(opened, limited)


def test_a_run_ends_when_the_deferred_questions_that_are_left_ask_nothing():
    snap, budgets = _behind_decoys(10, waits=False)
    assert next_pass(snap, budgets) is None


def test_a_pass_asks_one_item_at_a_time():
    part = _cleared(_stopped(2))
    acq = CountingAcquirer()
    stopped = asyncio.run(run_pass(part, acq, Budgets(max_requests=3)))
    assert len(acq.calls) == 1 and len(stopped.requests) == 3
    assert stopped.budget_exhausted and stopped.pass_open


# The scripted acquirer with an empty script.


def _request(*children: str) -> RenderedRequest:
    key = QuestionKey(action="define_scope", subject="doc-use-case")
    return RenderedRequest(
        request_id="0123456789abcdef",
        family="define_purpose",
        children=tuple(key.text() for _ in children),
        child_info=tuple(
            ChildInfo(child=child, key=key, subject_labels=("the use case",))
            for child in children
        ),
        alias_labels=(),
        system="system",
        user="user",
        reply_schema={"type": "object"},
        prompt_hash="a" * 64,
        schema_hash="b" * 64,
        alias_hash="c" * 64,
        base_rev=0,
        attempt=0,
    )


def test_an_empty_script_answers_every_child_unknown():
    sub = asyncio.run(ScriptedAcquirer(()).acquire(_request("c1", "c2", "c7")))
    unknown = {"kind": "unknown", "note": "not scripted in fixture"}
    assert json.loads(sub.content) == {
        "children": {"c1": unknown, "c2": unknown, "c7": unknown}
    }


def test_a_scripted_reply_names_its_request_and_reports_no_usage():
    sub = asyncio.run(ScriptedAcquirer(()).acquire(_request("c1")))
    assert (sub.request_id, sub.acquirer, sub.model_profile) == (
        "0123456789abcdef",
        "scripted",
        None,
    )
    assert (sub.usage.input_tokens, sub.usage.output_tokens) == (0, 0)
    assert sub.transport_retries == 0


def test_a_scripted_acquirer_reports_the_name_it_is_given():
    sub = asyncio.run(ScriptedAcquirer((), name="fixture").acquire(_request("c1")))
    assert sub.acquirer == "fixture"


def test_a_script_entry_names_a_question_and_its_answer():
    entry = ScriptEntry(
        action="define_scope", subject_label="use case", answer={"kind": "unknown"}
    )
    assert entry.scope == ""
    assert entry.answer == {"kind": "unknown"}


# The probes the contract names, run as written.


def test_an_unscripted_run_counts_questions_and_calls_apart(
    pay_input, tmp_path, monkeypatch
):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    acq = CountingAcquirer()
    res = asyncio.run(run(pay_input, acq, Budgets()))
    assert run_status_of(res.snapshot) in ("closed_with_unknowns", "incomplete")
    assert res.requests > 5
    assert res.requests == len(res.snapshot.requests) == len(acq.calls)
    assert res.questions == len(res.snapshot.questions) > res.requests
    assert list(cwd.iterdir()) == []


def test_the_model_never_sees_a_hidden_id(pay_input):
    acq = CountingAcquirer()
    asyncio.run(run(pay_input, acq, Budgets()))
    assert acq.calls
    for request in acq.calls:
        for text in (request.system, request.user, json.dumps(request.reply_schema)):
            for risk_id in RISK_IDS:
                assert not re.search(rf"(?<![\w-]){re.escape(risk_id)}(?![\w-])", text)
            assert not re.search(r"\b(SP|TL|TA)-[0-9]+\b", text)


def test_each_budget_ends_the_run_with_the_state_the_contract_names(pay_input):
    capped = _stopped(3)
    assert (capped.requests, capped.snapshot.budget_exhausted) == (3, True)
    assert run_status_of(capped.snapshot) == "incomplete"
    tokens = asyncio.run(
        run(pay_input, CountingAcquirer(tokens_per_call=600), Budgets(max_tokens=1000))
    )
    assert (tokens.requests, tokens.snapshot.budget_exhausted) == (2, True)
    assert [(r.input_tokens, r.output_tokens) for r in tokens.snapshot.requests] == [
        (300, 300),
        (300, 300),
    ]
    passes = asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets(max_passes=1)))
    assert (passes.snapshot.pass_index, passes.snapshot.budget_exhausted) == (1, True)
    assert run_status_of(passes.snapshot) == "incomplete"
    assert settle_bound() == 441 and issubclass(InvariantError, RuntimeError)


# A question that ended on invalid replies holds the actions that need it.

# The actions a run asks about while every reply is invalid: the scope and the
# source spans need nothing the run has not built, and every action after them
# needs one of the two.
ASKED_WHILE_HELD = {"define_scope", "classify_source_spans"}
# The requests of that run: a reply that is no JSON and its repeat, which ends the
# chain, for each of the four batches, then the same pair for the fresh ask.
INVALID_REQUESTS = 16
CORRECTIONS = Budgets().max_corrections


@cache
def _invalid() -> RunResult:
    """The run in which every reply is no valid answer."""
    return asyncio.run(
        run(payments_run_input(), ConstantAcquirer("not json"), Budgets())
    )


def _asked(snap: Snapshot) -> set[str]:
    return {key.action for r in snap.requests for key in r.children}


def test_a_run_of_invalid_replies_ends_incomplete_on_its_own():
    snap = _invalid().snapshot
    assert run_status_of(snap) == "incomplete"
    assert not snap.budget_exhausted
    assert len(snap.requests) == INVALID_REQUESTS < Budgets().max_requests
    assert next_pass(snap, Budgets()) is None


def test_every_held_question_had_a_fresh_ask_and_its_repeat():
    snap = _invalid().snapshot
    fresh = [CORRECTIONS + 1, CORRECTIONS + 2]
    assert [r.attempt for r in snap.requests] == [0, 1] * 4 + fresh * 4
    assert {q.attempts for q in snap.questions} == {CORRECTIONS + 2}


def test_no_request_is_made_for_an_action_that_needs_a_held_question():
    snap = _invalid().snapshot
    assert _asked(snap) == ASKED_WHILE_HELD
    assert {q.key.action for q in snap.questions} == ASKED_WHILE_HELD
    assert {q.status for q in snap.questions} == {"unknown"}
    assert snap.deterministic_runs and "check_risk_loss_tracing" not in {
        r.action for r in snap.deterministic_runs
    }


def test_the_run_names_the_questions_that_hold_it():
    snap = _invalid().snapshot
    held = held_questions(snap)
    assert held == snap.questions
    assert len(held) == 61
    assert {q.reason for q in held} == {"identical_failure"}


def test_a_run_that_ended_held_does_not_ask_again_when_resumed():
    snap = _invalid().snapshot
    again = asyncio.run(resume(snap, FailingAcquirer(), Budgets()))
    assert again.snapshot.model_dump_json() == snap.model_dump_json()


def test_a_genuine_unknown_lets_the_actions_that_need_it_go_on():
    snap = _full().snapshot
    assert run_status_of(snap) == "closed_with_unknowns"
    assert held_questions(snap) == ()
    assert {q.reason for q in snap.questions} == {"not scripted in fixture"}
    assert {"define_scope", "relate_risks_to_losses"} <= _asked(snap)
    assert next_pass(snap, Budgets()) is None


@pytest.mark.parametrize(
    ("max_requests", "exhausted"),
    [
        (3, True),
        (7, True),
        (8, False),
        (9, True),
        (15, True),
        (16, False),
        (400, False),
    ],
)
def test_the_request_budget_ends_a_held_run_incomplete(max_requests, exhausted):
    budgets = Budgets(max_requests=max_requests)
    res = asyncio.run(run(payments_run_input(), ConstantAcquirer("not json"), budgets))
    assert res.snapshot.budget_exhausted is exhausted
    assert len(res.snapshot.requests) == min(max_requests, INVALID_REQUESTS)
    assert run_status_of(res.snapshot) == "incomplete"


@pytest.mark.parametrize(
    ("max_passes", "exhausted"), [(1, True), (2, True), (3, False), (64, False)]
)
def test_the_pass_budget_ends_a_held_run_without_a_loop_error(max_passes, exhausted):
    budgets = Budgets(max_passes=max_passes)
    res = asyncio.run(run(payments_run_input(), ConstantAcquirer("not json"), budgets))
    assert res.snapshot.budget_exhausted is exhausted
    assert res.snapshot.pass_index == min(max_passes, 3)
    assert run_status_of(res.snapshot) == "incomplete"
