"""Tests for what stands in a snapshot when a context table replaces another.

The records are written by hand: a table of each action, the judgements on them,
the unsafe control actions the judgements gave and the runs that read them. The
older table of an action and what rests on it are history.
"""

import pytest
from logic_helpers import (
    conflict_citing,
    conflict_run,
    needs,
    plain_table,
    region,
    snap_with,
    uca,
)

from asago_stpa.logic.current import (
    current_conflicts,
    current_function_judgements,
    current_region_judgements,
    current_table,
    current_ucas,
    judgements_on,
    latest,
    needs_on,
    resting_on,
)
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.ucas import RegionJudgement


def _on(judgement: RegionJudgement, table: str) -> RegionJudgement:
    """The judgement as one of `table`."""
    return judgement.model_copy(update={"table": table})


def _ids(records) -> list[str]:
    return [record.id for record in records]


def _judged(payments_input) -> Snapshot:
    """`CA-1` has the tables `CT-1` and `CT-3`, and `CA-2` the table `CT-2`. Each
    table has a region judgement and a function judgement."""
    tables = (plain_table("CT-1"), plain_table("CT-2", "CA-2"), plain_table("CT-3"))
    regions = (
        _on(region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-1"), "CT-1"),
        _on(region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-2"), "CT-2"),
        _on(region("excluded", {"X-1": ["yes"]}, ("V-1",), rid="RJ-3"), "CT-3"),
    )
    functions = tuple(
        needs({"X-1": ["no"]}, fid=f"FJ-{n}").model_copy(update={"table": table})
        for n, table in enumerate(("CT-1", "CT-2", "CT-3"), 1)
    )
    return snap_with(payments_input, *tables, *regions, *functions)


# The latest record of an action.


def test_the_latest_record_of_an_action_is_the_last_one_held():
    tables = (plain_table("CT-5"), plain_table("CT-1", "CA-2"), plain_table("CT-3"))
    assert latest(tables, "CA-1").id == "CT-3"
    assert latest(tables, "CA-2").id == "CT-1"
    assert latest(tables, "CA-9") is None


def test_the_current_table_of_an_action_is_its_latest(payments_input):
    snap = _judged(payments_input)
    assert current_table(snap, "CA-1").id == "CT-3"
    assert current_table(snap, "CA-2").id == "CT-2"
    assert current_table(snap, "CA-9") is None


# The judgements that stand.


def test_a_judgement_stands_when_its_table_is_the_latest_of_its_action(payments_input):
    snap = _judged(payments_input)
    assert _ids(current_region_judgements(snap)) == ["RJ-2", "RJ-3"]
    assert _ids(current_function_judgements(snap)) == ["FJ-2", "FJ-3"]


def test_the_judgements_of_a_table_that_stands_are_those_that_name_it(payments_input):
    snap = _judged(payments_input)
    assert _ids(judgements_on(snap, snap.context_tables[2])) == ["RJ-3"]
    assert _ids(needs_on(snap, snap.context_tables[2])) == ["FJ-3"]
    assert _ids(judgements_on(snap, snap.context_tables[1])) == ["RJ-2"]


def test_a_table_before_has_no_judgement_that_stands(payments_input):
    snap = _judged(payments_input)
    assert judgements_on(snap, snap.context_tables[0]) == ()
    assert needs_on(snap, snap.context_tables[0]) == ()


def test_a_judgement_of_a_table_the_snapshot_lacks_stands(payments_input):
    held = _on(region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-9"), "CT-9")
    snap = snap_with(payments_input, plain_table("CT-1"), held)
    assert _ids(current_region_judgements(snap)) == ["RJ-9"]


# The unsafe control actions and conflicts that stand.


def test_an_unsafe_control_action_stands_when_the_judgements_it_cites_stand(
    payments_input,
):
    snap = _judged(payments_input)
    snap = snap.model_copy(
        update={
            "ucas": (
                uca("provided", id="UCA-1", from_judgements=("RJ-1",)),
                uca("provided", id="UCA-2", from_judgements=("RJ-3",)),
                uca("provided", id="UCA-3", from_judgements=("RJ-2",)),
            )
        }
    )
    assert _ids(current_ucas(snap)) == ["UCA-2", "UCA-3"]


def test_an_unsafe_control_action_that_cites_a_judgement_before_does_not_stand(
    payments_input,
):
    snap = _judged(payments_input)
    mixed = uca("provided", id="UCA-1", from_judgements=("RJ-3", "RJ-1"))
    held = snap.model_copy(update={"ucas": (mixed,)})
    assert current_ucas(held) == ()


def test_an_unsafe_control_action_that_cites_no_judgement_stands(payments_input):
    snap = _judged(payments_input)
    free = uca("provided", id="UCA-1", from_judgements=())
    named = uca("provided", id="UCA-2", from_judgements=("RJ-9",))
    held = snap.model_copy(update={"ucas": (free, named)})
    assert _ids(current_ucas(held)) == ["UCA-1", "UCA-2"]


def _with_conflicts(snap: Snapshot) -> Snapshot:
    """`snap` with seven conflicts, each by the run it cites. `DR-1` read what
    stands, `DR-2` a judgement before, `DR-3` the table before and `DR-4` two
    judgements, one of them from before. `CTC-4` cites no run, `CTC-5` a run
    the snapshot lacks and `CTC-7` cites a record that bears the id of `DR-2`
    without being a run."""
    runs = (
        conflict_run("DR-1", "RJ-3", "CT-3", "V-1"),
        conflict_run("DR-2", "RJ-1", "V-1"),
        conflict_run("DR-3", "CT-1", "V-1"),
        conflict_run("DR-4", "RJ-3", "RJ-1"),
    )
    held = (
        conflict_citing("CTC-1", ("deterministic", "DR-1")),
        conflict_citing("CTC-2", ("deterministic", "DR-2")),
        conflict_citing("CTC-3", ("deterministic", "DR-3")),
        conflict_citing("CTC-4", ("record", "RJ-1")),
        conflict_citing("CTC-5", ("deterministic", "DR-9")),
        conflict_citing("CTC-6", ("deterministic", "DR-4")),
        conflict_citing("CTC-7", ("record", "DR-2")),
    )
    return snap.model_copy(
        update={"deterministic_runs": runs, "control_conflicts": held}
    )


def test_a_conflict_stands_when_its_run_read_what_stands(payments_input):
    snap = _with_conflicts(_judged(payments_input))
    assert "CTC-1" in _ids(current_conflicts(snap))


def test_a_conflict_whose_run_read_a_judgement_or_table_before_does_not_stand(
    payments_input,
):
    snap = _with_conflicts(_judged(payments_input))
    assert {"CTC-2", "CTC-3", "CTC-6"}.isdisjoint(_ids(current_conflicts(snap)))


def test_a_conflict_that_cites_no_run_the_snapshot_holds_stands(payments_input):
    snap = _with_conflicts(_judged(payments_input))
    assert _ids(current_conflicts(snap)) == ["CTC-1", "CTC-4", "CTC-5", "CTC-7"]


# The unsafe control actions that rest on what is replaced.


def _resting(snap: Snapshot) -> Snapshot:
    """`snap` with one unsafe control action on each judgement, one on the two of
    `CT-3` and `CT-1`, one that cites a function judgement and one that cites
    nothing."""
    cited = (
        ("UCA-1", ("RJ-1",)),
        ("UCA-2", ("RJ-2",)),
        ("UCA-3", ("RJ-3", "RJ-1")),
        ("UCA-4", ("FJ-2",)),
        ("UCA-5", ()),
    )
    held = tuple(uca("provided", id=n, from_judgements=j) for n, j in cited)
    return snap.model_copy(update={"ucas": held})


def test_the_ucas_resting_on_a_judgement_are_those_that_cite_it(payments_input):
    snap = _resting(_judged(payments_input))
    assert resting_on(snap, ["RJ-1"]) == {"UCA-1", "UCA-3"}
    assert resting_on(snap, ["RJ-3"]) == {"UCA-3"}
    assert resting_on(snap, ["FJ-2"]) == {"UCA-4"}
    assert resting_on(snap, ["RJ-1", "RJ-2"]) == {"UCA-1", "UCA-2", "UCA-3"}


def test_the_ucas_resting_on_a_table_are_those_that_cite_a_judgement_on_it(
    payments_input,
):
    snap = _resting(_judged(payments_input))
    assert resting_on(snap, ["CT-1"]) == {"UCA-1", "UCA-3"}
    assert resting_on(snap, ["CT-2"]) == {"UCA-2", "UCA-4"}
    assert resting_on(snap, ["CT-3"]) == {"UCA-3"}
    assert resting_on(snap, ["CT-1", "CT-2"]) == {"UCA-1", "UCA-2", "UCA-3", "UCA-4"}


def test_no_uca_rests_on_what_no_judgement_names(payments_input):
    snap = _resting(_judged(payments_input))
    assert resting_on(snap, []) == frozenset()
    assert resting_on(snap, ["CT-9", "RJ-9", "UCA-5"]) == frozenset()
    assert resting_on(snap, ["X-1"]) == frozenset()


# The conflicts of the newest run stand.


def _ran(snap: Snapshot, runs, conflicts) -> Snapshot:
    """`snap` with the runs and the conflicts, each conflict citing the run named."""
    held = tuple(conflict_citing(c, ("deterministic", r)) for c, r in conflicts)
    return snap.model_copy(
        update={"deterministic_runs": runs, "control_conflicts": held}
    )


def test_only_the_conflicts_of_the_newest_run_of_an_action_stand(payments_input):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3"),
    )
    held = (("CTC-1", "DR-1"), ("CTC-2", "DR-1"), ("CTC-3", "DR-2"), ("CTC-4", "DR-2"))
    snap = _ran(_judged(payments_input), runs, held)
    assert _ids(current_conflicts(snap)) == ["CTC-3", "CTC-4"]


def test_a_newer_run_that_found_nothing_retires_the_conflicts_before(payments_input):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3"),
    )
    snap = _ran(_judged(payments_input), runs, (("CTC-1", "DR-1"),))
    assert current_conflicts(snap) == ()


def test_the_conflicts_of_a_newer_run_stand_when_the_run_before_found_none(
    payments_input,
):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3"),
    )
    snap = _ran(_judged(payments_input), runs, (("CTC-1", "DR-2"),))
    assert _ids(current_conflicts(snap)) == ["CTC-1"]


def test_a_run_of_another_action_leaves_the_conflicts_of_an_action_standing(
    payments_input,
):
    other = conflict_run("DR-2", "CT-2", "RJ-2").model_copy(update={"subject": "CA-2"})
    runs = (conflict_run("DR-1", "CT-3", "RJ-3"), other)
    held = (("CTC-1", "DR-1"), ("CTC-2", "DR-2"))
    snap = _ran(_judged(payments_input), runs, held)
    assert _ids(current_conflicts(snap)) == ["CTC-1", "CTC-2"]


@pytest.mark.parametrize(
    "later",
    [
        {"action": "derive_ucas"},
        {"scope": "another"},
        {"subject": "CA-2"},
    ],
)
def test_a_later_run_of_another_check_subject_or_scope_retires_nothing(
    payments_input, later
):
    after = conflict_run("DR-2", "CT-3", "RJ-3").model_copy(update=later)
    runs = (conflict_run("DR-1", "CT-3", "RJ-3"), after)
    snap = _ran(_judged(payments_input), runs, (("CTC-1", "DR-1"),))
    assert _ids(current_conflicts(snap)) == ["CTC-1"]


def test_a_later_run_on_the_table_before_leaves_the_conflicts_of_the_table_standing(
    payments_input,
):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-1", "RJ-1"),
    )
    held = (("CTC-1", "DR-1"), ("CTC-2", "DR-2"))
    snap = _ran(_judged(payments_input), runs, held)
    assert _ids(current_conflicts(snap)) == ["CTC-1"]


def test_a_later_run_that_read_a_judgement_before_leaves_the_run_before_newest(
    payments_input,
):
    """The later run read a judgement that does not stand, so its conflicts are
    history and the run before it is the newest that stands."""
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3", "RJ-1"),
    )
    held = (("CTC-1", "DR-1"), ("CTC-2", "DR-2"))
    snap = _ran(_judged(payments_input), runs, held)
    assert _ids(current_conflicts(snap)) == ["CTC-1"]


def test_a_conflict_stands_only_when_every_run_it_cites_is_the_newest(payments_input):
    runs = (
        conflict_run("DR-1", "CT-3", "RJ-3"),
        conflict_run("DR-2", "CT-3", "RJ-3"),
        conflict_run("DR-3", "CT-2", "RJ-2").model_copy(update={"subject": "CA-2"}),
    )
    snap = _judged(payments_input)
    held = (
        conflict_citing("CTC-1", ("deterministic", "DR-1"), ("deterministic", "DR-2")),
        conflict_citing("CTC-2", ("deterministic", "DR-2"), ("deterministic", "DR-3")),
        conflict_citing("CTC-3", ("deterministic", "DR-3"), ("deterministic", "DR-1")),
    )
    held = snap.model_copy(
        update={"deterministic_runs": runs, "control_conflicts": held}
    )
    assert _ids(current_conflicts(held)) == ["CTC-2"]
