"""Candidate context variables for one control action.

The candidates are the union of four sources, so the knowledge check cannot pass
only because it looked at the variables the beliefs already cover:

1. the variables of the vulnerabilities that the issuer's constraints trace to;
2. the variables of the entities the action's flows name as recipient or path;
3. the variables the issuer's beliefs of category `previous_actions` represent,
   which gives the "out of order" type its source;
4. the variables the issuer's beliefs already represent.

The previous actions belong to the beliefs, as in the Handbook's belief
categories. No variable is invented to stand for them, so an issuer without such
a belief has no history among the candidates. Sources 3 and 4 differ only in
purpose: one rule collects the variables of every belief of the issuer.
"""

from asago_stpa.model.base import Placeholder
from asago_stpa.model.snapshot import Snapshot, find
from asago_stpa.model.structure import ControlAction, ControlFlow, Responsibility


def _action(snap: Snapshot, action_id: str) -> ControlAction:
    action = find(snap, action_id)
    if not isinstance(action, ControlAction):
        raise KeyError(action_id)
    return action


def _traced_vulnerabilities(snap: Snapshot, issuer: str | None) -> frozenset[str]:
    """The vulnerabilities of the constraints that the issuer traces to."""
    held = find(snap, issuer) if issuer is not None else None
    traced = held.traces_to if isinstance(held, Responsibility) else ()
    return frozenset(
        v
        for constraint in snap.system_constraints
        if constraint.id in traced
        for v in constraint.vulnerabilities
    )


def _traced_variables(snap: Snapshot, issuer: str | None) -> frozenset[str]:
    """The variables of the vulnerabilities that the issuer's constraints trace
    to."""
    traced = _traced_vulnerabilities(snap, issuer)
    return frozenset(
        var for v in snap.vulnerabilities if v.id in traced for var in v.about
    )


def _named(flow: ControlFlow) -> frozenset[str]:
    """The recipient and the path entities of a flow; a placeholder names none."""
    recipient = () if isinstance(flow.recipient, Placeholder) else (flow.recipient,)
    path = () if isinstance(flow.via, Placeholder) else flow.via
    return frozenset((*recipient, *path))


def _path_variables(snap: Snapshot, action_id: str) -> frozenset[str]:
    """The variables of the entities that receive or carry the action."""
    named = frozenset().union(
        *(_named(f) for f in snap.control_flows if f.action == action_id)
    )
    return frozenset(v.id for v in snap.variables if v.subject in named)


def _belief_variables(snap: Snapshot, issuer: str | None) -> frozenset[str]:
    """The variables that any belief of the issuer represents."""
    return frozenset(
        var for b in snap.beliefs if b.holder == issuer for var in b.represents
    )


def context_variable_candidates(snap: Snapshot, action_id: str) -> tuple[str, ...]:
    """The candidate context variables of a control action, sorted.

    Only variables that the snapshot holds are candidates. Raises `KeyError`
    when `action_id` names no control action.
    """
    action = _action(snap, action_id)
    found = (
        _traced_variables(snap, action.issuer)
        | _path_variables(snap, action.id)
        | _belief_variables(snap, action.issuer)
    )
    return tuple(sorted(found & {v.id for v in snap.variables}))
