"""The streamed reply is closed when the model loops on one chunk of text."""

import asyncio
from types import SimpleNamespace

from acquire_helpers import ScriptedClient
from test_stream import ANSWER, FakeStream, chunk, profile, usage_chunk

from asago_stpa.acquire.llm import LlmAcquirer
from asago_stpa.acquire.stream import (
    REPEAT_STEP,
    REPEAT_WINDOW,
    REPETITION_REASON,
    read_stream,
    repeats,
)

COUNTING = "".join(f'"SP-{n}", ' for n in range(4000, 4800))
SENTENCE = "The scenario is refined. " * 400
LISTING = "".join(f'"X-{n}": "a distinct value for item {n * 7}", ' for n in range(60))


def pieces(text: str, size: int = 61) -> list:
    return [chunk(text[i : i + size]) for i in range(0, len(text), size)]


def run(chunks: list):
    stream = FakeStream(chunks)
    return stream, asyncio.run(read_stream(stream, 100))


def test_a_list_that_counts_on_is_a_loop():
    assert repeats(COUNTING)


def test_a_sentence_that_returns_is_a_loop():
    assert repeats(SENTENCE)


def test_an_answer_with_no_repeated_chunk_is_not_a_loop():
    assert not repeats(LISTING * 2 + ANSWER * 3)


def test_a_text_shorter_than_the_window_is_not_a_loop():
    assert not repeats("ab" * (REPEAT_WINDOW // 4))


def test_a_chunk_longer_than_a_quarter_of_the_window_is_not_a_loop():
    chunk_of = "".join(chr(97 + (i * i) % 23) + str(i % 7) for i in range(700))
    assert len(chunk_of) > REPEAT_WINDOW // 4 and not repeats(chunk_of * 4)


def test_a_loop_ends_the_stream_and_keeps_the_text_read():
    stream, streamed = run([chunk(ANSWER), *pieces(SENTENCE * 20)])
    assert streamed.finish_reason == REPETITION_REASON
    assert streamed.content.startswith(ANSWER)
    assert streamed.whitespace_cut is None
    assert len(streamed.content) < len(ANSWER) + REPEAT_WINDOW + 2 * REPEAT_STEP
    assert stream.read < 100 and stream.closed


def test_a_counting_loop_ends_the_stream_too():
    _, streamed = run(pieces('{"spans": [' + COUNTING * 5))
    assert streamed.finish_reason == REPETITION_REASON


def test_a_cut_loop_charges_the_estimated_tokens():
    _, streamed = run(pieces(SENTENCE * 20))
    assert streamed.output_tokens == -(-len(streamed.content) // 2)


def test_a_cut_loop_charges_the_reported_usage_when_it_is_larger():
    _, streamed = run([usage_chunk(9000, 99000), *pieces(SENTENCE * 20)])
    assert streamed.output_tokens == 99000


def test_reasoning_text_is_not_read():
    reasoning = SimpleNamespace(content=None, reasoning_content="think " * 3000)
    choice = SimpleNamespace(delta=reasoning, finish_reason=None)
    noise = SimpleNamespace(choices=[choice], usage=None)
    _, streamed = run([noise] * 5 + [chunk(ANSWER, "stop")])
    assert streamed.content == ANSWER and streamed.finish_reason == "stop"


def test_a_reply_that_ends_by_itself_before_the_window_is_kept():
    _, streamed = run([*pieces(LISTING), chunk(None, "stop")])
    assert streamed.content == LISTING and streamed.finish_reason == "stop"


def test_a_streaming_profile_reports_the_loop(rendered):
    client = ScriptedClient([FakeStream([chunk(ANSWER), *pieces(SENTENCE * 20)])])
    acquirer = LlmAcquirer(profile(stream=True), ("fam-x",), client=client)
    submission = asyncio.run(acquirer.acquire(rendered))
    assert submission.detail.finish_reason == REPETITION_REASON
    assert submission.content.startswith(ANSWER)
