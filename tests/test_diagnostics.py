"""The diagnostics log: the event, its line, the reasons it carries and the
appender. No test here reaches a model or a network."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from asago_stpa.acquire.protocol import Submission, Usage
from asago_stpa.diagnostics import (
    REASON_LIMIT,
    DiagnosticsLog,
    RequestEvent,
    TimedAcquirer,
    append_line,
    clip,
    correction_reasons,
    event_line,
    rejection,
    request_record,
)
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.ledger import (
    IDENTICAL_FAILURE,
    INVALID_AFTER_CORRECTIONS,
    Question,
    QuestionKey,
    RequestRecord,
)

LINE_KEYS = [
    "acquirer",
    "attempt",
    "attempt_errors",
    "children",
    "corrections",
    "decoded",
    "error",
    "family",
    "finish_reason",
    "input_tokens",
    "max_completion_tokens",
    "model_profile",
    "outcome",
    "output_tokens",
    "pass_index",
    "reasoning_tokens",
    "reply_chars",
    "request_id",
    "seconds",
    "stream_chunks",
    "system_chars",
    "transport_retries",
    "user_chars",
    "whitespace_cut",
]


def event(**changes) -> RequestEvent:
    fields = {
        "request_id": "0123456789abcdef",
        "family": "fam-x",
        "attempt": 1,
        "pass_index": 2,
        "children": ("act|subj|scope", "act|other|"),
        "system_chars": 100,
        "user_chars": 250,
        "outcome": "partial",
        "decoded": True,
        "corrections": ("c2: bad",),
        "acquirer": "llm",
        "model_profile": "fam-alpha",
        "input_tokens": 11,
        "output_tokens": 7,
        "reasoning_tokens": 5,
        "finish_reason": "length",
        "max_completion_tokens": 8192,
        "transport_retries": 1,
        "reply_chars": 42,
    }
    return RequestEvent(**(fields | changes))


def question(key: QuestionKey, **fields) -> Question:
    return Question(
        key=key,
        status=fields.pop("status", "open"),
        deps=QuestionDeps(),
        subjects=(),
        template_hash="h",
        **fields,
    )


def record(request_id: str, outcome: str = "applied") -> RequestRecord:
    return RequestRecord(
        request_id=request_id,
        family="fam-x",
        children=(),
        attempt=0,
        acquirer="a",
        model_profile=None,
        input_tokens=0,
        output_tokens=0,
        transport_retries=0,
        outcome=outcome,
        reply_digest="d",
    )


# The line.


def test_a_line_is_one_compact_object_with_sorted_keys():
    line = event_line(event(), 1.23456)
    assert line == (
        '{"acquirer":"llm","attempt":1,"attempt_errors":[],"children":["act|subj|scope","act|other|"],'
        '"corrections":["c2: bad"],"decoded":true,"error":null,"family":"fam-x",'
        '"finish_reason":"length","input_tokens":11,"max_completion_tokens":8192,'
        '"model_profile":"fam-alpha",'
        '"outcome":"partial","output_tokens":7,"pass_index":2,"reasoning_tokens":5,'
        '"reply_chars":42,"request_id":"0123456789abcdef","seconds":1.235,'
        '"stream_chunks":null,"system_chars":100,"transport_retries":1,"user_chars":250,"whitespace_cut":null}'
    )


def test_a_line_holds_exactly_the_documented_keys():
    assert sorted(json.loads(event_line(event(), 0.0))) == LINE_KEYS
    assert list(json.loads(event_line(event(), 0.0))) == LINE_KEYS


def test_a_line_has_no_newline_and_escapes_what_is_not_ascii():
    text = "c1: caf\u00e9 \u2014 line\nbreak\u2028"
    line = event_line(event(corrections=(text,)), 0.0)
    assert "\n" not in line and "\r" not in line and "\u2028" not in line
    assert line.isascii()
    assert json.loads(line)["corrections"] == [text]


def test_a_line_of_a_failed_request_has_nulls_and_zeros():
    failed = RequestEvent(
        request_id="r",
        family="f",
        attempt=0,
        pass_index=1,
        children=("a|b|",),
        system_chars=1,
        user_chars=2,
        outcome="transport_error",
        decoded=None,
        error="TransportError",
    )
    data = json.loads(event_line(failed, 0.0))
    assert data["decoded"] is None and data["error"] == "TransportError"
    assert data["acquirer"] is None and data["finish_reason"] is None
    assert data["reasoning_tokens"] is None and data["model_profile"] is None
    assert data["max_completion_tokens"] is None
    assert data["input_tokens"] == 0 and data["output_tokens"] == 0
    assert data["reply_chars"] == 0 and data["transport_retries"] == 0
    assert data["corrections"] == []


@pytest.mark.parametrize(
    ("seconds", "shown"),
    [(0, "0"), (0.0004, "0.0"), (0.0005, "0.001"), (12.3456, "12.346")],
)
def test_seconds_are_rounded_to_milliseconds(seconds, shown):
    assert f'"seconds":{shown},' in event_line(event(), seconds)


def test_an_event_rejects_an_unknown_field_and_is_frozen():
    with pytest.raises(ValueError):
        event(key="no")
    with pytest.raises(ValueError):
        event(outcome="elsewhere")
    with pytest.raises(ValueError):
        event().request_id = "x"


# Reasons.


def test_clip_keeps_a_text_at_the_limit_and_cuts_a_longer_one():
    assert clip("x" * REASON_LIMIT) == "x" * REASON_LIMIT
    cut = clip("x" * (REASON_LIMIT + 1))
    assert len(cut) == REASON_LIMIT and cut == "x" * (REASON_LIMIT - 3) + "..."
    assert clip("abcdef", 5) == "ab..." and clip("abcde", 5) == "abcde"
    assert REASON_LIMIT == 300


KEY = QuestionKey(action="act", subject="s1")


def test_a_question_with_a_correction_gives_it():
    assert rejection(question(KEY, correction="fix the field")) == "fix the field"


def test_a_correction_outranks_a_reason():
    held = question(KEY, correction="fix", reason=IDENTICAL_FAILURE)
    assert rejection(held) == "fix"


@pytest.mark.parametrize(
    "reason",
    [IDENTICAL_FAILURE, f"{INVALID_AFTER_CORRECTIONS}: the problem"],
)
def test_a_question_that_ended_unknown_on_invalid_replies_gives_its_reason(reason):
    assert rejection(question(KEY, status="unknown", reason=reason)) == reason


@pytest.mark.parametrize(
    "held",
    [
        None,
        question(KEY),
        question(KEY, correction=""),
        question(KEY, status="unknown", reason="the model does not know"),
        question(KEY, reason=f"x{IDENTICAL_FAILURE}"),
        question(KEY, reason=f" {INVALID_AFTER_CORRECTIONS}"),
        question(KEY, reason="needs more context"),
    ],
)
def test_any_other_question_gives_no_reason(held):
    assert rejection(held) is None


def child(name: str, key: QuestionKey) -> SimpleNamespace:
    return SimpleNamespace(child=name, key=key)


def test_correction_reasons_follow_the_child_order_and_name_the_child():
    first, second, third, fourth = (
        QuestionKey(action="a", subject=f"s{n}") for n in range(4)
    )
    prepared = SimpleNamespace(
        child_info=(
            child("c1", first),
            child("c2", second),
            child("c3", third),
            child("c4", fourth),
        )
    )
    settled = SimpleNamespace(
        questions=(
            question(fourth, correction="late"),
            question(second),
            question(first, correction="early"),
        )
    )
    assert correction_reasons(prepared, settled) == ("c1: early", "c4: late")


def test_correction_reasons_are_clipped_with_the_child_name_counted():
    prepared = SimpleNamespace(child_info=(child("c1", KEY),))
    settled = SimpleNamespace(questions=(question(KEY, correction="y" * 400),))
    (reason,) = correction_reasons(prepared, settled)
    assert len(reason) == REASON_LIMIT and reason.startswith("c1: yyy")
    assert reason.endswith("y...")


def test_the_record_of_a_request_is_the_last_one_with_its_id():
    snap = SimpleNamespace(
        requests=(
            record("r1", "decode_failed"),
            record("r2"),
            record("r1", "applied"),
            record("r3"),
        )
    )
    assert request_record(snap, "r1").outcome == "applied"
    assert request_record(snap, "r2").request_id == "r2"
    assert request_record(snap, "r9") is None
    assert request_record(SimpleNamespace(requests=()), "r1") is None


# The appender and the timer.


def test_append_line_creates_the_directory_and_appends_lines(tmp_path):
    path = tmp_path / "a" / "b" / "log.jsonl"
    append_line(path, "one")
    append_line(path, "two")
    assert path.read_bytes() == b"one\ntwo\n"


def test_append_line_keeps_the_lines_of_an_existing_file(tmp_path):
    path = tmp_path / "log.jsonl"
    path.write_text("old\n")
    append_line(path, "new")
    assert path.read_text() == "old\nnew\n"


class Ticks:
    """A clock that returns each value in turn."""

    def __init__(self, *values: float) -> None:
        self.values = list(values)

    def __call__(self) -> float:
        return self.values.pop(0)


class Answering:
    def __init__(self, reply: Submission | Exception) -> None:
        self.reply = reply
        self.seen: list[object] = []

    async def acquire(self, request):
        self.seen.append(request)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


SUB = Submission(
    request_id="r",
    content="{}",
    acquirer="fake",
    model_profile=None,
    usage=Usage(),
)


def test_the_timer_passes_the_request_and_the_reply_through():
    inner = Answering(SUB)
    timed = TimedAcquirer(inner, Ticks(10.0, 12.5))
    assert timed.seconds == 0.0
    assert asyncio.run(timed.acquire("request")) is SUB
    assert inner.seen == ["request"] and timed.seconds == 2.5


def test_the_timer_keeps_the_seconds_of_a_call_that_raised():
    timed = TimedAcquirer(Answering(RuntimeError("no")), Ticks(1.0, 4.0))
    with pytest.raises(RuntimeError, match="no"):
        asyncio.run(timed.acquire("request"))
    assert timed.seconds == 3.0


def test_the_timer_keeps_only_the_last_call():
    timed = TimedAcquirer(Answering(SUB), Ticks(0.0, 5.0, 6.0, 6.5))
    asyncio.run(timed.acquire("a"))
    asyncio.run(timed.acquire("b"))
    assert timed.seconds == 0.5


def test_the_real_clock_gives_a_non_negative_time():
    timed = TimedAcquirer(Answering(SUB))
    asyncio.run(timed.acquire("request"))
    assert timed.seconds >= 0.0


def test_the_log_appends_a_line_with_the_seconds_of_the_timer(tmp_path):
    timed = TimedAcquirer(Answering(SUB), Ticks(0.0, 0.25, 1.0, 3.0))
    log = DiagnosticsLog(tmp_path / "out" / "diagnostics.jsonl", timed)
    assert not (tmp_path / "out").exists()
    asyncio.run(timed.acquire("a"))
    log(event(request_id="first"))
    asyncio.run(timed.acquire("b"))
    log(event(request_id="second"))
    lines = (tmp_path / "out" / "diagnostics.jsonl").read_text().splitlines()
    parsed = [json.loads(line) for line in lines]
    assert [(p["request_id"], p["seconds"]) for p in parsed] == [
        ("first", 0.25),
        ("second", 2.0),
    ]
