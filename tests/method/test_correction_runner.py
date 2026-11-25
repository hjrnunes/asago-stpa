"""Tests for the correction bound of a run reaching the contradiction check.

A model that keeps judging the same rows both hazardous and excluded is asked
again each time the check reopens its question, and the budget `max_corrections`
says how often. The question is asked once more than that, then it stays answered
and the finding stays open. The runs go through `run_pass` and `resume` with an
acquirer that gives the same clashing reply every time.
"""

import asyncio
import json

import pytest
from answer_helpers import question_of, region, reply_of
from ledger import ledger_helpers as h
from rerun_helpers import open_findings

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.invariants import InvariantError
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import get, with_replaced
from asago_stpa.runner import resume, run_pass
from asago_stpa.testing.scripted import UNSCRIPTED

JUDGE = "judge_providing"
CONTRADICTORY = "uca.contradictory_judgements"
# The judging actions the contradiction check waits for besides providing.
OTHER_JUDGES = (
    "judge_not_providing",
    "judge_timing",
    "judge_duration",
    "judge_function_need",
)

# Every row where `X-1` is revoked is judged both hazardous and excluded.
CLASH = [region("hazardous", ["revoked"]), region("excluded", ["revoked"])]


class _Clashing:
    """An acquirer that gives every judging child the same reply and every other
    child the answer unknown. It counts the judging children it was given."""

    name = "clashing"

    def __init__(self, reply):
        self.reply = reply
        self.asked = 0

    async def acquire(self, request: RenderedRequest) -> Submission:
        children = {}
        for info in request.child_info:
            judging = info.key.action == JUDGE
            self.asked += judging
            children[info.child] = dict(self.reply if judging else UNSCRIPTED)
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer=self.name,
            model_profile=None,
            usage=Usage(),
        )


def _ready(snap):
    """`snap` with an open pass in which only the question of `judge_providing`
    about `CA-1` is left to ask. `V-1` is about `X-1`, so the request lists it and
    a reply may name it."""
    held = get(snap, "V-1")
    linked = with_replaced(
        snap, held.model_copy(update={"about": ("X-1",), "rev": held.rev + 1})
    )
    settled = h.settled(h.settled_before(linked, JUDGE), OTHER_JUDGES)
    return h.open_rows(settled, JUDGE).model_copy(update={"pass_open": True})


def _budgets(corrections):
    """The budgets of a run that fails fast when the question is asked over and
    over: it has requests for the answers it needs and a few more."""
    return Budgets(max_corrections=corrections, max_requests=8)


def _clashing(snap):
    return _Clashing(reply_of(snap, JUDGE, "CA-1", regions=CLASH))


@pytest.mark.parametrize("budget", [1, 2, 3])
def test_a_pass_asks_the_question_once_more_than_its_corrections(
    pay_snapshot_tabled, budget
):
    ready = _ready(pay_snapshot_tabled)
    acquirer = _clashing(ready)
    out = asyncio.run(run_pass(ready, acquirer, _budgets(budget)))
    row = question_of(out, JUDGE, "CA-1")
    assert (acquirer.asked, row.status, row.attempts) == (
        budget + 1,
        "answered",
        budget,
    )
    assert len(open_findings(out, CONTRADICTORY)) == 1
    assert not out.budget_exhausted


def test_a_pass_under_the_default_budgets_allows_two_corrections(pay_snapshot_tabled):
    ready = _ready(pay_snapshot_tabled)
    acquirer = _clashing(ready)
    budgets = Budgets(max_requests=8)
    out = asyncio.run(run_pass(ready, acquirer, budgets))
    row = question_of(out, JUDGE, "CA-1")
    assert (acquirer.asked, row.status, row.attempts) == (3, "answered", 2)


@pytest.mark.parametrize("budget", [1, 3])
def test_a_resumed_run_asks_the_question_once_more_than_its_corrections(
    pay_snapshot_tabled, budget
):
    ready = _ready(pay_snapshot_tabled)
    acquirer = _clashing(ready)
    result = asyncio.run(resume(ready, acquirer, _budgets(budget)))
    row = question_of(result.snapshot, JUDGE, "CA-1")
    assert (acquirer.asked, row.status, row.attempts) == (
        budget + 1,
        "answered",
        budget,
    )
    assert len(open_findings(result.snapshot, CONTRADICTORY)) == 1


# The check after the last ask of a pass reads the same bound.


def test_the_check_after_the_last_ask_leaves_the_question_when_no_correction_is_left(
    pay_snapshot_tabled,
):
    ready = _ready(pay_snapshot_tabled)
    acquirer = _clashing(ready)
    out = asyncio.run(run_pass(ready, acquirer, _budgets(0), bound=1))
    row = question_of(out, JUDGE, "CA-1")
    assert (acquirer.asked, row.status, row.attempts) == (1, "answered", 0)
    assert len(open_findings(out, CONTRADICTORY)) == 1


def test_the_check_after_the_last_ask_reopens_the_question_when_a_correction_is_left(
    pay_snapshot_tabled,
):
    ready = _ready(pay_snapshot_tabled)
    acquirer = _clashing(ready)
    with pytest.raises(InvariantError, match="pass did not end after 1 asks"):
        asyncio.run(run_pass(ready, acquirer, _budgets(1), bound=1))
