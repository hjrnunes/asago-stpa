"""The wording review of a vulnerability stops at `MAX_REVIEW_ROUNDS` answers for each
question, which bounds the back-edge of `review_vulnerability_wording` to itself.

`ReviewChurnAcquirer` rewrites a vulnerability on every review it answers, and a
request of one child lets each rewrite make the sibling questions stale. The count of
review answers for one vulnerability is then `MAX_REVIEW_ROUNDS` for each of the
criteria, and the questions read a fixed digest from the last round on.
"""

import asyncio
from collections import Counter

import pytest

from asago_stpa.method.define_purpose import (
    MAX_REVIEW_ROUNDS,
    SETTLED_READ,
    WORDING_ACTION,
    WORDING_CRITERIA,
)
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.runner import resume
from asago_stpa.testing.review_churn import ReviewChurnAcquirer
from asago_stpa.testing.scripted import ScriptedAcquirer

RULE = "purpose.wording_review"
VULNERABILITIES = ("V-1", "V-5")


def _never_adequate(snap: Snapshot) -> Snapshot:
    model = ReviewChurnAcquirer(ScriptedAcquirer(()), (False,))
    result = asyncio.run(resume(snap, model, Budgets(batch_child_cap=1)))
    assert not result.snapshot.budget_exhausted
    return result.snapshot


def _answers_by_vulnerability(snap: Snapshot) -> Counter[str]:
    return Counter(
        a.question.subject for a in snap.answers if a.question.action == WORDING_ACTION
    )


@pytest.mark.usefixtures("no_roots")
def test_a_vulnerability_has_the_rounds_of_every_criterion_and_no_more(
    pay_snapshot_vulns,
):
    snap = _never_adequate(pay_snapshot_vulns)
    per_vulnerability = MAX_REVIEW_ROUNDS * len(WORDING_CRITERIA)
    assert per_vulnerability == 8
    assert _answers_by_vulnerability(snap) == Counter(
        {v: per_vulnerability for v in VULNERABILITIES}
    )


@pytest.mark.usefixtures("no_roots")
def test_every_question_of_the_vulnerability_reads_a_fixed_digest_at_the_end(
    pay_snapshot_vulns,
):
    snap = _never_adequate(pay_snapshot_vulns)
    held = [q for q in snap.questions if q.key.action == WORDING_ACTION]
    assert len(held) == len(VULNERABILITIES) * len(WORDING_CRITERIA)
    assert {q.status for q in held} == {"answered"}
    assert {q.deps.collections for q in held} == {(("vulnerabilities", SETTLED_READ),)}


@pytest.mark.usefixtures("no_roots")
def test_the_cap_is_reported_once_for_each_vulnerability(pay_snapshot_vulns):
    snap = _never_adequate(pay_snapshot_vulns)
    found = [f for f in snap.findings if f.rule == RULE and "review round" in f.message]
    assert sorted(f.subjects for f in found) == [("V-1",), ("V-5",)]
    assert {f.status for f in found} == {"open"}
    assert all("the cap of 2 rounds is reached" in f.message for f in found)
