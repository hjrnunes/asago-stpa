"""The provider-call log of a live run: the verbatim prompt and reply of each
model request, one JSON line for each.

`diagnostics.jsonl` keeps sizes and codes and never the text. This log keeps the
text: the system and user messages the stage rendered and the reply content the
acquirer returned. It sits next to `analysis.json` and belongs to no contract:
no replay key, schema, fixture or bundle byte depends on it. The pure functions
here turn a `RequestNote` into a frozen record and a line; `ProviderCallWriter`
is the one place that writes.

A line never holds a key, a header or the endpoint: the record has no field for
them and the acquirer never hands them over. The text of a failed transport is
not kept either, only the class name of the error. A request of the two-step mode
holds the stage prompt and the final reply; the text of its reason call is not
kept, and `response.calls` holds the sizes and tokens of both calls.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from asago_stpa.acquire.protocol import CallInfo, Submission
from asago_stpa.diagnostics import (
    Outcome,
    RequestEvent,
    TimedAcquirer,
    append_line,
    event_of,
)
from asago_stpa.model.base import Frozen
from asago_stpa.pipeline.stage import RequestNote

PROVIDER_CALLS_FILE = "provider-calls.jsonl"
RECORD_KIND = "provider-call-record-v1"


class PromptMessage(Frozen):
    role: Literal["system", "user"]
    content: str


class ProviderCallIdentity(Frozen):
    request_id: str
    family: str
    attempt: int
    pass_index: int
    children: tuple[str, ...]


class ProviderCallRequest(Frozen):
    model_profile: str | None
    messages: tuple[PromptMessage, ...]
    max_completion_tokens: int | None = None


class ProviderCallResponse(Frozen):
    acquirer: str | None
    content: str
    finish_reason: str | None
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int | None
    transport_retries: int
    calls: tuple[CallInfo, ...] = ()


class ProviderCallRecord(Frozen):
    """One model request with its verbatim text. `response` is None when the
    acquirer failed; `error` then holds the class name of the failure."""

    kind: Literal["provider-call-record-v1"] = RECORD_KIND
    sequence: int
    identity: ProviderCallIdentity
    request: ProviderCallRequest
    request_sha256: str
    outcome: Outcome
    response: ProviderCallResponse | None = None
    error: str | None = None
    corrections: tuple[str, ...] = ()
    timestamp: str
    seconds: float


def messages_of(system: str, user: str) -> tuple[PromptMessage, ...]:
    return (
        PromptMessage(role="system", content=system),
        PromptMessage(role="user", content=user),
    )


def request_digest(system: str, user: str) -> str:
    """The sha256 of the canonical JSON of the system and user messages."""
    messages = [m.model_dump(mode="json") for m in messages_of(system, user)]
    text = json.dumps(messages, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def response_of(submission: Submission) -> ProviderCallResponse:
    detail = submission.detail
    return ProviderCallResponse(
        acquirer=submission.acquirer,
        content=submission.content,
        finish_reason=detail.finish_reason,
        input_tokens=submission.usage.input_tokens,
        output_tokens=submission.usage.output_tokens,
        reasoning_tokens=detail.reasoning_tokens,
        transport_retries=submission.transport_retries,
        calls=detail.calls,
    )


def identity_of(event: RequestEvent) -> ProviderCallIdentity:
    return ProviderCallIdentity(
        request_id=event.request_id,
        family=event.family,
        attempt=event.attempt,
        pass_index=event.pass_index,
        children=event.children,
    )


def request_of(note: RequestNote, event: RequestEvent) -> ProviderCallRequest:
    return ProviderCallRequest(
        model_profile=event.model_profile,
        messages=messages_of(note.request.system, note.request.user),
        max_completion_tokens=event.max_completion_tokens,
    )


def record_of(
    note: RequestNote, *, sequence: int, timestamp: str, seconds: float
) -> ProviderCallRecord:
    """The record of `note`. `seconds` is the wall-clock time of the model call,
    rounded to milliseconds."""
    event = event_of(note)
    request = note.request
    return ProviderCallRecord(
        sequence=sequence,
        identity=identity_of(event),
        request=request_of(note, event),
        request_sha256=request_digest(request.system, request.user),
        outcome=event.outcome,
        response=None if note.submission is None else response_of(note.submission),
        error=event.error,
        corrections=event.corrections,
        timestamp=timestamp,
        seconds=round(seconds, 3),
    )


def serialize_record(record: ProviderCallRecord) -> str:
    """The line of `record`: one JSON object with sorted keys and ASCII text,
    without a newline."""
    fields = record.model_dump(mode="json")
    return json.dumps(fields, sort_keys=True, separators=(",", ":"))


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def line_count(path: Path) -> int:
    """The number of lines in `path`; 0 when the file is missing."""
    if not path.exists():
        return 0
    with path.open(encoding="utf-8") as handle:
        return sum(1 for _ in handle)


class ProviderCallWriter:
    """An observer that appends the record of each request to `path`. Sequence
    numbers start at `first` and rise by one for each request."""

    def __init__(
        self,
        path: Path,
        timer: TimedAcquirer,
        *,
        first: int = 0,
        clock: Callable[[], str] = utc_now,
    ) -> None:
        self._path = path
        self._timer = timer
        self._next = first
        self._clock = clock

    def __call__(self, note: RequestNote) -> None:
        record = record_of(
            note,
            sequence=self._next,
            timestamp=self._clock(),
            seconds=self._timer.seconds,
        )
        self._next += 1
        append_line(self._path, serialize_record(record))


def open_provider_call_log(
    path: Path, timer: TimedAcquirer, *, append: bool
) -> ProviderCallWriter:
    """The writer for `path`. Without `append` the file of an earlier run is
    removed first; with it the sequence continues after the lines already there."""
    if not append:
        path.unlink(missing_ok=True)
    return ProviderCallWriter(path, timer, first=line_count(path))
