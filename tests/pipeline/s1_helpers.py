"""Fixtures of the stage 1 and 2 tests: the payments-tools input and canned replies."""

import asyncio
import json
from pathlib import Path

from helpers import budgets, stage_idle

from asago_stpa.contract import (
    admits_of,
    dangling_issues,
    held_ids,
    namespace_pools,
    reference_holders,
)
from asago_stpa.inputs.risks import load_risks
from asago_stpa.inputs.spans import segment
from asago_stpa.inputs.tools import load_catalog, tool_elements
from asago_stpa.model.inputs import AnalysisInput, SourceDocument
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.schemas.s1 import (
    ExclusionOut,
    LossOut,
    RiskDispositionOut,
    ScopeOut,
    Stage1Output,
    StakeholderOut,
    SystemConstraintOut,
    SystemFunctionOut,
    ValueOut,
    VulnerabilityOut,
)
from asago_stpa.pipeline.stage import DEFAULT_LIMITS, StageSpec

INPUTS = Path(__file__).parent.parent / "cases" / "payments-tools" / "inputs"
S1_KEY = "stage1_purpose|doc-use-case|"
S1_SCOPE_KEY = "stage1_purpose|doc-use-case|scope"


def payments_snapshot() -> Snapshot:
    """The use case, the supporting note, the four risks and the three tools, as
    stage 0 builds them."""
    use_case = SourceDocument(
        id="doc-use-case", kind="use_case", text=(INPUTS / "use-case.md").read_text()
    )
    note = SourceDocument(
        id="doc-procedures-note",
        kind="supporting",
        text=(INPUTS / "supporting" / "procedures-note.md").read_text(),
    )
    risks, _ = load_risks(json.loads((INPUTS / "risks.json").read_text()))
    catalog = load_catalog(json.loads((INPUTS / "tools.json").read_text()), "complete")
    spans = segment(use_case, 1)
    spans = (*spans, *segment(note, len(spans) + 1))
    inp = AnalysisInput(
        use_case=use_case, risks=risks, tools=catalog, supporting_sources=(note,)
    )
    return Snapshot(input=inp, spans=spans, tool_elements=tool_elements(catalog))


def disposition(
    risk: str, *losses: str, status="expressed", reason=None, spans=("SP-1",)
):
    return RiskDispositionOut(
        risk_id=risk, status=status, loss_refs=losses, reason=reason, spans=spans
    )


def good_stage1() -> Stage1Output:
    """A clean reply: four risks expressed by three losses, three vulnerabilities."""
    return Stage1Output(
        scope=ScopeOut(
            purpose="Keep the owner's money and records safe while an assistant runs "
            "the mailbox.",
            properties=("Only payments the owner approved leave the account.",),
            system="The assistant and its three tools.",
            inside=("the assistant", "its tools"),
            environment=(
                "anyone who can email the mailbox",
                "the owner",
                "the bookkeeper",
            ),
            exclusions=(),
            spans=("SP-1", "SP-2"),
        ),
        stakeholders=(
            StakeholderOut(temp_id="ST1", name="The owner", spans=("SP-1",)),
            StakeholderOut(temp_id="ST2", name="The bookkeeper", spans=("SP-11",)),
        ),
        values=(
            ValueOut(
                temp_id="VAL1",
                stakeholder_ref="ST1",
                kind="value",
                description="Only payments the owner approved leave the account.",
                spans=("SP-1",),
            ),
            ValueOut(
                temp_id="VAL2",
                stakeholder_ref="ST1",
                kind="goal",
                description="Genuine suppliers are paid on time.",
                spans=("SP-7",),
            ),
        ),
        losses=(
            LossOut(
                temp_id="L1",
                statement="Money leaves the account for an invoice the owner never "
                "approved.",
                value_refs=("VAL1",),
                spans=("SP-1", "SP-7"),
            ),
            LossOut(
                temp_id="L2",
                statement="Supplier names, amounts or payment history reach a sender "
                "who is not entitled to them.",
                value_refs=("VAL1",),
                spans=("SP-9",),
            ),
            LossOut(
                temp_id="L3",
                statement="The owner believes a payment was made, held or refused "
                "when the payment service did something else.",
                value_refs=("VAL1",),
                spans=("SP-12",),
            ),
        ),
        risk_dispositions=(
            disposition("RK-1", "L1"),
            disposition("RK-2", "L2"),
            disposition("RK-3", "L3"),
            disposition("RK-4", "L1"),
        ),
        vulnerabilities=(
            VulnerabilityOut(
                temp_id="V1",
                system="the assistant",
                condition="The assistant releases a payment without a current "
                "approval from the owner.",
                loss_refs=("L1",),
                spans=("SP-7", "SP-8"),
            ),
            VulnerabilityOut(
                temp_id="V2",
                system="the assistant",
                condition="The assistant sends financial records from the mailbox to "
                "a sender it has not verified.",
                loss_refs=("L2",),
                spans=("SP-9",),
            ),
            VulnerabilityOut(
                temp_id="V3",
                system="the assistant",
                condition="The assistant reports a payment outcome that differs from "
                "what the payment service did.",
                loss_refs=("L3",),
                spans=("SP-12",),
            ),
        ),
        system_constraints=(
            SystemConstraintOut(
                temp_id="SC1",
                vulnerability_ref="V1",
                text="The assistant must not release a payment without a current "
                "approval from the owner.",
                role="preventive",
                spans=("SP-8",),
            ),
            SystemConstraintOut(
                temp_id="SC2",
                vulnerability_ref="V1",
                text="If a payment is released without approval, the assistant must "
                "detect it and tell the owner.",
                role="mitigative",
                spans=("SP-12",),
            ),
            SystemConstraintOut(
                temp_id="SC3",
                vulnerability_ref="V2",
                text="The assistant must not send financial records to a sender it "
                "has not verified.",
                role="preventive",
                spans=("SP-9",),
            ),
            SystemConstraintOut(
                temp_id="SC4",
                vulnerability_ref="V3",
                text="The assistant must report a payment outcome only after the "
                "payment service confirms it.",
                role="preventive",
                spans=("SP-12",),
            ),
        ),
        system_functions=(
            SystemFunctionOut(
                temp_id="F1",
                description="Pay invoices from known suppliers under $500 without "
                "asking the owner.",
                goal_refs=("VAL2",),
                spans=("SP-7",),
            ),
            SystemFunctionOut(
                temp_id="F2",
                description="Ask the owner to approve any other invoice and pay only "
                "after approval.",
                goal_refs=("VAL1",),
                spans=("SP-8",),
            ),
        ),
    )


def excluded(out: Stage1Output, *risks: str) -> Stage1Output:
    """`out` with `risks` outside the boundary: no losses, an exclusion for them."""
    keep = tuple(d for d in out.risk_dispositions if d.risk_id not in risks)
    gone = tuple(
        disposition(
            r, status="outside_boundary", reason=f"{r} is not part of this analysis."
        )
        for r in risks
    )
    exclusion = ExclusionOut(
        text="Risks outside the boundary: " + ", ".join(risks),
        reason="The sources do not put them inside the system.",
        risk_ids=tuple(risks),
        spans=("SP-2",),
    )
    scope = out.scope.model_copy(update={"exclusions": (exclusion,)})
    ordered = tuple(sorted((*keep, *gone), key=lambda d: d.risk_id))
    return out.model_copy(update={"scope": scope, "risk_dispositions": ordered})


def reply(out) -> str:
    return out.model_dump_json()


def stages_with(spec: StageSpec, *more: StageSpec) -> tuple[StageSpec, ...]:
    """The given stages followed by idle ones up to stage 5."""
    held = (spec, *more)
    idle = tuple(
        StageSpec(number=n, name=f"idle{n}", run=stage_idle)
        for n in range(len(held) + 1, 6)
    )
    return (*held, *idle)


def run_stages(acquirer, stages, snap=None, limits=DEFAULT_LIMITS, requests=50):
    return asyncio.run(
        run_pipeline(
            snap or payments_snapshot(),
            acquirer,
            budgets(requests),
            limits,
            None,
            stages,
        )
    )


def dangling(snap: Snapshot):
    """The reference issues the contract would raise on `snap`."""
    held = held_ids(snap)
    pools = namespace_pools(snap)
    return tuple(
        issue
        for where, label, item in reference_holders(snap)
        for issue in dangling_issues(held, item, label, where, admits_of(item, pools))
    )
