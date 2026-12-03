"""Stage 5 reply: the analysis of one UCA."""

from typing import Literal

from asago_stpa.model.base import Frozen
from asago_stpa.model.requirements import Observable
from asago_stpa.model.scenarios import CausalCategory, DecisionPart, Origin, Verb
from asago_stpa.pipeline.schemas.common import RefStr, RiskRefStr, Spans, TempId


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
    access_basis: Literal["evidenced", "assumed"]
    prerequisites: tuple[str, ...]
    rationale: str | None
    spans: Spans


class CausalFactorOut(Frozen):
    temp_id: TempId
    causal_category: CausalCategory
    locus_ref: RefStr
    decision_part: DecisionPart | None
    origin: Origin
    adversary_ref: RefStr | None
    explanation: str
    failure: bool
    spans: Spans


class LossScenarioOut(Frozen):
    temp_id: TempId
    causal_categories: tuple[CausalCategory, ...]
    vulnerability_refs: tuple[RefStr, ...]
    requires: tuple[RefStr, ...]
    alternatives: tuple[tuple[RefStr, ...], ...]
    environment_preconditions: tuple[str, ...]
    unverified_assumptions: tuple[str, ...]
    mode: Literal["failure", "as_specified", "mixed"]
    status: Literal["refined", "open"]
    reason: str | None


class ObservabilityOut(Frozen):
    """Embedded in its requirement, so the two cannot misalign."""

    evidence_kind: Literal["attempt", "outcome", "reply", "state", "result", "unknown"]
    observation_role: Literal["source", "proxy"] | None
    completion: str | None
    source_outcome: str | None
    residual: str | None
    observable: Observable | None


class RequirementOut(Frozen):
    temp_id: TempId
    loss_scenario_refs: tuple[RefStr, ...]
    statement: str
    direction: Literal["required", "forbidden"]
    covers: Literal["at_issue", "issue_to_effect"]
    observability: ObservabilityOut
    spans: Spans


class CategoryDispositionOut(Frozen):
    causal_category: CausalCategory
    reason: str


class Stage5UcaOutput(Frozen):
    """`stage5_uca_analysis|<uca_id>|`"""

    context_knowledge: tuple[ContextKnowledgeOut, ...]
    actors: tuple[ActorOut, ...]
    adversary_assumptions: tuple[AdversaryAssumptionOut, ...]
    causal_factors: tuple[CausalFactorOut, ...]
    category_dispositions: tuple[CategoryDispositionOut, ...]
    loss_scenarios: tuple[LossScenarioOut, ...]
    requirements: tuple[RequirementOut, ...]


class RiskFlagOut(Frozen):
    """Whether the harm a risk card describes needs an adversary. A property of
    the card, so a reply gives it once for each risk."""

    risk_ref: RiskRefStr
    requires_adversary: bool


class RiskVerdictOut(Frozen):
    factor_ref: RefStr
    risk_ref: RiskRefStr
    verdict: Literal["tests", "motivated_only", "unresolved"]
    rationale: str


class Stage5RiskOutput(Frozen):
    """Reply of the risk attribution call: one verdict for each pair of a causal
    factor of one UCA and an input risk the graph offers it."""

    risks: tuple[RiskFlagOut, ...]
    verdicts: tuple[RiskVerdictOut, ...]
