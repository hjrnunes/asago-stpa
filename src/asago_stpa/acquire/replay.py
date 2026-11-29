"""Recording replies and replaying them.

A replay file holds one JSON object per line: `key`, `content`, `acquirer`,
`model_profile` and `usage`. The key digests what makes two requests the same
question: the child keys, the prompt, the reply schema, the alias table and the
revision of the snapshot they were built on. A line holds the profile name and
nothing else about the profile, so it carries no endpoint and no key.
"""

import hashlib
import json
from pathlib import Path

from pydantic import ValidationError

from asago_stpa.acquire.protocol import Acquirer, RenderedRequest, Submission, Usage
from asago_stpa.model.base import Frozen
from asago_stpa.model.bundle import ReplayInfo


class ReplayMiss(KeyError):
    """No recorded reply answers the request, and there is no fallback."""

    def __str__(self) -> str:
        # KeyError would print the quoted repr of its message.
        return str(self.args[0])


class ReplayLine(Frozen):
    """One recorded reply."""

    key: str
    content: str
    acquirer: str
    model_profile: str | None
    usage: Usage


def replay_key(request: RenderedRequest) -> str:
    """The sha256 of the identity of `request`: its child keys, prompt hash,
    reply-schema hash, alias-table hash and base revision."""
    identity = {
        "children": request.children,
        "prompt": request.prompt_hash,
        "schema": request.schema_hash,
        "aliases": request.alias_hash,
        "base_rev": request.base_rev,
    }
    text = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


class Recorder:
    """Wraps an acquirer and appends one line to `path` for each reply."""

    def __init__(self, inner: Acquirer, path: Path) -> None:
        self._inner = inner
        self._path = path

    @property
    def input_room_tokens(self) -> int | None:
        return getattr(self._inner, "input_room_tokens", None)

    async def acquire(self, request: RenderedRequest) -> Submission:
        submission = await self._inner.acquire(request)
        line = ReplayLine(
            key=replay_key(request),
            content=submission.content,
            acquirer=submission.acquirer,
            model_profile=submission.model_profile,
            usage=submission.usage,
        )
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(line.model_dump_json() + "\n")
        return submission


class ReplayAcquirer:
    """Answers requests from a replay file.

    A request with no recorded line goes to `fallback` when there is one and
    raises `ReplayMiss` otherwise. When a key was recorded more than once, the
    last line answers.
    """

    def __init__(self, path: Path, fallback: Acquirer | None = None) -> None:
        data = path.read_bytes()
        self._lines = _parse(path, data.decode("utf-8"))
        self._sha256 = hashlib.sha256(data).hexdigest()
        self._fallback = fallback
        self._hits = 0
        self._fallbacks = 0

    async def acquire(self, request: RenderedRequest) -> Submission:
        line = self._lines.get(replay_key(request))
        if line is not None:
            self._hits += 1
            return Submission(
                request_id=request.request_id,
                content=line.content,
                acquirer=line.acquirer,
                model_profile=line.model_profile,
                usage=line.usage,
            )
        if self._fallback is None:
            raise ReplayMiss(f"no recorded reply for a {request.family} request")
        self._fallbacks += 1
        return await self._fallback.acquire(request)

    def info(self) -> ReplayInfo:
        """The digest of the file as loaded and how it was used so far."""
        return ReplayInfo(
            file_sha256=self._sha256, hits=self._hits, fallbacks=self._fallbacks
        )


def _parse(path: Path, text: str) -> dict[str, ReplayLine]:
    lines: dict[str, ReplayLine] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        try:
            line = ReplayLine.model_validate_json(raw)
        except ValidationError:
            raise ValueError(f"{path}:{number}: not a replay line") from None
        lines[line.key] = line
    return lines
