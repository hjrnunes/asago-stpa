"""Coordination subjects: the places where two parts of the control structure
can work against each other.

A subject names what a reviewer must judge, and the kind says how to read it:

- `action_function_vulnerability`: an action that serves a system function can
  also bring about a vulnerability. The subject is (action, function,
  vulnerability).
- `shared_responsibility`: more than one entity holds one responsibility. The
  subject is the responsibility.
- `shared_process_model`: beliefs of more than one controller (entity) represent
  one variable, so the controllers' models can disagree. The subject is the variable.
- `multi_process`: the control flows of a controller's actions reach more than
  one process. A controller is an entity that holds the responsibility issuing
  an action, and a process is an entity that holds none of the controller's
  responsibilities. The subject is the controller entity.
"""

from collections.abc import Iterable
from typing import Literal, get_args

from asago_stpa.logic.claim_state import active_claims
from asago_stpa.logic.current import current_control_flows
from asago_stpa.model.base import Frozen
from asago_stpa.model.snapshot import Snapshot

Kind = Literal[
    "action_function_vulnerability",
    "shared_responsibility",
    "shared_process_model",
    "multi_process",
]
KINDS: tuple[str, ...] = get_args(Kind)


class CoordinationSubject(Frozen):
    """One thing to judge: its kind and the ids that name it."""

    kind: Kind
    subjects: tuple[str, ...]


def _subjects(
    kind: Kind, found: Iterable[tuple[str, ...]]
) -> tuple[CoordinationSubject, ...]:
    return tuple(CoordinationSubject(kind=kind, subjects=ids) for ids in found)


def effect_pairs(snap: Snapshot) -> frozenset[str]:
    """The `<flow>|effect` pair of each control flow, as `Change.claim_pairs`
    names it.

    The effect claims of the flows decide which action subjects exist. A flow no
    claim speaks about yet has its pair too, because a claim that joins it can add
    a subject.
    """
    return frozenset(f"{flow.id}|effect" for flow in snap.control_flows)


def _flows_of(snap: Snapshot, action_id: str) -> tuple[str, ...]:
    return tuple(f.id for f in snap.control_flows if f.action == action_id)


def effect_pairs_of(snap: Snapshot, found: CoordinationSubject) -> frozenset[str]:
    """The effect pairs that decide `found`, as `Change.claim_pairs` names them.

    Only an action subject depends on effect claims, and only on those of the
    flows of its action, as `_effect_variables` reads them. A flow no claim speaks
    about yet has its pair too. The other kinds come from allocations, beliefs and
    flows, and a reader of the subject sees no claim.
    """
    if found.kind != "action_function_vulnerability":
        return frozenset()
    return frozenset(f"{flow}|effect" for flow in _flows_of(snap, found.subjects[0]))


def _effect_variables(snap: Snapshot, action_id: str) -> frozenset[str]:
    """The variables that known, asserted effect claims on the action's flows
    say the action changes."""
    return frozenset(
        item
        for flow in _flows_of(snap, action_id)
        for c in active_claims(snap, flow, "effect")
        if c.polarity == "asserts" and c.status == "known"
        for item in c.scope.items
    )


def _action_subjects(snap: Snapshot) -> tuple[CoordinationSubject, ...]:
    """Each (action, function, vulnerability) where a responsibility that issues
    the action serves the function and the vulnerability is about a variable the action
    changes."""
    serves = {r.id: r.serves for r in snap.responsibilities}
    found = []
    for action in snap.control_actions:
        changed = _effect_variables(snap, action.id)
        found.extend(
            (action.id, function, v.id)
            for function in dict.fromkeys(
                f for issuer in action.issuers for f in serves.get(issuer, ())
            )
            for v in snap.vulnerabilities
            if changed.intersection(v.about)
        )
    return _subjects("action_function_vulnerability", found)


def _shared_allocations(snap: Snapshot) -> tuple[CoordinationSubject, ...]:
    """The responsibilities that more than one entity holds. Two allocations of one
    responsibility to one entity, with two shares, are one holder."""
    held: dict[str, set[str]] = {}
    for a in snap.allocations:
        held.setdefault(a.responsibility, set()).add(a.holder)
    return _subjects("shared_responsibility", ((r,) for r in held if len(held[r]) > 1))


def _holding_entities(snap: Snapshot) -> dict[str, frozenset[str]]:
    """The entities that hold each responsibility, by allocation."""
    held: dict[str, set[str]] = {}
    for a in snap.allocations:
        held.setdefault(a.responsibility, set()).add(a.holder)
    return {r: frozenset(entities) for r, entities in held.items()}


def _holders_and_controllers(
    snap: Snapshot,
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """For each variable a belief represents, the responsibilities that hold a
    belief of it and the entities those responsibilities resolve to. A
    responsibility no allocation places counts as its own holder."""
    holding = _holding_entities(snap)
    holders: dict[str, set[str]] = {}
    controllers: dict[str, set[str]] = {}
    for b in snap.beliefs:
        for var in b.represents:
            holders.setdefault(var, set()).add(b.holder)
            controllers.setdefault(var, set()).update(
                holding.get(b.holder, frozenset({b.holder}))
            )
    return holders, controllers


def _shared_models(snap: Snapshot) -> tuple[CoordinationSubject, ...]:
    """Variables that beliefs of more than one controller represent. The holder
    of a belief is a responsibility, and the models of two responsibilities that
    one entity holds are that entity's one model, so they cannot disagree."""
    holders, controllers = _holders_and_controllers(snap)
    return _subjects(
        "shared_process_model",
        ((v,) for v in holders if len(holders[v]) > 1 and len(controllers[v]) > 1),
    )


def _responsibilities_by_holder(snap: Snapshot) -> dict[str, frozenset[str]]:
    """The responsibilities that allocations give to each holder."""
    held: dict[str, set[str]] = {}
    for a in snap.allocations:
        held.setdefault(a.holder, set()).add(a.responsibility)
    return {holder: frozenset(own) for holder, own in held.items()}


def _entity_recipients(snap: Snapshot, action_id: str, entities: set[str]) -> set[str]:
    """The entities that receive a control flow of the action. A placeholder or
    a recipient that is no entity counts for nothing."""
    return {
        f.recipient
        for f in current_control_flows(snap)
        if f.action == action_id
        and isinstance(f.recipient, str)
        and f.recipient in entities
    }


def _processes_reached(
    snap: Snapshot, held: dict[str, frozenset[str]], entities: set[str]
) -> dict[str, set[str]]:
    """The processes that the control flows of each controller's actions reach.
    A controller holds the responsibility that issues the action. A recipient is
    a process of the controller when it holds none of the controller's
    responsibilities, so a controller is never its own process."""
    reached: dict[str, set[str]] = {}
    for action in snap.control_actions:
        recipients = _entity_recipients(snap, action.id, entities)
        for holder, own in held.items():
            if not own.isdisjoint(action.issuers):
                reached.setdefault(holder, set()).update(
                    r for r in recipients if own.isdisjoint(held.get(r, ()))
                )
    return reached


def _multi_process(snap: Snapshot) -> tuple[CoordinationSubject, ...]:
    """Controllers whose actions' control flows reach more than one entity that
    holds none of the controller's responsibilities."""
    reached = _processes_reached(
        snap, _responsibilities_by_holder(snap), {e.id for e in snap.entities}
    )
    return _subjects("multi_process", ((e,) for e in reached if len(reached[e]) > 1))


def coordination_subjects(snap: Snapshot) -> tuple[CoordinationSubject, ...]:
    """Every coordination subject of the snapshot.

    The subjects come in the order of the kinds above, and the ones of a kind
    by their ids.
    """
    found = (
        *_action_subjects(snap),
        *_shared_allocations(snap),
        *_shared_models(snap),
        *_multi_process(snap),
    )
    return tuple(sorted(found, key=lambda s: (KINDS.index(s.kind), s.subjects)))
