"""A root action whose questions are all non-answers holds the actions that need it.

A run that goes on after such an action builds on nothing: no scope, no
stakeholders, no functions. The hold is the one of a question that ended on
invalid replies (see `test_hold`), applied to the whole action: it needs at
least one question, every question a non-answer (unknown or not assessable) and
no answered one. An action that has answered questions holds nothing for the
non-answers of its other subjects.
"""

from pathlib import Path

import pytest
from ledger import ledger_helpers as h

from asago_stpa.core import askable, pending_work
from asago_stpa.ledger.generate import (
    completed_actions,
    held_questions,
    holds_without_an_answer,
    run_status_of,
)
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.method.roots import ROOT_ACTIONS
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.ledger import Budgets, QuestionStatus
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.runner import finish

ALL = frozenset(spec.name for spec in ACTION_SPECS)
ROOTS = tuple(spec.name for spec in ACTION_SPECS if spec.name in ROOT_ACTIONS)
CASES = Path(__file__).parent.parent / "cases"
RECORDED = ("payments-tools", "payments-sparse", "klarna-degraded")
NON_ANSWERS: tuple[QuestionStatus, ...] = ("unknown", "not_assessable")


SETTLED = finish(h.settled(h.bundle()))


@pytest.fixture(scope="module")
def settled() -> Snapshot:
    return SETTLED


def dependents(name: str) -> frozenset[str]:
    found: set[str] = set()
    for _ in range(len(ACTION_SPECS)):
        found |= {
            s.name
            for s in ACTION_SPECS
            if name in s.requires or found & set(s.requires)
        }
    return frozenset(found)


def rows(snap: Snapshot, name: str):
    return [q for q in snap.questions if q.key.action == name]


# The roots that the payments ledger holds a question of, and those it holds two
# or more of.
ASKED = tuple(n for n in ROOTS if rows(SETTLED, n))
SEVERAL = tuple(n for n in ROOTS if len(rows(SETTLED, n)) > 1)


def ended(
    snap: Snapshot, name: str, status: QuestionStatus, only: int | None = None
) -> Snapshot:
    """`snap` with the entries of `name` (the `only`th, when given) ended in
    `status` with a reason of the model's own."""
    keys = [q.key for q in rows(snap, name)]
    chosen = keys if only is None else [keys[only]]
    questions = tuple(
        h.with_status(q, status, reason="the sources say nothing")
        if q.key in chosen
        else q
        for q in snap.questions
    )
    return snap.model_copy(update={"questions": questions})


# The predicate.


@pytest.mark.parametrize("status", NON_ANSWERS)
def test_unknown_and_not_assessable_questions_hold_when_none_is_answered(status):
    questions = [h.question("define_scope", s, status) for s in ("a", "b")]
    assert holds_without_an_answer("define_scope", questions)


@pytest.mark.parametrize("status", NON_ANSWERS)
def test_one_answered_question_keeps_the_action_from_holding(status):
    questions = [h.question("identify_vulnerabilities", "a", status)]
    questions.append(h.question("identify_vulnerabilities", "b", "answered"))
    assert not holds_without_an_answer("identify_vulnerabilities", questions)


def test_an_action_with_no_question_holds_nothing():
    assert not holds_without_an_answer("define_scope", [])


@pytest.mark.parametrize(
    "status", ["not_applicable", "answered", "open", "stale", "scheduled", "deferred"]
)
def test_only_a_non_answer_counts_as_no_answer(status):
    assert not holds_without_an_answer(
        "define_scope", [h.question("define_scope", "a", status)]
    )


def test_a_mixed_action_of_non_answer_and_not_applicable_holds_nothing():
    questions = [
        h.question("define_scope", "a", "unknown"),
        h.question("define_scope", "b", "not_applicable"),
    ]
    assert not holds_without_an_answer("define_scope", questions)


def test_an_action_that_is_no_root_holds_nothing_whatever_its_questions():
    questions = [h.question("judge_not_providing", "a", "unknown")]
    assert not holds_without_an_answer("judge_not_providing", questions)


# The ledger of a run.


@pytest.mark.parametrize("name", ASKED)
@pytest.mark.parametrize("status", NON_ANSWERS)
def test_a_root_without_an_answered_question_holds_every_dependent(
    settled, name, status
):
    snap = ended(settled, name, status)
    waiting = dependents(name)
    assert completed_actions(settled) == ALL
    assert completed_actions(snap) == ALL - {name} - waiting
    assert held_questions(snap) == tuple(rows(snap, name))
    assert run_status_of(snap) == "incomplete"


@pytest.mark.parametrize("name", SEVERAL)
def test_a_root_with_one_answered_question_holds_nothing(settled, name):
    snap = ended(settled, name, "not_assessable", only=0)
    assert completed_actions(snap) == ALL
    assert held_questions(snap) == ()
    assert run_status_of(snap) == "closed_with_unknowns"


def test_the_ledger_of_the_payments_bundle_covers_most_roots():
    assert len(ASKED) >= 9 and len(SEVERAL) >= 4


@pytest.mark.parametrize("name", ASKED)
def test_a_root_whose_questions_are_all_not_applicable_holds_nothing(settled, name):
    snap = ended(settled, name, "not_applicable")
    assert completed_actions(snap) == ALL
    assert held_questions(snap) == ()


@pytest.mark.parametrize("status", NON_ANSWERS)
def test_a_required_action_that_is_no_root_holds_nothing(settled, status):
    snap = ended(settled, "judge_not_providing", status)
    assert completed_actions(snap) == ALL
    assert held_questions(snap) == ()


def test_a_held_root_stops_the_dependents_from_asking_anything(settled):
    snap = ended(settled, "identify_stakeholders", "not_assessable")
    reopened = h.with_status(rows(snap, "identify_stakeholder_values")[0], "open")
    snap = snap.model_copy(
        update={
            "questions": tuple(
                reopened if q.key == reopened.key else q for q in snap.questions
            )
        }
    )
    assert askable(snap) == ()
    assert pending_work(snap, Budgets()) == ()


def test_the_blocker_is_named_with_its_reason(settled):
    snap = ended(settled, "define_scope", "not_assessable")
    (blocker,) = held_questions(snap)
    assert (blocker.status, blocker.reason) == (
        "not_assessable",
        "the sources say nothing",
    )


# The recorded runs.


def recorded(case: str) -> Snapshot:
    path = CASES / case / "analysis.json"
    return AnalysisBundle.model_validate_json(path.read_text()).snapshot


@pytest.mark.parametrize("case", RECORDED)
def test_no_action_of_a_recorded_run_holds_for_want_of_an_answer(case):
    snap = recorded(case)
    for name in ROOTS:
        assert not holds_without_an_answer(name, rows(snap, name)), name
    assert held_questions(snap) == ()


@pytest.mark.parametrize("case", RECORDED)
def test_every_root_of_a_recorded_run_has_an_answered_question(case):
    snap = recorded(case)
    for name in ROOTS:
        assert any(q.status == "answered" for q in rows(snap, name)), name


def test_the_actions_a_recorded_run_leaves_with_only_non_answers_are_no_roots():
    unanswered = set()
    for case in RECORDED:
        snap = recorded(case)
        for spec in ACTION_SPECS:
            own = rows(snap, spec.name)
            if own and not any(q.status == "answered" for q in own):
                unanswered.add(spec.name)
    assert unanswered
    assert not unanswered & ROOT_ACTIONS
    assert by_name("judge_not_providing").name in unanswered
