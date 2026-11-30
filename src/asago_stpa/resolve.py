"""Revision-bound resolutions of claim conflicts.

A person reviews `analysis.json`, decides each open conflict and writes the
decisions in `resolutions.yaml`. Each entry names the digest of the bundle the
person reviewed and the claim revisions they saw, so a decision made on another
analysis, or before a claim changed, never applies. `resolve` turns the entries
into resolutions, marks stale the questions that read the resolved claims and
refreshes the blocked questions. A question that waited on a conflict with the
answer that made its claims keeps that answer once a decision other than a
withdrawal settles them. Continuing the run is the caller's job.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import yaml
from pydantic import ValidationError

from asago_stpa.ids import next_ids, prefix_of
from asago_stpa.logic.claim_state import apply_resolution, open_conflicts
from asago_stpa.logic.ledger_state import Change, mark_stale, refresh_blocks
from asago_stpa.model.base import ClaimId, ConflictId, Frozen
from asago_stpa.model.claims import Claim, ClaimResolution
from asago_stpa.model.ledger import Question
from asago_stpa.model.snapshot import Snapshot, get

# The names the acquirers record themselves under; none of them is a person.
ACQUIRER_NAMES: tuple[str, ...] = ("llm", "replay", "scripted")


class ResolutionEntry(Frozen):
    """One decision of `resolutions.yaml`.

    `bundle_sha256` is the sha256 of the `analysis.json` bytes the person
    reviewed and `claims` the claim revisions they saw. `keep` applies to the
    outcome `keep`, and `new_claims` to `replace` and `narrow_scopes`.
    """

    conflict: ConflictId
    bundle_sha256: str
    claims: tuple[tuple[ClaimId, int], ...]
    outcome: Literal["keep", "replace", "narrow_scopes", "withdraw"]
    keep: tuple[ClaimId, ...] = ()
    new_claims: tuple[Claim, ...] = ()
    reason: str


# Reading the file.


def _items(path: Path) -> list[object]:
    """The top-level list of the YAML file, else `ValueError` naming the file."""
    try:
        data = yaml.safe_load(path.read_bytes())
    except yaml.YAMLError as error:
        raise ValueError(f"{path}: invalid YAML: {error}") from error
    if not isinstance(data, list):
        raise ValueError(
            f"{path}: expected a list of resolution entries, "
            f"found {type(data).__name__}"
        )
    return data


def _problem(found: dict) -> str:
    """One validation problem as `<field path>: <message>`."""
    where = ".".join(str(part) for part in found["loc"]) or "value"
    return f"{where}: {found['msg']}"


def _entry(path: Path, number: int, item: object) -> ResolutionEntry:
    try:
        return ResolutionEntry.model_validate(item)
    except ValidationError as error:
        problems = "; ".join(_problem(found) for found in error.errors())
        raise ValueError(f"{path}: entry {number}: {problems}") from error


def load_resolutions(path: Path) -> tuple[ResolutionEntry, ...]:
    """The entries of a `resolutions.yaml` file, in file order.

    The file is a list of entries. Raises `ValueError` naming the file when
    the YAML is invalid, the top level is not a list, or an entry has an
    unknown field, a missing field or a value of the wrong type.
    """
    items = _items(path)
    return tuple(_entry(path, number, item) for number, item in enumerate(items, 1))


# Compiling one entry.


def require_person(person: str) -> None:
    """Raise `ValueError` unless `person` names a human.

    A decision recorded under an acquirer's name would let a run settle its own
    conflicts.
    """
    name = person.strip().lower()
    if not name:
        raise ValueError("person must not be empty")
    if name in ACQUIRER_NAMES:
        raise ValueError(f"person {person!r} is the name of an acquirer")


def _claims_changed(snap: Snapshot, entry: ResolutionEntry) -> bool:
    """Whether the entry's claims differ from the conflict's claims as they are
    now. A conflict the snapshot does not hold has no claims to differ."""
    conflict = next((c for c in snap.claim_conflicts if c.id == entry.conflict), None)
    if conflict is None:
        return False
    now = sorted((claim_id, get(snap, claim_id).rev) for claim_id, _ in conflict.claims)
    return now != sorted(entry.claims)


def _require_current(
    snap: Snapshot, entry: ResolutionEntry, bundle_sha256: str
) -> None:
    """Raise `ValueError` unless the entry was made on this analysis, for the
    claim revisions it holds now, and its conflict is open.

    The checks run in this order, so a decision on another analysis never
    reaches the claim comparison.
    """
    if entry.bundle_sha256 != bundle_sha256:
        raise ValueError("resolution made on another analysis")
    if _claims_changed(snap, entry):
        raise ValueError(f"stale decision: {entry.conflict} claims changed")
    if entry.conflict not in {c.id for c in open_conflicts(snap)}:
        raise ValueError(f"{entry.conflict} is not open")


def compile_resolution(
    snap: Snapshot, entry: ResolutionEntry, person: str, bundle_sha256: str
) -> ClaimResolution:
    """The resolution `entry` records, made by `person`.

    `bundle_sha256` is the digest of the `analysis.json` bytes the caller holds.
    Raises `ValueError` when the person is empty or an acquirer, the entry's
    digest differs ("resolution made on another analysis"), its claims differ
    from the conflict's claims at their current revisions ("stale decision:
    <conflict> claims changed"), or its conflict is not open ("<conflict> is
    not open"). `against` is the entry's claims.
    """
    require_person(person)
    _require_current(snap, entry, bundle_sha256)
    (resolution_id,) = next_ids(
        (r.id for r in snap.claim_resolutions), prefix_of("ClaimResolution"), 1
    )
    return ClaimResolution(
        id=resolution_id,
        conflict=entry.conflict,
        against=entry.claims,
        outcome=entry.outcome,
        keep=entry.keep,
        new_claims=entry.new_claims,
        reason=entry.reason,
        resolved_by=person,
    )


# Applying the entries.


def _pairs(snap: Snapshot, entries: Sequence[ResolutionEntry]) -> frozenset[str]:
    """The `<subject>|<attribute>` of each conflict the entries resolve."""
    pairs = {c.id: f"{c.subject}|{c.attribute}" for c in snap.claim_conflicts}
    return frozenset(pairs[entry.conflict] for entry in entries)


def _settling_answers(
    snap: Snapshot, resolutions: Sequence[ClaimResolution]
) -> frozenset[str]:
    """The ids of the answers that made a claim a decision settled.

    A withdrawal settles nothing: it leaves the pair with no claim.
    """
    settled = {
        claim_id
        for res in resolutions
        if res.outcome != "withdraw"
        for claim_id, _ in res.against
    }
    return frozenset(
        ref.ref
        for claim in snap.claims
        if claim.id in settled
        for ref in claim.derived_from
        if ref.kind == "answer"
    )


def _kept(q: Question) -> Question:
    return q.model_copy(update={"status": "answered", "blocked_by": ()})


def _settled(
    held: Snapshot, released: Snapshot, resolutions: Sequence[ClaimResolution]
) -> Snapshot:
    """`released` with each question that settled claims back as it was.

    `held` is the snapshot before the blocks were refreshed. A question that
    waited on a conflict with the answer that made its claims was released as
    stale; the decision settles those claims, so the question keeps its answer
    and its corrections. One that another open conflict still holds stays
    blocked, and one that was not waiting stays as `released` has it.
    """
    answers = _settling_answers(held, resolutions)
    waiting = {
        q.key: q
        for q in held.questions
        if q.status == "blocked_conflict" and q.answer in answers
    }
    return released.model_copy(
        update={
            "questions": tuple(
                _kept(waiting[q.key]) if q.status == "stale" and q.key in waiting else q
                for q in released.questions
            )
        }
    )


def resolve(
    snap: Snapshot,
    entries: Sequence[ResolutionEntry],
    person: str,
    bundle_sha256: str,
) -> Snapshot:
    """The snapshot with every entry applied, in order.

    Each entry is checked against the snapshot the entries before it left, so a
    second entry for one conflict is rejected as not open. The questions and
    findings that read a resolved pair of claims become stale, and the blocked
    questions are brought up to date. Nothing changes unless every entry
    applies: a rejected entry raises `ValueError` and `snap` stays as it was.
    """
    require_person(person)
    resolved = snap
    made: list[ClaimResolution] = []
    for entry in entries:
        resolution = compile_resolution(resolved, entry, person, bundle_sha256)
        resolved = apply_resolution(resolved, resolution)
        made.append(resolution)
    change = Change(claim_pairs=_pairs(snap, entries))
    released = refresh_blocks(mark_stale(resolved, change))
    return _settled(resolved, released, made)
