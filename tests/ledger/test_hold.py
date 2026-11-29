"""Tests that a question which ended `unknown` on invalid replies holds the actions
that need its action, and that no other unknown does.

A reply that is no valid answer after the corrections, or that repeats a failed
reply, says nothing about the question. The actions that need its action wait,
so a run never builds on the nothing such an action left.
"""

from typing import get_args

import pytest
from ledger import ledger_helpers as h

from asago_stpa.core import askable, deterministic_items, pending_work
from asago_stpa.ledger.generate import (
    REQUIRED_ACTIONS,
    action_complete,
    completed_actions,
    completed_steps,
    due_deterministic,
    held_questions,
    holds_later_steps,
    judgements_ready,
    requirements_met,
    run_status_of,
    sync_ledger,
)
from asago_stpa.logic.ledger_state import run_status
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.method.roots import ROOT_ACTIONS
from asago_stpa.model.ledger import TERMINAL, Budgets, Question, QuestionStatus
from asago_stpa.model.snapshot import Snapshot, get, with_replaced
from asago_stpa.runner import finish

STATUSES = get_args(QuestionStatus)
ALL = frozenset(spec.name for spec in ACTION_SPECS)
JUDGEMENTS = frozenset(spec.name for spec in ACTION_SPECS if spec.kind == "judgement")
# The upstream action of the tests: required by others, and no root, so a model's
# own unknown to all its questions holds nothing (see `test_hold_unanswered`).
STAKEHOLDERS = "derive_losses_from_values"
VALUES = "relate_risks_to_losses"
RELATE = "relate_risks_to_losses"
CHECK = "check_risk_loss_tracing"
# Actions that no other action requires, each with entries in the payments ledger.
LEAVES = (
    "identify_responsibility_constraints",
    "assess_context_knowledge",
    "explain_uncited_vulnerabilities",
)

# The reasons that hold, and the ones that look like them and do not.
HOLDING = (
    "invalid_after_corrections: the reply names no loss",
    "invalid_after_corrections: ",
    "invalid_after_corrections:",
    "identical_failure",
)
NOT_HOLDING = (
    None,
    "",
    "no basis",
    "missing_context: spans (asked twice)",
    "budget: new subjects per pass",
    "not scripted in fixture",
    "xinvalid_after_corrections: x",
    "identical_failure2",
    "identical_failure: x",
    "identical_failure ",
    " identical_failure",
    "Identical_failure",
    "note: invalid_after_corrections: x",
    "invalid_after_corrections",
    "invalid_after_corrections x",
    "INVALID_AFTER_CORRECTIONS: x",
)
REASONS = [(reason, True) for reason in HOLDING] + [
    (reason, False) for reason in NOT_HOLDING
]


@pytest.fixture(scope="module")
def settled() -> Snapshot:
    """Every record of the payments analysis, with every action settled and the
    run finished, as the runner leaves a run that ended on its own."""
    return finish(h.settled(h.bundle()))


def ended(
    snap: Snapshot,
    name: str,
    reason: str | None,
    status: QuestionStatus = "unknown",
    only: int | None = None,
) -> Snapshot:
    """`snap` with the entries of the action `name` (the `only`th one, counted
    from 0, when it is given) in `status` with `reason`."""
    keys = [q.key for q in snap.questions if q.key.action == name]
    chosen = keys if only is None else [keys[only]]
    questions = tuple(
        h.with_status(q, status, reason=reason) if q.key in chosen else q
        for q in snap.questions
    )
    return snap.model_copy(update={"questions": questions})


def dependents(name: str) -> frozenset[str]:
    """The actions that need `name`, directly or through other actions."""
    found: frozenset[str] = frozenset()
    for _ in range(len(ACTION_SPECS)):
        step = frozenset(
            spec.name
            for spec in ACTION_SPECS
            if name in spec.requires or not found.isdisjoint(spec.requires)
        )
        if step == found:
            return found
        found = step
    raise AssertionError("the requirements do not form a finite chain")


def without_rows(snap: Snapshot, name: str) -> Snapshot:
    """`snap` without the entries of the action `name`."""
    kept = tuple(q for q in snap.questions if q.key.action != name)
    return snap.model_copy(update={"questions": kept})


def entry(snap: Snapshot, name: str, index: int = 0) -> Question:
    return [q for q in snap.questions if q.key.action == name][index]


# What the registry says about the actions that need each other.


def test_the_fixtures_have_the_dependents_the_tests_rely_on():
    waiting = dependents(STAKEHOLDERS)
    assert {VALUES, CHECK} <= waiting
    assert STAKEHOLDERS in REQUIRED_ACTIONS
    assert STAKEHOLDERS in by_name(VALUES).requires
    assert STAKEHOLDERS not in ROOT_ACTIONS
    for name in LEAVES:
        assert all(name not in spec.requires for spec in ACTION_SPECS)
        assert name not in REQUIRED_ACTIONS


def test_the_required_actions_are_the_names_the_specs_require():
    assert REQUIRED_ACTIONS == {n for spec in ACTION_SPECS for n in spec.requires}
    assert REQUIRED_ACTIONS < ALL


# The predicate of one question.


@pytest.mark.parametrize(("reason", "holds"), REASONS)
def test_only_an_invalid_reply_unknown_of_a_required_action_holds(reason, holds):
    required = h.question(STAKEHOLDERS, "ST", "unknown")
    assert holds_later_steps(required.model_copy(update={"reason": reason})) is holds


@pytest.mark.parametrize("reason", HOLDING)
def test_an_invalid_reply_unknown_of_a_leaf_action_holds_nothing(reason):
    leaf = h.question(LEAVES[0], "S", "unknown").model_copy(update={"reason": reason})
    assert not holds_later_steps(leaf)


@pytest.mark.parametrize("status", [s for s in STATUSES if s != "unknown"])
@pytest.mark.parametrize("reason", HOLDING)
def test_a_status_other_than_unknown_holds_nothing_whatever_its_reason(status, reason):
    other = h.question(STAKEHOLDERS, "ST", status).model_copy(update={"reason": reason})
    assert not holds_later_steps(other)


# One held question: the action and everything that needs it wait.


@pytest.mark.parametrize("reason", HOLDING)
def test_an_invalid_reply_unknown_holds_its_action_and_every_dependent(settled, reason):
    snap = ended(settled, STAKEHOLDERS, reason)
    waiting = dependents(STAKEHOLDERS)
    assert completed_actions(settled) == ALL
    assert not action_complete(snap, by_name(STAKEHOLDERS))
    done = completed_actions(snap)
    assert done == ALL - {STAKEHOLDERS} - waiting
    assert {s.name for s in judgements_ready(done)} == JUDGEMENTS - waiting
    for spec in ACTION_SPECS:
        assert requirements_met(snap, spec) == (spec.name not in waiting)
    for name in (VALUES, CHECK):
        assert not action_complete(snap, by_name(name))


def test_the_steps_of_the_waiting_actions_are_not_complete(settled):
    snap = ended(settled, STAKEHOLDERS, "identical_failure")
    step = by_name(STAKEHOLDERS).step
    assert step in completed_steps(settled)
    assert step not in completed_steps(snap)
    assert completed_steps(snap) < completed_steps(settled)


@pytest.mark.parametrize(("reason", "holds"), REASONS)
def test_only_the_invalid_reasons_stop_the_actions_that_need_the_action(
    settled, reason, holds
):
    snap = ended(settled, STAKEHOLDERS, reason)
    expected = ALL - {STAKEHOLDERS} - dependents(STAKEHOLDERS) if holds else ALL
    assert completed_actions(snap) == expected
    assert action_complete(snap, by_name(STAKEHOLDERS)) is not holds
    assert held_questions(snap) == ((entry(snap, STAKEHOLDERS),) if holds else ())
    assert run_status_of(snap) == ("incomplete" if holds else "closed_with_unknowns")


@pytest.mark.parametrize("status", [s for s in STATUSES if s != "unknown"])
@pytest.mark.parametrize("reason", HOLDING)
def test_a_status_other_than_unknown_never_holds_the_actions_that_need_it(
    settled, status, reason
):
    snap = ended(settled, STAKEHOLDERS, reason, status)
    handled = status in TERMINAL or status == "scheduled"
    assert (STAKEHOLDERS in completed_actions(snap)) is handled
    assert (VALUES in completed_actions(snap)) is handled
    assert held_questions(snap) == ()


@pytest.mark.parametrize("name", LEAVES)
@pytest.mark.parametrize("reason", HOLDING)
def test_an_invalid_reply_unknown_of_a_leaf_action_ends_the_run_with_unknowns(
    settled, name, reason
):
    snap = ended(settled, name, reason)
    assert any(q.status == "unknown" for q in snap.questions if q.key.action == name)
    assert completed_actions(snap) == ALL
    assert action_complete(snap, by_name(name))
    assert held_questions(snap) == ()
    assert run_status_of(snap) == "closed_with_unknowns"


# What the held action keeps its dependents from doing.


def open_dependent(snap: Snapshot) -> Snapshot:
    """`snap` where the entry of `VALUES` is open."""
    reopened = h.with_status(entry(snap, VALUES), "open")
    questions = tuple(reopened if q.key == reopened.key else q for q in snap.questions)
    return snap.model_copy(update={"questions": questions})


@pytest.mark.parametrize(("reason", "holds"), REASONS)
def test_a_dependent_asks_no_question_while_held(settled, reason, holds):
    snap = open_dependent(ended(settled, STAKEHOLDERS, reason))
    asked = [q.key for q in askable(snap)]
    assert asked == ([] if holds else [entry(snap, VALUES).key])
    assert (pending_work(snap, Budgets()) == ()) is holds


@pytest.mark.parametrize(("reason", "holds"), REASONS)
def test_a_dependent_runs_no_check_while_held(settled, reason, holds):
    snap = h.without_runs(
        ended(settled, STAKEHOLDERS, reason), "check_risk_loss_tracing"
    )
    due = [spec.name for spec, _ in due_deterministic(snap)]
    items = [item.action for item in deterministic_items(snap)]
    expected = [] if holds else ["check_risk_loss_tracing"]
    assert due == expected and items == expected
    assert (pending_work(snap, Budgets()) == ()) is holds


@pytest.mark.parametrize(("reason", "holds"), REASONS)
def test_a_pass_adds_no_question_for_a_dependent_while_held(settled, reason, holds):
    base = ended(settled, STAKEHOLDERS, reason)
    removed = len([q for q in base.questions if q.key.action == VALUES])
    snap = without_rows(base, VALUES)
    opened = sync_ledger(snap, Budgets())
    added = [q for q in opened.questions if q.key.action == VALUES]
    assert len(added) == (0 if holds else removed)
    assert len(opened.questions) == len(snap.questions) + (0 if holds else removed)


def test_a_dependent_further_down_waits_too(settled):
    snap = without_rows(ended(settled, STAKEHOLDERS, "identical_failure"), VALUES)
    opened = sync_ledger(without_rows(snap, "identify_vulnerabilities"), Budgets())
    assert {q.key.action for q in opened.questions} == {
        q.key.action
        for q in snap.questions
        if q.key.action != "identify_vulnerabilities"
    }


# Naming the blockers.


def test_the_held_questions_come_in_ledger_order(settled):
    both = ended(settled, RELATE, "identical_failure")
    both = ended(both, RELATE, "invalid_after_corrections: the loss is empty", only=1)
    both = ended(both, LEAVES[0], "identical_failure")
    both = ended(both, STAKEHOLDERS, "no basis")
    first, second = (entry(both, RELATE, 0), entry(both, RELATE, 1))
    assert first.reason != second.reason
    assert held_questions(both) == (first, second)
    flipped = both.model_copy(update={"questions": both.questions[::-1]})
    assert held_questions(flipped) == (second, first)
    assert run_status_of(both) == "incomplete"


def test_only_the_held_question_of_two_in_a_chain_is_named(settled):
    chain = ended(settled, STAKEHOLDERS, "identical_failure")
    chain = ended(chain, "identify_vulnerabilities", "identical_failure")
    assert not requirements_met(chain, by_name("identify_vulnerabilities"))
    assert held_questions(chain) == (entry(chain, STAKEHOLDERS),)


def test_nothing_is_held_when_no_question_ended_on_invalid_replies(settled):
    assert held_questions(settled) == ()
    assert run_status_of(settled) == "closed"


@pytest.fixture(scope="module")
def dropped() -> Snapshot:
    """The payments analysis where `V-5` is about no variable, so no action
    enumerates the loop conditions of `X-4`, with every action settled."""
    bundle = h.bundle()
    held = get(bundle, "V-5")
    changed = held.model_copy(update={"rev": held.rev + 1, "about": ()})
    return h.settled(with_replaced(bundle, changed))


def test_an_entry_of_a_subject_nothing_enumerates_holds_nothing(dropped):
    gone = h.question("assess_loop_conditions", "X-4", "unknown")
    gone = gone.model_copy(update={"reason": "identical_failure"})
    snap = h.with_rows(dropped, gone)
    assert holds_later_steps(gone)
    assert held_questions(snap) == ()
    assert completed_actions(snap) == completed_actions(dropped)
    assert run_status_of(snap) == run_status_of(dropped)


def test_the_run_status_is_the_one_of_the_ledger_when_nothing_is_held(settled):
    assert run_status_of(settled) == run_status(settled, held=False)
    held = ended(settled, STAKEHOLDERS, "identical_failure")
    assert run_status_of(held) == run_status(held, held=True) == "incomplete"
