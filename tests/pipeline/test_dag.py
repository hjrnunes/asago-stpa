import asyncio

import pytest
from helpers import (
    FULL_REPLIES,
    FakeAcquirer,
    Pair,
    budgets,
    call,
    fake_stages,
    reply,
    snapshot,
    stage_idle,
)

from asago_stpa.acquire.protocol import TransportError
from asago_stpa.logic.claim_state import apply_resolution, find_conflicts
from asago_stpa.model.claims import (
    Claim,
    ClaimResolution,
    ClaimScope,
    DecisionRuleValue,
)
from asago_stpa.model.snapshot import with_added
from asago_stpa.pipeline.calls import gather_asks, record_calls
from asago_stpa.pipeline.dag import PipelineAborted, run_pipeline
from asago_stpa.pipeline.freeze import FreezeViolation
from asago_stpa.pipeline.stage import (
    DEFAULT_LIMITS,
    StageBlocked,
    StageContext,
    StageSpec,
    has_open_conflicts,
)
from asago_stpa.pipeline.status import completed_stages, run_status_of


def run(acquirer, snap=None, stages=None, budget=None, limits=DEFAULT_LIMITS):
    return asyncio.run(
        run_pipeline(
            snap or snapshot(),
            acquirer,
            budget or budgets(),
            limits,
            None,
            stages or fake_stages(),
        )
    )


def test_a_full_run_freezes_every_stage_and_closes():
    result = run(FakeAcquirer(FULL_REPLIES))
    snap = result.snapshot
    assert result.stopped == "done" and result.stage is None
    assert completed_stages(snap) == frozenset({1, 2, 3, 4, 5})
    assert [x.statement for x in snap.losses] == ["loss a", "loss b"]
    assert [x.id for x in snap.losses] == ["L-1", "L-2"]
    assert run_status_of(snap) == "closed"
    assert (result.requests, result.questions) == (3, 3)


def test_the_marker_lists_what_the_stage_produced():
    snap = run(FakeAcquirer(FULL_REPLIES)).snapshot
    first, second, third = snap.deterministic_runs[:3]
    assert first.action == "stage1_freeze" and first.outcome == "produced"
    assert set(first.outputs) == {"L-1", "L-2", "ANS-1", "ANS-2"}
    assert third.action == "stage3_freeze" and third.outcome == "no_output"
    assert [r.id for r in snap.deterministic_runs] == [f"DR-{n}" for n in range(1, 6)]


def test_the_bytes_do_not_depend_on_the_completion_order():
    fast_a = FakeAcquirer(FULL_REPLIES, {"t1|a|": 0.0, "t1|b|": 0.04})
    fast_b = FakeAcquirer(FULL_REPLIES, {"t1|a|": 0.04, "t1|b|": 0.0})
    one = run(fast_a).snapshot.model_dump_json()
    two = run(fast_b).snapshot.model_dump_json()
    assert one == two


def test_requests_are_recorded_in_request_id_order():
    snap = run(FakeAcquirer(FULL_REPLIES)).snapshot
    ids = [r.request_id for r in snap.requests]
    assert ids == sorted(ids) == ["t1|a|#0", "t1|b|#0", "t2|x|#0"]


async def tamper(snap, ctx):
    return snap.model_copy(update={"losses": ()})


def test_a_stage_that_changes_an_earlier_table_breaks_the_freeze():
    stages = list(fake_stages())
    stages[2] = StageSpec(number=3, name="t3", run=tamper)
    with pytest.raises(FreezeViolation, match="stage 3 changed losses"):
        run(FakeAcquirer(FULL_REPLIES), stages=stages)


def conflicting_stage(snap, ctx):
    async def work():
        def claim(number, outcome):
            return Claim(
                id=f"CL-{number}",
                subject="B-1",
                attribute="decision_rule",
                scope=ClaimScope(items=frozenset({"pay"})),
                polarity="asserts",
                value=DecisionRuleValue(kind="decision_rule", outcome=outcome),
                basis="assumption",
                evidence=(),
                rationale="test",
            )

        held = with_added(snap, claim(1, "issue"), claim(2, "withhold"))
        return with_added(held, *find_conflicts(held))

    return work()


def checkpoint_stages():
    return fake_stages(
        StageSpec(
            number=3, name="t3", run=conflicting_stage, checkpoint=has_open_conflicts
        )
    )


def test_open_conflicts_stop_the_run_at_the_stage_three_checkpoint():
    result = run(FakeAcquirer(FULL_REPLIES), stages=checkpoint_stages())
    assert (result.stopped, result.stage) == ("checkpoint", 3)
    assert completed_stages(result.snapshot) == frozenset({1, 2, 3})
    assert [c.id for c in result.snapshot.claim_conflicts] == ["CCF-1"]
    assert run_status_of(result.snapshot) == "incomplete"


def resolved(snap):
    resolution = ClaimResolution(
        id="RES-1",
        conflict="CCF-1",
        against=(("CL-1", 0), ("CL-2", 0)),
        outcome="keep",
        keep=("CL-1",),
        new_claims=(),
        reason="the owner decided",
        resolved_by="person-a",
    )
    return apply_resolution(snap, resolution)


def test_a_resolved_snapshot_resumes_at_stage_four_and_asks_nothing_again():
    stopped = run(FakeAcquirer(FULL_REPLIES), stages=checkpoint_stages()).snapshot
    ran = []

    async def fourth(snap, ctx):
        ran.append(4)
        return snap

    stages = list(checkpoint_stages())
    stages[3] = StageSpec(number=4, name="t4", run=fourth)
    acquirer = FakeAcquirer({})
    result = run(acquirer, snap=resolved(stopped), stages=stages)
    assert result.stopped == "done" and ran == [4]
    assert acquirer.requests == []
    assert completed_stages(result.snapshot) == frozenset({1, 2, 3, 4, 5})
    assert run_status_of(result.snapshot) == "closed"


def test_an_unresolved_snapshot_stops_again_without_new_requests():
    stopped = run(FakeAcquirer(FULL_REPLIES), stages=checkpoint_stages()).snapshot
    acquirer = FakeAcquirer({})
    again = run(acquirer, snap=stopped, stages=checkpoint_stages())
    assert again.snapshot == stopped and acquirer.requests == []
    assert (again.stopped, again.stage) == ("checkpoint", 3)


def test_the_request_cap_stops_the_run_with_the_requests_recorded():
    result = run(FakeAcquirer(FULL_REPLIES), budget=budgets(requests=2))
    snap = result.snapshot
    assert (result.stopped, result.stage) == ("budget", 2)
    assert snap.budget_exhausted and run_status_of(snap) == "incomplete"
    assert len(snap.requests) == 2 and len(snap.losses) == 2
    assert snap.information_items == ()
    assert completed_stages(snap) == frozenset({1})


def test_a_resumed_run_counts_the_requests_of_the_earlier_run():
    stopped = run(FakeAcquirer(FULL_REPLIES), budget=budgets(requests=2)).snapshot
    same = run(FakeAcquirer(FULL_REPLIES), snap=stopped, budget=budgets(requests=2))
    assert same.stopped == "budget" and len(same.snapshot.requests) == 2
    more = run(FakeAcquirer(FULL_REPLIES), snap=stopped, budget=budgets(requests=3))
    assert more.stopped == "done" and len(more.snapshot.requests) == 3
    assert not more.snapshot.budget_exhausted
    assert run_status_of(more.snapshot) == "closed"


def test_a_transport_failure_aborts_with_the_requests_so_far():
    class Failing(FakeAcquirer):
        async def acquire(self, request):
            if request.children[0] == "t2|x|":
                raise TransportError("down", notes=(), attempts=4)
            return await super().acquire(request)

    with pytest.raises(PipelineAborted, match="down") as caught:
        run(Failing(FULL_REPLIES))
    assert [r.request_id for r in caught.value.snapshot.requests] == [
        "t1|a|#0",
        "t1|b|#0",
    ]
    assert completed_stages(caught.value.snapshot) == frozenset({1})


def test_a_blocked_stage_leaves_an_open_question_and_stops():
    async def refuse(snap, ctx):
        raise StageBlocked("no loss after the retry")

    stages = list(fake_stages())
    stages[0] = StageSpec(number=1, name="t1", run=refuse)
    result = run(FakeAcquirer({}), stages=stages)
    assert (result.stopped, result.stage) == ("blocked", 1)
    (question,) = result.snapshot.questions
    assert question.status == "open" and question.reason == "no loss after the retry"
    assert run_status_of(result.snapshot) == "incomplete"


def test_an_unknown_answer_closes_the_run_with_unknowns():
    replies = {**FULL_REPLIES, "t1|b|": ["{}"]}
    result = run(FakeAcquirer(replies))
    assert result.stopped == "done"
    assert [x.statement for x in result.snapshot.losses] == ["loss a"]
    assert run_status_of(result.snapshot) == "closed_with_unknowns"


def test_stage_context_is_what_a_stage_receives():
    seen = []

    async def spy(snap, ctx: StageContext):
        seen.append((ctx.limits.concurrency, ctx.meter.requests))
        await gather_asks(ctx, [call("z", "spy")])
        return record_calls(snap, [])

    stages = (StageSpec(number=1, name="spy", run=spy),) + tuple(
        StageSpec(number=n, name=f"t{n}", run=stage_idle) for n in range(2, 6)
    )
    acquirer = FakeAcquirer({"spy|z|": [reply("z")]})
    run(
        acquirer,
        stages=stages,
        limits=DEFAULT_LIMITS.model_copy(update={"concurrency": 2}),
    )
    assert seen == [(2, 0)]
    assert Pair(value="z")
