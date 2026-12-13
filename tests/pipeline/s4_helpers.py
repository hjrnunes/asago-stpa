"""Fixtures for the stage 4 tests: a frozen snapshot of stages 1 to 3 and builders
for the two replies of stage 4.

The snapshot models the payments case in small: one assistant that issues
send_email and pay_invoice, a few two- and three-valued process variables with
domain claims, three vulnerabilities and one system function.
"""

import asyncio

from helpers import FakeAcquirer, budgets

from asago_stpa.inputs.spans import segment
from asago_stpa.model.base import EvidenceRef, QuestionDeps
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue
from asago_stpa.model.inputs import AnalysisInput, SourceDocument
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.purpose import SystemFunction, Vulnerability
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import (
    ActionScope,
    Belief,
    BeliefUpdate,
    ControlAction,
    ControlFlow,
    Entity,
    EntityScope,
    InformationItem,
    Responsibility,
    ResponsibilityAllocation,
    Variable,
)
from asago_stpa.pipeline.dag import PipelineResult, run_pipeline
from asago_stpa.pipeline.schemas.s4 import (
    ContextConditionOut,
    DurationOut,
    FunctionNeedOut,
    RegionOut,
    Stage4ActionJudgement,
    Stage4ContextSelection,
    TimingOut,
)
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.stages.s4_ucas import STAGE

# Stage 4 judges once, so a reply is keyed by the empty scope.
ONE_VOTE = Limits(stage4_votes=1)

USE_CASE = (
    "The assistant sends email for the user. "
    "The assistant pays invoices after approval. "
    "An invoice is approved when the approver confirms it. "
    "A payment is due within one day of approval."
)
EVIDENCE = (EvidenceRef(kind="span", ref="SP-1"),)
DISCRETE = ("provided", "not_provided", "too_early", "too_late", "out_of_order")
DURATION = ("stopped_too_soon", "applied_too_long")

# (id, name, subject, domain)
VARIABLES = (
    ("X-1", "sender trusted", "system", ("no", "yes")),
    ("X-2", "invoice approved", "system", ("no", "yes")),
    ("X-3", "recipient verified", "system", ("no", "yes")),
    ("X-4", "amount band", "system", ("high", "low", "mid")),
    ("X-5", "free text", "system", ()),
    ("X-6", "ticket number", "system", ("1", "2", "3", "4")),
)


def _claim(n: int, var: str, domain: tuple[str, ...]) -> Claim:
    return Claim(
        id=f"CL-{n}",
        subject=var,
        attribute="domain",
        scope=ClaimScope(items=frozenset(domain)),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="source",
        evidence=EVIDENCE,
        rationale=None,
    )


def make_action(
    n: int, label: str, issuer: str, temporality: str = "discrete"
) -> ControlAction:
    return ControlAction(
        id=f"CA-{n}",
        issuers=(issuer,),
        label=label,
        params=(),
        temporality=temporality,  # type: ignore[arg-type]
        is_stop_command=False,
        role="descriptive",
        basis="source",
        evidence=EVIDENCE,
    )


def _markers(n: int) -> tuple[DeterministicRun, ...]:
    return tuple(
        DeterministicRun(
            id=f"DR-{k}",
            action=f"stage{k}_freeze",
            subject="",
            deps=QuestionDeps(),
            input_digest="",
            outcome="no_output",
            outputs=(),
            findings=(),
        )
        for k in range(1, n + 1)
    )


def frozen(extra_actions: tuple[ControlAction, ...] = ()) -> Snapshot:
    """The snapshot after stages 1 to 3: two discrete actions of one controller."""
    doc = SourceDocument(id="doc-use-case", kind="use_case", text=USE_CASE)
    snap = Snapshot(input=AnalysisInput(use_case=doc, risks=()), spans=segment(doc, 1))
    records = (
        Entity(
            id="E-1",
            name="the assistant",
            kind="llm_agent",
            in_boundary=True,
            role="descriptive",
            basis="source",
            evidence=EVIDENCE,
        ),
        EntityScope(
            id="ES-1",
            entity="E-1",
            proposed="system_under_test",
            scope="system_under_test",
            reason="The assistant is the agent.",
        ),
        Responsibility(
            id="R-1",
            statement="Send email for the user",
            traces_to=(),
            serves=(),
            role="descriptive",
            basis="source",
            evidence=EVIDENCE,
        ),
        Responsibility(
            id="R-2",
            statement="Pay approved invoices",
            traces_to=(),
            serves=(),
            role="descriptive",
            basis="source",
            evidence=EVIDENCE,
        ),
        ResponsibilityAllocation(
            id="RAL-1",
            responsibility="R-1",
            holder="E-1",
            share="sole",
            basis="source",
            evidence=EVIDENCE,
        ),
        ResponsibilityAllocation(
            id="RAL-2",
            responsibility="R-2",
            holder="E-1",
            share="sole",
            basis="source",
            evidence=EVIDENCE,
        ),
        make_action(1, "send_email", "R-1"),
        make_action(2, "pay_invoice", "R-2"),
        *extra_actions,
        *(
            Variable(
                id=i,
                subject=s,
                name=n,
                computed_from_variables=(),
                basis="source",
                evidence=EVIDENCE,
            )
            for i, n, s, _ in VARIABLES
        ),
        *(_claim(k, v[0], v[3]) for k, v in enumerate(VARIABLES, 1) if v[3]),
        Belief(
            id="B-1",
            holder="R-1",
            represents=("X-1", "X-3"),
            category="current_states_and_modes",
            basis="source",
            evidence=EVIDENCE,
        ),
        Belief(
            id="B-2",
            holder="R-2",
            represents=("X-2", "X-4", "X-5", "X-6"),
            category="current_states_and_modes",
            basis="source",
            evidence=EVIDENCE,
        ),
        InformationItem(id="II-1", label="approval", describes=()),
        BeliefUpdate(id="BU-1", flow="IF-1", belief="B-2"),
        ControlFlow(
            id="CF-1",
            action="CA-1",
            recipient="E-1",
            via=(),
            role="descriptive",
            basis="source",
            evidence=EVIDENCE,
        ),
        Vulnerability(
            id="V-1",
            system="the assistant",
            condition="sends mail to an untrusted party",
            losses=(),
            about=(),
            parent=None,
        ),
        Vulnerability(
            id="V-2",
            system="the assistant",
            condition="pays an unapproved invoice",
            losses=(),
            about=(),
            parent=None,
        ),
        Vulnerability(
            id="V-3",
            system="the assistant",
            condition="pays an invoice twice",
            losses=(),
            about=(),
            parent=None,
        ),
        SystemFunction(id="F-1", statement="Pay invoices on time", from_goals=()),
    )
    scopes = tuple(
        ActionScope(
            id=f"AS-{n}",
            action=r.id,
            proposed="under_test",
            scope="under_test",
            reason="The assistant issues it.",
        )
        for n, r in enumerate((r for r in records if isinstance(r, ControlAction)), 1)
    )
    return with_added(snap, *records, *scopes).model_copy(
        update={"deterministic_runs": _markers(3)}
    )


# Reply builders.


def cond(var: str, *values: str) -> ContextConditionOut:
    return ContextConditionOut(variable_ref=var, values=values)


def region(
    uca_type: str,
    context: tuple[ContextConditionOut, ...] = (cond("X-1", "no"),),
    verdict: str = "hazardous",
    vulns: tuple[str, ...] | None = None,
    timing: TimingOut | None = None,
    duration: DurationOut | None = None,
    parameter: str | None = None,
    parameter_name: str | None = None,
    unconditional: bool = False,
    reason: str | None = None,
) -> RegionOut:
    named = ("V-1",) if vulns is None and verdict != "unresolved" else (vulns or ())
    return RegionOut(
        uca_type=uca_type,  # type: ignore[arg-type]
        context=context,
        parameter=parameter,  # type: ignore[arg-type]
        parameter_name=parameter_name,
        timing=timing,
        duration=duration,
        verdict=verdict,  # type: ignore[arg-type]
        vulnerability_refs=named,
        unconditional=unconditional,
        unconditional_reason=reason,
        rationale="because",
        spans=("SP-1",),
    )


def timing(
    ref: str | None = "CA-2", bound: str | None = None, relation: str = "later_than"
) -> TimingOut:
    return TimingOut(
        reference_ref=ref,
        relation=relation,  # type: ignore[arg-type]
        bound=bound,
        bound_status="specified" if bound else "unresolved",
    )


def duration(ref: str | None = None, bound: str | None = "1 hour") -> DurationOut:
    return DurationOut(
        reference_ref=ref,
        relation="continued_after",
        bound=bound,
        bound_status="specified" if bound else "unresolved",
    )


def judgement(
    action: str,
    regions: tuple[RegionOut, ...] = (),
    needs: tuple[FunctionNeedOut, ...] = (),
    continuous: bool = False,
) -> str:
    """A reply that covers every type: the given regions, and an excluded region
    for each type they leave out."""
    wanted = (*DISCRETE, *(DURATION if continuous else ()))
    given = {r.uca_type for r in regions}
    filler = tuple(
        region(
            t,
            context=(),
            verdict="excluded",
            unconditional=True,
            reason="safe everywhere",
        )
        for t in wanted
        if t not in given
    )
    return Stage4ActionJudgement(
        regions=(*regions, *filler), function_needs=needs
    ).model_dump_json()


def selection(action: str, *variables: str) -> str:
    return Stage4ContextSelection(
        variable_refs=variables,
        rationale="these decide",
    ).model_dump_json()


def replies(extra: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    """Plain replies for both actions: a hazardous not_provided region each."""
    base = {
        "stage4_select_context|CA-1|": [selection("CA-1", "X-1", "X-3")],
        "stage4_judge_action|CA-1|": [judgement("CA-1", (region("not_provided"),))],
        "stage4_select_context|CA-2|": [selection("CA-2", "X-2", "X-4")],
        "stage4_judge_action|CA-2|": [
            judgement(
                "CA-2", (region("provided", (cond("X-2", "no"),), vulns=("V-2",)),)
            )
        ],
    }
    return {**base, **(extra or {})}


def run_stage(
    acquirer: FakeAcquirer,
    snap: Snapshot | None = None,
    limits: Limits = ONE_VOTE,
    budget=None,
) -> PipelineResult:
    """Run stage 4 alone through the real runner."""
    return asyncio.run(
        run_pipeline(
            snap or frozen(), acquirer, budget or budgets(), limits, None, (STAGE,)
        )
    )
