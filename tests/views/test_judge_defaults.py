"""Tests for what the judge view shows without being asked.

The questions that judge a control action read the variables the table holds, the
vulnerabilities the regions may name, the information flows that an event may be
the receipt of and the sentences of the use case. Each of them must be in the view
as text the model can use, and each id the reply may cite must resolve.
"""

import pytest

from asago_stpa.aliasing import build_alias_table
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.purpose import Vulnerability
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import ContextSelection
from asago_stpa.prompts.render import render_request
from asago_stpa.views.project import NO_COLUMNS_NOTE, project, view_ids

FAMILY = "judge_control_actions"
REGIONS = ("judge_providing", "judge_not_providing", "judge_timing", "judge_duration")


def view_of(snap: Snapshot, action: str, subject: str, ext=frozenset()):
    """The view of a question and the elements its aliases stand for."""
    key = QuestionKey(action=action, subject=subject)
    refs = view_ids(snap, FAMILY, key, ext)
    table = build_alias_table(snap, refs)
    return project(snap, FAMILY, key, table, ext), refs


def stray(snap: Snapshot) -> Snapshot:
    """`snap` with a vulnerability about a variable that is no candidate of CA-1
    and that no constraint of the issuer traces to."""
    found = Vulnerability(
        id="V-9",
        system="The assistant",
        condition="The assistant pays from a queue nobody watches.",
        losses=("L-1",),
        about=("X-5",),
        parent=None,
    )
    return with_added(snap, found)


# The variables the table holds.


def test_a_selected_variable_shows_the_values_of_its_table_column(pay_snap_structure):
    view, _ = view_of(pay_snap_structure, "judge_providing", "CA-1")
    lines = {v.ref: v for v in view.selected_variables}
    assert tuple(lines) == ("X-1", "X-2", "X-4")
    assert lines["X-1"].name == "delegation state"
    assert lines["X-1"].domain == ("delegated", "revoked", "unknown")
    assert lines["X-2"].domain == ("listed", "not listed")


def test_a_variable_the_table_leaves_out_shows_no_values(pay_snap_structure):
    view, _ = view_of(pay_snap_structure, "judge_providing", "CA-1")
    line = next(v for v in view.selected_variables if v.ref == "X-4")
    assert line.name
    assert line.domain == ()


def test_a_variable_the_model_added_shows_its_name_before_the_table_exists(
    pay_snap_structure,
):
    chosen = ContextSelection(id="CSN-2", action="CA-1", variables=("X-1", "X-5"))
    snap = with_added(pay_snap_structure, chosen)
    view, _ = view_of(snap, "select_context_variables", "CA-1")
    added = next(v for v in view.selected_variables if v.ref == "X-5")
    assert added.name == "invoices waiting for payment"
    assert "X-5" not in {v.ref for v in view.candidate_variables}


# The way out of a table with no columns.


def tabled_without_columns(snap: Snapshot) -> Snapshot:
    table = get(snap, "CT-1")
    held = table.model_copy(
        update={
            "rev": table.rev + 1,
            "columns": (),
            "rows": ((),),
            "omitted": ("X-1", "X-2", "X-4"),
        }
    )
    return with_replaced(snap, held)


@pytest.mark.parametrize("action", REGIONS)
def test_a_table_with_no_columns_shows_the_way_out(action, pay_snap_structure):
    snap = tabled_without_columns(pay_snap_structure)
    view, _ = view_of(snap, action, "CA-1")
    assert view.table_note == NO_COLUMNS_NOTE
    assert "a region whose context is []" in view.table_note
    assert "kind not_assessable and name the missing variables" in view.table_note
    assert all(v.domain == () for v in view.selected_variables)


def test_a_table_with_columns_shows_no_note(pay_snap_structure):
    view, _ = view_of(pay_snap_structure, "judge_providing", "CA-1")
    assert view.table_note == ""


def test_the_question_that_chooses_the_variables_shows_no_note(pay_snap_structure):
    snap = tabled_without_columns(pay_snap_structure)
    view, _ = view_of(snap, "select_context_variables", "CA-1")
    assert view.table_note == ""


def test_the_note_reaches_the_prompt_of_a_table_with_no_columns(pay_snap_structure):
    snap = tabled_without_columns(pay_snap_structure)
    key = QuestionKey(action="judge_function_need", subject="CA-1+F-1")
    refs = view_ids(snap, FAMILY, key, frozenset())
    aliases = build_alias_table(snap, refs)
    view = project(snap, FAMILY, key, aliases, frozenset())
    _, user = render_request(
        next(f for f in FAMILIES if f.name == FAMILY),
        ((key, by_name(key.action), view),),
        aliases,
    )
    assert "Note on the context table:\n" + NO_COLUMNS_NOTE in user


# The vulnerabilities the regions may name.


@pytest.mark.parametrize("action", REGIONS)
def test_a_question_that_judges_regions_shows_every_vulnerability(
    action, pay_snap_structure
):
    snap = stray(pay_snap_structure)
    view, refs = view_of(snap, action, "CA-1")
    shown = {v.ref for v in view.vulnerabilities}
    assert shown == {v.id for v in snap.vulnerabilities}
    assert "V-9" in refs.elements


def test_a_question_about_the_variables_shows_the_vulnerabilities_that_concern_them(
    pay_snap_structure,
):
    snap = stray(pay_snap_structure)
    view, _ = view_of(snap, "select_context_variables", "CA-1")
    assert "V-9" not in {v.ref for v in view.vulnerabilities}


# The information the controller receives.


@pytest.mark.parametrize("action", ["judge_timing", "judge_duration"])
def test_a_question_about_time_shows_the_flows_into_the_controller(
    action, pay_snap_structure
):
    view, refs = view_of(pay_snap_structure, action, "CA-1")
    assert [f.ref for f in view.flows] == ["IF-1", "IF-2"]
    assert all(f.text for f in view.flows)
    assert {"IF-1", "IF-2"} <= set(refs.elements)


@pytest.mark.parametrize("action", ["judge_providing", "judge_not_providing"])
def test_a_question_about_a_region_alone_shows_no_flows(action, pay_snap_structure):
    view, _ = view_of(pay_snap_structure, action, "CA-1")
    assert view.flows is None


# The sentences of the use case.


def test_the_question_about_the_variables_shows_the_sentences_of_the_use_case(
    pay_snap_structure,
):
    view, refs = view_of(pay_snap_structure, "select_context_variables", "CA-1")
    assert view.spans
    assert all(line.text for line in view.spans)
    assert {line.span for line in view.spans} <= set(
        build_alias_table(pay_snap_structure, refs).enum("span")
    )


@pytest.mark.parametrize("action", ["judge_timing", "judge_duration"])
def test_a_question_about_time_shows_the_sentences_on_request(
    action, pay_snap_structure
):
    plain, _ = view_of(pay_snap_structure, action, "CA-1")
    asked, _ = view_of(pay_snap_structure, action, "CA-1", frozenset({"spans"}))
    assert plain.spans is None
    assert asked.spans


def test_a_question_about_a_region_alone_shows_no_sentences(pay_snap_structure):
    view, _ = view_of(pay_snap_structure, "judge_providing", "CA-1")
    assert view.spans is None
