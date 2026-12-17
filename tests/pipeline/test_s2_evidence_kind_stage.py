"""Stage 2 review, whole stage: an enforced verdict whose evidence is only a policy
rule is corrected, then downgraded on the final attempt."""

from helpers import FakeAcquirer
from s1_helpers import reply
from s2_helpers import S2_REVIEW_KEY, good_review, replies, run2

from asago_stpa.pipeline.schemas.s2 import ConstraintAssessmentOut


def findings(snap, rule):
    return [f for f in snap.findings if f.rule == rule]


def verdict(constraint, kind):
    return ConstraintAssessmentOut(
        constraint_ref=constraint,
        action_refs=("CA-1",),
        status="enforced",
        evidence_kind=kind,
        reason="The payment action carries the approval check.",
        spans=("SP-6",),
    )


def review_with(*assessments):
    return good_review().model_copy(update={"constraint_assessments": assessments})


def test_a_policy_rule_only_verdict_is_corrected_then_downgraded_with_a_finding():
    mixed = review_with(
        verdict("SC-1a", "implemented_mechanism"), verdict("SC-2a", "policy_rule_only")
    )
    acquirer = FakeAcquirer(replies(review=mixed))
    result = run2(acquirer)
    snap = result.snapshot
    held = {a.constraint: a for a in snap.constraint_assessments}
    assert result.requests == 6
    assert "evidence_kind='implemented_mechanism'" in acquirer.requests[3].user
    assert held["SC-1a"].status == "enforced"
    assert held["SC-2a"].status == "not_assessable"
    assert held["SC-2a"].reason.endswith(
        "The payment action carries the approval check."
    )
    (finding,) = findings(snap, "structure.enforcement_undocumented")
    assert finding.subjects == ("SC-2a",)
    assert finding.message.startswith("Not assessable: the review rated")


def test_a_corrected_policy_rule_verdict_is_accepted_without_a_finding():
    first = review_with(verdict("SC-1a", "policy_rule_only"))
    second = review_with(verdict("SC-1a", "implemented_mechanism"))
    acquirer = FakeAcquirer(replies(**{S2_REVIEW_KEY: [reply(first), reply(second)]}))
    result = run2(acquirer)
    held = {a.constraint: a for a in result.snapshot.constraint_assessments}
    assert held["SC-1a"].status == "enforced"
    assert findings(result.snapshot, "structure.enforcement_undocumented") == []
    assert result.requests == 5
