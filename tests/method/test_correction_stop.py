"""Tests for the stop rule of the contradiction check.

Each time the check reopens a judging question with a correction, the question
has had one more correction on the table it checked. After `max_corrections` of
them the check no longer reopens it: the question stays answered and the finding
stays open for a person. A reply that the engine finds invalid is not such a
correction, and a new table starts the count again. The answers go through the
engine (`answered`), never by hand.
"""

import inspect

import pytest
from answer_helpers import answered, question_of, region
from ledger import ledger_helpers as h
from rerun_helpers import open_findings

from asago_stpa.core import apply, compile_submission, failure_delta, run_deterministic
from asago_stpa.logic.current import current_region_judgements
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import get, with_added
from asago_stpa.runner import settle_deterministic

JUDGE = "judge_providing"
CONTRADICTIONS = "check_contradictory_judgements"
CONTRADICTORY = "uca.contradictory_judgements"

CLASH = [region("hazardous", ["revoked"]), region("excluded", ["revoked"])]
# A reply that names a value `X-1` does not take, so the engine finds it invalid.
INVALID = [region("hazardous", ["no_such_value"])]


def _contradicted(snap, max_corrections=None):
    """`snap` after the contradiction check ran with the budget, or the default."""
    item = h.item(snap, CONTRADICTIONS)
    if max_corrections is None:
        return apply(snap, run_deterministic(snap, item))
    return apply(snap, run_deterministic(snap, item, max_corrections=max_corrections))


def _rounds(snap, count, max_corrections=None):
    """The status and the attempts of the judging question after each of `count`
    answers that clash and the check that follows each."""
    seen = []
    for _ in range(count):
        snap = _contradicted(
            answered(snap, JUDGE, "CA-1", regions=CLASH), max_corrections
        )
        row = question_of(snap, JUDGE, "CA-1")
        seen.append((row.status, row.attempts))
    return snap, seen


@pytest.mark.parametrize("budget", [0, 1, 2, 3])
def test_the_check_reopens_a_question_until_it_has_had_its_corrections(
    pay_snapshot_tabled, budget
):
    _, seen = _rounds(pay_snapshot_tabled, budget + 2, budget)
    reopened = [("open", n) for n in range(1, budget + 1)]
    assert seen == [*reopened, ("answered", budget), ("answered", budget)]


def test_the_check_reopens_a_question_twice_when_it_is_given_no_budget(
    pay_snapshot_tabled,
):
    _, seen = _rounds(pay_snapshot_tabled, 4)
    assert seen == [("open", 1), ("open", 2), ("answered", 2), ("answered", 2)]


@pytest.mark.parametrize("budget", [0, 1, 3])
def test_the_finding_stays_open_when_the_question_is_not_reopened(
    pay_snapshot_tabled, budget
):
    snap, _ = _rounds(pay_snapshot_tabled, budget + 1, budget)
    (held,) = open_findings(snap, CONTRADICTORY)
    assert held.subjects == ("CA-1", "CT-1", "V-1")
    assert question_of(snap, JUDGE, "CA-1").status == "answered"


def test_the_default_budget_is_the_correction_bound_of_a_run():
    wanted = Budgets().max_corrections
    for function in (compile_submission, failure_delta):
        assert (
            inspect.signature(function).parameters["max_corrections"].default == wanted
        )
    for function in (run_deterministic, settle_deterministic):
        assert (
            inspect.signature(function).parameters["max_corrections"].default == wanted
        )


# The corrections of a question count on the table they corrected.


def _on_a_newer_table(snap):
    """`snap` with a table `CT-2` that replaces `CT-1` and has its rows."""
    newer = get(snap, "CT-1").model_copy(update={"id": "CT-2", "rev": 0})
    return with_added(snap, newer)


def test_the_corrections_a_question_had_on_one_table_do_not_count_on_the_next(
    pay_snapshot_tabled,
):
    snap, seen = _rounds(pay_snapshot_tabled, 3, 2)
    assert seen == [("open", 1), ("open", 2), ("answered", 2)]
    again = answered(_on_a_newer_table(snap), JUDGE, "CA-1", regions=CLASH)
    after = _contradicted(again, 2)
    (held,) = open_findings(after, CONTRADICTORY, ("CA-1", "CT-2", "V-1"))
    assert held.status == "open"
    row = question_of(after, JUDGE, "CA-1")
    assert (row.status, row.attempts) == ("open", 3)


def test_a_new_table_has_corrections_of_its_own(pay_snapshot_tabled):
    snap, _ = _rounds(pay_snapshot_tabled, 3, 2)
    _, seen = _rounds(_on_a_newer_table(snap), 3, 2)
    assert seen == [("open", 3), ("open", 4), ("answered", 4)]


# An invalid reply is not a correction of the check.


def _misjudged(snap):
    """`snap` after a reply that the engine found invalid and sent back."""
    after = answered(snap, JUDGE, "CA-1", regions=INVALID)
    row = question_of(after, JUDGE, "CA-1")
    assert (row.status, row.attempts) == ("open", 1)
    return after


def test_an_invalid_reply_does_not_use_a_correction_of_the_check(pay_snapshot_tabled):
    _, seen = _rounds(_misjudged(pay_snapshot_tabled), 3, 2)
    assert seen == [("open", 2), ("open", 3), ("answered", 3)]


def test_the_finding_stays_open_after_the_corrections_whatever_the_replies_before(
    pay_snapshot_tabled,
):
    snap, _ = _rounds(_misjudged(pay_snapshot_tabled), 3, 2)
    (held,) = open_findings(snap, CONTRADICTORY)
    assert held.subjects == ("CA-1", "CT-1", "V-1")
    assert question_of(snap, JUDGE, "CA-1").status == "answered"
    again = _contradicted(answered(snap, JUDGE, "CA-1", regions=CLASH), 2)
    assert question_of(again, JUDGE, "CA-1").status == "answered"
    assert [f.subjects for f in open_findings(again, CONTRADICTORY)] == [held.subjects]


def test_each_judging_question_has_its_own_corrections(pay_snapshot_tabled):
    snap, _ = _rounds(pay_snapshot_tabled, 3, 2)
    earlier = tuple(
        j.model_copy(update={"id": f"{j.id}-early", "type": "too_early"})
        for j in current_region_judgements(snap)
    )
    judged = with_added(snap, *earlier)
    delta = run_deterministic(judged, h.item(judged, CONTRADICTIONS))
    assert [u.key.action for u in delta.question_updates] == ["judge_timing"]
