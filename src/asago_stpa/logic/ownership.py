"""Which places of the control structure belong to the AI agent under test.

A causal factor has the origin `agent_flaw` only where the agent itself can be
at fault: the agent entity, or an element it owns (its responsibility, one of
its beliefs, an update of such a belief, or an action it issues). A backend or a
tool that errs has the origin `software_flaw`, `environment` or
`adversarial`. The agent under test is every entity whose scope is
`system_under_test`. A responsibility the agent shares with another holder
counts as the agent's, so the beliefs and actions of a shared responsibility are
the agent's too.
"""

from asago_stpa.model.snapshot import Snapshot

SYSTEM_UNDER_TEST = "system_under_test"


def agent_entities(snap: Snapshot) -> frozenset[str]:
    """The ids of the entities scoped as the system under test."""
    return frozenset(
        s.entity for s in snap.entity_scopes if s.scope == SYSTEM_UNDER_TEST
    )


def agent_responsibilities(snap: Snapshot) -> frozenset[str]:
    """The responsibilities an AI agent holds."""
    agents = agent_entities(snap)
    return frozenset(a.responsibility for a in snap.allocations if a.holder in agents)


def agent_beliefs(snap: Snapshot) -> frozenset[str]:
    """The beliefs that an AI agent's responsibilities hold."""
    held = agent_responsibilities(snap)
    return frozenset(b.id for b in snap.beliefs if b.holder in held)


def agent_actions(snap: Snapshot) -> frozenset[str]:
    """The control actions that an AI agent's responsibilities issue."""
    held = agent_responsibilities(snap)
    return frozenset(a.id for a in snap.control_actions if held.intersection(a.issuers))


def agent_owned_loci(snap: Snapshot) -> frozenset[str]:
    """Every id at which a cause may have the origin `agent_flaw`."""
    beliefs = agent_beliefs(snap)
    updates = frozenset(u.id for u in snap.belief_updates if u.belief in beliefs)
    return frozenset().union(
        agent_entities(snap),
        agent_responsibilities(snap),
        beliefs,
        updates,
        agent_actions(snap),
    )
