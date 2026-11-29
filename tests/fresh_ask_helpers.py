"""Acquirers for the tests of the fresh ask: a model that fails a question for
a chosen number of asks and then answers it.

None of them reaches a network. Each answers the request it is given and keeps
every request, so a test sees what the runner sent and how often.
"""

import json
from collections import Counter
from collections.abc import Mapping

from core_helpers import flat_of, relate_reply

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.testing.scripted import UNSCRIPTED

RELATE = "relate_risks_to_losses"


def dangling_reply(key: QuestionKey, handle: str) -> dict[str, object]:
    """A reply that names the loss `handle` and defines none, so it is invalid."""
    return flat_of(
        key,
        kind="answer",
        status="expressed",
        losses=[handle],
        new_losses=[],
        spans=[],
    )


class FlakyAcquirer:
    """Answers the questions of `relate_risks_to_losses` and every other child
    unknown.

    A question named in `invalid_asks` (by subject; `"*"` for every subject) gets
    an invalid reply for that many asks, then a valid one. `vary` makes each invalid
    reply differ from the one before; with `vary` off the replies repeat, so the
    engine ends the question as an identical failure. `asks` counts the asks of each
    question, `calls` holds every request.
    """

    def __init__(self, invalid_asks: Mapping[str, int], vary: bool = True) -> None:
        self.invalid_asks = dict(invalid_asks)
        self.vary = vary
        self.asks: Counter[str] = Counter()
        self.calls: list[RenderedRequest] = []

    def _limit(self, key: QuestionKey) -> int:
        return self.invalid_asks.get(key.subject, self.invalid_asks.get("*", 0))

    def _child(self, key: QuestionKey) -> dict[str, object]:
        if key.action != RELATE:
            return dict(UNSCRIPTED)
        self.asks[key.subject] += 1
        number = self.asks[key.subject]
        if number > self._limit(key):
            return relate_reply(key, "A loss the risk names.")
        return dangling_reply(key, f"n{number if self.vary else 1}")

    async def acquire(self, request: RenderedRequest) -> Submission:
        self.calls.append(request)
        children = {info.child: self._child(info.key) for info in request.child_info}
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer="flaky",
            model_profile=None,
            usage=Usage(),
        )
