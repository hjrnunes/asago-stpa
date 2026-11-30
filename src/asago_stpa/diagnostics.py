"""The diagnostics log of a live run: one JSON line for each model request.

The runner hands an observer one `RequestEvent` as each request ends. This
module holds the event, the pure function that turns it into a line, and the
appender that writes the line to a file. The log sits next to `analysis.json`
and belongs to no contract: no replay key, schema, fixture or bundle byte
depends on it.

A line holds sizes, counts, codes and the correction reasons that the engine
produced. It never holds the prompt, the reply, a key or a header.
"""

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from asago_stpa.acquire.protocol import Acquirer, RenderedRequest, Submission
from asago_stpa.core import PreparedRequest
from asago_stpa.model.base import Frozen
from asago_stpa.model.ledger import (
    IDENTICAL_FAILURE,
    INVALID_AFTER_CORRECTIONS,
    Question,
    RequestRecord,
)
from asago_stpa.model.snapshot import Snapshot

DIAGNOSTICS_FILE = "diagnostics.jsonl"

# The longest a correction reason may be in a line, in characters.
REASON_LIMIT = 300

# The outcomes of a request that no request record holds.
TRANSPORT_ERROR = "transport_error"
UNRECORDED = "unrecorded"
# The request outcomes of a reply that did not decode.
_UNDECODED = ("decode_failed", "identical_failure")

Outcome = Literal[
    "applied",
    "partial",
    "decode_failed",
    "identical_failure",
    "transport_error",
    "unrecorded",
]


class RequestEvent(Frozen):
    """What one model request came to, as one line of the log.

    `children` holds the question keys as `action|subject|scope`. `decoded` is
    None when no reply came back. `corrections` holds one reason for each child
    the reply left rejected, as `c<n>: <reason>`. `error` holds the class name
    of a failed transport and nothing else about the failure.
    """

    request_id: str
    family: str
    attempt: int
    pass_index: int
    children: tuple[str, ...]
    system_chars: int
    user_chars: int
    outcome: Outcome
    decoded: bool | None
    corrections: tuple[str, ...] = ()
    error: str | None = None
    acquirer: str | None = None
    model_profile: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int | None = None
    finish_reason: str | None = None
    max_completion_tokens: int | None = None
    whitespace_cut: int | None = None
    stream_chunks: int | None = None
    attempt_errors: tuple[str, ...] = ()
    transport_retries: int = 0
    reply_chars: int = 0


Observer = Callable[[RequestEvent], None]


def clip(text: str, limit: int = REASON_LIMIT) -> str:
    """`text` cut to at most `limit` characters, ending in `...` when cut."""
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def rejection(question: Question | None) -> str | None:
    """The reason a question holds because a reply to it was no valid answer: its
    open correction, or the reason it ended unknown after its corrections or on a
    repeated failure. None for any other question."""
    if question is None:
        return None
    if question.correction:
        return question.correction
    reason = question.reason or ""
    if reason == IDENTICAL_FAILURE or reason.startswith(INVALID_AFTER_CORRECTIONS):
        return reason
    return None


def correction_reasons(prepared: PreparedRequest, settled: Snapshot) -> tuple[str, ...]:
    """The reason of each child of the request that the settled snapshot holds
    as rejected, in child order, as `c<n>: <reason>` of at most `REASON_LIMIT`
    characters."""
    held = {question.key: question for question in settled.questions}
    reasons = (
        (info.child, rejection(held.get(info.key))) for info in prepared.child_info
    )
    return tuple(clip(f"{child}: {reason}") for child, reason in reasons if reason)


def request_record(snap: Snapshot, request_id: str) -> RequestRecord | None:
    """The last record of the request in `snap`, or None when it holds none."""
    return next(
        (r for r in reversed(snap.requests) if r.request_id == request_id), None
    )


def _facts(prepared: PreparedRequest, before: Snapshot) -> dict[str, object]:
    return {
        "request_id": prepared.request_id,
        "family": prepared.family,
        "attempt": prepared.attempt,
        "pass_index": before.pass_index,
        "children": tuple(key.text() for key in prepared.children),
        "system_chars": len(prepared.system),
        "user_chars": len(prepared.user),
    }


def _reply_facts(submission: Submission) -> dict[str, object]:
    return {
        "acquirer": submission.acquirer,
        "model_profile": submission.model_profile,
        "input_tokens": submission.usage.input_tokens,
        "output_tokens": submission.usage.output_tokens,
        "reasoning_tokens": submission.detail.reasoning_tokens,
        "finish_reason": submission.detail.finish_reason,
        "max_completion_tokens": submission.detail.max_completion_tokens,
        "whitespace_cut": submission.detail.whitespace_cut,
        "stream_chunks": submission.detail.chunks,
        "attempt_errors": submission.detail.attempt_errors,
        "transport_retries": submission.transport_retries,
        "reply_chars": len(submission.content),
    }


def settled_event(
    prepared: PreparedRequest,
    submission: Submission,
    before: Snapshot,
    settled: Snapshot,
) -> RequestEvent:
    """The event of a request whose reply was settled: `before` is the snapshot
    the request was prepared on and `settled` the one the reply produced."""
    record = request_record(settled, prepared.request_id)
    outcome: Outcome = UNRECORDED if record is None else record.outcome
    return RequestEvent(
        **_facts(prepared, before),
        **_reply_facts(submission),
        outcome=outcome,
        decoded=None if record is None else outcome not in _UNDECODED,
        corrections=correction_reasons(prepared, settled),
    )


def failed_event(
    prepared: PreparedRequest, before: Snapshot, error: Exception
) -> RequestEvent:
    """The event of a request whose acquirer failed: the class of the error and,
    for a transport error, a note for each failed try. The acquirer cuts each
    note and removes the secrets of the profile from it; the text of the error
    itself is never used, because it may echo a credential."""
    attempts = getattr(error, "attempts", 0)
    return RequestEvent(
        **_facts(prepared, before),
        outcome=TRANSPORT_ERROR,
        decoded=None,
        error=type(error).__name__,
        attempt_errors=getattr(error, "notes", ()),
        transport_retries=max(attempts - 1, 0),
    )


def event_line(event: RequestEvent, seconds: float) -> str:
    """The line of the log for `event`: one JSON object with sorted keys and
    ASCII text, without a newline. `seconds` is the wall-clock time of the model
    call, rounded to milliseconds."""
    fields = event.model_dump(mode="json") | {"seconds": round(seconds, 3)}
    return json.dumps(fields, sort_keys=True, separators=(",", ":"))


def append_line(path: Path, line: str) -> None:
    """Append `line` and a newline to `path`, creating the file and its
    directory when they are missing. The file is closed, so the line is on disk
    for a process that stops right after."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


class TimedAcquirer:
    """Wraps an acquirer and keeps the wall-clock seconds of its last call,
    whether the call returned or raised. `clock` is monotonic and replaceable,
    so a test fixes the time."""

    def __init__(
        self, inner: Acquirer, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._inner = inner
        self._clock = clock
        self.seconds = 0.0

    @property
    def input_room_tokens(self) -> int | None:
        return getattr(self._inner, "input_room_tokens", None)

    async def acquire(self, request: RenderedRequest) -> Submission:
        start = self._clock()
        try:
            return await self._inner.acquire(request)
        finally:
            self.seconds = self._clock() - start


class DiagnosticsLog:
    """An observer that appends the line of each event to `path`, with the
    seconds that `timer` measured for the request."""

    def __init__(self, path: Path, timer: TimedAcquirer) -> None:
        self._path = path
        self._timer = timer

    def __call__(self, event: RequestEvent) -> None:
        append_line(self._path, event_line(event, self._timer.seconds))
