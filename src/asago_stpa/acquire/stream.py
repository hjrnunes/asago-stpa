"""Reading a streamed chat reply and ending it when it runs on in blanks.

A model can finish its answer and then write spaces and line breaks up to the
token cap. No valid reply holds a run of that many blanks, so the reader closes
the stream once more than `WHITESPACE_LIMIT` whitespace characters follow the
last character that is not whitespace. The text it returns keeps exactly
`WHITESPACE_LIMIT` of them. The decoder treats that tail as a runaway and keeps
the children written in full before it.

A closed stream sends no usage block, so the reader counts the tokens it
cannot read: it divides the characters received by `CHARS_PER_TOKEN`, a low
figure that overcounts, and charges the larger of that count and any usage the
server sent. The input tokens of the prompt are counted the same way.
"""

import math
from dataclasses import dataclass
from typing import Any

# The longest run of whitespace in any recorded reply that was not a runaway is
# 379 characters; the shortest runaway is far longer than this bound.
WHITESPACE_LIMIT = 2000
CHARS_PER_TOKEN = 2
WHITESPACE_REASON = "whitespace"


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


def _delta_text(chunk: Any) -> str:
    choices = getattr(chunk, "choices", None)
    if not choices:
        return ""
    text = getattr(getattr(choices[0], "delta", None), "content", None)
    return text if isinstance(text, str) else ""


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


async def read_stream(
    stream: Any, input_chars: int, limit: int = WHITESPACE_LIMIT
) -> Streamed:
    """The reply of `stream`, read to its end or until more than `limit`
    whitespace characters follow its last other character. `input_chars` is the
    length of the prompt, for the input estimate of a closed stream."""
    parts: list[str] = []
    received = 0
    trailing = 0
    reason: str | None = None
    usage: Any = None
    chunks = 0
    try:
        async for chunk in stream:
            reason = _chunk_reason(chunk) or reason
            usage = getattr(chunk, "usage", None) or usage
            text = _delta_text(chunk)
            parts.append(text)
            received += len(text)
            chunks += 1 if text else 0
            trailing = _trailing(text, trailing)
            if trailing > limit:
                break
    except Exception as error:
        raise StreamInterrupted(received, error) from error
    finally:
        await stream.close()
    content = "".join(parts)
    reported_in, reported_out, reasoning = _reported(usage)
    if trailing <= limit:
        return Streamed(
            content, reason, reported_in, reported_out, reasoning, None, chunks
        )
    cut = trailing - limit
    return Streamed(
        content[:-cut],
        WHITESPACE_REASON,
        max(reported_in, estimate_tokens(input_chars)),
        max(reported_out, estimate_tokens(received)),
        reasoning,
        cut,
        chunks,
    )


def _trailing(text: str, before: int) -> int:
    stripped = text.rstrip()
    return before + len(text) if not stripped else len(text) - len(stripped)
