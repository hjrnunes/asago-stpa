"""A question that lists new records, asked again, states the records it made.

`select_context_variables` makes a variable, a domain claim that names the variable
by its handle, and a selection that lists it. Asked again with the same variable, the
variable and the selection stay, and a claim that says another thing is new and names
the variable that is there. The replies go through the engine (`answered`).
"""

import random

from answer_helpers import answered

from asago_stpa.logic.availability import unavailable_ids
from asago_stpa.method.define_purpose import WORDING_CRITERIA, review_rounds
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.testing.churn import _shuffled

SELECT = "select_context_variables"
WORDING = "review_vulnerability_wording"
FIRST = {
    "handle": "n1",
    "name": "invoices waiting for payment",
    "domain": ["none", "some"],
    "spans": [],
}
SECOND = {
    "handle": "n2",
    "name": "refunds issued today",
    "domain": ["none", "some"],
    "spans": [],
}
WIDER = {**FIRST, "domain": ["none", "some", "many"]}
OPTED_OUT = {
    "review_vulnerability_wording",
    "review_control_structure",
    "judge_providing",
    "judge_not_providing",
    "judge_timing",
    "judge_duration",
}


def _select(snap, *new, selected=("X-1",)):
    kept = [*selected, *(item["handle"] for item in new)]
    return answered(snap, SELECT, "CA-1", selected=kept, new=list(new))


def _variable_claims(snap):
    return [
        c for c in snap.claims if c.attribute == "domain" and c.subject.startswith("X-")
    ]


def test_a_variable_the_reply_declares_again_keeps_its_id(pay_snapshot_acting):
    one = _select(pay_snapshot_acting, FIRST)
    two = _select(one, FIRST)
    assert two.variables == one.variables
    assert two.claims == one.claims
    assert two.context_selections == one.context_selections
    assert len(two.answers) == len(one.answers)


def test_a_claim_that_says_another_thing_names_the_variable_that_is_there(
    pay_snapshot_acting,
):
    one = _select(pay_snapshot_acting, FIRST)
    two = _select(one, WIDER)
    assert [(v.id, v.rev) for v in two.variables] == [
        (v.id, v.rev) for v in one.variables
    ]
    (variable,) = [v.id for v in two.variables if v.name == FIRST["name"]]
    newest = _variable_claims(two)[-1]
    assert newest.id != _variable_claims(one)[-1].id
    assert newest.subject == variable
    assert variable in two.context_selections[-1].variables
    assert len(two.context_selections) == len(one.context_selections)
    assert len(two.answers) == len(one.answers) + 1


def test_the_selection_that_is_stated_again_is_cited_for_the_new_answer(
    pay_snapshot_acting,
):
    one = _select(pay_snapshot_acting, FIRST)
    two = _select(one, WIDER)
    (selection,) = two.context_selections
    assert selection.rev == 0
    assert selection.derived_from[0].ref == two.answers[-1].id
    assert unavailable_ids(two).isdisjoint(v.id for v in two.variables)


def test_a_reply_that_goes_back_to_the_first_makes_that_claim_again(
    pay_snapshot_acting,
):
    one = _select(pay_snapshot_acting, FIRST)
    two = _select(one, WIDER)
    three = _select(two, FIRST)
    domains = [c.value for c in _variable_claims(three)]
    assert len(domains) == len(_variable_claims(one)) + 2
    assert domains[0] == domains[-1]
    assert len({c.id for c in three.claims}) == len(three.claims)


def test_the_same_variables_in_another_order_are_the_same_variables(
    pay_snapshot_acting,
):
    one = _select(pay_snapshot_acting, FIRST, SECOND)
    again = _shuffled([FIRST, SECOND], random.Random(5))
    again = [{**item, "handle": f"n{n}"} for n, item in enumerate(again, 1)]
    two = _select(one, *again)
    assert [v.id for v in two.variables] == [v.id for v in one.variables]
    assert [(c.id, c.rev) for c in two.claims] == [(c.id, c.rev) for c in one.claims]
    assert len(two.answers) == len(one.answers) + 1


def test_a_variable_in_other_words_is_a_new_variable(pay_snapshot_acting):
    one = _select(pay_snapshot_acting, FIRST)
    reworded = {**FIRST, "name": "invoices that wait for payment"}
    two = _select(one, reworded)
    assert len(two.variables) == len(one.variables) + 1


# The actions that count their answers or tell their records apart.


def test_the_actions_that_opt_out_are_the_ones_that_count():
    named = {spec.name for spec in ACTION_SPECS if not spec.dedupes}
    assert named == OPTED_OUT


def test_an_action_dedupes_unless_it_says_it_does_not():
    assert by_name(SELECT).dedupes is True
    assert by_name(WORDING).dedupes is False


def test_a_review_that_says_the_same_twice_has_two_rounds(pay_snapshot_vulns):
    scope = WORDING_CRITERIA[0]
    reply = {"adequate": True, "issues": []}
    one = answered(pay_snapshot_vulns, WORDING, "V-1", scope, **reply)
    two = answered(one, WORDING, "V-1", scope, **reply)
    held = [a for a in two.answers if a.question.action == WORDING]
    assert len(held) == 2
    assert (
        review_rounds(two)[QuestionKey(action=WORDING, subject="V-1", scope=scope)] == 2
    )
