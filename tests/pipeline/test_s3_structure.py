"""Stage 3: constraints, value orders and action transitions of a process model."""

import json

import pytest
from helpers import FakeAcquirer
from s3_helpers import KEYS, assistant_reply, initial, replies, run_stages

from asago_stpa.pipeline.schemas.s3 import Stage3ProcessModelOutput
from asago_stpa.pipeline.stages.s3_process_models import structure_gaps
from asago_stpa.pipeline.validators.s3_structure import (
    merged,
    remapped,
    structure_problems,
    without_structure,
)

ACTIONS = frozenset({"CA-1", "CA-2", "CA-3"})
EVENTS = ACTIONS | {"II-1"}


def state(ref, *values):
    return {"variable_ref": ref, "values": list(values)}


GOOD = {
    "domain_constraints": [
        {
            "forbids": [state("v1", "known supplier"), state("v2", "500 or more")],
            "reason": "known suppliers only bill under 500",
            "spans": [],
        }
    ],
    "value_orders": [
        {
            "variable_ref": "v2",
            "ordered_values": ["under 500", "500 or more"],
            "scale": "amount",
            "spans": [],
        }
    ],
    "action_transitions": [
        {
            "action_ref": "CA-1",
            "requires_state": [state("v3", "approved")],
            "produces": [],
            "precedes": [],
            "terminal": True,
            "deadline_after": ["CA-2"],
            "spans": [],
        },
        {
            "action_ref": "CA-2",
            "requires_state": [],
            "produces": [state("v3", "approved")],
            "precedes": ["CA-1"],
            "terminal": False,
            "deadline_after": [],
            "spans": [],
        },
    ],
}


def body_of(reply: str) -> dict:
    return json.loads(reply.removeprefix("```json\n").removesuffix("\n```"))


def reply_with(**extra) -> str:
    return json.dumps({**body_of(assistant_reply(initial())), **extra})


def output(**extra) -> Stage3ProcessModelOutput:
    return Stage3ProcessModelOutput.model_validate_json(reply_with(**extra))


def problems(out, own=frozenset({"CA-1", "CA-2"})):
    return structure_problems(out, "E-2", own, (ACTIONS, EVENTS))


def test_a_sound_structure_has_no_problems():
    assert problems(output(**GOOD)) == ()
    assert problems(output()) == ()


def test_states_naming_a_variable_twice_merge_their_values():
    out = output(
        domain_constraints=[
            {
                "forbids": [state("v1", "known supplier"), state("v1", "x")],
                "reason": "r",
                "spans": [],
            }
        ]
    )
    (dc,) = out.domain_constraints
    assert merged(dc.forbids) == {"v1": {"known supplier", "x"}}
    found = problems(out)
    assert any("listed more than once" in p for p in found)


def test_a_blank_reason_is_reported():
    bad = {**GOOD["domain_constraints"][0], "reason": " "}
    assert any("reason" in p for p in problems(output(domain_constraints=[bad])))


def test_a_single_variable_constraint_is_reported():
    bad = {**GOOD["domain_constraints"][0], "forbids": [state("v1", "known supplier")]}
    assert any("at least two" in p for p in problems(output(domain_constraints=[bad])))


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"variable_ref": "v9"}, "unknown variable v9"),
        ({"ordered_values": ["under 500"]}, "at least two different"),
        ({"ordered_values": ["under 500", "under 500"]}, "at least two different"),
        ({"ordered_values": ["under 500", "huge"]}, "must be values of v2"),
        ({"scale": "  "}, "name the scale"),
    ],
)
def test_a_bad_value_order_is_reported(change, expected):
    bad = {**GOOD["value_orders"][0], **change}
    assert any(expected in p for p in problems(output(value_orders=[bad])))


def test_a_transition_of_an_action_another_controller_issues_is_reported():
    out = output(action_transitions=GOOD["action_transitions"])
    found = problems(out, own=frozenset({"CA-1"}))
    assert any("CA-2 is not an action of E-2" in p for p in found)


def test_a_looping_order_of_transitions_is_reported():
    loop = [
        {**GOOD["action_transitions"][0], "precedes": ["CA-2"]},
        GOOD["action_transitions"][1],
    ]
    found = problems(output(action_transitions=loop))
    assert any("cycle" in p for p in found)


def test_a_transition_requiring_a_forbidden_state_is_reported():
    both = {
        **GOOD["action_transitions"][0],
        "requires_state": [state("v1", "known supplier"), state("v2", "500 or more")],
    }
    found = problems(
        output(
            domain_constraints=GOOD["domain_constraints"],
            action_transitions=[both],
        )
    )
    assert any("can never run" in p for p in found)


def test_remapped_renames_every_variable_ref():
    out = remapped(output(**GOOD), {"v2": "v1", "v3": "v1"})
    refs = {s.variable_ref for c in out.domain_constraints for s in c.forbids}
    assert refs == {"v1"}
    assert out.value_orders[0].variable_ref == "v1"
    t = out.action_transitions
    assert t[0].requires_state[0].variable_ref == "v1"
    assert t[1].produces[0].variable_ref == "v1"
    assert remapped(output(**GOOD), {}) == output(**GOOD)


def test_without_structure_empties_the_three_tables():
    out = without_structure(output(**GOOD))
    assert (out.domain_constraints, out.value_orders, out.action_transitions) == (
        (),
        (),
        (),
    )


def test_structure_gaps_name_the_problems_only_when_there_are_some():
    assert structure_gaps("E-2", ()) == []
    ((subjects, note),) = structure_gaps("E-2", ("a", "b"))
    assert subjects == ("E-2",) and "a; b" in note


# The stage.


def run_with(reply_list):
    snap = initial()
    given = replies(snap)
    given[KEYS["assistant"]] = reply_list
    return run_stages(FakeAcquirer(given)).snapshot


def test_a_stated_structure_becomes_records():
    snap = run_with([reply_with(**GOOD)])
    (dc,) = snap.domain_constraints
    (vo,) = snap.value_orders
    assert dc.controller == "E-2" and len(dc.forbids) == 2
    assert dc.id == "DC-1" and vo.id == "VO-1"
    assert vo.ordered_values == ("under 500", "500 or more") and vo.scale == "amount"
    first, second = snap.action_transitions
    assert (first.action, first.terminal, first.deadline_after) == (
        "CA-1",
        True,
        ("CA-2",),
    )
    assert second.precedes == ("CA-1",) and second.produces[0].values == {"approved"}
    assert not [f for f in snap.findings if f.rule == "structure.review_note"]


def test_a_reply_without_structure_writes_none():
    snap = run_with([assistant_reply(initial())])
    assert snap.domain_constraints == snap.value_orders == snap.action_transitions == ()


def test_an_invalid_structure_is_corrected_when_a_retry_fixes_it():
    bad = {**GOOD["value_orders"][0], "scale": ""}
    snap = run_with([reply_with(value_orders=[bad]), reply_with(**GOOD)])
    assert len(snap.value_orders) == 1 and snap.value_orders[0].scale == "amount"


def test_a_structure_that_stays_invalid_is_dropped_with_a_note():
    bad = {**GOOD["value_orders"][0], "scale": ""}
    snap = run_with(
        [reply_with(value_orders=[bad], domain_constraints=GOOD["domain_constraints"])]
    )
    assert snap.value_orders == snap.domain_constraints == ()
    (note,) = [f for f in snap.findings if f.rule == "structure.review_note"]
    assert "left out" in note.message
    assert snap.variables
