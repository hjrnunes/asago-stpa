"""Fixtures shared by the logic tests."""

import pytest
from contract.builders import payments_complete
from logic_helpers import (
    answer_record,
    auth,
    claim,
    deps_v,
    derive,
    derived_from_answer,
    effect_claim,
    freshness_claim,
    freshness_conflict,
    key,
    question_changed,
    question_row,
    ref,
    revised,
    snap_with,
    with_questions,
)

from asago_stpa.model.claims import Claim, ClaimConflict, ClaimScope, DomainValue
from asago_stpa.model.inputs import AnalysisInput
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.purpose import SystemConstraint
from asago_stpa.model.snapshot import Snapshot, with_added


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


# Snapshots for availability and eligibility.


def authority_claim(claim_id: str, level: str, answer_id: str) -> Claim:
    """An authority claim on `BU-1` that cites the answer it came from."""
    plain = claim(
        "BU-1", "authority", items={"BU-1"}, value=auth(level), claim_id=claim_id
    )
    return derived_from_answer(plain, answer_id)


@pytest.fixture
def complete_snapshot() -> Snapshot:
    """The snapshot of the complete payments fixture: nothing is unavailable."""
    return payments_complete().snapshot


@pytest.fixture
def snap_answered_twice(payments_input: AnalysisInput) -> Snapshot:
    """`ANS-1` made `CL-1`; the question was answered again as `ANS-2`, `CL-2`.

    Both answers stay in the snapshot. The ledger entry names `ANS-2` and holds
    the dependencies `ANS-2` was bound against; `ANS-1` was bound against older
    ones.
    """
    asked = key()
    snap = snap_with(
        payments_input,
        answer_record("ANS-1", asked, deps_v(1)),
        answer_record("ANS-2", asked, deps_v(2)),
        authority_claim("CL-1", "authoritative", "ANS-1"),
        authority_claim("CL-2", "non_authoritative", "ANS-2"),
    )
    return with_questions(snap, question_row(asked, deps_v(2), answer="ANS-2"))


@pytest.fixture
def snap_old_rev_dependent(complete_snapshot: Snapshot) -> Snapshot:
    """`SC-1a` was derived from `V-1` at revision 0; `V-1` is now at revision 1."""
    snap = revised(complete_snapshot, "V-1")
    return with_added(
        snap,
        SystemConstraint(
            id="SC-1a",
            vulnerabilities=("V-1",),
            form="prevent",
            statement="The assistant asks the owner before it pays.",
            derived_from=(ref("record", "V-1", 0),),
        ),
    )


@pytest.fixture
def snap_factor_in_conflict_without_provenance(complete_snapshot: Snapshot) -> Snapshot:
    """`FAC-4` sits on `IF-1`, whose freshness claims clash in the open `CCF-1`.

    No record carries provenance, so only the references link `LS-3` to the
    conflict.
    """
    return with_added(
        complete_snapshot,
        freshness_claim("CL-1", 1, "month", subject="IF-1"),
        freshness_claim("CL-2", 1, "day", subject="IF-1"),
        freshness_conflict("CCF-1", "CL-1", "CL-2", subject="IF-1"),
    )


@pytest.fixture
def snap_open_and_not_applicable(complete_snapshot: Snapshot) -> Snapshot:
    """`LS-1` is refined, `LS-2` open and `LS-3` not applicable.

    `REQ-2` covers `LS-2`, and `REQ-1` covers `LS-1` and `LS-2`.
    """
    snap = revised(complete_snapshot, "LS-2", status="open")
    snap = revised(snap, "LS-3", status="not_applicable")
    return revised(snap, "REQ-2", loss_scenarios=("LS-2",))


@pytest.fixture
def snap_obs_from_stale_answer(complete_snapshot: Snapshot) -> Snapshot:
    """`OBS-1` was derived from `ANS-1`, whose question is stale again."""
    asked = QuestionKey(
        action="assess_requirement_observability",
        subject="REQ-1",
        scope="requirements",
    )
    held = next(row for row in complete_snapshot.questions if row.key == asked)
    snap = with_added(complete_snapshot, answer_record("ANS-1", asked, held.deps))
    snap = derive(snap, "OBS-1", ref("answer", "ANS-1"))
    return question_changed(snap, asked, status="stale", answer="ANS-1")
