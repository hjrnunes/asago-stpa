"""Tests for the acquirer whose wording reviews never settle by themselves."""

import asyncio
import json

import pytest

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest
from asago_stpa.method.define_purpose import WORDING_ACTION, WORDING_CRITERIA
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.testing.review_churn import ALTERNATING, ReviewChurnAcquirer
from asago_stpa.testing.scripted import UNSCRIPTED, ScriptedAcquirer


def wording(vulnerability: str, scope: str, child: str) -> ChildInfo:
    return ChildInfo(
        child=child,
        key=QuestionKey(action=WORDING_ACTION, subject=vulnerability, scope=scope),
        subject_labels=(vulnerability,),
    )


OTHER = ChildInfo(
    child="c9",
    key=QuestionKey(action="derive_system_constraints", subject="V-1", scope="prevent"),
    subject_labels=("V-1",),
)


def request(*children: ChildInfo) -> RenderedRequest:
    return RenderedRequest(
        request_id="req-1",
        family="fam-alpha",
        children=tuple(info.key.text() for info in children),
        child_info=children,
        alias_labels=(),
        system="system text",
        user="user text",
        reply_schema={},
        prompt_hash="p" * 8,
        schema_hash="s" * 8,
        alias_hash="a" * 8,
        base_rev=0,
        attempt=0,
    )


def replies(model: ReviewChurnAcquirer, *children: ChildInfo) -> dict:
    submission = asyncio.run(model.acquire(request(*children)))
    return json.loads(submission.content)["children"]


def test_each_review_is_answered_by_the_next_verdict():
    model = ReviewChurnAcquirer(ScriptedAcquirer(()), (False, True, True))
    infos = tuple(
        wording("V-1", scope, f"c{n}") for n, scope in enumerate(WORDING_CRITERIA, 1)
    )
    found = replies(model, *infos)
    assert [found[info.child]["adequate"] for info in infos] == [
        False,
        True,
        True,
        False,
    ]
    assert model.reviews == 4


def test_a_reply_that_is_not_adequate_names_an_issue_and_one_that_is_does_not():
    model = ReviewChurnAcquirer(ScriptedAcquirer(()))
    first, second = (wording("V-1", scope, "c1") for scope in WORDING_CRITERIA[:2])
    bad = replies(model, first)["c1"]
    good = replies(model, second)["c1"]
    assert (bad["kind"], bad["adequate"]) == ("answer", False)
    assert bad["issues"] == [f"The wording falls short on {WORDING_CRITERIA[0]}."]
    assert (good["kind"], good["adequate"]) == ("answer", True)
    assert "issues" not in good
    assert set(bad["rewrite"]) == set(good["rewrite"]) == {"system", "condition"}


def test_every_ask_gets_a_rewrite_that_no_earlier_ask_got():
    model = ReviewChurnAcquirer(ScriptedAcquirer(()), (True,))
    info = wording("V-1", WORDING_CRITERIA[0], "c1")
    conditions = [replies(model, info)["c1"]["rewrite"]["condition"] for _ in range(5)]
    assert len(set(conditions)) == 5


def test_the_questions_are_counted_one_by_one():
    model = ReviewChurnAcquirer(ScriptedAcquirer(()))
    one, two = wording("V-1", WORDING_CRITERIA[0], "c1"), wording("V-5", "x", "c2")
    replies(model, one, two)
    replies(model, one)
    assert dict(model.asked) == {one.key.text(): 2, two.key.text(): 1}


def test_a_child_of_another_action_keeps_the_reply_of_the_wrapped_acquirer():
    model = ReviewChurnAcquirer(ScriptedAcquirer(()))
    found = replies(model, OTHER, wording("V-1", WORDING_CRITERIA[0], "c1"))
    assert found["c9"] == UNSCRIPTED
    assert found["c1"]["kind"] == "answer"
    assert model.reviews == 1


def test_the_submission_keeps_the_request_and_the_name_of_the_acquirer():
    model = ReviewChurnAcquirer(ScriptedAcquirer(()), name="churn-a")
    sent = asyncio.run(model.acquire(request(OTHER)))
    assert sent.request_id == "req-1"
    assert model.name == "churn-a"
    assert ReviewChurnAcquirer(ScriptedAcquirer(())).name == "review-churn"


def test_the_default_verdicts_alternate_from_not_adequate():
    assert ALTERNATING == (False, True)
    assert ReviewChurnAcquirer(ScriptedAcquirer(())).verdicts == ALTERNATING


def test_no_verdict_is_an_error():
    with pytest.raises(ValueError, match="at least one verdict"):
        ReviewChurnAcquirer(ScriptedAcquirer(()), ())
