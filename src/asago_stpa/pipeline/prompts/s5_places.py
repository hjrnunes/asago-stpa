"""The records a Stage 5 prompt shows for one UCA, and the sentences they cite.

`scoped_places` is the list the model may name as a locus, cut to this UCA; the
validator still accepts every record of the snapshot. `cited_spans` collects the
sentences that govern the UCA, most important first, so a cap keeps the ones
that matter.
"""

from collections.abc import Iterable

from asago_stpa.model.base import Record
from asago_stpa.model.snapshot import Snapshot, find, get
from asago_stpa.model.ucas import UCA
from asago_stpa.pipeline.validators.s5 import beliefs_of, issuers_of, updates_of
from asago_stpa.pipeline.validators.s5 import untrusted_flows as _untrusted


def _holders(snap: Snapshot, uca: UCA) -> frozenset[str]:
    issuers = set(issuers_of(snap, uca))
    return frozenset(a.holder for a in snap.allocations if a.responsibility in issuers)


def _path(snap: Snapshot, uca: UCA) -> tuple[Record, ...]:
    return tuple(f for f in snap.control_flows if f.action == uca.action)


def _recipients(snap: Snapshot, uca: UCA) -> frozenset[str]:
    return frozenset(
        f.recipient for f in _path(snap, uca) if isinstance(f.recipient, str)
    )


def _duties(snap: Snapshot, uca: UCA) -> tuple[Record, ...]:
    issuers = set(issuers_of(snap, uca))
    return tuple(r for r in snap.responsibilities if r.id in issuers)


def _near(snap: Snapshot, held: frozenset[str]) -> tuple[Record, ...]:
    items = {f.item for f in snap.information_flows if f.sink in held}
    return tuple(
        f
        for f in snap.information_flows
        if f.sink in held or f.source in held or f.item in items
    )


def _reach(snap: Snapshot, uca: UCA) -> tuple[Record, ...]:
    """The flows into or out of the controller, and those that carry an item that
    reaches it (the mail an outside sender wrote, read from the mailbox)."""
    flows = (*_near(snap, _holders(snap, uca)), *_untrusted(snap, uca))
    return tuple({f.id: f for f in flows}.values())


def scoped_places(snap: Snapshot, uca: UCA) -> tuple[Record, ...]:
    """Every entity, then the action, its path, its duties, the beliefs and updates
    behind it, and the flows that reach the controller. A flow line names its item
    with its id, so no item line repeats it."""
    beliefs = beliefs_of(snap, uca)
    flows = _reach(snap, uca)
    return (
        *snap.entities,
        get(snap, uca.action),
        *_path(snap, uca),
        *_duties(snap, uca),
        *beliefs,
        *updates_of(snap, beliefs),
        *flows,
    )


def _vulnerability_records(snap: Snapshot, uca: UCA) -> tuple[Record, ...]:
    held = set(uca.vulnerabilities)
    return (
        *(v for v in snap.vulnerabilities if v.id in held),
        *(c for c in snap.system_constraints if held.intersection(c.vulnerabilities)),
    )


def _duty_rules(snap: Snapshot, uca: UCA) -> tuple[Record, ...]:
    issuers = set(issuers_of(snap, uca))
    return tuple(
        c for c in snap.responsibility_constraints if c.responsibility in issuers
    )


def _entities_named(snap: Snapshot, ids: Iterable[str]) -> tuple[Record, ...]:
    return tuple(r for i in sorted(set(ids)) if (r := find(snap, i)) is not None)


def source_records(
    snap: Snapshot, uca: UCA, claims: Iterable[Record]
) -> tuple[Record, ...]:
    """The records whose sentences govern the UCA, in the order of their weight."""
    beliefs = beliefs_of(snap, uca)
    return (
        get(snap, uca.action),
        *_duties(snap, uca),
        *_duty_rules(snap, uca),
        *_path(snap, uca),
        *_reach(snap, uca),
        *_entities_named(snap, (*_holders(snap, uca), *_recipients(snap, uca))),
        *beliefs,
        *updates_of(snap, beliefs),
        *claims,
        *_vulnerability_records(snap, uca),
    )


def cited_spans(records: Iterable[Record], limit: int) -> tuple[str, ...]:
    """The span ids the records cite, the first `limit` by weight, in id order."""
    ordered: dict[str, None] = {}
    for r in records:
        for e in getattr(r, "evidence", ()):
            if e.kind == "span":
                ordered.setdefault(e.ref)
    return tuple(sorted(list(ordered)[:limit]))
