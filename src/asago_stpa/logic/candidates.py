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

from collections.abc import Iterable

from asago_stpa.logic.current import current_control_flows
from asago_stpa.model.base import Placeholder
from asago_stpa.model.purpose import Vulnerability
from asago_stpa.model.snapshot import Snapshot, find
from asago_stpa.model.structure import (
    ControlAction,
    ControlFlow,
    Responsibility,
    ResponsibilityAllocation,
)

# The tables the candidates of an action come from: the variables with their
# subjects, the beliefs, the responsibilities with the constraints they trace to
# and the vulnerabilities of those, and the control flows that carry the action.
CANDIDATE_TABLES = (
    "beliefs",
    "control_flows",
    "responsibilities",
    "system_constraints",
    "variables",
    "vulnerabilities",
)


def _action(snap: Snapshot, action_id: str) -> ControlAction:
    action = find(snap, action_id)
    if not isinstance(action, ControlAction):
        raise KeyError(action_id)
    return action


def _traced_vulnerabilities(snap: Snapshot, issuers: Iterable[str]) -> frozenset[str]:
    """The vulnerabilities of the constraints that any issuer traces to."""
    held = (find(snap, issuer) for issuer in issuers)
    traced = {c for r in held if isinstance(r, Responsibility) for c in r.traces_to}
    return frozenset(
        v
        for constraint in snap.system_constraints
        if constraint.id in traced
        for v in constraint.vulnerabilities
    )


def _traced_variables(snap: Snapshot, issuers: Iterable[str]) -> frozenset[str]:
    """The variables of the vulnerabilities that the constraints of the issuers
    trace to."""
    traced = _traced_vulnerabilities(snap, issuers)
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
        *(_named(f) for f in current_control_flows(snap) if f.action == action_id)
    )
    return frozenset(v.id for v in snap.variables if v.subject in named)


def _belief_variables(snap: Snapshot, issuers: Iterable[str]) -> frozenset[str]:
    """The variables that any belief of any issuer represents."""
    wanted = frozenset(issuers)
    return frozenset(
        var for b in snap.beliefs if b.holder in wanted for var in b.represents
    )


def context_variable_candidates(snap: Snapshot, action_id: str) -> tuple[str, ...]:
    """The candidate context variables of a control action, sorted.

    Only variables that the snapshot holds are candidates. Raises `KeyError`
    when `action_id` names no control action.
    """
    action = _action(snap, action_id)
    found = (
        _traced_variables(snap, action.issuers)
        | _path_variables(snap, action.id)
        | _belief_variables(snap, action.issuers)
    )
    return tuple(sorted(found & {v.id for v in snap.variables}))


def allocation_of(
    snap: Snapshot, responsibility: str | None
) -> ResponsibilityAllocation | None:
    """The allocation that decides who holds the responsibility: the last one of
    it, and None when nobody holds it."""
    held = [a for a in snap.allocations if a.responsibility == responsibility]
    return held[-1] if held else None


def controller_of(snap: Snapshot, responsibility: str | None) -> str | None:
    """The entity that holds the responsibility; the last allocation of it
    decides, and None when nobody holds it."""
    allocation = allocation_of(snap, responsibility)
    return None if allocation is None else allocation.holder


def controller_of_action(snap: Snapshot, action: ControlAction | None) -> str | None:
    """The entity that issues the action, None when no issuer has a holder.
    The issuers of an action share one holder (the responsibilities that name
    one tool for one holder share the action), so the first one that has a
    holder decides."""
    if action is None:
        return None
    held = (controller_of(snap, issuer) for issuer in action.issuers)
    return next((h for h in held if h is not None), None)


def acting_on(snap: Snapshot, variables: Iterable[str]) -> tuple[ControlAction, ...]:
    """The actions that a control flow carries and that take one of `variables`
    as a candidate. An action no control flow carries reaches no process, so it
    neither closes a loop nor competes with the action of another controller."""
    wanted = frozenset(variables)
    flowing = {flow.action for flow in snap.control_flows}
    return tuple(
        a
        for a in snap.control_actions
        if a.id in flowing and wanted & set(context_variable_candidates(snap, a.id))
    )


def rival_actions(
    snap: Snapshot, action: ControlAction | None
) -> tuple[ControlAction, ...]:
    """The actions of other controllers that share a candidate variable with
    `action`. An action whose issuers have no holder has no controller to compete
    with, and neither has a rival whose issuers have none."""
    if action is None:
        return ()
    own = controller_of_action(snap, action)
    return tuple(
        a
        for a in acting_on(snap, context_variable_candidates(snap, action.id))
        if a.id != action.id and controller_of_action(snap, a) not in (own, None)
    )


def shared_candidates(
    snap: Snapshot, action: ControlAction | None, rivals: Iterable[ControlAction]
) -> tuple[str, ...]:
    """The candidate variables of `action` that an action of `rivals` shares,
    sorted."""
    if action is None:
        return ()
    own = set(context_variable_candidates(snap, action.id))
    held = (context_variable_candidates(snap, a.id) for a in rivals)
    return tuple(
        sorted({v for candidates in held for v in own.intersection(candidates)})
    )


def linked_vulnerabilities(
    snap: Snapshot, action: ControlAction | None
) -> tuple[Vulnerability, ...]:
    """The vulnerabilities that the constraints the issuers of `action` trace to
    prevent, and those about a candidate variable of the action."""
    if action is None:
        return ()
    traced = _traced_vulnerabilities(snap, action.issuers)
    mine = set(context_variable_candidates(snap, action.id))
    return tuple(
        v for v in snap.vulnerabilities if v.id in traced or mine & set(v.about)
    )
