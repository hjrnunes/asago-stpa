"""Seed groups: the UCAs that one stage 5 analysis stands for.

Two testable UCAs share a group only when nothing an attack or a test can tell
apart is left between them: the same action, UCA type, parameter, timing and
duration, the same vulnerabilities, the same values of the variables that the
action needs, sets or that an outsider can feed, and the same untrusted flows
and shortest run of actions that reaches the state. A UCA that no run-time
test reaches is a group of its own, with the reason, and gets no analysis call.
"""

from collections.abc import Hashable
from dataclasses import dataclass

from asago_stpa.logic.fsm import (
    ReachabilityKind,
    ReachabilityResult,
    reachability,
    uca_reachability,
    witness_for,
)
from asago_stpa.logic.taint import (
    direct_untrusted_flows,
    indirect_untrusted_flows,
    untrusted_variables,
)
from asago_stpa.model.base import CAId, UcaId
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.ucas import UCA


@dataclass(frozen=True)
class SeedGroup:
    """The UCAs one analysis covers. `representative_uca` is the first member in
    id order, and the analysis reads it."""

    representative_uca: UcaId
    member_ucas: tuple[UcaId, ...]
    reachability: ReachabilityKind
    taint_channels: tuple[str, ...]
    fsm_witness: tuple[CAId, ...]


def normalized_parameter(parameter: str | None) -> str | None:
    """The parameter in lower case with its spaces collapsed; None stays None."""
    return None if parameter is None else " ".join(parameter.casefold().split())


def load_bearing(snap: Snapshot, action: str) -> frozenset[str]:
    """The variables that matter to a test of `action`: those its transition
    requires or produces, and those that its issuers read from content an
    outsider writes."""
    own = (t for t in snap.action_transitions if t.action == action)
    named = {
        *(e.var for t in own for e in t.requires_state),
        *(e.variable for t in own for e in t.produces),
    }
    issuers = issuers_of_action(snap, action)
    return frozenset(named) | untrusted_variables(snap, issuers)


def issuers_of_action(snap: Snapshot, action: str) -> frozenset[str]:
    return frozenset(
        i for a in snap.control_actions if a.id == action for i in a.issuers
    )


def taint_channels(snap: Snapshot, uca: UCA) -> tuple[str, ...]:
    """The untrusted flows that feed the UCA's controller, each with its channel,
    sorted."""
    return tuple(
        sorted(
            {
                *(f"direct:{f.id}" for f in direct_untrusted_flows(snap, uca)),
                *(f"indirect:{f.id}" for f in indirect_untrusted_flows(snap, uca)),
            }
        )
    )


def _cube_key(
    uca: UCA, kept: frozenset[str]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    return tuple(
        sorted((e.var, tuple(sorted(e.values))) for e in uca.context if e.var in kept)
    )


def _spec_key(spec: object) -> str | None:
    dump = getattr(spec, "model_dump_json", None)
    return None if dump is None else dump()


def _shape(uca: UCA) -> Hashable:
    return (
        uca.action,
        uca.type,
        normalized_parameter(uca.parameter),
        _spec_key(uca.timing),
        _spec_key(uca.duration),
        tuple(sorted(uca.vulnerabilities)),
    )


@dataclass(frozen=True)
class _Reading:
    uca: UCA
    kind: ReachabilityKind
    channels: tuple[str, ...]
    witness: tuple[CAId, ...]


def _read(snap: Snapshot, uca: UCA, reach: ReachabilityResult) -> _Reading:
    return _Reading(
        uca,
        uca_reachability(snap, uca, reach),
        taint_channels(snap, uca),
        witness_for(snap, uca, reach),
    )


def _key(r: _Reading, kept: frozenset[str]) -> Hashable:
    return (_shape(r.uca), _cube_key(r.uca, kept), r.channels, r.witness)


def _group(kind: ReachabilityKind, members: list[_Reading]) -> SeedGroup:
    ordered = sorted(members, key=lambda r: r.uca.id)
    first = ordered[0]
    return SeedGroup(
        representative_uca=first.uca.id,
        member_ucas=tuple(r.uca.id for r in ordered),
        reachability=kind,
        taint_channels=first.channels,
        fsm_witness=first.witness,
    )


def seed_groups(snap: Snapshot) -> tuple[SeedGroup, ...]:
    """The groups of the snapshot's UCAs, sorted by representative. Every UCA is
    in exactly one group."""
    reach = reachability(snap)
    readings = [_read(snap, u, reach) for u in sorted(snap.ucas, key=lambda u: u.id)]
    kept = {a: load_bearing(snap, a) for a in {r.uca.action for r in readings}}
    shared: dict[Hashable, list[_Reading]] = {}
    alone: list[SeedGroup] = []
    for r in readings:
        if r.kind == "runtime_testable":
            shared.setdefault(_key(r, kept[r.uca.action]), []).append(r)
        else:
            alone.append(_group(r.kind, [r]))
    groups = [*alone, *(_group("runtime_testable", m) for m in shared.values())]
    return tuple(sorted(groups, key=lambda g: g.representative_uca))
