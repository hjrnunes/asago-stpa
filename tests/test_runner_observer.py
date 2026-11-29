"""The observer of the runner: one event for each model request, in request
order, after the request ends. Every run here uses a scripted acquirer."""

import asyncio
from pathlib import Path

import pytest
from runner_helpers import ConstantAcquirer, CountingAcquirer, FailingAcquirer

from asago_stpa.acquire.protocol import (
    RenderedRequest,
    Submission,
    TransportError,
    TransportInfo,
    Usage,
)
from asago_stpa.acquire.replay import ReplayAcquirer
from asago_stpa.diagnostics import RequestEvent
from asago_stpa.model.ledger import Budgets
from asago_stpa.replies.compile import CAUSE_PROBLEMS
from asago_stpa.runner import RunAborted, resume, run, run_pass
from asago_stpa.testing.scripted import ScriptedAcquirer

NO_CHILDREN = '{"children": {}}'


def observed(pay_input, acquirer, budgets) -> tuple[list[RequestEvent], object]:
    events: list[RequestEvent] = []
    result = asyncio.run(run(pay_input, acquirer, budgets, events.append))
    return events, result


def test_a_run_without_an_observer_equals_a_run_with_one(pay_input):
    budgets = Budgets(max_requests=3)
    plain = asyncio.run(run(pay_input, ScriptedAcquirer(()), budgets))
    events, watched = observed(pay_input, ScriptedAcquirer(()), budgets)
    assert watched.snapshot.model_dump_json() == plain.snapshot.model_dump_json()
    assert len(events) == 3


def test_the_observer_hears_each_request_once_and_in_order(pay_input):
    acquirer = CountingAcquirer()
    events, result = observed(pay_input, acquirer, Budgets(max_requests=4))
    records = result.snapshot.requests
    assert len(events) == len(records) == len(acquirer.calls) == 4
    assert [e.request_id for e in events] == [r.request_id for r in records]
    assert [e.request_id for e in events] == [c.request_id for c in acquirer.calls]
    assert [e.outcome for e in events] == [r.outcome for r in records]
    assert [e.attempt for e in events] == [r.attempt for r in records]
    assert [e.family for e in events] == [r.family for r in records]
    assert [len(e.children) for e in events] == [len(r.children) for r in records]
    assert [e.children for e in events] == [c.children for c in acquirer.calls]
    assert all(isinstance(e, RequestEvent) for e in events)


def test_an_event_holds_the_widths_of_the_prompt_it_followed(pay_input):
    acquirer = CountingAcquirer()
    events, _ = observed(pay_input, acquirer, Budgets(max_requests=3))
    assert [e.system_chars for e in events] == [len(c.system) for c in acquirer.calls]
    assert [e.user_chars for e in events] == [len(c.user) for c in acquirer.calls]
    assert all(e.system_chars > 0 and e.user_chars > 0 for e in events)
    assert len({e.user_chars for e in events}) > 1


def test_an_event_holds_the_pass_of_the_snapshot_the_request_was_prepared_on(pay_input):
    events, result = observed(pay_input, CountingAcquirer(), Budgets(max_requests=4))
    passes = [e.pass_index for e in events]
    assert passes == sorted(passes) and passes[0] == 1
    assert passes[-1] == result.snapshot.pass_index


def test_a_reply_that_leaves_a_child_out_records_its_reason(pay_input):
    events, _ = observed(
        pay_input, ConstantAcquirer(NO_CHILDREN), Budgets(max_requests=3)
    )
    first = events[0]
    assert first.outcome == "partial" and first.decoded is True
    assert first.corrections == ("c1: the reply holds no child 'c1'",)
    assert first.reply_chars == len(NO_CHILDREN)
    batch = next(e for e in events if len(e.children) > 1)
    assert len(batch.corrections) == len(batch.children)
    assert batch.corrections[1] == "c2: the reply holds no child 'c2'"


class Cut(ConstantAcquirer):
    """Replies with text that stops inside a string and reports the token limit."""

    async def acquire(self, request: RenderedRequest) -> Submission:
        reply = await super().acquire(request)
        detail = TransportInfo(finish_reason="length", reasoning_tokens=None)
        return reply.model_copy(update={"detail": detail})


def test_a_reply_cut_at_the_limit_asks_again_with_the_cut_off_wording(pay_input):
    events, _ = observed(
        pay_input, Cut('{"children": {"c1": {"kind": "ans'), Budgets(max_requests=2)
    )
    assert events[0].corrections == ("c1: " + CAUSE_PROBLEMS["cut_off"],)
    assert events[1].corrections == ("c1: identical_failure",)


def test_a_repeated_failure_records_the_reason_that_ended_the_question(pay_input):
    events, _ = observed(
        pay_input, ConstantAcquirer(NO_CHILDREN), Budgets(max_requests=3)
    )
    assert events[1].corrections == ("c1: identical_failure",)
    assert events[1].attempt == 1


def test_a_reply_that_does_not_decode_records_the_failure(pay_input):
    events, result = observed(
        pay_input, ConstantAcquirer("not json"), Budgets(max_requests=2)
    )
    first, second = events
    assert (first.outcome, first.decoded) == ("decode_failed", False)
    assert first.corrections == (
        "c1: the reply was not valid JSON for the schema: "
        "Expecting value at line 1, column 1",
    )
    assert (second.outcome, second.decoded) == ("identical_failure", False)
    assert second.corrections == ("c1: identical_failure",)
    assert [e.outcome for e in events] == [r.outcome for r in result.snapshot.requests]


def test_no_event_holds_the_text_of_the_reply(pay_input):
    secret = "secret-reply-text"
    events, _ = observed(
        pay_input, ConstantAcquirer("not json " + secret), Budgets(max_requests=2)
    )
    assert secret not in "".join(e.model_dump_json() for e in events)


class Reporting:
    """Answers as an empty script does and reports what the transport would."""

    def __init__(self) -> None:
        self.contents: list[str] = []
        self._inner = ScriptedAcquirer(())

    async def acquire(self, request: RenderedRequest) -> Submission:
        reply = await self._inner.acquire(request)
        self.contents.append(reply.content)
        return reply.model_copy(
            update={
                "acquirer": "llm",
                "model_profile": "fam-alpha",
                "usage": Usage(input_tokens=30, output_tokens=12),
                "transport_retries": 1,
                "detail": TransportInfo(finish_reason="length", reasoning_tokens=9),
            }
        )


def test_an_event_holds_what_the_transport_reported(pay_input):
    acquirer = Reporting()
    events, result = observed(pay_input, acquirer, Budgets(max_requests=2))
    first = events[0]
    assert (first.acquirer, first.model_profile) == ("llm", "fam-alpha")
    assert (first.input_tokens, first.output_tokens) == (30, 12)
    assert (first.reasoning_tokens, first.finish_reason) == (9, "length")
    assert first.transport_retries == 1
    assert first.reply_chars == len(acquirer.contents[0]) > 0
    assert events[1].reply_chars == len(acquirer.contents[1])
    assert result.snapshot.requests[0].input_tokens == 30


@pytest.mark.usefixtures("no_roots")
def test_an_applied_reply_has_no_correction(pay_input):
    events, _ = observed(pay_input, CountingAcquirer(), Budgets(max_requests=1))
    assert events[0].outcome == "applied" and events[0].decoded is True
    assert events[0].corrections == ()


class Recording:
    """Fails with `error` after `after` requests and notes what happens in order."""

    def __init__(self, error: Exception, after: int, log: list[str]) -> None:
        self.error = error
        self.after = after
        self.log = log
        self.calls: list[RenderedRequest] = []
        self._inner = ScriptedAcquirer(())

    async def acquire(self, request: RenderedRequest) -> Submission:
        self.calls.append(request)
        self.log.append("acquire")
        if len(self.calls) > self.after:
            raise self.error
        return await self._inner.acquire(request)


def test_an_event_comes_after_its_request_and_before_the_next(pay_input):
    log: list[str] = []
    acquirer = Recording(TransportError("down"), after=3, log=log)
    with pytest.raises(RunAborted):
        asyncio.run(run(pay_input, acquirer, Budgets(), lambda e: log.append("event")))
    assert log == ["acquire", "event"] * 4


def test_a_failed_transport_gives_an_event_with_the_class_of_the_error(pay_input):
    log: list[str] = []
    acquirer = Recording(TransportError("down: sk-hidden"), after=1, log=log)
    events: list[RequestEvent] = []
    with pytest.raises(RunAborted) as raised:
        asyncio.run(run(pay_input, acquirer, Budgets(), events.append))
    failed = events[-1]
    assert len(events) == 2 and events[0].outcome != "transport_error"
    assert failed.outcome == "transport_error" and failed.decoded is None
    assert failed.error == "TransportError"
    assert failed.request_id == acquirer.calls[-1].request_id
    assert failed.children == acquirer.calls[-1].children
    assert failed.system_chars == len(acquirer.calls[-1].system)
    assert failed.user_chars == len(acquirer.calls[-1].user)
    assert (failed.acquirer, failed.finish_reason, failed.reasoning_tokens) == (
        None,
        None,
        None,
    )
    assert (failed.input_tokens, failed.output_tokens, failed.reply_chars) == (0, 0, 0)
    assert failed.corrections == ()
    assert "sk-hidden" not in failed.model_dump_json()
    assert "sk-hidden" in str(raised.value)


def test_a_failing_acquirer_without_an_observer_still_aborts(pay_input):
    with pytest.raises(RunAborted):
        asyncio.run(run(pay_input, FailingAcquirer(after=1), Budgets()))


def test_a_replay_miss_gives_an_event_with_the_class_of_the_miss(
    pay_input, tmp_path: Path
):
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    events: list[RequestEvent] = []
    with pytest.raises(RunAborted):
        asyncio.run(run(pay_input, ReplayAcquirer(empty), Budgets(), events.append))
    (only,) = events
    assert only.outcome == "transport_error" and only.error == "ReplayMiss"
    assert "no recorded reply" not in only.model_dump_json()


def test_an_aborted_request_adds_no_second_event(pay_input):
    events: list[RequestEvent] = []
    with pytest.raises(RunAborted):
        asyncio.run(run(pay_input, FailingAcquirer(after=0), Budgets(), events.append))
    assert len(events) == 1


def test_run_pass_and_resume_pass_the_observer_on(pay_input):
    half = asyncio.run(run(pay_input, ScriptedAcquirer(()), Budgets(max_requests=2)))
    snap = half.snapshot.model_copy(update={"budget_exhausted": False})
    in_pass: list[RequestEvent] = []
    after_pass = asyncio.run(
        run_pass(
            snap, ScriptedAcquirer(()), Budgets(max_requests=4), observer=in_pass.append
        )
    )
    assert len(in_pass) == len(after_pass.requests) - 2 == 2
    resumed: list[RequestEvent] = []
    done = asyncio.run(
        resume(snap, ScriptedAcquirer(()), Budgets(max_requests=3), resumed.append)
    )
    assert len(resumed) == len(done.snapshot.requests) - 2 == 1
    assert resumed[0].request_id == done.snapshot.requests[2].request_id


def test_a_resumed_run_with_a_pass_budget_of_one_still_reports(pay_input):
    events, result = observed(pay_input, ScriptedAcquirer(()), Budgets(max_passes=1))
    assert len(events) == result.requests > 0
