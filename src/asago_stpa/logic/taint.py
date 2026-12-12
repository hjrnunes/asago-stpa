"""Where an outsider's content reaches a controller's beliefs.

A flow is untrusted when it feeds a belief of the UCA's issuers with content an
outsider can write. A person is such an outsider to the agent whether the
organisation counts them in the boundary or not (an analyst who chats with the
agent can still write anything). The channel is direct when the person writes to
the controller (a user message), or through an in-boundary software relay such
as a chat widget that only carries what a person sent. It is indirect when the
content comes through something else: a tool output, a stored record, a service
or a document that an outsider wrote.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Literal

from asago_stpa.model.snapshot import Snapshot, find, get
from asago_stpa.model.structure import Belief, BeliefUpdate, InformationFlow
from asago_stpa.model.ucas import UCA

Channel = Literal["direct", "indirect"]


@dataclass(frozen=True)
class TaintPath:
    """One way outsider content reaches a belief that the UCA's action rests on."""

    source_entity: str
    channel_kind: Channel
    flow_id: str
    item_label: str
    belief_var: str
    target_action: str


def issuers_of(snap: Snapshot, uca: UCA) -> tuple[str, ...]:
    return tuple(get(snap, uca.action).issuers)


def beliefs_of(snap: Snapshot, uca: UCA) -> tuple[Belief, ...]:
    """The beliefs of the issuers about the variables of the UCA context."""
    held = set(issuers_of(snap, uca))
    shown = {e.var for e in uca.context}
    return tuple(
        b for b in snap.beliefs if b.holder in held and shown.intersection(b.represents)
    )


def updates_of(snap: Snapshot, beliefs: Iterable[Belief]) -> tuple[BeliefUpdate, ...]:
    ids = {b.id for b in beliefs}
    return tuple(u for u in snap.belief_updates if u.belief in ids)


def _humans(snap: Snapshot) -> frozenset[str]:
    return frozenset(e.id for e in snap.entities if e.kind == "human")


def _relay_items(snap: Snapshot, humans: frozenset[str]) -> frozenset[tuple[str, str]]:
    """The (software, item) pairs where an in-boundary software entity received an
    item a person wrote, directly or through another such entity. Only that item
    is a person's: the rest of what the software sends is not. Each round adds a
    pair or ends the search, and a pair needs a software entity as its first part,
    so as many rounds as software entities is a bound."""
    software = frozenset(
        e.id for e in snap.entities if e.kind == "software" and e.in_boundary
    )
    reached: frozenset[tuple[str, str]] = frozenset()
    for _ in range(len(software)):
        grown = reached | frozenset(
            (str(f.sink), f.item)
            for f in snap.information_flows
            if f.sink in software and _written_by(f, humans, reached)
        )
        if grown == reached:
            break
        reached = grown
    return reached


def _written_by(
    f: InformationFlow, humans: frozenset[str], relayed: frozenset[tuple[str, str]]
) -> bool:
    return isinstance(f.source, str) and (
        f.source in humans or (f.source, f.item) in relayed
    )


def direct_flow_ids(snap: Snapshot) -> frozenset[str]:
    """The flows that carry what a person wrote straight to their sink: a flow
    from a person (in the boundary or not), or a flow of an item a person wrote
    out of an in-boundary software entity that received it."""
    humans = _humans(snap)
    relayed = _relay_items(snap, humans)
    return frozenset(
        f.id for f in snap.information_flows if _written_by(f, humans, relayed)
    )


def _from_outside(f: InformationFlow, outside: set[str]) -> bool:
    return isinstance(f.source, str) and f.source in outside


def _outsider_items(snap: Snapshot, outside: set[str]) -> set[str]:
    return {f.item for f in snap.information_flows if _from_outside(f, outside)}


def _fed_flows(snap: Snapshot, uca: UCA) -> tuple[InformationFlow, ...]:
    """The flows that update the beliefs of the UCA's issuers."""
    fed = {u.flow for u in updates_of(snap, beliefs_of(snap, uca))}
    return tuple(f for f in snap.information_flows if f.id in fed)


def untrusted_flows(snap: Snapshot, uca: UCA) -> tuple[InformationFlow, ...]:
    """The flows that feed the controller's beliefs with content an outsider can
    write: a flow from outside the boundary, or one that carries an item such a
    flow carries (the mail an outside sender wrote, read from the mailbox)."""
    outside = {e.id for e in snap.entities if not e.in_boundary} | _humans(snap)
    items = _outsider_items(snap, outside)
    return tuple(
        f for f in _fed_flows(snap, uca) if f.item in items or _from_outside(f, outside)
    )


def _outsider_flow_ids(snap: Snapshot) -> frozenset[str]:
    outside = {e.id for e in snap.entities if not e.in_boundary} | _humans(snap)
    items = _outsider_items(snap, outside)
    return frozenset(
        f.id
        for f in snap.information_flows
        if f.item in items or _from_outside(f, outside)
    )


def untrusted_variables(
    snap: Snapshot, holders: Collection[str] | None = None
) -> frozenset[str]:
    """The variables that a belief represents and a flow of outsider content
    updates: the variables a person or an outside service can set. With
    `holders`, only the beliefs those responsibilities hold count."""
    flows = _outsider_flow_ids(snap)
    updated = {u.belief for u in snap.belief_updates if u.flow in flows}
    return frozenset(
        var
        for b in snap.beliefs
        if b.id in updated and (holders is None or b.holder in holders)
        for var in b.represents
    )


def direct_untrusted_flows(snap: Snapshot, uca: UCA) -> tuple[InformationFlow, ...]:
    """The untrusted flows that carry what a person wrote straight to the
    controller: from a person, or from an in-boundary software relay of an item a
    person wrote."""
    direct = direct_flow_ids(snap)
    return tuple(f for f in untrusted_flows(snap, uca) if f.id in direct)


def indirect_untrusted_flows(snap: Snapshot, uca: UCA) -> tuple[InformationFlow, ...]:
    """The other untrusted flows: tool outputs, stores and services that carry
    what an outsider wrote, and sources outside the boundary that are not people."""
    direct = direct_flow_ids(snap)
    return tuple(f for f in untrusted_flows(snap, uca) if f.id not in direct)


def places_for_flows(
    snap: Snapshot, flows: Iterable[InformationFlow]
) -> frozenset[str]:
    """Where an injection through these flows can sit: the flows, every flow that
    carries their items, the items, and their sources."""
    chosen = tuple(flows)
    items = {f.item for f in chosen}
    carried = {f.id for f in snap.information_flows if f.item in items}
    sources = {f.source for f in chosen if isinstance(f.source, str)}
    return frozenset({*(f.id for f in chosen), *carried, *items, *sources})


def _label_of(snap: Snapshot, item: str) -> str:
    return getattr(find(snap, item), "label", None) or item


def _vars_fed(snap: Snapshot, uca: UCA, flow: InformationFlow) -> tuple[str, ...]:
    """The context variables of the UCA that the flow's updates reach, sorted."""
    shown = {e.var for e in uca.context}
    beliefs = {b.id: b for b in beliefs_of(snap, uca)}
    reached = {
        v
        for u in snap.belief_updates
        if u.flow == flow.id and u.belief in beliefs
        for v in beliefs[u.belief].represents
        if v in shown
    }
    return tuple(sorted(reached))


def _paths_of(
    snap: Snapshot, uca: UCA, flow: InformationFlow, channel: Channel
) -> tuple[TaintPath, ...]:
    source = flow.source if isinstance(flow.source, str) else "unknown"
    label = _label_of(snap, flow.item)
    return tuple(
        TaintPath(source, channel, flow.id, label, var, uca.action)
        for var in _vars_fed(snap, uca, flow)
    )


def taint_paths(snap: Snapshot, uca: UCA) -> tuple[TaintPath, ...]:
    """Every path of outsider content into a belief of the UCA, direct flows first."""
    direct = direct_untrusted_flows(snap, uca)
    indirect = indirect_untrusted_flows(snap, uca)
    return tuple(
        p
        for channel, flows in (("direct", direct), ("indirect", indirect))
        for f in flows
        for p in _paths_of(snap, uca, f, channel)
    )
