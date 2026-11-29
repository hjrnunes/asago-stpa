"""An action that several responsibilities issue is read through all of them: no
reader takes the first issuer for the only one."""

from logic_helpers import belief

from asago_stpa.logic.candidates import (
    context_variable_candidates,
    controller_of_action,
    linked_vulnerabilities,
)
from asago_stpa.logic.coordination import coordination_subjects
from asago_stpa.model.snapshot import with_added, with_replaced
from asago_stpa.model.structure import ResponsibilityAllocation


def issued_by_both(snap):
    """CA-1 is issued by R-2 and R-1; R-1 holds a belief about X-3 that R-2 does
    not, and both responsibilities have the holder E-2."""
    action = next(a for a in snap.control_actions if a.id == "CA-1")
    joined = action.model_copy(
        update={"rev": action.rev + 1, "issuers": ("R-2", "R-1")}
    )
    allocations = tuple(
        ResponsibilityAllocation(
            id=f"RAL-{n}",
            responsibility=responsibility,
            holder="E-2",
            share="sole",
            basis="inference",
        )
        for n, responsibility in enumerate(("R-2", "R-1"), 1)
    )
    return with_added(
        with_replaced(snap, joined), belief("B-9", "R-1", ("X-3",)), *allocations
    )


def test_the_candidates_of_an_action_include_the_beliefs_of_every_issuer(
    complete_snapshot,
):
    alone = context_variable_candidates(complete_snapshot, "CA-1")
    both = context_variable_candidates(issued_by_both(complete_snapshot), "CA-1")
    assert "X-3" not in alone
    assert "X-3" in both


def test_the_holder_of_an_action_is_the_holder_its_issuers_share(complete_snapshot):
    snap = issued_by_both(complete_snapshot)
    action = next(a for a in snap.control_actions if a.id == "CA-1")
    assert controller_of_action(snap, action) == "E-2"
    assert controller_of_action(snap, None) is None


def test_the_vulnerabilities_of_an_action_follow_the_constraints_of_every_issuer(
    complete_snapshot,
):
    snap = issued_by_both(complete_snapshot)
    action = next(a for a in snap.control_actions if a.id == "CA-1")
    assert {v.id for v in linked_vulnerabilities(complete_snapshot, action)} <= {
        v.id for v in linked_vulnerabilities(snap, action)
    }


def test_the_coordination_subjects_of_an_action_come_once_for_each_function(
    complete_snapshot,
):
    snap = issued_by_both(complete_snapshot)
    found = [
        s
        for s in coordination_subjects(snap)
        if s.kind == "action_function_vulnerability"
    ]
    assert len(found) == len({s.subjects for s in found})
