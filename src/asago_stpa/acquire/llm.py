"""Model profiles and the acquirer that carries a request to a chat model.

A profile file is YAML: each top-level key names a profile and holds its fields.
The optional `stop` field is a list of one to four non-empty strings, sent as the
request's `stop`; an empty list leaves it unset. The optional `stream` field, true
or false (the default), makes the acquirer read the reply as a stream and close
it when blanks run on after the answer (`acquire.stream`).
The optional `structured_mode` is `single` (the default: one call with the strict
schema) or `reason_then_extract` (a plain-text reason call, then an extract call
that holds the strict schema; see `acquire.twostep`). The approved-profiles file
must list the profile's family under `two_step` for the second mode.
A profile secret never reaches a message, a representation or a log line:
validation errors name the field and never the value, `ModelProfile` prints no
key and no header value, and a transport failure reports the error type and the
HTTP status without the text the server or the SDK sent.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar, cast

import openai
import yaml
from openai import AsyncOpenAI
from pydantic import (
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    ValidationError,
    field_validator,
)

from asago_stpa.acquire.approval import require_approved, require_two_step
from asago_stpa.acquire.protocol import (
    Acquirer,
    RenderedRequest,
    Submission,
    TransportError,
    TransportInfo,
    Usage,
)
from asago_stpa.acquire.stream import (
    Streamed,
    StreamInterrupted,
    estimate_tokens,
    read_stream,
)
from asago_stpa.acquire.twostep import TwoStepAcquirer
from asago_stpa.model.base import Frozen

_T = TypeVar("_T")

REQUIRED_FIELDS = ("base_url", "model", "api_key")
OPTIONAL_FIELDS = (
    "context_window",
    "safety_margin",
    "max_completion_tokens",
    "temperature",
    "top_p",
    "top_k",
    "repetition_penalty",
    "seed",
    "headers",
    "enable_thinking",
    "use_guided_decoding",
    "timeout",
    "reasoning_effort",
    "service_tier",
    "service_tier_fallback",
    "sampling_controls",
    "strict_json_schema",
    "json_schema_strict",
    "stop",
    "stream",
    "structured_mode",
)
ALLOWED_FIELDS = frozenset((*REQUIRED_FIELDS, *OPTIONAL_FIELDS))

# Up to four tries, with these pauses before the second, third and fourth. The
# SDK's own retries are off, so this is every try.
ATTEMPTS = 4
PAUSES = (2.0, 8.0, 30.0)
RETRY_STATUS = (408, 429)
# What a note keeps of the message the gateway sent with an error.
NOTE_LIMIT = 300

IN_MEMORY = "<in-memory>"

_Text = Annotated[str, Field(strict=True, pattern=r"\S")]
# A stop sequence may be only whitespace: blank lines are the case it exists for.
_StopSequence = Annotated[str, Field(strict=True, min_length=1)]
_Min1 = Annotated[int, Field(strict=True, ge=1)]
_Min0 = Annotated[int, Field(strict=True, ge=0)]
_NonNegative = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
_UnitInterval = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
_Positive = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]


class ProfileError(ValueError):
    """A profile file or field is unusable.

    `field` names the offending field, or is None when the file itself is the
    problem. The message never holds a value, which can be a credential.
    """

    def __init__(self, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


class ModelProfile(Frozen):
    """One model endpoint and the controls to send with each request.

    `context_window`, `safety_margin`, `use_guided_decoding` and
    `service_tier_fallback` are held but never sent. `headers` become the
    client's default headers; their values are secrets, as a header can carry a
    credential. Building a profile directly raises a pydantic
    `ValidationError` that hides the input values; `load_profile` turns that
    into a `ProfileError`.
    """

    model_config = ConfigDict(hide_input_in_errors=True)

    name: _Text
    base_url: _Text
    model: _Text
    api_key: SecretStr
    context_window: _Min1 | None = None
    safety_margin: _Min0 | None = None
    max_completion_tokens: _Min1 | None = None
    temperature: _NonNegative | None = None
    top_p: _UnitInterval | None = None
    top_k: _Min1 | None = None
    repetition_penalty: _Positive | None = None
    seed: _Min0 | None = None
    headers: tuple[tuple[_Text, SecretStr], ...] | None = None
    enable_thinking: StrictBool | None = None
    use_guided_decoding: StrictBool | None = None
    timeout: _Positive = 600.0
    reasoning_effort: _Text | None = None
    service_tier: _Text | None = None
    service_tier_fallback: _Text | None = None
    sampling_controls: StrictBool = True
    strict_json_schema: StrictBool | None = None
    json_schema_strict: StrictBool = True
    stop: Annotated[tuple[_StopSequence, ...], Field(max_length=4)] | None = None
    stream: StrictBool = False
    structured_mode: Literal["single", "reason_then_extract"] = "single"

    @field_validator("api_key")
    @classmethod
    def _key_is_not_blank(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("the key is blank")
        return value

    @field_validator("strict_json_schema")
    @classmethod
    def _only_false(cls, value: bool | None) -> bool | None:
        if value:
            raise ValueError("only false is allowed")
        return value

    @field_validator("stop")
    @classmethod
    def _empty_stop_is_unset(
        cls, value: tuple[str, ...] | None
    ) -> tuple[str, ...] | None:
        return value or None

    @field_validator("headers", mode="before")
    @classmethod
    def _headers_from_mapping(cls, value: object) -> object:
        if isinstance(value, Mapping):
            return tuple(sorted(value.items(), key=lambda item: str(item[0])))
        if isinstance(value, tuple):
            return value
        raise ValueError("headers must be a mapping")

    def __repr_args__(self) -> Iterator[tuple[str, object]]:
        # Pydantic builds `repr` and `str` from these, so neither shows the key
        # or a header value.
        yield "name", self.name
        yield "model", self.model


def load_profile(path: Path, name: str) -> ModelProfile:
    """The profile `name` of the YAML file at `path`.

    A field that is null counts as absent. An unknown field, a missing required
    field or an invalid value raises `ProfileError` naming the field. A file that
    is missing raises `FileNotFoundError`.
    """
    entry = _entry(path, name)
    unknown = sorted(str(key) for key in entry if key not in ALLOWED_FIELDS)
    if unknown:
        raise ProfileError(
            f"profile {name!r} has unknown fields: {', '.join(unknown)}",
            field=unknown[0],
        )
    present = {key: value for key, value in entry.items() if value is not None}
    try:
        return ModelProfile(name=name, **present)
    except ValidationError as error:
        raise _field_error(name, error) from None


def _entry(path: Path, name: str) -> dict[Any, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        # The parser's message quotes the text near the fault, which may hold a key.
        raise ProfileError(f"profiles file {path} is not valid YAML") from None
    if not isinstance(data, dict) or name not in data:
        raise ProfileError(f"profile {name!r} not found in {path}")
    entry = data[name]
    if not isinstance(entry, dict):
        raise ProfileError(f"profile {name!r} in {path} is not a mapping")
    return entry


def _field_error(name: str, error: ValidationError) -> ProfileError:
    first = error.errors(include_input=False, include_url=False)[0]
    field = str(first["loc"][0])
    kind = "missing" if first["type"] == "missing" else "invalid"
    return ProfileError(f"profile {name!r}: {field} is {kind}", field=field)


def _present(**values: Any) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}


def _extra_body(profile: ModelProfile) -> dict[str, Any]:
    extra = _present(top_k=profile.top_k, repetition_penalty=profile.repetition_penalty)
    if profile.enable_thinking is not None:
        extra["chat_template_kwargs"] = {"enable_thinking": profile.enable_thinking}
    return extra


def _response_format(
    profile: ModelProfile, schema: dict[str, Any], schema_name: str
) -> dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": schema_name,
            "strict": profile.json_schema_strict,
            "schema": schema,
        },
    }


def request_kwargs(
    profile: ModelProfile,
    system: str,
    user: str,
    schema: dict[str, Any],
    schema_name: str,
    plain: bool = False,
) -> dict[str, Any]:
    """The keyword arguments of one chat-completion call.

    The token cap goes as `max_completion_tokens`. `top_k`, `repetition_penalty`
    and `enable_thinking` go in `extra_body`. A profile whose
    `sampling_controls` is false sends no `temperature`, `top_p` or `seed`.
    `stop` goes as a list, and only when the profile sets at least one sequence.
    A `plain` call sends no `response_format`.
    """
    sampling = (
        _present(
            temperature=profile.temperature, top_p=profile.top_p, seed=profile.seed
        )
        if profile.sampling_controls
        else {}
    )
    return {
        "model": profile.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        **(
            {}
            if plain
            else {"response_format": _response_format(profile, schema, schema_name)}
        ),
        "timeout": profile.timeout,
        **_present(
            max_completion_tokens=profile.max_completion_tokens,
            reasoning_effort=profile.reasoning_effort,
            service_tier=profile.service_tier,
            stop=list(profile.stop) if profile.stop else None,
            extra_body=_extra_body(profile) or None,
        ),
        **sampling,
    }


def apply_mode(profile: ModelProfile, acquirer: Acquirer) -> Acquirer:
    """`acquirer` itself for the `single` mode, and a two-step acquirer over it
    for `reason_then_extract`. Put a recorder or a replay inside `acquirer`, so
    each call of the pair has its own line."""
    if profile.structured_mode == "reason_then_extract":
        return TwoStepAcquirer(acquirer)
    return acquirer


def _header_values(profile: ModelProfile) -> dict[str, str] | None:
    if not profile.headers:
        return None
    return {name: value.get_secret_value() for name, value in profile.headers}


def make_client(profile: ModelProfile) -> AsyncOpenAI:
    """A client for the profile's endpoint. The SDK's own retries are off:
    `LlmAcquirer` makes the one retry itself, so a count of tries stays exact."""
    return AsyncOpenAI(
        api_key=profile.api_key.get_secret_value(),
        base_url=profile.base_url,
        max_retries=0,
        default_headers=_header_values(profile),
    )


class LlmAcquirer:
    """Carries a rendered request to a chat model.

    The constructor checks approval first and builds no client for a profile
    that no family covers, and for a profile in `reason_then_extract` mode that
    no `two_step` family covers. It carries one call: a request with
    `reply_format` `text` goes without a schema. `apply_mode` makes the two calls
    of the second mode. `client` replaces the real client, for tests.
    """

    def __init__(
        self,
        profile: ModelProfile,
        families: tuple[str, ...],
        client: Any | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        two_step: tuple[str, ...] = (),
    ) -> None:
        require_approved(profile.name, families, IN_MEMORY)
        if profile.structured_mode == "reason_then_extract":
            require_two_step(profile.name, two_step, IN_MEMORY)
        self._profile = profile
        self._client = make_client(profile) if client is None else client
        self._sleep = sleep

    @property
    def input_room_tokens(self) -> int | None:
        """The tokens the profile leaves for a request's input: the context
        window less the completion cap and the safety margin. None when the
        profile declares no window."""
        window = self._profile.context_window
        if window is None:
            return None
        used = (self._profile.max_completion_tokens or 0) + (
            self._profile.safety_margin or 0
        )
        return max(window - used, 0)

    async def acquire(self, request: RenderedRequest) -> Submission:
        kwargs = request_kwargs(
            self._profile,
            request.system,
            request.user,
            request.reply_schema,
            request.request_id,
            plain=request.reply_format == "text",
        )
        if self._profile.stream:
            return await self._acquire_streamed(request, kwargs)
        response, retries, tries = await self._create(kwargs)
        return Submission(
            request_id=request.request_id,
            content=_content(response),
            acquirer="llm",
            model_profile=self._profile.name,
            usage=_usage(response),
            transport_retries=retries,
            detail=_detail(response, kwargs, tries.notes),
        )

    async def _acquire_streamed(
        self, request: RenderedRequest, kwargs: dict[str, Any]
    ) -> Submission:
        chars = len(request.system) + len(request.user)
        streamed, retries, tries = await self._attempts(
            lambda tries: self._read(kwargs, chars, tries)
        )
        return Submission(
            request_id=request.request_id,
            content=streamed.content,
            acquirer="llm",
            model_profile=self._profile.name,
            usage=Usage(
                input_tokens=streamed.input_tokens + tries.wasted_input,
                output_tokens=streamed.output_tokens + tries.wasted_output,
            ),
            transport_retries=retries,
            detail=TransportInfo(
                finish_reason=streamed.finish_reason,
                reasoning_tokens=streamed.reasoning_tokens,
                max_completion_tokens=kwargs.get("max_completion_tokens"),
                whitespace_cut=streamed.whitespace_cut,
                chunks=streamed.chunks,
                attempt_errors=tuple(tries.notes),
            ),
        )

    async def _read(
        self, kwargs: dict[str, Any], chars: int, tries: "_Tries"
    ) -> Streamed:
        stream = await self._client.chat.completions.create(
            **kwargs, stream=True, stream_options={"include_usage": True}
        )
        try:
            streamed = await read_stream(stream, chars)
        except StreamInterrupted as lost:
            tries.charge(estimate_tokens(chars), estimate_tokens(lost.received))
            raise lost.cause from None
        if _is_empty(streamed):
            tries.charge(max(streamed.input_tokens, estimate_tokens(chars)), 0)
            raise EmptyReply("empty reply", streamed)
        return streamed

    async def _create(self, kwargs: dict[str, Any]) -> tuple[Any, int, "_Tries"]:
        return await self._attempts(
            lambda _: self._client.chat.completions.create(**kwargs)
        )

    async def _attempts(
        self, fetch: Callable[["_Tries"], Awaitable[_T]]
    ) -> tuple[_T, int, "_Tries"]:
        tries = _Tries(secrets=_secrets(self._profile))
        for attempt in range(ATTEMPTS):
            if attempt:
                await self._sleep(PAUSES[attempt - 1])
            try:
                return await fetch(tries), attempt, tries
            except openai.OpenAIError as error:
                tries.fail(error)
                if not _retryable(error):
                    break
        empty = _last_empty(tries)
        if empty is not None:
            # Every try got an empty reply: the ask path takes the last one as
            # a bad reply; the notes keep what the tries were.
            return cast(_T, empty), len(tries.errors) - 1, tries
        raise TransportError(
            _describe(tries.errors),
            notes=tuple(tries.notes),
            attempts=len(tries.errors),
        )


class EmptyReply(openai.OpenAIError):
    """A stream that opened and closed with no chunk, no text and no output
    tokens. The gateway gave no answer, so it counts as a failed try."""

    body = {"message": "empty reply", "code": "empty_reply"}

    def __init__(self, message: str, reply: Streamed) -> None:
        super().__init__(message)
        self.reply = reply


def _is_empty(streamed: Streamed) -> bool:
    return (
        streamed.chunks == 0
        and streamed.reasoning_chunks == 0
        and not streamed.content
        and streamed.output_tokens == 0
        and not streamed.reasoning_tokens
    )


def _last_empty(tries: "_Tries") -> Streamed | None:
    """The last reply when every failed try was an empty one, else None."""
    empties = [e for e in tries.errors if isinstance(e, EmptyReply)]
    if not empties or len(empties) != len(tries.errors):
        return None
    return empties[-1].reply


@dataclass
class _Tries:
    """What the failed tries of one request left: the errors, a note for each,
    and the tokens that failed streams are charged, which no usage reports."""

    secrets: tuple[str, ...] = ()
    errors: list[openai.OpenAIError] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    wasted_input: int = 0
    wasted_output: int = 0

    def fail(self, error: openai.OpenAIError) -> None:
        self.errors.append(error)
        self.notes.append(_note(error, self.secrets))

    def charge(self, input_tokens: int, output_tokens: int) -> None:
        self.wasted_input += input_tokens
        self.wasted_output += output_tokens


def _secrets(profile: ModelProfile) -> tuple[str, ...]:
    values = [profile.api_key.get_secret_value()]
    values += [value.get_secret_value() for _, value in profile.headers or ()]
    return tuple(value for value in values if value)


def _gateway_error(error: openai.OpenAIError) -> tuple[Any, str]:
    """The code and the message the gateway sent in the body of an error. A
    stream error event and an HTTP error body both put them in a mapping,
    sometimes under `error`."""
    body = getattr(error, "body", None)
    if isinstance(body, Mapping) and isinstance(body.get("error"), Mapping):
        body = body["error"]
    if isinstance(body, Mapping):
        return body.get("code"), str(body.get("message") or "")
    return None, str(getattr(error, "message", "") or "")


def _note(error: openai.OpenAIError, secrets: Sequence[str]) -> str:
    """One line for a failed try: the class, the HTTP status when there is one,
    the code and the message of the gateway, cut to `NOTE_LIMIT`. A secret of the
    profile never appears in it."""
    code, message = _gateway_error(error)
    status = getattr(error, "status_code", None)
    text = " ".join(message.split())
    for secret in secrets:
        text = text.replace(secret, "<secret>")
    head = f"{type(error).__name__} status={status} code={code}"
    return f"{head}: {text[:NOTE_LIMIT]}"


def _retryable(error: openai.OpenAIError) -> bool:
    """A timeout is not retried: it waited the whole timeout already. A
    connection error, a bare API error (a gateway error event inside a stream),
    a status 408 or 429 and a status of 500 or more are."""
    if isinstance(error, openai.APITimeoutError):
        return False
    if isinstance(error, openai.APIStatusError):
        return error.status_code in RETRY_STATUS or error.status_code >= 500
    return isinstance(error, openai.APIError | EmptyReply)


# What servers write in the 400 for a request that passes the context window.
_CONTEXT_LENGTH = re.compile(
    r"context.{0,20}(length|window)|maximum.{0,20}tokens|too many tokens"
    r"|reduce the length|input.{0,20}too long",
    re.IGNORECASE | re.DOTALL,
)


def _context_length(error: openai.OpenAIError) -> bool:
    return (
        isinstance(error, openai.APIStatusError)
        and error.status_code == 400
        and _CONTEXT_LENGTH.search(error.message) is not None
    )


def _describe(failures: Sequence[openai.OpenAIError]) -> str:
    # The SDK's message can quote the response body, which can echo a credential,
    # so the text names the error type and the status only. A context-length
    # failure is named in fixed words: the matched message is never repeated.
    last = failures[-1]
    if _context_length(last):
        return (
            f"model request failed after {len(failures)} attempt(s): the request "
            "was larger than the model's context window (HTTP 400)"
        )
    status = (
        f" (HTTP {last.status_code})" if isinstance(last, openai.APIStatusError) else ""
    )
    return (
        f"model request failed after {len(failures)} attempt(s): "
        f"{type(last).__name__}{status}"
    )


def _content(response: Any) -> str:
    choices = response.choices
    return (choices[0].message.content if choices else None) or ""


def _detail(
    response: Any, sent: dict[str, Any], notes: Sequence[str] = ()
) -> TransportInfo:
    """The finish reason and the reasoning tokens of a response, each None when
    the response lacks it or holds a value of another type, and the token cap in
    the request `sent`, None when the request set none. A fake client may
    return any object, so every read of the response is defensive."""
    return TransportInfo(
        finish_reason=_finish_reason(response),
        reasoning_tokens=_reasoning_tokens(response),
        max_completion_tokens=sent.get("max_completion_tokens"),
        attempt_errors=tuple(notes),
    )


def _finish_reason(response: Any) -> str | None:
    choices = getattr(response, "choices", None)
    if not choices:
        return None
    reason = getattr(choices[0], "finish_reason", None)
    return reason if isinstance(reason, str) else None


def _reasoning_tokens(response: Any) -> int | None:
    # OpenAI-compatible servers report them under `completion_tokens_details`.
    usage = getattr(response, "usage", None)
    details = getattr(usage, "completion_tokens_details", None)
    count = getattr(details, "reasoning_tokens", None)
    if isinstance(count, bool) or not isinstance(count, int):
        return None
    return count


def _usage(response: Any) -> Usage:
    usage = response.usage
    if usage is None:
        return Usage()
    return Usage(
        input_tokens=usage.prompt_tokens, output_tokens=usage.completion_tokens
    )
