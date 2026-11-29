"""A reply that ends in a whitespace runaway keeps the children it finished.

Run 7 (Muse Spark, 25 children, about 48k input tokens): two replies held all 25
answers and then wrote " \\r\\n" until the token cap, without the final brace.
The earlier runs hold the same signature on other models, cut after any value.
"""

import json

import pytest

from asago_stpa.replies.compile import (
    RUNAWAY_PROBLEM,
    RUNAWAY_WHITESPACE,
    DecodeFailure,
    decode,
)

NAMES = tuple(f"c{i}" for i in range(1, 26))


def _child(i: int) -> dict:
    return {
        "kind": "answer",
        "responsibilities": [
            {
                "handle": "n1",
                "statement": f'Verify {i}: a "quoted" {{brace}} and a ] bracket',
                "traces_to": [f"SC-{i}"],
                "serves": [],
                "holders": [{"entity": "n1", "share": "sole"}],
            }
        ],
        "entities": [
            {
                "handle": "n1",
                "name": "assistant",
                "kind": "llm_agent",
                "in_boundary": True,
            }
        ],
    }


def _body(count: int) -> str:
    items = ", ".join(f'"c{i}": {json.dumps(_child(i))}' for i in range(1, count + 1))
    return '{"children": {' + items


RUN = " \r\n" * (RUNAWAY_WHITESPACE // 3 + 5)
MIXED = ("\r\n\n\r\n \n\r\n \r\n" * 40)[: RUNAWAY_WHITESPACE + 10]


@pytest.mark.parametrize("tail", [RUN, MIXED, "\n" * RUNAWAY_WHITESPACE])
def test_all_children_survive_when_only_the_final_brace_is_missing(tail):
    reply = decode(_body(25) + "}" + tail, NAMES)
    assert not isinstance(reply, DecodeFailure)
    assert tuple(reply["children"]) == NAMES
    assert reply["children"]["c7"] == _child(7)


def test_a_reply_cut_after_a_finished_child_keeps_that_child_and_the_earlier_ones():
    reply = decode(_body(12) + RUN, NAMES)
    assert not isinstance(reply, DecodeFailure)
    assert tuple(reply["children"]) == NAMES[:12]


@pytest.mark.parametrize(
    "cut",
    [
        '{"kind": "answer", "responsibilities": [{"handle": "n1"',
        '{"kind": "answer", "responsibilities": [',
        '{"kind": "answer", "note": "an open string',
        '{"kind": "answer", "note":',
    ],
)
def test_an_unfinished_child_is_dropped_not_closed(cut):
    raw = _body(3) + ', "c4": ' + cut + RUN
    reply = decode(raw, NAMES)
    assert not isinstance(reply, DecodeFailure)
    assert tuple(reply["children"]) == NAMES[:3]


def test_a_cut_after_a_key_or_a_comma_keeps_the_finished_children():
    for cut in (', "c4"', ', "c4":', ","):
        reply = decode(_body(3) + cut + RUN, NAMES)
        assert not isinstance(reply, DecodeFailure)
        assert tuple(reply["children"]) == NAMES[:3]


def test_a_runaway_with_no_finished_child_is_a_failure():
    raw = '{"children": {"c1": {"kind": "answer"' + RUN
    assert isinstance(decode(raw, NAMES, "r"), DecodeFailure)


def test_a_short_whitespace_tail_is_still_a_failure():
    raw = _body(25) + "}" + " \r\n" * 10
    assert isinstance(decode(raw, NAMES), DecodeFailure)


def test_broken_json_without_a_whitespace_runaway_is_still_a_failure():
    assert isinstance(decode(_body(25) + "}", NAMES), DecodeFailure)
    assert isinstance(decode(_body(3) + ', "c4": {"kind"', NAMES), DecodeFailure)


@pytest.mark.parametrize("head", ["[", '{"answers": {', '{"children": [', "oops "])
def test_a_runaway_after_a_wrong_shape_is_a_failure(head):
    assert isinstance(decode(head + RUN, NAMES), DecodeFailure)


def test_a_valid_reply_with_trailing_whitespace_decodes_as_before():
    reply = decode(_body(25) + "}}" + RUN, NAMES)
    assert tuple(reply["children"]) == NAMES


# Run 12 requests 75 and 201: the reply opens with `{` and then holds only blanks.
RUN12_START = "{" + "\n\n   \n \r\n\n  \t\n" * 40
RUN12_CRLF = "{" + "\n\n\n\n\n\r\n\n\r\n   \r\n  \r\n \r\n" * 30


@pytest.mark.parametrize("raw", [RUN12_START, RUN12_CRLF, RUN12_START + "\n" * 300])
def test_a_reply_of_blanks_after_the_opening_brace_fails_with_a_plain_problem(raw):
    assert len(raw.rstrip()) == 1
    failure = decode(raw, NAMES, "r")
    assert failure == DecodeFailure(request_id="r", problems=(RUNAWAY_PROBLEM,))
    assert "column" not in failure.problems[0]


def test_a_runaway_inside_the_first_child_fails_with_the_same_problem():
    raw = '{"children": {"c1": {"kind": "answer", "note": null' + RUN
    assert decode(raw, NAMES).problems == (RUNAWAY_PROBLEM,)


def test_a_failure_without_a_runaway_keeps_the_parser_message():
    failure = decode("{" + " " * 100, NAMES)
    assert failure.problems == (
        "Expecting property name enclosed in double quotes at line 1, column 102",
    )
