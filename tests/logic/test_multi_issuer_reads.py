"""An action that several responsibilities issue is read through all of them: no
reader takes the first issuer for the only one."""

from logic_helpers import belief, uca

from asago_stpa.logic.candidates import (
    context_variable_candidates,
    controller_of_action,
    linked_vulnerabilities,
)
from asago_stpa.logic.coordination import coordination_subjects
from asago_stpa.method.identify_loss_scenarios import (
    _flows_of,
    _marked_questions,
    _turned_on,
)
from asago_stpa.method.spec import Subject
from asago_stpa.model.base import QuestionDeps, cube
from asago_stpa.model.snapshot import with_added, with_replaced
from asago_stpa.model.structure import BeliefUpdate, ResponsibilityAllocation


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


def fed_by_two_issuers(snap):
    """CA-1 is issued by R-2 and R-1. R-1 holds B-9 about X-3, fed by IF-1; R-2
    holds B-8 about X-4, fed by IF-2."""
    both = issued_by_both(snap)
    return with_added(
        both,
        belief("B-8", "R-2", ("X-4",)),
        BeliefUpdate(id="BU-8", flow="IF-2", belief="B-8"),
        BeliefUpdate(id="BU-9", flow="IF-1", belief="B-9"),
    )


def test_several_issuers_take_the_flows_of_the_beliefs_the_context_turns_on(
    complete_snapshot,
):
    snap = fed_by_two_issuers(complete_snapshot)
    action = next(a for a in snap.control_actions if a.id == "CA-1")
    turned = uca("provided", context=cube({"X-3": ["no"]}))
    assert [b.id for b in _turned_on(snap, turned, action)] == ["B-9"]
    assert _flows_of(snap, turned, action) == ("IF-1",)


def test_an_action_with_one_issuer_takes_the_flows_of_all_its_beliefs(
    complete_snapshot,
):
    snap = fed_by_two_issuers(complete_snapshot)
    action = next(a for a in snap.control_actions if a.id == "CA-1")
    alone = action.model_copy(update={"issuers": ("R-2",)})
    elsewhere = uca("provided", context=cube({"X-3": ["no"]}))
    assert _flows_of(snap, elsewhere, alone) == ("IF-2",)


def test_a_seed_of_several_issuers_asks_the_marked_questions_of_one_of_them(
    complete_snapshot,
):
    turned = uca("provided", rev=1, context=cube({"X-3": ["no", "yes"], "X-4": ["no"]}))
    snap = with_replaced(fed_by_two_issuers(complete_snapshot), turned)
    seed = next(s for s in snap.seeds if s.id == "SD-1")
    scheduled = tuple(
        Subject(
            key=r, scope="s", subjects=(r,), deps=QuestionDeps(), scheduled_into="x"
        )
        for r in ("R-1", "R-2")
    )
    asked = _marked_questions(snap, seed, scheduled)
    assert [s.subjects[1] for s in asked] == ["R-1"]
