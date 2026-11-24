"""Records of the loss-scenario step: actors, access, adversary assumptions,
causal factors, seeds and loss scenarios."""

from typing import Literal, Self

from pydantic import model_validator

from asago_stpa.model.base import (
    ActorId,
    AdvId,
    ClaimId,
    ElementRef,
    EntityId,
    FactorId,
    Frozen,
    InfoFlowId,
    Placeholder,
    Record,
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

    `uses` is the capability the factor needs; `supported_by` cites the access
    claims that evidence part of it; `hypothetical` states the part no access
    claim supports, which needs a rationale.
    """

    actor: ActorId
    uses: AccessGrant
    supported_by: tuple[ClaimId, ...]
    hypothetical: AccessGrant | None
    prerequisites: tuple[str, ...]
    rationale: str | None

    @model_validator(mode="after")
    def _rationale_when_hypothetical(self) -> Self:
        if self.hypothetical is not None and not (self.rationale or "").strip():
            raise ValueError(
                f"adversary assumption {self.id}: a hypothetical "
                "capability needs a rationale"
            )
        return self


class CausalFactor(Record):
    """One cause inside a loss scenario.

    `component` is the controller-process-model category and applies only to
    class 1 (controller decision) factors. `adversary` names the assumption an
    adversarial origin needs, and only that origin. `failure` separates a
    failure cause from the process operating as specified.
    """

    seed: SeedId
    scenario_class: Literal[1, 2, 3, 4]
    locus: ElementRef
    component: Literal["A", "B", "C", "D", "E", "F"] | None
    origin: Literal["adversarial", "agent_flaw", "human_flaw", "environment"]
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
    def _component_only_for_class_one(self) -> Self:
        if self.scenario_class != 1 and self.component is not None:
            raise ValueError(
                f"causal factor {self.id}: a component belongs to a class 1 factor only"
            )
        return self


class ScenarioSeed(Record):
    """A skeleton derived from one UCA, one per scenario class.

    Classes 1 and 2 keep the UCA (the controller decided on wrong
    information); classes 3 and 4 invert it (the control path or the process
    made it as if the UCA had happened). `flows` and `path` carry a
    placeholder when the sources leave them open.
    """

    derived_from_uca: UcaId
    uca_type: UcaType
    scenario_class: Literal[1, 2, 3, 4]
    uca_occurs: bool
    skeleton: str
    timing: TimingSpec | None
    duration: DurationSpec | None
    flows: tuple[InfoFlowId, ...] | Placeholder
    path: tuple[EntityId, ...] | Placeholder

    @model_validator(mode="after")
    def _occurrence_follows_class(self) -> Self:
        expected = self.scenario_class in (1, 2)
        if self.uca_occurs != expected:
            stance = "keeps" if expected else "inverts"
            raise ValueError(
                f"scenario seed {self.id}: class {self.scenario_class} "
                f"{stance} the uca, so uca_occurs must be {expected}"
            )
        return self


class LossScenario(Record):
    """A conjunction of causal factors, with optional alternatives.

    `requires` are the conjunctive prerequisites; `alternatives` holds
    disjunctive groups. `mode` separates failure causes from the process
    operating as specified; `status` records how far the scenario is refined.
    """

    seeds: tuple[SeedId, ...]
    vulnerabilities: tuple[VulnId, ...]
    requires: tuple[FactorId, ...]
    alternatives: tuple[tuple[FactorId, ...], ...]
    timing: TimingSpec | None
    assumptions: tuple[str, ...]
    mode: Literal["failure", "as_specified", "mixed"]
    status: Literal["open", "refined", "not_applicable"]
    reason: str | None
