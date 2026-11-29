"""Tests that a question held by invalid replies reopens once for a fresh ask.

The reopened question is open with no reason and no correction. Its attempts
stand at one more than the correction bound: that value is the durable mark that
the fresh ask is spent. Only a question that holds later steps and that the
method enumerates now is reopened, and only when it has not had its fresh ask.
"""

import pytest
from ledger import ledger_helpers as h

from asago_stpa.core import askable, correction_limit, pending_work
from asago_stpa.ledger.generate import (
    fresh_ask_questions,
    held_questions,
    reopen_for_fresh_ask,
)
from asago_stpa.logic.ledger_state import staled
from asago_stpa.model.ledger import Budgets, Question, QuestionStatus
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.runner import finish

HELD = "derive_losses_from_values"
OTHER = "relate_risks_to_losses"
LEAF = "assess_context_knowledge"
INVALID = "invalid_after_corrections: the reply names no loss"
BUDGETS = Budgets()


@pytest.fixture(scope="module")
def settled() -> Snapshot:
    """Every record of the payments analysis with every action settled."""
    return finish(h.settled(h.bundle()))


def ended(
    snap: Snapshot,
    name: str,
    reason: str | None = INVALID,
    *,
    status: QuestionStatus = "unknown",
    attempts: int = 2,
    only: int | None = None,
) -> Snapshot:
    """`snap` with the entries of the action `name` (the `only`th, when given)
    in `status` with `reason` and `attempts`."""
    keys = [q.key for q in snap.questions if q.key.action == name]
    chosen = keys if only is None else [keys[only]]
    questions = tuple(
        h.with_status(q, status, reason=reason, attempts=attempts)
        if q.key in chosen
        else q
        for q in snap.questions
    )
    return snap.model_copy(update={"questions": questions})


def entries(snap: Snapshot, name: str) -> list[Question]:
    return [q for q in snap.questions if q.key.action == name]


def unchanged(before: Snapshot, after: Snapshot, name: str, keep: int = 0) -> bool:
    """Whether every entry but the `keep`th of the action `name` is as it was."""
    key = entries(before, name)[keep].key
    return all(
        a == b
        for a, b in zip(before.questions, after.questions, strict=True)
        if a.key != key
    )


@pytest.mark.parametrize("reason", [INVALID, "identical_failure"])
@pytest.mark.parametrize("attempts", [0, 1, 2])
def test_a_held_question_reopens_with_the_fresh_ask_marked_in_its_attempts(
    settled, reason, attempts
):
    snap = ended(settled, HELD, reason, attempts=attempts)
    (held,) = held_questions(snap)
    after = reopen_for_fresh_ask(snap, BUDGETS)
    (again,) = entries(after, HELD)
    assert again == held.model_copy(
        update={"status": "open", "reason": None, "correction": None, "attempts": 3}
    )
    assert after.questions[snap.questions.index(held)] == again
    assert unchanged(snap, after, HELD)
    assert after.model_copy(update={"questions": snap.questions}) == snap


def test_the_correction_the_question_carried_does_not_survive(settled):
    snap = ended(settled, HELD)
    carried = tuple(
        q.model_copy(update={"correction": "name the loss"})
        if q.key.action == HELD
        else q
        for q in snap.questions
    )
    after = reopen_for_fresh_ask(
        snap.model_copy(update={"questions": carried}), BUDGETS
    )
    assert entries(after, HELD)[0].correction is None


def test_the_reopened_question_is_asked_and_no_longer_held(settled):
    snap = ended(settled, HELD)
    assert pending_work(snap, BUDGETS) == ()
    after = reopen_for_fresh_ask(snap, BUDGETS)
    assert held_questions(after) == ()
    assert [q.key for q in askable(after)] == [entries(after, HELD)[0].key]
    assert len(pending_work(after, BUDGETS)) == 1


@pytest.mark.parametrize("attempts", [3, 4, 9])
def test_a_question_that_had_its_fresh_ask_is_not_reopened(settled, attempts):
    snap = ended(settled, HELD, attempts=attempts)
    assert fresh_ask_questions(snap, BUDGETS) == ()
    assert reopen_for_fresh_ask(snap, BUDGETS) == snap


def test_a_question_reopens_once_whatever_the_times_it_is_asked_to(settled):
    snap = reopen_for_fresh_ask(ended(settled, HELD), BUDGETS)
    failed = ended(snap, HELD, INVALID, attempts=3)
    assert reopen_for_fresh_ask(failed, BUDGETS) == failed
    assert reopen_for_fresh_ask(snap, BUDGETS) == snap


@pytest.mark.parametrize(
    "reason",
    [None, "no basis", "missing_context: spans (asked twice)", "identical_failure2"],
)
def test_a_model_s_own_unknown_is_not_reopened(settled, reason):
    snap = ended(settled, HELD, reason)
    assert fresh_ask_questions(snap, BUDGETS) == ()
    assert reopen_for_fresh_ask(snap, BUDGETS) == snap


@pytest.mark.parametrize("reason", [INVALID, "identical_failure"])
def test_an_invalid_unknown_of_an_action_nothing_requires_is_not_reopened(
    settled, reason
):
    snap = ended(settled, LEAF, reason)
    assert fresh_ask_questions(snap, BUDGETS) == ()
    assert reopen_for_fresh_ask(snap, BUDGETS) == snap


@pytest.mark.parametrize("status", ["answered", "not_assessable", "stale", "open"])
def test_a_status_other_than_unknown_is_not_reopened(settled, status):
    snap = ended(settled, HELD, INVALID, status=status)
    assert fresh_ask_questions(snap, BUDGETS) == ()
    assert reopen_for_fresh_ask(snap, BUDGETS) == snap


def test_a_question_nothing_enumerates_is_not_reopened(settled):
    gone = h.question("assess_loop_conditions", "X-9", "unknown")
    gone = gone.model_copy(update={"reason": INVALID, "attempts": 2})
    snap = h.with_rows(settled, gone)
    assert fresh_ask_questions(snap, BUDGETS) == ()
    assert reopen_for_fresh_ask(snap, BUDGETS) == snap


@pytest.mark.parametrize(
    ("bound", "attempts", "reopens", "marker"),
    [
        (0, 0, False, None),
        (1, 0, True, 2),
        (1, 1, True, 2),
        (1, 2, False, None),
        (3, 3, True, 4),
        (3, 4, False, None),
    ],
)
def test_the_marker_follows_the_correction_bound(
    settled, bound, attempts, reopens, marker
):
    snap = ended(settled, HELD, attempts=attempts)
    after = reopen_for_fresh_ask(snap, Budgets(max_corrections=bound))
    assert (after != snap) is reopens
    if reopens:
        assert entries(after, HELD)[0].attempts == marker


def test_every_held_question_reopens_together(settled):
    snap = ended(settled, OTHER, attempts=1, only=0)
    snap = ended(snap, OTHER, "identical_failure", attempts=0, only=1)
    snap = ended(snap, LEAF, INVALID)
    snap = ended(snap, HELD, "no basis")
    both = [q.key for q in entries(snap, OTHER)]
    assert len(both) == 2
    assert [q.key for q in held_questions(snap)] == both
    after = reopen_for_fresh_ask(snap, BUDGETS)
    assert [q.key for q in fresh_ask_questions(snap, BUDGETS)] == both
    assert [(q.status, q.attempts) for q in entries(after, OTHER)] == [("open", 3)] * 2
    assert held_questions(after) == ()
    assert entries(after, LEAF) == entries(snap, LEAF)
    assert entries(after, HELD) == entries(snap, HELD)


def test_a_question_that_goes_stale_after_its_fresh_chain_starts_a_normal_chain(
    settled,
):
    snap = reopen_for_fresh_ask(ended(settled, HELD), BUDGETS)
    (fresh,) = entries(snap, HELD)
    answered = h.with_status(fresh, "answered", reason=None, attempts=4)
    again = staled(answered)
    assert (again.status, again.attempts) == ("stale", 0)
    assert correction_limit(again.attempts, BUDGETS.max_corrections) == 2
