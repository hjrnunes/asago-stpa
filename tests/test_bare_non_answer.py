"""A not_assessable or unknown with no explanation is that status, not invalid.

Run 11 (Muse Spark): nine belief update questions, B-72 to B-80, were answered
`not_assessable` with every field null and no `missing_input`. Both corrections
got the same reply, the questions ended unknown as invalid, and the hold of CA-15
stopped 32 scheduled steps and the handoff. The fixture holds two children of
that reply.
"""

import asyncio
import json
from pathlib import Path

from core_helpers import flat_of
from test_root_second_chance import (
    NEUTRAL,
    SCOPE,
    Scripted,
    good_scope,
    scope_question,
)

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.aliasing import AliasTable
from asago_stpa.logic.ledger_state import ended_on_invalid_replies
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.replies.compile import NOT_GIVEN, resolve_child, restore_branch
from asago_stpa.runner import run

FIXTURE = (
    Path(__file__).parent / "fixtures" / "run11_belief_update_not_assessable_bare.json"
)


def real_children() -> list[dict]:
    return list(json.loads(FIXTURE.read_text())["children"].values())


def bare(key: QuestionKey) -> dict:
    return flat_of(key, kind="not_assessable")


def test_the_real_children_are_bare_not_assessable():
    for child in real_children():
        assert child["kind"] == "not_assessable"
        assert "missing_input" not in child


def test_a_real_bare_child_is_a_not_assessable_that_gave_no_explanation():
    answer = by_name("identify_belief_updates").answer
    for child in real_children():
        content = resolve_child(
            answer, restore_branch(child, answer), AliasTable(entries=())
        )
        assert content.kind == "not_assessable"
        assert content.missing_input == NOT_GIVEN


def test_a_bare_non_answer_to_a_root_question_still_gets_its_second_chance(pay_input):
    key = QuestionKey(action=SCOPE, subject="doc-use-case")
    res = asyncio.run(run(pay_input, Scripted(bare(key)), Budgets(max_requests=1)))
    question = scope_question(res.snapshot)
    assert question.status == "open"
    assert NEUTRAL.match(question.correction or "")


def test_a_second_bare_non_answer_to_a_root_question_ends_as_not_given(pay_input):
    key = QuestionKey(action=SCOPE, subject="doc-use-case")
    res = asyncio.run(run(pay_input, Scripted(bare(key)), Budgets(max_requests=2)))
    question = scope_question(res.snapshot)
    assert (question.status, question.reason) == ("not_assessable", NOT_GIVEN)


class AllBare:
    """Answers the scope question well and every other child with a bare
    not_assessable."""

    def __init__(self) -> None:
        self.requests: list[RenderedRequest] = []

    async def acquire(self, request: RenderedRequest) -> Submission:
        self.requests.append(request)
        children = {}
        for info in request.child_info:
            if info.key.action == SCOPE:
                children[info.child] = good_scope(info.key)
            else:
                children[info.child] = bare(info.key)
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer="scripted",
            model_profile=None,
            usage=Usage(),
        )


def test_bare_non_answers_to_later_questions_do_not_end_as_invalid(pay_input):
    acquirer = AllBare()
    res = asyncio.run(run(pay_input, acquirer, Budgets(max_requests=6)))
    snap = res.snapshot
    later = [q for q in snap.questions if q.key.action != SCOPE and q.answer]
    assert later, "no later question was answered"
    assert {q.status for q in later} == {"not_assessable"}
    assert {q.reason for q in later} == {NOT_GIVEN}
    assert not any(ended_on_invalid_replies(q) for q in snap.questions)
