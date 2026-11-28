"""What the question that finds the vulnerabilities of a loss shows and reads.

The procedure tells the model to read the loss and the values and risk cards it
comes from. The view shows both as text, and the question goes stale when either
changes.
"""

import pytest

from asago_stpa.aliasing import build_alias_table
from asago_stpa.method.define_purpose import vulnerability_subjects
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import get, with_added, with_replaced
from asago_stpa.views.project import project, view_ids

FINDING = QuestionKey(action="identify_vulnerabilities", subject="L-1")


def shown(snap, family, key, ext=frozenset()):
    refs = view_ids(snap, family, key, ext)
    return project(snap, family, key, build_alias_table(snap, refs), ext), refs


def revised(snap, ident, **update):
    """`snap` with the record `ident` changed by `update`, one revision on."""
    record = get(snap, ident)
    return with_replaced(
        snap, record.model_copy(update={"rev": record.rev + 1, **update})
    )


def subject_deps(snap, key="L-1"):
    return next(s.deps for s in vulnerability_subjects(snap) if s.key == key)


# The values and the risk cards of the subject loss.


def test_the_finding_question_shows_the_values_its_loss_comes_from(
    pay_snap_requirements,
):
    view, _ = shown(pay_snap_requirements, "identify_vulnerabilities", FINDING)
    assert [i.ref for i in view.loss_values] == ["VAL-1"]
    assert view.loss_values[0].text == (
        "Money leaves the account only with the owner's approval."
    )


def test_the_finding_question_shows_the_cards_its_loss_comes_from(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    view, refs = shown(snap, "identify_vulnerabilities", FINDING)
    (card,) = view.loss_risk_cards
    assert card.name == "Unapproved payment"
    assert refs.risks == {"credo-risk-026"}


def test_a_loss_that_comes_from_no_risk_shows_its_value_and_no_card(
    pay_snap_requirements,
):
    snap = revised(pay_snap_requirements, "L-1", from_risks=())
    view, _ = shown(snap, "identify_vulnerabilities", FINDING)
    assert view.loss_risk_cards == ()
    assert [i.ref for i in view.loss_values] == ["VAL-1"]


@pytest.mark.parametrize(
    "key",
    [
        QuestionKey(action="review_vulnerability_wording", subject="V-1"),
        QuestionKey(action="derive_system_constraints", subject="V-1"),
    ],
    ids=lambda k: k.action,
)
def test_the_questions_about_one_vulnerability_leave_the_loss_sources_out(
    key, pay_snap_requirements
):
    view, _ = shown(pay_snap_requirements, "identify_vulnerabilities", key)
    assert view.loss_values is None and view.loss_risk_cards is None


def test_the_extension_still_adds_every_card(pay_snap_requirements):
    snap = pay_snap_requirements
    ext = frozenset({"risk_cards"})
    base, _ = shown(snap, "identify_vulnerabilities", FINDING)
    wide, _ = shown(snap, "identify_vulnerabilities", FINDING, ext)
    assert base.risk_cards is None
    assert len(wide.risk_cards) == 2
    assert [c.name for c in wide.loss_risk_cards] == ["Unapproved payment"]
    assert [c.name for c in base.loss_risk_cards] == ["Unapproved payment"]


def test_the_card_of_a_loss_carries_its_description(pay_snap_requirements):
    snap = pay_snap_requirements
    cards = tuple(
        c.model_copy(update={"description": "A sender poses as the owner."})
        for c in snap.input.risks
    )
    edited = snap.model_copy(
        update={"input": snap.input.model_copy(update={"risks": cards})}
    )
    view, _ = shown(edited, "identify_vulnerabilities", FINDING)
    assert [c.description for c in view.loss_risk_cards] == [
        "A sender poses as the owner."
    ]


def test_a_card_that_the_input_lacks_is_left_out(pay_snap_requirements):
    snap = revised(pay_snap_requirements, "L-1", from_risks=("no-such-risk",))
    view, _ = shown(snap, "identify_vulnerabilities", FINDING)
    assert view.loss_risk_cards == ()


# The question of a loss goes stale with what its view shows of the loss.


def test_the_finding_question_reads_the_cards_of_its_loss(pay_snap_requirements):
    snap = pay_snap_requirements
    cards = tuple(
        c.model_copy(update={"description": "Changed."})
        if c.risk_id == "credo-risk-026"
        else c
        for c in snap.input.risks
    )
    edited = snap.model_copy(
        update={"input": snap.input.model_copy(update={"risks": cards})}
    )
    assert subject_deps(edited) != subject_deps(snap)


def test_the_finding_question_ignores_the_cards_of_other_risks(pay_snap_requirements):
    snap = pay_snap_requirements
    cards = tuple(
        c.model_copy(update={"description": "Changed."})
        if c.risk_id == "atlas-hallucination"
        else c
        for c in snap.input.risks
    )
    edited = snap.model_copy(
        update={"input": snap.input.model_copy(update={"risks": cards})}
    )
    assert subject_deps(edited) == subject_deps(snap)


def test_the_finding_question_reads_the_values_of_its_loss(pay_snap_requirements):
    snap = pay_snap_requirements
    value = get(snap, "VAL-1").model_copy(update={"rev": 1, "statement": "Changed."})
    assert subject_deps(with_replaced(snap, value)) != subject_deps(snap)
    assert ("VAL-1", 0) in subject_deps(snap).records


def test_the_finding_question_ignores_the_vulnerabilities_its_answers_write(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    vulnerability = get(snap, "V-1")
    again = vulnerability.model_copy(
        update={"rev": vulnerability.rev + 1, "condition": "Changed."}
    )
    assert subject_deps(with_replaced(snap, again)) == subject_deps(snap)


# Every id a reply may cite has an alias in the view.


def test_the_finding_question_shows_every_loss_a_vulnerability_may_name(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    _, refs = shown(snap, "identify_vulnerabilities", FINDING)
    assert {loss.id for loss in snap.losses} <= refs.elements


def test_the_risk_question_shows_every_loss_a_disposition_may_name(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    key = QuestionKey(action="relate_risks_to_losses", subject="atlas-hallucination")
    _, refs = shown(snap, "define_purpose", key)
    assert {loss.id for loss in snap.losses} <= refs.elements
    assert refs.risks == {card.risk_id for card in snap.input.risks}


def test_the_function_question_shows_every_goal_a_function_may_serve(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    key = QuestionKey(action="identify_system_functions", subject="SCO-1")
    _, refs = shown(snap, "define_purpose", key)
    assert {value.id for value in snap.values} <= refs.elements


def test_a_snapshot_with_a_second_loss_gives_each_loss_its_own_sources(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    second = get(snap, "L-1").model_copy(
        update={"id": "L-2", "from_risks": ("atlas-hallucination",), "from_values": ()}
    )
    snap = with_added(snap, second)
    view, _ = shown(
        snap,
        "identify_vulnerabilities",
        QuestionKey(action="identify_vulnerabilities", subject="L-2"),
    )
    assert view.loss_values == ()
    assert [c.name for c in view.loss_risk_cards] == ["Misleading completion"]
