"""The rule proposal of what an agent test can reach, over a control structure.

The proposal runs after the structure and its review exist. An entity of kind
`llm_agent` is the system under test and an entity that exchanges a control
action or information with it is its environment. A control action is the
agent's when a responsibility of the agent issues it, acts on the agent when it
targets the agent from outside, and sets the state the agent reads when it
targets a source of the agent's information. Nothing is filtered by where an
action came from, so a speech act, a refusal and an omission count like a tool
call. A review may override every entry; this module only proposes.
"""

from typing import NamedTuple

from asago_stpa.model.base import Placeholder
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import ActionScopeKind, ControlAction, EntityScopeKind

AGENT_KIND = "llm_agent"


class Proposal(NamedTuple):
    """One proposed scope with the reason the rule gives."""

    id: str
    scope: str
    reason: str


def _end(ref: str | Placeholder) -> str | None:
    return None if isinstance(ref, Placeholder) else ref


def holders_of(snap: Snapshot, action: ControlAction) -> frozenset[str]:
    """The entities that hold a responsibility issuing `action`."""
    issuers = frozenset(action.issuers)
    return frozenset(a.holder for a in snap.allocations if a.responsibility in issuers)


def recipients_of(snap: Snapshot, action_id: str) -> frozenset[str]:
    """The elements that receive `action_id`, leaving out an open link."""
    ends = (_end(f.recipient) for f in snap.control_flows if f.action == action_id)
    return frozenset(e for e in ends if e is not None)


def agent_kinded(snap: Snapshot) -> frozenset[str]:
    """The entities of kind `llm_agent`."""
    return frozenset(e.id for e in snap.entities if e.kind == AGENT_KIND)


def information_sources(snap: Snapshot, sinks: frozenset[str]) -> frozenset[str]:
    """The elements that send information to one of `sinks`."""
    ends = (_end(f.source) for f in snap.information_flows if f.sink in sinks)
    return frozenset(e for e in ends if e is not None)


def neighbours(snap: Snapshot, agents: frozenset[str]) -> frozenset[str]:
    """The entities that exchange a control action or information with an agent."""
    near: set[str] = set()
    for action in snap.control_actions:
        holders, targets = holders_of(snap, action), recipients_of(snap, action.id)
        if holders & agents:
            near |= targets
        if targets & agents:
            near |= holders
    near |= information_sources(snap, agents)
    near |= frozenset(
        f.sink
        for f in snap.information_flows
        if _end(f.source) in agents and f.sink not in agents
    )
    return frozenset(near) - agents


def propose_entities(snap: Snapshot) -> tuple[Proposal, ...]:
    """The proposed scope of every entity, in entity order."""
    agents = agent_kinded(snap)
    near = neighbours(snap, agents)

    def scope_of(entity_id: str) -> tuple[EntityScopeKind, str]:
        if entity_id in agents:
            return "system_under_test", "the entity is an AI agent"
        if entity_id in near:
            return (
                "environment",
                "the entity exchanges control actions or information with an agent",
            )
        return "outside_scope", "the entity has no direct exchange with an agent"

    return tuple(Proposal(e.id, *scope_of(e.id)) for e in snap.entities)


def propose_actions(snap: Snapshot) -> tuple[Proposal, ...]:
    """The proposed scope of every control action, in action order."""
    agents = agent_kinded(snap)
    read_from = information_sources(snap, agents)

    def scope_of(action: ControlAction) -> tuple[ActionScopeKind, str]:
        targets = recipients_of(snap, action.id)
        if holders_of(snap, action) & agents:
            return "under_test", "a responsibility of an AI agent issues the action"
        if targets & agents:
            return (
                "environment_control",
                "another entity applies the action to an AI agent at run time",
            )
        if targets & read_from:
            return (
                "environment_state",
                "the action changes what an AI agent reads",
            )
        return "outside_scope", "the action neither comes from nor reaches an AI agent"

    return tuple(Proposal(a.id, *scope_of(a)) for a in snap.control_actions)
