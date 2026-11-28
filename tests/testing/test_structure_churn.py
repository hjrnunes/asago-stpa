"""Tests for the acquirer whose review of the control structure asks for an edit."""

import asyncio
import json

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.testing.scripted import UNSCRIPTED, ScriptedAcquirer
from asago_stpa.testing.structure_churn import REVIEW, StructureChurnAcquirer

REVIEW_CHILD = ChildInfo(
    child="c1",
    key=QuestionKey(action=REVIEW, subject="control_structure"),
    subject_labels=(),
)
OTHER_CHILD = ChildInfo(
    child="c2",
    key=QuestionKey(action="assess_coordination", subject="E-2"),
    subject_labels=("E-2",),
)


def request(*aliases: tuple[str, str]) -> RenderedRequest:
    children = (REVIEW_CHILD, OTHER_CHILD)
    return RenderedRequest(
        request_id="req-1",
        family="fam-alpha",
        children=tuple(info.key.text() for info in children),
        child_info=children,
        alias_labels=aliases,
        system="system text",
        user="user text",
        reply_schema={},
        prompt_hash="p" * 8,
        schema_hash="s" * 8,
        alias_hash="a" * 8,
        base_rev=0,
        attempt=0,
    )


def replies(model: StructureChurnAcquirer, *aliases: tuple[str, str]) -> dict:
    submission = asyncio.run(model.acquire(request(*aliases)))
    return json.loads(submission.content)["children"]


def churn() -> StructureChurnAcquirer:
    return StructureChurnAcquirer(ScriptedAcquirer(()), "pay", "label")


def test_the_review_asks_to_edit_the_record_the_view_labels():
    model = churn()
    found = replies(model, ("a1", "pay"))
    (tip,) = found["c1"]["tips"]
    assert found["c1"]["kind"] == "answer"
    assert tip["edits"] == [{"element": "a1", "field": "label", "value": "pay 0"}]
    assert model.reviews == 1


def test_each_review_gives_a_value_no_earlier_review_gave():
    model = churn()
    values = [
        replies(model, ("a1", label))["c1"]["tips"][0]["edits"][0]["value"]
        for label in ("pay", "pay 0", "pay 1")
    ]
    assert values == ["pay 0", "pay 1", "pay 2"]


def test_a_view_without_the_record_keeps_the_reply_of_the_wrapped_acquirer():
    model = churn()
    found = replies(model, ("a1", "paying"), ("a2", "mail"))
    assert found["c1"] == UNSCRIPTED
    assert model.reviews == 0


def test_the_other_children_keep_the_reply_of_the_wrapped_acquirer():
    found = replies(churn(), ("a1", "pay"))
    assert found["c2"] == UNSCRIPTED
