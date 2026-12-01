"""One claim conflict for one source contradiction.

Each belief's freshness readings meet on that belief's anchor, so a contradiction
between two sentences that several beliefs or controllers cite would make one
conflict per belief. This pass joins the freshness conflicts that clash on the
same pair of sentences: the claims of the group move to the lowest subject and
share the union of the group's scope items, so `find_conflicts` finds one group.
Each claim that moves or widens gets a note.

Claims of one group that state the same reading (value, cited sentences, basis,
polarity) then fold into the lowest-numbered one, which takes the union of their
scopes and provenance. A folded claim is removed only after every reference to
it is re-pointed to the claim it folded into, and it gets a note naming that
claim. A claim that a resolution names stays unfolded.

Joining is transitive. Conflicts that share a clashing pair of sentences join,
and so do conflicts that each share a pair with a joined one. That is deliberate:
they all set one sentence against the same other sentences (SP-11 against SP-13
and against SP-14, say), which is one source contradiction. Conflicts that share
a sentence but no clashing pair stay apart.
"""

import json
from collections.abc import Sequence
from itertools import combinations

from asago_stpa.logic.claim_state import find_conflicts, incompatible_edges
from asago_stpa.logic.graph import connected_components
from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.claims import Claim, ClaimConflict
from asago_stpa.model.snapshot import Snapshot

Note = tuple[tuple[str, ...], str]
Pair = frozenset[tuple[str, ...]]


def _spans(claim: Claim) -> tuple[str, ...]:
    return tuple(sorted(e.ref for e in claim.evidence if e.kind == "span"))


def _pair(spans: dict[str, tuple[str, ...]], edge: tuple[str, str, str]) -> Pair | None:
    first, second = spans[edge[0]], spans[edge[1]]
    return frozenset((first, second)) if first and second else None


def _claims_of(snap: Snapshot, conflict: ClaimConflict) -> list[Claim]:
    ids = {claim_id for claim_id, _ in conflict.claims}
    return [c for c in snap.claims if c.id in ids]


def clash_pairs(snap: Snapshot, conflict: ClaimConflict) -> frozenset[Pair]:
    """The pairs of sentences that two claims of `conflict` set against each
    other. A claim that cites no sentence takes part in no pair."""
    claims = _claims_of(snap, conflict)
    spans = {c.id: _spans(c) for c in claims}
    found = {_pair(spans, e) for e in incompatible_edges(claims, frozenset())}
    return frozenset(found - {None})


def joined(
    snap: Snapshot, found: Sequence[ClaimConflict]
) -> tuple[frozenset[str], ...]:
    """The groups of two or more conflicts that clash on one pair of sentences."""
    by_pair: dict[Pair, list[str]] = {}
    for conflict in found:
        for pair in clash_pairs(snap, conflict):
            by_pair.setdefault(pair, []).append(conflict.id)
    edges = [e for ids in by_pair.values() for e in combinations(sorted(ids), 2)]
    return connected_components([c.id for c in found], edges)


def _order(subject: str) -> tuple[str, int]:
    prefix, _, number = subject.rpartition("-")
    return prefix, int(number) if number.isdigit() else 0


def _moved(claim: Claim, subject: str, items: frozenset[str]) -> Claim:
    scope = claim.scope.model_copy(update={"items": items})
    return claim.model_copy(update={"subject": subject, "scope": scope})


def _note(old: Claim, new: Claim) -> Note:
    moved = old.subject != new.subject
    where = (
        f"moved from {old.subject} to {new.subject} and its scope widened"
        if moved
        else "its scope widened"
    )
    return (
        (new.id, new.subject),
        f"Freshness claim {new.id}: {where} to {', '.join(sorted(new.scope.items))}, "
        "so the beliefs that cite the same two sentences share one claim conflict.",
    )


def _members_claims(snap: Snapshot, members: Sequence[ClaimConflict]) -> list[Claim]:
    ids = {claim_id for c in members for claim_id, _ in c.claims}
    return [c for c in snap.claims if c.id in ids]


def _merge(snap: Snapshot, members: Sequence[ClaimConflict]) -> tuple[Claim, ...]:
    """The claims of the group with the lowest subject and the union of scopes."""
    subject = min((c.subject for c in members), key=_order)
    claims = _members_claims(snap, members)
    items = frozenset(i for c in claims for i in c.scope.items)
    return tuple(_moved(c, subject, items) for c in claims)


def _changed(snap: Snapshot, found: Sequence[ClaimConflict]) -> dict[str, Claim]:
    """Each claim of a joined group, as it is put on the group's subject."""
    by_id = {c.id: c for c in found}
    return {
        new.id: new
        for group in joined(snap, found)
        for new in _merge(snap, [by_id[i] for i in sorted(group)])
    }


def _notes(snap: Snapshot, changed: dict[str, Claim]) -> tuple[list[Note], list[Note]]:
    """The notes of the claims that moved, and of those that only widened."""
    old = {c.id: c for c in snap.claims}
    moved: list[Note] = []
    widened: list[Note] = []
    for claim_id, new in changed.items():
        if new != old[claim_id]:
            kind = moved if new.subject != old[claim_id].subject else widened
            kind.append(_note(old[claim_id], new))
    return moved, widened


def _reading(claim: Claim) -> tuple[object, ...]:
    return (
        claim.subject,
        claim.polarity,
        claim.value.model_dump_json(),
        _spans(claim),
        claim.basis,
    )


def _resolved(snap: Snapshot) -> frozenset[str]:
    return frozenset(
        c for r in snap.claim_resolutions for c in (*r.keep, *(i for i, _ in r.against))
    )


def _members(snap: Snapshot, found: Sequence[ClaimConflict]) -> dict[str, Claim]:
    """The claims of the conflicts, as they are."""
    return {c.id: c for conflict in found for c in _claims_of(snap, conflict)}


def _folds(snap: Snapshot, changed: dict[str, Claim]) -> dict[str, str]:
    """Each claim that states the reading of a lower-numbered claim of its group,
    with that claim. The claims a resolution names, and claims of another
    revision than the canonical one, stay."""
    held = _resolved(snap)
    groups: dict[tuple[object, ...], list[Claim]] = {}
    for claim in changed.values():
        if _spans(claim):
            groups.setdefault(_reading(claim), []).append(claim)
    folds: dict[str, str] = {}
    for members in groups.values():
        first, *rest = sorted(members, key=lambda c: _order(c.id))
        folds.update(
            {c.id: first.id for c in rest if c.rev == first.rev and c.id not in held}
        )
    return folds


def _provenance(claims: Sequence[Claim]) -> tuple[ProvenanceRef, ...]:
    return tuple(dict.fromkeys(p for c in claims for p in c.derived_from))


def _canonical(by_id: dict[str, Claim], folds: dict[str, str]) -> dict[str, Claim]:
    """The claims each folded claim joined, with the union of scopes and
    provenance."""
    joined_into: dict[str, list[Claim]] = {}
    for old, new in folds.items():
        joined_into.setdefault(new, []).append(by_id[old])
    return {
        new: by_id[new].model_copy(
            update={
                "derived_from": _provenance([by_id[new], *members]),
                "scope": by_id[new].scope.model_copy(
                    update={
                        "items": frozenset(
                            i for c in (by_id[new], *members) for i in c.scope.items
                        )
                    }
                ),
            }
        )
        for new, members in joined_into.items()
    }


def _unique(items: list[object]) -> list[object]:
    seen: dict[str, object] = {}
    for item in items:
        seen.setdefault(json.dumps(item, sort_keys=True), item)
    return list(seen.values())


def _repoint(value: object, folds: dict[str, str]) -> object:
    """`value` with every string that is a folded claim id replaced by the
    claim it folded into; a list that changed loses the repeats that makes."""
    if isinstance(value, str):
        return folds.get(value, value)
    if isinstance(value, dict):
        return {k: _repoint(v, folds) for k, v in value.items()}
    if not isinstance(value, list):
        return value
    new = [_repoint(v, folds) for v in value]
    return _unique(new) if new != value else value


def _kept_rationale(old: Claim, new: Claim) -> str:
    """The folded claim's rationale when it says something the kept claim's does
    not, so the text stays in the record."""
    if old.rationale is None or old.rationale == new.rationale:
        return ""
    return f" The folded claim's rationale was: {old.rationale}"


def _folded_note(old: Claim, new: Claim) -> Note:
    return (
        (new.id, new.subject),
        f"Freshness claim {old.id} folded into {new.id}: both state the same "
        f"reading from the same sentences, so {new.id} now holds the scope "
        f"({', '.join(sorted(new.scope.items))}) and provenance of both and every "
        f"reference to the folded claim points to it.{_kept_rationale(old, new)}",
    )


def _fold(
    snap: Snapshot, changed: dict[str, Claim], folds: dict[str, str]
) -> tuple[Snapshot, list[Note]]:
    """The snapshot with `changed` applied and the claims of `folds` folded
    into the claim each names, and a note for each fold."""
    now = {c.id: changed.get(c.id, c) for c in snap.claims}
    canon = _canonical(now, folds)
    claims = tuple(canon.get(i, c) for i, c in now.items() if i not in folds)
    done = snap.model_copy(update={"claims": claims})
    notes = [_folded_note(now[old], canon[new]) for old, new in folds.items()]
    if not folds:
        return done, notes
    body = _repoint(done.model_dump(mode="json"), folds)
    return Snapshot.model_validate(body), notes


def consolidate_freshness(
    snap: Snapshot,
) -> tuple[Snapshot, list[Note], list[Note], list[Note]]:
    """The snapshot with each group of joined freshness conflicts' claims put on
    one subject and the claims that repeat a reading folded, the notes of the
    claims that moved, those that only widened their scope, and those folded. A
    folded claim has its fold note only."""
    found = [c for c in find_conflicts(snap) if c.attribute == "freshness"]
    changed = _changed(snap, found)
    folds = _folds(snap, {**_members(snap, found), **changed})
    stays = {i: c for i, c in changed.items() if i not in folds}
    moved, widened = _notes(snap, stays)
    done, folded = _fold(snap, changed, folds)
    return done, moved, widened, folded
