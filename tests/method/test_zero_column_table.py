"""A table with no columns still takes a region that fixes no variable.

Live run 29: the variables of CT-21 and CT-22 had no stated domain, so the table
of CT-21 held no column and one empty row. A region with context [] covers that
row, so the judge may answer for the action in general.
"""

import pytest
from method_helpers import consequence_of, settle, settle_deterministic_for_tests

from asago_stpa.method.registry import by_name
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.structure import ContextSelection


@pytest.fixture
def pay_snapshot_no_columns(pay_snapshot_controllers: Snapshot) -> Snapshot:
    """`CA-1` selects only `X-4`, which no source gives a domain: `CT-1` has no
    column and one empty row."""
    chosen = ContextSelection(id="CSN-1", action="CA-1", variables=("X-4",))
    snap = with_added(pay_snapshot_controllers, chosen)
    return settle_deterministic_for_tests(snap, ["build_context_table"])


def judged(snap: Snapshot, name: str, reply: dict) -> Snapshot:
    delta = consequence_of(by_name(name), snap, reply)
    return settle(snap, delta)[0]


PROVIDING = {
    "kind": "answer",
    "regions": [
        {
            "verdict": "hazardous",
            "context": [],
            "vulnerabilities": ["V-1"],
            "scope_assumptions": [],
            "rationale": "Paying is hazardous whatever the context is.",
        }
    ],
}
NEED = {
    "kind": "answer",
    "regions": [
        {
            "verdict": "needed",
            "context": [],
            "functions": ["F-1"],
            "rationale": "The function needs the action in every context.",
        }
    ],
}


def test_the_table_has_no_column_and_one_empty_row(pay_snapshot_no_columns):
    table = get(pay_snapshot_no_columns, "CT-1")
    assert (table.columns, table.rows, table.omitted) == ((), ((),), ("X-4",))


def test_an_empty_context_is_accepted_for_every_region_judgement(
    pay_snapshot_no_columns,
):
    after = judged(pay_snapshot_no_columns, "judge_providing", PROVIDING)
    (found,) = after.region_judgements
    assert (found.table, found.cube, found.verdict) == ("CT-1", (), "hazardous")
    after = judged(after, "judge_function_need", NEED)
    (need,) = after.function_judgements
    assert (need.table, need.cube, need.functions) == ("CT-1", (), ("F-1",))


def test_a_region_of_no_context_gives_an_unsafe_control_action(
    pay_snapshot_no_columns,
):
    snap = judged(pay_snapshot_no_columns, "judge_providing", PROVIDING)
    snap = judged(snap, "judge_function_need", NEED)
    snap = settle_deterministic_for_tests(
        snap, ["expand_judgements_to_cells", "derive_ucas"]
    )
    cells = {c.vulnerability: c.verdict for c in snap.cell_assessments}
    assert cells == {"V-1": "hazardous", "V-5": "unassessed"}
    (uca,) = snap.ucas
    assert (uca.action, uca.type, uca.vulnerabilities) == ("CA-1", "provided", ("V-1",))
    assert uca.qualified_by == ("X-4",)
