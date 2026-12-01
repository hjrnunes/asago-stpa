"""The question ledger, deterministic runs, request records and budgets."""

from typing import Literal

from asago_stpa.model.base import (
    ConflictId,
    ElementRef,
    Frozen,
    QuestionDeps,
    Record,
)

QuestionStatus = Literal[
    "open",
    "answered",
    "not_applicable",
    "unknown",
    "not_assessable",
    "scheduled",
    "deferred",
    "stale",
    "blocked_conflict",
]

# The statuses that need no further work on the question.
TERMINAL = ("answered", "not_applicable", "unknown", "not_assessable")

# The reasons a question carries when it ends `unknown` because no reply to it
# was valid. The first is followed by `: ` and the problem of the last reply; the
# second is the whole reason.
INVALID_AFTER_CORRECTIONS = "invalid_after_corrections"
IDENTICAL_FAILURE = "identical_failure"


class QuestionKey(Frozen):
    """The identity of a question: its action, subject and scope."""

    action: str
    subject: str
    scope: str = ""

    def text(self) -> str:
        """The key as one comparable string, `action|subject|scope`."""
        return f"{self.action}|{self.subject}|{self.scope}"


class Question(Frozen):
    """One ledger entry: a generated question and where it stands.

    `answer` names the `ANS-n` currently bound to the question.
    `scheduled_into` names the destination action of a question moved to a
    later step, and `discharged_by` the question key that discharged it.
    `blocked_by` lists the open conflicts the question waits on. `obligations`
    names the method obligations the call answers.
    """

    key: QuestionKey
    status: QuestionStatus
    deps: QuestionDeps
    subjects: tuple[ElementRef, ...]
    template_hash: str
    attempts: int = 0
    scheduled_into: str | None = None
    discharged_by: str | None = None
    blocked_by: tuple[ConflictId, ...] = ()
    answer: str | None = None
    reason: str | None = None
    correction: str | None = None
    obligations: tuple[str, ...] = ()


class Answer(Record):
    """One accepted answer, with the dependencies it was bound against."""

    question: QuestionKey
    request_id: str
    content_digest: str
    payload_json: str
    premises: QuestionDeps


class DeterministicRun(Record):
    """One run of a deterministic action, durable even when it found nothing.

    `outputs` and `findings` hold the ids the run produced, so a run that
    found nothing is still recorded as `no_output`.
    """

    action: str
    subject: str
    scope: str = ""
    deps: QuestionDeps
    input_digest: str
    outcome: Literal["produced", "no_output"]
    outputs: tuple[str, ...]
    findings: tuple[str, ...]


class RequestRecord(Frozen):
    """One model call, accounted apart from the ledger.

    A call covers the children of one request family at one attempt; the
    ledger counts questions, never calls. `unknown_children` lists the child
    keys a reply left unknown.
    """

    request_id: str
    family: str
    children: tuple[QuestionKey, ...]
    attempt: int
    acquirer: str
    model_profile: str | None
    input_tokens: int
    output_tokens: int
    transport_retries: int
    outcome: Literal["applied", "partial", "decode_failed", "identical_failure"]
    reply_digest: str
    unknown_children: tuple[str, ...] = ()


RunStatus = Literal["closed", "closed_with_unknowns", "incomplete"]


class Budgets(Frozen):
    """The caps that bound a run; a cap reached leaves the run incomplete."""

    max_passes: int = 64
    max_new_subjects_per_pass: int = 200
    max_requests: int = 400
    max_tokens: int = 3_000_000
    batch_child_cap: int = 25
    max_corrections: int = 2
