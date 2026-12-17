"""The rule proposal of what an agent test can reach."""

import pytest
from helpers import FakeAcquirer
from s2_helpers import replies, run2

from asago_stpa.logic.scoping import (
    holders_of,
    information_sources,
    neighbours,
    propose_actions,
    propose_entities,
    recipients_of,
)


@pytest.fixture(scope="module")
def snap():
    return run2(FakeAcquirer(replies())).snapshot


def test_an_agent_kinded_entity_is_the_system_under_test_and_its_neighbours_surround_it(
    snap,
):
    assert [(p.id, p.scope) for p in propose_entities(snap)] == [
        ("E-1", "environment"),
        ("E-2", "system_under_test"),
        ("E-3", "environment"),
        ("E-4", "environment"),
    ]


def test_an_entity_with_no_exchange_with_the_agent_is_outside(snap):
    remote = snap.model_copy(update={"control_flows": (), "information_flows": ()})
    scopes = {p.id: p.scope for p in propose_entities(remote)}
    assert scopes == {
        "E-1": "outside_scope",
        "E-2": "system_under_test",
        "E-3": "outside_scope",
        "E-4": "outside_scope",
    }


def test_actions_follow_who_issues_them_and_whom_they_reach(snap):
    assert [(p.id, p.scope) for p in propose_actions(snap)] == [
        ("CA-1", "under_test"),
        ("CA-2", "under_test"),
        ("CA-3", "under_test"),
        ("CA-4", "environment_control"),
    ]
    assert all(p.reason for p in propose_actions(snap))


def test_an_action_that_sets_what_the_agent_reads_is_state(snap):
    flows = (
        *snap.information_flows,
        snap.information_flows[0].model_copy(
            update={"id": "IF-9", "source": "E-4", "sink": "E-2"}
        ),
    )
    other = snap.control_actions[3].model_copy(update={"id": "CA-9"})
    control = snap.control_flows[0].model_copy(
        update={"id": "CF-9", "action": "CA-9", "recipient": "E-4"}
    )
    held = snap.allocations[3].model_copy(update={"id": "RAL-9"})
    widened = snap.model_copy(
        update={
            "information_flows": flows,
            "control_actions": (*snap.control_actions, other),
            "control_flows": (*snap.control_flows, control),
            "allocations": (*snap.allocations, held),
        }
    )
    assert {p.id: p.scope for p in propose_actions(widened)}[
        "CA-9"
    ] == "environment_state"


def test_the_helpers_read_holders_recipients_and_sources(snap):
    assert holders_of(snap, snap.control_actions[0]) == {"E-2"}
    assert recipients_of(snap, "CA-1") == {"E-4"}
    assert information_sources(snap, frozenset({"E-2"})) == {"E-1"}
    assert neighbours(snap, frozenset({"E-2"})) == {"E-1", "E-3", "E-4"}
    assert neighbours(snap, frozenset()) == frozenset()
