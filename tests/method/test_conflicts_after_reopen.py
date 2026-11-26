"""Tests that a run which asks a reopened judging question again runs the conflict
check again and counts each conflict once.

The check reads the judgements of every table, so a new answer to the judging
question of one action makes it due for every action. The run for an action whose
judgements did not change finds the conflicts of the run before once more, and only
the newest run of an action stands. These tests go through `resume`: the question
of `CA-2` reopens as the contradiction check reopens it, the runner asks it, applies
the answer and settles the check. The judgements, the runs and the conflicts come
from the engine; the only record written by hand is the update that reopens the
question, and the second action `CA-2` with its table.
"""

import asyncio
import json
from collections import Counter

from answer_helpers import answered, question_of, region, reply_of
from ledger import ledger_helpers as h
from rerun_helpers import standing

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.core import apply
from asago_stpa.delta import CandidateDelta, QuestionUpdate
from asago_stpa.logic.cubes import intersects
from asago_stpa.logic.current import current_conflicts, current_ucas
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.ucas import ControlConflict
from asago_stpa.runner import RunResult, resume, settle_bound, settle_deterministic
from asago_stpa.testing.scripted import UNSCRIPTED

CONFLICTS = "check_control_conflicts"
PROVIDING = "judge_providing"
NOT_PROVIDING = "judge_not_providing"
RULES = ("uca.control_conflict", "uca.functional_conflict")
REOPENED = QuestionKey(action=PROVIDING, subject="CA-2")
# The judging actions that the ledger holds as answered, with no judgement.
OTHER_JUDGES = ("judge_timing", "judge_duration", "judge_function_need")
# Where `X-1` is revoked, the action and leaving it out are both hazardous.
HAZARDOUS = [region("hazardous", ["revoked"])]


class _Answering:
    """An acquirer that gives the reopened question the reply it was built with
    and every other child the answer unknown. It lists the questions it was given."""

    name = "answering"

    def __init__(self, reply):
        self.reply = reply
        self.asked: list[QuestionKey] = []

    async def acquire(self, request: RenderedRequest) -> Submission:
        children = {}
        for info in request.child_info:
            self.asked.append(info.key)
            children[info.child] = dict(
                self.reply if info.key == REOPENED else UNSCRIPTED
            )
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer=self.name,
            model_profile=None,
            usage=Usage(),
        )


def _beside(snap: Snapshot) -> Snapshot:
    """`snap` with a second action `CA-2` and its table `CT-9`. `V-1` is about
    `X-1`, so the request of a judging question lists it."""
    held = get(snap, "V-1")
    linked = with_replaced(
        snap, held.model_copy(update={"about": ("X-1",), "rev": held.rev + 1})
    )
    action = get(linked, "CA-1").model_copy(update={"id": "CA-2", "label": "send"})
    table = get(linked, "CT-1").model_copy(update={"id": "CT-9", "action": "CA-2"})
    return with_added(linked, action, table)


def _checked(tabled: Snapshot) -> Snapshot:
    """Both tables judged hazardous for the action and for leaving it out where
    `X-1` is revoked, and every deterministic action settled, the conflict check
    among them. The ledger holds an answered entry for every judging action and
    both subjects."""
    rows = h.settled(h.settled_before(_beside(tabled), PROVIDING), OTHER_JUDGES)
    for action in ("CA-1", "CA-2"):
        rows = answered(rows, NOT_PROVIDING, action, regions=HAZARDOUS)
        rows = answered(rows, PROVIDING, action, regions=HAZARDOUS)
    return settle_deterministic(rows, settle_bound())


def _reopened(snap: Snapshot) -> Snapshot:
    """`snap` in an open pass in which the question of `judge_providing` about
    `CA-2` is open again, as the contradiction check reopens it."""
    update = QuestionUpdate(
        key=REOPENED, status="open", correction="Judge the rows again."
    )
    delta = CandidateDelta(base_rev=snap.rev, question_updates=(update,))
    return apply(snap, delta).model_copy(update={"pass_open": True})


def _asked_again(reopened: Snapshot) -> tuple[_Answering, RunResult]:
    """The run of `reopened` that has the one request its question needs: the
    acquirer gives the same judgement as the answer before."""
    acquirer = _Answering(reply_of(reopened, PROVIDING, "CA-2", regions=HAZARDOUS))
    budgets = Budgets(max_requests=len(reopened.requests) + 1)
    return acquirer, asyncio.run(resume(reopened, acquirer, budgets))


def _runs(snap: Snapshot) -> list[str]:
    """The subjects of the runs of the conflict check, in order."""
    return [r.subject for r in snap.deterministic_runs if r.action == CONFLICTS]


def _of(snap: Snapshot, action: str) -> tuple[ControlConflict, ...]:
    """The conflicts of `action` that stand."""
    return tuple(c for c in current_conflicts(snap) if c.action == action)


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


def _touched(snap: Snapshot) -> dict[str, list[tuple]]:
    """For each unsafe control action that stands, the shapes of the conflicts that
    stand and touch it: on its action, in a context it covers, over a vulnerability
    it cites."""
    return {
        u.id: [
            _shape(c)
            for c in current_conflicts(snap)
            if u.action == c.action
            and intersects(u.context, c.context)
            and not set(u.vulnerabilities).isdisjoint(c.vulnerabilities)
        ]
        for u in current_ucas(snap)
    }


def test_the_fixture_runs_the_conflict_check_once_for_each_action(
    pay_snapshot_tabled,
):
    snap = _checked(pay_snapshot_tabled)
    assert _runs(snap) == ["CA-1", "CA-2"]
    assert (len(_of(snap, "CA-1")), len(_of(snap, "CA-2"))) == (4, 4)
    assert len(snap.control_conflicts) == 8


def test_a_reopened_judging_question_is_asked_and_answered_by_the_run(
    pay_snapshot_tabled,
):
    reopened = _reopened(_checked(pay_snapshot_tabled))
    assert question_of(reopened, PROVIDING, "CA-2").status == "open"
    acquirer, result = _asked_again(reopened)
    assert acquirer.asked == [REOPENED]
    assert result.requests == len(reopened.requests) + 1
    row = question_of(result.snapshot, PROVIDING, "CA-2")
    assert (row.status, row.attempts) == ("answered", 1)
    assert question_of(result.snapshot, PROVIDING, "CA-1").attempts == 0


def test_the_conflict_check_runs_again_for_both_actions_after_the_answer(
    pay_snapshot_tabled,
):
    reopened = _reopened(_checked(pay_snapshot_tabled))
    _, result = _asked_again(reopened)
    assert _runs(result.snapshot) == ["CA-1", "CA-2", "CA-1", "CA-2"]


def test_the_current_conflicts_do_not_double_after_the_second_run(pay_snapshot_tabled):
    reopened = _reopened(_checked(pay_snapshot_tabled))
    before = current_conflicts(reopened)
    assert len(before) == 8
    _, result = _asked_again(reopened)
    after = result.snapshot
    assert len(after.control_conflicts) == 2 * len(before)
    assert len(current_conflicts(after)) == len(before)
    assert (len(_of(after, "CA-1")), len(_of(after, "CA-2"))) == (4, 4)
    assert sorted(map(_shape, current_conflicts(after))) == sorted(map(_shape, before))


def test_the_conflicts_of_the_first_runs_stay_as_history(pay_snapshot_tabled):
    reopened = _reopened(_checked(pay_snapshot_tabled))
    old = {c.id for c in reopened.control_conflicts}
    _, result = _asked_again(reopened)
    after = result.snapshot
    assert old <= {c.id for c in after.control_conflicts}
    assert old.isdisjoint(c.id for c in current_conflicts(after))


def test_each_unsafe_control_action_touches_each_conflict_of_its_action_once(
    pay_snapshot_tabled,
):
    reopened = _reopened(_checked(pay_snapshot_tabled))
    _, result = _asked_again(reopened)
    after = result.snapshot
    touched = _touched(after)
    assert {u.action for u in current_ucas(after)} == {"CA-1", "CA-2"}
    for uca in current_ucas(after):
        once = sorted(map(_shape, _of(reopened, uca.action)))
        assert once
        assert sorted(touched[uca.id]) == once


def test_the_second_run_reports_no_conflict_finding_twice(pay_snapshot_tabled):
    reopened = _reopened(_checked(pay_snapshot_tabled))
    before = sorted(f for f in standing(reopened) if f[0] in RULES)
    assert before
    _, result = _asked_again(reopened)
    after = [f for f in standing(result.snapshot) if f[0] in RULES]
    assert sorted(after) == before
    assert not [s for s, n in Counter(after).items() if n > 1]
