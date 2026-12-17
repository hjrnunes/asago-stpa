"""What the live acquirer reads from a response besides its text and tokens: the
finish reason and the reasoning tokens. Both feed the diagnostics log only."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from acquire_helpers import (
    FakeAcquirer,
    ScriptedClient,
    completion,
    profile_entry,
    profiles_file,
    write_profiles,
)
from openai.types.chat import ChatCompletion

from asago_stpa.acquire.llm import LlmAcquirer, load_profile
from asago_stpa.acquire.protocol import Submission, TransportInfo, Usage
from asago_stpa.acquire.replay import Recorder


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    def refuse(**kwargs):
        raise AssertionError("a test built a real client")

    monkeypatch.setattr("asago_stpa.acquire.llm.AsyncOpenAI", refuse)


def detail_of(tmp_path, rendered, response: Any) -> TransportInfo:
    profile = load_profile(profiles_file(tmp_path), "fam-alpha-65k")
    acquirer = LlmAcquirer(profile, ("fam-alpha",), client=ScriptedClient([response]))
    return asyncio.run(acquirer.acquire(rendered)).detail


def reply(
    finish_reason: Any = "stop",
    reasoning: Any = 4,
    *,
    choices: Any = None,
    usage: Any = "built",
) -> SimpleNamespace:
    """A response as a fake client may build it, with the fields given."""
    if choices is None:
        message = SimpleNamespace(content="{}")
        choices = [SimpleNamespace(finish_reason=finish_reason, message=message)]
    if usage == "built":
        details = SimpleNamespace(reasoning_tokens=reasoning)
        usage = SimpleNamespace(
            prompt_tokens=3, completion_tokens=2, completion_tokens_details=details
        )
    return SimpleNamespace(choices=choices, usage=usage)


def test_a_submission_holds_no_detail_by_default():
    sub = Submission(
        request_id="r",
        content="{}",
        acquirer="fake",
        model_profile=None,
        usage=Usage(),
    )
    assert sub.detail == TransportInfo(finish_reason=None, reasoning_tokens=None)


def test_the_finish_reason_and_reasoning_tokens_of_a_response_are_read(
    tmp_path, rendered
):
    detail = detail_of(tmp_path, rendered, reply("length", 4096))
    assert detail == TransportInfo(
        finish_reason="length", reasoning_tokens=4096, max_completion_tokens=8192
    )


def test_a_parsed_sdk_completion_gives_its_details(tmp_path, rendered):
    body = completion().model_dump()
    body["choices"][0]["finish_reason"] = "length"
    body["usage"]["completion_tokens_details"] = {"reasoning_tokens": 7}
    detail = detail_of(tmp_path, rendered, ChatCompletion.model_validate(body))
    assert detail == TransportInfo(
        finish_reason="length", reasoning_tokens=7, max_completion_tokens=8192
    )


def test_a_parsed_sdk_completion_without_details_gives_none(tmp_path, rendered):
    detail = detail_of(tmp_path, rendered, completion())
    assert detail == TransportInfo(
        finish_reason="stop", reasoning_tokens=None, max_completion_tokens=8192
    )


def test_a_zero_reasoning_count_is_kept(tmp_path, rendered):
    assert detail_of(tmp_path, rendered, reply("stop", 0)).reasoning_tokens == 0


@pytest.mark.parametrize("value", [None, "7", 7.0, True, [7], object()])
def test_a_reasoning_count_of_another_type_is_none(tmp_path, rendered, value):
    assert detail_of(tmp_path, rendered, reply("stop", value)).reasoning_tokens is None


@pytest.mark.parametrize("value", [None, 3, ["stop"], object()])
def test_a_finish_reason_of_another_type_is_none(tmp_path, rendered, value):
    assert detail_of(tmp_path, rendered, reply(value, 1)).finish_reason is None


def test_a_response_without_usage_has_no_reasoning_tokens(tmp_path, rendered):
    detail = detail_of(tmp_path, rendered, reply("stop", usage=None))
    assert detail == TransportInfo(
        finish_reason="stop", reasoning_tokens=None, max_completion_tokens=8192
    )


def test_usage_without_details_has_no_reasoning_tokens(tmp_path, rendered):
    usage = SimpleNamespace(prompt_tokens=3, completion_tokens=2)
    detail = detail_of(tmp_path, rendered, reply("stop", usage=usage))
    assert detail.reasoning_tokens is None and detail.finish_reason == "stop"


def test_usage_with_null_details_has_no_reasoning_tokens(tmp_path, rendered):
    usage = SimpleNamespace(
        prompt_tokens=3, completion_tokens=2, completion_tokens_details=None
    )
    detail = detail_of(tmp_path, rendered, reply("stop", usage=usage))
    assert detail.reasoning_tokens is None


@pytest.mark.parametrize("choices", [[], ()])
def test_a_response_without_choices_has_no_finish_reason(tmp_path, rendered, choices):
    detail = detail_of(tmp_path, rendered, reply(choices=choices))
    assert detail == TransportInfo(
        finish_reason=None, reasoning_tokens=4, max_completion_tokens=8192
    )


def test_the_first_choice_gives_the_finish_reason(tmp_path, rendered):
    message = SimpleNamespace(content="{}")
    choices = (
        SimpleNamespace(finish_reason="stop", message=message),
        SimpleNamespace(finish_reason="length", message=message),
    )
    assert detail_of(tmp_path, rendered, reply(choices=choices)).finish_reason == "stop"


def test_a_choice_without_a_finish_reason_gives_none(tmp_path, rendered):
    choices = [SimpleNamespace(message=SimpleNamespace(content="{}"))]
    assert detail_of(tmp_path, rendered, reply(choices=choices)).finish_reason is None


def test_only_the_finish_reason_of_the_detail_is_part_of_a_replay_line(
    tmp_path, rendered
):
    inner = FakeAcquirer("{}", usage=Usage(input_tokens=3, output_tokens=2))

    async def with_detail(request):
        sub = await inner.acquire(request)
        return sub.model_copy(
            update={"detail": TransportInfo(finish_reason="length", reasoning_tokens=9)}
        )

    path = tmp_path / "r.jsonl"
    wrapped = SimpleNamespace(acquire=with_detail)
    asyncio.run(Recorder(wrapped, path).acquire(rendered))
    (line,) = path.read_text().splitlines()
    data = json.loads(line)
    assert sorted(data) == [
        "acquirer",
        "content",
        "finish_reason",
        "key",
        "model_profile",
        "usage",
    ]
    assert data["finish_reason"] == "length"
    assert data["usage"] == {"input_tokens": 3, "output_tokens": 2}
    assert "reasoning" not in line


def test_the_detail_holds_the_token_cap_the_request_sent(tmp_path, rendered):
    profile = load_profile(profiles_file(tmp_path), "fam-beta")
    client = ScriptedClient([completion()])
    acquirer = LlmAcquirer(profile, ("fam-beta",), client=client)
    detail = asyncio.run(acquirer.acquire(rendered)).detail
    (call,) = client.calls
    assert detail.max_completion_tokens == call["max_completion_tokens"] == 16384


def test_the_detail_has_no_token_cap_when_the_request_sent_none(tmp_path, rendered):
    path = write_profiles(
        tmp_path / "none.yaml",
        {"fam-open": profile_entry(context_window=65536)},
    )
    client = ScriptedClient([completion()])
    acquirer = LlmAcquirer(load_profile(path, "fam-open"), ("fam-open",), client=client)
    detail = asyncio.run(acquirer.acquire(rendered)).detail
    assert "max_completion_tokens" not in client.calls[0]
    assert detail.max_completion_tokens is None
