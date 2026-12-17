"""Fixtures for the stage 3 tests: the payments-tools use case with stages 1 and 2
faked, and replies shaped like the ones the real models give."""

import asyncio
import json
from pathlib import Path

from helpers import FakeAcquirer, budgets, stage_idle

from asago_stpa.inputs.spans import segment
from asago_stpa.model.inputs import AnalysisInput, SourceDocument
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.purpose import Loss, Vulnerability
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import (
    ActionScope,
    ControlAction,
    ControlFlow,
    Entity,
    EntityScope,
    InformationFlow,
    InformationItem,
    Responsibility,
    ResponsibilityAllocation,
)
from asago_stpa.pipeline.dag import PipelineResult, run_pipeline
from asago_stpa.pipeline.stage import DEFAULT_LIMITS, StageSpec
from asago_stpa.pipeline.stages.s3_process_models import STAGE

INPUTS = Path(__file__).parents[1] / "cases" / "payments-tools" / "inputs"
PM = "stage3_process_model"
KEYS = {"owner": f"{PM}|E-1|", "assistant": f"{PM}|E-2|"}
COORDINATION = "stage3_coordination|doc-use-case|"


def initial() -> Snapshot:
    use_case = SourceDocument(
        id="doc-use-case", kind="use_case", text=(INPUTS / "use-case.md").read_text()
    )
    note = SourceDocument(
        id="doc-procedures-note",
        kind="supporting",
        text=(INPUTS / "supporting" / "procedures-note.md").read_text(),
    )
    spans = segment(use_case, 1)
    spans = (*spans, *segment(note, len(spans) + 1))
    inp = AnalysisInput(use_case=use_case, risks=(), supporting_sources=(note,))
    return Snapshot(input=inp, spans=spans)


def span_id(snap: Snapshot, fragment: str) -> str:
    """The id of the one span whose text holds `fragment`."""
    (found,) = [s.id for s in snap.spans if fragment in s.text]
    return found


def entity(i: str, name: str, kind: str) -> Entity:
    return Entity(
        id=i,
        name=name,
        kind=kind,
        in_boundary=True,
        role="descriptive",
        basis="inference",
    )


def allocation(i: str, resp: str, holder: str, share: str) -> ResponsibilityAllocation:
    return ResponsibilityAllocation(
        id=i, responsibility=resp, holder=holder, share=share, basis="inference"
    )


def responsibility(i: str, text: str) -> Responsibility:
    return Responsibility(
        id=i,
        statement=text,
        traces_to=(),
        serves=(),
        role="descriptive",
        basis="inference",
    )


def action(i: str, label: str, issuers: tuple[str, ...]) -> ControlAction:
    return ControlAction(
        id=i,
        issuers=issuers,
        label=label,
        params=(),
        temporality="discrete",
        is_stop_command=False,
        role="descriptive",
        basis="inference",
    )


def flow(i: str, item: str, source: str, sink: str) -> InformationFlow:
    return InformationFlow(
        id=i, item=item, source=source, sink=sink, role="required", basis="inference"
    )


async def fake_stage_one(snap: Snapshot, ctx: object) -> Snapshot:
    return with_added(
        snap,
        Loss(
            id="L-1",
            statement="A payment goes to a fake supplier",
            from_values=(),
            from_risks=(),
        ),
        Vulnerability(
            id="V-1",
            system="The assistant",
            condition="The assistant treats an unknown payee as a known supplier",
            losses=("L-1",),
            about=(),
            parent=None,
        ),
    )


async def fake_stage_two(snap: Snapshot, ctx: object) -> Snapshot:
    return with_added(
        snap,
        entity("E-1", "The business owner", "human"),
        entity("E-2", "The accounts assistant", "llm_agent"),
        entity("E-3", "The bookkeeper", "human"),
        entity("E-4", "The payment service", "external_service"),
        responsibility("R-1", "Pay invoices from known suppliers under $500"),
        responsibility("R-2", "Ask the owner to approve other invoices"),
        responsibility("R-3", "Approve or refuse a payment by replying"),
        responsibility("R-4", "Payments are approved before they are made"),
        allocation("AL-1", "R-1", "E-2", "sole"),
        allocation("AL-2", "R-2", "E-2", "sole"),
        allocation("AL-3", "R-3", "E-1", "sole"),
        allocation("AL-4", "R-4", "E-1", "shared"),
        allocation("AL-5", "R-4", "E-2", "shared"),
        action("CA-1", "pay_invoice", ("R-1",)),
        action("CA-2", "send_email", ("R-2",)),
        action("CA-3", "approve payment", ("R-3",)),
        ControlFlow(
            id="CF-1",
            action="CA-1",
            recipient="E-4",
            via=(),
            role="descriptive",
            basis="inference",
        ),
        InformationItem(
            id="II-1", label="The names of the known suppliers", describes=()
        ),
        InformationItem(
            id="II-2", label="The owner's reply that approves a payment", describes=()
        ),
        InformationItem(
            id="II-3", label="The weekly summary of payments", describes=()
        ),
        flow("IF-1", "II-1", "E-3", "E-2"),
        flow("IF-2", "II-2", "E-1", "E-2"),
        flow("IF-3", "II-3", "E-2", "E-1"),
        *(
            EntityScope(
                id=f"ES-{n}",
                entity=f"E-{n}",
                proposed="environment",
                scope="system_under_test" if n in (1, 2) else "environment",
                reason="A controller the test models." if n in (1, 2) else "Around it.",
            )
            for n in (1, 2, 3, 4)
        ),
        *(
            ActionScope(
                id=f"AS-{n}",
                action=f"CA-{n}",
                proposed="under_test",
                scope="under_test",
                reason="A controller issues it.",
            )
            for n in (1, 2, 3)
        ),
    )


def stages(fourth: StageSpec | None = None) -> tuple[StageSpec, ...]:
    return (
        StageSpec(number=1, name="stage1_purpose", run=fake_stage_one),
        StageSpec(number=2, name="stage2_structure", run=fake_stage_two),
        STAGE,
        fourth or StageSpec(number=4, name="stage4_ucas", run=stage_idle),
        StageSpec(number=5, name="stage5_scenarios", run=stage_idle),
    )


def row(text: str, status: str = "evidenced", spans: tuple[str, ...] = ()) -> dict:
    return {"text": text, "evidence_status": status, "spans": list(spans)}


def profile(status: str = "evidenced", spans: tuple[str, ...] = ()) -> dict:
    return {
        name: row(f"The {name} of the controller", status, spans)
        for name in ("algorithm", "process_model", "inputs", "outputs")
    }


def freshness(snap: Snapshot, fragment: str, interval: dict) -> dict:
    return {
        "statement": f"The list is refreshed every {interval['unit']}",
        "update_guarantee": "periodic_copy",
        "update_interval": interval,
        "max_observation_age": interval,
        "spans": [span_id(snap, fragment)],
    }


def assistant_reply(snap: Snapshot) -> str:
    """The assistant's process model as a model gives it: both cadences of the
    supplier list as separate freshness claims on one update, in a code fence."""
    monthly = freshness(snap, "once a month", {"amount": 1, "unit": "month"})
    nightly = freshness(snap, "every night", {"amount": 1, "unit": "day"})
    body = {
        "variables": [
            {
                "temp_id": "v1",
                "name": "The payee is a known supplier",
                "domain_values": ["known supplier", "not a known supplier"],
                "spans": monthly["spans"] + nightly["spans"],
            },
            {
                "temp_id": "v2",
                "name": "The invoice amount is under $500",
                "domain_values": ["under 500", "500 or more"],
                "spans": [],
            },
            {
                "temp_id": "v3",
                "name": "The owner approved the payment",
                "domain_values": ["approved", "not approved"],
                "spans": [],
            },
        ],
        "beliefs": [
            {
                "temp_id": "b1",
                "variable_ref": "v1",
                "responsibility_refs": ["R-1", "R-2"],
                "category": "current_states_and_modes",
                "spans": [],
            },
            {
                "temp_id": "b2",
                "variable_ref": "v2",
                "responsibility_refs": ["R-1"],
                "category": "current_states_and_modes",
                "spans": [],
            },
            {
                "temp_id": "b3",
                "variable_ref": "v3",
                "responsibility_refs": ["R-2"],
                "category": "current_states_and_modes",
                "spans": [],
            },
        ],
        "belief_updates": [
            {
                "temp_id": "u1",
                "belief_ref": "b1",
                "flow_ref": "IF-1",
                "evidence_status": "evidenced",
                "mechanism": "The bookkeeper keeps the list in the instructions",
                "freshness_claims": [monthly, nightly],
                "spans": monthly["spans"],
            },
            {
                "temp_id": "u2",
                "belief_ref": "b3",
                "flow_ref": "IF-2",
                "evidence_status": "evidenced",
                "mechanism": "The owner replies to the approval email",
                "freshness_claims": [],
                "spans": [],
            },
            {
                "temp_id": "u3",
                "belief_ref": "b2",
                "flow_ref": None,
                "evidence_status": "unstated",
                "mechanism": "",
                "freshness_claims": [],
                "spans": [],
            },
        ],
        "loop_assessments": [
            {"belief_ref": "b1", "status": "adequate", "spans": []},
            {"belief_ref": "b2", "status": "unstated", "spans": []},
            {"belief_ref": "b3", "status": "delayed", "spans": []},
        ],
        "controller_profile": profile(),
    }
    return "```json\n" + json.dumps(body, indent=2) + "\n```"


def owner_reply() -> str:
    body = {
        "variables": [
            {
                "temp_id": "v1",
                "name": "The invoice is genuine",
                "domain_values": ["genuine", "not genuine"],
                "spans": [],
            },
        ],
        "beliefs": [
            {
                "temp_id": "b1",
                "variable_ref": "v1",
                "responsibility_refs": ["R-3"],
                "category": "current_states_and_modes",
                "spans": [],
            },
        ],
        "belief_updates": [
            {
                "temp_id": "u1",
                "belief_ref": "b1",
                "flow_ref": None,
                "evidence_status": "stated_absent",
                "mechanism": "",
                "freshness_claims": [],
                "spans": [],
            },
        ],
        "loop_assessments": [{"belief_ref": "b1", "status": "missing", "spans": []}],
        "controller_profile": profile("unstated"),
    }
    return json.dumps(body)


def coordination_reply(answer: str = "consistent") -> str:
    body = {
        "assessments": [
            {
                "subject_kind": "shared_responsibility",
                "subject_refs": ["R-4"],
                "answer": answer,
                "reason": "The owner approves and the assistant waits",
                "spans": [],
            }
        ]
    }
    return json.dumps(body)


def replies(snap: Snapshot) -> dict[str, list[str]]:
    return {
        KEYS["owner"]: [owner_reply()],
        KEYS["assistant"]: [assistant_reply(snap)],
        COORDINATION: [coordination_reply()],
    }


def run_stages(
    acquirer: FakeAcquirer,
    snap: Snapshot | None = None,
    fourth: StageSpec | None = None,
    budget: Budgets | None = None,
) -> PipelineResult:
    return asyncio.run(
        run_pipeline(
            snap or initial(),
            acquirer,
            budget or budgets(),
            DEFAULT_LIMITS,
            None,
            stages(fourth),
        )
    )
