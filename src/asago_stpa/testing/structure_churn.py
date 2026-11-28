"""An acquirer whose review of the control structure never settles by itself.

A recorded case has every review of the structure answered with no edit, so a run
over it never shows what a model does that asks for an edit each time it is
asked. `StructureChurnAcquirer` wraps another acquirer and replaces the reply to
the review with one edit of a field of a record, to a value no earlier reply
gave. Each edit moves a record the review and the questions that read the
structure read. The other children keep the reply of the wrapped acquirer.
"""

import json
from collections import Counter
from typing import Any

from asago_stpa.acquire.protocol import Acquirer, RenderedRequest, Submission

REVIEW = "review_control_structure"


class StructureChurnAcquirer:
    """Answers the review of the structure with an edit of `field` of the record
    that the view labels `label`, and every other child through `inner`.

    The nth reply sets the field to `<label> <n>`. The record it edits is the one
    the view labels so, or labels so with a number after it, which an earlier edit
    leaves. A request whose view holds no such record keeps the reply of `inner`.
    """

    def __init__(
        self,
        inner: Acquirer,
        label: str,
        field: str,
        name: str = "structure-churn",
    ) -> None:
        self.inner = inner
        self.label = label
        self.field = field
        self.name = name
        self.reviews = 0
        self.asked: Counter[str] = Counter()

    def _is_target(self, label: str) -> bool:
        """Whether the view label is the record, before or after an earlier edit."""
        return label == self.label or label.startswith(f"{self.label} ")

    def _review(self, element: str) -> dict[str, Any]:
        number = self.reviews
        self.reviews += 1
        self.asked[REVIEW] += 1
        edit = {
            "element": element,
            "field": self.field,
            "value": f"{self.label} {number}",
        }
        tip = {"tip": "no_vague_labels", "ok": False, "edits": [edit], "note": ""}
        return {"kind": "answer", "tips": [tip]}

    async def acquire(self, request: RenderedRequest) -> Submission:
        submission = await self.inner.acquire(request)
        children = json.loads(submission.content)["children"]
        element = next(
            (alias for alias, label in request.alias_labels if self._is_target(label)),
            None,
        )
        for info in request.child_info:
            if info.key.action == REVIEW and element is not None:
                children[info.child] = self._review(element)
        return submission.model_copy(
            update={"content": json.dumps({"children": children})}
        )
