"""Tests for the stop rule of the contradiction check.

Each time the check reopens a judging question with a correction, the question
has had one more correction on the table it checked. After `max_corrections` of
them the check no longer reopens it: the question stays answered and the finding
stays open for a person. A question has a correction only when it answered again
after the one before, so a reply that the engine finds invalid is none, and
neither is a run of the check that the judgements of another judging action
caused. A new table starts the count again. The answers go through the engine
(`answered`), never by hand.
"""

import inspect

import pytest
from answer_helpers import answered, question_of, region
from ledger import ledger_helpers as h
from rerun_helpers import open_findings

from asago_stpa.core import apply, compile_submission, failure_delta, run_deterministic
from asago_stpa.logic.current import current_region_judgements
from asago_stpa.logic.ledger_state import staled
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import get, with_added
from asago_stpa.runner import settle_deterministic

JUDGE = "judge_providing"
OTHER = "judge_not_providing"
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


# The stop rule counts the runs of the check, not the attempts of the question.


def _gone_stale(snap):
    """`snap` with the judging question stale and its attempts back at none, as
    the ledger leaves a question whose inputs changed."""
    held = question_of(snap, JUDGE, "CA-1")
    kept = tuple(staled(held) if q.key == held.key else q for q in snap.questions)
    return snap.model_copy(update={"questions": kept})


@pytest.mark.parametrize("before", [0, 1, 2, 3])
def test_a_question_that_goes_stale_does_not_get_more_corrections_of_the_check(
    pay_snapshot_tabled, before
):
    snap, seen = _rounds(pay_snapshot_tabled, before, 2)
    snap = _gone_stale(snap) if before else snap
    _, rest = _rounds(snap, 4 - before, 2)
    reopened = [status for status, _ in (*seen, *rest)].count("open")
    assert reopened == 2
    assert rest[-1][0] == "answered"


def test_the_attempts_reset_leaves_the_corrections_of_the_check_counted(
    pay_snapshot_tabled,
):
    snap, seen = _rounds(pay_snapshot_tabled, 2, 2)
    assert seen == [("open", 1), ("open", 2)]
    snap = _gone_stale(snap)
    assert question_of(snap, JUDGE, "CA-1").attempts == 0
    snap = _contradicted(answered(snap, JUDGE, "CA-1", regions=CLASH), 2)
    row = question_of(snap, JUDGE, "CA-1")
    assert (row.status, row.attempts) == ("answered", 0)
    (held,) = open_findings(snap, CONTRADICTORY)
    assert held.subjects == ("CA-1", "CT-1", "V-1")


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


# A question has a correction only when it answered again.


def _both_clash(snap):
    """`snap` after two judging actions of `CA-1` each gave regions that clash."""
    first = answered(snap, JUDGE, "CA-1", regions=CLASH)
    return answered(first, OTHER, "CA-1", regions=CLASH)


def _state(snap, name):
    """The status and the attempts of the question of the action `name`."""
    row = question_of(snap, name, "CA-1")
    return row.status, row.attempts


def _states(snap):
    """The state of the question of each of the two judging actions."""
    return _state(snap, JUDGE), _state(snap, OTHER)


def test_a_judge_that_answers_after_another_still_has_its_second_correction(
    pay_snapshot_tabled,
):
    snap = _contradicted(_both_clash(pay_snapshot_tabled), 2)
    snap = _contradicted(answered(snap, JUDGE, "CA-1", regions=CLASH), 2)
    snap = _contradicted(answered(snap, OTHER, "CA-1", regions=CLASH), 2)
    assert question_of(snap, OTHER, "CA-1").status == "open"
    again = _contradicted(answered(snap, OTHER, "CA-1", regions=CLASH), 2)
    assert question_of(again, OTHER, "CA-1").status == "answered"


def test_a_run_before_a_judge_answers_again_sends_it_nothing(pay_snapshot_tabled):
    snap = _contradicted(_both_clash(pay_snapshot_tabled), 2)
    snap = _contradicted(answered(snap, JUDGE, "CA-1", regions=CLASH), 2)
    assert _states(snap) == (("open", 2), ("open", 1))


@pytest.mark.parametrize(
    "order",
    [
        (JUDGE, OTHER, JUDGE, OTHER),
        (OTHER, JUDGE, OTHER, JUDGE),
        (JUDGE, JUDGE, OTHER, OTHER),
        (OTHER, OTHER, JUDGE, JUDGE),
    ],
)
def test_each_judge_has_the_corrections_the_budget_allows_in_any_order(
    pay_snapshot_tabled, order
):
    snap = _contradicted(_both_clash(pay_snapshot_tabled), 2)
    for name in order:
        snap = _contradicted(answered(snap, name, "CA-1", regions=CLASH), 2)
    assert _states(snap) == (("answered", 2), ("answered", 2))
    assert len(open_findings(snap, CONTRADICTORY)) == 2


def test_a_run_that_the_reply_of_another_judge_caused_is_no_correction(
    pay_snapshot_tabled,
):
    snap = _contradicted(answered(pay_snapshot_tabled, JUDGE, "CA-1", regions=CLASH), 2)
    assert _state(snap, JUDGE) == ("open", 1)
    unrelated = [region("hazardous", ["revoked"])]
    snap = _contradicted(answered(snap, OTHER, "CA-1", regions=unrelated), 2)
    assert _state(snap, JUDGE) == ("open", 1)
    snap = _contradicted(answered(snap, JUDGE, "CA-1", regions=CLASH), 2)
    assert _state(snap, JUDGE) == ("open", 2)
    snap = _contradicted(answered(snap, JUDGE, "CA-1", regions=CLASH), 2)
    assert _state(snap, JUDGE) == ("answered", 2)


def _edited(snap, judgement_id):
    """`snap` with the region judgement `judgement_id` at its next revision."""
    return snap.model_copy(
        update={
            "region_judgements": tuple(
                j.model_copy(update={"rev": j.rev + 1}) if j.id == judgement_id else j
                for j in snap.region_judgements
            )
        }
    )


def test_a_run_that_an_edited_judgement_of_another_judge_caused_is_no_correction(
    pay_snapshot_tabled,
):
    snap = _contradicted(_both_clash(pay_snapshot_tabled), 2)
    (theirs,) = [
        j
        for j in current_region_judgements(snap)
        if j.type == "not_provided" and j.verdict == "hazardous"
    ]
    again = _contradicted(_edited(snap, theirs.id), 2)
    assert _state(again, JUDGE) == ("open", 1)
    after = _contradicted(answered(again, JUDGE, "CA-1", regions=CLASH), 2)
    assert _state(after, JUDGE) == ("open", 2)


def _expandable(snap):
    """`snap` in which every action before the judging actions is settled and the
    timing and duration judgements hold an answered entry, so that the runner runs
    the check once the two judging actions of the test have answered."""
    before = h.settled_before(snap, JUDGE)
    return h.settled(before, ("judge_timing", "judge_duration"))


def _ended(snap, name, reason="no basis in the table"):
    """`snap` with the question of the action `name` ended unknown with `reason`,
    a model's own unknown unless the caller gives another."""
    held = question_of(snap, name, "CA-1")
    ended = h.with_status(held, "unknown", reason=reason)
    kept = tuple(ended if q.key == held.key else q for q in snap.questions)
    return snap.model_copy(update={"questions": kept})


def test_a_question_that_ended_unknown_is_not_reopened_by_a_run_another_judge_caused(
    pay_snapshot_tabled,
):
    snap = settle_deterministic(_both_clash(_expandable(pay_snapshot_tabled)), 20, 2)
    assert _states(snap) == (("open", 1), ("open", 1))
    ended = _ended(snap, JUDGE)
    unrelated = [region("hazardous", ["revoked"])]
    snap = settle_deterministic(
        answered(ended, OTHER, "CA-1", regions=unrelated), 20, 2
    )
    assert _state(snap, JUDGE) == ("unknown", 1)
    (held,) = open_findings(snap, CONTRADICTORY)
    assert held.subjects == ("CA-1", "CT-1", "V-1")


@pytest.mark.parametrize(
    "reason", ["invalid_after_corrections: none", "identical_failure"]
)
def test_a_judging_question_that_ended_on_invalid_replies_holds_the_check(
    pay_snapshot_tabled, reason
):
    snap = settle_deterministic(_both_clash(_expandable(pay_snapshot_tabled)), 20, 2)
    ended = _ended(snap, JUDGE, reason)
    unrelated = [region("hazardous", ["revoked"])]
    snap = settle_deterministic(
        answered(ended, OTHER, "CA-1", regions=unrelated), 20, 2
    )
    assert _state(snap, JUDGE) == ("unknown", 1)
    assert not open_findings(snap, CONTRADICTORY)


def test_a_check_that_nothing_changed_for_sends_nothing(pay_snapshot_tabled):
    snap = _contradicted(answered(pay_snapshot_tabled, JUDGE, "CA-1", regions=CLASH), 2)
    again = _contradicted(snap, 2)
    assert _state(again, JUDGE) == ("open", 1)
    assert again.deterministic_runs[-1].deps == snap.deterministic_runs[-1].deps
