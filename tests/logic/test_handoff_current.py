"""Tests that the handoff offers the loss scenarios and requirements that stand.

A new table of an action makes its unsafe control actions history, and so the
seeds, the loss scenarios and the requirements that rest on them. The handoff
offers none of them, and withholds none of them either.
"""

from history_helpers import judged, replaced, with_second_chain
from logic_helpers import make_unavailable, offered, offered_split

from asago_stpa.logic.eligibility import build_handoff, split_scenarios
from asago_stpa.model.snapshot import Snapshot


def _chain(snap: Snapshot) -> Snapshot:
    return judged(with_second_chain(snap))


def test_every_loss_scenario_and_requirement_is_offered_while_the_actions_stand(
    complete_snapshot,
):
    handoff = build_handoff(_chain(complete_snapshot), "closed")
    assert offered(handoff) == tuple(f"LS-{n}" for n in range(1, 6))
    assert handoff.requirements == tuple(f"REQ-{n}" for n in range(1, 6))


def test_a_loss_scenario_that_rests_on_an_action_in_history_is_not_offered(
    complete_snapshot,
):
    handoff = build_handoff(replaced(_chain(complete_snapshot)), "closed")
    assert offered(handoff) == ("LS-4",)


def test_a_requirement_that_covers_a_loss_scenario_in_history_is_not_offered(
    complete_snapshot,
):
    handoff = build_handoff(replaced(_chain(complete_snapshot)), "closed")
    assert handoff.requirements == ("REQ-3",)


def test_the_facts_of_the_handoff_are_those_of_the_scenarios_that_stand(
    complete_snapshot,
):
    handoff = build_handoff(replaced(_chain(complete_snapshot)), "closed")
    assert [f.loss_scenario for f in handoff.scenario_facts] == ["LS-4"]


def test_the_handoff_withholds_no_record_in_history(complete_snapshot):
    unavailable = make_unavailable(replaced(_chain(complete_snapshot)), "FAC-1")
    handoff = build_handoff(unavailable, "closed")
    assert handoff.ineligible == ()
    assert (offered(handoff), handoff.requirements) == (("LS-4",), ("REQ-3",))


def test_a_loss_scenario_in_history_is_not_withheld_either(complete_snapshot):
    snap = replaced(_chain(complete_snapshot))
    split = split_scenarios(snap, frozenset({"LS-1", "LS-5"}))
    assert offered_split(split) == ("LS-4",)
    assert (split.open, split.not_applicable, split.ineligible) == ((), (), ())


def test_a_scenario_that_stands_is_withheld_when_it_is_unavailable(complete_snapshot):
    snap = replaced(_chain(complete_snapshot))
    split = split_scenarios(snap, frozenset({"LS-4"}))
    assert offered_split(split) == ()
    assert [i.id for i in split.ineligible] == ["LS-4"]
