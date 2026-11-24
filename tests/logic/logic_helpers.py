"""Builders for claims and their values, shared by the logic tests."""

from collections.abc import Iterable

from asago_stpa.ids import next_ids
from asago_stpa.model.base import Cube, Duration, EvidenceRef, Record
from asago_stpa.model.claims import (
    AuthorityValue,
    Claim,
    ClaimConflict,
    ClaimResolution,
    ClaimScope,
    ClaimValue,
    DecisionRuleValue,
    EffectValue,
    FreshnessValue,
    ImplementationValue,
)
from asago_stpa.model.inputs import AnalysisInput
from asago_stpa.model.snapshot import Snapshot, get, with_added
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


def freshness_claim(
    claim_id: str, amount: int, unit: str, subject: str = "BU-1", **fields
) -> Claim:
    """A freshness claim whose only specified field is its update interval.

    Two such claims on one subject clash unless their intervals can be equal.
    """
    return claim(
        subject,
        "freshness",
        items={subject},
        value=fv(update_interval=dur(amount, unit)),
        claim_id=claim_id,
        **fields,
    )


def effect_claim(claim_id: str, result: str, subject: str = "CF-1") -> Claim:
    """An effect claim; two of them with different results clash."""
    return claim(
        subject, "effect", items={subject}, value=effect(result), claim_id=claim_id
    )


def snap_with(base: AnalysisInput, *records: Record) -> Snapshot:
    """An empty snapshot over `base` that holds `records`."""
    return with_added(Snapshot(input=base), *records)


def resolution(
    snap: Snapshot,
    outcome: str,
    *,
    keep: Iterable[str] = (),
    conflict: str = "CCF-1",
    new_claims: Iterable[Claim] = (),
    against_revs: Iterable[int] | None = None,
    resolution_id: str | None = None,
) -> ClaimResolution:
    """A resolution of `conflict` by `maria`, made against its current claims.

    `against_revs` replaces the revision of each claim, in order, to build a
    resolution made for an older state.
    """
    against = get(snap, conflict).claims
    if against_revs is not None:
        against = tuple(
            (claim_id, rev)
            for (claim_id, _), rev in zip(against, against_revs, strict=True)
        )
    if resolution_id is None:
        held = (item.id for item in snap.claim_resolutions)
        resolution_id = next_ids(held, "RES", 1)[0]
    return ClaimResolution(
        id=resolution_id,
        conflict=conflict,
        against=against,
        outcome=outcome,
        keep=tuple(keep),
        new_claims=tuple(new_claims),
        reason="the owner confirmed it",
        resolved_by="maria",
    )


def freshness_conflict(conflict_id: str, *claim_ids: str) -> ClaimConflict:
    """An open conflict on `BU-1` freshness over claims at revision 0."""
    return ClaimConflict(
        id=conflict_id,
        subject="BU-1",
        attribute="freshness",
        claims=tuple((claim_id, 0) for claim_id in claim_ids),
        overlap=ClaimScope(items=frozenset({"BU-1"})),
        rule="single_valued",
    )
