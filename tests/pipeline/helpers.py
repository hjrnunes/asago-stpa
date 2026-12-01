"""Helpers for the pipeline tests: a small input, a scripted acquirer and fake stages.

Nothing here reaches a network. The fake stages use the real runner, calls and
freeze rule with a two-field reply type.
"""

import asyncio
from collections.abc import Mapping, Sequence

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.inputs.spans import segment
from asago_stpa.model.base import Frozen
from asago_stpa.model.inputs import AnalysisInput, SourceDocument
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.model.purpose import Loss
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import InformationItem
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.calls import Call, gather_asks, record_calls
from asago_stpa.pipeline.stage import StageContext, StageSpec


class Pair(Frozen):
    value: str


def reply(value: str) -> str:
    return Pair(value=value).model_dump_json()


def snapshot() -> Snapshot:
    doc = SourceDocument(id="doc-use-case", kind="use_case", text="One. Two.")
    inp = AnalysisInput(use_case=doc, risks=())
    return Snapshot(input=inp, spans=segment(doc, 1))


def budgets(requests: int = 50, tokens: int = 1_000_000) -> Budgets:
    return Budgets(max_requests=requests, max_tokens=tokens)


class FakeAcquirer:
    """Answers each request from a queue per question key. The last reply of a
    queue repeats. `delays` holds seconds to wait per key, so a test can make
    calls finish out of order."""

    def __init__(
        self,
        replies: Mapping[str, Sequence[str]],
        delays: Mapping[str, float] | None = None,
    ) -> None:
        self.queues = {k: list(v) for k, v in replies.items()}
        self.delays = dict(delays or {})
        self.requests: list[RenderedRequest] = []
        self.active = 0
        self.peak = 0

    async def acquire(self, request: RenderedRequest) -> Submission:
        key = request.children[0]
        self.requests.append(request)
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(self.delays.get(key, 0.0))
        self.active -= 1
        queue = self.queues[key]
        content = queue.pop(0) if len(queue) > 1 else queue[0]
        return Submission(
            request_id=request.request_id,
            content=content,
            acquirer="scripted",
            model_profile=None,
            usage=Usage(input_tokens=10, output_tokens=5),
        )


def call(subject: str, family: str = "t1", user: str = "ask") -> Call:
    key = QuestionKey(action=family, subject=subject, scope="")
    return Call(key=key, system="system", user=user, output=Pair)


async def stage_one(snap: Snapshot, ctx: StageContext) -> Snapshot:
    """Asks two calls and writes one loss each, in key order."""
    results = await gather_asks(ctx, [call("b"), call("a")])
    snap = record_calls(snap, results)
    ids = new_ids(snap, "Loss", len(results))
    losses = (
        Loss(id=i, statement=r.output.value, from_values=(), from_risks=())
        for i, r in zip(ids, results, strict=True)
        if r.output is not None
    )
    return with_added(snap, *losses)


async def stage_two(snap: Snapshot, ctx: StageContext) -> Snapshot:
    results = await gather_asks(ctx, [call("x", "t2")])
    snap = record_calls(snap, results)
    (item_id,) = new_ids(snap, "InformationItem", 1)
    return with_added(snap, InformationItem(id=item_id, label="mail", describes=()))


async def stage_idle(snap: Snapshot, ctx: StageContext) -> Snapshot:
    return snap


def fake_stages(
    third: StageSpec | None = None,
) -> tuple[StageSpec, ...]:
    return (
        StageSpec(number=1, name="t1", run=stage_one),
        StageSpec(number=2, name="t2", run=stage_two),
        third or StageSpec(number=3, name="t3", run=stage_idle),
        StageSpec(number=4, name="t4", run=stage_idle),
        StageSpec(number=5, name="t5", run=stage_idle),
    )


FULL_REPLIES = {
    "t1|a|": [reply("loss a")],
    "t1|b|": [reply("loss b")],
    "t2|x|": [reply("item")],
}
