"""Fixtures shared by the logic tests."""

import pytest
from logic_helpers import (
    claim,
    effect_claim,
    freshness_claim,
    freshness_conflict,
    snap_with,
)

from asago_stpa.model.claims import Claim, ClaimConflict, ClaimScope, DomainValue
from asago_stpa.model.inputs import AnalysisInput
from asago_stpa.model.snapshot import Snapshot


@pytest.fixture
def only_a() -> Claim:
    """The domain of `X-1` contains only `a`."""
    return claim(
        "X-1",
        "domain",
        items={"a"},
        exhaustive=True,
        value=DomainValue(kind="domain"),
        claim_id="CL-1",
    )


@pytest.fixture
def has_b() -> Claim:
    """The domain of `X-1` includes `b`."""
    return claim(
        "X-1",
        "domain",
        items={"b"},
        value=DomainValue(kind="domain"),
        claim_id="CL-2",
    )


@pytest.fixture
def snap_three_latencies(payments_input: AnalysisInput) -> Snapshot:
    """`BU-1` freshness claims for a month, a day and an hour: each pair clashes."""
    return snap_with(
        payments_input,
        freshness_claim("CL-1", 1, "month"),
        freshness_claim("CL-2", 1, "day"),
        freshness_claim("CL-3", 1, "hour"),
    )


@pytest.fixture
def snap_three_conflicted(snap_three_latencies: Snapshot) -> Snapshot:
    """The three latencies, with their one conflict recorded."""
    conflict = freshness_conflict("CCF-1", "CL-1", "CL-2", "CL-3")
    return snap_three_latencies.model_copy(update={"claim_conflicts": (conflict,)})


@pytest.fixture
def conflicted(payments_input: AnalysisInput) -> Snapshot:
    """`BU-1` freshness is monthly in `CL-1` and nightly in `CL-2`: `CCF-1`."""
    return snap_with(
        payments_input,
        freshness_claim("CL-1", 1, "month"),
        freshness_claim("CL-2", 1, "day"),
        freshness_conflict("CCF-1", "CL-1", "CL-2"),
    )


@pytest.fixture
def nightly_claim() -> Claim:
    """`CL-3` agrees with the nightly `CL-2` and clashes with the monthly `CL-1`."""
    return freshness_claim("CL-3", 1, "day")


@pytest.fixture
def snap_two_attributes_conflicted(payments_input: AnalysisInput) -> Snapshot:
    """`CCF-1` on `BU-1` freshness and `CCF-2` on `CF-1` effect."""
    effect_conflict = ClaimConflict(
        id="CCF-2",
        subject="CF-1",
        attribute="effect",
        claims=(("CL-3", 0), ("CL-4", 0)),
        overlap=ClaimScope(items=frozenset({"CF-1"})),
        rule="single_valued",
    )
    return snap_with(
        payments_input,
        freshness_claim("CL-1", 1, "month"),
        freshness_claim("CL-2", 1, "day"),
        effect_claim("CL-3", "refund"),
        effect_claim("CL-4", "charge"),
        freshness_conflict("CCF-1", "CL-1", "CL-2"),
        effect_conflict,
    )


@pytest.fixture
def snap_domain_exhaustive_vs_inclusive(
    payments_input: AnalysisInput, only_a: Claim, has_b: Claim
) -> Snapshot:
    """`X-1` has the exhaustive domain `{a}` and the inclusive domain `{b}`."""
    return snap_with(payments_input, only_a, has_b)
