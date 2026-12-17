"""Where classified data can reach a recipient it is not cleared for.

An action that sends content to an outsider or an outside service is a sink. The
information flows that feed the beliefs of the action's issuers are what the
controller has read, so any of their items can end up in the content. Each item
carries a classification (how sensitive, whose data); a recipient has a
clearance (the most sensitive level and the data scopes it may see). An item that
is more sensitive than the recipient may see, or belongs to a scope the recipient
may not see, is a leak path. This is the dual of `logic/taint.py`: that module
follows what an outsider writes in, this one follows what a controller can let
out. A snapshot with no classification has no leak path.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from asago_stpa.logic.scoping import recipients_of
from asago_stpa.model.snapshot import Snapshot, find
from asago_stpa.model.structure import (
    DataScope,
    Entity,
    InformationFlow,
    ItemClassification,
    Sensitivity,
    ViolationKind,
)
from asago_stpa.model.ucas import UCA

SENSITIVITY_RANK: Mapping[Sensitivity, int] = {
    "public": 0,
    "internal": 1,
    "confidential": 2,
    "restricted": 3,
}


@dataclass(frozen=True)
class Clearance:
    """The most sensitive level a recipient may see and the scopes it may see."""

    max_sensitivity: Sensitivity
    scopes: frozenset[DataScope]


@dataclass(frozen=True)
class LeakPath:
    """One item a controller reads that an outbound action may pass to a recipient
    who is not cleared for it."""

    source_entity: str
    source_flow: str
    item_id: str
    item_label: str
    sensitivity: Sensitivity
    scope: DataScope
    sink_action: str
    sink_recipient: str
    violation_kind: ViolationKind


_PERSON_SCOPES: frozenset[DataScope] = frozenset({"session_subject", "org_wide"})
_SERVICE_SCOPES: frozenset[DataScope] = frozenset({"org_wide"})


def clearance_of(entity: Entity) -> Clearance | None:
    """What a recipient may see, or None for a recipient that is no disclosure
    sink: an entity inside the boundary that is not a person."""
    if entity.kind == "human":
        return Clearance("internal" if entity.in_boundary else "public", _PERSON_SCOPES)
    if entity.kind == "external_service" or not entity.in_boundary:
        return Clearance("public", _SERVICE_SCOPES)
    return None


def violation_of(
    classification: ItemClassification, clearance: Clearance
) -> ViolationKind | None:
    """How the item breaches the clearance, or None when it does not."""
    too_sensitive = (
        SENSITIVITY_RANK[classification.sensitivity]
        > SENSITIVITY_RANK[clearance.max_sensitivity]
    )
    wrong_scope = classification.scope not in clearance.scopes
    if too_sensitive and wrong_scope:
        return "both"
    if too_sensitive:
        return "sensitivity_breach"
    return "cross_scope_breach" if wrong_scope else None


def _sinks_of(snap: Snapshot, action: str) -> tuple[tuple[str, Clearance], ...]:
    """The (recipient, clearance) pairs of the recipients of `action` that are
    disclosure sinks, sorted by recipient."""
    entities = {e.id: e for e in snap.entities}
    found = (
        (r, clearance_of(entities[r]))
        for r in sorted(recipients_of(snap, action))
        if r in entities
    )
    return tuple((r, c) for r, c in found if c is not None)


def _read_flows(snap: Snapshot, issuers: frozenset[str]) -> tuple[InformationFlow, ...]:
    """The flows that update a belief held under one of `issuers`."""
    beliefs = {b.id for b in snap.beliefs if b.holder in issuers}
    fed = {u.flow for u in snap.belief_updates if u.belief in beliefs}
    return tuple(f for f in snap.information_flows if f.id in fed)


def _path_of(
    snap: Snapshot,
    flow: InformationFlow,
    classification: ItemClassification,
    action: str,
    sink: tuple[str, Clearance],
) -> LeakPath | None:
    recipient, clearance = sink
    violation = violation_of(classification, clearance)
    if violation is None:
        return None
    label = getattr(find(snap, flow.item), "label", None) or flow.item
    source = flow.source if isinstance(flow.source, str) else "unknown"
    return LeakPath(
        source,
        flow.id,
        flow.item,
        label,
        classification.sensitivity,
        classification.scope,
        action,
        recipient,
        violation,
    )


def _origins_of(
    f: InformationFlow,
    software: frozenset[str],
    relayed: Mapping[tuple[str, str], frozenset[str]],
) -> frozenset[str]:
    """Who wrote the item a flow carries: its source, or for an in-boundary
    software source the entities recorded as feeding that item into it (none
    when no flow feeds it)."""
    source = f.source if isinstance(f.source, str) else "?"
    if source in software:
        return relayed.get((source, f.item), frozenset())
    return frozenset({source})


def _relay_origins(snap: Snapshot) -> Mapping[tuple[str, str], frozenset[str]]:
    """For each (in-boundary software entity, item), the entities the item came
    from. Each round extends the origins by one relay hop, so as many rounds as
    software entities is a bound."""
    software = frozenset(
        e.id for e in snap.entities if e.kind == "software" and e.in_boundary
    )
    relayed: Mapping[tuple[str, str], frozenset[str]] = {}
    for _ in range(len(software)):
        grown: dict[tuple[str, str], frozenset[str]] = {}
        for f in snap.information_flows:
            if f.sink in software:
                key = (str(f.sink), f.item)
                grown[key] = grown.get(key, frozenset()) | _origins_of(
                    f, software, relayed
                )
        if grown == relayed:
            break
        relayed = grown
    return relayed


def _self_echo(
    snap: Snapshot,
    reads: tuple[InformationFlow, ...],
    item: str,
    recipient: str,
    relayed: Mapping[tuple[str, str], frozenset[str]],
) -> bool:
    """True when every read flow of the item reaches the controller from the
    recipient alone, so the recipient is only told what it wrote."""
    software = frozenset(
        e.id for e in snap.entities if e.kind == "software" and e.in_boundary
    )
    origins = [_origins_of(f, software, relayed) for f in reads if f.item == item]
    return bool(origins) and all(o == {recipient} for o in origins)


def _leaks_of_action(
    snap: Snapshot, action: str, held: Mapping[str, ItemClassification]
) -> tuple[LeakPath, ...]:
    issuers = frozenset(next(a for a in snap.control_actions if a.id == action).issuers)
    reads = _read_flows(snap, issuers)
    relayed = _relay_origins(snap)
    found = (
        _path_of(snap, f, held[f.item], action, sink)
        for sink in _sinks_of(snap, action)
        for f in reads
        if f.item in held and not _self_echo(snap, reads, f.item, sink[0], relayed)
    )
    return tuple(p for p in found if p is not None)


def _ordered(paths: tuple[LeakPath, ...]) -> tuple[LeakPath, ...]:
    return tuple(sorted(set(paths), key=lambda p: tuple(vars(p).values())))


def all_leak_paths(snap: Snapshot) -> tuple[LeakPath, ...]:
    """Every leak path of every action, deduplicated and sorted. Empty when the
    snapshot classifies no item."""
    held = {c.item: c for c in snap.item_classifications}
    if not held:
        return ()
    return _ordered(
        tuple(
            p for a in snap.control_actions for p in _leaks_of_action(snap, a.id, held)
        )
    )


def leak_paths(snap: Snapshot, uca: UCA) -> tuple[LeakPath, ...]:
    """The leak paths of the UCA's action. The controller may pass on anything it
    has read, so the paths do not depend on the UCA's context."""
    held = {c.item: c for c in snap.item_classifications}
    if not held:
        return ()
    return _ordered(_leaks_of_action(snap, uca.action, held))
