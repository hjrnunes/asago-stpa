"""The retry of a request: which errors, how often, the pauses, the charge of
a failed stream, and the notes that say what the gateway sent."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import openai
import pytest
from acquire_helpers import (
    FAKE_KEY,
    REQUEST,
    URL,
    ScriptedClient,
    completion,
    status_error,
    timeout_error,
)
from test_stream import ANSWER, FakeStream, chunk, usage_chunk

from asago_stpa.acquire import llm
from asago_stpa.acquire.llm import LlmAcquirer, ModelProfile
from asago_stpa.acquire.protocol import TransportError
from asago_stpa.acquire.replay import Recorder
from asago_stpa.acquire.stream import estimate_tokens


class Sleeps:
    def __init__(self) -> None:
        self.seen: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seen.append(seconds)


class BrokenStream(FakeStream):
    """A stream that gives its chunks and then raises."""

    def __init__(self, chunks: list[Any], error: Exception) -> None:
        super().__init__(chunks)
        self.error = error

    async def __anext__(self) -> Any:
        if self.read >= len(self.chunks):
            raise self.error
        return await super().__anext__()


def stream_error(message: str = "boom", code: Any = "overloaded") -> openai.APIError:
    """What the SDK raises for an error event inside a stream."""
    return openai.APIError(
        "An error occurred during streaming",
        REQUEST,
        body={"message": message, "code": code},
    )


def acquire(client: ScriptedClient, rendered, sleep=None, **fields: Any):
    profile = ModelProfile(
        name="fam-x", base_url=URL, model="m", api_key=FAKE_KEY, **fields
    )
    sleeps = sleep if sleep is not None else Sleeps()
    acquirer = LlmAcquirer(profile, ("fam-x",), client=client, sleep=sleeps)
    return asyncio.run(acquirer.acquire(rendered)), sleeps


def acquire_failing(client: ScriptedClient, rendered, **fields: Any):
    with pytest.raises(TransportError) as raised:
        acquire(client, rendered, **fields)
    return raised.value


@pytest.fixture
def real_pauses(monkeypatch):
    monkeypatch.setattr(llm, "PAUSES", (2.0, 8.0, 30.0))


GOOD = lambda: FakeStream([chunk(ANSWER, "stop"), usage_chunk(50, 9)])  # noqa: E731


def test_an_error_event_in_a_stream_is_retried_and_the_second_try_answers(
    rendered, real_pauses
):
    broken = BrokenStream([chunk(ANSWER[:10])], stream_error())
    client = ScriptedClient([broken, GOOD()])
    submission, sleeps = acquire(client, rendered, stream=True)
    assert submission.content == ANSWER
    assert submission.transport_retries == 1
    assert sleeps.seen == [2.0]
    assert len(client.calls) == 2
    assert broken.closed


def test_a_failed_stream_is_charged_to_the_token_cap(rendered):
    chars = len(rendered.system) + len(rendered.user)
    broken = BrokenStream([chunk("x" * 100), chunk("y" * 51)], stream_error())
    client = ScriptedClient([broken, GOOD()])
    submission, _ = acquire(client, rendered, stream=True)
    assert submission.usage.input_tokens == 50 + estimate_tokens(chars)
    assert submission.usage.output_tokens == 9 + estimate_tokens(151)


def test_an_error_before_the_stream_opens_is_not_charged(rendered):
    client = ScriptedClient([stream_error(), GOOD()])
    submission, _ = acquire(client, rendered, stream=True)
    assert (submission.usage.input_tokens, submission.usage.output_tokens) == (50, 9)


def test_only_the_completed_reply_is_recorded(rendered, tmp_path):
    broken = BrokenStream([chunk('{"children": {"c1"')], stream_error())
    client = ScriptedClient([broken, GOOD()])
    profile = ModelProfile(
        name="fam-x", base_url=URL, model="m", api_key=FAKE_KEY, stream=True
    )
    acquirer = LlmAcquirer(profile, ("fam-x",), client=client, sleep=Sleeps())
    path = tmp_path / "replay.jsonl"
    asyncio.run(Recorder(acquirer, path).acquire(rendered))
    lines = path.read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["content"] == ANSWER


def test_the_pauses_are_two_eight_and_thirty_seconds(rendered, real_pauses):
    errors = [stream_error()] * 3
    broken = [BrokenStream([], error) for error in errors]
    client = ScriptedClient([*broken, GOOD()])
    submission, sleeps = acquire(client, rendered, stream=True)
    assert sleeps.seen == [2.0, 8.0, 30.0]
    assert submission.transport_retries == 3


def test_the_tries_run_out_after_four_and_the_error_says_so(rendered, real_pauses):
    client = ScriptedClient([BrokenStream([], stream_error()) for _ in range(5)])
    sleeps = Sleeps()
    profile = ModelProfile(
        name="fam-x", base_url=URL, model="m", api_key=FAKE_KEY, stream=True
    )
    acquirer = LlmAcquirer(profile, ("fam-x",), client=client, sleep=sleeps)
    with pytest.raises(TransportError) as raised:
        asyncio.run(acquirer.acquire(rendered))
    error = raised.value
    assert len(client.calls) == 4
    assert str(error) == "model request failed after 4 attempt(s): APIError"
    assert error.attempts == 4 and len(error.notes) == 4
    assert sleeps.seen == [2.0, 8.0, 30.0]


@pytest.mark.parametrize("status", [408, 429])
def test_a_slow_or_limited_request_is_retried(rendered, status, real_pauses):
    client = ScriptedClient([status_error(status), GOOD()])
    submission, sleeps = acquire(client, rendered, stream=True)
    assert submission.transport_retries == 1 and sleeps.seen == [2.0]


@pytest.mark.parametrize("status", [400, 401])
def test_a_client_error_is_not_retried_and_does_not_pause(rendered, status):
    client = ScriptedClient([status_error(status), GOOD()])
    error = acquire_failing(client, rendered, stream=True)
    assert len(client.calls) == 1 and error.attempts == 1


def test_a_timeout_is_not_retried_in_a_stream(rendered):
    client = ScriptedClient([BrokenStream([chunk("ab")], timeout_error()), GOOD()])
    error = acquire_failing(client, rendered, stream=True)
    assert len(client.calls) == 1 and error.attempts == 1


def test_a_bare_api_error_is_retried_without_a_stream(rendered):
    client = ScriptedClient([stream_error(), llm_completion()])
    submission, _ = acquire(client, rendered)
    assert submission.transport_retries == 1


def llm_completion():
    return completion('{"a": 1}')


def test_a_note_names_the_class_status_code_and_message(rendered):
    client = ScriptedClient([BrokenStream([], stream_error("upstream  reset")), GOOD()])
    submission, _ = acquire(client, rendered, stream=True)
    assert submission.detail.attempt_errors == (
        "APIError status=None code=overloaded: upstream reset",
    )


def test_a_note_of_an_http_error_reads_the_error_body(rendered):
    body = {"error": {"message": "slow down", "code": "rate_limited"}}
    error = openai.RateLimitError(
        "Error code: 429 - raw",
        response=status_error(429).response,
        body=body,
    )
    client = ScriptedClient([error, GOOD()])
    submission, _ = acquire(client, rendered, stream=True)
    assert submission.detail.attempt_errors == (
        "RateLimitError status=429 code=rate_limited: slow down",
    )


def test_a_note_is_cut_and_holds_no_secret(rendered):
    message = "denied for " + FAKE_KEY + " " + "z" * 1000
    client = ScriptedClient([BrokenStream([], stream_error(message)), GOOD()])
    submission, _ = acquire(client, rendered, stream=True)
    note = submission.detail.attempt_errors[0]
    assert "SECRET" not in note and "<secret>" in note
    head, _, text = note.partition(": ")
    assert len(text) == llm.NOTE_LIMIT


def test_a_note_without_a_body_uses_the_sdk_message(rendered):
    client = ScriptedClient([status_error(500, "gateway down"), GOOD()])
    submission, _ = acquire(client, rendered, stream=True)
    assert submission.detail.attempt_errors == (
        "InternalServerError status=500 code=None: gateway down",
    )


def test_the_stream_counts_its_content_chunks(rendered):
    client = ScriptedClient(
        [FakeStream([chunk("a"), chunk(None), chunk("b", "stop"), usage_chunk(1, 1)])]
    )
    submission, _ = acquire(client, rendered, stream=True)
    assert submission.detail.chunks == 2


def test_an_empty_stream_is_a_failed_try_and_the_second_try_answers(
    rendered, real_pauses
):
    empty = FakeStream([])
    client = ScriptedClient([empty, GOOD()])
    submission, sleeps = acquire(client, rendered, stream=True)
    assert submission.content == ANSWER
    assert submission.transport_retries == 1
    assert sleeps.seen == [2.0]
    assert len(client.calls) == 2
    assert empty.closed
    assert submission.detail.attempt_errors == (
        "EmptyReply status=None code=empty_reply: empty reply",
    )


def test_empty_streams_to_the_limit_return_the_empty_reply(rendered, real_pauses):
    client = ScriptedClient([FakeStream([]) for _ in range(5)])
    submission, sleeps = acquire(client, rendered, stream=True)
    assert len(client.calls) == 4
    assert submission.content == "" and submission.transport_retries == 3
    assert len(submission.detail.attempt_errors) == 4
    assert all(n.startswith("EmptyReply") for n in submission.detail.attempt_errors)
    assert sleeps.seen == [2.0, 8.0, 30.0]


def test_an_interrupted_try_among_empty_ones_still_ends_in_a_transport_error(
    rendered, real_pauses
):
    tries = [BrokenStream([], stream_error()), *[FakeStream([]) for _ in range(3)]]
    error = acquire_failing(ScriptedClient(tries), rendered, stream=True)
    assert error.attempts == 4 and len(error.notes) == 4
    assert error.notes[0].startswith("APIError")
    assert error.notes[3].startswith("EmptyReply")


def test_a_stream_of_reasoning_chunks_only_is_not_empty(rendered):
    thought = SimpleNamespace(content=None, reasoning_content="hmm")
    piece = SimpleNamespace(
        choices=[SimpleNamespace(delta=thought, finish_reason=None)], usage=None
    )
    client = ScriptedClient([FakeStream([piece, chunk(None, "length")])])
    submission, _ = acquire(client, rendered, stream=True)
    assert submission.content == "" and submission.transport_retries == 0
    assert submission.detail.finish_reason == "length"


def test_a_stream_that_reports_reasoning_tokens_is_not_empty(rendered):
    stream = FakeStream([chunk(None, "length"), usage_chunk(50, 0, 9)])
    submission, _ = acquire(ScriptedClient([stream]), rendered, stream=True)
    assert submission.transport_retries == 0
    assert submission.detail.reasoning_tokens == 9


def test_a_stream_with_only_a_usage_block_and_no_text_is_not_retried(rendered):
    client = ScriptedClient([FakeStream([chunk(None, "stop"), usage_chunk(50, 3)])])
    submission, _ = acquire(client, rendered, stream=True)
    assert submission.content == "" and submission.transport_retries == 0


def test_the_input_of_an_empty_try_is_charged(rendered):
    chars = len(rendered.system) + len(rendered.user)
    client = ScriptedClient([FakeStream([]), GOOD()])
    submission, _ = acquire(client, rendered, stream=True)
    assert submission.usage.input_tokens == 50 + estimate_tokens(chars)
    assert submission.usage.output_tokens == 9


def test_a_retried_empty_reply_replays_as_the_good_reply(rendered, tmp_path):
    client = ScriptedClient([FakeStream([]), GOOD()])
    profile = ModelProfile(
        name="fam-x", base_url=URL, model="m", api_key=FAKE_KEY, stream=True
    )
    acquirer = LlmAcquirer(profile, ("fam-x",), client=client, sleep=Sleeps())
    path = tmp_path / "replay.jsonl"
    asyncio.run(Recorder(acquirer, path).acquire(rendered))
    lines = path.read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["content"] == ANSWER
