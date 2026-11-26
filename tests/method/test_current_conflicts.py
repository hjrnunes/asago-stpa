"""Tests that a second run of the conflict check adds no second set of conflicts.

`check_control_conflicts` reads the judgements of every table, so a judgement of
another action makes it due again, and the run finds the same conflicts as the run
before. Only the conflicts of the newest run of an action stand: the older ones stay
as history. A count of the conflicts, of those each unsafe control action touches
and of those the trace lists must not grow when nothing the check reads about its
own action changed. The runs and the judgements come from the engine (`checked`,
`answered`), never from records written by hand.
"""

from answer_helpers import answered, region
from ledger import ledger_helpers as h
from rerun_helpers import checked, due, open_findings, standing, statuses

from asago_stpa.core import apply, run_deterministic
from asago_stpa.delta import CandidateDelta, NewRecord
from asago_stpa.logic.cubes import intersects
from asago_stpa.logic.current import current_conflicts, current_ucas
from asago_stpa.logic.trace import trace_requirements
from asago_stpa.model.purpose import SystemFunction
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.ucas import ControlConflict

CONFLICTS = "check_control_conflicts"
PROVIDING = "judge_providing"
NEED = "judge_function_need"
RULES = ("uca.control_conflict", "uca.functional_conflict")


def _checked(snap: Snapshot) -> Snapshot:
    """`snap` after the conflict check ran once for every action."""
    return checked(snap, CONFLICTS)


def _checked_for(snap: Snapshot, action: str) -> Snapshot:
    """`snap` after the conflict check ran once for `action` alone."""
    every = h.item(snap, CONFLICTS)
    kept = tuple(key for key in every.children if key.subject == action)
    return apply(
        snap, run_deterministic(snap, every.model_copy(update={"children": kept}))
    )


def _shape(conflict: ControlConflict) -> tuple:
    """What a conflict says, apart from its id and the run that found it."""
    where = tuple((e.var, tuple(sorted(e.values))) for e in conflict.context)
    return (
        conflict.action,
        conflict.kind,
        where,
        conflict.vulnerabilities,
        conflict.functions,
    )


def _of(snap: Snapshot, action: str) -> tuple[ControlConflict, ...]:
    """The conflicts of `action` that stand."""
    return tuple(c for c in current_conflicts(snap) if c.action == action)


def _shapes(conflicts) -> list[tuple]:
    return sorted(_shape(c) for c in conflicts)


def _touching(snap: Snapshot) -> dict[str, int]:
    """For each unsafe control action that stands, the conflicts that stand and
    touch it: on its action, in a context it covers, over a vulnerability it cites."""
    return {
        u.id: sum(
            1
            for c in current_conflicts(snap)
            if u.action == c.action
            and intersects(u.context, c.context)
            and not set(u.vulnerabilities).isdisjoint(c.vulnerabilities)
        )
        for u in current_ucas(snap)
    }


def _traced(snap: Snapshot) -> dict[str, list[tuple]]:
    """The shapes of the conflicts the trace lists for each requirement."""
    by_id = {c.id: c for c in snap.control_conflicts}
    return {
        requirement: sorted(_shape(by_id[i]) for i in listed)
        for requirement, listed in trace_requirements(snap)
    }


def _beside(snap: Snapshot) -> Snapshot:
    """`snap` with a second action `CA-2` and its table `CT-9`."""
    action = get(snap, "CA-1").model_copy(update={"id": "CA-2", "label": "send"})
    table = get(snap, "CT-1").model_copy(update={"id": "CT-9", "action": "CA-2"})
    return with_added(snap, action, table)


def _rejudged(snap: Snapshot) -> Snapshot:
    """`snap` after a new answer judges the table of `CA-2` as it was judged."""
    return answered(snap, PROVIDING, "CA-2", regions=[region("hazardous", ["revoked"])])


def _two_actions(snap: Snapshot) -> Snapshot:
    """Both actions judged and checked once, with `CA-2`'s judging answered again
    after the checks."""
    judged = _rejudged(_beside(snap))
    both = answered(
        judged,
        "judge_not_providing",
        "CA-2",
        regions=[region("hazardous", ["revoked"])],
    )
    return _checked(both)


def _function(snap: Snapshot) -> Snapshot:
    """`snap` with the system function `F-2`, added by a delta."""
    held = SystemFunction(id="n1", statement="Pay on time.", from_goals=("VAL-1",))
    new = (NewRecord(handle="n1", record=held),)
    return apply(snap, CandidateDelta(base_rev=snap.rev, new=new))


def _need(snap: Snapshot, verdict: str) -> Snapshot:
    """`snap` after the engine applied an answer that `CA-1` needs `F-2` or not
    where `X-1` is revoked."""
    region_ = {
        "verdict": verdict,
        "context": [{"var": "X-1", "values": ["revoked"]}],
        "functions": ["F-2"],
        "rationale": "Judged for the test.",
    }
    return answered(snap, NEED, "CA-1+F-2", regions=[region_])


# A judgement of another action makes the check due again.


def test_the_judging_of_another_action_makes_the_check_due_again(
    pay_snapshot_requirements,
):
    snap = _two_actions(pay_snapshot_requirements)
    assert due(snap, CONFLICTS) == ()
    again = _rejudged(snap)
    assert due(again, CONFLICTS) == ("CA-1", "CA-2")


def test_a_second_run_over_the_same_judgements_adds_no_current_conflict(
    pay_snapshot_requirements,
):
    snap = _two_actions(pay_snapshot_requirements)
    before = _of(snap, "CA-1")
    assert len(before) == 3
    after = _checked(_rejudged(snap))
    assert len(_of(after, "CA-1")) == 3
    assert _shapes(_of(after, "CA-1")) == _shapes(before)


def test_the_conflicts_of_the_run_before_stay_as_history(pay_snapshot_requirements):
    snap = _two_actions(pay_snapshot_requirements)
    before = {c.id for c in _of(snap, "CA-1")}
    after = _checked(_rejudged(snap))
    assert before <= {c.id for c in after.control_conflicts}
    assert before.isdisjoint(c.id for c in current_conflicts(after))
    assert len(after.control_conflicts) > len(snap.control_conflicts)


def test_each_unsafe_control_action_touches_each_conflict_once(
    pay_snapshot_requirements,
):
    snap = _two_actions(pay_snapshot_requirements)
    held = _touching(snap)
    assert held and all(held.values())
    assert _touching(_checked(_rejudged(snap))) == held


def test_the_trace_lists_each_conflict_once(pay_snapshot_requirements):
    snap = _two_actions(pay_snapshot_requirements)
    held = _traced(snap)
    assert any(held.values())
    after = _checked(_rejudged(snap))
    assert _traced(after) == held
    for _, listed in trace_requirements(after):
        assert len(set(listed)) == len(listed)


def test_a_run_of_one_action_leaves_the_conflicts_of_another_as_they_were(
    pay_snapshot_requirements,
):
    snap = _two_actions(pay_snapshot_requirements)
    other = {c.id for c in _of(snap, "CA-2")}
    assert other
    before = {c.id for c in _of(snap, "CA-1")}
    answered_ = _need(_function(snap), "not_needed")
    assert due(answered_, CONFLICTS) == ("CA-1", "CA-2")
    again = _checked_for(answered_, "CA-1")
    assert due(again, CONFLICTS) == ("CA-2",)
    assert {c.id for c in _of(again, "CA-2")} == other
    assert len(_of(again, "CA-1")) == 3
    assert before.isdisjoint(c.id for c in _of(again, "CA-1"))


def test_the_findings_are_not_doubled_by_the_second_run(pay_snapshot_requirements):
    snap = _two_actions(pay_snapshot_requirements)
    before = standing(snap)
    after = _checked(_rejudged(snap))
    assert sorted(f for f in standing(after) if f[0] in RULES) == sorted(
        f for f in before if f[0] in RULES
    )


# A function added to the system.


def _added_and_answered(snap: Snapshot, verdict: str) -> Snapshot:
    return _need(_function(snap), verdict)


def test_a_function_that_no_row_needs_leaves_the_conflicts_as_they_were(
    pay_snapshot_requirements,
):
    snap = _checked(pay_snapshot_requirements)
    held = _of(snap, "CA-1")
    assert len(held) == 3
    after = _checked(_added_and_answered(snap, "not_needed"))
    assert due(after, CONFLICTS) == ()
    assert len(after.control_conflicts) == 6
    assert _shapes(current_conflicts(after)) == _shapes(held)
    assert _touching(after) == _touching(snap)
    assert _traced(after) == _traced(snap)


def test_a_function_that_rows_need_gives_the_conflicts_of_the_new_run_only(
    pay_snapshot_requirements,
):
    snap = _checked(pay_snapshot_requirements)
    old = {c.id for c in current_conflicts(snap)}
    after = _checked(_added_and_answered(snap, "needed"))
    held = current_conflicts(after)
    assert len(held) == 6
    assert old.isdisjoint(c.id for c in held)
    assert {f for c in held for f in c.functions} == {"F-1", "F-2"}
    assert {c.id for c in after.control_conflicts} == old | {c.id for c in held}


def test_a_finding_of_the_run_before_stays_open_and_is_not_reported_again(
    pay_snapshot_requirements,
):
    snap = _checked(pay_snapshot_requirements)
    held = {f.id for f in open_findings(snap, "uca.control_conflict")}
    assert held
    after = _checked(_added_and_answered(snap, "not_needed"))
    kept = open_findings(after, "uca.control_conflict")
    assert {f.id for f in kept} == held
    assert {statuses(after)[i] for i in held} == {"open"}
    assert len(open_findings(after, "uca.functional_conflict")) == 1
