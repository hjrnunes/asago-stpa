"""A reply that copies its status into kind is told where the word goes.

Live run 20 (DeepSeek): belief updates B-65 and B-80 came back as kind
not_assessable or unknown with status not_assessable. The kind and the status
share the word not_assessable, and three corrections left the reply unchanged.
"""

import pytest
from pydantic import ValidationError

from asago_stpa.core import _is_bare_clash, _problem, _with_clash
from asago_stpa.method.replies import AnswerSchema
from asago_stpa.method.structure_sources import IdentifyBeliefUpdatesAnswer

BELIEF_UPDATES = "identify_belief_updates"


def test_the_word_of_the_status_goes_in_status_and_the_kind_is_answer():
    reply = {"kind": "not_assessable", "status": "not_assessable", "item": "x"}
    text = _with_clash("problem", reply)
    assert text == (
        "problem. You wrote kind not_assessable; kind is answer here, and the "
        "word not_assessable goes in status: write kind answer with status "
        "not_assessable"
    )


def test_a_status_that_is_not_a_kind_word_is_named_too():
    reply = {"kind": "unknown", "status": "evidenced", "item": "x"}
    assert "word evidenced goes in status" in _with_clash("p", reply)


def test_a_verdict_field_holding_a_kind_word_is_named():
    reply = {"kind": "not_assessable", "verdict": "not_assessable"}
    assert "word not_assessable goes in verdict" in _with_clash("p", reply)


def test_a_plain_non_answer_is_left_alone():
    reply = {"kind": "not_assessable", "missing_input": "the tool schema"}
    assert _with_clash("p", reply) == "p"
    assert _with_clash("p", {"kind": "answer", "status": "evidenced"}) == "p"
    assert _with_clash("p", "text") == "p"


def test_a_belief_update_that_is_not_assessable_is_told_to_name_nothing_else():
    reply = {"kind": "unknown", "status": "not_assessable", "item": "x"}
    assert _with_clash("problem", reply, BELIEF_UPDATES) == (
        "problem. You wrote kind unknown; kind is answer here, and the word "
        "not_assessable goes in status: write "
        '{"kind": "answer", "status": "not_assessable"} (kind stays answer; '
        "not_assessable goes in status) and leave the other fields out"
    )


def test_other_questions_and_other_statuses_keep_the_general_sentence():
    reply = {"kind": "unknown", "status": "not_assessable", "item": "x"}
    other = _with_clash("p", reply, "assess_constraint_enforcement")
    assert other == _with_clash("p", reply)
    assert other.endswith("write kind answer with status not_assessable")
    evidenced = {"kind": "unknown", "status": "evidenced", "item": "x"}
    assert _with_clash("p", evidenced, BELIEF_UPDATES).endswith(
        "write kind answer with status evidenced"
    )


STRAY = {
    "kind": "unknown",
    "status": "not_assessable",
    "source": "E-14",
    "item": "the supplier list",
    "sink": "E-6",
    "spans": ["S13", "S14"],
}


def correction(reply: dict, action: str) -> str:
    schema = AnswerSchema(content=IdentifyBeliefUpdatesAnswer)
    with pytest.raises(ValidationError) as caught:
        schema.validate(reply)
    bare = _is_bare_clash(reply, action)
    return _with_clash(_problem(caught.value, bare), reply, action)


def test_a_bare_clash_states_one_instruction_and_no_per_field_hint():
    text = correction(STRAY, "identify_belief_updates")
    assert text == (
        "You wrote kind unknown; kind is answer here, and the word not_assessable "
        'goes in status: write {"kind": "answer", "status": "not_assessable"} '
        "(kind stays answer; not_assessable goes in status) and leave the other "
        "fields out"
    )
    assert "give kind answer with it" not in text


def test_the_same_shape_for_another_action_keeps_the_per_field_hints():
    text = correction(STRAY, "assess_constraint_enforcement")
    assert "unknown.source: you chose kind unknown, which has no field source" in text
    assert "If source is your answer, give kind answer with it" in text
    assert text.endswith("write kind answer with status not_assessable")


def test_a_clash_with_another_status_keeps_the_per_field_hints():
    reply = {**STRAY, "status": "evidenced"}
    text = correction(reply, "identify_belief_updates")
    assert "If source is your answer, give kind answer with it" in text
    assert text.endswith("write kind answer with status evidenced")


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "answer", "status": "not_assessable"},
        {"kind": "unknown", "status": "stated_absent"},
        "text",
    ],
)
def test_a_reply_that_is_not_a_bare_clash_is_not_read_as_one(payload):
    assert not _is_bare_clash(payload, "identify_belief_updates")
