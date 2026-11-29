"""One action per tool and holder: a responsibility that names a tool the holder
already has an action for joins that action and creates none."""

import json

import pytest
from method_helpers import consequence_of

from asago_stpa.logic.candidates import controller_of
from asago_stpa.method.structure_sources import IDENTIFY_CONTROL_ACTIONS as SPEC
from asago_stpa.model.snapshot import Snapshot, with_added, with_replaced
from asago_stpa.model.structure import ControlAction, ResponsibilityAllocation

SEND = "TL-3"


def action_item(handle: str, label: str, **fields) -> dict:
    return {
        "handle": handle,
        "label": label,
        "temporality": "discrete",
        "is_stop_command": False,
        "confirms": None,
        "spans": [],
        **fields,
    }


def new_action_answer(*items: dict) -> dict:
    return {"kind": "answer", "actions": list(items)}


def held_by(snap: Snapshot, **holders: str) -> Snapshot:
    """`snap` with each responsibility allocated to its holder."""
    return with_added(
        snap,
        *(
            ResponsibilityAllocation(
                id=f"RAL-{number}",
                responsibility=responsibility,
                holder=holder,
                share="sole",
                basis="inference",
            )
            for number, (responsibility, holder) in enumerate(holders.items(), 1)
        ),
    )


def confirmed_by(snap: Snapshot, action_id: str, *issuers: str) -> Snapshot:
    """`snap` with the seeded action confirmed and issued by the responsibilities."""
    action = next(a for a in snap.control_actions if a.id == action_id)
    return with_replaced(
        snap,
        action.model_copy(
            update={"rev": action.rev + 1, "confirmed": True, "issuers": issuers}
        ),
    )


def ask(snap: Snapshot, responsibility: str, *items: dict):
    subject = next(s for s in SPEC.enumerate(snap) if s.key == responsibility)
    return consequence_of(SPEC, snap, new_action_answer(*items), subject)


def names(tool: str, handle: str = "n1", label: str = "send_email") -> dict:
    return action_item(handle, label, confirms=tool)


@pytest.fixture
def issued(pay_snapshot_with_seeds):
    """R-1 issues the send_email action CA-2; the assistant E-2 holds R-1 and R-2."""
    snap = held_by(pay_snapshot_with_seeds, **{"R-1": "E-2", "R-2": "E-2"})
    return confirmed_by(snap, "CA-2", "R-1")


def test_a_responsibility_of_the_same_holder_joins_the_action_of_the_tool(issued):
    delta = ask(issued, "R-2", names(SEND))
    assert delta.new == ()
    (edit,) = delta.edits
    assert edit.id == "CA-2"
    assert dict(edit.fields) == {
        "issuers": json.dumps(["R-1", "R-2"], separators=(",", ":"))
    }


def test_the_issuers_of_an_action_come_in_the_order_they_joined(issued):
    delta = ask(issued, "R-2", names(SEND))
    (edit,) = delta.edits
    assert json.loads(dict(edit.fields)["issuers"]) == ["R-1", "R-2"]


def test_a_responsibility_of_another_holder_makes_its_own_action(
    pay_snapshot_with_seeds,
):
    snap = held_by(pay_snapshot_with_seeds, **{"R-1": "E-1", "R-2": "E-2"})
    snap = confirmed_by(snap, "CA-2", "R-1")
    delta = ask(snap, "R-2", names(SEND))
    assert delta.edits == ()
    (action,) = delta.new_of(ControlAction)
    assert (action.issuers, action.seeded_from) == (("R-2",), SEND)


def test_a_responsibility_nobody_holds_makes_its_own_action(pay_snapshot_with_seeds):
    snap = held_by(pay_snapshot_with_seeds, **{"R-1": "E-2"})
    snap = confirmed_by(snap, "CA-2", "R-1")
    delta = ask(snap, "R-2", names(SEND))
    assert delta.edits == ()
    (action,) = delta.new_of(ControlAction)
    assert action.issuers == ("R-2",)


def test_a_responsibility_that_already_issues_the_action_changes_no_issuers(issued):
    delta = ask(issued, "R-1", names(SEND))
    assert delta.new == ()
    assert all("issuers" not in dict(e.fields) for e in delta.edits)


def test_a_second_item_for_one_tool_adds_nothing(issued):
    delta = ask(issued, "R-2", names(SEND), names(SEND, "n2", "send_reminder"))
    assert delta.new == ()
    assert [e.id for e in delta.edits] == ["CA-2"]


def test_an_item_without_a_tool_still_makes_an_action(issued):
    delta = ask(issued, "R-2", action_item("n1", "record_approval"))
    (action,) = delta.new_of(ControlAction)
    assert (action.issuers, action.seeded_from) == (("R-2",), None)
    assert delta.edits == ()


def test_the_issuers_of_every_action_share_one_holder_after_the_merge(issued):
    """The merge joins only responsibilities of one holder; the readers that ask
    for the holder of an action rely on it."""
    delta = ask(issued, "R-2", names(SEND))
    (edit,) = delta.edits
    joined = json.loads(dict(edit.fields)["issuers"])
    assert len({controller_of(issued, issuer) for issuer in joined}) == 1
