"""A cited answer without sentences is told where the sentences go and what to do.

Live run 16 (GLM): belief updates B-37 and B-40 answered kind answer with status
evidenced and no spans. The correction said "a evidenced reply cites the
sentences that say so", so the model gave the same reply and the questions ended
unknown. The fixture holds the replies of replay line 207.
"""

import asyncio
import json
from pathlib import Path

import pytest

from asago_stpa.acquire.replay import ReplayAcquirer
from asago_stpa.runner import run
from asago_stpa.testing.cases import BUDGETS, load_case

FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "run16_belief_updates_evidenced_without_spans.json"
)
CASE = Path(__file__).parent / "cases" / "payments-tools"
UPDATES = "identify_belief_updates"


class Stop(Exception):
    pass


class Replacing:
    """Replays the case, answers the first belief update request with the real
    replies, and keeps the next belief update request."""

    def __init__(self, replies: dict) -> None:
        self.inner = ReplayAcquirer(CASE / "replay.jsonl")
        self.replies = replies
        self.seen = []

    async def acquire(self, request):
        asks = any(key.startswith(UPDATES) for key in request.children)
        if asks and self.seen:
            self.seen.append(request)
            raise Stop
        sub = await self.inner.acquire(request)
        if not asks:
            return sub
        self.seen.append(request)
        children = {
            f"c{n + 1}": self.replies[min(n, len(self.replies) - 1)]
            for n in range(len(request.children))
        }
        return sub.model_copy(update={"content": json.dumps({"children": children})})


def correction_after(replies: list[dict]) -> str:
    acquirer = Replacing(replies)
    with pytest.raises(Stop):
        asyncio.run(run(load_case(CASE).input, acquirer, BUDGETS))
    user = acquirer.seen[1].user
    return next(line for line in user.splitlines() if line.startswith("Correction:"))


def evidenced_without_spans() -> list[dict]:
    return list(json.loads(FIXTURE.read_text())["line207"].values())


def test_the_correction_names_the_field_the_view_and_the_way_out():
    text = correction_after(evidenced_without_spans())
    assert "write their aliases in spans" in text
    assert "The view holds the source sentences S1 to S" in text
    assert "give kind answer with status not_assessable" in text
    assert "a reply with status evidenced must cite the sentences" in text
    assert "a evidenced reply" not in text
