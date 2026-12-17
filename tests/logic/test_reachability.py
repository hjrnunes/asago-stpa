"""Reachability of the states of a session from the transitions of its actions."""

import pytest

from asago_stpa.invariants import InvariantError
from asago_stpa.logic import fsm
from asago_stpa.logic.fsm import (
    ReachabilityResult,
    explore_states,
    reachable_without,
    tracked_starts,
    uca_reachability,
    witness_for,
)
from asago_stpa.model.base import CubeEntry, cube
from asago_stpa.model.inputs import AnalysisInput, SourceDocument
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import (
    ActionTransition,
    ControlAction,
    VarDynamics,
    VarEffect,
)
from asago_stpa.model.ucas import UCA
from asago_stpa.pipeline.stages.s4_facts import table_constraints

INPUT = AnalysisInput(
    use_case=SourceDocument(id="doc-use-case", kind="use_case", text="x"),
    risks=(),
    supporting_sources=(),
)


def dyn(n, variable, origin, initial=()):
    return VarDynamics(
        id=f"VD-{n}",
        variable=variable,
        origin=origin,
        initial_values=tuple(initial),
        basis="inference",
    )


def transition(n, action, requires=None, produces=None):
    return ActionTransition(
        id=f"AT-{n}",
        action=action,
        requires_state=cube(requires or {}),
        produces=tuple(
            VarEffect(variable=v, values=frozenset(vals))
            for v, vals in sorted((produces or {}).items())
        ),
        basis="inference",
    )


def uca(**context) -> UCA:
    return UCA.model_construct(
        id="UCA-1",
        action="CA-3",
        context=tuple(
            CubeEntry(var=v, values=frozenset(vals))
            for v, vals in sorted(context.items())
        ),
    )


def world(*records) -> Snapshot:
    dynamics = tuple(r for r in records if isinstance(r, VarDynamics))
    moves = tuple(r for r in records if isinstance(r, ActionTransition))
    return Snapshot(input=INPUT, variable_dynamics=dynamics, action_transitions=moves)


# propose (CA-1) makes a proposal, commit (CA-2) needs one.
PROPOSAL = (
    dyn(1, "X-1", "action_effect", ("absent",)),
    dyn(2, "X-2", "action_effect", ("unidentified",)),
    transition(
        1, "CA-1", requires={"X-2": ("identified",)}, produces={"X-1": ("created",)}
    ),
    transition(2, "CA-2", produces={"X-2": ("identified",)}),
    transition(
        3, "CA-3", requires={"X-1": ("created",)}, produces={"X-1": ("committed",)}
    ),
)


def test_the_witness_is_the_shortest_run_from_the_start():
    reach = explore_states(world(*PROPOSAL))
    assert reach.witnesses[(("X-1", "absent"), ("X-2", "unidentified"))] == ()
    assert reach.witnesses[(("X-1", "committed"), ("X-2", "identified"))] == (
        "CA-2",
        "CA-1",
        "CA-3",
    )
    assert len(reach.reachable_states) == 4


def test_a_uca_whose_state_is_reached_gets_the_shortest_witness():
    snap = world(*PROPOSAL)
    reach = explore_states(snap)
    target = uca(**{"X-1": ("created",)})
    assert uca_reachability(snap, target, reach) == "runtime_testable"
    assert witness_for(snap, target, reach) == ("CA-2", "CA-1")
    assert witness_for(snap, uca(**{"X-1": ("absent",)}), reach) == ()


def test_a_state_no_run_reaches_is_unreachable():
    snap = world(*PROPOSAL)
    reach = explore_states(snap)
    never = uca(**{"X-1": ("created",), "X-2": ("unidentified",)})
    assert uca_reachability(snap, never, reach) == "fsm_unreachable"
    assert witness_for(snap, never, reach) == ()


def test_the_unreachable_pairs_become_constraints():
    reach = explore_states(world(*PROPOSAL))
    pairs = {
        (
            c.forbids[0].var,
            tuple(c.forbids[0].values),
            tuple(sorted(c.forbids[1].values)),
        )
        for c in reach.inferred_constraints
    }
    assert ("X-1", ("created",), ("unidentified",)) in pairs
    assert ("X-1", ("committed",), ("unidentified",)) in pairs
    assert all(len(c.forbids) == 2 for c in reach.inferred_constraints)


def test_a_produced_value_list_is_followed_in_every_choice():
    snap = world(
        dyn(1, "X-1", "action_effect", ("none",)),
        transition(1, "CA-1", produces={"X-1": ("a", "b")}),
    )
    reach = explore_states(snap)
    assert set(reach.reachable_states) == {
        (("X-1", "none"),),
        (("X-1", "a"),),
        (("X-1", "b"),),
    }
    assert reach.witnesses[(("X-1", "b"),)] == ("CA-1",)


def test_a_setting_that_never_holds_at_the_start_is_deployment_only():
    snap = world(
        dyn(1, "X-7", "deployment_config", ("enabled",)),
        dyn(2, "X-10", "deployment_config", ("matches",)),
    )
    reach = ReachabilityResult()
    assert (
        uca_reachability(snap, uca(**{"X-7": ("disabled",)}), reach)
        == "deployment_only"
    )
    assert (
        uca_reachability(snap, uca(**{"X-10": ("mismatches",)}), reach)
        == "deployment_only"
    )
    assert (
        uca_reachability(snap, uca(**{"X-7": ("enabled",)}), reach)
        == "runtime_testable"
    )
    assert (
        uca_reachability(snap, uca(**{"X-7": ("enabled", "disabled")}), reach)
        == "runtime_testable"
    )


def test_a_deployment_setting_with_no_stated_start_stays_testable():
    snap = world(dyn(1, "X-7", "deployment_config"))
    assert (
        uca_reachability(snap, uca(**{"X-7": ("disabled",)}), ReachabilityResult())
        == "runtime_testable"
    )


def test_nothing_tracked_fails_open():
    snap = world(dyn(1, "X-1", "action_effect"), dyn(2, "X-2", "user_turn", ("a",)))
    reach = explore_states(snap)
    assert reach == ReachabilityResult() and reach.reachable_states == ()
    assert tracked_starts(snap) == {}
    assert uca_reachability(snap, uca(**{"X-1": ("x",)}), reach) == "runtime_testable"
    assert witness_for(snap, uca(**{"X-1": ("x",)}), reach) == ()
    assert reachable_without(snap, "CA-1", "CA-2", reach)


def test_more_states_than_the_cap_fails_open():
    snap = world(*PROPOSAL)
    assert explore_states(snap, max_states=3) == ReachabilityResult()
    assert explore_states(snap, max_states=4).reachable_states
    wide = world(
        dyn(1, "X-1", "action_effect", ("a", "b", "c")),
        dyn(2, "X-2", "action_effect", ("a", "b", "c")),
    )
    assert explore_states(wide, max_states=8) == ReachabilityResult()


def test_a_context_that_names_no_tracked_variable_is_testable():
    snap = world(*PROPOSAL)
    reach = explore_states(snap)
    assert uca_reachability(snap, uca(**{"X-9": ("a",)}), reach) == "runtime_testable"


def test_an_action_is_reachable_without_a_prior_action_only_by_another_route():
    snap = world(*PROPOSAL)
    reach = explore_states(snap)
    assert not reachable_without(snap, "CA-3", "CA-1", reach)
    assert not reachable_without(snap, "CA-1", "CA-2", reach)
    assert reachable_without(snap, "CA-2", "CA-1", reach)
    both = world(
        *PROPOSAL,
        transition(4, "CA-4", produces={"X-1": ("created",)}),
    )
    assert reachable_without(both, "CA-3", "CA-1", explore_states(both))


def test_the_search_that_never_settles_is_an_error(monkeypatch):
    snap = world(*PROPOSAL)
    monkeypatch.setattr(
        fsm, "_grow", lambda layer, seen, transitions: [(("X-1", "z"),)]
    )
    with pytest.raises(InvariantError):
        explore_states(snap)


ACTION = ControlAction.model_construct(id="CA-3", issuers=())


def test_the_table_loses_the_rows_no_run_reaches():
    columns = (
        ("X-1", ("created", "committed")),
        ("X-2", ("unidentified", "identified")),
    )
    snap = world(*PROPOSAL)
    found = table_constraints(snap, ACTION, columns)
    assert found == explore_states(snap).inferred_constraints and found


def test_the_table_keeps_its_own_constraints_when_the_reached_ones_would_empty_it():
    columns = (("X-1", ("created",)), ("X-2", ("unidentified",)))
    assert table_constraints(world(*PROPOSAL), ACTION, columns) == ()


def test_a_snapshot_with_no_dynamics_adds_no_constraints():
    columns = (("X-1", ("created", "committed")), ("X-2", ("unidentified",)))
    assert table_constraints(world(), ACTION, columns) == ()
