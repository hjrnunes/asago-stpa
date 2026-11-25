"""Tests for the latest context table of an action standing as its current table.

A new selection and a new table do not edit the ones before them: the older
records stay in the snapshot as history. What the method derives from them, the
findings about them and the questions about the unsafe control actions they gave
must not outlive them. The end-to-end tests make the selection and the notes
through the engine (`answered`, `checked`), never by hand.
"""

import pytest
from answer_helpers import answered
from method_helpers import consequence_of
from rerun_helpers import checked, due, open_findings, statuses

from asago_stpa.method.registry import by_name
from asago_stpa.model.snapshot import get, with_added

SELECT = "select_context_variables"
TABLE = "build_context_table"
DERIVE = "derive_ucas"
UNASSESSED = "check_unassessed_cells"
RENDER = "render_ucas_and_constraints"
CHECK_KNOWLEDGE = "check_context_knowledge"
ASSESS = "assess_context_knowledge"
EXPLAIN = "explain_uncited_vulnerabilities"
SEED = "seed_scenarios"
ASSEMBLE = "assemble_scenarios"
DERIVE_REQUIREMENTS = "derive_requirements_for_ucas"
TRACE = "trace_requirements"

DOMAIN_UNKNOWN = "uca.domain_unknown"
UNASSESSED_CELLS = "uca.unassessed_cells"

# The actions that ask one question for each unsafe control action, or for each
# variable of one.
PER_UCA = (
    RENDER,
    CHECK_KNOWLEDGE,
    ASSESS,
    SEED,
    ASSEMBLE,
    DERIVE_REQUIREMENTS,
)


def _first_table(snap):
    """`snap` after the checks of the table `CT-1` and the derivation of the unsafe
    control action `UCA-1` from `RJ-1` ran."""
    return checked(checked(snap, DERIVE), UNASSESSED)


def _reselected(snap):
    """`snap` after the engine applied a second selection of `CA-1`, with the
    variables of the first."""
    return answered(snap, SELECT, "CA-1", selected=["X-1", "X-2", "X-4"], new=[])


def _retabled(snap):
    """`snap` with a newer table of `CA-1`, so that `CT-1` and what was judged on it
    is history."""
    newer = get(snap, "CT-1").model_copy(update={"id": "CT-2", "rev": 0})
    return with_added(snap, newer)


def _keys(name, snap):
    return [subject.key for subject in by_name(name).enumerate(snap)]


# A new selection and the table built from it.


def test_a_new_selection_stales_the_note_on_the_table_before(
    pay_snapshot_judged_partial,
):
    snap = _first_table(pay_snapshot_judged_partial)
    (note,) = open_findings(snap, DOMAIN_UNKNOWN)
    after = _reselected(snap)
    assert statuses(after)[note.id] == "stale"


def test_the_new_table_gets_the_note_the_table_before_had(pay_snapshot_judged_partial):
    snap = _first_table(pay_snapshot_judged_partial)
    (before,) = open_findings(snap, DOMAIN_UNKNOWN)
    after = checked(_reselected(snap), TABLE)
    (held,) = open_findings(after, DOMAIN_UNKNOWN)
    assert held.id != before.id
    assert held.subjects == before.subjects


def test_the_findings_of_the_table_before_go_stale_with_the_new_table(
    pay_snapshot_judged_partial,
):
    snap = _first_table(pay_snapshot_judged_partial)
    old = {f.id for f in open_findings(snap, UNASSESSED_CELLS)}
    assert old
    after = checked(checked(_reselected(snap), TABLE), UNASSESSED)
    assert {statuses(after)[i] for i in old} == {"stale"}
    fresh = [f for f in open_findings(after, UNASSESSED_CELLS) if f.id not in old]
    assert fresh
    assert {f.subjects for f in fresh} == {("CA-1", "CT-2")}
    assert due(after, UNASSESSED) == ()


def test_the_table_before_and_what_it_gave_stay_as_history(
    pay_snapshot_judged_partial,
):
    snap = _first_table(pay_snapshot_judged_partial)
    after = checked(_reselected(snap), TABLE)
    assert [t.id for t in after.context_tables] == ["CT-1", "CT-2"]
    assert [s.id for s in after.context_selections] == ["CSN-1", "CSN-2"]
    assert [j.id for j in after.region_judgements] == ["RJ-1"]
    assert [u.id for u in after.ucas] == ["UCA-1"]


def test_the_new_table_has_no_unsafe_control_action_before_it_is_judged(
    pay_snapshot_judged_partial,
):
    snap = _first_table(pay_snapshot_judged_partial)
    assert _keys(RENDER, snap) == ["UCA-1"]
    after = checked(_reselected(snap), TABLE)
    assert _keys(RENDER, after) == []
    assert _keys(CHECK_KNOWLEDGE, after) == []


# Another action keeps its table.


def _beside(snap):
    """`snap` with a second action `CA-2`, its table `CT-2` and the hazardous
    judgement `RJ-9` of it."""
    action = get(snap, "CA-1").model_copy(update={"id": "CA-2", "label": "send"})
    table = get(snap, "CT-1").model_copy(update={"id": "CT-2", "action": "CA-2"})
    held = get(snap, "RJ-1").model_copy(
        update={"id": "RJ-9", "table": "CT-2", "action": "CA-2"}
    )
    return with_added(snap, action, table, held)


def test_a_new_table_of_one_action_leaves_the_findings_of_another_open(
    pay_snapshot_judged_partial,
):
    snap = _first_table(_beside(pay_snapshot_judged_partial))
    other = {f.id for f in open_findings(snap, UNASSESSED_CELLS, ("CA-2", "CT-2"))}
    assert other
    after = checked(checked(_reselected(snap), TABLE), UNASSESSED)
    assert {statuses(after)[i] for i in other} == {"open"}
    assert [t.id for t in after.context_tables] == ["CT-1", "CT-2", "CT-3"]
    assert due(after, UNASSESSED) == ()


def test_a_new_table_of_one_action_leaves_the_ucas_of_another_standing(
    pay_snapshot_judged_partial,
):
    snap = _first_table(_beside(pay_snapshot_judged_partial))
    assert _keys(RENDER, snap) == ["UCA-1", "UCA-2"]
    after = checked(_reselected(snap), TABLE)
    assert _keys(RENDER, after) == ["UCA-2"]
    assert get(after, "UCA-2").action == "CA-2"


# What reads the unsafe control actions of the table before.


@pytest.mark.parametrize("name", PER_UCA)
def test_no_action_asks_about_an_unsafe_control_action_of_the_table_before(
    pay_snapshot_requirements, name
):
    assert _keys(name, pay_snapshot_requirements)
    assert _keys(name, _retabled(pay_snapshot_requirements)) == []


def test_each_vulnerability_is_uncited_once_no_current_uca_cites_it(
    pay_snapshot_requirements,
):
    snap = pay_snapshot_requirements
    assert _keys(EXPLAIN, snap) == []
    every = [v.id for v in snap.vulnerabilities]
    assert every
    assert _keys(EXPLAIN, _retabled(snap)) == every


def test_the_trace_reads_no_unsafe_control_action_of_the_table_before(
    pay_snapshot_requirements,
):
    snap = pay_snapshot_requirements
    (held,) = by_name(TRACE).enumerate(snap)
    (kept,) = by_name(TRACE).enumerate(_retabled(snap))
    assert {"UCA-1", "UCA-2"} <= {record for record, _ in held.deps.records}
    assert {"UCA-1", "UCA-2"}.isdisjoint(record for record, _ in kept.deps.records)


def test_an_explanation_cannot_name_an_unsafe_control_action_of_the_table_before(
    pay_snapshot_uncited,
):
    payload = {
        "kind": "answer",
        "disposition": "reached_elsewhere",
        "ucas": ["UCA-1"],
        "reason": "Another action covers it.",
    }
    consequence_of(by_name(EXPLAIN), pay_snapshot_uncited, payload)
    snap = _retabled(pay_snapshot_uncited)
    with pytest.raises(ValueError, match="UCA-1 is not an unsafe control action"):
        consequence_of(by_name(EXPLAIN), snap, payload)
