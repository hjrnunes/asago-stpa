"""Helpers for the pipeline tests: a small input, a scripted acquirer and fake stages.

Nothing here reaches a network. The fake stages use the real runner, calls and
freeze rule with a two-field reply type.
"""

import asyncio
import json
import re
from collections.abc import Mapping, Sequence

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.inputs.spans import segment
from asago_stpa.model.base import Frozen
from asago_stpa.model.inputs import AnalysisInput, SourceDocument
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.model.purpose import Loss
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import (
    ActionScope,
    EntityScope,
    InformationItem,
)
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


RISK_FAMILY = "stage5_risk_attribution"
DYNAMICS_FAMILY = "stage3_process_dynamics"
EMPTY_DYNAMICS = json.dumps(
    {
        "domain_constraints": [],
        "value_orders": [],
        "action_transitions": [],
        "variable_dynamics": [],
        "item_classifications": [],
    }
)
FACTOR_LINE = re.compile(r"^(FAC-\d+) .*Risks to judge: (.*)$", re.MULTILINE)


def risk_reply(uca_id: str, user: str) -> str:
    """A risk attribution reply that says each listed factor tests each risk
    offered to it, read from the request the way a model would."""
    verdicts = [
        {
            "factor_ref": factor,
            "risk_ref": risk.strip(),
            "verdict": "tests",
            "rationale": "The factor leads to the loss of the risk.",
        }
        for factor, risks in FACTOR_LINE.findall(user)
        for risk in risks.split(",")
    ]
    listed = dict.fromkeys(v["risk_ref"] for v in verdicts)
    flags = [{"risk_ref": r, "requires_adversary": False} for r in listed]
    return json.dumps({"risks": flags, "verdicts": verdicts})


class FakeAcquirer:
    """Answers each request from a queue per question key. The last reply of a
    queue repeats. A risk attribution request with no queue gets a reply that
    says every factor tests every risk offered to it; `risk_requests` holds
    those requests apart from the rest in `requests`. A process dynamics
    request with no queue gets a reply with nothing in it, and
    `dynamics_requests` holds it apart too. `delays` holds seconds to
    wait per key, so a test can make calls finish out of order."""

    def __init__(
        self,
        replies: Mapping[str, Sequence[str]],
        delays: Mapping[str, float] | None = None,
    ) -> None:
        self.queues = {k: list(v) for k, v in replies.items()}
        self.delays = dict(delays or {})
        self.requests: list[RenderedRequest] = []
        self.risk_requests: list[RenderedRequest] = []
        self.dynamics_requests: list[RenderedRequest] = []
        self.active = 0
        self.peak = 0

    async def acquire(self, request: RenderedRequest) -> Submission:
        key = request.children[0]
        risk = request.family == RISK_FAMILY
        quiet = request.family == DYNAMICS_FAMILY and key not in self.queues
        held = self.risk_requests if risk else self.requests
        (self.dynamics_requests if quiet else held).append(request)
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(self.delays.get(key, 0.0))
        self.active -= 1
        if key not in self.queues and key.startswith(RISK_FAMILY + "|"):
            content = risk_reply(key.split("|")[1], request.user)
        elif quiet:
            content = EMPTY_DYNAMICS
        else:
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


def scoped(snap: Snapshot) -> Snapshot:
    """`snap` with a scope for every entity and action, as the scope step writes
    it: each holder of an issuing responsibility is under test, every other entity
    is environment, and every confirmed action is under test. It gives a recorded
    snapshot of before the scope step the scope it would have."""
    issuing = {r for a in snap.control_actions for r in a.issuers}
    agents = {x.holder for x in snap.allocations if x.responsibility in issuing}
    agents = agents or {x.holder for x in snap.allocations}
    entities = tuple(
        EntityScope(
            id=f"ES-{n}",
            entity=e.id,
            proposed="environment",
            scope="system_under_test" if e.id in agents else "environment",
            reason="It holds a duty a control action issues."
            if e.id in agents
            else "It surrounds the agent.",
        )
        for n, e in enumerate(snap.entities, 1)
    )
    actions = tuple(
        ActionScope(
            id=f"AS-{n}",
            action=a.id,
            proposed="under_test",
            scope="under_test",
            reason="A controller under test issues it.",
        )
        for n, a in enumerate(snap.control_actions, 1)
    )
    return with_added(snap, *entities, *actions)
