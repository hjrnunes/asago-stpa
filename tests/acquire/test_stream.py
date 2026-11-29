"""The streamed reply: it ends when blanks run on after the answer."""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from acquire_helpers import FAKE_KEY, URL, ScriptedClient, connection_error

from asago_stpa.acquire.llm import LlmAcquirer, ModelProfile
from asago_stpa.acquire.stream import (
    CHARS_PER_TOKEN,
    WHITESPACE_LIMIT,
    WHITESPACE_REASON,
    read_stream,
)

ANSWER = '{"children": {"c1": {"a": 1}}'


def chunk(text: str | None = None, reason: str | None = None) -> Any:
    delta = SimpleNamespace(content=text)
    choice = SimpleNamespace(delta=delta, finish_reason=reason)
    return SimpleNamespace(choices=[choice], usage=None)


def usage_chunk(prompt: int, completion: int, reasoning: int | None = None) -> Any:
    details = None if reasoning is None else SimpleNamespace(reasoning_tokens=reasoning)
    usage = SimpleNamespace(
        prompt_tokens=prompt,
        completion_tokens=completion,
        completion_tokens_details=details,
    )
    return SimpleNamespace(choices=[], usage=usage)


class FakeStream:
    def __init__(self, chunks: list[Any]) -> None:
        self.chunks = chunks
        self.read = 0
        self.closed = False

    def __aiter__(self) -> "FakeStream":
        return self

    async def __anext__(self) -> Any:
        if self.read >= len(self.chunks):
            raise StopAsyncIteration
        self.read += 1
        return self.chunks[self.read - 1]

    async def close(self) -> None:
        self.closed = True


def run(stream: FakeStream, input_chars: int = 100):
    return asyncio.run(read_stream(stream, input_chars))


def test_a_reply_that_ends_by_itself_keeps_its_text_and_usage():
    stream = FakeStream(
        [chunk(ANSWER[:10]), chunk(ANSWER[10:], "stop"), usage_chunk(30, 7, 2)]
    )
    streamed = run(stream)
    assert streamed.content == ANSWER
    assert (streamed.finish_reason, streamed.whitespace_cut) == ("stop", None)
    assert (streamed.input_tokens, streamed.output_tokens) == (30, 7)
    assert streamed.reasoning_tokens == 2
    assert stream.closed


def test_a_blank_run_at_the_limit_is_not_cut():
    blanks = " \r\n" * (WHITESPACE_LIMIT // 3) + "  "
    assert len(blanks) == WHITESPACE_LIMIT
    streamed = run(FakeStream([chunk(ANSWER), chunk(blanks), chunk(None, "stop")]))
    assert streamed.content == ANSWER + blanks
    assert streamed.whitespace_cut is None


def test_blanks_inside_the_reply_count_from_the_last_other_character():
    blanks = " " * (WHITESPACE_LIMIT - 1)
    chunks = [chunk(ANSWER), chunk(blanks), chunk("x"), chunk(blanks), chunk("y")]
    streamed = run(FakeStream(chunks))
    assert streamed.content == ANSWER + blanks + "x" + blanks + "y"
    assert streamed.whitespace_cut is None


def test_a_runaway_is_cut_to_the_limit_and_the_stream_is_closed():
    runaway = [chunk(" \r\n" * 100) for _ in range(1000)]
    stream = FakeStream([chunk(ANSWER), *runaway, chunk(None, "length")])
    streamed = run(stream, input_chars=1000)
    assert streamed.content.startswith(ANSWER)
    assert streamed.content[len(ANSWER) :].strip() == ""
    assert len(streamed.content) - len(ANSWER) == WHITESPACE_LIMIT
    assert streamed.finish_reason == WHITESPACE_REASON
    received = len(ANSWER) + 300 * stream.read - 300
    assert streamed.whitespace_cut == received - len(streamed.content)
    assert stream.read < 30
    assert stream.closed


def test_a_cut_stream_charges_the_estimated_tokens():
    stream = FakeStream([chunk(ANSWER), chunk(" " * 5000)])
    streamed = run(stream, input_chars=1001)
    received = len(ANSWER) + 5000
    assert streamed.output_tokens == -(-received // CHARS_PER_TOKEN)
    assert streamed.input_tokens == -(-1001 // CHARS_PER_TOKEN)


def test_a_cut_stream_charges_the_reported_usage_when_it_is_larger():
    stream = FakeStream([usage_chunk(9000, 9000), chunk(ANSWER), chunk(" " * 5000)])
    streamed = run(stream)
    assert (streamed.input_tokens, streamed.output_tokens) == (9000, 9000)


def test_a_cut_reply_still_decodes_with_its_finished_children():
    from asago_stpa.replies.compile import decode

    stream = FakeStream([chunk(ANSWER), chunk(" \r\n" * 5000)])
    streamed = run(stream)
    assert decode(streamed.content, ("c1",)) == {"children": {"c1": {"a": 1}}}


def test_a_reply_of_blanks_only_is_cut():
    streamed = run(FakeStream([chunk(" " * 1500), chunk("\n" * 1500)]))
    assert streamed.content == " " * 1500 + "\n" * 500
    assert streamed.whitespace_cut == 1000


@pytest.mark.parametrize("odd", [None, SimpleNamespace(choices=None, usage=None)])
def test_a_chunk_without_text_adds_nothing(odd):
    stream = FakeStream([chunk(ANSWER), chunk(None) if odd is None else odd])
    assert run(stream).content == ANSWER


def test_a_bad_usage_count_reads_as_zero():
    bad = SimpleNamespace(
        choices=[],
        usage=SimpleNamespace(
            prompt_tokens=True, completion_tokens="x", completion_tokens_details=None
        ),
    )
    streamed = run(FakeStream([chunk(ANSWER), bad]))
    assert (streamed.input_tokens, streamed.output_tokens) == (0, 0)


class StreamingClient(ScriptedClient):
    """A scripted client whose create call returns a stream."""


def profile(**fields: Any) -> ModelProfile:
    return ModelProfile(
        name="fam-x", base_url=URL, model="m", api_key=FAKE_KEY, **fields
    )


def acquire(client: ScriptedClient, rendered, **fields: Any):
    acquirer = LlmAcquirer(profile(**fields), ("fam-x",), client=client)
    return asyncio.run(acquirer.acquire(rendered))


def test_a_profile_does_not_stream_by_default(rendered):
    client = ScriptedClient([SimpleNamespace(choices=[], usage=None)])
    acquire(client, rendered)
    assert "stream" not in client.calls[0]


def test_a_streaming_profile_sends_stream_and_usage_options(rendered):
    client = ScriptedClient([FakeStream([chunk(ANSWER, "stop"), usage_chunk(5, 4)])])
    submission = acquire(client, rendered, stream=True, max_completion_tokens=99)
    sent = client.calls[0]
    assert sent["stream"] is True
    assert sent["stream_options"] == {"include_usage": True}
    assert submission.content == ANSWER
    assert (submission.usage.input_tokens, submission.usage.output_tokens) == (5, 4)
    assert submission.detail.finish_reason == "stop"
    assert submission.detail.max_completion_tokens == 99
    assert submission.detail.whitespace_cut is None


def test_a_streaming_profile_reports_the_whitespace_cut(rendered):
    client = ScriptedClient([FakeStream([chunk(ANSWER), chunk(" " * 3000)])])
    submission = acquire(client, rendered, stream=True)
    assert submission.detail.finish_reason == WHITESPACE_REASON
    assert submission.detail.whitespace_cut == 1000
    assert submission.content == ANSWER + " " * WHITESPACE_LIMIT


def test_a_streaming_connection_failure_is_retried_once(rendered):
    client = ScriptedClient([connection_error(), FakeStream([chunk(ANSWER, "stop")])])
    submission = acquire(client, rendered, stream=True)
    assert submission.transport_retries == 1
    assert submission.content == ANSWER


def test_a_stream_field_that_is_not_a_boolean_is_invalid():
    with pytest.raises(ValueError):
        profile(stream="yes")
