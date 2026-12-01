"""The exact request, record and note of one call, and how a call ends."""

import asyncio

import pytest
from helpers import FakeAcquirer, Pair, budgets, call, reply, snapshot

from asago_stpa.acquire.protocol import (
    ChildInfo,
    Submission,
    TransportError,
    Usage,
)
from asago_stpa.model.base import Frozen
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.pipeline.calls import (
    ABORT_REASON,
    BUDGET_REASON,
    PROBLEM_LIMIT,
    Call,
    CallResult,
    _answer_of,
    _attempt,
    ask,
    digest,
    gather_asks,
    parse,
    record_calls,
    render_request,
    user_for,
)
from asago_stpa.pipeline.dag import make_context
from asago_stpa.pipeline.obligations import obligations_for
from asago_stpa.pipeline.stage import DEFAULT_LIMITS


class Inner(Frozen):
    value: str


class Outer(Frozen):
    inner: Inner


class Profiled:
    """Answers every request with the same reply and a named model profile."""

    def __init__(self, content: str) -> None:
        self.content = content

    async def acquire(self, request):
        return Submission(
            request_id=request.request_id,
            content=self.content,
            acquirer="scripted",
            model_profile="model-a",
            usage=Usage(input_tokens=7, output_tokens=3),
            transport_retries=2,
        )


def run(coro):
    return asyncio.run(coro)


def context(acquirer, notes=None, requests=50):
    return make_context(snapshot(), acquirer, budgets(requests), DEFAULT_LIMITS, notes)


def test_a_request_names_its_one_child_and_starts_at_the_base_revision():
    c = call("a")
    request = render_request(c, c.user, 1)
    assert request.child_info == (ChildInfo(child="c1", key=c.key, subject_labels=()),)
    assert request.alias_hash == digest("")
    assert request.base_rev == 0
    assert request.attempt == 1


def test_the_correction_lists_each_problem_on_its_own_line():
    c = call("a", user="ask")
    text = user_for(c, 1, ("one", "two"))
    assert text == (
        "ask\n\nYour previous reply was rejected for these problems:\n"
        "- one\n- two\nReply again with the full corrected JSON object."
    )


def test_the_correction_counts_the_problems_beyond_the_limit():
    c = call("a", user="ask")
    problems = tuple(f"p{n}" for n in range(PROBLEM_LIMIT + 3))
    text = user_for(c, 1, problems)
    assert f"- p{PROBLEM_LIMIT - 1}\n- and 3 more of the same kinds\n" in text
    assert f"p{PROBLEM_LIMIT}" not in text


def test_a_problem_in_a_nested_field_names_its_whole_path():
    output, problems = parse(Outer, '{"inner": {}}')
    assert output is None
    assert problems == ("inner.value: Field required",)


def test_a_problem_with_no_path_names_the_reply():
    output, problems = parse(Outer, "[]")
    assert output is None
    assert len(problems) == 1 and problems[0].startswith("reply: ")


def test_an_accepted_request_is_recorded_with_what_the_reply_cost():
    ctx = context(Profiled(reply("ok")))
    result = run(ask(ctx, call("a")))
    (record,) = ctx.meter.records.values()
    assert result.answered
    assert record.model_profile == "model-a"
    assert (record.input_tokens, record.output_tokens) == (7, 3)
    assert record.transport_retries == 2
    assert record.outcome == "applied"
    assert record.unknown_children == ()
    assert record.reply_digest == digest(reply("ok"))


def test_a_rejected_request_is_recorded_with_the_question_it_left_unknown():
    ctx = context(Profiled("{}"))
    run(ask(ctx, call("a")))
    records = sorted(ctx.meter.records.values(), key=lambda r: r.request_id)
    assert [r.outcome for r in records] == ["decode_failed"] * 3
    assert {r.unknown_children for r in records} == {("t1|a|",)}


def test_the_observer_gets_the_whole_note_of_each_request():
    notes = []
    acq = FakeAcquirer({"t1|a|": ["{}", reply("ok")]})
    run(ask(context(acq, notes.append), call("a")))
    rejected, applied = notes
    assert rejected.submission is not None and applied.submission is not None
    assert rejected.error is None and applied.error is None
    assert applied.problems == ()
    assert len(rejected.problems) == 1 and rejected.problems[0].startswith("value:")
    assert applied.request.attempt == 1 and rejected.request.attempt == 0


def test_a_transport_failure_reaches_the_observer_with_its_text_and_error():
    notes = []
    error = TransportError("gateway down", notes=("x",), attempts=4)

    class Failing:
        async def acquire(self, request):
            raise error

    run(ask(context(Failing(), notes.append), call("a")))
    (note,) = notes
    assert note.outcome == "failed"
    assert note.submission is None
    assert note.error == str(error)
    assert note.problems == ()
    assert note.failure is error
    assert note.request.request_id == "t1|a|#0"


def test_a_call_that_stops_after_a_correction_counts_both_attempts():
    class Dies:
        def __init__(self):
            self.sent = 0

        async def acquire(self, request):
            self.sent += 1
            if self.sent == 2:
                raise TransportError("gateway down", notes=(), attempts=1)
            return Submission(
                request_id=request.request_id,
                content="{}",
                acquirer="scripted",
                model_profile=None,
                usage=Usage(input_tokens=1, output_tokens=1),
            )

    result = run(ask(context(Dies()), call("a")))
    assert (result.attempts, result.reason) == (2, ABORT_REASON)
    assert result.content == "" and result.request_id is None


def test_a_call_the_budget_stops_is_empty_and_counts_one_attempt():
    result = run(ask(context(FakeAcquirer({}), requests=0), call("a")))
    assert (result.attempts, result.reason) == (1, BUDGET_REASON)
    assert result.content == "" and result.request_id is None


def test_a_recorded_question_names_the_obligations_of_its_family():
    action = "stage1_purpose"
    assert obligations_for(action)
    key = QuestionKey(action=action, subject="s", scope="")
    c = Call(key=key, system="system", user="ask", output=Pair)
    result = CallResult(c, Pair(value="x"), None, 1, "rid", reply("x"))
    snap = record_calls(snapshot(), (result,))
    (question,) = snap.questions
    assert question.obligations == obligations_for(action)
    assert question.attempts == 0


def test_an_answer_needs_an_output_and_a_request_id_each():
    c = call("a")
    for output, request_id in ((None, "rid"), (Pair(value="x"), None), (None, None)):
        result = CallResult(c, output, "r", 1, request_id, "")
        with pytest.raises(ValueError, match="t1\\|a\\| has no accepted reply"):
            _answer_of(result, "ANS-1")


def test_the_results_of_a_budget_stop_leave_the_ledger_questions_unknown():
    acq = FakeAcquirer({"t1|a|": [reply("a")]})
    results = run(gather_asks(context(acq, requests=0), [call("a")]))
    snap = record_calls(snapshot(), results)
    (question,) = snap.questions
    assert question.status == "unknown" and question.reason == BUDGET_REASON


def test_an_attempt_that_fails_or_is_accepted_reports_no_cut_off():
    failed = run(
        _attempt(
            context(FakeAcquirer({}), requests=0),
            call("a"),
            0,
            ((), False),
            lambda r: (),
        )
    )
    assert failed[0].reason == BUDGET_REASON
    assert failed[1:] == ((), False)
    taken = run(
        _attempt(context(Profiled(reply("x"))), call("a"), 0, ((), False), lambda r: ())
    )
    assert taken[0].reason is None
    assert taken[1:] == ((), False)
