"""What the stage runner writes: the context, the marker and the blocking question."""

import asyncio

from helpers import FULL_REPLIES, FakeAcquirer, budgets, fake_stages, snapshot

from asago_stpa.pipeline.dag import (
    PipelineAborted,
    blocked,
    make_context,
    run_pipeline,
    with_marker,
)
from asago_stpa.pipeline.stage import DEFAULT_LIMITS, StageSpec


def test_an_abort_is_no_transport_failure_unless_it_says_so():
    snap = snapshot()
    assert PipelineAborted("miss", snap).transport is False
    assert PipelineAborted("down", snap, transport=True).transport is True


def test_a_resumed_run_starts_its_meter_at_what_the_earlier_run_spent():
    first = asyncio.run(
        run_pipeline(
            snapshot(),
            FakeAcquirer(FULL_REPLIES),
            budgets(),
            DEFAULT_LIMITS,
            None,
            fake_stages(),
        )
    )
    ctx = make_context(
        first.snapshot, FakeAcquirer({}), budgets(), DEFAULT_LIMITS, None
    )
    assert ctx.meter.requests == 3
    assert ctx.meter.tokens == 3 * (10 + 5)


def test_the_marker_of_a_stage_has_no_subject_and_no_scope():
    before = snapshot()
    marker = with_marker(before, before, 2).deterministic_runs[-1]
    assert (marker.action, marker.subject, marker.scope) == ("stage2_freeze", "", "")
    assert marker.outcome == "no_output" and marker.outputs == ()


def test_a_blocked_stage_leaves_one_open_question_with_the_reason():
    spec = StageSpec(number=3, name="t3", run=fake_stages()[2].run)
    held = blocked(snapshot(), spec, "no tools given")
    (question,) = held.questions
    assert question.key.action == "t3"
    assert question.key.subject == "doc-use-case"
    assert question.key.scope == ""
    assert question.status == "open"
    assert question.template_hash == ""
    assert question.reason == "no tools given"


def test_the_observer_of_a_run_hears_its_requests():
    notes = []
    asyncio.run(
        run_pipeline(
            snapshot(),
            FakeAcquirer(FULL_REPLIES),
            budgets(),
            DEFAULT_LIMITS,
            notes.append,
            fake_stages(),
        )
    )
    assert [n.request.request_id for n in notes if n.outcome == "applied"] != []
