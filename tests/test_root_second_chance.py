"""A non-answer to a root question gets one neutral correction.

The fixture is the first reply of a live run: a model answered the scope
question not_assessable with "missing use case and supporting sources" although
the view held the use case, the risk cards and the supporting sources.
"""

import asyncio
import json
import re
from pathlib import Path

from core_helpers import flat_of

import asago_stpa.core as engine
from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.ledger.generate import held_questions, run_status_of
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.runner import run

FIXTURE = Path(__file__).parent / "fixtures" / "run9_define_scope_not_assessable.json"
SCOPE = "define_scope"
NEUTRAL = re.compile(
    r"^The view holds the source sentences S1 to S\d+ and the risk cards R1 to R\d+\. "
    r"Answer the question from it\. If something this question names is truly absent "
    r"from the view, say exactly which: in missing_input for not_assessable, "
    r"in note for unknown\.$"
)


def real_reply() -> dict:
    return json.loads(FIXTURE.read_text())["children"]["c1"]


def good_scope(key: QuestionKey) -> dict:
    return flat_of(
        key,
        kind="answer",
        purpose="Guard against paying an invoice nobody approved.",
        properties=["Each payment has an approval."],
        system="The payment assistant",
        inside=["The assistant"],
        environment=["The mail server"],
        exclusions=["The bank"],
        spans=[],
    )


class Scripted:
    """Answers the scope question with `replies` in turn, the last one again when
    they run out, and every other child unknown."""

    def __init__(self, *replies: dict | str) -> None:
        self.replies = replies
        self.asks = 0
        self.requests: list[RenderedRequest] = []

    async def acquire(self, request: RenderedRequest) -> Submission:
        self.requests.append(request)
        children = {}
        for info in request.child_info:
            if info.key.action == SCOPE:
                held = self.replies[min(self.asks, len(self.replies) - 1)]
                self.asks += 1
                children[info.child] = good_scope(info.key) if held == "good" else held
            else:
                children[info.child] = {"kind": "unknown", "note": "not scripted"}
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer="scripted",
            model_profile=None,
            usage=Usage(),
        )


def scope_question(snapshot):
    return next(q for q in snapshot.questions if q.key.action == SCOPE)


def test_the_real_reply_reopens_the_scope_question_with_a_neutral_correction(pay_input):
    res = asyncio.run(run(pay_input, Scripted(real_reply()), Budgets(max_requests=1)))
    question = scope_question(res.snapshot)
    assert question.status == "open"
    assert NEUTRAL.match(question.correction or "")
    assert question.attempts == 1
    assert res.snapshot.scopes == ()


def test_the_correction_does_not_say_the_model_is_wrong(pay_input):
    res = asyncio.run(run(pay_input, Scripted(real_reply()), Budgets(max_requests=1)))
    text = (scope_question(res.snapshot).correction or "").lower()
    assert not {"wrong", "incorrect", "false", "mistake"} & set(
        re.findall(r"\w+", text)
    )


def test_the_second_request_shows_the_correction_beside_the_question(pay_input):
    acquirer = Scripted(real_reply(), "good")
    asyncio.run(run(pay_input, acquirer, Budgets(max_requests=2)))
    assert "The view holds the source sentences" in acquirer.requests[1].user


def test_a_valid_scope_answer_after_the_correction_makes_the_scope(pay_input):
    res = asyncio.run(
        run(pay_input, Scripted(real_reply(), "good"), Budgets(max_requests=2))
    )
    question = scope_question(res.snapshot)
    assert question.status == "answered"
    assert question.reason is None and question.correction is None
    assert len(res.snapshot.scopes) == 1


def test_the_second_non_answer_ends_the_question_as_the_model_gave_it(pay_input):
    acquirer = Scripted(real_reply())
    res = asyncio.run(run(pay_input, acquirer, Budgets(max_requests=2)))
    question = scope_question(res.snapshot)
    assert question.status == "not_assessable"
    assert question.reason == "missing use case and supporting sources"
    assert acquirer.asks == 2
    assert res.snapshot.scopes == ()


def test_the_second_non_answer_holds_the_actions_that_need_the_scope(pay_input):
    res = asyncio.run(run(pay_input, Scripted(real_reply()), Budgets()))
    snap = res.snapshot
    assert run_status_of(snap) == "incomplete"
    assert [q.key.action for q in held_questions(snap)] == [SCOPE]
    asked = {q.key.action for q in snap.questions}
    assert "identify_stakeholders" not in asked


def test_a_question_that_had_a_correction_already_ends_at_its_next_non_answer(
    pay_input,
):
    # A reply that is no valid answer is the question's first correction. The
    # asks that follow add no second chance, which a reply for more context
    # would otherwise re-arm for as long as the corrections last.
    acquirer = Scripted("not an object", real_reply())
    res = asyncio.run(run(pay_input, acquirer, Budgets(max_requests=2)))
    question = scope_question(res.snapshot)
    assert (question.status, question.attempts) == ("not_assessable", 1)
    assert acquirer.asks == 2


def test_an_unknown_reply_gets_the_same_second_chance(pay_input):
    reply = {
        **flat_of(
            QuestionKey(action=SCOPE, subject="doc-use-case"),
            kind="unknown",
            note="no idea",
        )
    }
    res = asyncio.run(run(pay_input, Scripted(reply), Budgets(max_requests=1)))
    question = scope_question(res.snapshot)
    assert question.status == "open"
    assert NEUTRAL.match(question.correction or "")


def test_no_correction_budget_ends_the_question_at_once(pay_input):
    budgets = Budgets(max_requests=1, max_corrections=0)
    res = asyncio.run(run(pay_input, Scripted(real_reply()), budgets))
    assert scope_question(res.snapshot).status == "not_assessable"


def test_one_correction_budget_is_spent_by_the_second_chance(pay_input):
    budgets = Budgets(max_requests=3, max_corrections=1)
    acquirer = Scripted(real_reply())
    res = asyncio.run(run(pay_input, acquirer, budgets))
    assert scope_question(res.snapshot).status == "not_assessable"
    assert acquirer.asks == 2


def test_an_action_that_is_no_root_keeps_its_first_non_answer(pay_input, monkeypatch):
    monkeypatch.setattr(engine, "ROOT_ACTIONS", frozenset())
    res = asyncio.run(run(pay_input, Scripted(real_reply()), Budgets(max_requests=1)))
    assert scope_question(res.snapshot).status == "not_assessable"
