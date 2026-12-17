"""The diagnostics log of a live run: one JSON line for each model request.

The pipeline hands an observer one `RequestNote` as each request ends. This
module holds the event, the pure function that turns it into a line, and the
appender that writes the line to a file. The log sits next to `analysis.json`
and belongs to no contract: no replay key, schema, fixture or bundle byte
depends on it.

A line holds sizes, counts, codes and the correction reasons that the engine
produced. A reply of the two-step mode adds `calls`: one entry for the reason call
and one for the extract call, whose `request_id` is the line's id and a suffix.
The line's own token counts are the sums of the two.
It never holds the prompt, the reply, a key or a header.
"""

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from asago_stpa.acquire.protocol import (
    Acquirer,
    CallInfo,
    RenderedRequest,
    Submission,
)
from asago_stpa.model.base import Frozen
from asago_stpa.pipeline.stage import RequestNote

DIAGNOSTICS_FILE = "diagnostics.jsonl"

# The longest a correction reason may be in a line, in characters.
REASON_LIMIT = 300
CORRECTION_LIMIT = 10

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
    the reply left rejected, as `c<n>: <reason>`; a reply with more than
    `CORRECTION_LIMIT` problems ends with `and <n> more`. `error` holds the class name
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
    calls: tuple[CallInfo, ...] = ()


def clip(text: str, limit: int = REASON_LIMIT) -> str:
    """`text` cut to at most `limit` characters, ending in `...` when cut."""
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _facts(note: RequestNote) -> dict[str, object]:
    request = note.request
    return {
        "request_id": request.request_id,
        "family": request.family,
        "attempt": request.attempt,
        "pass_index": 0,
        "children": request.children,
        "system_chars": len(request.system),
        "user_chars": len(request.user),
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
        "calls": submission.detail.calls,
    }


def corrections_of(note: RequestNote) -> tuple[str, ...]:
    """The problems of a rejected reply, as `c<n>: <problem>` of at most
    `REASON_LIMIT` characters each. At most `CORRECTION_LIMIT` are listed; a last
    entry `and <n> more` counts the rest."""
    shown = note.problems[:CORRECTION_LIMIT]
    listed = tuple(clip(f"c{n}: {p}") for n, p in enumerate(shown, 1))
    rest = len(note.problems) - len(shown)
    return (*listed, f"and {rest} more") if rest else listed


def settled_event(note: RequestNote, submission: Submission) -> RequestEvent:
    """The event of a request whose reply came back."""
    rejected = note.outcome == "rejected"
    return RequestEvent(
        **_facts(note),
        **_reply_facts(submission),
        outcome="decode_failed" if rejected else "applied",
        decoded=not rejected,
        corrections=corrections_of(note),
    )


def failed_event(note: RequestNote) -> RequestEvent:
    """The event of a request whose acquirer failed: the class of the error and,
    for a transport error, a note for each failed try. The acquirer cuts each
    note and removes the secrets of the profile from it; the text of the error
    itself is never used, because it may echo a credential."""
    failure = note.failure
    attempts = getattr(failure, "attempts", 0)
    return RequestEvent(
        **_facts(note),
        outcome=TRANSPORT_ERROR,
        decoded=None,
        error=type(failure).__name__,
        attempt_errors=getattr(failure, "notes", ()),
        transport_retries=max(attempts - 1, 0),
        calls=getattr(failure, "calls", ()),
    )


def event_of(note: RequestNote) -> RequestEvent:
    """The event that `note` came to."""
    if note.submission is None:
        return failed_event(note)
    return settled_event(note, note.submission)


def event_line(event: RequestEvent, seconds: float) -> str:
    """The line of the log for `event`: one JSON object with sorted keys and
    ASCII text, without a newline. `seconds` is the wall-clock time of the model
    call, rounded to milliseconds."""
    fields = event.model_dump(mode="json") | {"seconds": round(seconds, 3)}
    if not event.calls:
        del fields["calls"]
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

    def __call__(self, note: RequestNote) -> None:
        append_line(self._path, event_line(event_of(note), self._timer.seconds))
