"""A model whose wording reviews never settle by themselves still ends the run.

`ReviewChurnAcquirer` rewrites a vulnerability on every review it answers, so each
rewrite stales the sibling questions of the same vulnerability. The cap of
`MAX_REVIEW_ROUNDS` answers for each wording question is what ends the run, not the
request budget. The runs start from the payments snapshot that holds two
vulnerabilities, so they reach the reviews at once.
"""

import asyncio
import json
from collections import Counter

import pytest

from asago_stpa.contract import validate_bundle
from asago_stpa.export.bundle import build_bundle, bundle_bytes
from asago_stpa.export.report import render_report
from asago_stpa.ledger.generate import run_status_of
from asago_stpa.method.define_purpose import (
    MAX_REVIEW_ROUNDS,
    WORDING_ACTION,
    WORDING_CRITERIA,
)
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.runner import RunResult, resume
from asago_stpa.testing.review_churn import ReviewChurnAcquirer
from asago_stpa.testing.scripted import ScriptedAcquirer

RULE = "purpose.wording_review"
VULNERABILITIES = ("V-1", "V-5")


# One child to a request, so that a question is answered after its siblings and
# its rewrite makes them stale. A request that holds every sibling settles them
# together, and none goes stale (see test_review_cap).
ONE_AT_A_TIME = Budgets(batch_child_cap=1)


def churned(
    snap: Snapshot, verdicts: tuple[bool, ...], budgets: Budgets = ONE_AT_A_TIME
):
    model = ReviewChurnAcquirer(ScriptedAcquirer(()), verdicts)
    result = asyncio.run(resume(snap, model, budgets))
    return model, result.snapshot


def answers_to_wording(snap: Snapshot) -> Counter[str]:
    return Counter(
        a.question.text() for a in snap.answers if a.question.action == WORDING_ACTION
    )


def capped_findings(snap: Snapshot):
    return [f for f in snap.findings if f.rule == RULE and "review round" in f.message]


@pytest.mark.usefixtures("no_roots")
@pytest.mark.parametrize(
    "verdicts",
    [(False,), (False, True), (True, False), (False, False, True)],
    ids=["never-adequate", "alternating", "alternating-from-adequate", "mostly-not"],
)
def test_a_model_that_rewrites_on_every_review_ends_the_run_by_itself(
    verdicts, pay_snapshot_vulns
):
    model, snap = churned(pay_snapshot_vulns, verdicts)
    assert not snap.budget_exhausted
    assert run_status_of(snap) != "incomplete"
    asked = {
        f"{WORDING_ACTION}|{v}|{c}" for v in VULNERABILITIES for c in WORDING_CRITERIA
    }
    assert set(model.asked) == asked
    assert max(model.asked.values()) <= MAX_REVIEW_ROUNDS
    assert max(answers_to_wording(snap).values()) <= MAX_REVIEW_ROUNDS
    assert {q.status for q in snap.questions if q.key.action == WORDING_ACTION} == {
        "answered"
    }


@pytest.mark.usefixtures("no_roots")
def test_a_model_that_is_never_adequate_leaves_one_finding_for_each_vulnerability(
    pay_snapshot_vulns,
):
    model, snap = churned(pay_snapshot_vulns, (False,))
    assert answers_to_wording(snap) == Counter(
        {key: MAX_REVIEW_ROUNDS for key in model.asked}
    )
    found = capped_findings(snap)
    assert sorted(f.subjects for f in found) == [("V-1",), ("V-5",)]
    assert {f.status for f in found} == {"open"}
    assert {f.dependencies.records for f in found} == {()}


@pytest.mark.usefixtures("no_roots")
def test_the_finding_of_the_cap_reaches_the_analysis_and_the_report(pay_snapshot_vulns):
    _, snap = churned(pay_snapshot_vulns, (False,))
    bundle = build_bundle(RunResult(snapshot=snap), snap.input, Budgets())
    validate_bundle(bundle)
    messages = {f.message for f in capped_findings(snap)}
    assert messages == {
        "the wording of V-1 was rewritten in review round 2; "
        "the cap of 2 rounds is reached and the wording stands",
        "the wording of V-5 was rewritten in review round 2; "
        "the cap of 2 rounds is reached and the wording stands",
    }
    table = json.loads(bundle_bytes(bundle))["snapshot"]["findings"]
    assert messages <= {row["message"] for row in table}
    report = render_report(bundle)
    for message, vulnerability in zip(sorted(messages), ("V-1", "V-5"), strict=True):
        assert f"{message} [subjects: {vulnerability}]" in report
    assert report.count("**purpose.wording_review** (review)") == 1


@pytest.mark.usefixtures("no_roots")
def test_a_request_that_holds_every_sibling_settles_each_question_in_one_round(
    pay_snapshot_vulns,
):
    model, snap = churned(pay_snapshot_vulns, (False,), Budgets())
    assert not snap.budget_exhausted
    assert set(model.asked.values()) == {1}
    assert capped_findings(snap) == []


@pytest.mark.usefixtures("no_roots")
def test_a_model_that_is_always_adequate_is_asked_once_and_changes_nothing(
    pay_snapshot_vulns,
):
    model, snap = churned(pay_snapshot_vulns, (True,))
    assert set(model.asked.values()) == {1}
    assert snap.vulnerabilities == pay_snapshot_vulns.vulnerabilities
    assert capped_findings(snap) == []


def test_the_run_still_ends_by_the_budget_when_the_budget_is_small(
    pay_snapshot_vulns,
):
    _, snap = churned(
        pay_snapshot_vulns, (False,), Budgets(batch_child_cap=1, max_requests=3)
    )
    assert snap.budget_exhausted
    assert run_status_of(snap) == "incomplete"
    assert len(snap.requests) == 3


def test_the_run_ends_by_the_budget_before_the_last_round(pay_snapshot_vulns):
    _, whole = churned(pay_snapshot_vulns, (False,))
    assert not whole.budget_exhausted
    assert len(whole.requests) < Budgets().max_requests
    short = Budgets(batch_child_cap=1, max_requests=len(whole.requests) - 1)
    _, snap = churned(pay_snapshot_vulns, (False,), short)
    assert snap.budget_exhausted
    assert run_status_of(snap) == "incomplete"
    assert len(snap.requests) == len(whole.requests) - 1
