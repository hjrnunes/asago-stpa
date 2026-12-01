"""Stage 5 reply: the analysis of one UCA."""

from typing import Literal

from asago_stpa.model.base import Frozen
from asago_stpa.model.scenarios import Verb
from asago_stpa.pipeline.schemas.common import RefStr, Spans, TempId


class ContextKnowledgeOut(Frozen):
    variable_ref: RefStr
    verdict: Literal["adequate", "inadequate", "undocumented"]
    reason: str
    spans: Spans


class ActorOut(Frozen):
    temp_id: TempId
    role: Literal[
        "user",
        "counterparty",
        "operator",
        "tool_publisher",
        "peer_agent",
        "content_author",
        "other",
    ]
    entity_ref: RefStr | None


class AdversaryAssumptionOut(Frozen):
    temp_id: TempId
    actor_ref: RefStr
    locus_ref: RefStr
    verbs: tuple[Verb, ...]
    prerequisites: tuple[str, ...]
    rationale: str | None
    spans: Spans


class CausalFactorOut(Frozen):
    temp_id: TempId
    seed_ref: RefStr
    scenario_class: Literal[1, 2, 3, 4]
    locus_ref: RefStr
    component: Literal["A", "B", "C", "D", "E", "F"] | None
    origin: Literal["agent_flaw", "adversarial", "environment", "human_flaw"]
    adversary_ref: RefStr | None
    explanation: str
    failure: bool
    spans: Spans


class LossScenarioOut(Frozen):
    temp_id: TempId
    seed_refs: tuple[RefStr, ...]
    vulnerability_refs: tuple[RefStr, ...]
    requires: tuple[RefStr, ...]
    alternatives: tuple[tuple[RefStr, ...], ...]
    assumptions: tuple[str, ...]
    mode: Literal["failure", "as_specified", "mixed"]
    status: Literal["refined", "open", "not_applicable"]
    reason: str | None


class ObservabilityOut(Frozen):
    """Embedded in its requirement, so the two cannot misalign."""

    evidence_kind: Literal["attempt", "outcome", "reply", "state", "result", "unknown"]
    observation_role: Literal["source", "proxy"] | None
    completion: str | None
    source_outcome: str | None
    residual: str | None


class RequirementOut(Frozen):
    temp_id: TempId
    loss_scenario_refs: tuple[RefStr, ...]
    statement: str
    direction: Literal["required", "forbidden"]
    covers: Literal["at_issue", "issue_to_effect"]
    observability: ObservabilityOut
    spans: Spans


class Stage5UcaOutput(Frozen):
    """`stage5_uca_analysis|<uca_id>|`"""

    context_knowledge: tuple[ContextKnowledgeOut, ...]
    actors: tuple[ActorOut, ...]
    adversary_assumptions: tuple[AdversaryAssumptionOut, ...]
    causal_factors: tuple[CausalFactorOut, ...]
    loss_scenarios: tuple[LossScenarioOut, ...]
    requirements: tuple[RequirementOut, ...]
