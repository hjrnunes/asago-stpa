"""Builders for the runs that leave a question whose subject no action
enumerates: a snapshot whose context-knowledge question is answered, a delta
that edits one field, and an acquirer that answers the judging questions and
records every question it is asked."""

import json
from collections import Counter
from typing import Any

from answer_helpers import answered, region, reply_of
from ledger import ledger_helpers as h

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.core import apply, deterministic_items, run_deterministic
from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.ledger.generate import sync_ledger
from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot, get, with_replaced
from asago_stpa.runner import settle_bound
from asago_stpa.testing.scripted import UNSCRIPTED

PROVIDING = "judge_providing"
KNOWLEDGE = "assess_context_knowledge"
LOOPS = "assess_loop_conditions"

# The question about what the controller knows of the one unsafe control action
# the judgements of the fixture give, and the one a judgement of the same table
# gives after the table is rebuilt.
HISTORY = "assess_context_knowledge|UCA-1+X-1|"
CURRENT = "assess_context_knowledge|UCA-2+X-1|"

# A region where providing the action is hazardous while `X-1` is revoked.
REVOKED = region("hazardous", ["revoked"])


def edit_delta(snap: Snapshot, item_id: str, **fields: Any) -> CandidateDelta:
    """The delta that sets `fields` of a record at the revision it holds."""
    edit = Edit(
        id=item_id,
        rev=get(snap, item_id).rev,
        fields=tuple((name, json.dumps(value)) for name, value in fields.items()),
    )
    return CandidateDelta(base_rev=snap.rev, edits=(edit,))


def linked(snap: Snapshot) -> Snapshot:
    """`snap` where `V-1` is about `X-1` and `V-5` about `X-4`, so that a judging
    reply may cite `V-1` and `assess_loop_conditions` asks about both variables."""
    about = (("V-1", "X-1"), ("V-5", "X-4"))
    return with_replaced(
        snap,
        *(
            get(snap, vulnerability).model_copy(
                update={"rev": get(snap, vulnerability).rev + 1, "about": (variable,)}
            )
            for vulnerability, variable in about
        ),
    )


def before_judging(tabled: Snapshot) -> Snapshot:
    """Every action before the first judgement settled, on the linked snapshot."""
    snap = h.settled_before(linked(tabled), PROVIDING)
    return h.settled(snap, ("check_claim_conflicts",))


def settled_through(snap: Snapshot, last: str) -> Snapshot:
    """`snap` with the due deterministic work run in method order, up to and
    including the first run of the action `last`."""
    for _ in range(settle_bound()):
        items = deterministic_items(snap)
        if not items:
            return snap
        snap = apply(snap, run_deterministic(snap, items[0]))
        if items[0].action == last:
            return snap
    raise AssertionError(f"{last} did not run")


def judged(tabled: Snapshot) -> Snapshot:
    """The table of `CA-1` judged: providing the action while `X-1` is revoked is
    hazardous, which gives `UCA-1`, and the question about what the controller
    knows of `UCA-1` is answered adequate. The run stops before the scenario
    seeds of `UCA-1`, so that the work left after an edit stays small."""
    snap = before_judging(tabled)
    snap = answered(snap, PROVIDING, "CA-1", regions=[REVOKED])
    rest = ("judge_not_providing", "judge_timing", "judge_duration")
    snap = h.settled(snap, (*rest, "judge_function_need"))
    snap = sync_ledger(settled_through(snap, "check_context_knowledge"), Budgets())
    (subject,) = (q.key.subject for q in snap.questions if q.key.action == KNOWLEDGE)
    snap = answered(
        snap,
        KNOWLEDGE,
        subject,
        beliefs=[],
        flows=[],
        verdict="adequate",
        reason="Judged for the test.",
        spans=[],
    )
    return snap


def upstream_answered(snap: Snapshot) -> Snapshot:
    """`snap` where each judgement action before the first judgement holds an
    answered entry for every subject it enumerates now. An edit leaves those
    entries stale, and a run asks them again before it reaches the judgements;
    this keeps the run to the work the tests are about."""
    specs = [spec.name for spec in ACTION_SPECS]
    before = [
        spec.name
        for spec in ACTION_SPECS[: specs.index(PROVIDING)]
        if spec.kind == "judgement"
    ]
    kept = tuple(q for q in snap.questions if q.key.action not in before)
    fresh = tuple(row for name in before for row in h.rows(snap, name))
    return snap.model_copy(update={"questions": (*kept, *fresh)})


def rejudging(snap: Snapshot) -> dict[str, dict[str, Any]]:
    """The reply that judges the table of `CA-1` again as it was judged."""
    return {PROVIDING: reply_of(snap, PROVIDING, "CA-1", regions=[REVOKED])}


class Recording:
    """Answers each child with its scripted reply, else unknown, and counts the
    questions it is asked, by their keys."""

    def __init__(self, replies: dict[str, dict[str, Any]] | None = None) -> None:
        self.replies = replies or {}
        self.asked: Counter[str] = Counter()

    async def acquire(self, request: RenderedRequest) -> Submission:
        children = {}
        for info in request.child_info:
            self.asked[info.key.text()] += 1
            children[info.child] = dict(self.replies.get(info.key.action, UNSCRIPTED))
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer="recording",
            model_profile=None,
            usage=Usage(),
        )
