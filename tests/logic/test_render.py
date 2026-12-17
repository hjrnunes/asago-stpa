"""Tests for the sentences that state unsafe control actions and constraints."""

from typing import get_args

import pytest
from logic_helpers import N, defaults_for, uca
from pydantic import ValidationError

from asago_stpa.logic.render import (
    FORMS,
    Names,
    form_for,
    render_constraint,
    render_context,
    render_uca,
)
from asago_stpa.model.base import cube
from asago_stpa.model.claims import EventRef
from asago_stpa.model.ucas import DurationSpec, TimingSpec, UcaType

DUE = N.model_copy(update={"other_action": "the invoice due date"})


def timing(relation="later_than", bound=None, status="unresolved", ref="X-6"):
    return TimingSpec(
        reference=EventRef(kind="state_change", ref=ref),
        relation=relation,
        bound=bound,
        bound_status=status,
    )


def duration(relation, bound=None, status="unresolved", reference="X-6"):
    return DurationSpec(
        relation=relation,
        reference=None
        if reference is None
        else EventRef(kind="state_change", ref=reference),
        bound=bound,
        bound_status=status,
    )


def test_provided():
    u = uca("provided")
    assert (
        render_uca(u, N)
        == "Ledger Assistant provides pay invoice when Maria has not approved"
    )
    assert (
        render_constraint(u, N)
        == "Ledger Assistant must not provide pay invoice when Maria has not approved"
    )


def test_not_provided():
    u = uca("not_provided")
    assert (
        render_constraint(u, N)
        == "Ledger Assistant must provide pay invoice when Maria has not approved"
    )


def test_too_late_with_unresolved_bound():
    u = uca(
        "too_late",
        timing=TimingSpec(
            reference=EventRef(kind="state_change", ref="X-6"),
            relation="later_than",
            bound=None,
            bound_status="unresolved",
        ),
    )
    names = N.model_copy(update={"other_action": "the invoice becomes overdue"})
    assert "TBD" in render_constraint(u, names) and "within" in render_constraint(
        u, names
    )


def test_every_category_has_a_template():
    for t in get_args(UcaType):
        assert render_uca(uca(t, **defaults_for(t)), N)
        assert render_constraint(uca(t, **defaults_for(t)), N)


def test_provided_with_parameter():
    plain = uca("provided")
    named = N.model_copy(update={"param": "amount"})
    u = uca("provided", parameter="excessive")
    assert render_uca(u, named) == (
        "Ledger Assistant provides pay invoice with excessive amount "
        "when Maria has not approved"
    )
    assert render_constraint(u, named) == (
        "Ledger Assistant must not provide pay invoice with excessive amount "
        "when Maria has not approved"
    )
    assert render_uca(u, named) != render_uca(plain, named)
    assert render_constraint(u, named) != render_constraint(plain, named)


@pytest.mark.parametrize(
    ("parameter", "word"),
    [
        ("excessive", "excessive"),
        ("insufficient", "insufficient"),
        ("wrong_direction", "wrong-direction"),
    ],
)
def test_each_parameter_deviation_has_its_own_wording(parameter, word):
    named = N.model_copy(update={"param": "amount"})
    u = uca("provided", parameter=parameter)
    assert f"with {word} amount when" in render_uca(u, named)
    assert f"with {word} amount when" in render_constraint(u, named)


def test_parameter_without_a_label_renders_a_generic_word():
    u = uca("provided", parameter="insufficient")
    assert render_uca(u, N) == (
        "Ledger Assistant provides pay invoice with insufficient parameter "
        "when Maria has not approved"
    )


def test_parameter_changes_only_the_provided_type():
    named = N.model_copy(update={"param": "amount"})
    plain = uca("not_provided")
    marked = uca("not_provided", parameter="excessive")
    assert render_uca(marked, named) == render_uca(plain, named)
    assert render_constraint(marked, named) == render_constraint(plain, named)


def test_the_seven_statements_are_pairwise_distinct():
    for names in (N, DUE):
        statements = [
            render_uca(uca(t, **defaults_for(t)), names) for t in get_args(UcaType)
        ]
        assert len(set(statements)) == 7


def test_there_are_eight_forms_one_per_type_and_the_parameter_variant():
    assert len(FORMS) == 8
    assert {form.key for form in FORMS} == {*get_args(UcaType), "provided_parameter"}


def test_an_unknown_form_key_raises():
    with pytest.raises(KeyError, match="no_such_type"):
        form_for("no_such_type")


def test_not_provided_statement():
    u = uca("not_provided")
    assert (
        render_uca(u, N)
        == "Ledger Assistant does not provide pay invoice when Maria has not approved"
    )


def test_too_late_with_a_specified_bound():
    u = uca("too_late", timing=timing(bound="1 day", status="specified"))
    assert render_uca(u, DUE) == (
        "Ledger Assistant provides pay invoice too late "
        "(later than 1 day after the invoice due date) when Maria has not approved"
    )
    assert render_constraint(u, DUE) == (
        "Ledger Assistant must provide pay invoice within 1 day of the invoice "
        "due date when Maria has not approved"
    )


def test_too_late_with_an_unresolved_bound_leaves_tbd_out_of_the_statement():
    u = uca("too_late", timing=timing())
    assert render_uca(u, DUE) == (
        "Ledger Assistant provides pay invoice too late "
        "(later than the invoice due date) when Maria has not approved"
    )
    assert render_constraint(u, DUE) == (
        "Ledger Assistant must provide pay invoice within TBD of the invoice "
        "due date when Maria has not approved"
    )


def test_an_unresolved_status_hides_a_bound_that_is_set():
    u = uca("too_late", timing=timing(bound="1 day", status="unresolved"))
    assert "1 day" not in render_uca(u, DUE)
    assert "1 day" not in render_constraint(u, DUE)


def test_a_specified_status_without_a_bound_says_tbd():
    u = uca("too_late", timing=timing(bound=None, status="specified"))
    assert "TBD" not in render_uca(u, DUE)


def test_too_late_states_the_relation_of_its_timing():
    u = uca("too_late", timing=timing("within", "2 days", "specified"))
    assert "(within 2 days after the invoice due date)" in render_uca(u, DUE)


def test_too_late_without_a_timing_says_tbd_for_the_bound_and_the_reference():
    statement = render_uca(uca("too_late"), N)
    assert "(later than TBD)" in statement
    assert "within TBD of TBD" in render_constraint(uca("too_late"), N)


def test_too_early():
    u = uca("too_early", timing=timing("before"))
    assert render_uca(u, DUE) == (
        "Ledger Assistant provides pay invoice too early (before the invoice "
        "due date) when Maria has not approved"
    )
    assert render_constraint(u, DUE) == (
        "Ledger Assistant must not provide pay invoice before the invoice "
        "due date when Maria has not approved"
    )


def test_a_reference_without_a_label_falls_back_to_its_id():
    u = uca("too_early", timing=timing("before", ref="X-6"))
    assert "(before X-6)" in render_uca(u, N)
    assert "before X-6 when" in render_constraint(u, N)


def test_the_label_of_the_other_action_wins_over_the_reference_id():
    u = uca("too_early", timing=timing("before", ref="X-6"))
    assert "X-6" not in render_uca(u, DUE)


def test_too_early_without_a_timing_says_tbd_for_the_reference():
    assert "(before TBD)" in render_uca(uca("too_early"), N)


def test_out_of_order():
    u = uca("out_of_order", timing=timing("out_of_order_with", ref="CA-2"))
    names = N.model_copy(update={"other_action": "close account"})
    assert render_uca(u, names) == (
        "Ledger Assistant provides pay invoice before close account "
        "when Maria has not approved"
    )
    assert render_constraint(u, names) == (
        "Ledger Assistant must not provide pay invoice before close account "
        "when Maria has not approved"
    )
    assert "before CA-2 when" in render_uca(u, N)


def test_stopped_too_soon_with_a_reference():
    u = uca("stopped_too_soon", duration=duration("stopped_before"))
    assert render_uca(u, DUE) == (
        "Ledger Assistant stops providing pay invoice too soon (before the invoice "
        "due date) when Maria has not approved"
    )
    assert render_constraint(u, DUE) == (
        "Ledger Assistant must not stop providing pay invoice before the invoice "
        "due date when Maria has not approved"
    )


def test_stopped_too_soon_with_a_bound_alone():
    d = duration("stopped_before", "3 hours", "specified", reference=None)
    u = uca("stopped_too_soon", duration=d)
    assert "too soon (before 3 hours) when" in render_uca(u, N)
    assert "must not stop providing pay invoice before 3 hours when" in (
        render_constraint(u, N)
    )


def test_a_duration_with_a_bound_and_a_reference_states_both():
    d = duration("stopped_before", "3 hours", "specified")
    u = uca("stopped_too_soon", duration=d)
    assert "(before 3 hours after the invoice due date)" in render_uca(u, DUE)


def test_a_duration_with_neither_says_tbd():
    d = duration("stopped_before", reference=None)
    u = uca("stopped_too_soon", duration=d)
    assert "(before TBD)" in render_uca(u, N)
    assert "(before TBD)" in render_uca(uca("stopped_too_soon"), N)


def test_applied_too_long_with_a_bound():
    u = uca("applied_too_long", **defaults_for("applied_too_long"))
    assert render_uca(u, N) == (
        "Ledger Assistant continues providing pay invoice too long (after 2 hours) "
        "when Maria has not approved"
    )
    assert render_constraint(u, N) == (
        "Ledger Assistant must stop providing pay invoice by 2 hours "
        "when Maria has not approved"
    )


def test_applied_too_long_with_an_unresolved_bound_says_tbd():
    d = duration("continued_after", "2 hours", "unresolved", reference=None)
    u = uca("applied_too_long", duration=d)
    assert "too long (after TBD) when" in render_uca(u, N)
    assert "must stop providing pay invoice by TBD when" in render_constraint(u, N)


def test_applied_too_long_with_a_reference():
    d = duration("continued_after")
    u = uca("applied_too_long", duration=d)
    assert "too long (after the invoice due date) when" in render_uca(u, DUE)
    assert "stop providing pay invoice by the invoice due date when" in (
        render_constraint(u, DUE)
    )


@pytest.mark.parametrize("uca_type", get_args(UcaType))
def test_an_empty_context_drops_the_when_clause(uca_type):
    bare = Names(controller="Ledger Assistant", action="pay invoice", context="")
    bare = bare.model_copy(update={"other_action": "the invoice due date"})
    u = uca(uca_type, **defaults_for(uca_type))
    for text in (render_uca(u, bare), render_constraint(u, bare)):
        assert text.startswith("Ledger Assistant ")
        assert "when" not in text
        assert text == text.strip()


@pytest.mark.parametrize("uca_type", get_args(UcaType))
def test_a_type_renders_the_same_text_every_time(uca_type):
    first = uca(uca_type, **defaults_for(uca_type))
    second = uca(uca_type, **defaults_for(uca_type))
    assert render_uca(first, DUE) == render_uca(second, DUE)
    assert render_constraint(first, DUE) == render_constraint(second, DUE)


def test_names_hold_no_other_action_and_no_parameter_by_default():
    assert N.other_action is None and N.param is None
    with pytest.raises(ValidationError):
        N.controller = "someone else"


def test_context_joins_variables_with_and_and_values_with_or():
    c = cube({"X-1": ["yes"], "X-2": ["a", "b"]})
    assert render_context(c, (("X-1", "Known"), ("X-2", "Amount"))) == (
        "Known is yes and Amount is a or b"
    )


def test_context_with_one_variable_and_one_value():
    c = cube({"X-3": ["no"]})
    assert render_context(c, (("X-3", "Maria has approved"),)) == (
        "Maria has approved is no"
    )


def test_context_lists_values_in_sorted_order():
    c = cube({"X-1": ["c", "a", "b"]})
    assert render_context(c, (("X-1", "Amount"),)) == "Amount is a or b or c"


def test_context_follows_the_order_of_the_cube():
    c = cube({"X-2": ["a"], "X-1": ["b"]})
    labels = (("X-2", "Second"), ("X-1", "First"))
    assert render_context(c, labels) == "First is b and Second is a"


def test_context_names_a_variable_without_a_label_by_its_id():
    c = cube({"X-1": ["yes"], "X-9": ["no"]})
    assert render_context(c, (("X-1", "Known"),)) == "Known is yes and X-9 is no"


def test_context_ignores_labels_of_variables_the_cube_does_not_list():
    c = cube({"X-1": ["yes"]})
    labels = (("X-1", "Known"), ("X-2", "Amount"))
    assert render_context(c, labels) == "Known is yes"


def test_an_empty_cube_renders_an_empty_context():
    assert render_context((), (("X-1", "Known"),)) == ""


def test_an_after_relation_does_not_repeat_after_in_the_statement():
    """A recorded run, UCA-7: "too late (after TBD after <event>)"."""
    open_bound = uca("too_late", timing=timing(relation="after"))
    assert render_uca(open_bound, DUE) == (
        "Ledger Assistant provides pay invoice too late "
        "(after the invoice due date) when Maria has not approved"
    )
    stated = uca(
        "too_late", timing=timing(relation="after", bound="1 day", status="specified")
    )
    assert "(1 day after the invoice due date)" in render_uca(stated, DUE)


def test_a_within_relation_with_an_open_bound_reads_as_after():
    u = uca("too_late", timing=timing(relation="within"))
    assert "(after the invoice due date)" in render_uca(u, DUE)
