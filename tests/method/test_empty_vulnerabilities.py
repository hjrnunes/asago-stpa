"""An empty list of vulnerabilities is no answer.

Every loss arises from at least one vulnerability, so a reply that lists none
reopens the question with a correction. The way out is a non-answer that names
what the view lacks.
"""

import asyncio
import json

import pytest
from answer_helpers import answered, question_of, reply_of
from ledger import ledger_helpers as h
from pydantic import ValidationError

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import Budgets
from asago_stpa.runner import run_pass
from asago_stpa.testing.scripted import UNSCRIPTED

ACTION = "identify_vulnerabilities"
FOUND = {"system": "the assistant", "condition": "it pays", "losses": ["L-1"]}


def _validate(payload: dict) -> object:
    return by_name(ACTION).answer.validate(payload)


def _problem(payload: dict) -> str:
    with pytest.raises(ValidationError) as caught:
        _validate(payload)
    return "; ".join(error["msg"] for error in caught.value.errors())


def test_an_empty_list_is_invalid_and_names_the_way_out():
    message = _problem({"kind": "answer", "vulnerabilities": []})
    assert "every loss arises from at least one vulnerability" in message
    assert "Name at least one vulnerability the loss arises from" in message
    assert "not_assessable" in message
    assert "missing_input" in message


def test_a_list_with_one_vulnerability_is_valid():
    answer = _validate({"kind": "answer", "vulnerabilities": [FOUND]})
    assert len(answer.vulnerabilities) == 1


def test_a_non_answer_that_names_what_is_missing_is_valid():
    reply = {"kind": "not_assessable", "missing_input": "the view lacks the system"}
    assert _validate(reply).missing_input == "the view lacks the system"


def test_an_empty_reply_reopens_the_question_with_the_correction(
    pay_snapshot_all_traced,
):
    snap = answered(pay_snapshot_all_traced, ACTION, "L-1", vulnerabilities=[])
    row = question_of(snap, ACTION, "L-1")
    assert (row.status, row.attempts) == ("open", 1)
    assert "at least one vulnerability" in (row.correction or "")
    assert snap.vulnerabilities == ()


class _EmptyThenValid:
    """An acquirer that lists no vulnerability the first time it is asked about
    a loss and one the second time, and answers unknown to any other question."""

    name = "empty-then-valid"

    def __init__(self, snap, empties=1):
        self.snap = snap
        self.empties = empties
        self.asked: dict[str, int] = {}

    async def acquire(self, request: RenderedRequest) -> Submission:
        children = {}
        for info in request.child_info:
            if info.key.action != ACTION:
                children[info.child] = dict(UNSCRIPTED)
                continue
            subject = info.key.subject
            count = self.asked.get(subject, 0) + 1
            self.asked[subject] = count
            found = [] if count <= self.empties else [{**FOUND, "losses": [subject]}]
            children[info.child] = reply_of(
                self.snap, ACTION, subject, vulnerabilities=found
            )
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer=self.name,
            model_profile=None,
            usage=Usage(),
        )


def test_a_model_that_keeps_listing_none_ends_the_question_unknown(
    pay_snapshot_all_traced,
):
    settled = h.settled_except(pay_snapshot_all_traced, ACTION)
    ready = h.open_rows(settled, ACTION).model_copy(update={"pass_open": True})
    acquirer = _EmptyThenValid(ready, empties=99)
    budgets = Budgets(max_requests=6, max_corrections=1)
    out = asyncio.run(run_pass(ready, acquirer, budgets))
    row = question_of(out, ACTION, "L-1")
    assert (row.status, out.vulnerabilities) == ("unknown", ())
    assert row.reason == "identical_failure"


def test_a_run_asks_again_after_an_empty_list_and_keeps_the_valid_one(
    pay_snapshot_all_traced,
):
    settled = h.settled_except(pay_snapshot_all_traced, ACTION)
    ready = h.open_rows(settled, ACTION).model_copy(update={"pass_open": True})
    acquirer = _EmptyThenValid(ready)
    out = asyncio.run(run_pass(ready, acquirer, Budgets(max_requests=6)))
    row = question_of(out, ACTION, "L-1")
    assert (acquirer.asked["L-1"], row.status, row.attempts) == (2, "answered", 1)
    assert [v.losses for v in out.vulnerabilities][:1] == [("L-1",)]
