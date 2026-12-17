"""One model call: the request, the validation, the retries and the bookkeeping.

`ask` sends one call and returns a `CallResult`; it never raises for a bad reply,
a spent budget or a failed transport. A bad reply gets one correction that names
the problems, then one fresh ask of the original prompt; after that the call
ends `unknown` with the reason. A stage collects its results with
`gather_asks`, which returns them in key order whatever the completion order,
and writes them into the snapshot with `record_calls`.
"""

import asyncio
import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from asago_stpa.acquire.protocol import (
    ChildInfo,
    RenderedRequest,
    Submission,
    TransportError,
)
from asago_stpa.acquire.replay import ReplayMiss
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import (
    INVALID_AFTER_CORRECTIONS,
    Answer,
    Question,
    QuestionKey,
    RequestRecord,
)
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.obligations import obligations_for
from asago_stpa.pipeline.schemas.common import output_schema, wire_schema
from asago_stpa.pipeline.stage import RequestNote, StageContext

# The first ask, the correction, and the fresh ask.
ATTEMPTS = 3
CORRECTION_ATTEMPT = 1
CUT_OFF_REASONS = frozenset(("repetition", "length"))
CUT_OFF_HINT = (
    "Your previous reply was cut off or repeated itself. Reply concisely with one "
    "compact valid JSON object only; keep rationales to one short sentence."
)
PROBLEM_LIMIT = 10
BUDGET_REASON = "budget: the request or token cap is spent"
ABORT_REASON = "aborted: the transport failed"

Check = Callable[[BaseModel], tuple[str, ...]]
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


@dataclass(frozen=True)
class Call:
    """One question for the model: its key, prompt and reply type."""

    key: QuestionKey
    system: str
    user: str
    output: type[BaseModel]
    subjects: tuple[str, ...] = ()


@dataclass(frozen=True)
class CallResult:
    """How a call ended: the parsed reply, or `unknown` with the reason."""

    call: Call
    output: BaseModel | None
    reason: str | None
    attempts: int
    request_id: str | None
    content: str
    repairs: tuple[str, ...] = ()

    @property
    def answered(self) -> bool:
        return self.output is not None


def no_problems(_: BaseModel) -> tuple[str, ...]:
    return ()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def request_id_of(key: QuestionKey, attempt: int) -> str:
    return f"{key.text()}#{attempt}"


def render_request(call: Call, user: str, attempt: int) -> RenderedRequest:
    """The request for one attempt. The attempt number enters the prompt hash, so
    the three attempts of a call have three replay keys."""
    schema = output_schema(call.output)
    return RenderedRequest(
        request_id=request_id_of(call.key, attempt),
        family=call.key.action,
        children=(call.key.text(),),
        child_info=(ChildInfo(child="c1", key=call.key, subject_labels=()),),
        alias_labels=(),
        system=call.system,
        user=user,
        reply_schema=wire_schema(call.output),
        prompt_hash=digest(f"{attempt}\n{call.system}\n{user}"),
        schema_hash=digest(json.dumps(schema, sort_keys=True, separators=(",", ":"))),
        alias_hash=digest(""),
        base_rev=0,
        attempt=attempt,
    )


def user_for(
    call: Call, attempt: int, problems: Sequence[str], cut_off: bool = False
) -> str:
    """The user prompt of an attempt: the original, with the problems of the
    last reply added for the correction only, and a hint to answer briefly when
    that reply was cut off or repeated itself."""
    if attempt != CORRECTION_ATTEMPT or not problems:
        return call.user
    listed = "\n".join(f"- {p}" for p in problems[:PROBLEM_LIMIT])
    if len(problems) > PROBLEM_LIMIT:
        listed += f"\n- and {len(problems) - PROBLEM_LIMIT} more of the same kinds"
    hint = f"\n{CUT_OFF_HINT}" if cut_off else ""
    return (
        f"{call.user}\n\nYour previous reply was rejected for these problems:\n"
        f"{listed}\nReply again with the full corrected JSON object.{hint}"
    )


def unfenced(content: str) -> str:
    """`content` without a surrounding Markdown code fence."""
    match = _FENCE.match(content.strip())
    return match.group(1) if match else content.strip()


def parse(
    model: type[BaseModel], content: str
) -> tuple[BaseModel | None, tuple[str, ...]]:
    """The reply as `model`, or the problems that stop it."""
    try:
        return model.model_validate_json(unfenced(content)), ()
    except ValidationError as error:
        return None, tuple(
            f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['msg']}"
            for e in error.errors()[:PROBLEM_LIMIT]
        )


SPAN_PREFIX = "SP-"
SPANS_RULE = "reply.spans_record_ids"
_SPANS_FIELD = "spans"


def _drop_ids(value: tuple[str, ...], where: str) -> tuple[tuple[str, ...], str | None]:
    kept = tuple(v for v in value if v.startswith(SPAN_PREFIX))
    dropped = tuple(v for v in value if not v.startswith(SPAN_PREFIX))
    if not kept or not dropped:
        return value, None
    return kept, f"{where}: dropped the record ids {', '.join(dropped)} from spans"


def drop_record_ids(
    model: BaseModel, where: str = "reply"
) -> tuple[BaseModel, tuple[str, ...]]:
    """`model` with the non-span ids removed from every `spans` field that keeps
    at least one span id, and a note for each field changed. A `spans` field left
    with no span id stays as it is, so the validators ask for a correction."""
    changes: dict[str, Any] = {}
    notes: list[str] = []
    for name in type(model).model_fields:
        value = getattr(model, name)
        place = f"{where}.{name}"
        if name == _SPANS_FIELD and isinstance(value, tuple):
            value, note = _drop_ids(value, where)
            notes.extend(() if note is None else (note,))
        else:
            value, found = _repair_value(value, place)
            notes.extend(found)
        changes[name] = value
    return (model.model_copy(update=changes) if notes else model), tuple(notes)


def _repair_value(value: Any, where: str) -> tuple[Any, tuple[str, ...]]:
    if isinstance(value, BaseModel):
        return drop_record_ids(value, where)
    if not isinstance(value, tuple) or not any(isinstance(v, BaseModel) for v in value):
        return value, ()
    return _repair_items(value, where)


def _repair_items(value: tuple[Any, ...], where: str) -> tuple[Any, tuple[str, ...]]:
    done = [_repair_value(v, f"{where}[{i}]") for i, v in enumerate(value)]
    return tuple(v for v, _ in done), tuple(n for _, found in done for n in found)


def _record(
    request: RenderedRequest, call: Call, sub: Submission, accepted: bool
) -> RequestRecord:
    return RequestRecord(
        request_id=request.request_id,
        family=request.family,
        children=(call.key,),
        attempt=request.attempt,
        acquirer=sub.acquirer,
        model_profile=sub.model_profile,
        input_tokens=sub.usage.input_tokens,
        output_tokens=sub.usage.output_tokens,
        transport_retries=sub.transport_retries,
        outcome="applied" if accepted else "decode_failed",
        reply_digest=digest(sub.content),
        unknown_children=() if accepted else (call.key.text(),),
    )


def _notify(ctx: StageContext, note: RequestNote) -> None:
    if ctx.observer is not None:
        ctx.observer(note)


async def _send(
    ctx: StageContext, request: RenderedRequest
) -> tuple[Submission | None, str | None]:
    """The submission of one request, or the reason it did not come back."""
    try:
        async with ctx.semaphore:
            if not ctx.meter.reserve():
                return None, (ABORT_REASON if ctx.meter.aborted else BUDGET_REASON)
            return await ctx.acquirer.acquire(request), None
    except (TransportError, ReplayMiss) as error:
        ctx.meter.abort(str(error), transport=isinstance(error, TransportError))
        _notify(
            ctx,
            RequestNote(request, "failed", None, str(error), (), error),
        )
        return None, ABORT_REASON


def _failed(call: Call, reason: str, attempts: int) -> CallResult:
    return CallResult(call, None, reason, attempts, None, "")


def _cut_off(sub: Submission, output: BaseModel | None) -> bool:
    """Whether the reply failed to parse because the model was stopped for
    repeating itself or for reaching its length limit."""
    return output is None and sub.detail.finish_reason in CUT_OFF_REASONS


def _review(
    call: Call, sub: Submission, check: Check
) -> tuple[BaseModel | None, tuple[str, ...], tuple[str, ...], bool]:
    """The parsed reply with the repairs made to it, the problems that stop it and
    whether it was cut off."""
    output, found = parse(call.output, sub.content)
    cut = _cut_off(sub, output)
    if output is None:
        return None, (), found, cut
    output, repairs = drop_record_ids(output)
    return output, repairs, found or check(output), cut


async def _attempt(
    ctx: StageContext,
    call: Call,
    attempt: int,
    last: tuple[Sequence[str], bool],
    check: Check,
) -> tuple[CallResult | None, tuple[str, ...], bool]:
    """One attempt: the result when it is accepted or cannot go on, else None, the
    problems of the reply and whether it was cut off."""
    problems, cut_off = last
    request = render_request(call, user_for(call, attempt, problems, cut_off), attempt)
    sub, stopped = await _send(ctx, request)
    if sub is None:
        return _failed(call, stopped or ABORT_REASON, attempt + 1), (), False
    output, repairs, found, cut = _review(call, sub, check)
    ctx.meter.settle(_record(request, call, sub, not found))
    _notify(
        ctx,
        RequestNote(request, "rejected" if found else "applied", sub, None, found),
    )
    if found:
        return None, found, cut
    return (
        CallResult(
            call, output, None, attempt + 1, request.request_id, sub.content, repairs
        ),
        (),
        False,
    )


async def ask(
    ctx: StageContext,
    call: Call,
    check: Check = no_problems,
    last: Check | None = None,
) -> CallResult:
    """Send `call`, validate the reply with the schema and then `check`, and
    retry as the module text says. The final attempt uses `last` when it is
    given, so a stage can take a reply with a defect it records as a finding
    instead of losing the whole output."""
    problems: tuple[str, ...] = ()
    cut_off = False
    for attempt in range(ATTEMPTS):
        chosen = last if last is not None and attempt == ATTEMPTS - 1 else check
        done, problems, cut_off = await _attempt(
            ctx, call, attempt, (problems, cut_off), chosen
        )
        if done is not None:
            return done
    reason = f"{INVALID_AFTER_CORRECTIONS}: {problems[0]}"
    return _failed(call, reason, ATTEMPTS)


async def gather_checked(
    ctx: StageContext,
    calls: Sequence[Call],
    check_of: Callable[[Call], Check],
) -> tuple[CallResult, ...]:
    """Run `calls` concurrently, each with its own check, bounded by the
    context's semaphore, and return the results sorted by question key. The order
    never depends on which call finished first."""
    ordered = sorted(calls, key=lambda c: c.key.text())
    results = await asyncio.gather(*(ask(ctx, c, check_of(c)) for c in ordered))
    return tuple(results)


async def gather_asks(
    ctx: StageContext,
    calls: Sequence[Call],
    check: Check = no_problems,
) -> tuple[CallResult, ...]:
    """`gather_checked` with one check shared by every call."""
    return await gather_checked(ctx, calls, lambda _call: check)


def _question_of(result: CallResult, answer_id: str | None) -> Question:
    call = result.call
    return Question(
        key=call.key,
        status="answered" if result.answered else "unknown",
        deps=QuestionDeps(),
        subjects=call.subjects,
        template_hash=digest(call.system),
        attempts=result.attempts - 1,
        answer=answer_id,
        reason=result.reason,
        obligations=obligations_for(call.key.action),
    )


def _answer_of(result: CallResult, answer_id: str) -> Answer:
    if result.output is None or result.request_id is None:
        raise ValueError(f"{result.call.key.text()} has no accepted reply")
    return Answer(
        id=answer_id,
        question=result.call.key,
        request_id=result.request_id,
        content_digest=digest(result.content),
        payload_json=result.output.model_dump_json(),
        premises=QuestionDeps(),
    )


def _refuse_held(snap: Snapshot, results: Sequence[CallResult]) -> None:
    held = {q.key for q in snap.questions}
    clash = [r.call.key.text() for r in results if r.call.key in held]
    if clash:
        raise ValueError(f"the ledger already holds {clash[0]}")


def record_calls(snap: Snapshot, results: Sequence[CallResult]) -> Snapshot:
    """The snapshot with a question for each result, and an answer for each
    answered one, in key order. A key the ledger already holds raises."""
    ordered = sorted(results, key=lambda r: r.call.key.text())
    _refuse_held(snap, ordered)
    ids = iter(new_ids(snap, "Answer", sum(r.answered for r in ordered)))
    answers = tuple(_answer_of(r, next(ids)) for r in ordered if r.answered)
    by_key = {a.question: a.id for a in answers}
    questions = tuple(_question_of(r, by_key.get(r.call.key)) for r in ordered)
    recorded = with_added(snap, *answers).model_copy(
        update={"questions": (*snap.questions, *questions)}
    )
    return _with_repairs(recorded, ordered)


def _with_repairs(snap: Snapshot, results: Sequence[CallResult]) -> Snapshot:
    """One info finding for each repair made to an accepted reply, so no repair is
    silent."""
    notes = [(r.call, n) for r in results if r.answered for n in r.repairs]
    ids = new_ids(snap, "Finding", len(notes))
    return with_added(
        snap,
        *(
            Finding(
                id=fid,
                rule=SPANS_RULE,
                kind="review",
                severity="info",
                subjects=call.subjects,
                status="open",
                message=f"{call.key.text()}: {note}",
            )
            for fid, (call, note) in zip(ids, notes, strict=True)
        ),
    )
