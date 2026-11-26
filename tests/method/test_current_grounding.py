"""Tests that the grounding findings about the causal factors of a seed that a
replacement makes history go stale, and that the check no longer reads them.

A factor belongs to a seed, a seed to an unsafe control action. A new table or a
new answer to a judging question makes the actions that rest on the replaced
judgements history, with their seeds, scenarios and factors. The grounding check
reads a factor and its locus, never the table or the judgements, so the change
that makes the factor history must name it. The tables, the judgements, the
seeds and the findings come from the engine (`answered`, `checked`); the
factors, which a model answer would make, are written by hand.
"""

import pytest
from answer_helpers import answered, region
from rerun_helpers import checked, due, mended, open_findings, statuses
from stale_helpers import PROVIDING, REVOKED, judged, settled_through

from asago_stpa.logic.checks import check_scenario_grounding
from asago_stpa.logic.current import current_ucas
from asago_stpa.method.identify_loss_scenarios import GROUNDING_KEY
from asago_stpa.method.registry import by_name
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.findings import Finding
from asago_stpa.model.scenarios import CausalFactor
from asago_stpa.model.snapshot import Snapshot, get, with_added

SELECT = "select_context_variables"
TABLE = "build_context_table"
DERIVE = "derive_ucas"
RENDER = "render_ucas_and_constraints"
SEEDING = "seed_scenarios"
GROUNDING = "check_scenario_grounding"
UNGROUNDED = "scenarios.ungrounded"
UNRELATED = "FND-90"
# The locus that no record of the payments snapshot holds.
MISSING = "E-9"


def _unrelated() -> Finding:
    """An open finding about a risk, which no factor or seed can change."""
    return Finding(
        id=UNRELATED,
        rule="risks.untraced",
        kind="coverage_gap",
        severity="warning",
        subjects=(),
        dependencies=QuestionDeps(collections=(("risk_dispositions", "digest"),)),
        status="open",
        message="risk R9 has no settled disposition",
    )


def _stray(factor_id: str, seed: str) -> CausalFactor:
    """A factor of the class 3 `seed` at a locus that no record holds."""
    return CausalFactor(
        id=factor_id,
        seed=seed,
        scenario_class=3,
        locus=MISSING,
        component=None,
        origin="agent_flaw",
        adversary=None,
        explanation="Judged for the test.",
        failure=True,
    )


def _beside(snap: Snapshot) -> Snapshot:
    """`snap` with a second action `CA-2`, its table `CT-9` and the hazardous
    judgement `RJ-9` of it."""
    action = get(snap, "CA-1").model_copy(update={"id": "CA-2", "label": "send"})
    table = get(snap, "CT-1").model_copy(update={"id": "CT-9", "action": "CA-2"})
    held = get(snap, "RJ-1").model_copy(
        update={"id": "RJ-9", "table": "CT-9", "action": "CA-2"}
    )
    return with_added(snap, action, table, held)


def _seeded(snap: Snapshot) -> Snapshot:
    """`snap` after the engine derived the unsafe control actions and seeded each."""
    for name in (DERIVE, RENDER, SEEDING):
        snap = checked(snap, name)
    return snap


def _reselected(snap: Snapshot) -> Snapshot:
    """The table `CT-2` of `CA-1`, built from a second selection, replaces `CT-1`."""
    chosen = answered(snap, SELECT, "CA-1", selected=["X-1", "X-2", "X-4"], new=[])
    return checked(chosen, TABLE)


# The seeds of the class 3 of each unsafe control action, and the factor on each:
# `UCA-1` and `UCA-2` rest on the table `CT-1` of `CA-1`, `UCA-3` on `CT-9` of `CA-2`.
FACTORS = (("FAC-1", "SD-3"), ("FAC-2", "SD-7"), ("FAC-3", "SD-11"))
HISTORY = ("FAC-1", "FAC-2")
STANDING = "FAC-3"


def _grounded(tabled: Snapshot) -> Snapshot:
    """Three unsafe control actions, a factor with an ungrounded locus on a seed of
    each, and the grounding check that reports all three."""
    snap = _seeded(_beside(tabled))
    held = with_added(snap, _unrelated(), *(_stray(f, s) for f, s in FACTORS))
    return checked(held, GROUNDING)


def _ids(snap: Snapshot, factor: str) -> list[str]:
    """The ids of the open grounding findings about the factor."""
    return [f.id for f in open_findings(snap, UNGROUNDED, (factor,))]


def _subjects(snap: Snapshot) -> list[tuple[str, ...]]:
    return [f.subjects for f in open_findings(snap, UNGROUNDED)]


def test_the_check_reports_a_factor_of_each_unsafe_control_action(
    pay_snapshot_judged,
):
    snap = _grounded(pay_snapshot_judged)
    assert {u.id for u in current_ucas(snap)} == {"UCA-1", "UCA-2", "UCA-3"}
    assert _subjects(snap) == [("FAC-1",), ("FAC-2",), ("FAC-3",)]
    assert due(snap, GROUNDING) == ()


def test_a_new_table_stales_the_grounding_findings_about_the_factors_it_retires(
    pay_snapshot_judged,
):
    snap = _grounded(pay_snapshot_judged)
    old = {f: _ids(snap, f) for f in (*HISTORY, STANDING)}
    assert all(len(ids) == 1 for ids in old.values())
    after = _reselected(snap)
    assert {u.id for u in current_ucas(after)} == {"UCA-3"}
    assert {statuses(after)[i] for f in HISTORY for i in old[f]} == {"stale"}
    assert _subjects(after) == [("FAC-3",)]


def test_a_new_table_leaves_the_grounding_finding_of_a_factor_that_stands_open(
    pay_snapshot_judged,
):
    snap = _grounded(pay_snapshot_judged)
    (kept,) = _ids(snap, STANDING)
    after = _reselected(snap)
    assert statuses(after)[kept] == "open"
    assert statuses(after)[UNRELATED] == "open"


def test_the_grounding_check_is_due_again_after_a_new_table(pay_snapshot_judged):
    after = _reselected(_grounded(pay_snapshot_judged))
    assert due(after, GROUNDING) == (GROUNDING_KEY,)


def test_the_next_run_reports_no_factor_in_history_and_the_one_that_stands_once(
    pay_snapshot_judged,
):
    snap = _grounded(pay_snapshot_judged)
    (kept,) = _ids(snap, STANDING)
    again = checked(_reselected(snap), GROUNDING)
    assert _subjects(again) == [("FAC-3",)]
    assert _ids(again, STANDING) == [kept]
    assert statuses(again)[UNRELATED] == "open"
    assert due(again, GROUNDING) == ()
    assert {f.id for f in again.causal_factors} >= {f for f, _ in FACTORS}


def test_the_check_ignores_the_factors_of_the_seeds_a_new_table_retired(
    pay_snapshot_judged,
):
    snap = _grounded(pay_snapshot_judged)
    assert [f.subjects for f in check_scenario_grounding(snap)] == [
        ("FAC-1",),
        ("FAC-2",),
        ("FAC-3",),
    ]
    after = _reselected(snap)
    assert [f.subjects for f in check_scenario_grounding(after)] == [("FAC-3",)]


def test_the_subject_of_the_check_reads_the_factors_that_stand_and_no_others(
    pay_snapshot_judged,
):
    snap = _grounded(pay_snapshot_judged)

    def read(held: Snapshot) -> set[str]:
        (subject,) = by_name(GROUNDING).enumerate(held)
        return {record for record, _ in subject.deps.records}

    assert {"FAC-1", "FAC-2", "FAC-3"} <= read(snap)
    after = read(_reselected(snap))
    assert "FAC-3" in after
    assert {"FAC-1", "FAC-2"}.isdisjoint(after)


# A new answer to a judging question.


def _answered_twice(tabled: Snapshot) -> Snapshot:
    """`UCA-1`, from the answer to the providing question, and `UCA-2`, from the
    answer to the not-providing question, each with a factor on its class 3 seed,
    and the grounding check that reports both."""
    both = {
        **region("hazardous", ["revoked"], ("V-5",)),
        "context": [
            {"var": "X-1", "values": ["revoked"]},
            {"var": "X-2", "values": ["listed"]},
        ],
    }
    snap = answered(judged(tabled), "judge_not_providing", "CA-1", regions=[both])
    snap = settled_through(snap, SEEDING)
    held = with_added(
        snap, _unrelated(), _stray("FAC-1", "SD-3"), _stray("FAC-2", "SD-7")
    )
    return checked(held, GROUNDING)


def test_a_new_answer_stales_the_grounding_findings_about_the_factors_it_retires(
    pay_snapshot_tabled,
):
    snap = _answered_twice(pay_snapshot_tabled)
    assert {u.id for u in current_ucas(snap)} == {"UCA-1", "UCA-2", "UCA-3"}
    assert _subjects(snap) == [("FAC-1",), ("FAC-2",)]
    (replaced,) = _ids(snap, "FAC-1")
    (kept,) = _ids(snap, "FAC-2")
    after = answered(snap, PROVIDING, "CA-1", regions=[REVOKED])
    assert [u.id for u in current_ucas(after)] == ["UCA-2"]
    assert statuses(after)[replaced] == "stale"
    assert statuses(after)[kept] == "open"
    assert statuses(after)[UNRELATED] == "open"
    assert due(after, GROUNDING) == (GROUNDING_KEY,)


def test_the_run_after_a_new_answer_reports_the_factor_that_stands_once(
    pay_snapshot_tabled,
):
    snap = _answered_twice(pay_snapshot_tabled)
    (kept,) = _ids(snap, "FAC-2")
    again = checked(answered(snap, PROVIDING, "CA-1", regions=[REVOKED]), GROUNDING)
    assert _subjects(again) == [("FAC-2",)]
    assert _ids(again, "FAC-2") == [kept]
    assert statuses(again)[UNRELATED] == "open"
    assert due(again, GROUNDING) == ()


@pytest.mark.parametrize("factor", HISTORY)
def test_the_next_run_after_a_new_table_mends_the_findings_of_a_factor_in_history(
    pay_snapshot_judged, factor
):
    snap = _grounded(pay_snapshot_judged)
    (kept,) = _ids(snap, STANDING)
    mended(
        snap,
        GROUNDING,
        _reselected,
        rule=UNGROUNDED,
        subjects=(factor,),
        keys=(GROUNDING_KEY,),
        apart=(UNRELATED, kept),
    )
