"""A reply that stops short says why, by cause, in its correction."""

import json

import pytest
from core_helpers import reprepared, submission_raw

from asago_stpa.acquire.protocol import TransportInfo
from asago_stpa.core import compile_submission, failure_delta
from asago_stpa.replies.compile import (
    CAUSE_PROBLEMS,
    RUNAWAY_PROBLEM,
    RUNAWAY_WHITESPACE,
    DecodeFailure,
    decode,
    decode_cause,
)

LENGTH = TransportInfo(finish_reason="length", reasoning_tokens=None)
LONG = '{"children": {"c1": {"kind": "answer", "statement": "' + "x" * 50
GENERIC = "the reply was not valid JSON for the schema: "


def _cause(raw: str, detail: TransportInfo | None) -> str | None:
    failure = decode(raw, ("c1",), "r", detail)
    assert isinstance(failure, DecodeFailure)
    return failure.cause


@pytest.mark.parametrize(
    ("raw", "detail", "cause"),
    [
        (LONG, LENGTH, "cut_off"),
        ('{"children": {}}x', LENGTH, "cut_off"),
        (
            "",
            TransportInfo(finish_reason="length", reasoning_tokens=40),
            "empty_on_limit",
        ),
        (
            "  \n",
            TransportInfo(finish_reason="length", reasoning_tokens=1),
            "empty_on_limit",
        ),
        ("", TransportInfo(finish_reason="length", reasoning_tokens=0), "cut_off"),
        ("", LENGTH, "cut_off"),
        (LONG, TransportInfo(finish_reason="stop"), "cut_off"),
        (LONG, None, "cut_off"),
        ('{"children": {"c1": ', None, "cut_off"),
        ('{"children": {"c1": {"kind": "answer"},  \n', None, "cut_off"),
        ("{", TransportInfo(finish_reason="stop"), "cut_off"),
        ("", TransportInfo(finish_reason="stop", reasoning_tokens=9), None),
        ("   ", None, None),
        ("not json {", TransportInfo(finish_reason="stop"), None),
        ('{"children": {"c1": }}', None, None),
        ('{"children": {}} trailing', None, None),
    ],
)
def test_the_cause_follows_the_finish_reason_and_the_end_of_the_text(
    raw, detail, cause
):
    assert _cause(raw, detail) == cause


def test_a_reply_of_the_wrong_shape_stays_generic_even_at_the_limit():
    failure = decode("[1, 2]", ("c1",), "r", LENGTH)
    assert isinstance(failure, DecodeFailure) and failure.cause is None


def test_a_reply_that_nests_too_deeply_has_no_cause():
    failure = decode("[" * 200_000, ("c1",), "r", LENGTH)
    assert isinstance(failure, DecodeFailure) and failure.cause is None


def test_a_runaway_keeps_its_own_text_whatever_the_finish_reason():
    raw = '{"children": {"c1": ' + " " * (RUNAWAY_WHITESPACE + 4)
    failure = decode(raw, ("c1",), "r", LENGTH)
    assert failure == DecodeFailure(request_id="r", problems=(RUNAWAY_PROBLEM,))


def test_the_cause_of_a_valid_reply_is_never_asked():
    reply = decode(json.dumps({"children": {}}), ("c1",), "r", LENGTH)
    assert reply == {"children": {}}


def test_the_cause_function_reads_the_parse_error():
    with pytest.raises(json.JSONDecodeError) as info:
        json.loads('{"a": "abc')
    assert info.value.msg.startswith("Unterminated string")
    assert decode_cause('{"a": "abc', info.value, None) == "cut_off"


@pytest.mark.parametrize(
    ("raw", "detail", "cause"),
    [
        (LONG, LENGTH, "cut_off"),
        (
            "",
            TransportInfo(finish_reason="length", reasoning_tokens=7),
            "empty_on_limit",
        ),
    ],
)
def test_the_correction_holds_the_wording_of_the_cause(
    three_children, raw, detail, cause
):
    snap, prepared = three_children
    sent = submission_raw(prepared, raw).model_copy(update={"detail": detail})
    failure = compile_submission(snap, prepared, sent)
    assert isinstance(failure, DecodeFailure) and failure.cause == cause
    delta = failure_delta(snap, prepared, failure, sent)
    assert {u.correction for u in delta.question_updates} == {CAUSE_PROBLEMS[cause]}
    assert not any("column" in u.correction for u in delta.question_updates)
    assert delta.request.outcome == "decode_failed"


def test_a_failure_without_a_cause_keeps_the_generic_text(three_children):
    snap, prepared = three_children
    sent = submission_raw(prepared, "not json {").model_copy(
        update={"detail": TransportInfo(finish_reason="stop")}
    )
    failure = compile_submission(snap, prepared, sent)
    delta = failure_delta(snap, prepared, failure, sent)
    assert all(u.correction.startswith(GENERIC) for u in delta.question_updates)


def test_the_unknown_reason_at_the_last_correction_holds_the_cause(three_children):
    snap, prepared = three_children
    sent = submission_raw(prepared, LONG).model_copy(update={"detail": LENGTH})
    failure = compile_submission(snap, prepared, sent, 0)
    delta = failure_delta(snap, prepared, failure, sent, 0)
    assert {(u.status, u.reason) for u in delta.question_updates} == {
        ("unknown", f"invalid_after_corrections: {CAUSE_PROBLEMS['cut_off']}")
    }


def test_the_same_cut_reply_twice_is_still_an_identical_failure(three_children):
    snap, prepared = three_children
    sent = submission_raw(prepared, LONG).model_copy(update={"detail": LENGTH})
    failure = compile_submission(snap, prepared, sent)
    first = failure_delta(snap, prepared, failure, sent)
    again = snap.model_copy(update={"requests": (first.request,)})
    retry = reprepared(again, prepared)
    resent = submission_raw(retry, LONG).model_copy(update={"detail": LENGTH})
    second = failure_delta(again, retry, failure, resent)
    assert second.request.outcome == "identical_failure"
    assert {u.reason for u in second.question_updates} == {"identical_failure"}
