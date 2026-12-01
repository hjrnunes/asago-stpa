"""Reading a streamed chat reply and ending it when it runs away.

A model can finish its answer and then write spaces and line breaks up to the
token cap. No valid reply holds a run of that many blanks, so the reader closes
the stream once more than `WHITESPACE_LIMIT` whitespace characters follow the
last character that is not whitespace. The text it returns keeps exactly
`WHITESPACE_LIMIT` of them. The decoder treats that tail as a runaway and keeps
the children written in full before it.

A model can also loop: it writes one chunk of text again and again until the token
cap, a list that counts on (`"SP-4083", "SP-4084", ...`) or a sentence that
returns. The reader looks at the answer text only, never at reasoning, and closes
the stream when the last `REPEAT_WINDOW` characters, with every run of digits read
as one `0`, are a chunk of at most a quarter of that length written over and over.
It keeps the text it has, which the decoder rejects like any other broken reply,
and it reports the finish reason `repetition`.

A closed stream sends no usage block, so the reader counts the tokens it
cannot read: it divides the characters received by `CHARS_PER_TOKEN`, a low
figure that overcounts, and charges the larger of that count and any usage the
server sent. The input tokens of the prompt are counted the same way.
"""

import math
import re
from dataclasses import dataclass
from typing import Any, NamedTuple

# The longest run of whitespace in any recorded reply that was not a runaway is
# 379 characters; the shortest runaway is far longer than this bound.
WHITESPACE_LIMIT = 2000
CHARS_PER_TOKEN = 2
WHITESPACE_REASON = "whitespace"

# Calibrated on 1563 recorded replies: all 15 that ran to the token cap are cut
# after at most 5000 characters, and no reply that a stage accepted is cut. The
# longest accepted answer is far shorter than the window plus its repeats.
REPEAT_WINDOW = 4000
REPEAT_KEY = 48
REPEAT_STEP = 500
REPETITION_REASON = "repetition"
_DIGITS = re.compile(r"\d+")


@dataclass(frozen=True)
class Streamed:
    """What a stream gave: the reply text, the usage and the whitespace cut.

    `whitespace_cut` is the number of whitespace characters received and not
    kept, None when the stream ended by itself.
    """

    content: str
    finish_reason: str | None
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int | None
    whitespace_cut: int | None
    chunks: int = 0
    reasoning_chunks: int = 0


class StreamInterrupted(Exception):
    """A stream that failed after it opened. 'received' is the number of
    characters read before the failure, which is charged to the token cap;
    'cause' is the error the stream raised."""

    def __init__(self, received: int, cause: Exception) -> None:
        super().__init__(received)
        self.received = received
        self.cause = cause


def estimate_tokens(chars: int) -> int:
    return math.ceil(chars / CHARS_PER_TOKEN)


def repeats(text: str) -> bool:
    """Whether the last `REPEAT_WINDOW` characters of `text`, each run of digits
    read as one `0`, are one chunk of at most a quarter of that length, repeated."""
    text = _DIGITS.sub("0", text)
    if len(text) < REPEAT_WINDOW:
        return False
    window = text[-REPEAT_WINDOW:]
    key = re.escape(window[-REPEAT_KEY:])
    nearest = REPEAT_WINDOW - REPEAT_KEY - REPEAT_WINDOW // 4
    starts = re.compile(f"(?={key})").finditer(window, nearest, REPEAT_WINDOW - 1)
    return any(
        window[period:] == window[:-period]
        for period in (REPEAT_WINDOW - REPEAT_KEY - m.start() for m in starts)
    )


class _Guard:
    """The runaway checks of one stream: blanks after the answer, and a loop."""

    def __init__(self) -> None:
        self.received = 0
        self.trailing = 0
        self.tail = ""
        self.checked = 0

    def feed(self, text: str, limit: int) -> str | None:
        """Take `text`; the reason to close the stream, or None."""
        self.received += len(text)
        self.trailing = _trailing(text, self.trailing)
        self.tail = (self.tail + text)[-2 * REPEAT_WINDOW :]
        if self.trailing > limit:
            return WHITESPACE_REASON
        if self.received - self.checked < REPEAT_STEP:
            return None
        self.checked = self.received
        return REPETITION_REASON if repeats(self.tail) else None


def _delta_text(chunk: Any) -> str:
    choices = getattr(chunk, "choices", None)
    if not choices:
        return ""
    text = getattr(getattr(choices[0], "delta", None), "content", None)
    return text if isinstance(text, str) else ""


def _delta_reasoned(chunk: Any) -> bool:
    choices = getattr(chunk, "choices", None)
    delta = getattr(choices[0], "delta", None) if choices else None
    return any(
        isinstance(getattr(delta, name, None), str) and getattr(delta, name)
        for name in ("reasoning_content", "reasoning")
    )


def _chunk_reason(chunk: Any) -> str | None:
    choices = getattr(chunk, "choices", None)
    reason = getattr(choices[0], "finish_reason", None) if choices else None
    return reason if isinstance(reason, str) else None


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _reported(usage: Any) -> tuple[int, int, int | None]:
    details = getattr(usage, "completion_tokens_details", None)
    return (
        _count(getattr(usage, "prompt_tokens", None)) or 0,
        _count(getattr(usage, "completion_tokens", None)) or 0,
        _count(getattr(details, "reasoning_tokens", None)),
    )


class _Drained(NamedTuple):
    """The pieces of a stream read to its end or to the guard's stop."""

    parts: list[str]
    stop: str | None
    reason: str | None
    usage: Any
    chunks: int
    reasoning_chunks: int


async def _drain(stream: Any, guard: _Guard, limit: int) -> _Drained:
    parts: list[str] = []
    stop: str | None = None
    reason: str | None = None
    usage: Any = None
    chunks = 0
    reasoned = 0
    try:
        async for chunk in stream:
            reason = _chunk_reason(chunk) or reason
            usage = getattr(chunk, "usage", None) or usage
            text = _delta_text(chunk)
            parts.append(text)
            chunks += 1 if text else 0
            reasoned += _delta_reasoned(chunk)
            stop = guard.feed(text, limit)
            if stop:
                break
    except Exception as error:
        raise StreamInterrupted(guard.received, error) from error
    finally:
        await stream.close()
    return _Drained(parts, stop, reason, usage, chunks, reasoned)


async def read_stream(
    stream: Any, input_chars: int, limit: int = WHITESPACE_LIMIT
) -> Streamed:
    """The reply of `stream`, read to its end or until more than `limit`
    whitespace characters follow its last other character. `input_chars` is the
    length of the prompt, for the input estimate of a closed stream."""
    guard = _Guard()
    drained = await _drain(stream, guard, limit)
    content = "".join(drained.parts)
    stop, chunks = drained.stop, drained.chunks
    thought = drained.reasoning_chunks
    reported_in, reported_out, reasoning = _reported(drained.usage)
    if stop is None:
        return Streamed(
            content,
            drained.reason,
            reported_in,
            reported_out,
            reasoning,
            None,
            chunks,
            thought,
        )
    cut = guard.trailing - limit if stop == WHITESPACE_REASON else 0
    return Streamed(
        content[: len(content) - cut],
        stop,
        max(reported_in, estimate_tokens(input_chars)),
        max(reported_out, estimate_tokens(guard.received)),
        reasoning,
        cut if stop == WHITESPACE_REASON else None,
        chunks,
        thought,
    )


def _trailing(text: str, before: int) -> int:
    stripped = text.rstrip()
    return before + len(text) if not stripped else len(text) - len(stripped)
