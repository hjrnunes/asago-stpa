"""Stage 3b on the last attempt: each sound item stays and each unsound one goes
with a note, and a configuration person does not taint the variables they set."""

import json
from dataclasses import replace

import pytest
from helpers import FakeAcquirer
from s3_helpers import initial, replies, run_stages

from asago_stpa.logic.fsm import FsmFacts
from asago_stpa.model.snapshot import with_added
from asago_stpa.model.structure import (
    ActionScope,
    Belief,
    BeliefUpdate,
    ControlAction,
    ControlFlow,
    Entity,
    InformationFlow,
    InformationItem,
    Responsibility,
    ResponsibilityAllocation,
    Variable,
)
from asago_stpa.pipeline.schemas.s3 import Stage3DynamicsOutput
from asago_stpa.pipeline.validators.s3_structure import (
    DynamicsFrame,
    config_actors,
    config_tainted,
    dynamics_frame_of,
    dynamics_problems,
    filtered_dynamics,
)

DYNAMICS = "stage3_process_dynamics|E-2|"
ACTIONS = frozenset({"CA-1", "CA-2", "CA-3"})
DOMAINS = {
    "X-2": ("known supplier", "not a known supplier"),
    "X-3": ("500 or more", "under 500"),
    "X-4": ("approved", "not approved"),
}
FRAME = DynamicsFrame(
    controller="E-2",
    own_actions=frozenset({"CA-1", "CA-2"}),
    facts=FsmFacts(
        actions=ACTIONS, domains=DOMAINS, events=ACTIONS | {"II-1", "X-2", "X-3", "X-4"}
    ),
    spans=frozenset({"SP-1"}),
)
EMPTY = {
    "domain_constraints": [],
    "value_orders": [],
    "action_transitions": [],
    "variable_dynamics": [],
    "item_classifications": [],
}


def state(ref, *values):
    return {"variable_ref": ref, "values": list(values)}


def dc(*states, reason="they cannot occur together", spans=()):
    return {"forbids": list(states), "reason": reason, "spans": list(spans)}


def vo(var="X-3", values=("under 500", "500 or more"), scale="amount", spans=()):
    return {
        "variable_ref": var,
        "ordered_values": list(values),
        "scale": scale,
        "spans": list(spans),
    }


def at(action="CA-1", requires=(), produces=(), precedes=(), spans=(), **over):
    return {
        "action_ref": action,
        "requires_state": list(requires),
        "produces": list(produces),
        "precedes": list(precedes),
        "terminal": False,
        "deadline_after": [],
        "spans": list(spans),
        **over,
    }


def reply(**given):
    return Stage3DynamicsOutput.model_validate({**EMPTY, **given})


KNOWN_AND_BIG = dc(state("X-2", "known supplier"), state("X-3", "500 or more"))
EVERY_X4_UNDER_500 = dc(
    state("X-3", "under 500"), state("X-4", "approved", "not approved")
)


def filtered(**given):
    out, notes = filtered_dynamics(reply(**given), FRAME)
    return out, notes


def test_the_last_attempt_finds_no_problem_where_an_earlier_one_does():
    out = reply(domain_constraints=[EVERY_X4_UNDER_500], value_orders=[vo(scale="")])
    assert dynamics_problems(out, FRAME) != ()
    assert dynamics_problems(out, FRAME, final=True) == ()


def test_a_sound_reply_is_unchanged_and_has_no_note():
    given = reply(
        domain_constraints=[KNOWN_AND_BIG],
        value_orders=[vo()],
        action_transitions=[at(), at("CA-2", precedes=("CA-1",))],
    )
    out, notes = filtered_dynamics(given, FRAME)
    assert out == given and notes == ()


def test_a_constraint_that_leaves_a_value_impossible_is_the_only_one_dropped():
    out, notes = filtered(domain_constraints=[KNOWN_AND_BIG, EVERY_X4_UNDER_500])
    assert [c.reason for c in out.domain_constraints] == ["they cannot occur together"]
    assert out.domain_constraints[0].forbids[0].variable_ref == "X-2"
    (note,) = notes
    assert "domain constraint dropped" in note and "'under 500'" in note


def test_the_constraint_dropped_is_the_one_whose_removal_fixes_the_set():
    out, _ = filtered(domain_constraints=[EVERY_X4_UNDER_500, KNOWN_AND_BIG])
    assert [c.forbids[0].variable_ref for c in out.domain_constraints] == ["X-2"]


def test_constraints_that_forbid_everything_together_all_go_without_a_loop():
    a = dc(
        state("X-2", "known supplier", "not a known supplier"),
        state("X-3", "under 500"),
    )
    b = dc(
        state("X-2", "known supplier", "not a known supplier"),
        state("X-3", "500 or more"),
    )
    out, notes = filtered(domain_constraints=[a, b])
    assert out.domain_constraints == () and len(notes) == 2


@pytest.mark.parametrize(
    ("bad", "expected"),
    [
        (
            dc(state("X-2", "known supplier"), state("X-3", "under 500"), reason=" "),
            "reason",
        ),
        (
            dc(state("X-2", "known supplier"), state("X-2", "not a known supplier")),
            "more than once",
        ),
        (dc(state("X-2", "known supplier"), state("X-9", "a")), "X-9"),
        (
            dc(state("X-2", "known supplier"), state("X-3", "huge")),
            "outside its domain",
        ),
        (dc(state("X-2", "known supplier")), "at least two"),
    ],
    ids=["blank", "repeated", "unknown_var", "unknown_value", "one_variable"],
)
def test_a_constraint_that_is_unsound_alone_goes_and_the_others_stay(bad, expected):
    out, notes = filtered(domain_constraints=[bad, KNOWN_AND_BIG])
    assert len(out.domain_constraints) == 1
    assert expected in notes[0]


@pytest.mark.parametrize(
    ("bad", "expected"),
    [
        (vo(var="X-9"), "unknown variable"),
        (vo(values=("under 500",)), "at least two"),
        (vo(values=("under 500", "under 500")), "at least two"),
        (vo(values=("under 500", "huge")), "must be values"),
        (vo(scale=" "), "name the scale"),
    ],
    ids=["unknown_var", "one_value", "repeated_value", "unknown_value", "blank_scale"],
)
def test_an_order_that_is_unsound_goes_and_the_others_stay(bad, expected):
    other = vo(var="X-4", values=("not approved", "approved"))
    out, notes = filtered(value_orders=[bad, other])
    assert [o.variable_ref for o in out.value_orders] == ["X-4"]
    assert expected in notes[0]


def test_an_order_listed_twice_for_a_variable_keeps_the_first():
    out, notes = filtered(value_orders=[vo(), vo(values=("500 or more", "under 500"))])
    (kept,) = out.value_orders
    assert kept.ordered_values == ("under 500", "500 or more")
    assert "listed twice" in notes[0]


@pytest.mark.parametrize(
    ("bad", "expected"),
    [
        (at("CA-3"), "not an action of E-2"),
        (at("CA-9"), "CA-9"),
        (at(requires=(state("X-9", "a"),)), "X-9"),
        (at(requires=(state("X-4", "maybe"),)), "outside the domain"),
        (at(precedes=("EV-9",)), "EV-9"),
    ],
    ids=["foreign", "unknown_action", "unknown_var", "unknown_value", "unknown_event"],
)
def test_a_transition_that_is_unsound_goes_and_the_others_stay(bad, expected):
    out, notes = filtered(action_transitions=[bad, at("CA-2")])
    assert [t.action_ref for t in out.action_transitions] == ["CA-2"]
    assert expected in notes[0]


def test_the_transition_that_closes_a_loop_goes_and_the_earlier_ones_stay():
    first = at("CA-1", precedes=("CA-2",))
    second = at("CA-2", precedes=("CA-1",))
    out, notes = filtered(action_transitions=[first, second])
    assert [t.action_ref for t in out.action_transitions] == ["CA-1"]
    assert len(notes) == 1


def test_a_transition_is_judged_against_the_constraints_that_stay():
    needs = at("CA-1", requires=(state("X-3", "under 500"),))
    out, notes = filtered(
        domain_constraints=[EVERY_X4_UNDER_500], action_transitions=[needs]
    )
    assert out.domain_constraints == () and len(out.action_transitions) == 1
    assert len(notes) == 1


def test_unknown_spans_are_removed_from_each_item_that_cites_them():
    out, notes = filtered(
        domain_constraints=[
            dc(
                state("X-2", "known supplier"),
                state("X-3", "500 or more"),
                spans=("SP-1", "SP-9"),
            )
        ],
        value_orders=[vo(spans=("SP-8",))],
        action_transitions=[at(spans=("SP-7", "SP-1"))],
    )
    assert out.domain_constraints[0].spans == ("SP-1",)
    assert out.value_orders[0].spans == ()
    assert out.action_transitions[0].spans == ("SP-1",)
    assert [n.split(":")[0] for n in notes] == [
        "domain_constraints[0]",
        "value_orders[0]",
        "action_transitions[0]",
    ]
    assert "SP-9" in notes[0]


def run_with(*given):
    held = replies(initial())
    held[DYNAMICS] = [json.dumps(g) for g in given]
    acquirer = FakeAcquirer(held)
    return run_stages(acquirer).snapshot, acquirer


def test_the_reply_that_failed_in_the_run_s3gate_r2_keeps_everything_sound():
    """Three replies that each hold one constraint that leaves a value impossible
    used to be lost whole: no transition, order, dynamics or constraint."""
    sound = {
        "domain_constraints": [KNOWN_AND_BIG, EVERY_X4_UNDER_500],
        "value_orders": [vo()],
        "action_transitions": [at(), at("CA-2", produces=(state("X-4", "approved"),))],
        "variable_dynamics": [
            {
                "variable_ref": "X-4",
                "origin": "action_effect",
                "initial_values": ["not approved"],
                "spans": [],
            }
        ],
        "item_classifications": [],
    }
    snap, acquirer = run_with(sound, sound, sound)
    assert len([r for r in acquirer.requests if r.family.endswith("dynamics")]) == 3
    assert [c.forbids[0].var for c in snap.domain_constraints] == ["X-2"]
    assert len(snap.value_orders) == 1
    assert len(snap.action_transitions) == 2
    assert [v.variable for v in snap.variable_dynamics] == ["X-4"]
    (note,) = [f for f in snap.findings if f.rule == "structure.dynamics_item_dropped"]
    assert note.kind == "review" and note.subjects == ("E-2",)
    assert "'under 500'" in note.message
    assert not [f for f in snap.findings if "were not obtained" in f.message]


# Who counts as an outsider for the deployment_config guard.


def people_snapshot(admin_in_boundary=True, replied_to=False, chat=False):
    """A controller E-1, a person E-2 who configures it and the variable X-1 that
    the person sets."""
    admin_kind = Entity(
        id="E-2",
        name="admin",
        kind="human",
        in_boundary=admin_in_boundary,
        role="descriptive",
        basis="inference",
    )
    controller = Entity(
        id="E-1",
        name="bot",
        kind="llm_agent",
        in_boundary=True,
        role="descriptive",
        basis="inference",
    )
    scope = "under_test" if chat else "environment_control"
    flows = [
        ControlFlow(
            id="CF-1",
            action="CA-1",
            recipient="E-1",
            via=(),
            role="descriptive",
            basis="inference",
        ),
        ControlFlow(
            id="CF-2",
            action="CA-2",
            recipient="E-2" if replied_to else "E-1",
            via=(),
            role="descriptive",
            basis="inference",
        ),
    ]
    snap = with_added(
        initial(),
        controller,
        admin_kind,
        Responsibility(
            id="R-1",
            statement="Answer",
            traces_to=(),
            serves=(),
            role="descriptive",
            basis="inference",
        ),
        Responsibility(
            id="R-2",
            statement="Configure",
            traces_to=(),
            serves=(),
            role="descriptive",
            basis="inference",
        ),
        ResponsibilityAllocation(
            id="RA-1",
            responsibility="R-1",
            holder="E-1",
            share="sole",
            basis="inference",
        ),
        ResponsibilityAllocation(
            id="RA-2",
            responsibility="R-2",
            holder="E-2",
            share="sole",
            basis="inference",
        ),
        ControlAction(
            id="CA-1",
            issuers=("R-2",),
            label="enable tools",
            params=(),
            temporality="discrete",
            is_stop_command=False,
            role="descriptive",
            basis="inference",
        ),
        ControlAction(
            id="CA-2",
            issuers=("R-1",),
            label="answer",
            params=(),
            temporality="discrete",
            is_stop_command=False,
            role="descriptive",
            basis="inference",
        ),
        *flows,
        ActionScope(
            id="AS-1", action="CA-1", proposed=scope, scope=scope, reason="why"
        ),
        Variable(
            id="X-1",
            subject="E-1",
            name="tools enabled",
            computed_from_variables=(),
            basis="inference",
        ),
        Belief(
            id="B-1",
            holder="R-1",
            represents=("X-1",),
            category="current_states_and_modes",
            basis="inference",
        ),
        InformationItem(id="II-1", label="the setting", describes=()),
        InformationFlow(
            id="IF-1",
            item="II-1",
            source="E-2",
            sink="E-1",
            role="required",
            basis="inference",
        ),
        BeliefUpdate(id="BU-1", flow="IF-1", belief="B-1"),
    )
    return snap


def test_a_person_who_only_configures_the_controller_does_not_taint_what_they_set():
    snap = people_snapshot()
    assert config_actors(snap, "E-1") == {"E-2"}
    assert config_tainted(snap, "E-1") == frozenset()
    assert dynamics_frame_of(snap, "E-1").tainted == frozenset()


@pytest.mark.parametrize(
    "case",
    [
        {"admin_in_boundary": False},
        {"replied_to": True},
        {"chat": True},
    ],
    ids=["outside_the_boundary", "controller_answers_them", "not_environment_control"],
)
def test_any_other_person_keeps_tainting_what_they_set(case):
    snap = people_snapshot(**case)
    assert config_actors(snap, "E-1") == frozenset()
    assert config_tainted(snap, "E-1") == {"X-1"}


def test_an_item_that_an_outsider_also_carries_stays_tainted():
    snap = with_added(
        people_snapshot(),
        Entity(
            id="E-9",
            name="stranger",
            kind="human",
            in_boundary=False,
            role="descriptive",
            basis="inference",
        ),
        InformationFlow(
            id="IF-2",
            item="II-1",
            source="E-9",
            sink="E-1",
            role="required",
            basis="inference",
        ),
    )
    assert config_tainted(snap, "E-1") == {"X-1"}


def test_the_guard_accepts_deployment_config_for_a_configured_variable_only():
    entry = {
        "variable_ref": "X-4",
        "origin": "deployment_config",
        "initial_values": [],
        "spans": [],
    }
    out = reply(variable_dynamics=[entry])
    free = replace(FRAME, tainted=frozenset())
    held = replace(FRAME, tainted=frozenset({"X-4"}))
    assert dynamics_problems(out, free) == ()
    assert any("outsider" in p for p in dynamics_problems(out, held))
