"""Reuse what an earlier answer to the same question made.

A question asked again can state a record that its earlier answer already made. A
consequence knows nothing of that: it numbers every record it makes as new, so the
snapshot would hold the record twice and everything that read the first would see
a collection that changed. `reused` takes those records out of the delta. A record
that the consequence makes and that says the same as one the newest earlier answer
to the question made is dropped, every reference to its handle names the record
that is there, and that record is cited again for the new answer (an edit that only
sets its provenance), so it keeps its id and its revision.

Only the records of the newest earlier answer count. A record that another answer
made, or that no answer made, is no match however much it says the same: an answer
to an earlier question of the same table must not merge into one that stands for
another.

Two records say the same when everything but their id, revision and provenance is
equal, once the references to the handles that match are the ids they match. A
record that names another new record matches only after that record does, so the
match goes in rounds, and each round matches at least one record or ends the
search.
"""

from collections.abc import Mapping

from asago_stpa.aliasing import is_handle
from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.invariants import InvariantError
from asago_stpa.logic.current import retired_by
from asago_stpa.logic.judgements import canonical
from asago_stpa.logic.ledger_state import Change
from asago_stpa.method.common import PENDING, cites_answer, recited
from asago_stpa.model.base import Record
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.snapshot import Snapshot, all_records, find
from asago_stpa.rewrite import renamed_delta, renamed_record, swap

# The pending references stay what they are: the caller says what they stand for.
_UNCHANGED = {"answer": PENDING, "deterministic": PENDING}


def newest_answer(snap: Snapshot, key: QuestionKey) -> Answer | None:
    """The newest answer the ledger holds to the question, or None."""
    return next((a for a in reversed(snap.answers) if a.question == key), None)


def _plain(record: Record) -> Record:
    """The record without what two records that say the same may differ in."""
    return record.model_copy(update={"id": "", "rev": 0, "derived_from": ()})


def _new(raw: CandidateDelta) -> dict[str, Record]:
    """The records the delta adds under a handle, by handle."""
    records = (*(n.record for n in raw.new), *raw.claims)
    return {r.id: r for r in records if is_handle(r.id)}


def _held(
    snap: Snapshot, answer: Answer, raw: CandidateDelta, made: Mapping[str, Record]
) -> tuple[Record, ...]:
    """The records of the answer that the delta could make again: those of a type
    it makes, that it does not edit itself."""
    kinds = {type(record) for record in made.values()}
    edited = {edit.id for edit in raw.edits}
    return tuple(
        record
        for record in all_records(snap)
        if type(record) in kinds
        and record.id not in edited
        and cites_answer(record, {answer.id})
    )


def _round(
    made: Mapping[str, Record], held: tuple[Record, ...], found: Mapping[str, str]
) -> dict[str, str]:
    """The handles that match a record not matched yet, given the `found` ones:
    each record of `held` matches at most one handle."""
    free: dict[Record, list[str]] = {}
    for record in held:
        if record.id not in found.values():
            free.setdefault(_plain(record), []).append(record.id)
    more: dict[str, str] = {}
    for handle, record in made.items():
        same = free.get(_plain(renamed_record(record, swap(found), _UNCHANGED)))
        if handle not in found and same:
            more[handle] = same.pop(0)
    return more


def _matches(made: Mapping[str, Record], held: tuple[Record, ...]) -> dict[str, str]:
    """The id of the record that each handle says the same as, for the handles
    that match. Raises `InvariantError` when the rounds do not end within the
    number of records: each round that does not end the search matches one more."""
    found: dict[str, str] = {}
    for _ in range(len(made) + 1):
        more = _round(made, held, found)
        if not more:
            return found
        found = {**found, **more}
    raise InvariantError("the records of an answer did not finish matching")


def _cited_again(
    held: tuple[Record, ...], made: Mapping[str, Record], matches: Mapping[str, str]
) -> tuple[Edit, ...]:
    """For each match, the edit that makes the record rest on what the dropped
    record rested on."""
    by_id = {record.id: record for record in held}
    return tuple(
        recited(by_id[found], made[handle].derived_from)
        for handle, found in matches.items()
    )


def recites(edit: Edit) -> bool:
    """Whether the edit sets nothing but the provenance of the record."""
    return bool(edit.fields) and all(name == "derived_from" for name, _ in edit.fields)


def kept_answer(
    snap: Snapshot, key: QuestionKey, digest: str, raw: CandidateDelta
) -> Answer | None:
    """The answer the question keeps, or None.

    A question that its current answer already answers keeps it when the reply
    says the same (`digest` is the digest of its payload) and `raw`, the delta
    after `reused`, holds nothing but edits that cite a record again: the
    reply made nothing the ledger lacks.
    """
    answer = newest_answer(snap, key)
    asked = next((q for q in snap.questions if q.key == key), None)
    if asked is None or answer is None or asked.answer != answer.id:
        return None
    if answer.content_digest != digest:
        return None
    return answer if _only_recites(raw) else None


def _restates(snap: Snapshot, edit: Edit) -> bool:
    """Whether the edit only cites a record as it is cited already."""
    record = find(snap, edit.id)
    if record is None or not recites(edit):
        return False
    cited = canonical([ref.model_dump(mode="json") for ref in record.derived_from])
    return dict(edit.fields)["derived_from"] == cited


def without_restated(snap: Snapshot, delta: CandidateDelta) -> CandidateDelta:
    """The delta without the edits that only cite a record as it is cited already:
    they move nothing, and a record the delta names has its readers asked again."""
    edits = tuple(e for e in delta.edits if not _restates(snap, e))
    return delta.model_copy(update={"edits": edits})


def _only_recites(raw: CandidateDelta) -> bool:
    adds = (raw.answers, raw.new, raw.claims, raw.findings, raw.runs)
    return not any(adds) and all(recites(edit) for edit in raw.edits)


def _survivors(snap: Snapshot, change: Change, stay: frozenset[str]) -> Change:
    """The change without the records that stay.

    A consequence says that its answer replaces the records the question made
    before, so what read them goes stale and what rests on them becomes history.
    A record that stays is not replaced. The records that become history are
    those that rest on the ones still replaced, when `change` names exactly the
    ones that rest on the records it replaces; any other retirement is left.
    """
    replaced = change.records - stay
    declared = change.retired == retired_by(snap, change.records)
    retired = retired_by(snap, replaced) if declared else change.retired
    return change.model_copy(update={"records": replaced, "retired": retired})


def reused(snap: Snapshot, key: QuestionKey, raw: CandidateDelta) -> CandidateDelta:
    """The delta without the records that the newest earlier answer to `key`
    made and that the delta makes again.

    The records that stay name the ones that were there, and an edit cites each
    of those again. A delta of a question with no earlier answer, or that makes
    nothing again, comes back as it is.
    """
    answer, made = newest_answer(snap, key), _new(raw)
    if answer is None or not made:
        return raw
    held = _held(snap, answer, raw, made)
    matches = _matches(made, held)
    if not matches:
        return raw
    kept = raw.model_copy(
        update={
            "new": tuple(n for n in raw.new if n.record.id not in matches),
            "claims": tuple(c for c in raw.claims if c.id not in matches),
            "edits": (*raw.edits, *_cited_again(held, made, matches)),
            "change": _survivors(snap, raw.change, frozenset(matches.values())),
        }
    )
    return renamed_delta(snap, kept, swap(matches), _UNCHANGED)
