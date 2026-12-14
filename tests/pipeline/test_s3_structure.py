"""Stage 3b: the dynamics of a controller's process model, over canonical ids."""

import json
from dataclasses import replace

import pytest
from helpers import FakeAcquirer
from s3_helpers import KEYS, initial, replies, run_stages

from asago_stpa.logic.fsm import FsmFacts
from asago_stpa.pipeline.prompts.s3 import dynamics_prompt, process_model_prompt
from asago_stpa.pipeline.schemas.s3 import Stage3DynamicsOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.validators.s3_structure import (
    DynamicsFrame,
    domains_of,
    dynamics_problems,
    merged,
    needs_dynamics,
)

DYNAMICS = "stage3_process_dynamics|E-2|"
ACTIONS = frozenset({"CA-1", "CA-2", "CA-3"})
EVENTS = ACTIONS | {"II-1", "X-2", "X-3", "X-4"}
DOMAINS = {
    "X-2": ("known supplier", "not a known supplier"),
    "X-3": ("500 or more", "under 500"),
    "X-4": ("approved", "not approved"),
}
FRAME = DynamicsFrame(
    controller="E-2",
    own_actions=frozenset({"CA-1", "CA-2"}),
    facts=FsmFacts(actions=ACTIONS, domains=DOMAINS, events=EVENTS),
    spans=frozenset({"SP-1"}),
)


def state(ref, *values):
    return {"variable_ref": ref, "values": list(values)}


GOOD = {
    "domain_constraints": [
        {
            "forbids": [state("X-2", "known supplier"), state("X-3", "500 or more")],
            "reason": "known suppliers only bill under 500",
            "spans": [],
        }
    ],
    "value_orders": [
        {
            "variable_ref": "X-3",
            "ordered_values": ["under 500", "500 or more"],
            "scale": "amount",
            "spans": ["SP-1"],
        }
    ],
    "action_transitions": [
        {
            "action_ref": "CA-1",
            "requires_state": [state("X-4", "approved")],
            "produces": [],
            "precedes": [],
            "terminal": True,
            "deadline_after": ["CA-2"],
            "spans": [],
        },
        {
            "action_ref": "CA-2",
            "requires_state": [],
            "produces": [state("X-4", "approved")],
            "precedes": ["CA-1"],
            "terminal": False,
            "deadline_after": [],
            "spans": [],
        },
    ],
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
EMPTY = {
    "domain_constraints": [],
    "value_orders": [],
    "action_transitions": [],
    "variable_dynamics": [],
    "item_classifications": [],
}


def output(**extra) -> Stage3DynamicsOutput:
    return Stage3DynamicsOutput.model_validate({**EMPTY, **extra})


def problems(out, frame=FRAME):
    return dynamics_problems(out, frame)


def test_a_sound_reply_has_no_problems():
    assert problems(output(**GOOD)) == ()
    assert problems(output()) == ()


def test_states_naming_a_variable_twice_merge_their_values():
    twice = {
        "forbids": [state("X-2", "known supplier"), state("X-2", "x")],
        "reason": "r",
        "spans": [],
    }
    out = output(domain_constraints=[twice])
    assert merged(out.domain_constraints[0].forbids) == {"X-2": {"known supplier", "x"}}
    assert any("listed more than once" in p for p in problems(out))


def test_a_blank_reason_is_reported():
    bad = {**GOOD["domain_constraints"][0], "reason": " "}
    assert any("reason" in p for p in problems(output(domain_constraints=[bad])))


def test_a_single_variable_constraint_is_reported():
    bad = {**GOOD["domain_constraints"][0], "forbids": [state("X-2", "known supplier")]}
    assert any("at least two" in p for p in problems(output(domain_constraints=[bad])))


def test_a_constraint_over_a_variable_that_is_not_listed_is_reported():
    bad = {
        **GOOD["domain_constraints"][0],
        "forbids": [state("X-2", "known supplier"), state("X-9", "a")],
    }
    assert any("X-9" in p for p in problems(output(domain_constraints=[bad])))


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"variable_ref": "X-9"}, "unknown variable X-9"),
        ({"ordered_values": ["under 500"]}, "at least two different"),
        ({"ordered_values": ["under 500", "under 500"]}, "at least two different"),
        ({"ordered_values": ["under 500", "huge"]}, "must be values of X-3"),
        ({"scale": "  "}, "name the scale"),
    ],
)
def test_a_bad_value_order_is_reported(change, expected):
    bad = {**GOOD["value_orders"][0], **change}
    assert any(expected in p for p in problems(output(value_orders=[bad])))


def test_a_transition_of_an_action_another_controller_issues_is_reported():
    own = frozenset({"CA-1"})
    frame = DynamicsFrame("E-2", own, FRAME.facts, FRAME.spans)
    found = problems(output(action_transitions=GOOD["action_transitions"]), frame)
    assert any("CA-2 is not an action of E-2" in p for p in found)


def test_a_transition_of_an_unknown_action_or_variable_is_reported():
    bad = {**GOOD["action_transitions"][0], "action_ref": "CA-9"}
    assert any("CA-9" in p for p in problems(output(action_transitions=[bad])))
    bad = {**GOOD["action_transitions"][0], "requires_state": [state("X-9", "a")]}
    assert any("X-9" in p for p in problems(output(action_transitions=[bad])))


def test_a_looping_order_of_transitions_is_reported():
    loop = [
        {**GOOD["action_transitions"][0], "precedes": ["CA-2"]},
        GOOD["action_transitions"][1],
    ]
    assert any("cycle" in p for p in problems(output(action_transitions=loop)))


def test_a_transition_requiring_a_forbidden_state_is_reported():
    both = {
        **GOOD["action_transitions"][0],
        "requires_state": [state("X-2", "known supplier"), state("X-3", "500 or more")],
    }
    found = problems(
        output(domain_constraints=GOOD["domain_constraints"], action_transitions=[both])
    )
    assert any("can never run" in p for p in found)


def test_a_span_that_is_not_in_the_sources_is_reported():
    bad = {**GOOD["value_orders"][0], "spans": ["SP-99"]}
    assert any("SP-99" in p for p in problems(output(value_orders=[bad])))


# The stage.


def dynamics_replies(*given: dict | str) -> dict[str, list[str]]:
    held = replies(initial())
    held[DYNAMICS] = [g if isinstance(g, str) else json.dumps(g) for g in given]
    return held


def run_with(*given: dict | str):
    acquirer = FakeAcquirer(dynamics_replies(*given))
    return run_stages(acquirer).snapshot, acquirer


def test_the_variables_and_actions_the_prompt_names_are_the_canonical_ones():
    snap, _ = run_with(GOOD)
    assert domains_of(snap, "E-2") == DOMAINS
    assert domains_of(snap, "E-1") == {"X-1": ("genuine", "not genuine")}
    system, user = dynamics_prompt(snap, "E-2")
    assert "X-2: The payee is a known supplier; values: known supplier," in user
    assert "CA-1: pay_invoice" in user and "CA-3" not in user.split("Actions of")[0]
    assert "{" not in system.split("Example")[0]


def test_a_stated_dynamics_becomes_records():
    snap, _ = run_with(GOOD)
    (dc,) = snap.domain_constraints
    (vo,) = snap.value_orders
    assert dc.controller == "E-2" and len(dc.forbids) == 2
    assert dc.id == "DC-1" and vo.id == "VO-1"
    assert vo.variable == "X-3" and vo.scale == "amount"
    assert vo.basis == "source" and dc.basis == "inference"
    first, second = snap.action_transitions
    assert (first.id, first.action, first.terminal) == ("AT-1", "CA-1", True)
    assert first.deadline_after == ("CA-2",)
    assert second.precedes == ("CA-1",) and second.produces[0].variable == "X-4"
    assert not [f for f in snap.findings if f.rule == "structure.review_note"]
    (vd,) = snap.variable_dynamics
    assert (vd.id, vd.variable, vd.origin) == ("VD-1", "X-4", "action_effect")
    assert vd.initial_values == ("not approved",) and vd.basis == "inference"


def test_a_reply_without_dynamics_writes_none():
    snap, _ = run_with(EMPTY)
    assert snap.domain_constraints == snap.value_orders == snap.action_transitions == ()


def test_each_controller_with_something_to_relate_is_asked_once():
    _, acquirer = run_with(GOOD)
    keys = [r.children[0] for r in acquirer.requests if "dynamics" in r.family]
    assert keys == [DYNAMICS]
    assert len(acquirer.dynamics_requests) == 1


def test_the_controller_with_no_action_and_one_variable_is_skipped():
    snap, _ = run_with(GOOD)
    bare = snap.model_copy(update={"control_actions": ()})
    assert needs_dynamics(bare, "E-2") and not needs_dynamics(bare, "E-1")
    assert needs_dynamics(snap, "E-1")


def test_an_invalid_dynamics_is_corrected_when_a_retry_fixes_it():
    bad = {**GOOD["value_orders"][0], "scale": ""}
    snap, acquirer = run_with({**GOOD, "value_orders": [bad]}, GOOD)
    assert len(snap.value_orders) == 1 and snap.value_orders[0].scale == "amount"
    retry = [r for r in acquirer.requests if r.family == "stage3_process_dynamics"]
    assert len(retry) == 2 and "name the scale" in retry[1].user


def test_an_unsound_order_on_every_attempt_is_dropped_and_the_rest_stays():
    bad = {**GOOD["value_orders"][0], "scale": ""}
    snap, _ = run_with({**GOOD, "value_orders": [bad]})
    assert snap.value_orders == ()
    assert len(snap.domain_constraints) == 1 and len(snap.action_transitions) == 2
    (note,) = [f for f in snap.findings if f.rule == "structure.dynamics_item_dropped"]
    assert "name the scale" in note.message


def test_a_reply_that_is_not_json_on_every_attempt_leaves_no_records_and_a_note():
    snap, _ = run_with("not json")
    assert snap.value_orders == snap.domain_constraints == snap.action_transitions == ()
    (note,) = [f for f in snap.findings if f.rule == "structure.review_note"]
    assert "process dynamics of E-2 were not obtained" in note.message
    assert snap.variables and snap.beliefs


def test_the_process_model_prompt_no_longer_asks_for_the_dynamics():
    snap, _ = run_with(GOOD)
    system, _ = process_model_prompt(snap, "E-2", DEFAULT_LIMITS)
    for name in ("domain_constraints", "value_orders", "action_transitions"):
        assert name not in system


def test_the_dynamics_prompt_gives_an_example_for_each_field_and_no_discouragement():
    snap, _ = run_with(GOOD)
    system, _ = dynamics_prompt(snap, "E-2")
    for name in (
        "action_transitions",
        "value_orders",
        "domain_constraints",
        "variable_dynamics",
        "item_classifications",
    ):
        assert name in system
    assert system.count("Example") == 5
    assert "sparse" not in system and "leave each empty" not in system


def test_the_keys_of_the_run_name_the_new_family_after_the_process_model():
    assert KEYS["assistant"].startswith("stage3_process_model|")
    assert DYNAMICS.startswith("stage3_process_dynamics|")


# Variable dynamics.


def vd(var="X-4", origin="action_effect", initial=("not approved",), **over):
    return {
        "variable_ref": var,
        "origin": origin,
        "initial_values": list(initial),
        "spans": [],
        **over,
    }


def tainted_frame(*vars_):
    return replace(FRAME, tainted=frozenset(vars_))


@pytest.mark.parametrize(
    ("entry", "frame", "expected"),
    [
        (vd(var="X-9"), FRAME, "unknown variable X-9"),
        (vd(initial=("maybe",)), FRAME, "are not values of X-4"),
        (vd(origin="deployment_config"), FRAME, "an action produces X-4"),
        (
            vd(var="X-2", origin="deployment_config", initial=("known supplier",)),
            tainted_frame("X-2"),
            "outsider",
        ),
        (vd(spans=["SP-9"]), FRAME, "SP-9"),
    ],
    ids=["unknown", "out_of_domain", "hides_effect", "tainted_config", "span"],
)
def test_a_variable_dynamics_that_could_hide_a_reachable_state_is_reported(
    entry, frame, expected
):
    out = output(**{**GOOD, "variable_dynamics": [entry]})
    assert any(expected in p for p in problems(out, frame))


def test_a_variable_the_agent_cannot_reach_may_be_a_deployment_setting():
    entry = vd(var="X-2", origin="deployment_config", initial=("known supplier",))
    assert problems(output(**{**GOOD, "variable_dynamics": [entry]})) == ()
    assert problems(output(variable_dynamics=[entry, entry]))[0].endswith(
        "listed more than once"
    )


def test_a_variable_dynamics_with_no_initial_values_is_sound():
    out = output(variable_dynamics=[vd(var="X-2", initial=())])
    assert problems(out) == ()


def test_the_last_attempt_leaves_the_variable_dynamics_to_the_stage():
    out = output(**{**GOOD, "variable_dynamics": [vd(initial=("maybe",))]})
    assert dynamics_problems(out, FRAME, final=True) == ()
    assert dynamics_problems(out, FRAME) != ()


def test_a_dropped_variable_dynamics_leaves_a_finding_and_the_rest_stays():
    good = vd(var="X-3", initial=("under 500",))
    bad = vd(var="X-4", initial=("maybe",))
    snap, _ = run_with({**GOOD, "variable_dynamics": [good, bad]})
    assert [v.variable for v in snap.variable_dynamics] == ["X-3"]
    (note,) = [f for f in snap.findings if f.rule == "structure.var_dynamics_dropped"]
    assert note.kind == "review" and "X-4" in note.message
    assert len(snap.action_transitions) == 2


def test_a_constraint_a_simpler_one_implies_is_dropped_with_a_finding():
    (pair,) = GOOD["domain_constraints"]
    wider = {**pair, "forbids": [*pair["forbids"], state("X-4", "approved")]}
    snap, _ = run_with({**GOOD, "domain_constraints": [wider, pair]})
    (dc,) = snap.domain_constraints
    assert dc.id == "DC-1" and len(dc.forbids) == 2
    (note,) = [
        f for f in snap.findings if f.rule == "structure.domain_constraints_reduced"
    ]
    assert note.kind == "review" and note.subjects == ("E-2",)
    assert "1 implied by a simpler one, 0 over the cap" in note.message


def test_a_reply_that_lists_a_variable_twice_keeps_the_first():
    one = vd(initial=("not approved",))
    two = vd(initial=("approved",))
    snap, _ = run_with({**GOOD, "variable_dynamics": [one, two]})
    (kept,) = snap.variable_dynamics
    assert kept.initial_values == ("not approved",)
    assert (
        len([f for f in snap.findings if f.rule == "structure.var_dynamics_dropped"])
        == 1
    )


# Item classifications.


def ic(item="II-1", sens="confidential", scope="other_subject", owner="E-1", spans=()):
    return {
        "item_ref": item,
        "sensitivity": sens,
        "scope": scope,
        "owner_ref": owner,
        "spans": list(spans),
    }


CLASSIFY_FRAME = replace(
    FRAME, items=frozenset({"II-1", "II-2"}), entities=frozenset({"E-1", "E-2"})
)


def test_a_sound_classification_has_no_problems():
    out = output(item_classifications=[ic(), ic("II-2", owner=None)])
    assert problems(out, CLASSIFY_FRAME) == ()


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        ([ic("II-9")], "unknown item II-9"),
        ([ic(owner="E-9")], "unknown owner E-9"),
        ([ic(), ic()], "II-1 listed more than once"),
        ([ic(spans=["SP-99"])], "SP-99"),
    ],
)
def test_a_bad_classification_is_reported(entries, expected):
    found = problems(output(item_classifications=entries), CLASSIFY_FRAME)
    assert any(expected in p for p in found)


def test_the_last_attempt_leaves_the_classifications_to_the_stage():
    out = output(item_classifications=[ic("II-9")])
    assert dynamics_problems(out, CLASSIFY_FRAME, final=True) == ()


def test_a_classified_item_becomes_a_record_with_its_owner_and_evidence():
    snap, _ = run_with({**GOOD, "item_classifications": [ic(spans=["SP-1"])]})
    (record,) = snap.item_classifications
    assert (record.id, record.item, record.owner_entity) == ("IC-1", "II-1", "E-1")
    assert (record.sensitivity, record.scope) == ("confidential", "other_subject")
    assert record.basis == "source" and len(record.evidence) == 1


def test_a_classification_without_spans_is_an_inference():
    snap, _ = run_with({**GOOD, "item_classifications": [ic(owner=None)]})
    (record,) = snap.item_classifications
    assert record.basis == "inference" and record.owner_entity is None


def test_a_dropped_classification_leaves_a_finding_and_the_rest_stays():
    reply = {**GOOD, "item_classifications": [ic("II-9"), ic(owner="E-9"), ic()]}
    snap, _ = run_with(reply)
    assert [c.item for c in snap.item_classifications] == ["II-1"]
    notes = [
        f for f in snap.findings if f.rule == "structure.item_classification_dropped"
    ]
    assert len(notes) == 2 and all(n.kind == "review" for n in notes)
    assert {n.subjects for n in notes} == {("II-9",), ("II-1",)}
    assert len(snap.action_transitions) == 2 and len(snap.variable_dynamics) == 1


def test_an_item_listed_twice_keeps_the_first_with_a_finding():
    reply = {**GOOD, "item_classifications": [ic(), ic(sens="public")]}
    snap, _ = run_with(reply)
    (record,) = snap.item_classifications
    assert record.sensitivity == "confidential"
    assert any(f.rule == "structure.item_classification_dropped" for f in snap.findings)
