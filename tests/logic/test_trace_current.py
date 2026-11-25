"""Tests for the trace over the unsafe control actions that stand.

The unsafe control actions of a table that a newer table of the action replaced
are history: the trace from a vulnerability to a requirement runs through the
ones that stand, and a requirement touches the conflicts that stand.
"""

from logic_helpers import conflict_citing, conflict_run, plain_table, region

from asago_stpa.logic.trace import risk_branches, trace_requirements
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced


def _judged(snap: Snapshot) -> Snapshot:
    """`UCA-1` of the complete payments snapshot rests on `RJ-1`, a judgement of
    the table `CT-1` of its action `CA-1`."""
    held = region("hazardous", {"X-3": ["no"]}, ("V-1",), rid="RJ-1")
    rests = get(snap, "UCA-1").model_copy(
        update={"rev": 1, "from_judgements": ("RJ-1",)}
    )
    return with_replaced(with_added(snap, plain_table("CT-1"), held), rests)


def _replaced(snap: Snapshot) -> Snapshot:
    """The table `CT-2` of `CA-1` comes after `CT-1`."""
    return with_added(snap, plain_table("CT-2"))


def _paths(snap: Snapshot, record: str) -> list[tuple[str, ...]]:
    return [b.path for b in risk_branches(snap) if record in b.path]


def test_a_branch_runs_through_an_unsafe_control_action_that_stands(complete_snapshot):
    assert _paths(_judged(complete_snapshot), "UCA-1")


def test_no_branch_runs_through_an_unsafe_control_action_of_the_table_before(
    complete_snapshot,
):
    snap = _replaced(_judged(complete_snapshot))
    assert _paths(snap, "UCA-1") == []
    assert _paths(snap, "REQ-1") == []


def test_a_requirement_touches_a_conflict_that_stands(complete_snapshot):
    snap = _judged(complete_snapshot)
    run = conflict_run("DR-1", "RJ-1", "CT-1")
    conflict = conflict_citing("CTC-1", ("deterministic", "DR-1"))
    held = with_added(snap, run, conflict)
    assert dict(trace_requirements(held))["REQ-1"] == ("CTC-1",)


def test_a_requirement_touches_no_conflict_of_the_table_before(complete_snapshot):
    snap = _judged(complete_snapshot)
    run = conflict_run("DR-1", "RJ-1", "CT-1")
    conflict = conflict_citing("CTC-1", ("deterministic", "DR-1"))
    held = _replaced(with_added(snap, run, conflict))
    assert dict(trace_requirements(held)) == {"REQ-1": (), "REQ-2": ()}


def test_a_requirement_touches_no_conflict_a_run_found_on_the_table_before(
    complete_snapshot,
):
    snap = _judged(complete_snapshot)
    current = region("hazardous", {"X-3": ["no"]}, ("V-1",), rid="RJ-2").model_copy(
        update={"table": "CT-2"}
    )
    rests = get(snap, "UCA-1").model_copy(
        update={"rev": 2, "from_judgements": ("RJ-2",)}
    )
    held = with_replaced(with_added(snap, plain_table("CT-2"), current), rests)
    older = conflict_run("DR-1", "RJ-1", "CT-1")
    newer = conflict_run("DR-2", "RJ-2", "CT-2")
    both = with_added(
        held,
        older,
        newer,
        conflict_citing("CTC-1", ("deterministic", "DR-1")),
        conflict_citing("CTC-2", ("deterministic", "DR-2")),
    )
    assert dict(trace_requirements(both))["REQ-1"] == ("CTC-2",)
