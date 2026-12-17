"""Claim states, the conflict lifecycle and resolutions.

Only active claims take part. A claim is no longer active once a resolution
superseded or withdrew it, or once a later answer to the question that made it
replaced its answer: the latest answer of a question defines the claims that
stand, and the claims of the answers before it are history. Known claims on one
subject and attribute form a graph whose edges are incompatible pairs; each
connected group of two or more is one conflict. A conflict is open while its
claims are still such a group, resolved once a resolution names it, and
historical when the group has changed.
A conflict never picks a winner: its claims stay active, and the pair has the
state `conflicting`, until a person resolves it.
"""

from collections.abc import Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import Literal

from pydantic import ValidationError

from asago_stpa.ids import next_ids, prefix_of
from asago_stpa.logic.compatibility import (
    expanded_overlap,
    incompatibility,
    shared_domain,
)
from asago_stpa.logic.current import history_claims
from asago_stpa.logic.graph import connected_components
from asago_stpa.memo import per_object
from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.claims import (
    Claim,
    ClaimConflict,
    ClaimResolution,
    ClaimState,
    Standing,
)
from asago_stpa.model.snapshot import Snapshot, find, with_added

ConflictState = Literal["open", "resolved", "historical"]
PayloadState = Literal["known", "unknown", "not_assessable"]

# When one group of claims clashes by several rules, the first listed names it.
RULE_PRECEDENCE: tuple[str, ...] = ("polarity", "exhaustive", "single_valued")


def conflict_rule(rules: Iterable[str]) -> str:
    """The rule that names a conflict whose edges clash by `rules`."""
    found = set(rules)
    for rule in RULE_PRECEDENCE:
        if rule in found:
            return rule
    raise ValueError(f"no conflict rule among {sorted(found)}")


def incompatible_edges(
    claims: Sequence[Claim], domain: frozenset[str]
) -> tuple[tuple[str, str, str], ...]:
    """Each incompatible pair of `claims` as (claim id, claim id, rule)."""
    edges = []
    for i, first in enumerate(claims):
        for second in claims[i + 1 :]:
            rule = incompatibility(first, second, domain)
            if rule is not None:
                edges.append((first.id, second.id, rule))
    return tuple(edges)


def payload_state(claims: Sequence[Claim]) -> PayloadState:
    """What the claims' own payloads say when no conflict applies.

    One known claim makes the pair known. Otherwise the pair is not assessable
    only when every claim says so; any other mix, or no claim, is unknown.
    """
    statuses = {c.status for c in claims}
    if "known" in statuses:
        return "known"
    if statuses == {"not_assessable"}:
        return "not_assessable"
    return "unknown"


# Standings.


def _effects(res: ClaimResolution) -> tuple[tuple[str, Standing], ...]:
    """The standing a resolution gives the claims of its conflict, if not active."""
    kept = res.keep if res.outcome == "keep" else ()
    standing: Standing = "withdrawn" if res.outcome == "withdraw" else "superseded"
    return tuple((c, standing) for c, _ in res.against if c not in kept)


@per_object
def standings(snap: Snapshot) -> tuple[tuple[str, Standing], ...]:
    """Each claim id with its standing, in snapshot order.

    A claim is active unless a resolution superseded or withdrew it, or a later
    answer to the question that made it replaced its answer, which makes it
    superseded. A resolution's outcome wins over the replaced answer.
    """
    changed = dict(effect for res in snap.claim_resolutions for effect in _effects(res))
    replaced = history_claims(snap)
    return tuple(
        (c.id, changed.get(c.id, "superseded" if c.id in replaced else "active"))
        for c in snap.claims
    )


@per_object
def _standing_of(snap: Snapshot) -> Mapping[str, Standing]:
    return MappingProxyType(dict(standings(snap)))


def _on_pair(snap: Snapshot, subject: str, attribute: str) -> tuple[Claim, ...]:
    return tuple(
        c for c in snap.claims if c.subject == subject and c.attribute == attribute
    )


def active_claims(snap: Snapshot, subject: str, attribute: str) -> tuple[Claim, ...]:
    """The active claims on one subject and attribute, in snapshot order."""
    standing = _standing_of(snap)
    return tuple(
        c for c in _on_pair(snap, subject, attribute) if standing[c.id] == "active"
    )


# Conflicts.


def _domain(attribute: str, claims: Sequence[Claim]) -> frozenset[str]:
    """The items an exhaustive claim among `claims` speaks about."""
    return shared_domain(attribute, claims, None)


def components(
    snap: Snapshot, subject: str, attribute: str
) -> tuple[frozenset[str], ...]:
    """The groups of active claims on the pair that clash, as claim ids.

    A group joins two or more claims linked by incompatible pairs. Groups are
    sorted by their smallest claim id.
    """
    claims = active_claims(snap, subject, attribute)
    edges = incompatible_edges(claims, _domain(attribute, claims))
    return connected_components(
        [c.id for c in claims], [(first, second) for first, second, _ in edges]
    )


def _current_groups(
    snap: Snapshot, subject: str, attribute: str
) -> tuple[frozenset[tuple[str, int]], ...]:
    """The current groups, each claim with its revision."""
    revisions = {c.id: c.rev for c in active_claims(snap, subject, attribute)}
    return tuple(
        frozenset((claim_id, revisions[claim_id]) for claim_id in group)
        for group in components(snap, subject, attribute)
    )


def conflict_state(snap: Snapshot, c: ClaimConflict) -> ConflictState:
    """Whether a conflict is open, resolved or historical.

    A resolution that names the conflict resolves it. Otherwise it is open
    as long as its claims, with their revisions, are still one of the current
    groups, and historical once they are not.
    """
    if any(res.conflict == c.id for res in snap.claim_resolutions):
        return "resolved"
    if frozenset(c.claims) in _current_groups(snap, c.subject, c.attribute):
        return "open"
    return "historical"


def open_conflicts(snap: Snapshot) -> tuple[ClaimConflict, ...]:
    """The recorded conflicts that are still open, in snapshot order."""
    return tuple(c for c in snap.claim_conflicts if conflict_state(snap, c) == "open")


def _open_ids(snap: Snapshot, subject: str, attribute: str) -> tuple[str, ...]:
    return tuple(
        c.id
        for c in open_conflicts(snap)
        if (c.subject, c.attribute) == (subject, attribute)
    )


def claim_state(snap: Snapshot, subject: str, attribute: str) -> ClaimState:
    """What the active claims on one subject and attribute add up to.

    The pair is `conflicting` while an open conflict covers it.
    """
    claims = active_claims(snap, subject, attribute)
    active = {c.id for c in claims}
    open_ids = _open_ids(snap, subject, attribute)
    return ClaimState(
        subject=subject,
        attribute=attribute,
        status="conflicting" if open_ids else payload_state(claims),
        claims=tuple(c.id for c in claims),
        history=tuple(
            c.id for c in _on_pair(snap, subject, attribute) if c.id not in active
        ),
        conflicts=open_ids,
    )


def _conflict_of(snap: Snapshot, conflict_id: str) -> ClaimConflict | None:
    record = find(snap, conflict_id)
    return record if isinstance(record, ClaimConflict) else None


def _new_conflict(
    snap: Snapshot,
    conflict_id: str,
    subject: str,
    attribute: str,
    members: frozenset[tuple[str, int]],
) -> ClaimConflict:
    member_ids = {claim_id for claim_id, _ in members}
    claims = tuple(
        c for c in active_claims(snap, subject, attribute) if c.id in member_ids
    )
    domain = _domain(attribute, claims)
    edges = incompatible_edges(claims, domain)
    return ClaimConflict(
        id=conflict_id,
        subject=subject,
        attribute=attribute,
        claims=tuple(sorted(members)),
        overlap=expanded_overlap(claims, domain),
        rule=conflict_rule(rule for _, _, rule in edges),
    )


def _unrecorded_groups(
    snap: Snapshot,
) -> tuple[tuple[str, str, frozenset[str]], ...]:
    """The current groups, as subject, attribute and members, that no open
    conflict records, in the order of their subject and attribute."""
    recorded = {frozenset(c.claims) for c in open_conflicts(snap)}
    pairs = sorted({(c.subject, c.attribute) for c in snap.claims})
    return tuple(
        (subject, attribute, members)
        for subject, attribute in pairs
        for members in _current_groups(snap, subject, attribute)
        if members not in recorded
    )


def find_conflicts(snap: Snapshot) -> tuple[ClaimConflict, ...]:
    """One new conflict for each current group that no open conflict records.

    Ids follow the highest recorded conflict id. Groups come in the order of
    their subject and attribute, then of their smallest claim.
    """
    pending = _unrecorded_groups(snap)
    ids = next_ids(
        (c.id for c in snap.claim_conflicts),
        prefix_of("ClaimConflict"),
        len(pending),
    )
    return tuple(_new_conflict(snap, ids[i], *group) for i, group in enumerate(pending))


# Resolutions.


def conflict_not_open(snap: Snapshot, res: ClaimResolution) -> tuple[str, ...]:
    """A problem unless the resolution's conflict is open."""
    conflict = _held_conflict(snap, res)
    state = conflict_state(snap, conflict)
    if state == "open":
        return ()
    return (f"{conflict.id}: the conflict is {state}, not open",)


def _held_conflict(snap: Snapshot, res: ClaimResolution) -> ClaimConflict:
    conflict = _conflict_of(snap, res.conflict)
    if conflict is None:
        raise KeyError(res.conflict)
    return conflict


def against_mismatch(snap: Snapshot, res: ClaimResolution) -> tuple[str, ...]:
    """Problems where `against` differs from the conflict's claims and revisions."""
    conflict = _held_conflict(snap, res)
    held = dict(conflict.claims)
    named = dict(res.against)
    problems = [
        f"{conflict.id}: against has {claim_id} at revision {rev}, "
        f"but the conflict holds revision {held[claim_id]}"
        for claim_id, rev in res.against
        if claim_id in held and held[claim_id] != rev
    ]
    different = sorted(held.keys() ^ named.keys())
    if different:
        problems.append(
            f"{conflict.id}: against and the conflict name different claims: "
            + ", ".join(different)
        )
    return tuple(problems)


def keep_outside_conflict(res: ClaimResolution) -> tuple[str, ...]:
    """A problem for each kept claim that `against` does not name.

    A kept id the conflict does not hold keeps nothing, so every claim of the
    conflict would be superseded and the pair left with no active claim. Each
    id is reported once, in sorted order.
    """
    named = {claim_id for claim_id, _ in res.against}
    return tuple(
        f"{res.conflict}: keep names {claim_id}, which the conflict does not hold"
        for claim_id in sorted(set(res.keep) - named)
    )


def empty_keep(res: ClaimResolution) -> tuple[str, ...]:
    """A problem when the outcome `keep` names no claim to keep.

    Every claim of the conflict would be superseded and the pair left with no
    active claim, which records a withdrawal as a supersession. The outcome
    `withdraw` withdraws all of them.
    """
    if res.outcome == "keep" and not res.keep:
        return (
            f"{res.conflict}: outcome keep names no claim to keep; "
            "use withdraw to withdraw them all",
        )
    return ()


def _claim_problems(conflict: ClaimConflict, new: Claim) -> tuple[str, ...]:
    problems = []
    if (new.subject, new.attribute) != (conflict.subject, conflict.attribute):
        problems.append(
            f"{conflict.id}: new claim {new.id} is about {new.subject} "
            f"{new.attribute}, not {conflict.subject} {conflict.attribute}"
        )
    try:
        Claim.model_validate(new.model_dump())
    except ValidationError as error:
        reasons = "; ".join(item["msg"] for item in error.errors())
        problems.append(f"{conflict.id}: new claim {new.id} is invalid: {reasons}")
    return tuple(problems)


def new_claim_problems(snap: Snapshot, res: ClaimResolution) -> tuple[str, ...]:
    """Problems with the new claims: invalid, or about another pair."""
    conflict = _held_conflict(snap, res)
    return tuple(
        problem for new in res.new_claims for problem in _claim_problems(conflict, new)
    )


def _numbered(snap: Snapshot, res: ClaimResolution) -> ClaimResolution:
    """The resolution with its new claims renumbered and derived from it."""
    ids = next_ids((c.id for c in snap.claims), prefix_of("Claim"), len(res.new_claims))
    origin = ProvenanceRef(kind="resolution", ref=res.id, rev=res.rev)
    added = tuple(
        new.model_copy(update={"id": ids[i], "derived_from": (origin,)})
        for i, new in enumerate(res.new_claims)
    )
    return res.model_copy(update={"new_claims": added})


def residual_incompatibility(snap: Snapshot, res: ClaimResolution) -> tuple[str, ...]:
    """The incompatible pairs that stay active once the resolution applies.

    Only the conflict's own subject and attribute count, so an open conflict on
    another pair never blocks a resolution.
    """
    conflict = _held_conflict(snap, res)
    numbered = _numbered(snap, res)
    after = snap.model_copy(
        update={
            "claims": (*snap.claims, *numbered.new_claims),
            "claim_resolutions": (*snap.claim_resolutions, numbered),
        }
    )
    claims = active_claims(after, conflict.subject, conflict.attribute)
    edges = incompatible_edges(claims, _domain(conflict.attribute, claims))
    return tuple(
        f"{conflict.id}: {first} and {second} remain incompatible ({rule})"
        for first, second, rule in edges
    )


def resolution_problems(snap: Snapshot, res: ClaimResolution) -> tuple[str, ...]:
    """Why a resolution cannot apply; empty when it can.

    The conflict must be open, `against` must match its claims and revisions,
    the outcome `keep` must keep at least one claim and every kept claim must
    be one of them, the new claims must be valid and about the same pair, and
    the active claims of that pair must hold no incompatible pair afterwards.
    """
    if _conflict_of(snap, res.conflict) is None:
        return (f"{res.conflict}: the snapshot holds no such conflict",)
    return (
        *conflict_not_open(snap, res),
        *against_mismatch(snap, res),
        *keep_outside_conflict(res),
        *empty_keep(res),
        *new_claim_problems(snap, res),
        *residual_incompatibility(snap, res),
    )


def apply_resolution(snap: Snapshot, res: ClaimResolution) -> Snapshot:
    """The snapshot with the resolution and its new claims added.

    New claims take the next free `CL-n` ids and derive from the resolution.
    Raises `ValueError` with every problem when the resolution cannot apply.
    """
    problems = resolution_problems(snap, res)
    if problems:
        raise ValueError("; ".join(problems))
    numbered = _numbered(snap, res)
    return with_added(snap, numbered, *numbered.new_claims)
