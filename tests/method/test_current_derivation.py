"""Tests that only the unsafe control actions of the newest derivation of an action
stand.

A derivation that runs again over the same judgements makes the unsafe control
actions of the run before once more, with new ids, because the derivation reads
more than the judgements (the vulnerabilities, the table). The older copies stay
in the snapshot as history: the change that the new run makes must name them, so the
findings about them go stale, and nothing that reads the unsafe control actions that
stand sees two of one. An unsafe control action that an answer made from a seed of
one in history is history too. The tables, the judgements, the runs and the findings
come from the engine (`checked`, `answered`); the fixtures hold the answer that made
the unsafe control action of a second action.
"""

from collections import Counter

from answer_helpers import answered
from ledger import ledger_helpers as h
from rerun_helpers import checked, standing, statuses
from stale_helpers import linked

from asago_stpa.core import run_deterministic
from asago_stpa.logic.current import current_seeds, current_ucas
from asago_stpa.method.identify_loss_scenarios import hand_off_subjects
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.findings import Finding
from asago_stpa.model.snapshot import Snapshot, with_added

DERIVE = "derive_ucas"
RENDER = "render_ucas_and_constraints"
KNOWLEDGE = "check_context_knowledge"
SEEDING = "seed_scenarios"
SELECT = "select_context_variables"
TABLE = "build_context_table"
CHAIN = (
    DERIVE,
    "check_unassessed_cells",
    "check_control_conflicts",
    RENDER,
    KNOWLEDGE,
    SEEDING,
)
CHAIN_RULES = "context."
UNRELATED = "FND-90"


def _unrelated() -> Finding:
    """An open finding about a risk, which no unsafe control action can change."""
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


def _chained(snap: Snapshot) -> Snapshot:
    """`snap` after the checks that derive, render and seed the unsafe control
    actions and report what the chain around each leaves undocumented."""
    for name in CHAIN:
        snap = checked(snap, name)
    return snap


def _derived_again(snap: Snapshot) -> Snapshot:
    """`snap` after the vulnerabilities were linked to variables, which the
    derivation reads, and the engine ran it a second time over the same judgements."""
    return checked(linked(snap), DERIVE)


def _chain_findings(snap: Snapshot, status: str = "open") -> tuple[Finding, ...]:
    """The findings of the chain rules that hold `status`."""
    return tuple(
        f
        for f in snap.findings
        if f.rule.startswith(CHAIN_RULES) and f.status == status
    )


def _about(snap: Snapshot, ucas: set[str]) -> tuple[str, ...]:
    """The ids of the open findings that name one of `ucas` or read it."""
    return tuple(
        f.id
        for f in snap.findings
        if f.status == "open"
        and ucas & ({*f.subjects} | {record for record, _ in f.dependencies.records})
    )


def _shape(uca) -> tuple:
    """What an unsafe control action says, apart from its id and its run."""
    return (
        uca.action,
        uca.type,
        uca.context,
        uca.vulnerabilities,
        uca.from_judgements,
    )


# A derivation that runs again over the judgements of the run before.


def test_a_derivation_that_runs_again_makes_each_unsafe_control_action_once_more(
    pay_snapshot_judged,
):
    snap = _derived_again(_chained(pay_snapshot_judged))
    assert [u.id for u in snap.ucas] == ["UCA-1", "UCA-2", "UCA-3", "UCA-4"]
    first, second = snap.ucas[:2], snap.ucas[2:]
    assert [_shape(u) for u in first] == [_shape(u) for u in second]
    assert {u.derived_from for u in first}.isdisjoint({u.derived_from for u in second})


def test_only_the_unsafe_control_actions_of_the_newest_derivation_stand(
    pay_snapshot_judged,
):
    snap = _derived_again(_chained(pay_snapshot_judged))
    stood = current_ucas(snap)
    assert [u.id for u in stood] == ["UCA-3", "UCA-4"]
    assert set(Counter((u.action, u.type, u.context) for u in stood).values()) == {1}


def test_the_new_derivation_retires_the_unsafe_control_actions_and_seeds_before(
    pay_snapshot_judged,
):
    snap = linked(_chained(pay_snapshot_judged))
    delta = run_deterministic(snap, h.item(snap, DERIVE))
    assert delta.change.retired == {"UCA-1", "UCA-2", *(f"SD-{n}" for n in range(1, 9))}


def test_the_findings_about_the_unsafe_control_actions_before_go_stale(
    pay_snapshot_judged,
):
    snap = _chained(with_added(pay_snapshot_judged, _unrelated()))
    held = {f.id for f in _chain_findings(snap)}
    assert held
    after = _derived_again(snap)
    assert {statuses(after)[i] for i in held} == {"stale"}
    assert _about(after, {"UCA-1", "UCA-2"}) == ()
    assert _chain_findings(after) == ()


def test_the_new_derivation_leaves_a_finding_that_reads_no_unsafe_control_action_open(
    pay_snapshot_judged,
):
    snap = _chained(with_added(pay_snapshot_judged, _unrelated()))
    kept = {f.id for f in snap.findings if not f.rule.startswith(CHAIN_RULES)}
    assert UNRELATED in kept
    after = _derived_again(snap)
    assert {statuses(after)[i] for i in kept} == {"open"}


def test_the_next_runs_report_the_unsafe_control_actions_that_stand_once(
    pay_snapshot_judged,
):
    snap = _derived_again(_chained(pay_snapshot_judged))
    again = _chained(snap)
    named = {f.subjects[0] for f in _chain_findings(again)}
    assert named == {"UCA-3", "UCA-4"}
    twice = [s for s, n in Counter(standing(again)).items() if n > 1]
    assert not twice, f"reported twice: {twice}"


def test_the_seeds_of_the_unsafe_control_actions_before_do_not_stand(
    pay_snapshot_judged,
):
    snap = _chained(_derived_again(_chained(pay_snapshot_judged)))
    seeded = Counter(s.derived_from_uca for s in current_seeds(snap))
    assert seeded == {"UCA-3": 4, "UCA-4": 4}
    assert {s.derived_from_uca for s in snap.seeds} == {
        "UCA-1",
        "UCA-2",
        "UCA-3",
        "UCA-4",
    }


# An unsafe control action that an answer made from a seed.


def _reselected(snap: Snapshot) -> Snapshot:
    """`snap` after the engine applied a second selection of `CA-1`, with the
    variables of the first, and built the table `CT-2` from it."""
    chosen = answered(snap, SELECT, "CA-1", selected=["X-1", "X-2", "X-4"], new=[])
    return checked(chosen, TABLE)


def _updated(snap: Snapshot) -> Snapshot:
    """`snap`, where an answer about the update of a belief made `UCA-3` of `CA-2`
    from the seed `SD-1` of `UCA-1`, after the checks that render it and report
    what its context leaves undocumented."""
    return checked(checked(snap, RENDER), KNOWLEDGE)


def test_an_unsafe_control_action_an_answer_made_from_a_seed_stands_with_the_seed(
    pay_snapshot_updated,
):
    snap = _updated(pay_snapshot_updated)
    assert [u.id for u in current_ucas(snap)] == ["UCA-1", "UCA-2", "UCA-3"]
    assert [s.key for s in hand_off_subjects(snap)] == ["UCA-3"]
    assert [f.id for f in _chain_findings(snap) if f.subjects[0] == "UCA-3"]


def test_a_new_table_makes_the_unsafe_control_action_an_answer_made_history(
    pay_snapshot_updated,
):
    after = _reselected(_updated(pay_snapshot_updated))
    assert "UCA-3" in {u.id for u in after.ucas}
    assert current_ucas(after) == ()
    assert hand_off_subjects(after) == ()


def test_a_new_table_stales_the_findings_about_the_unsafe_control_action_it_made(
    pay_snapshot_updated,
):
    snap = _updated(with_added(pay_snapshot_updated, _unrelated()))
    held = {f.id for f in _chain_findings(snap) if f.subjects[0] == "UCA-3"}
    assert held
    after = _reselected(snap)
    assert {statuses(after)[i] for i in held} == {"stale"}
    assert _about(after, {"UCA-1", "UCA-2", "UCA-3"}) == ()
    assert statuses(after)[UNRELATED] == "open"
