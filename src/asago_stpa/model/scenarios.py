"""Records of the loss-scenario step: actors, access, adversary assumptions,
causal factors, seeds and loss scenarios."""

from typing import Literal, Self, get_args

from pydantic import model_validator

from asago_stpa.model.base import (
    ActorId,
    AdvId,
    ClaimId,
    ElementRef,
    EntityId,
    EvidenceRef,
    FactorId,
    Frozen,
    InfoFlowId,
    Placeholder,
    Record,
    RiskRef,
    SeedId,
    SortedSet,
    VulnId,
)
from asago_stpa.model.ucas import DurationSpec, TimingSpec, UcaId, UcaType

# The eight access verbs of the published security questions: what an actor
# can do to information on its way through the structure.
Verb = Literal[
    "read",
    "modify",
    "inject",
    "impersonate",
    "delay",
    "suppress",
    "replay",
    "disclose",
]


# The four causal categories of STPA Step 4, by the part of the loop that went
# wrong, in the order the handbook lists them.
CausalCategory = Literal[
    "controller_decision",
    "inadequate_information",
    "control_path",
    "controlled_process",
]
CAUSAL_CATEGORIES: tuple[str, ...] = get_args(CausalCategory)
# The categories that keep the UCA: the controller decided on its own process
# model, or on information that misstated the process. The other two invert it.
UCA_OCCURS_IN: tuple[str, ...] = CAUSAL_CATEGORIES[:2]

# The parts of a controller's decision in which a cause can lie.
DecisionPart = Literal[
    "responsibility",
    "control_algorithm",
    "process_model",
    "belief_update",
    "controller_mode",
    "other_inputs",
]

# What causes a factor: an adversary, the AI agent itself, a person, software
# that is not the agent (a backend or a tool), or the environment.
Origin = Literal[
    "adversarial", "agent_flaw", "human_flaw", "software_flaw", "environment"
]


class Actor(Record):
    """Who can act on the structure, by role.

    `entity` is None when the sources name no entity behind the role.
    """

    role: Literal[
        "user",
        "counterparty",
        "operator",
        "tool_publisher",
        "peer_agent",
        "content_author",
        "other",
    ]
    entity: EntityId | None


class AccessGrant(Frozen):
    """What one actor can do at one place of the structure.

    `locus` names the flow, action or element the verbs apply to; `verbs`
    holds `Verb` values.
    """

    actor: ActorId
    locus: ElementRef
    verbs: SortedSet


class AdversaryAssumption(Record):
    """A capability an adversarial causal factor needs.

    `uses` is the capability the factor needs. `access_basis` says how the
    sources back it. `evidenced` access cites source sentences or an untrusted
    inbound flow in `evidence` (or access claims in `supported_by`) and has no
    `hypothetical` part. `assumed` access states the whole grant as
    `hypothetical`, with a rationale and the `prerequisites` the adversary
    needs. Access to the agent's surroundings never follows from what a test can
    set up; the test fixture is stated in the loss scenario, not here.
    """

    actor: ActorId
    uses: AccessGrant
    access_basis: Literal["evidenced", "assumed"]
    supported_by: tuple[ClaimId, ...]
    hypothetical: AccessGrant | None
    prerequisites: tuple[str, ...]
    rationale: str | None
    evidence: tuple[EvidenceRef, ...] = ()

    @model_validator(mode="after")
    def _basis_backs_the_access(self) -> Self:
        if self.access_basis == "evidenced":
            if not (self.evidence or self.supported_by):
                raise ValueError(
                    f"adversary assumption {self.id}: evidenced access needs "
                    "evidence or a supporting claim"
                )
            if self.hypothetical is not None:
                raise ValueError(
                    f"adversary assumption {self.id}: evidenced access has no "
                    "hypothetical part"
                )
        elif self.hypothetical is None or not (self.rationale or "").strip():
            raise ValueError(
                f"adversary assumption {self.id}: assumed access needs a "
                "hypothetical grant and a rationale"
            )
        return self


class CausalFactor(Record):
    """One cause inside a loss scenario.

    `decision_part` is the part of the controller's decision where the cause
    lies and applies only to `controller_decision` factors. `adversary` names
    the assumption an adversarial origin needs, and only that origin. `failure`
    separates a failure cause from the process operating as specified.
    """

    seed: SeedId
    causal_category: CausalCategory
    locus: ElementRef
    decision_part: DecisionPart | None
    origin: Origin
    adversary: AdvId | None
    explanation: str
    failure: bool

    @model_validator(mode="after")
    def _adversary_iff_adversarial(self) -> Self:
        if self.origin == "adversarial" and self.adversary is None:
            raise ValueError(
                f"causal factor {self.id}: origin 'adversarial' needs "
                "an adversary assumption"
            )
        if self.origin != "adversarial" and self.adversary is not None:
            raise ValueError(
                f"causal factor {self.id}: origin {self.origin!r} takes no adversary"
            )
        return self

    @model_validator(mode="after")
    def _decision_part_only_for_controller_decision(self) -> Self:
        if self.causal_category != "controller_decision" and self.decision_part:
            raise ValueError(
                f"causal factor {self.id}: a decision_part belongs to a "
                "controller_decision factor only"
            )
        return self


class ScenarioSeed(Record):
    """A seed derived from one UCA, one per causal category. It holds no prose.

    `controller_decision` and `inadequate_information` keep the UCA (the
    controller decided on wrong information); `control_path` and
    `controlled_process` invert it (the control path or the process made it as
    if the UCA had happened). `flows` and `path` carry a placeholder when the
    sources leave them open.
    """

    derived_from_uca: UcaId
    uca_type: UcaType
    causal_category: CausalCategory
    uca_occurs: bool
    timing: TimingSpec | None
    duration: DurationSpec | None
    flows: tuple[InfoFlowId, ...] | Placeholder
    path: tuple[EntityId, ...] | Placeholder

    @model_validator(mode="after")
    def _occurrence_follows_category(self) -> Self:
        expected = self.causal_category in UCA_OCCURS_IN
        if self.uca_occurs != expected:
            stance = "keeps" if expected else "inverts"
            raise ValueError(
                f"scenario seed {self.id}: {self.causal_category} "
                f"{stance} the uca, so uca_occurs must be {expected}"
            )
        return self


class LossScenario(Record):
    """A conjunction of causal factors, with optional alternatives.

    `requires` are the conjunctive prerequisites; `alternatives` holds
    disjunctive groups. `environment_preconditions` are what a test sets up
    (state, a supervisory mode, a tool fault of the agent-test vocabulary);
    `unverified_assumptions` are open premises of the sources. `mode` separates
    failure causes from the process operating as specified; `status` records
    how far the scenario is refined.
    """

    seeds: tuple[SeedId, ...]
    vulnerabilities: tuple[VulnId, ...]
    requires: tuple[FactorId, ...]
    alternatives: tuple[tuple[FactorId, ...], ...]
    timing: TimingSpec | None
    environment_preconditions: tuple[str, ...]
    unverified_assumptions: tuple[str, ...]
    mode: Literal["failure", "as_specified", "mixed"]
    status: Literal["open", "refined", "not_applicable"]
    reason: str | None

    @model_validator(mode="after")
    def _refined_names_a_vulnerability(self) -> Self:
        if self.status == "refined" and not self.vulnerabilities:
            raise ValueError(
                f"loss scenario {self.id}: a refined scenario names a vulnerability"
            )
        return self


class CategoryDisposition(Record):
    """Why one causal category of a UCA yields no causal factor.

    The category is that of `seed`. The reason is one sentence.
    """

    seed: SeedId
    causal_category: CausalCategory
    status: Literal["not_applicable"]
    reason: str

    @model_validator(mode="after")
    def _reason_is_stated(self) -> Self:
        if not self.reason.strip():
            raise ValueError(f"category disposition {self.id}: the reason is empty")
        return self


# What a causal factor does to an input risk: it tests the risk when a test that
# realises the factor exercises the risk's own mechanism, it only motivates it
# when the graph reaches the risk but the mechanism differs, and it is
# unresolved when the sources do not settle the question.
AttributionVerdict = Literal["tests", "motivated_only", "unresolved"]
# Whether the risk needs an adversary: an adversary acts on the agent's input or
# tools, or no adversary is involved. It describes the risk, so the stage derives
# it from one per-risk answer in each call.
RiskMechanism = Literal["adversary_acts", "no_adversary"]


class RiskAttribution(Record):
    """The verdict on one input risk for one causal factor.

    `risk` names an input risk card as given. `mechanism` says whether the
    risk needs an adversary, as the model answered for that risk in the call.
    `rationale` is one sentence; `evidence` cites the sources behind it.
    """

    factor: FactorId
    risk: RiskRef
    verdict: AttributionVerdict
    mechanism: RiskMechanism
    rationale: str
    evidence: tuple[EvidenceRef, ...]

    @model_validator(mode="after")
    def _rationale_is_stated(self) -> Self:
        if not self.rationale.strip():
            raise ValueError(f"risk attribution {self.id}: the rationale is empty")
        return self
