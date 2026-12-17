"""Stage 2: strict and final handling of enforced verdicts and compound actions."""

from helpers import FakeAcquirer
from s1_helpers import reply
from s2_helpers import (
    S2_KEY,
    S2_REVIEW_KEY,
    action,
    good_build,
    good_review,
    good_scope,
    replies,
    run2,
)

from asago_stpa.pipeline.schemas.s2 import ConstraintAssessmentOut
from asago_stpa.pipeline.validators.s2_checks import (
    compound_reason,
    enforced_gaps,
)


def findings(snap, rule):
    return [f for f in snap.findings if f.rule == rule]


def assessment(constraint="SC-1a", actions=("CA-1",), spans=("SP-6",), reason=None):
    return ConstraintAssessmentOut(
        constraint_ref=constraint,
        action_refs=actions,
        status="enforced",
        evidence_kind="implemented_mechanism",
        reason=reason or "The payment action carries the approval check.",
        spans=spans,
    )


def review_with(*assessments):
    return good_review().model_copy(update={"constraint_assessments": assessments})


def held(snap):
    return {a.constraint: a for a in snap.constraint_assessments}


def test_a_thin_enforced_verdict_is_corrected_then_the_full_one_is_accepted():
    thin = review_with(assessment(spans=()))
    acquirer = FakeAcquirer(
        replies(**{S2_REVIEW_KEY: [reply(thin), reply(review_with(assessment()))]})
    )
    result = run2(acquirer)
    asked = acquirer.requests[3].user
    assert "an enforced verdict needs action_refs, spans" in asked
    assert "(missing: spans)" in asked
    assert held(result.snapshot)["SC-1a"].status == "enforced"
    assert findings(result.snapshot, "structure.enforcement_undocumented") == []
    assert result.requests == 5


def test_the_final_attempt_downgrades_only_the_thin_verdicts_with_findings():
    mixed = review_with(
        assessment("SC-1a"),
        assessment("SC-2a", actions=("CA-2",), spans=()),
    )
    acquirer = FakeAcquirer(replies(review=mixed))
    result = run2(acquirer)
    snap = result.snapshot
    assert result.requests == 6
    assert held(snap)["SC-1a"].status == "enforced"
    assert held(snap)["SC-2a"].status == "not_assessable"
    (finding,) = findings(snap, "structure.enforcement_undocumented")
    assert finding.subjects == ("SC-2a",)


def test_a_four_word_reason_passes_and_a_three_word_reason_does_not():
    four = assessment(reason="It checks the approval.")
    three = assessment(reason="It checks approval.")
    assert enforced_gaps(four) == ()
    assert enforced_gaps(three) == ("a reason of at least four words",)
    assert enforced_gaps(assessment(actions=(), spans=())) == ("action_refs", "spans")


def with_extra_action(label, tool_id=None):
    base = good_build()
    extra = action("CA5", "E2", "E3", tool_id, label, "R5", spans=("SP-4",))
    return base.model_copy(update={"control_actions": (*base.control_actions, extra)})


def test_a_compound_non_tool_action_is_corrected_then_accepted():
    bad = with_extra_action("accept or reject the request and record the outcome")
    acquirer = FakeAcquirer(replies(**{S2_KEY: [reply(bad), reply(good_build())]}))
    result = run2(acquirer)
    asked = acquirer.requests[2].user
    assert "Control action CA5" in asked and "joins opposite decisions" in asked
    notes = [f.message for f in findings(result.snapshot, "structure.review_note")]
    assert not any("is compound" in n for n in notes)
    assert result.requests == 5


def test_the_final_attempt_keeps_a_compound_action_with_a_finding():
    labels = "read, check, summarise, file and report the mail"
    bad = with_extra_action(labels)
    result = run2(FakeAcquirer(replies(bad)))
    snap = result.snapshot
    assert result.requests == 6
    assert any(a.label == labels for a in snap.control_actions)
    notes = [f.message for f in findings(snap, "structure.review_note")]
    assert any("is compound: it lists several operations" in n for n in notes)


def test_atomic_and_tool_backed_labels_are_not_compound():
    assert compound_reason("approve payment") is None
    assert (
        compound_reason("send the report to the owner, the bank and the auditor")
        is None
    )
    assert compound_reason("allow the owner to review the payment") is None
    assert compound_reason("accept the reply and file it") is None
    assert (
        compound_reason("accept or reject the write") == "it joins opposite decisions"
    )
    assert (
        compound_reason("Refuse, or else grant, access")
        == "it joins opposite decisions"
    )
    legit = with_extra_action("accept or reject", tool_id="TL-1")
    result = run2(FakeAcquirer(replies(legit, scope=good_scope())))
    assert result.requests == 4


def test_a_compound_added_action_is_corrected_in_the_review():
    review = good_review()
    add = review.additions.model_copy(
        update={
            "control_actions": (
                action(
                    "N1",
                    "E-2",
                    "E-3",
                    None,
                    "approve or deny the request",
                    spans=("SP-4",),
                ),
            )
        }
    )
    bad = review.model_copy(update={"additions": add})
    acquirer = FakeAcquirer(replies(**{S2_REVIEW_KEY: [reply(bad), reply(review)]}))
    result = run2(acquirer)
    assert "Control action N1" in acquirer.requests[3].user
    assert result.requests == 5
