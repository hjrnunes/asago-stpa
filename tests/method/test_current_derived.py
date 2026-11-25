"""Property test: what stands names the current table of its action.

The engine derives the unsafe control actions, the cells and the conflicts of a
table from the judgements on it. When a newer table of the action holds
judgements too, only what rests on the newer table stands.
"""

from rerun_helpers import checked

from asago_stpa.logic.current import current_conflicts, current_ucas
from asago_stpa.model.snapshot import Snapshot, get, with_added

DERIVE = "derive_ucas"
CELLS = "expand_judgements_to_cells"
CONFLICTS = "check_control_conflicts"


def _derived(snap: Snapshot) -> Snapshot:
    """`snap` after the engine derived the unsafe control actions, the cells and the
    conflicts of the judgements of the table of `CA-1`."""
    return checked(checked(checked(snap, DERIVE), CELLS), CONFLICTS)


def _judged_again(snap: Snapshot) -> Snapshot:
    """`snap` with the table `CT-2` after `CT-1`, judged as `CT-1` was."""
    newer = get(snap, "CT-1").model_copy(update={"id": "CT-2", "rev": 0})
    copies = tuple(
        get(snap, old).model_copy(update={"id": new, "table": "CT-2", "rev": 0})
        for old, new in (("RJ-1", "RJ-3"), ("RJ-2", "RJ-4"), ("FJ-1", "FJ-2"))
    )
    return with_added(snap, newer, *copies)


def _tables_of(snap: Snapshot, judgements) -> set[str]:
    return {get(snap, j).table for j in judgements}


def test_everything_derived_from_the_only_table_stands(pay_snapshot_judged):
    snap = _derived(pay_snapshot_judged)
    assert snap.ucas
    assert snap.control_conflicts
    assert current_ucas(snap) == snap.ucas
    assert current_conflicts(snap) == snap.control_conflicts


def test_nothing_derived_from_the_table_before_stands_once_a_newer_table_exists(
    pay_snapshot_judged,
):
    snap = _derived(pay_snapshot_judged)
    newer = _judged_again(snap)
    assert current_ucas(newer) == ()
    assert current_conflicts(newer) == ()


def test_only_what_rests_on_the_current_table_stands(pay_snapshot_judged):
    first = _derived(pay_snapshot_judged)
    snap = _derived(_judged_again(first))
    old_ucas = {u.id for u in first.ucas}
    old_conflicts = {c.id for c in first.control_conflicts}
    old_cells = {c.id for c in first.cell_assessments}
    new_ucas = [u for u in snap.ucas if u.id not in old_ucas]
    assert new_ucas
    assert current_ucas(snap) == tuple(new_ucas)
    assert _tables_of(snap, (j for u in new_ucas for j in u.from_judgements)) == {
        "CT-2"
    }
    new_conflicts = tuple(
        c for c in snap.control_conflicts if c.id not in old_conflicts
    )
    assert new_conflicts
    assert current_conflicts(snap) == new_conflicts
    cells = [c for c in snap.cell_assessments if c.id not in old_cells]
    assert cells
    assert {c.table for c in cells} == {"CT-2"}
