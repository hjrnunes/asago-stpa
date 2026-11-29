"""A question that always applies does not take a not_applicable reply.

The fixture is the first reply of a live run: a model answered the scope
question not_applicable because the view listed no stakeholders, values or
losses, which later steps produce.
"""

import asyncio
import json
from pathlib import Path

from core_helpers import flat_of
from runner_helpers import ConstantAcquirer

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.ledger.generate import run_status_of
from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.replies.schema import reply_schema
from asago_stpa.runner import run

FIXTURE = Path(__file__).parent / "fixtures" / "run8_define_scope_not_applicable.json"
SCOPE = "define_scope"
NOT_OFFERED = "not_applicable is not offered for this question"


def bad_reply() -> str:
    return FIXTURE.read_text().strip()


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
    """Answers the scope question with `replies` in turn, the last one again
    when they run out, and every other child unknown. Keeps the requests."""

    def __init__(self, *replies: str) -> None:
        self.replies = replies
        self.requests: list[RenderedRequest] = []
        self.scope_asks = 0

    async def acquire(self, request: RenderedRequest) -> Submission:
        self.requests.append(request)
        children = {}
        for info in request.child_info:
            if info.key.action == SCOPE:
                held = self.replies[min(self.scope_asks, len(self.replies) - 1)]
                self.scope_asks += 1
                children[info.child] = (
                    good_scope(info.key)
                    if held == "good"
                    else json.loads(held)["children"]["c1"]
                )
            else:
                children[info.child] = {"kind": "unknown", "note": "not scripted"}
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer="scripted",
            model_profile=None,
            usage=Usage(),
        )


def _scope_question(snapshot):
    return next(q for q in snapshot.questions if q.key.action == SCOPE)


# The reply of run 8, through the real engine.


def test_the_scope_question_is_not_ended_by_not_applicable(pay_input):
    acquirer = Scripted(bad_reply())
    res = asyncio.run(run(pay_input, acquirer, Budgets(max_requests=1)))
    question = _scope_question(res.snapshot)
    assert question.status == "open"
    assert question.correction is not None and NOT_OFFERED in question.correction
    assert res.snapshot.scopes == ()


def test_a_valid_scope_answer_after_the_bad_reply_makes_the_scope(pay_input):
    acquirer = Scripted(bad_reply(), "good")
    res = asyncio.run(run(pay_input, acquirer, Budgets(max_requests=2)))
    assert _scope_question(res.snapshot).status == "answered"
    assert len(res.snapshot.scopes) == 1


def test_the_same_bad_reply_again_ends_the_scope_question_unknown(pay_input):
    res = asyncio.run(
        run(pay_input, ConstantAcquirer(bad_reply()), Budgets(max_requests=4))
    )
    question = _scope_question(res.snapshot)
    assert question.status == "unknown"
    assert res.snapshot.scopes == ()
    assert run_status_of(res.snapshot) != "complete"


def test_no_correction_budget_ends_the_scope_question_unknown(pay_input):
    budgets = Budgets(max_requests=1, max_corrections=0)
    res = asyncio.run(run(pay_input, ConstantAcquirer(bad_reply()), budgets))
    assert _scope_question(res.snapshot).status == "unknown"


# The question that always applies does not offer not_applicable.

OPTED = {
    "derive_losses_from_values",
    "explain_misleading_information",
    "check_information_causes",
    "explain_control_path",
    "explain_process_behaviour",
    "consider_attacked_information",
}


def test_exactly_the_questions_that_state_a_condition_may_be_not_applicable():
    assert {s.name for s in ACTION_SPECS if s.not_applicable} == OPTED


def test_the_child_schema_offers_not_applicable_only_to_an_opted_action(pay_aliases):
    for spec in ACTION_SPECS:
        if spec.kind != "judgement":
            continue
        schema = reply_schema([("c1", spec)], pay_aliases, ())
        child = schema["properties"]["children"]["properties"]["c1"]["properties"]
        assert ("not_applicable" in child["kind"]["enum"]) == spec.not_applicable
        assert {"unknown", "not_assessable"} <= set(child["kind"]["enum"])
