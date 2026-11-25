"""An acquirer that answers from a script, for tests and recorded cases.

A script lists the answers to give to chosen questions. Every child no entry
covers gets the same flat `unknown` answer, so a run over a script that is short
or empty still ends: each question closes as unknown.
"""

import json
from typing import Any

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.model.base import Frozen

# The flat child of a question that no script entry answers.
UNSCRIPTED: dict[str, str] = {"kind": "unknown", "note": "not scripted in fixture"}


class ScriptEntry(Frozen):
    """One scripted answer: the action it answers, the label of the subject it
    answers it for, the scope, and the answer as a flat reply child."""

    action: str
    subject_label: str
    scope: str = ""
    answer: dict[str, Any]


class ScriptedAcquirer:
    """Answers every child of a request from `entries`; usage is zero.

    A child that no entry covers is answered unknown. Entries are kept as given.
    """

    def __init__(
        self, entries: tuple[ScriptEntry, ...], name: str = "scripted"
    ) -> None:
        self.entries = entries
        self.name = name

    async def acquire(self, request: RenderedRequest) -> Submission:
        children = {info.child: dict(UNSCRIPTED) for info in request.child_info}
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer=self.name,
            model_profile=None,
            usage=Usage(),
        )
