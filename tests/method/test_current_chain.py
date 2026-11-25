"""Tests that the findings about the unsafe control actions of a replaced table go
stale.

A chain rule reads an unsafe control action and the beliefs, updates and control
flows around it, never the table or the judgements it rests on. A new table, or a
new answer that replaces the judgements, makes the unsafe control action history,
so the change that does it must name the unsafe control action too: the findings
about it go stale, and the next run reports the unsafe control actions that
stand. The tables, the judgements and the findings come from the engine
(`answered`, `checked`), never from records written by hand.
"""

import asyncio

import pytest
from answer_helpers import answered, region
from ledger import ledger_helpers as h
from rerun_helpers import checked, statuses
from stale_helpers import (
    HISTORY,
    PROVIDING,
    REVOKED,
    Recording,
    judged,
    rejudging,
    upstream_answered,
)

from asago_stpa.core import apply
from asago_stpa.delta import CandidateDelta
from asago_stpa.logic.current import current_ucas
from asago_stpa.method.registry import by_name
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.runner import resume

SELECT = "select_context_variables"
TABLE = "build_context_table"
RENDER = "render_ucas_and_constraints"
KNOWLEDGE = "check_context_knowledge"
CHAIN_CHECKS = (
    "derive_ucas",
    "check_unassessed_cells",
    "check_control_conflicts",
    RENDER,
    KNOWLEDGE,
)
UNRELATED = "FND-90"


def _chained(snap: Snapshot) -> Snapshot:
    """`snap` after the checks that give the unsafe control actions and report
    what the chain around each leaves undocumented."""
    for name in CHAIN_CHECKS:
        snap = checked(snap, name)
    return snap


def _unrelated() -> Finding:
    """An open finding about a risk, which no table or answer can change."""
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


def _chain(snap: Snapshot, status: str = "open") -> tuple[Finding, ...]:
    """The findings of the chain rules that hold `status`."""
    return tuple(
        f for f in snap.findings if f.rule.startswith("context.") and f.status == status
    )


def _history(snap: Snapshot) -> frozenset[str]:
    """The ids of the unsafe control actions that no longer stand."""
    standing = {u.id for u in current_ucas(snap)}
    return frozenset(u.id for u in snap.ucas if u.id not in standing)


def _about(snap: Snapshot, ucas: frozenset[str]) -> tuple[str, ...]:
    """The ids of the open findings that name one of `ucas` or read it."""
    return tuple(
        f.id
        for f in snap.findings
        if f.status == "open"
        and ucas & ({*f.subjects} | {record for record, _ in f.dependencies.records})
    )


def _reselected(snap: Snapshot) -> Snapshot:
    """`snap` after the engine applied a second selection of `CA-1`, with the
    variables of the first."""
    return answered(snap, SELECT, "CA-1", selected=["X-1", "X-2", "X-4"], new=[])


def _by_selecting(snap: Snapshot) -> Snapshot:
    """The table built from a new selection."""
    return checked(_reselected(snap), TABLE)


def _by_a_domain_claim(snap: Snapshot) -> Snapshot:
    """The table built after a claim that agrees with the domain of `X-1`."""
    claim = get(snap, "CL-1").model_copy(update={"id": "n1"})
    held = apply(snap, CandidateDelta(base_rev=snap.rev, claims=(claim,)))
    return checked(held, TABLE)


def _by_both(snap: Snapshot) -> Snapshot:
    """A new selection and its table, then a claim and the table after it."""
    return _by_a_domain_claim(_by_selecting(snap))


REPLACING = {
    "a new selection": (_by_selecting, ["CT-1", "CT-2"]),
    "a domain claim": (_by_a_domain_claim, ["CT-1", "CT-2"]),
    "a selection and then a claim": (_by_both, ["CT-1", "CT-2", "CT-3"]),
}


# A new table.


@pytest.mark.parametrize("how", REPLACING)
def test_a_new_table_stales_the_findings_about_the_ucas_of_the_table_before(
    pay_snapshot_judged, how
):
    build, tables = REPLACING[how]
    snap = _chained(with_added(pay_snapshot_judged, _unrelated()))
    held = {f.id for f in _chain(snap)}
    assert held
    assert _history(snap) == frozenset()
    after = build(snap)
    assert [t.id for t in after.context_tables] == tables
    assert _history(after) == {"UCA-1", "UCA-2"}
    assert {statuses(after)[i] for i in held} == {"stale"}
    assert _about(after, _history(after) | {"CT-1"}) == ()
    assert _chain(after) == ()
    assert [s.key for s in by_name(RENDER).enumerate(after)] == []


@pytest.mark.parametrize("how", REPLACING)
def test_a_new_table_leaves_a_finding_that_reads_no_unsafe_control_action_open(
    pay_snapshot_judged, how
):
    snap = _chained(with_added(pay_snapshot_judged, _unrelated()))
    assert statuses(REPLACING[how][0](snap))[UNRELATED] == "open"


def test_a_new_selection_leaves_the_findings_of_the_ucas_that_stand_open(
    pay_snapshot_judged,
):
    snap = _chained(pay_snapshot_judged)
    held = _chain(snap)
    assert held
    after = _reselected(snap)
    assert _history(after) == frozenset()
    assert _chain(after) == held


def _beside(snap: Snapshot) -> Snapshot:
    """`snap` with a second action `CA-2`, its table `CT-9` and the hazardous
    judgement `RJ-9` of it."""
    action = get(snap, "CA-1").model_copy(update={"id": "CA-2", "label": "send"})
    table = get(snap, "CT-1").model_copy(update={"id": "CT-9", "action": "CA-2"})
    held = get(snap, "RJ-1").model_copy(
        update={"id": "RJ-9", "table": "CT-9", "action": "CA-2"}
    )
    return with_added(snap, action, table, held)


def test_a_new_table_of_one_action_leaves_the_findings_of_another_open(
    pay_snapshot_judged,
):
    snap = _chained(_beside(pay_snapshot_judged))
    (other,) = (u.id for u in snap.ucas if u.action == "CA-2")
    kept = {f.id for f in _chain(snap) if other in f.subjects}
    assert kept
    after = _by_selecting(snap)
    assert _history(after) == {"UCA-1", "UCA-2"}
    assert {statuses(after)[i] for i in kept} == {"open"}
    assert {f.id for f in _chain(after)} == kept


# A new answer to a judging question.


def test_a_new_answer_stales_the_findings_about_the_uca_it_replaces(
    pay_snapshot_tabled,
):
    snap = _chained(judged(pay_snapshot_tabled))
    held = {f.id for f in _chain(snap)}
    assert held
    assert {u.id for u in current_ucas(snap)} == {"UCA-1"}
    after = answered(snap, PROVIDING, "CA-1", regions=[REVOKED])
    assert _history(after) == {"UCA-1"}
    assert {statuses(after)[i] for i in held} == {"stale"}
    assert _about(after, _history(after)) == ()


def test_the_next_run_reports_the_uca_that_stands_and_not_the_one_replaced(
    pay_snapshot_tabled,
):
    snap = _chained(judged(pay_snapshot_tabled))
    old = {f.id for f in _chain(snap)}
    after = _chained(answered(snap, PROVIDING, "CA-1", regions=[REVOKED]))
    assert {u.id for u in current_ucas(after)} == {"UCA-2"}
    fresh = _chain(after)
    assert fresh
    assert {f.id for f in fresh}.isdisjoint(old)
    assert {f.subjects[0] for f in fresh} == {"UCA-2"}
    assert _about(after, _history(after)) == ()


def test_an_answer_to_another_question_leaves_the_findings_of_the_uca_open(
    pay_snapshot_tabled,
):
    snap = _chained(judged(pay_snapshot_tabled))
    held = _chain(snap)
    assert held
    after = answered(
        snap, "judge_not_providing", "CA-1", regions=[region("excluded", ["revoked"])]
    )
    assert _history(after) == frozenset()
    assert _chain(after) == held


# Everything at once.


def test_after_a_new_table_is_judged_only_the_ucas_that_stand_have_open_findings(
    pay_snapshot_tabled,
):
    snap = _chained(judged(pay_snapshot_tabled))
    replaced = _by_selecting(snap)
    assert _chain(replaced) == ()
    judged_again = _chained(answered(replaced, PROVIDING, "CA-1", regions=[REVOKED]))
    standing = {u.id for u in current_ucas(judged_again)}
    assert standing == {"UCA-2"}
    assert {f.subjects[0] for f in _chain(judged_again)} == standing
    assert _about(judged_again, _history(judged_again)) == ()


def test_two_tables_judged_in_turn_leave_findings_about_the_second_only(
    pay_snapshot_judged,
):
    """The table `CT-2` is judged both ways, which gives `UCA-3` and `UCA-4`. The
    findings about `UCA-1` and `UCA-2`, which `CT-1` gave, are stale for good."""
    snap = _chained(pay_snapshot_judged)
    old = {f.id for f in _chain(snap)}
    assert {f.subjects[0] for f in _chain(snap)} == {"UCA-1", "UCA-2"}
    snap = answered(_by_selecting(snap), PROVIDING, "CA-1", regions=[REVOKED])
    both = {
        **region("hazardous", ["revoked"], ("V-5",)),
        "context": [
            {"var": "X-1", "values": ["revoked"]},
            {"var": "X-2", "values": ["listed"]},
        ],
    }
    snap = answered(snap, "judge_not_providing", "CA-1", regions=[both])
    final = _chained(snap)
    assert {u.id for u in current_ucas(final)} == {"UCA-3", "UCA-4"}
    assert {statuses(final)[i] for i in old} == {"stale"}
    fresh = _chain(final)
    assert {f.subjects[0] for f in fresh} == {"UCA-3", "UCA-4"}
    assert _about(final, _history(final)) == ()


def test_a_run_after_a_new_table_leaves_no_open_finding_about_a_replaced_uca(
    pay_snapshot_tabled,
):
    snap = _chained(judged(pay_snapshot_tabled))
    replaced = upstream_answered(_by_selecting(snap))
    acquirer = Recording(rejudging(replaced))
    budget = Budgets(max_requests=40)
    final = asyncio.run(resume(replaced, acquirer, budget)).snapshot
    assert not final.budget_exhausted
    assert _history(final) == {"UCA-1"}
    assert [u.id for u in current_ucas(final)] == ["UCA-2"]
    assert _about(final, _history(final)) == ()
    assert {f.subjects[0] for f in _chain(final)} == {"UCA-2"}
    assert HISTORY not in acquirer.asked


# The questions about the seeds of an unsafe control action that becomes history.

# The actions that ask about an unsafe control action, its seeds or its scenarios.
ABOUT_A_UCA = (
    "assess_context_knowledge",
    "explain_controller_decision",
    "consider_attacked_algorithm",
    "assemble_scenarios",
)


def test_a_new_table_leaves_the_questions_about_the_ucas_before_as_answered(
    pay_snapshot_seeded,
):
    """A finding about a replaced unsafe control action goes stale. A question about
    it does not: its seeds stay as history, and asking about them again would spend
    requests on records no view shows."""
    held = tuple(
        row
        for name in ABOUT_A_UCA
        for row in h.rows(pay_snapshot_seeded, name, "answered")
    )
    assert {q.key.action for q in held} == set(ABOUT_A_UCA)
    snap = h.with_rows(pay_snapshot_seeded, *held)
    after = _by_selecting(snap)
    assert _history(after) == {"UCA-1", "UCA-2"}
    asked = [q for q in after.questions if q.key.action in ABOUT_A_UCA]
    assert {q.key for q in asked} == {q.key for q in held}
    assert {q.status for q in asked} == {"answered"}
