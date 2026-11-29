"""Tests that beliefs whose updates each name a flow settle.

Each update that names a flow adds an information flow, and every update question
reads the flows that carry information about its variables. An answer that made
its flow anew whenever its question was asked again therefore made the flows of
the other updates different, so they were asked again, and the run asked the
updates again and again until its request budget ran out.

The budget is one request more than the run needs.
"""

import asyncio
from collections import Counter

import pytest

from asago_stpa.acquire.protocol import RenderedRequest, Submission
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot, get
from asago_stpa.runner import resume
from asago_stpa.testing.scripted import ScriptedAcquirer, ScriptEntry

# The requests the run makes, plus one.
BUDGET = 31


class Counting(ScriptedAcquirer):
    """A scripted acquirer that counts the questions it is asked, by key."""

    def __init__(self, entries: tuple[ScriptEntry, ...]) -> None:
        super().__init__(entries)
        self.asked: Counter[str] = Counter()

    async def acquire(self, request: RenderedRequest) -> Submission:
        for info in request.child_info:
            self.asked[info.key.text()] += 1
        return await super().acquire(request)


def updating(snap: Snapshot) -> tuple[ScriptEntry, ...]:
    """An entry for each belief: the flow into its holder that the first sentence
    its view shows states."""

    def entry(belief: str, span: str, sink: str) -> ScriptEntry:
        text = get(snap, span).text[:60]
        return ScriptEntry(
            action="identify_belief_updates",
            subject_label=belief,
            answer={
                "kind": "answer",
                "status": "evidenced",
                "source": None,
                "item": f"what updates {belief}",
                "sink": sink,
                "spans": [f"$alias({text})"],
            },
        )

    return (entry("B-1", "SP-4", "E-2"), entry("B-2", "SP-1", "E-3"))


def run_from(snap: Snapshot, acquirer: Counting, requests: int) -> Snapshot:
    """The snapshot a run that continues from `snap` ends with."""
    return asyncio.run(resume(snap, acquirer, Budgets(max_requests=requests))).snapshot


@pytest.mark.usefixtures("no_roots")
def test_beliefs_that_each_name_a_flow_end_answered_inside_the_budget(
    pay_snapshot_held_beliefs,
):
    acquirer = Counting(updating(pay_snapshot_held_beliefs))
    final = run_from(pay_snapshot_held_beliefs, acquirer, BUDGET)
    assert not final.budget_exhausted
    assert {
        q.key.subject: q.status
        for q in final.questions
        if q.key.action == "identify_belief_updates"
    } == {"B-1": "answered", "B-2": "answered"}


@pytest.mark.usefixtures("no_roots")
def test_each_belief_keeps_the_one_flow_it_made(pay_snapshot_held_beliefs):
    acquirer = Counting(updating(pay_snapshot_held_beliefs))
    final = run_from(pay_snapshot_held_beliefs, acquirer, BUDGET)
    assert [(u.belief, u.id) for u in final.belief_updates] == [
        ("B-1", "BU-1"),
        ("B-2", "BU-2"),
    ]
    assert len(final.information_flows) == len(final.information_items) == 2
