"""Tests that a question whose subject no action enumerates is neither askable
nor pending, and that it holds back neither its action nor the actions after it.

Such a question keeps its status, so an edit that makes the subject appear again
asks it again with no further step.
"""

from collections import Counter

import pytest
from ledger import ledger_helpers as h

from asago_stpa.core import askable, pending_work
from asago_stpa.ledger import generate
from asago_stpa.ledger.generate import (
    action_complete,
    completed_actions,
    judgements_ready,
    key_of,
    progress,
    requirements_met,
)
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.model.ledger import Budgets, QuestionKey, QuestionStatus
from asago_stpa.model.snapshot import Snapshot, get, with_replaced

LOOPS = "assess_loop_conditions"
LOOP_OF_X4 = QuestionKey(action=LOOPS, subject="X-4")
STAKEHOLDERS = by_name("identify_stakeholders")
# The statuses of a question that has work left.
UNFINISHED = ("open", "stale", "blocked_conflict", "deferred")


@pytest.fixture(scope="module")
def settled() -> Snapshot:
    """Every record of the payments analysis, with every action settled. `V-5` is
    about `X-4`, so the loop conditions of `X-4` are asked."""
    return h.settled(h.bundle())


@pytest.fixture(scope="module")
def dropped() -> Snapshot:
    """The same analysis where `V-5` is about no variable, so that no action
    enumerates the loop conditions of `X-4`, with every action settled."""
    return h.settled(about(h.bundle()))


def restated(snap: Snapshot, key: QuestionKey, status: QuestionStatus) -> Snapshot:
    """`snap` with the entry of `key` in another status."""
    questions = tuple(
        h.with_status(q, status) if q.key == key else q for q in snap.questions
    )
    return snap.model_copy(update={"questions": questions})


def about(snap: Snapshot, *variables: str) -> Snapshot:
    """`snap` where the vulnerability `V-5` is about `variables`."""
    held = get(snap, "V-5")
    changed = held.model_copy(update={"rev": held.rev + 1, "about": variables})
    return with_replaced(snap, changed)


def keys(questions) -> list[QuestionKey]:
    return [q.key for q in questions]


# The keys the ready actions enumerate.


def test_progress_lists_the_keys_of_the_ready_judgement_actions(settled):
    state = progress(settled)
    ready = judgements_ready(state.done)
    expected = {key_of(s, subject) for s in ready for subject in s.enumerate(settled)}
    assert state.enumerated == expected
    assert LOOP_OF_X4 in expected
    assert len({key.action for key in expected}) > 20


def test_progress_lists_no_key_of_an_action_whose_requirements_are_not_complete():
    scope = h.after_scope()
    assert not requirements_met(scope, STAKEHOLDERS)
    assert STAKEHOLDERS.enumerate(scope)
    assert {key.action for key in progress(scope).enumerated} == {"define_scope"}


def test_progress_lists_the_scope_of_each_key():
    state = progress(h.settled(h.structure()))
    scoped = [key for key in state.enumerated if key.action == "identify_beliefs"]
    assert {key.scope for key in scoped} >= {"category=actuators", "category=sensors"}


def test_each_action_enumerates_once_however_many_questions_it_holds(monkeypatch):
    calls: Counter[str] = Counter()

    def counted(name: str):
        spec = by_name(name)

        def enumerate_(snap):
            calls[name] += 1
            return spec.enumerate(snap)

        return spec.model_copy(update={"enumerate": enumerate_})

    snap = h.open_rows(h.with_spans(60), "classify_source_spans")
    monkeypatch.setattr(
        generate, "ACTION_SPECS", tuple(counted(s.name) for s in ACTION_SPECS)
    )
    assert len(askable(snap)) == 60
    assert calls["classify_source_spans"] == 1
    assert set(calls.values()) == {1}


# Asking.


@pytest.mark.parametrize("status", ["open", "stale"])
def test_a_question_whose_key_no_action_enumerates_is_not_askable(settled, status):
    gone = h.question("classify_source_spans", "SP-999", status)
    assert askable(h.with_rows(settled, gone)) == ()


@pytest.mark.parametrize("status", ["open", "stale"])
def test_a_question_asked_in_another_scope_than_the_action_enumerates_is_not_askable(
    settled, status
):
    (subject,) = STAKEHOLDERS.enumerate(settled)
    other = h.question(STAKEHOLDERS.name, subject.key, status, scope="other")
    assert askable(h.with_rows(settled, other)) == ()


@pytest.mark.parametrize("status", ["open", "stale"])
def test_the_questions_whose_subject_stands_stay_askable(settled, status):
    (held,) = h.rows(settled, STAKEHOLDERS.name)
    gone = h.question("classify_source_spans", "SP-999", status)
    snap = restated(h.with_rows(settled, gone), held.key, status)
    assert keys(askable(snap)) == [held.key]


def test_askable_questions_come_in_method_order(settled):
    """Two actions that do not wait on each other, the later one held first."""
    (early,) = (q.key for q in h.rows(settled, "derive_losses_from_values"))
    (late,) = (q.key for q in h.rows(settled, "identify_system_functions"))
    stale = restated(restated(settled, early, "stale"), late, "stale")
    backwards = stale.model_copy(update={"questions": stale.questions[::-1]})
    assert keys(askable(backwards)) == [early, late]


def test_a_subject_that_returns_is_asked_again(settled, dropped):
    for status in ("open", "stale"):
        gone = h.question(LOOPS, "X-4", status)
        assert askable(h.with_rows(dropped, gone)) == ()
        assert keys(askable(restated(settled, LOOP_OF_X4, status))) == [LOOP_OF_X4]


def test_a_question_that_was_never_enumerated_blocks_nothing_and_is_not_asked(settled):
    gone = h.question(LOOPS, "X-7", "open")
    assert askable(h.with_rows(settled, gone)) == ()


# Pending work.


def test_nothing_is_pending_when_every_open_question_is_gone(settled):
    gone = h.question("classify_source_spans", "SP-999", "stale")
    assert pending_work(h.with_rows(settled, gone), Budgets()) == ()


def test_pending_work_batches_only_the_questions_whose_subject_stands(settled):
    (held,) = h.rows(settled, STAKEHOLDERS.name)
    gone = h.question("classify_source_spans", "SP-999", "stale")
    snap = restated(h.with_rows(settled, gone), held.key, "stale")
    (item,) = pending_work(snap, Budgets())
    assert item.children == (held.key,)


def test_pending_work_is_empty_while_the_subject_of_a_stale_question_is_gone(
    settled, dropped
):
    gone = h.question(LOOPS, "X-4", "stale")
    assert pending_work(h.with_rows(dropped, gone), Budgets()) == ()
    (item,) = pending_work(restated(settled, LOOP_OF_X4, "stale"), Budgets())
    assert item.children == (LOOP_OF_X4,)


# Completeness.


@pytest.mark.parametrize("status", UNFINISHED)
def test_a_question_whose_subject_stands_keeps_its_action_incomplete(settled, status):
    snap = restated(settled, LOOP_OF_X4, status)
    done = completed_actions(snap)
    assert LOOPS not in done
    assert "assess_coordination" not in done
    assert not action_complete(snap, by_name(LOOPS))


@pytest.mark.parametrize("status", UNFINISHED)
def test_a_question_whose_subject_is_gone_leaves_its_action_complete(dropped, status):
    snap = h.with_rows(dropped, h.question(LOOPS, "X-4", status))
    assert completed_actions(snap) == completed_actions(dropped)
    assert LOOPS in completed_actions(snap)
    assert action_complete(snap, by_name(LOOPS))
    assert requirements_met(snap, by_name("assess_coordination"))


def test_an_action_with_a_subject_and_no_question_is_still_incomplete(settled, dropped):
    held = tuple(q for q in settled.questions if q.key != LOOP_OF_X4)
    snap = settled.model_copy(update={"questions": held})
    assert LOOPS not in completed_actions(snap)
    assert LOOPS in completed_actions(dropped)
