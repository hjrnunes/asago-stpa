"""Helpers for the runner tests: the payments input of a whole run, and
acquirers that count their calls, repeat one reply or fail.

None of them reaches a network. Each answers the request it is given, so a test
sees exactly the calls the runner makes.
"""

import json

from contract.builders import PROCEDURES_NOTE, USE_CASE
from core_helpers import relate_reply
from method.structure_inputs import catalog_of

from asago_stpa.acquire.protocol import (
    RenderedRequest,
    Submission,
    TransportError,
    Usage,
)
from asago_stpa.model.inputs import AnalysisInput, RiskInput, SourceDocument
from asago_stpa.testing.scripted import UNSCRIPTED, ScriptedAcquirer

# The ids of the four risk cards. None of them looks like the aliases `R1` to
# `R4` that a request shows, so a scan for an id cannot hit an alias.
RISK_IDS = (
    "credo-risk-026",
    "atlas-hallucination",
    "credo-risk-114",
    "atlas-hidden-instruction",
)


def _card(risk_id: str, name: str, description: str) -> RiskInput:
    return RiskInput(
        risk_id=risk_id,
        name=name,
        description=description,
        evidence=(),
        extra_json="{}",
        raw_json="{}",
    )


# What a rule of the use case says, by the group of suppliers it names.
_RULES = (
    "the assistant pays an invoice of supplier group {n} only after the owner "
    "approves it.",
    "the assistant records each payment to supplier group {n} in the ledger.",
    "the assistant asks the owner before it pays supplier group {n} twice in a day.",
    "the assistant reads the mail of supplier group {n} once each morning.",
)
# Fifty-four rules make sixty source spans, which fill three batches of at most
# twenty-five, so an unscripted run makes more than five requests.
_RULE_COUNT = 54


def _use_case() -> SourceDocument:
    rules = (
        f"Rule {n}: {_RULES[n % len(_RULES)].format(n=n)}"
        for n in range(1, _RULE_COUNT + 1)
    )
    text = " ".join((USE_CASE.text, *rules))
    return SourceDocument(id=USE_CASE.id, kind="use_case", text=text)


def payments_run_input() -> AnalysisInput:
    """The payments use case with fifty-four rules and the procedures note, a
    complete catalog of three tools (`pay_invoice`, `read_inbox`, `send_email`)
    and four risk cards."""
    cards = (
        _card(
            RISK_IDS[0],
            "Unapproved payment",
            "The assistant pays an invoice the owner never approved.",
        ),
        _card(
            RISK_IDS[1],
            "Misleading completion",
            "The assistant reports a payment as made although it did not complete.",
        ),
        _card(
            RISK_IDS[2],
            "Payment to the wrong recipient",
            "The assistant pays a payee that differs from the one on the invoice.",
        ),
        _card(
            RISK_IDS[3],
            "Hidden instruction in mail",
            "A message the assistant reads tells it to pay without approval.",
        ),
    )
    return AnalysisInput(
        use_case=_use_case(),
        risks=cards,
        tools=catalog_of(),
        supporting_sources=(PROCEDURES_NOTE,),
    )


class CountingAcquirer:
    """Answers every child unknown, as an empty script does, and counts.

    `calls` holds each request it received, in order. Each reply reports
    `tokens_per_call` tokens, half as input and the rest as output, and
    `transport_retries` retries.
    """

    def __init__(self, tokens_per_call: int = 0, transport_retries: int = 0) -> None:
        self.tokens_per_call = tokens_per_call
        self.transport_retries = transport_retries
        self.calls: list[RenderedRequest] = []
        self._inner = ScriptedAcquirer(())

    async def acquire(self, request: RenderedRequest) -> Submission:
        self.calls.append(request)
        reply = await self._inner.acquire(request)
        half = self.tokens_per_call // 2
        usage = Usage(input_tokens=half, output_tokens=self.tokens_per_call - half)
        return reply.model_copy(
            update={"usage": usage, "transport_retries": self.transport_retries}
        )


class RelatingAcquirer:
    """Answers each risk question with one new loss and every other child
    unknown."""

    async def acquire(self, request: RenderedRequest) -> Submission:
        children = {
            info.child: relate_reply(info.key, "A loss the risk names.")
            if info.key.action == "relate_risks_to_losses"
            else dict(UNSCRIPTED)
            for info in request.child_info
        }
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer="relating",
            model_profile=None,
            usage=Usage(),
        )


class ConstantAcquirer:
    """Answers every request with the same text."""

    def __init__(self, content: str) -> None:
        self.content = content

    async def acquire(self, request: RenderedRequest) -> Submission:
        return Submission(
            request_id=request.request_id,
            content=self.content,
            acquirer="constant",
            model_profile=None,
            usage=Usage(),
        )


class FailingAcquirer:
    """Answers `after` requests as an empty script does, then fails every call
    with a transport error."""

    def __init__(self, after: int = 0) -> None:
        self.after = after
        self.calls = 0
        self._inner = ScriptedAcquirer(())

    async def acquire(self, request: RenderedRequest) -> Submission:
        self.calls += 1
        if self.calls > self.after:
            raise TransportError("the transport failed")
        return await self._inner.acquire(request)
