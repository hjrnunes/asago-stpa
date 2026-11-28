"""Tests that a context variable no structure question reads leaves them as they are.

The step that chooses the context variables comes after the structure steps, and
its answers may name variables of their own. A structure question that listed
those variables, or read the whole table of variables, would reopen each time the
step made one. The variables are made through the engine (`answered`), never by
hand.
"""

import pytest
from answer_helpers import answered

from asago_stpa.method.common import structure_variables
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.views.project import view_ids

SELECT = "select_context_variables"
STRUCTURE_QUESTIONS = (
    "identify_beliefs",
    "identify_belief_updates",
    "trace_control_paths",
    "profile_controllers",
    "assess_loop_conditions",
    "assess_constraint_enforcement",
    "assess_coordination",
)
NEW = {
    "handle": "n1",
    "name": "invoices waiting for payment",
    "domain": ["none", "some"],
    "spans": [],
}


def _with_context_variable(snap):
    return answered(snap, SELECT, "CA-1", selected=["X-1", "n1"], new=[NEW])


@pytest.fixture
def pay_snapshot_with_context_variable(pay_snapshot_acting):
    return _with_context_variable(pay_snapshot_acting)


def test_the_answer_makes_a_variable_the_structure_questions_leave_out(
    pay_snapshot_acting, pay_snapshot_with_context_variable
):
    made = {v.id for v in pay_snapshot_with_context_variable.variables} - {
        v.id for v in pay_snapshot_acting.variables
    }
    assert len(made) == 1
    assert made.isdisjoint(
        v.id for v in structure_variables(pay_snapshot_with_context_variable)
    )
    assert {v.id for v in structure_variables(pay_snapshot_acting)} == {
        v.id for v in pay_snapshot_acting.variables
    }


@pytest.mark.parametrize("action", STRUCTURE_QUESTIONS)
def test_a_context_variable_leaves_the_structure_questions_as_they_are(
    action, pay_snapshot_acting, pay_snapshot_with_context_variable
):
    before = by_name(action).enumerate(pay_snapshot_acting)
    after = by_name(action).enumerate(pay_snapshot_with_context_variable)
    assert before
    assert [(s.key, s.scope) for s in after] == [(s.key, s.scope) for s in before]
    assert [s.deps for s in after] == [s.deps for s in before]


@pytest.mark.parametrize("action", STRUCTURE_QUESTIONS)
def test_a_context_variable_is_no_part_of_the_view_of_a_structure_question(
    action, pay_snapshot_acting, pay_snapshot_with_context_variable
):
    snap = pay_snapshot_with_context_variable
    held = {v.id for v in pay_snapshot_acting.variables}
    made = {v.id for v in snap.variables} - held
    for subject in by_name(action).enumerate(snap):
        key = QuestionKey(action=action, subject=subject.key, scope=subject.scope)
        shown = view_ids(snap, by_name(action).family, key).elements
        assert made.isdisjoint(shown)
