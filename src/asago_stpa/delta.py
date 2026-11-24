"""The value every consequence returns and `apply` consumes.

A delta holds what one answer or one deterministic run adds or changes. It
changes nothing by itself: `apply` checks it and builds the next snapshot.
"""

from pydantic import SerializeAsAny

from asago_stpa.logic.ledger_state import Change
from asago_stpa.model.base import Frozen, Record
from asago_stpa.model.claims import Claim
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import (
    Answer,
    DeterministicRun,
    QuestionKey,
    QuestionStatus,
    RequestRecord,
)


class NewRecord(Frozen):
    """A record to add, under a request-local handle.

    The record's id may be a handle such as `n1`. `apply` replaces handles
    with canonical ids and rewrites every reference to them.
    """

    handle: str
    # Serialise the concrete record type, so a dump shows every field.
    record: SerializeAsAny[Record]


class Edit(Frozen):
    """A new revision of an existing record.

    `id` and `rev` name the revision edited. `fields` pairs each changed
    field name with its new value as canonical JSON.
    """

    id: str
    rev: int
    fields: tuple[tuple[str, str], ...]


class QuestionUpdate(Frozen):
    """A change to one ledger question."""

    key: QuestionKey
    status: QuestionStatus
    answer: str | None = None
    reason: str | None = None
    correction: str | None = None
    discharged_by: str | None = None


class CandidateDelta(Frozen):
    """Everything one answer or run proposes, before `apply` accepts it.

    `request_id` and `content_digest` identify the submission, so applying it
    twice is a no-op. `base_rev` is the snapshot revision it was prepared on.
    `change` names what the delta touches, for staleness.
    """

    request_id: str = ""
    content_digest: str = ""
    base_rev: int = 0
    answers: tuple[Answer, ...] = ()
    new: tuple[NewRecord, ...] = ()
    claims: tuple[Claim, ...] = ()
    edits: tuple[Edit, ...] = ()
    question_updates: tuple[QuestionUpdate, ...] = ()
    findings: tuple[Finding, ...] = ()
    runs: tuple[DeterministicRun, ...] = ()
    request: RequestRecord | None = None
    change: Change = Change()

    def new_of[R: Record](self, t: type[R]) -> tuple[R, ...]:
        """The new records of type `t`, in delta order."""
        return tuple(n.record for n in self.new if isinstance(n.record, t))
