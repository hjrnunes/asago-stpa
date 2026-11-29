"""Model profiles and the acquirer that carries a request to a chat model.

A profile file is YAML: each top-level key names a profile and holds its fields.
The optional `stop` field is a list of one to four non-empty strings, sent as the
request's `stop`; an empty list leaves it unset. The optional `stream` field, true
or false (the default), makes the acquirer read the reply as a stream and close
it when blanks run on after the answer (`acquire.stream`).
A profile secret never reaches a message, a representation or a log line:
validation errors name the field and never the value, `ModelProfile` prints no
key and no header value, and a transport failure reports the error type and the
HTTP status without the text the server or the SDK sent.
"""

import re
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Annotated, Any, TypeVar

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

from asago_stpa.acquire.approval import require_approved
from asago_stpa.acquire.protocol import (
    RenderedRequest,
    Submission,
    TransportError,
    TransportInfo,
    Usage,
)
from asago_stpa.acquire.stream import Streamed, read_stream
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
)
ALLOWED_FIELDS = frozenset((*REQUIRED_FIELDS, *OPTIONAL_FIELDS))

# One call and one retry. The SDK's own retries are off, so this is every try.
ATTEMPTS = 2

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


def request_kwargs(
    profile: ModelProfile,
    system: str,
    user: str,
    schema: dict[str, Any],
    schema_name: str,
) -> dict[str, Any]:
    """The keyword arguments of one chat-completion call.

    The token cap goes as `max_completion_tokens`. `top_k`, `repetition_penalty`
    and `enable_thinking` go in `extra_body`. A profile whose
    `sampling_controls` is false sends no `temperature`, `top_p` or `seed`.
    `stop` goes as a list, and only when the profile sets at least one sequence.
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
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": schema_name,
                "strict": profile.json_schema_strict,
                "schema": schema,
            },
        },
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
    that no family covers. `client` replaces the real client, for tests.
    """

    def __init__(
        self,
        profile: ModelProfile,
        families: tuple[str, ...],
        client: Any | None = None,
    ) -> None:
        require_approved(profile.name, families, IN_MEMORY)
        self._profile = profile
        self._client = make_client(profile) if client is None else client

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
        )
        if self._profile.stream:
            return await self._acquire_streamed(request, kwargs)
        response, retries = await self._create(kwargs)
        return Submission(
            request_id=request.request_id,
            content=_content(response),
            acquirer="llm",
            model_profile=self._profile.name,
            usage=_usage(response),
            transport_retries=retries,
            detail=_detail(response, kwargs),
        )

    async def _acquire_streamed(
        self, request: RenderedRequest, kwargs: dict[str, Any]
    ) -> Submission:
        chars = len(request.system) + len(request.user)
        streamed, retries = await self._attempts(lambda: self._read(kwargs, chars))
        return Submission(
            request_id=request.request_id,
            content=streamed.content,
            acquirer="llm",
            model_profile=self._profile.name,
            usage=Usage(
                input_tokens=streamed.input_tokens,
                output_tokens=streamed.output_tokens,
            ),
            transport_retries=retries,
            detail=TransportInfo(
                finish_reason=streamed.finish_reason,
                reasoning_tokens=streamed.reasoning_tokens,
                max_completion_tokens=kwargs.get("max_completion_tokens"),
                whitespace_cut=streamed.whitespace_cut,
            ),
        )

    async def _read(self, kwargs: dict[str, Any], chars: int) -> Streamed:
        stream = await self._client.chat.completions.create(
            **kwargs, stream=True, stream_options={"include_usage": True}
        )
        return await read_stream(stream, chars)

    async def _create(self, kwargs: dict[str, Any]) -> tuple[Any, int]:
        return await self._attempts(
            lambda: self._client.chat.completions.create(**kwargs)
        )

    async def _attempts(self, fetch: Callable[[], Awaitable[_T]]) -> tuple[_T, int]:
        failures: list[openai.OpenAIError] = []
        for attempt in range(ATTEMPTS):
            try:
                return await fetch(), attempt
            except openai.OpenAIError as error:
                failures.append(error)
                if not _retryable(error):
                    break
        raise TransportError(_describe(failures))


def _retryable(error: openai.OpenAIError) -> bool:
    if isinstance(error, openai.APITimeoutError):
        return False
    if isinstance(error, openai.APIConnectionError):
        return True
    return isinstance(error, openai.APIStatusError) and error.status_code >= 500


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


def _detail(response: Any, sent: dict[str, Any]) -> TransportInfo:
    """The finish reason and the reasoning tokens of a response, each None when
    the response lacks it or holds a value of another type, and the token cap in
    the request `sent`, None when the request set none. A fake client may
    return any object, so every read of the response is defensive."""
    return TransportInfo(
        finish_reason=_finish_reason(response),
        reasoning_tokens=_reasoning_tokens(response),
        max_completion_tokens=sent.get("max_completion_tokens"),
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
