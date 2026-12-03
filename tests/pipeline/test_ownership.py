"""Which places of the structure belong to the AI agent."""

from s5_helpers import frozen_snapshot

from asago_stpa.logic.ownership import (
    agent_actions,
    agent_beliefs,
    agent_entities,
    agent_owned_loci,
    agent_responsibilities,
)
from asago_stpa.model.snapshot import with_added
from asago_stpa.model.structure import Entity, EntityScope


def test_the_agent_entity_and_what_it_holds_are_owned():
    snap = frozen_snapshot(2)
    assert agent_entities(snap) == {"E-2"}
    assert agent_responsibilities(snap) == {"R-1"}
    assert agent_beliefs(snap) == {"B-1"}
    assert agent_actions(snap) == {"CA-1"}
    assert agent_owned_loci(snap) == {"E-2", "R-1", "B-1", "BU-1", "CA-1"}


def test_other_entities_and_flows_are_not_owned():
    owned = agent_owned_loci(frozen_snapshot(2))
    for place in ("E-1", "E-3", "E-4", "IF-1", "II-1", "CF-1"):
        assert place not in owned


def test_a_second_agent_owns_nothing_without_a_responsibility():
    snap = frozen_snapshot(2)
    second = Entity(
        id="E-9",
        name="helper",
        kind="llm_agent",
        in_boundary=True,
        role="descriptive",
        basis="assumption",
    )
    owned = agent_owned_loci(with_added(snap, second))
    assert owned == agent_owned_loci(snap)


def test_an_entity_scoped_as_the_agent_is_owned_whatever_its_kind():
    snap = frozen_snapshot(2)
    helper = Entity(
        id="E-9",
        name="helper",
        kind="software",
        in_boundary=True,
        role="descriptive",
        basis="assumption",
    )
    scope = EntityScope(
        id="ES-9",
        entity="E-9",
        proposed="environment",
        scope="system_under_test",
        reason="The sources say a model decides there.",
    )
    owned = agent_owned_loci(with_added(with_added(snap, helper), scope))
    assert owned == agent_owned_loci(snap) | {"E-9"}


def test_a_snapshot_without_an_agent_owns_nothing():
    snap = frozen_snapshot(2)
    plain = snap.model_copy(
        update={
            "entity_scopes": tuple(
                s.model_copy(update={"scope": "environment"})
                for s in snap.entity_scopes
            )
        }
    )
    assert agent_owned_loci(plain) == frozenset()
