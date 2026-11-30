"""A whole answer under a non-answer kind is accepted as an answer, and recorded.

Live runs 21 to 29: models wrote kind unknown, not_assessable or missing_context
and filled every answer field, with no note, reason or missing_input. The reply
is an answer with the wrong label; the question stays answered and a review
finding records the slip. A reply that explains itself, or copies the kind into a
status, stays a non-answer and gets a correction.
"""

import asyncio

from core_helpers import flat_of
from test_root_second_chance import SCOPE, Scripted, good_scope, scope_question

import asago_stpa.core as engine
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.runner import run

KEY = QuestionKey(action=SCOPE, subject="doc-use-case")


def relabelled(kind: str, **more) -> dict:
    return {**good_scope(KEY), "kind": kind, **more}


def outcome_of(pay_input, reply: dict):
    return asyncio.run(run(pay_input, Scripted(reply), Budgets(max_requests=1)))


def test_a_whole_answer_labelled_unknown_is_an_answer_with_a_finding(pay_input):
    res = outcome_of(pay_input, relabelled("unknown"))
    assert scope_question(res.snapshot).status == "answered"
    assert len(res.snapshot.scopes) == 1
    found = [f for f in res.snapshot.findings if f.rule == engine.RELABELLED_RULE]
    assert len(found) == 1
    assert found[0].severity == "info"
    assert found[0].status == "open"
    assert "labelled unknown" in found[0].message


def test_each_slip_kind_is_read_as_an_answer(pay_input):
    for kind in ("not_assessable", "missing_context"):
        res = outcome_of(pay_input, relabelled(kind))
        assert scope_question(res.snapshot).status == "answered", kind


def test_a_reply_with_a_note_is_not_an_answer_and_is_corrected(pay_input):
    res = outcome_of(pay_input, relabelled("unknown", note="not sure"))
    question = scope_question(res.snapshot)
    assert question.status == "open"
    assert "you wrote kind unknown and filled the answer fields" in (
        question.correction or ""
    ).replace("You wrote", "you wrote")
    assert not [f for f in res.snapshot.findings if f.rule == engine.RELABELLED_RULE]


def test_a_reply_that_fails_as_an_answer_is_corrected(pay_input):
    res = outcome_of(pay_input, relabelled("unknown", purpose=None))
    question = scope_question(res.snapshot)
    assert question.status == "open"
    assert "write kind answer" in (question.correction or "")


def test_a_kind_word_copy_stays_a_non_answer(pay_input):
    reply = flat_of(KEY, kind="not_assessable", purpose="not_assessable")
    res = outcome_of(pay_input, reply)
    question = scope_question(res.snapshot)
    assert question.status == "open"
    assert "word not_assessable goes in purpose" in (question.correction or "")
    assert not [f for f in res.snapshot.findings if f.rule == engine.RELABELLED_RULE]


def test_a_reply_with_no_answer_fields_is_not_read_as_an_answer():
    assert not engine._slipped({"kind": "unknown", "note": None, "properties": []})
    assert engine._slipped({"kind": "unknown", "purpose": "x"})
    assert not engine._slipped({"kind": "answer", "purpose": "x"})
    assert not engine._slipped({"kind": "not_applicable", "purpose": "x"})
    assert not engine._slipped(
        {"kind": "missing_context", "needs": "tools", "purpose": "x"}
    )


class _Child:
    def __init__(self, action: str) -> None:
        self.spec = by_name(action)


def test_the_way_out_follows_the_action_of_the_child():
    reply = {"kind": "unknown", "note": "x", "purpose": "p"}
    kinds = engine._with_content_hint("problem", reply, _Child(SCOPE))
    assert kinds.endswith(
        "if this is your answer, write kind answer; if not, reply with one of the "
        "non-answer kinds that the request lists and leave the answer fields out."
    )
    status = engine._with_content_hint("p", reply, _Child("identify_belief_updates"))
    assert status.endswith(
        "if not, keep kind answer and write not_assessable in status."
    )


def test_a_reply_without_answer_fields_gets_no_hint():
    reply = {"kind": "unknown", "note": "x", "purpose": None}
    assert engine._with_content_hint("p", reply, _Child(SCOPE)) == "p"


def test_the_kind_words_of_a_reply_are_the_status_and_the_words_of_a_kind():
    reply = {"kind": "unknown", "status": "evidenced", "a": "unknown", "b": "x"}
    assert engine._kind_words(reply) == {"status": "evidenced", "a": "unknown"}
    assert engine._kind_words({"kind": "unknown", "note": "unknown"}) == {}
    assert engine._kind_words({"kind": "unknown", "a": 3, "b": None}) == {}
    assert engine._kind_words({"kind": "answer", "status": "x"}) == {}
    assert engine._kind_words("text") == {}
