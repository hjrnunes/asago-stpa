import asyncio

import pytest
from helpers import FakeAcquirer, Pair, budgets, call, reply, snapshot

from asago_stpa.acquire.protocol import TransportError
from asago_stpa.model.ledger import INVALID_AFTER_CORRECTIONS
from asago_stpa.pipeline.calls import (
    ABORT_REASON,
    BUDGET_REASON,
    ask,
    gather_asks,
    gather_checked,
    parse,
    record_calls,
    render_request,
    unfenced,
    user_for,
)
from asago_stpa.pipeline.dag import make_context
from asago_stpa.pipeline.stage import DEFAULT_LIMITS, Limits


def context(acquirer, requests=50, concurrency=4):
    limits = Limits(concurrency=concurrency)
    return make_context(snapshot(), acquirer, budgets(requests), limits, None)


def run(coro):
    return asyncio.run(coro)


def test_unfenced_strips_a_markdown_fence():
    assert unfenced('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert unfenced('  {"a": 1} ') == '{"a": 1}'


def test_parse_reports_the_path_of_each_problem():
    output, problems = parse(Pair, '{"other": 1}')
    assert output is None
    assert any(p.startswith("value:") for p in problems)
    assert any(p.startswith("other:") for p in problems)
    assert parse(Pair, reply("x")) == (Pair(value="x"), ())


def test_each_attempt_has_its_own_replay_identity():
    c = call("a")
    first, second, third = (render_request(c, c.user, n) for n in range(3))
    assert len({first.prompt_hash, second.prompt_hash, third.prompt_hash}) == 3
    assert first.request_id == "t1|a|#0"
    assert first.children == ("t1|a|",)
    assert first.schema_hash == second.schema_hash
    assert first.reply_schema["required"] == ["value"]


def test_the_correction_lists_the_problems_and_the_others_do_not():
    c = call("a", user="ask")
    assert user_for(c, 0, ("p",)) == "ask"
    assert user_for(c, 2, ("p",)) == "ask"
    assert user_for(c, 1, ()) == "ask"
    corrected = user_for(c, 1, ("value: missing",))
    assert corrected.startswith("ask") and "- value: missing" in corrected


def test_a_valid_first_reply_is_accepted_with_one_attempt():
    acq = FakeAcquirer({"t1|a|": [reply("ok")]})
    ctx = context(acq)
    result = run(ask(ctx, call("a")))
    assert result.output == Pair(value="ok")
    assert (result.attempts, result.reason, result.answered) == (1, None, True)
    assert result.request_id == "t1|a|#0"
    assert ctx.meter.requests == 1 and ctx.meter.tokens == 15


def test_a_bad_reply_gets_one_correction_that_names_the_problem():
    acq = FakeAcquirer({"t1|a|": ["{}", reply("ok")]})
    result = run(ask(context(acq), call("a")))
    assert result.attempts == 2 and result.answered
    assert "value" in acq.requests[1].user
    assert acq.requests[0].user == "ask"


def test_a_second_bad_reply_gets_a_fresh_ask_of_the_original_prompt():
    acq = FakeAcquirer({"t1|a|": ["{}", "{}", reply("ok")]})
    result = run(ask(context(acq), call("a")))
    assert result.attempts == 3 and result.answered
    assert acq.requests[2].user == "ask"
    assert acq.requests[2].prompt_hash != acq.requests[0].prompt_hash


def test_three_bad_replies_end_unknown_with_the_first_problem():
    acq = FakeAcquirer({"t1|a|": ["{}"]})
    ctx = context(acq)
    result = run(ask(ctx, call("a")))
    assert not result.answered and result.attempts == 3
    assert result.reason.startswith(f"{INVALID_AFTER_CORRECTIONS}: ")
    assert ctx.meter.requests == 3
    assert {r.outcome for r in ctx.meter.records.values()} == {"decode_failed"}


def test_a_check_problem_triggers_the_correction():
    acq = FakeAcquirer({"t1|a|": [reply("bad"), reply("good")]})

    def check(output):
        return ("value must be good",) if output.value != "good" else ()

    result = run(ask(context(acq), call("a"), check))
    assert result.output == Pair(value="good") and result.attempts == 2
    assert "value must be good" in acq.requests[1].user


def test_the_request_cap_is_exact_and_marks_the_meter_exhausted():
    acq = FakeAcquirer({"t1|a|": [reply("a")], "t1|b|": [reply("b")]})
    ctx = context(acq, requests=1)
    results = run(gather_asks(ctx, [call("a"), call("b")]))
    assert [r.answered for r in results] == [True, False]
    assert results[1].reason == BUDGET_REASON
    assert ctx.meter.exhausted and ctx.meter.requests == 1 and len(acq.requests) == 1


def test_each_call_gets_its_own_check():
    acq = FakeAcquirer({"t1|a|": [reply("a")] * 3, "t1|b|": [reply("b")]})

    def check_of(c):
        return lambda _out: ("never fits",) if c.key.subject == "a" else ()

    results = run(gather_checked(context(acq), [call("a"), call("b")], check_of))
    assert [r.answered for r in results] == [False, True]


def test_the_token_cap_stops_the_next_request():
    acq = FakeAcquirer({"t1|a|": [reply("a")], "t1|b|": [reply("b")]})
    ctx = make_context(snapshot(), acq, budgets(50, 15), Limits(concurrency=1), None)
    results = run(gather_asks(ctx, [call("a"), call("b")]))
    assert [r.answered for r in results] == [True, False]
    assert ctx.meter.exhausted


def test_a_transport_failure_aborts_the_meter_without_raising():
    class Failing:
        async def acquire(self, request):
            raise TransportError("gateway down", notes=("x",), attempts=4)

    ctx = context(Failing())
    result = run(ask(ctx, call("a")))
    assert result.reason == ABORT_REASON and not result.answered
    assert ctx.meter.aborted == "gateway down"
    assert run(ask(ctx, call("b"))).reason == ABORT_REASON


def test_concurrency_never_passes_the_limit():
    keys = [f"s{n}" for n in range(8)]
    acq = FakeAcquirer(
        {f"t1|{k}|": [reply(k)] for k in keys},
        {f"t1|{k}|": 0.01 for k in keys},
    )
    run(gather_asks(context(acq, concurrency=3), [call(k) for k in keys]))
    assert acq.peak == 3


def test_results_come_back_in_key_order_whatever_finishes_first():
    delays = {"t1|a|": 0.05, "t1|b|": 0.0}
    acq = FakeAcquirer({"t1|a|": [reply("a")], "t1|b|": [reply("b")]}, delays)
    results = run(gather_asks(context(acq), [call("b"), call("a")]))
    assert [r.call.key.subject for r in results] == ["a", "b"]


def test_record_calls_writes_questions_and_answers_in_key_order():
    acq = FakeAcquirer({"t1|a|": [reply("a")], "t1|b|": ["{}"]})
    results = run(gather_asks(context(acq), [call("b"), call("a")]))
    snap = record_calls(snapshot(), results)
    assert [q.key.subject for q in snap.questions] == ["a", "b"]
    assert [q.status for q in snap.questions] == ["answered", "unknown"]
    (answer,) = snap.answers
    assert answer.id == "ANS-1" and snap.questions[0].answer == "ANS-1"
    assert answer.payload_json == '{"value":"a"}'
    assert snap.questions[1].attempts == 2
    assert snap.questions[1].reason.startswith(INVALID_AFTER_CORRECTIONS)


def test_record_calls_refuses_a_key_the_ledger_holds():
    acq = FakeAcquirer({"t1|a|": [reply("a")]})
    results = run(gather_asks(context(acq), [call("a")]))
    snap = record_calls(snapshot(), results)
    with pytest.raises(ValueError, match="already holds t1\\|a\\|"):
        record_calls(snap, results)


def test_the_observer_hears_each_request():
    notes = []
    acq = FakeAcquirer({"t1|a|": ["{}", reply("ok")]})
    ctx = make_context(snapshot(), acq, budgets(), DEFAULT_LIMITS, notes.append)
    run(ask(ctx, call("a")))
    assert [(n.request.attempt, n.outcome) for n in notes] == [
        (0, "rejected"),
        (1, "applied"),
    ]


def test_the_final_attempt_uses_the_last_check_whatever_failed_before():
    # The first reply fails the schema, so the check never ran on attempt 0; the
    # last check still belongs to attempt 2 and no earlier one.
    seen = []

    def check(output):
        seen.append("check")
        return ("still bad",)

    def last(output):
        seen.append("last")
        return ()

    acq = FakeAcquirer({"t1|a|": ["not json", reply("x"), reply("x")]})
    result = run(ask(context(acq), call("a"), check, last))
    assert result.answered and result.attempts == 3
    assert seen == ["check", "last"]


def test_without_a_last_check_the_final_attempt_uses_the_check():
    acq = FakeAcquirer({"t1|a|": [reply("x")]})
    result = run(ask(context(acq), call("a"), lambda _o: ("bad",)))
    assert not result.answered and result.attempts == 3
