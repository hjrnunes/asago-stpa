"""Typed claims: facts about the system that the sources may state in part.

A claim says what holds for one attribute of one element, where it holds and on
what basis. A conflict names claims that cannot all hold. A resolution records
how a person settled one.
"""

from typing import Annotated, Literal, Self, get_args

from pydantic import Field, model_validator

from asago_stpa.model.base import (
    ActorId,
    Basis,
    ClaimId,
    ConflictId,
    Cube,
    Duration,
    ElementRef,
    EvidenceRef,
    Frozen,
    Implementation,
    InfoFlowId,
    Record,
    SortedSet,
    SpanId,
    ToolId,
)
from asago_stpa.model.structure import DecisionCondition

ClaimAttribute = Literal[
    "authority",
    "access",
    "effect",
    "binding",
    "freshness",
    "decision_rule",
    "implementation",
    "controlled_by",
    "abstraction",
    "confidentiality",
    "domain",
]
CLAIM_ATTRIBUTES: tuple[str, ...] = get_args(ClaimAttribute)


class EventRef(Frozen):
    """An event that can invalidate what a claim says, such as a revocation."""

    kind: Literal["action", "state_change", "information_received"]
    ref: ElementRef
    condition: Cube | None = None


class ClaimScope(Frozen):
    """Where a claim applies.

    `items` are the facts, variables, actors or verbs the claim speaks about,
    as the attribute defines them. `conditions` limit the claim to some
    contexts; None means always. An exhaustive scope says "only these items",
    otherwise it says "at least these".
    """

    items: SortedSet
    conditions: Cube | DecisionCondition | None = None
    exhaustive: bool = False


class AuthorityValue(Frozen):
    """Whether a belief update may establish the facts in scope."""

    kind: Literal["authority"]
    level: Literal["authoritative", "non_authoritative", "conditional"]
    # What the update does: measure the state, or carry someone's claim about it.
    observation: Literal["measures", "claims"]


class AccessValue(Frozen):
    kind: Literal["access"]
    actor: ActorId


class EffectValue(Frozen):
    """What a control flow changes.

    `dispatch_delay` runs from the decision to the issue of the action and
    `delay` from the issue to the effect. None means the delay is unknown.
    """

    kind: Literal["effect"]
    result: str
    dispatch_delay: Duration | None = None
    delay: Duration | None = None
    withdrawable: bool | None = None


class BindingValue(Frozen):
    kind: Literal["binding"]
    tool_operation: ToolId | Literal["none_bound"]


class FreshnessValue(Frozen):
    """How old information may be when the controller relies on it.

    `validity_point` is where the information must still hold. For
    `invalidating_events`, None means the sources do not say and an empty tuple
    means none exists. `event_window` states whether such an event can fall
    between the observation and the validity point, and `revalidation` what
    the controller or path does when one does.
    """

    kind: Literal["freshness"]
    max_observation_age: Duration | None
    update_guarantee: Literal["on_change", "polled", "periodic_copy", "none", "unknown"]
    update_interval: Duration | None
    invalidating_events: tuple[EventRef, ...] | None
    validity_point: Literal["decision", "issue", "effect"]
    allowable_age: Duration | None
    event_window: Literal["possible", "excluded", "unknown"] = "unknown"
    revalidation: Literal["recheck", "withdraw", "none", "unknown"] = "unknown"


class DecisionRuleValue(Frozen):
    kind: Literal["decision_rule"]
    outcome: Literal["issue", "withhold", "ask"]


class ImplementationValue(Frozen):
    kind: Literal["implementation"]
    implementation: Implementation


class ControlledByValue(Frozen):
    kind: Literal["controlled_by"]


class AbstractionValue(Frozen):
    kind: Literal["abstraction"]
    belief_value: str


class ConfidentialityValue(Frozen):
    kind: Literal["confidentiality"]
    level: Literal["may_read", "must_not_read"]


class DomainValue(Frozen):
    kind: Literal["domain"]


class UnknownValue(Frozen):
    """The sources do not settle the attribute."""

    kind: Literal["unknown"]
    note: str


class Examined(Frozen):
    """What a reply that could not assess an attribute says it looked at: the
    entities, the item (in the words of the reply), the sentences and the flows
    it named. It records the reply; it asserts no flow."""

    source: ElementRef | None = None
    item: str | None = None
    sink: ElementRef | None = None
    spans: tuple[SpanId, ...] = ()
    flows: tuple[InfoFlowId, ...] = ()


class NotAssessableValue(Frozen):
    """The attribute cannot be assessed without the named missing input.
    `examined` is left out of the serialised claim when the reply named nothing."""

    kind: Literal["not_assessable"]
    missing_input: str
    examined: Examined | None = Field(default=None, exclude_if=lambda v: v is None)


ClaimValue = Annotated[
    AuthorityValue
    | AccessValue
    | EffectValue
    | BindingValue
    | FreshnessValue
    | DecisionRuleValue
    | ImplementationValue
    | ControlledByValue
    | AbstractionValue
    | ConfidentialityValue
    | DomainValue
    | UnknownValue
    | NotAssessableValue,
    Field(discriminator="kind"),
]


def _blank(text: str | None) -> bool:
    return text is None or not text.strip()


class Claim(Record):
    """One statement about an attribute of an element.

    The status comes from the value: an unknown or not-assessable payload makes
    the claim unknown or not assessable. A claim never carries a conflicting
    status, because it conflicts only against other claims.
    """

    subject: ElementRef
    attribute: ClaimAttribute
    scope: ClaimScope
    polarity: Literal["asserts", "denies"]
    value: ClaimValue
    basis: Basis
    evidence: tuple[EvidenceRef, ...]
    rationale: str | None

    @property
    def status(self) -> Literal["known", "unknown", "not_assessable"]:
        if isinstance(self.value, UnknownValue):
            return "unknown"
        if isinstance(self.value, NotAssessableValue):
            return "not_assessable"
        return "known"

    @model_validator(mode="after")
    def _value_fits_attribute(self) -> Self:
        kind = self.value.kind
        if kind not in (self.attribute, "unknown", "not_assessable"):
            raise ValueError(
                f"claim {self.id}: value of kind {kind!r} does not fit "
                f"attribute {self.attribute!r}"
            )
        return self

    @model_validator(mode="after")
    def _evidence_unless_assumed(self) -> Self:
        if self.basis != "assumption" and not self.evidence:
            raise ValueError(f"claim {self.id}: basis {self.basis!r} needs evidence")
        return self

    @model_validator(mode="after")
    def _rationale_unless_sourced(self) -> Self:
        if self.basis != "source" and _blank(self.rationale):
            raise ValueError(f"claim {self.id}: basis {self.basis!r} needs a rationale")
        return self


Standing = Literal["active", "superseded", "withdrawn"]


class ClaimState(Frozen):
    """What the active claims on one (subject, attribute) pair add up to.

    `claims` holds the active claims, `history` the superseded and withdrawn
    ones, and `conflicts` the open conflicts on the pair.
    """

    subject: ElementRef
    attribute: ClaimAttribute
    status: Literal["known", "unknown", "not_assessable", "conflicting"]
    claims: tuple[ClaimId, ...]
    history: tuple[ClaimId, ...]
    conflicts: tuple[ConflictId, ...]


class ClaimConflict(Record):
    """Active claims on one pair that cannot all hold.

    `claims` lists each claim with the revision compared. `overlap` is where
    they clash, and `rule` how the clash was found: through a denial, after
    expanding an exhaustive claim, or because a single-valued attribute differs.
    """

    subject: ElementRef
    attribute: ClaimAttribute
    claims: tuple[tuple[ClaimId, int], ...]
    overlap: ClaimScope
    rule: Literal["polarity", "exhaustive", "single_valued"]

    @model_validator(mode="after")
    def _names_two_claims(self) -> Self:
        if len(self.claims) < 2:
            raise ValueError(
                f"conflict {self.id} needs at least two claims, got {len(self.claims)}"
            )
        return self


_REPLACING = ("replace", "narrow_scopes")


class ClaimResolution(Record):
    """How a person settled a conflict.

    `against` repeats the conflict's claims and revisions so a resolution made
    for older revisions is detectable. `keep` lists the claims that stay active
    and applies only to the outcome `keep`. The outcomes `replace` and
    `narrow_scopes` bring `new_claims`; `keep` and `withdraw` bring none.
    """

    conflict: ConflictId
    against: tuple[tuple[ClaimId, int], ...]
    outcome: Literal["keep", "replace", "narrow_scopes", "withdraw"]
    keep: tuple[ClaimId, ...]
    new_claims: tuple[Claim, ...]
    reason: str
    resolved_by: str

    @model_validator(mode="after")
    def _keep_list_only_for_keep(self) -> Self:
        if self.keep and self.outcome != "keep":
            raise ValueError(
                f"outcome {self.outcome!r} keeps no claims by id, so keep must be empty"
            )
        return self

    @model_validator(mode="after")
    def _new_claims_match_outcome(self) -> Self:
        replacing = self.outcome in _REPLACING
        if replacing and not self.new_claims:
            raise ValueError(f"outcome {self.outcome!r} needs new claims")
        if self.new_claims and not replacing:
            raise ValueError(f"outcome {self.outcome!r} takes no new claims")
        return self
