"""The correction asks for a short reply when the last one was cut off."""

import asyncio

from helpers import FakeAcquirer, budgets, call, reply, snapshot

from asago_stpa.acquire.protocol import Submission, TransportInfo
from asago_stpa.acquire.replay import Recorder, ReplayAcquirer
from asago_stpa.pipeline.calls import CUT_OFF_HINT, ask, user_for
from asago_stpa.pipeline.dag import make_context
from asago_stpa.pipeline.stage import Limits


def context(acquirer):
    return make_context(snapshot(), acquirer, budgets(50), Limits(concurrency=4), None)


class Finishing(FakeAcquirer):
    """A scripted acquirer that reports a finish reason for each reply."""

    def __init__(self, replies, reasons):
        super().__init__(replies)
        self.reasons = list(reasons)

    async def acquire(self, request) -> Submission:
        sub = await super().acquire(request)
        reason = self.reasons.pop(0) if len(self.reasons) > 1 else self.reasons[0]
        return sub.model_copy(update={"detail": TransportInfo(finish_reason=reason)})


def run_ask(acquirer):
    return asyncio.run(ask(context(acquirer), call("a")))


def test_the_hint_is_one_line_and_names_no_case():
    assert "\n" not in CUT_OFF_HINT
    assert "concise" in CUT_OFF_HINT.lower()


def test_user_for_adds_the_hint_to_the_correction_only_when_cut_off():
    c = call("a", user="ask")
    plain = user_for(c, 1, ("value: missing",))
    hinted = user_for(c, 1, ("value: missing",), cut_off=True)
    assert CUT_OFF_HINT not in plain
    assert hinted.startswith(plain) and hinted.endswith(CUT_OFF_HINT)
    assert user_for(c, 0, ("p",), cut_off=True) == "ask"
    assert user_for(c, 2, ("p",), cut_off=True) == "ask"
    assert user_for(c, 1, (), cut_off=True) == "ask"


def test_a_reply_cut_off_before_it_parsed_gets_the_hint_on_the_correction():
    acq = Finishing({"t1|a|": ['{"value": "x', reply("ok")]}, ["repetition", "stop"])
    result = run_ask(acq)
    assert result.answered and result.attempts == 2
    assert CUT_OFF_HINT not in acq.requests[0].user
    assert CUT_OFF_HINT in acq.requests[1].user


def test_a_reply_stopped_at_the_length_limit_gets_the_hint_too():
    acq = Finishing({"t1|a|": ['{"value":', reply("ok")]}, ["length", "stop"])
    run_ask(acq)
    assert CUT_OFF_HINT in acq.requests[1].user


def test_a_parse_failure_with_a_normal_stop_gets_no_hint():
    acq = Finishing({"t1|a|": ["not json", reply("ok")]}, ["stop"])
    run_ask(acq)
    assert CUT_OFF_HINT not in acq.requests[1].user


def test_a_complete_reply_that_a_check_rejects_gets_no_hint_even_if_cut_late():
    acq = Finishing({"t1|a|": [reply("bad"), reply("ok")]}, ["length", "stop"])
    ctx = context(acq)

    def check(output):
        return ("value: not allowed",) if output.value == "bad" else ()

    result = asyncio.run(ask(ctx, call("a"), check))
    assert result.answered
    assert CUT_OFF_HINT not in acq.requests[1].user


def test_the_hint_is_not_carried_to_the_third_attempt():
    acq = Finishing(
        {"t1|a|": ['{"value":', '{"value":', reply("ok")]},
        ["repetition", "repetition", "stop"],
    )
    result = run_ask(acq)
    assert result.answered and result.attempts == 3
    assert CUT_OFF_HINT in acq.requests[1].user
    assert CUT_OFF_HINT not in acq.requests[2].user


def test_a_recorded_cut_off_and_its_hinted_retry_replay_the_same(tmp_path):
    path = tmp_path / "replay.jsonl"
    live = Finishing({"t1|a|": ['{"value":', reply("ok")]}, ["repetition", "stop"])
    first = run_ask(Recorder(live, path))
    assert first.answered and CUT_OFF_HINT in live.requests[1].user
    replay = ReplayAcquirer(path)
    second = run_ask(replay)
    assert second == first
    assert replay.info().hits == 2 and replay.info().fallbacks == 0
