"""An empty list is no answer where the method says the subject has something.

A stakeholder list, the values of a stakeholder, the losses of a value, the
functions of the scope and the scenarios of an unsafe control action each hold at
least one item. A reply that lists none reopens the question with a correction
that names the way out.
"""

import pytest
from answer_helpers import answered, question_of
from pydantic import ValidationError

from asago_stpa.method.registry import by_name
from asago_stpa.model.snapshot import get, with_added

# Each case: the action, its list field, the fixture that holds its subject, the
# subject, and the words the correction must hold.
CASES = {
    "identify_stakeholders": (
        "stakeholders",
        "pay_snapshot_scope",
        "SCO-1",
        ("Name at least one", "not_assessable", "missing_input"),
    ),
    "identify_stakeholder_values": (
        "values",
        "pay_snapshot_stakeholders",
        "ST-1",
        ("State at least one value or goal", "not_assessable", "missing_input"),
    ),
    "derive_losses_from_values": (
        "losses",
        "pay_snapshot_values",
        "VAL-1",
        ("State at least one loss", "not_applicable", "reason"),
    ),
    "assemble_scenarios": (
        "scenarios",
        "pay_snapshot_causes",
        "UCA-1",
        ("Name at least one scenario", "not_applicable", "missing_input"),
    ),
}
FUNCTIONS = "identify_system_functions"
FUNCTIONS_WORDS = ("State at least one function", "not_assessable", "missing_input")


def _problem(name: str, payload: dict) -> str:
    with pytest.raises(ValidationError) as caught:
        by_name(name).answer.validate({"kind": "answer", **payload})
    return "; ".join(error["msg"] for error in caught.value.errors())


@pytest.mark.parametrize("name", list(CASES))
def test_an_empty_list_is_invalid_and_names_the_way_out(name):
    field, _, _, words = CASES[name]
    message = _problem(name, {field: []})
    assert f"{field} is empty" in message
    for word in words:
        assert word in message


@pytest.mark.parametrize("name", list(CASES))
def test_a_non_answer_that_names_what_is_missing_is_valid(name):
    reply = {"kind": "not_assessable", "missing_input": "the view lacks it"}
    assert by_name(name).answer.validate(reply).missing_input == "the view lacks it"


@pytest.mark.parametrize("name", list(CASES))
def test_an_empty_reply_reopens_the_question_with_the_correction(name, request):
    field, fixture, subject, words = CASES[name]
    snap = answered(request.getfixturevalue(fixture), name, subject, **{field: []})
    row = question_of(snap, name, subject)
    assert (row.status, row.attempts) == ("open", 1)
    assert words[0] in (row.correction or "")


def test_an_empty_list_of_functions_for_the_scope_reopens_the_question(
    pay_snapshot_values,
):
    snap = answered(pay_snapshot_values, FUNCTIONS, "SCO-1", functions=[])
    row = question_of(snap, FUNCTIONS, "SCO-1")
    assert (row.status, row.attempts) == ("open", 1)
    assert FUNCTIONS_WORDS[0] in (row.correction or "")
    assert snap.system_functions == ()


def test_a_scope_non_answer_for_functions_is_accepted(pay_snapshot_values):
    reply = {"kind": "not_assessable", "missing_input": "the view lacks goals"}
    assert by_name(FUNCTIONS).answer.validate(reply).missing_input


def test_an_empty_list_of_functions_for_a_goal_is_still_an_answer(
    pay_snapshot_values,
):
    value = get(pay_snapshot_values, "VAL-1")
    goal = value.model_copy(update={"id": "VAL-9", "kind": "goal"})
    snap = with_added(pay_snapshot_values, goal)
    snap = answered(snap, FUNCTIONS, "VAL-9", scope="goal", functions=[])
    (row,) = (q for q in snap.questions if q.key.scope == "goal")
    assert (row.key.subject, row.status) == ("VAL-9", "answered")
