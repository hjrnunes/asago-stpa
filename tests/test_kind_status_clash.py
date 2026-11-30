"""A reply that copies its status into kind is told where the word goes.

Live run 20 (DeepSeek): belief updates B-65 and B-80 came back as kind
not_assessable or unknown with status not_assessable. The kind and the status
share the word not_assessable, and three corrections left the reply unchanged.
"""

from asago_stpa.core import _with_clash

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
