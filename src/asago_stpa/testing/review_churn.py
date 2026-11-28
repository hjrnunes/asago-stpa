"""An acquirer whose wording reviews never settle by themselves.

A recorded case has every wording review answer adequate, so a run over it never
shows what a model does that rewrites a vulnerability each time it is asked.
`ReviewChurnAcquirer` wraps another acquirer and replaces the reply to every
child of `review_vulnerability_wording`. It cycles the verdict through
`verdicts` and gives a rewrite no earlier reply gave, so each rewrite changes
what the sibling questions read. The other children keep the reply of the wrapped
acquirer.
"""

import json
from collections import Counter
from typing import Any

from asago_stpa.acquire.protocol import Acquirer, ChildInfo, RenderedRequest, Submission

WORDING = "review_vulnerability_wording"
# Not adequate, then adequate, and again.
ALTERNATING = (False, True)


class ReviewChurnAcquirer:
    """Answers the wording reviews itself and every other child through `inner`.

    The nth review it answers is adequate when `verdicts[n % len(verdicts)]` is
    true. An adequate reply carries a rewrite as well, which a run must ignore. A
    reply that is not adequate names one issue.
    """

    def __init__(
        self,
        inner: Acquirer,
        verdicts: tuple[bool, ...] = ALTERNATING,
        name: str = "review-churn",
    ) -> None:
        if not verdicts:
            raise ValueError("verdicts names at least one verdict")
        self.inner = inner
        self.verdicts = verdicts
        self.name = name
        self.reviews = 0
        self.asked: Counter[str] = Counter()

    def _review(self, info: ChildInfo) -> dict[str, Any]:
        number = self.reviews
        self.reviews += 1
        self.asked[info.key.text()] += 1
        reply: dict[str, Any] = {
            "kind": "answer",
            "adequate": self.verdicts[number % len(self.verdicts)],
            "rewrite": {
                "system": "The assistant",
                "condition": f"The assistant pays an invoice in way {number}.",
            },
        }
        if not reply["adequate"]:
            reply["issues"] = [f"The wording falls short on {info.key.scope}."]
        return reply

    async def acquire(self, request: RenderedRequest) -> Submission:
        submission = await self.inner.acquire(request)
        children = json.loads(submission.content)["children"]
        for info in request.child_info:
            if info.key.action == WORDING:
                children[info.child] = self._review(info)
        return submission.model_copy(
            update={"content": json.dumps({"children": children})}
        )
