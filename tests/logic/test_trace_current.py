"""Tests for the trace over the unsafe control actions that stand.

The unsafe control actions of a table that a newer table of the action replaced
are history: the trace from a vulnerability to a requirement runs through the
ones that stand, and a requirement touches the conflicts that stand.
"""

from history_helpers import judged, replaced, with_second_chain
from logic_helpers import conflict_citing, conflict_run, plain_table, region

from asago_stpa.logic.trace import risk_branches, trace_requirements
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced


def _paths(snap: Snapshot, record: str) -> list[tuple[str, ...]]:
    return [b.path for b in risk_branches(snap) if record in b.path]


def test_a_branch_runs_through_an_unsafe_control_action_that_stands(complete_snapshot):
    assert _paths(judged(complete_snapshot), "UCA-1")


def test_no_branch_runs_through_an_unsafe_control_action_of_the_table_before(
    complete_snapshot,
):
    snap = replaced(judged(complete_snapshot))
    assert _paths(snap, "UCA-1") == []
    assert _paths(snap, "REQ-1") == []


def test_a_requirement_touches_a_conflict_that_stands(complete_snapshot):
    snap = judged(complete_snapshot)
    run = conflict_run("DR-1", "RJ-1", "CT-1")
    conflict = conflict_citing("CTC-1", ("deterministic", "DR-1"))
    held = with_added(snap, run, conflict)
    assert dict(trace_requirements(held))["REQ-1"] == ("CTC-1",)


def test_a_requirement_touches_no_conflict_of_the_table_before(complete_snapshot):
    snap = judged(complete_snapshot)
    run = conflict_run("DR-1", "RJ-1", "CT-1")
    conflict = conflict_citing("CTC-1", ("deterministic", "DR-1"))
    held = replaced(with_added(snap, run, conflict))
    assert dict(trace_requirements(held)) == {}


def test_a_requirement_touches_no_conflict_a_run_found_on_the_table_before(
    complete_snapshot,
):
    snap = judged(complete_snapshot)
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


def _traced(snap) -> list[str]:
    return [requirement for requirement, _ in trace_requirements(snap)]


def test_every_requirement_is_traced_while_the_unsafe_control_actions_stand(
    complete_snapshot,
):
    snap = judged(with_second_chain(complete_snapshot))
    assert _traced(snap) == [f"REQ-{n}" for n in range(1, 6)]


def test_no_requirement_of_the_table_before_is_traced(complete_snapshot):
    assert _traced(replaced(judged(complete_snapshot))) == []


def test_only_the_requirements_that_cover_scenarios_that_stand_are_traced(
    complete_snapshot,
):
    snap = replaced(judged(with_second_chain(complete_snapshot)))
    assert _traced(snap) == ["REQ-3"]


def test_no_branch_runs_through_a_scenario_that_joins_a_seed_in_history(
    complete_snapshot,
):
    snap = replaced(judged(with_second_chain(complete_snapshot)))
    assert _paths(snap, "LS-5") == []
    assert _paths(snap, "REQ-4") == []


def test_no_branch_runs_through_a_requirement_that_covers_a_scenario_in_history(
    complete_snapshot,
):
    snap = replaced(judged(with_second_chain(complete_snapshot)))
    assert _paths(snap, "REQ-5") == []
    assert _paths(snap, "LS-1") == []


def test_a_branch_runs_through_the_seeds_scenarios_and_requirements_that_stand(
    complete_snapshot,
):
    snap = replaced(judged(with_second_chain(complete_snapshot)))
    paths = _paths(snap, "REQ-3")
    assert paths
    assert {path[-5:] for path in paths} == {("V-1", "UCA-2", "SD-5", "LS-4", "REQ-3")}


def test_a_branch_runs_through_every_scenario_while_the_actions_stand(
    complete_snapshot,
):
    snap = judged(with_second_chain(complete_snapshot))
    for record in ("LS-5", "REQ-4", "REQ-5", "LS-1"):
        assert _paths(snap, record), record
