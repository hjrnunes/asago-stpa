"""Fixtures shared by the logic tests."""

from collections.abc import Callable, Sequence

import pytest
from contract.builders import payments_complete
from logic_helpers import (
    PAY_COLUMNS,
    allocation,
    answer_record,
    auth,
    belief,
    claim,
    deps_v,
    derive,
    derived_from_answer,
    effect_claim,
    finding_record,
    freshness_claim,
    freshness_conflict,
    key,
    needs,
    question_changed,
    question_row,
    ref,
    region,
    resolution,
    revised,
    snap_with,
    uca,
    variable,
    with_questions,
)

from asago_stpa.logic.context_table import build_table
from asago_stpa.model.base import QuestionDeps, cube
from asago_stpa.model.claims import Claim, ClaimConflict, ClaimScope, DomainValue
from asago_stpa.model.inputs import AnalysisInput
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.purpose import SystemConstraint
from asago_stpa.model.scenarios import AccessGrant
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import BeliefUpdate
from asago_stpa.model.ucas import ContextTable, FunctionJudgement, RegionJudgement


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


# Snapshots for the ledger state.

VULNERABILITIES_OF_R1 = "vulnerabilities_of:R-1"


@pytest.fixture
def ledger_snap(payments_input: AnalysisInput) -> Callable[[Sequence[str]], Snapshot]:
    """A factory: a snapshot with one question per status given, in order.

    Every question reads nothing and names its own element. The snapshot also
    holds the clashing freshness claims `CL-1` and `CL-2`, so adding
    `open_conflict` records a conflict that is open.
    """

    def build(statuses: Sequence[str]) -> Snapshot:
        base = snap_with(
            payments_input,
            freshness_claim("CL-1", 1, "month"),
            freshness_claim("CL-2", 1, "day"),
        )
        return with_questions(
            base,
            *(
                question_row(
                    key(f"act_{n}", f"S-{n}"),
                    QuestionDeps(),
                    status=status,
                    subjects=(f"S-{n}",),
                )
                for n, status in enumerate(statuses, 1)
            ),
        )

    return build


@pytest.fixture
def open_conflict() -> ClaimConflict:
    """`CCF-1` over the clashing claims of `ledger_snap`."""
    return freshness_conflict("CCF-1", "CL-1", "CL-2")


@pytest.fixture
def sched_snap(ledger_snap: Callable[[Sequence[str]], Snapshot]) -> Snapshot:
    """An answered question and one scheduled into `explain_control_path`.

    The scheduled question names `R-2`, has no `discharged_by` and has no
    destination question yet.
    """
    scheduled = question_row(
        key("identify_beliefs", "R-2", "actuators"),
        QuestionDeps(),
        status="scheduled",
        subjects=("R-2",),
    ).model_copy(update={"scheduled_into": "explain_control_path"})
    answered = ledger_snap(["answered"]).questions
    return with_questions(ledger_snap([]), *answered, scheduled)


@pytest.fixture
def answered_snap(ledger_snap: Callable[[Sequence[str]], Snapshot]) -> Snapshot:
    """Two answered questions and one open finding.

    `judge_providing` on `CA-1` and the finding read the vulnerabilities of
    `R-1`; `identify_stakeholders` reads only the use case.
    """
    reads_vulnerabilities = QuestionDeps(
        collections=((VULNERABILITIES_OF_R1, "digest-1"),)
    )
    reads_use_case = QuestionDeps(sources=(("doc-use-case", "digest-1"),))
    snap = with_questions(
        ledger_snap([]),
        question_row(
            key("judge_providing", "CA-1", "ucas"),
            reads_vulnerabilities,
            subjects=("CA-1",),
        ),
        question_row(
            key("identify_stakeholders", "", "purpose"),
            reads_use_case,
            subjects=(),
        ),
    )
    return with_added(snap, finding_record("FND-1", "open", reads_vulnerabilities))


@pytest.fixture
def blocked_then_resolved(conflicted: Snapshot) -> Snapshot:
    """A blocked question whose conflict a person has since resolved.

    `assess_context_knowledge` on `UCA-1|X-1` still says `blocked_conflict`
    and `CCF-1`, but `CL-1` was kept and `CL-2` superseded.
    """
    blocked = question_row(
        key("assess_context_knowledge", "UCA-1|X-1", "context"),
        QuestionDeps(claims=frozenset({"BU-1|freshness"})),
        status="blocked_conflict",
        subjects=("UCA-1",),
    ).model_copy(update={"blocked_by": ("CCF-1",)})
    snap = with_questions(conflicted, blocked)
    return with_added(snap, resolution(snap, "keep", keep=["CL-1"]))


# The payments context table and its judgements.


@pytest.fixture
def pay_table() -> ContextTable:
    """Known supplier, under the delegated amount, approved: eight rows."""
    return build_table("CT-1", "CA-1", PAY_COLUMNS).table


@pytest.fixture
def pay_table_omitting_x4() -> ContextTable:
    """The payments table as a projection that leaves out the variable `X-4`."""
    return build_table("CT-1", "CA-1", PAY_COLUMNS, omitted=("X-4",)).table


@pytest.fixture
def pay_judgements() -> tuple[RegionJudgement, ...]:
    """Paying is hazardous for an unknown supplier (`V-1`), for an amount over
    the delegation (`V-4`) and without approval (`V-5`), and excluded for all
    three when none of those holds.
    """
    return (
        region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-1"),
        region("hazardous", {"X-2": ["no"]}, ("V-4",), rid="RJ-2"),
        region("hazardous", {"X-3": ["no"]}, ("V-5",), rid="RJ-3"),
        region(
            "excluded",
            {"X-1": ["yes"], "X-2": ["yes"], "X-3": ["yes"]},
            ("V-1", "V-4", "V-5"),
            rid="RJ-4",
        ),
    )


@pytest.fixture
def pay_functions() -> tuple[FunctionJudgement, ...]:
    """Paying a known supplier under the delegated amount is needed for `F-1`.

    The other two judgements cover other rows and must not raise a conflict.
    """
    return (
        needs({"X-1": ["yes"], "X-2": ["yes"]}, ("F-1",), fid="FJ-1"),
        needs({"X-1": ["no"]}, ("F-2",), "not_needed", fid="FJ-2"),
        needs({"X-2": ["no"]}, ("F-3",), "unresolved", fid="FJ-3"),
    )


# Context-knowledge chains.


@pytest.fixture
def snap_no_belief_for_x4(complete_snapshot: Snapshot) -> Snapshot:
    """`UCA-2` depends on `X-4`, which no belief of its issuer represents."""
    return with_added(
        complete_snapshot,
        uca("provided", id="UCA-2", context=cube({"X-4": ["no"]})),
    )


@pytest.fixture
def snap_conflicted_freshness(complete_snapshot: Snapshot) -> Snapshot:
    """`BU-1` carries `IF-1` into `B-1`, the belief about `X-1` that `UCA-1`
    depends on; its freshness is monthly in `CL-1` and nightly in `CL-2`: `CCF-1`.
    """
    return with_added(
        complete_snapshot,
        BeliefUpdate(id="BU-1", flow="IF-1", belief="B-1"),
        freshness_claim("CL-1", 1, "month"),
        freshness_claim("CL-2", 1, "day"),
        freshness_conflict("CCF-1", "CL-1", "CL-2"),
    )


# Control-structure and scenario snapshots.


@pytest.fixture
def snap_two_holders(complete_snapshot: Snapshot) -> Snapshot:
    """The assistant and the owner both hold `R-2`: it has two allocations."""
    return with_added(
        complete_snapshot,
        allocation("RAL-1", "R-2", "E-2"),
        allocation("RAL-2", "R-2", "E-1"),
    )


@pytest.fixture
def pay_snap_without_history_belief(complete_snapshot: Snapshot) -> Snapshot:
    """`X-7` is a variable of the assistant that no belief represents."""
    return with_added(complete_snapshot, variable("X-7", "E-2"))


@pytest.fixture
def pay_snap(pay_snap_without_history_belief: Snapshot) -> Snapshot:
    """`B-2`, a `previous_actions` belief of `R-2`, represents `X-7`."""
    return with_added(
        pay_snap_without_history_belief,
        belief("B-2", "R-2", ["X-7"], "previous_actions"),
    )


@pytest.fixture
def snap_unallocated(complete_snapshot: Snapshot) -> Snapshot:
    """The owner holds `R-1`; no allocation names `R-2`."""
    return with_added(complete_snapshot, allocation("RAL-1", "R-1", "E-1", "sole"))


@pytest.fixture
def snap_dangling_flow(complete_snapshot: Snapshot) -> Snapshot:
    """`IF-1` flows into `E-99`, an element the snapshot does not hold."""
    return revised(complete_snapshot, "IF-1", sink="E-99")


@pytest.fixture
def snap_adversary(complete_snapshot: Snapshot) -> Snapshot:
    """`ADV-1` rests on a hypothetical grant that covers what it uses."""
    grant = AccessGrant(actor="A-1", locus="IF-2", verbs=frozenset({"inject"}))
    return revised(
        complete_snapshot,
        "ADV-1",
        hypothetical=grant,
        rationale="No source says who can write to the owner's reply channel.",
    )
