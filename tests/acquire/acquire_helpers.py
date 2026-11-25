"""Helpers for the acquisition tests: a fake key built at run time, an acquirer
that replies with fixed text, a chat client that follows a script and the errors
and replies of the SDK built without a network."""

from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import openai
import yaml
from openai.types.chat import ChatCompletion

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage

try:  # the SDK's HTTP library is `httpx2` from release 3 and `httpx` before it
    import httpx2 as httpx
except ImportError:
    import httpx

# Built at run time, so no key literal sits in the repository.
FAKE_KEY = "sk-" + "proj-" + "SECRET" + "0" * 24
URL = "http://a.invalid/v1"
REQUEST = httpx.Request("POST", URL)


class FakeAcquirer:
    """An acquirer that answers every request with the same text."""

    def __init__(
        self,
        content: str,
        acquirer: str = "fake",
        model_profile: str | None = None,
        usage: Usage | None = None,
    ) -> None:
        self.content = content
        self.acquirer = acquirer
        self.model_profile = model_profile
        self.usage = usage or Usage()
        self.calls: list[RenderedRequest] = []

    async def acquire(self, request: RenderedRequest) -> Submission:
        self.calls.append(request)
        return Submission(
            request_id=request.request_id,
            content=self.content,
            acquirer=self.acquirer,
            model_profile=self.model_profile,
            usage=self.usage,
        )


class ScriptedClient:
    """A chat client whose calls follow a script: an exception is raised and any
    other item is returned. A call past the end of the script raises IndexError."""

    def __init__(self, script: Sequence[Any]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.script[len(self.calls) - 1]
        if isinstance(item, Exception):
            raise item
        return item


_STATUS_ERRORS: dict[int, type[openai.APIStatusError]] = {
    400: openai.BadRequestError,
    401: openai.AuthenticationError,
    403: openai.PermissionDeniedError,
    404: openai.NotFoundError,
    409: openai.ConflictError,
    422: openai.UnprocessableEntityError,
    429: openai.RateLimitError,
}


def status_error(status: int, message: str = "failed") -> openai.APIStatusError:
    """The SDK error for an HTTP status."""
    response = httpx.Response(status, request=REQUEST)
    if status >= 500:
        return openai.InternalServerError(message, response=response, body=None)
    kind = _STATUS_ERRORS.get(status, openai.APIStatusError)
    return kind(message, response=response, body=None)


def connection_error(message: str = "Connection error.") -> openai.APIConnectionError:
    return openai.APIConnectionError(message=message, request=REQUEST)


def timeout_error() -> openai.APITimeoutError:
    return openai.APITimeoutError(request=REQUEST)


def completion(
    content: str | None = "{}", usage: tuple[int, int] | None = (10, 5)
) -> ChatCompletion:
    """A chat completion as the SDK parses it."""
    body: dict[str, Any] = {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 0,
        "model": "model-a",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": content},
            }
        ],
    }
    if usage is not None:
        body["usage"] = {
            "prompt_tokens": usage[0],
            "completion_tokens": usage[1],
            "total_tokens": sum(usage),
        }
    return ChatCompletion.model_validate(body)


def profile_entry(**fields: Any) -> dict[str, Any]:
    """The fields of a made-up profile, with the given fields added or replaced."""
    return {"base_url": URL, "model": "model-a", "api_key": FAKE_KEY} | fields


def write_profiles(path: Path, profiles: dict[str, Any]) -> Path:
    path.write_text(yaml.safe_dump(profiles))
    return path


def profiles_file(tmp_path: Path) -> Path:
    """A profiles file of three made-up profiles that exercise different controls."""
    data = {
        "fam-alpha-65k": profile_entry(
            context_window=65536,
            max_completion_tokens=8192,
            temperature=0.2,
            top_p=0.95,
            top_k=64,
            timeout=300,
        ),
        "fam-beta": {
            **profile_entry(
                context_window=131072,
                max_completion_tokens=16384,
                temperature=0.6,
                top_p=0.95,
                reasoning_effort="low",
                timeout=600,
            ),
            "base_url": "http://b.invalid/v1",
            "model": "model-b",
        },
        "fam-gamma": {
            **profile_entry(
                context_window=200000,
                max_completion_tokens=32000,
                reasoning_effort="high",
                sampling_controls=False,
                strict_json_schema=False,
                json_schema_strict=True,
                timeout=900,
            ),
            "base_url": "http://c.invalid/v1",
            "model": "model-c",
        },
    }
    return write_profiles(tmp_path / "profiles.yaml", data)
