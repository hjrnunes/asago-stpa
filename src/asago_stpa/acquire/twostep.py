"""The two-step reply mode: one reason call, then one extract call.

A stage request normally goes to the model once, with a strict JSON schema. In
this mode the request goes twice. The reason call carries the stage prompt with
no `response_format`, so the model reasons in plain text. The extract call
carries that text and the strict schema, and the model turns the analysis into
the reply. Each call is a request of its own with its own replay identity, so a
recorder or a replay file below this acquirer sees two lines for one stage
request, and the engine above it sees one submission.
"""

import hashlib
import json
from typing import Any

from asago_stpa.acquire.protocol import (
    Acquirer,
    CallInfo,
    RenderedRequest,
    Submission,
    TransportError,
    TransportInfo,
    Usage,
)

REASON_SUFFIX = (
    "\n\nYou answer in two stages. This is the first: write your analysis as "
    "plain prose, not JSON. Answer every numbered obligation and every question "
    "of the task in turn. Check the facts against each other for contradictions, "
    "test edge cases and adversarial paths, and say what the evidence leaves "
    "open. State each conclusion you would give. Cite ids exactly as the task "
    "gives them and invent no label of your own. Cite an id only where the task "
    "says that kind of id belongs: where it asks for source spans, cite span ids "
    "only, and name any other record in words or by its own id apart from those "
    "citations. A second call turns your analysis into the final JSON reply, so "
    "say everything that reply must hold."
)
REASON_SCHEMA_NOTE = (
    "\n\nThe final reply will follow this JSON schema. Do not write JSON now.\n"
)
EXTRACT_SYSTEM = (
    "You convert an analysis into a JSON reply. Reply with one JSON object that "
    "matches the schema and nothing else. Use only what the analysis states: add "
    "no fact and do not reconsider a conclusion. Where the analysis gives no "
    "answer for a field, use the way the schema offers to say so."
)
EXTRACT_USER = "Analysis:\n"
TEXT_SCHEMA_TAG = "text"
REASON_SUFFIX_ID = "#reason"
EXTRACT_SUFFIX_ID = "#extract"


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def reason_request(request: RenderedRequest) -> RenderedRequest:
    """The plain-text call of `request`: its prompt, a note of the reply shape
    and no schema. The call keeps the children, the alias table and the base
    revision, so it is one question with its own prompt and schema identity."""
    schema = json.dumps(request.reply_schema, sort_keys=True, separators=(",", ":"))
    system = request.system + REASON_SUFFIX
    user = request.user + REASON_SCHEMA_NOTE + schema
    return request.model_copy(
        update={
            "request_id": request.request_id + REASON_SUFFIX_ID,
            "system": system,
            "user": user,
            "reply_schema": {},
            "reply_format": "text",
            "prompt_hash": _digest([request.attempt, system, user]),
            "schema_hash": _digest(TEXT_SCHEMA_TAG),
        }
    )


def extract_request(request: RenderedRequest, analysis: str) -> RenderedRequest:
    """The strict call of `request`: the original schema and a compact prompt
    that holds the analysis the reason call returned."""
    user = EXTRACT_USER + analysis
    return request.model_copy(
        update={
            "request_id": request.request_id + EXTRACT_SUFFIX_ID,
            "system": EXTRACT_SYSTEM,
            "user": user,
            "prompt_hash": _digest([request.attempt, EXTRACT_SYSTEM, user]),
        }
    )


def call_info(call: str, submission: Submission) -> CallInfo:
    """What the diagnostics log keeps of one call of the pair."""
    detail = submission.detail
    return CallInfo(
        call=call,
        request_id=submission.request_id,
        input_tokens=submission.usage.input_tokens,
        output_tokens=submission.usage.output_tokens,
        reasoning_tokens=detail.reasoning_tokens,
        finish_reason=detail.finish_reason,
        transport_retries=submission.transport_retries,
        whitespace_cut=detail.whitespace_cut,
        chunks=detail.chunks,
        attempt_errors=detail.attempt_errors,
        reply_chars=len(submission.content),
    )


def _failed_call(call: str, request_id: str, error: TransportError) -> CallInfo:
    return CallInfo(
        call=call,
        request_id=request_id,
        transport_retries=max(error.attempts - 1, 0),
        attempt_errors=error.notes,
    )


def _sum_reasoning(first: TransportInfo, second: TransportInfo) -> int | None:
    counts = [
        count
        for count in (first.reasoning_tokens, second.reasoning_tokens)
        if count is not None
    ]
    return sum(counts) if counts else None


def joined(
    request: RenderedRequest, reason: Submission, extract: Submission
) -> Submission:
    """The one submission of the pair: the extract reply, the tokens and retries
    of both calls and a detail that lists each call."""
    first, last = reason.detail, extract.detail
    return Submission(
        request_id=request.request_id,
        content=extract.content,
        acquirer=extract.acquirer,
        model_profile=extract.model_profile,
        usage=Usage(
            input_tokens=reason.usage.input_tokens + extract.usage.input_tokens,
            output_tokens=reason.usage.output_tokens + extract.usage.output_tokens,
        ),
        transport_retries=reason.transport_retries + extract.transport_retries,
        detail=TransportInfo(
            finish_reason=last.finish_reason,
            reasoning_tokens=_sum_reasoning(first, last),
            max_completion_tokens=last.max_completion_tokens,
            whitespace_cut=last.whitespace_cut,
            chunks=last.chunks,
            attempt_errors=first.attempt_errors + last.attempt_errors,
            calls=(call_info("reason", reason), call_info("extract", extract)),
        ),
    )


class TwoStepAcquirer:
    """Answers a request with a reason call and an extract call to `inner`.

    `inner` is the one-call acquirer: a live acquirer, a recorder around one or
    a replay. A failure of either call raises `TransportError` with the calls
    made so far in `calls`.
    """

    def __init__(self, inner: Acquirer) -> None:
        self.inner = inner

    @property
    def input_room_tokens(self) -> int | None:
        return getattr(self.inner, "input_room_tokens", None)

    async def acquire(self, request: RenderedRequest) -> Submission:
        reason = await self._reason(request)
        extracting = extract_request(request, reason.content)
        try:
            extract = await self.inner.acquire(extracting)
        except TransportError as error:
            failed = _failed_call("extract", extracting.request_id, error)
            calls = (call_info("reason", reason), failed)
            raise _again(error, calls) from error
        return joined(request, reason, extract)

    async def _reason(self, request: RenderedRequest) -> Submission:
        reasoning = reason_request(request)
        try:
            reason = await self.inner.acquire(reasoning)
        except TransportError as error:
            failed = _failed_call("reason", reasoning.request_id, error)
            raise _again(error, (failed,)) from error
        if not reason.content.strip():
            raise TransportError(
                "the reason call returned no text",
                notes=reason.detail.attempt_errors,
                attempts=reason.transport_retries + 1,
                calls=(call_info("reason", reason),),
            )
        return reason


def _again(error: TransportError, calls: tuple[CallInfo, ...]) -> TransportError:
    return TransportError(
        str(error), notes=error.notes, attempts=error.attempts, calls=calls
    )
