"""Tests that a run which asks a reopened judging question again keeps only the
unsafe control actions of the newest derivation of the action.

The derivation of the unsafe control actions of `CA-2` reads the vulnerabilities
and the table, so it runs again when the judgements of any table change. Its run
makes `UCA-3` and `UCA-4` once more, with the judgement that did not change, and
the judgement that did. These tests go through `resume`: the question of `CA-2`
reopens as the contradiction check reopens it, the runner asks it, applies the
answer and settles the derivation, the rendering, the seeding and the checks. Each
test runs the whole of it and gives the run the requests it needs and no more.
The judgements, the runs, the unsafe control actions and the findings come from
the engine. The records written by hand are the update that reopens the question
and the second action `CA-2` with its table. A clash of two judgements that a
correction mends runs the derivation once, after the correction, so the reopened
question is the way to run it twice over a judgement that stayed.
"""

import asyncio
import json
from collections import Counter

from answer_helpers import answered, question_of, region, reply_of
from ledger import ledger_helpers as h
from rerun_helpers import standing, statuses

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.core import apply
from asago_stpa.delta import CandidateDelta, QuestionUpdate
from asago_stpa.logic.current import current_seeds, current_ucas
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.runner import RunResult, resume, settle_bound, settle_deterministic
from asago_stpa.testing.scripted import UNSCRIPTED

DERIVE = "derive_ucas"
ASSEMBLE = "assemble_scenarios"
PROVIDING = "judge_providing"
NOT_PROVIDING = "judge_not_providing"
REOPENED = QuestionKey(action=PROVIDING, subject="CA-2")
# The judging actions that the ledger holds as answered, with no judgement.
OTHER_JUDGES = ("judge_timing", "judge_duration", "judge_function_need")
# Where `X-1` is revoked, the action and leaving it out are both hazardous.
HAZARDOUS = [region("hazardous", ["revoked"])]
# The requests that the run after the reopened answer needs.
RUN_REQUESTS = 24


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
    `X-1` is revoked, and every deterministic action settled. The ledger holds an
    answered entry for every judging action and both subjects."""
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
    """The run of `reopened` with the requests the run needs: the acquirer gives
    the same judgement as the answer before."""
    acquirer = _Answering(reply_of(reopened, PROVIDING, "CA-2", regions=HAZARDOUS))
    budgets = Budgets(max_requests=len(reopened.requests) + RUN_REQUESTS)
    return acquirer, asyncio.run(resume(reopened, acquirer, budgets))


def _about(snap: Snapshot, ucas: set[str]) -> tuple[str, ...]:
    """The ids of the open findings that name one of `ucas` or read it."""
    return tuple(
        f.id
        for f in snap.findings
        if f.status == "open"
        and ucas & ({*f.subjects} | {record for record, _ in f.dependencies.records})
    )


def test_the_fixture_derives_two_unsafe_control_actions_for_each_action(
    pay_snapshot_tabled,
):
    snap = _checked(pay_snapshot_tabled)
    assert [(u.id, u.action) for u in current_ucas(snap)] == [
        ("UCA-1", "CA-1"),
        ("UCA-2", "CA-1"),
        ("UCA-3", "CA-2"),
        ("UCA-4", "CA-2"),
    ]
    assert [r.subject for r in snap.deterministic_runs if r.action == DERIVE] == [
        "CA-1",
        "CA-2",
    ]


def test_the_run_after_a_reopened_question_keeps_the_newest_derivation(
    pay_snapshot_tabled,
):
    reopened = _reopened(_checked(pay_snapshot_tabled))
    _, result = _asked_again(reopened)
    after = result.snapshot
    assert not after.budget_exhausted
    derived = [r.subject for r in after.deterministic_runs if r.action == DERIVE]
    assert derived == ["CA-1", "CA-2", "CA-2"]
    assert [u.id for u in after.ucas] == [f"UCA-{n}" for n in range(1, 7)]
    assert [u.id for u in current_ucas(after)] == ["UCA-1", "UCA-2", "UCA-5", "UCA-6"]
    stood = Counter((u.action, u.type, u.context) for u in current_ucas(after))
    assert set(stood.values()) == {1}


def test_the_run_stales_the_findings_about_the_unsafe_control_actions_before(
    pay_snapshot_tabled,
):
    reopened = _reopened(_checked(pay_snapshot_tabled))
    old = {u.id for u in reopened.ucas if u.action == "CA-2"}
    held = {f.id for f in reopened.findings if f.subjects[:1] and f.subjects[0] in old}
    other = {
        f.id for f in reopened.findings if f.subjects[:1] in [("UCA-1",), ("UCA-2",)]
    }
    assert held
    assert other
    _, result = _asked_again(reopened)
    after = result.snapshot
    assert {statuses(after)[i] for i in held} == {"stale"}
    assert {statuses(after)[i] for i in other} == {"open"}
    assert _about(after, old) == ()
    twice = [s for s, n in Counter(standing(after)).items() if n > 1]
    assert not twice, f"reported twice: {twice}"


def test_the_run_seeds_and_asks_only_the_unsafe_control_actions_that_stand(
    pay_snapshot_tabled,
):
    reopened = _reopened(_checked(pay_snapshot_tabled))
    acquirer, result = _asked_again(reopened)
    after = result.snapshot
    stood = {u.id for u in current_ucas(after)}
    assert {s.derived_from_uca for s in current_seeds(after)} == stood
    assert {s.derived_from_uca for s in after.seeds} == {
        f"UCA-{n}" for n in range(1, 7)
    }
    assert {k.subject for k in acquirer.asked if k.action == ASSEMBLE} == stood
    assert question_of(after, PROVIDING, "CA-2").status == "answered"
