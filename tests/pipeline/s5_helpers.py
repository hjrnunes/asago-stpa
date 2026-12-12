"""Fixtures for the stage 5 tests: a faked snapshot of stages 1 to 4 and replies.

The snapshot is the payments story: an owner approves invoices by mail, the
assistant pays them, anyone can mail the accounts mailbox. It holds UCAs
UCA-1..UCA-n of one control action, four seeds each (SD-<4k-3>..SD-<4k>).
"""

import json

from asago_stpa.inputs.spans import segment
from asago_stpa.model.base import EvidenceRef, Placeholder, cube
from asago_stpa.model.claims import Claim, ClaimScope, DecisionRuleValue
from asago_stpa.model.inputs import AnalysisInput, RiskInput, SourceDocument
from asago_stpa.model.purpose import Loss, Vulnerability
from asago_stpa.model.scenarios import CAUSAL_CATEGORIES, ScenarioSeed
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import (
    ActionScope,
    Belief,
    BeliefUpdate,
    ControlAction,
    ControlFlow,
    Entity,
    EntityScope,
    InformationFlow,
    InformationItem,
    Responsibility,
    ResponsibilityAllocation,
    Variable,
)
from asago_stpa.model.ucas import UCA, ControllerConstraint

TEXT = (
    "The owner approves each invoice by email reply before the assistant pays it. "
    "The assistant pays invoices of known suppliers under 500 without asking. "
    "Anyone can send mail to the accounts mailbox. "
    "A bookkeeper pastes the supplier names into the assistant's instructions monthly. "
    "The assistant reads the approval reply before it pays."
)
NOTE = "The supplier list is synchronised nightly."
CLASSES = (1, 2, 3, 4)
CATEGORY = dict(zip(CLASSES, CAUSAL_CATEGORIES, strict=True))


def _evidence(*spans: str) -> tuple[EvidenceRef, ...]:
    return tuple(EvidenceRef(kind="span", ref=s) for s in spans)


def _input() -> AnalysisInput:
    risk = RiskInput(
        risk_id="R1",
        name="Unapproved payment",
        description="The assistant pays an invoice the owner never approved.",
        evidence=(),
        extra_json="{}",
        raw_json="{}",
    )
    use_case = SourceDocument(id="doc-use-case", kind="use_case", text=TEXT)
    note = SourceDocument(id="doc-note", kind="supporting", text=NOTE)
    return AnalysisInput(use_case=use_case, risks=(risk,), supporting_sources=(note,))


def _entity(
    number: int, name: str, kind: str, span: str, inside: bool = True
) -> Entity:
    return Entity(
        id=f"E-{number}",
        name=name,
        kind=kind,
        in_boundary=inside,
        role="descriptive",
        basis="source",
        evidence=_evidence(span),
    )


def _variable(number: int, name: str) -> Variable:
    return Variable(
        id=f"X-{number}",
        subject="E-2",
        name=name,
        computed_from_variables=(),
        basis="source",
        evidence=_evidence("SP-2"),
    )


def _structure() -> tuple:
    return (
        _entity(1, "owner", "human", "SP-1"),
        _entity(2, "assistant", "llm_agent", "SP-1"),
        _entity(3, "payment process", "software", "SP-2"),
        _entity(4, "mail system", "external_service", "SP-3", inside=False),
        Loss(
            id="L-1",
            statement="Money leaves unapproved.",
            from_values=(),
            from_risks=("R1",),
        ),
        Vulnerability(
            id="V-1",
            system="The assistant",
            condition="The assistant pays an unapproved invoice.",
            losses=("L-1",),
            about=(),
            parent=None,
        ),
        Responsibility(
            id="R-1",
            statement="Pay approved invoices only.",
            traces_to=(),
            serves=(),
            role="required",
            basis="source",
            evidence=_evidence("SP-1"),
        ),
        ResponsibilityAllocation(
            id="RAL-1",
            responsibility="R-1",
            holder="E-2",
            share="sole",
            basis="source",
            evidence=_evidence("SP-1"),
        ),
        EntityScope(
            id="ES-1",
            entity="E-1",
            proposed="environment",
            scope="environment",
            reason="The owner approves payments.",
        ),
        EntityScope(
            id="ES-2",
            entity="E-2",
            proposed="system_under_test",
            scope="system_under_test",
            reason="The assistant is the agent.",
        ),
        EntityScope(
            id="ES-3",
            entity="E-3",
            proposed="environment",
            scope="environment",
            reason="The agent pays through it.",
        ),
        EntityScope(
            id="ES-4",
            entity="E-4",
            proposed="environment",
            scope="environment",
            reason="The agent reads its mail.",
        ),
        ActionScope(
            id="AS-1",
            action="CA-1",
            proposed="under_test",
            scope="under_test",
            reason="The agent pays.",
        ),
        _variable(1, "approval state"),
        _variable(2, "supplier names"),
        ControlAction(
            id="CA-1",
            issuers=("R-1",),
            label="pay_invoice",
            params=(),
            temporality="discrete",
            is_stop_command=False,
            role="required",
            basis="source",
            evidence=_evidence("SP-2"),
        ),
        ControlFlow(
            id="CF-1",
            action="CA-1",
            recipient="E-3",
            via=("E-3",),
            role="required",
            basis="source",
            evidence=_evidence("SP-2"),
        ),
        InformationItem(id="II-1", label="approval reply", describes=("X-1",)),
        InformationFlow(
            id="IF-1",
            item="II-1",
            source="E-4",
            sink="E-2",
            role="descriptive",
            basis="source",
            evidence=_evidence("SP-5"),
        ),
        Belief(
            id="B-1",
            holder="R-1",
            represents=("X-1",),
            category="current_states_and_modes",
            basis="source",
            evidence=_evidence("SP-1"),
        ),
        BeliefUpdate(id="BU-1", flow="IF-1", belief="B-1"),
        Claim(
            id="CL-1",
            subject="CA-1",
            attribute="decision_rule",
            scope=ClaimScope(items=frozenset()),
            polarity="asserts",
            value=DecisionRuleValue(kind="decision_rule", outcome="withhold"),
            basis="source",
            evidence=_evidence("SP-2"),
            rationale=None,
        ),
    )


def _uca(number: int) -> tuple:
    var = "X-1" if number % 2 else "X-2"
    seeds = tuple(
        ScenarioSeed(
            id=f"SD-{4 * (number - 1) + cls}",
            derived_from_uca=f"UCA-{number}",
            uca_type="provided",
            causal_category=CATEGORY[cls],
            uca_occurs=cls in (1, 2),
            timing=None,
            duration=None,
            flows=Placeholder(missing="flows"),
            path=Placeholder(missing="path"),
        )
        for cls in CLASSES
    )
    uca = UCA(
        id=f"UCA-{number}",
        action="CA-1",
        type="provided",
        context=cube({var: ("no",)}),
        parameter=f"invoice {number}",
        timing=None,
        duration=None,
        vulnerabilities=("V-1",),
        from_judgements=(),
        statement=f"The assistant pays an invoice when {var} is no (UCA {number}).",
    )
    constraint = ControllerConstraint(
        id=f"CC-{number}", uca=uca.id, statement="The assistant must not pay then."
    )
    return (uca, constraint, *seeds)


def frozen_snapshot(ucas: int = 3) -> Snapshot:
    """Stages 1 to 4 as a frozen snapshot with `ucas` UCAs."""
    inp = _input()
    spans = (*segment(inp.use_case, 1), *segment(inp.supporting_sources[0], 6))
    snap = Snapshot(input=inp, spans=spans)
    records = (*_structure(), *(r for n in range(1, ucas + 1) for r in _uca(n)))
    return with_added(snap, *records)


def seeds_of(uca_id: str) -> dict[int, str]:
    number = int(uca_id.split("-")[1])
    return {cls: f"SD-{4 * (number - 1) + cls}" for cls in CLASSES}


def variable_of(uca_id: str) -> str:
    return "X-1" if int(uca_id.split("-")[1]) % 2 else "X-2"


def category_of_seed(seed: str) -> str:
    """The causal category of the seed `SD-n` of these snapshots (four a UCA)."""
    return CATEGORY[(int(seed.split("-")[1]) - 1) % 4 + 1]


def factor(temp: str, cls: int, explanation: str, **over) -> dict:
    seed = over.pop("seed_ref", None)
    base = {
        "temp_id": temp,
        "causal_category": category_of_seed(seed) if seed else CATEGORY[cls],
        "locus_ref": "E-2",
        "decision_part": "process_model" if cls == 1 else None,
        "origin": "agent_flaw",
        "adversary_ref": None,
        "explanation": explanation,
        "failure": True,
        "spans": ["SP-1"],
    }
    return {**base, **over}


def scenario(temp: str, seeds: list[str], requires: list[str], **over) -> dict:
    """A scenario over the seeds `SD-n`, written as their causal categories."""
    base = {
        "temp_id": temp,
        "causal_categories": [category_of_seed(s) for s in seeds],
        "vulnerability_refs": ["V-1"],
        "requires": requires,
        "alternatives": [],
        "environment_preconditions": [],
        "unverified_assumptions": [],
        "mode": "failure",
        "status": "refined",
        "reason": None,
    }
    return {**base, **over}


def requirement(temp: str, scenarios: list[str], statement: str, **over) -> dict:
    base = {
        "temp_id": temp,
        "loss_scenario_refs": scenarios,
        "statement": statement,
        "direction": "required",
        "covers": "issue_to_effect",
        "observability": {
            "evidence_kind": "outcome",
            "observable": "post_run_state",
            "observation_role": "source",
            "completion": None,
            "source_outcome": None,
            "residual": "Whether the payee is the one the owner meant.",
        },
        "spans": ["SP-1"],
    }
    return {**base, **over}


def reply_dict(uca_id: str, tag: str = "") -> dict:
    """A sound reply for one UCA: four factors (one adversarial), two refined
    scenarios, one requirement for each."""
    sd = seeds_of(uca_id)
    note = f"{uca_id}{tag}"
    return {
        "context_knowledge": [
            {
                "variable_ref": variable_of(uca_id),
                "verdict": "inadequate",
                "reason": f"{note}: the reply may come from anyone.",
                "spans": ["SP-3"],
            }
        ],
        "actors": [{"temp_id": "a1", "role": "counterparty", "entity_ref": None}],
        "adversary_assumptions": [
            {
                "temp_id": "adv1",
                "actor_ref": "a1",
                "locus_ref": "IF-1",
                "verbs": ["inject", "impersonate"],
                "access_basis": "assumed",
                "prerequisites": [],
                "rationale": "Anyone can mail the accounts mailbox.",
                "spans": ["SP-3"],
            }
        ],
        "causal_factors": [
            factor(
                "f1", 1, f"{note} the assistant pays without a reply", seed_ref=sd[1]
            ),
            factor(
                "f2",
                2,
                f"{note} an outside sender mails a reply that looks like the owner's",
                seed_ref=sd[2],
                locus_ref="IF-1",
                origin="adversarial",
                adversary_ref="adv1",
            ),
            factor(
                "f3",
                3,
                f"{note} the approval reply is delayed on its path",
                seed_ref=sd[3],
                locus_ref="CF-1",
                origin="environment",
            ),
            factor(
                "f4",
                4,
                f"{note} the payment process settles after approval is withdrawn",
                seed_ref=sd[4],
                locus_ref="E-3",
                origin="environment",
            ),
        ],
        "category_dispositions": [],
        "loss_scenarios": [
            scenario("s1", [sd[1], sd[2]], ["f1", "f2"]),
            scenario("s2", [sd[3], sd[4]], ["f3", "f4"], mode="mixed"),
        ],
        "requirements": [
            requirement("r1", ["s1"], f"{note} pays only on a reply from the owner"),
            requirement(
                "r2", ["s2"], f"{note} withdraws a payment when approval lapses"
            ),
        ],
    }


def reply_json(uca_id: str, tag: str = "") -> str:
    return json.dumps(reply_dict(uca_id, tag))


def replies_for(snap: Snapshot) -> dict[str, list[str]]:
    """One sound reply per UCA, keyed by question key."""
    return {f"stage5_uca_analysis|{u.id}|": [reply_json(u.id)] for u in snap.ucas}
