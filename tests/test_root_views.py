"""The view of the scope question lists no table that a later step makes.

A live model read "Stakeholders: none" in the view of the scope question and
answered not_applicable, because the stakeholders come from the next question.
"""

import asyncio
import json

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.model.ledger import Budgets
from asago_stpa.runner import run
from asago_stpa.views.project import NOT_YET_MADE, VIEWS

KIND_OF = {
    "stakeholders": "Stakeholder",
    "values": "Value",
    "losses": "Loss",
    "flows": "InformationFlow",
    "beliefs": "Belief",
}
ORDER = [spec.name for spec in ACTION_SPECS]


class Recording:
    """Answers every child unknown and keeps the requests."""

    def __init__(self) -> None:
        self.requests: list[RenderedRequest] = []

    async def acquire(self, request: RenderedRequest) -> Submission:
        self.requests.append(request)
        children = {
            info.child: {"kind": "unknown", "note": "not scripted"}
            for info in request.child_info
        }
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer="scripted",
            model_profile=None,
            usage=Usage(),
        )


def test_the_scope_view_holds_no_table_that_a_later_step_makes(pay_input):
    acquirer = Recording()
    asyncio.run(run(pay_input, acquirer, Budgets(max_requests=1)))
    user = acquirer.requests[0].user
    assert "Sentences of the use case" in user
    for label in ("Stakeholders:", "Values and goals:", "Losses:"):
        assert label not in user


def test_each_section_left_out_is_made_only_by_later_actions_and_not_read():
    views = dict(VIEWS)
    for action, family, fields in NOT_YET_MADE:
        spec = by_name(action)
        assert spec.view == family
        for field in fields:
            assert field in views[family].model_fields
            makers = [s.name for s in ACTION_SPECS if KIND_OF[field] in s.creates]
            assert makers, field
            assert all(ORDER.index(m) > ORDER.index(action) for m in makers)
            assert field not in " ".join(spec.procedure), (action, field)
