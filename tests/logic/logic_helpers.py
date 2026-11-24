"""Builders for claims and their values, shared by the logic tests."""

from collections.abc import Iterable

from asago_stpa.model.base import Cube, Duration, EvidenceRef
from asago_stpa.model.claims import (
    AuthorityValue,
    Claim,
    ClaimScope,
    ClaimValue,
    DecisionRuleValue,
    EffectValue,
    FreshnessValue,
    ImplementationValue,
)
from asago_stpa.model.structure import (
    BeliefCondition,
    DecisionCondition,
    InputCondition,
)


def claim(
    subject: str,
    attribute: str,
    *,
    items: Iterable[str],
    value: ClaimValue,
    polarity: str = "asserts",
    conditions: Cube | DecisionCondition | None = None,
    exhaustive: bool = False,
    basis: str = "source",
    rationale: str | None = None,
    claim_id: str = "CL-1",
) -> Claim:
    """A valid claim that cites one span.

    A basis other than `source` needs a rationale.
    """
    return Claim(
        id=claim_id,
        subject=subject,
        attribute=attribute,
        scope=ClaimScope(
            items=frozenset(items), conditions=conditions, exhaustive=exhaustive
        ),
        polarity=polarity,
        value=value,
        basis=basis,
        evidence=(EvidenceRef(kind="span", ref="SP-1"),),
        rationale=rationale,
    )


def auth(level: str, observation: str = "measures") -> AuthorityValue:
    return AuthorityValue(kind="authority", level=level, observation=observation)


def rule(outcome: str) -> DecisionRuleValue:
    return DecisionRuleValue(kind="decision_rule", outcome=outcome)


def effect(result: str, **fields) -> EffectValue:
    return EffectValue(kind="effect", result=result, **fields)


def impl(implementation: str) -> ImplementationValue:
    return ImplementationValue(kind="implementation", implementation=implementation)


def dur(amount: int, unit: str) -> Duration:
    return Duration(amount=amount, unit=unit)


def fv(**fields) -> FreshnessValue:
    """A freshness value that specifies nothing but its validity point."""
    base = {
        "max_observation_age": None,
        "update_guarantee": "unknown",
        "update_interval": None,
        "invalidating_events": None,
        "validity_point": "effect",
        "allowable_age": None,
        "event_window": "unknown",
        "revalidation": "unknown",
    }
    return FreshnessValue(kind="freshness", **(base | fields))


def dcond(
    beliefs: dict[str, Iterable[str]] | None = None,
    inputs: Iterable[tuple[str, str]] = (),
) -> DecisionCondition:
    """A decision condition from belief values and (flow, state) pairs."""
    return DecisionCondition(
        beliefs=tuple(
            BeliefCondition(belief=belief, values=frozenset(values))
            for belief, values in sorted((beliefs or {}).items())
        ),
        inputs=tuple(
            InputCondition(flow=flow, state=state, label=None) for flow, state in inputs
        ),
    )
