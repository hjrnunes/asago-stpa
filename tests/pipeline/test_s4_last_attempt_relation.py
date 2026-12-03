"""The last attempt keeps a reply whose only defect is a timing relation.

A relation that does not fit its type (an out-of-order timing that says "after")
costs a correction while attempts remain. On the last attempt it must not discard
the judgement of the whole action: the gate drops that one region with a finding.
"""

from helpers import FakeAcquirer
from s4_helpers import frozen, judgement, region, replies, run_stage, timing

from asago_stpa.pipeline.schemas.s4 import Stage4ActionJudgement
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.validators.s4 import (
    JudgeFacts,
    Reply,
    apply_region_gates,
    check_judgement,
    region_rejection,
)

DOMAINS = {"X-1": ("no", "yes")}
WORDS = "a out_of_order timing relates the action to its reference with "


def misfit():
    return region("out_of_order", timing=timing(ref="CA-2", relation="after"))


def facts(final: bool) -> JudgeFacts:
    return JudgeFacts(
        action="CA-1",
        continuous=False,
        columns=tuple(DOMAINS.items()),
        vulnerabilities=("V-1",),
        functions=("F-1",),
        events=("CA-2",),
        spans=("SP-1",),
        final=final,
    )


def reply_of(*regions):
    return Stage4ActionJudgement.model_validate_json(judgement("CA-1", regions))


def test_a_misfit_relation_costs_a_correction_but_not_the_last_attempt():
    out = reply_of(region("not_provided"), misfit())
    asked = check_judgement(out, facts(final=False))
    assert [p.split(":")[0] for p in asked] == ["regions[1] (out_of_order)"]
    assert WORDS + "before or out_of_order_with, not after" in asked[0]
    assert check_judgement(out, facts(final=True)) == ()


def test_the_gate_drops_a_region_with_a_misfit_relation_and_says_why():
    reason = region_rejection(misfit(), DOMAINS)
    assert reason == (
        "its timing relates the action to its reference with before or "
        "out_of_order_with, not after"
    )
    fine = region("out_of_order", timing=timing(ref="CA-2", relation="before"))
    assert region_rejection(fine, DOMAINS) is None
    kept, rejected = apply_region_gates((misfit(), fine), DOMAINS, Reply(action="CA-1"))
    assert kept == (fine,)
    assert [r.label for r in rejected] == ["regions[0] (out_of_order)"]


def test_a_misfit_relation_on_every_attempt_keeps_the_other_regions():
    bad = judgement("CA-1", (region("not_provided"), misfit()))
    key = "stage4_judge_action|CA-1|"
    acquirer = FakeAcquirer(replies({key: [bad, bad, bad]}))
    snap = run_stage(acquirer, snap=frozen(), limits=DEFAULT_LIMITS).snapshot
    question = next(
        q
        for q in snap.questions
        if q.key.action == "stage4_judge_action" and q.key.subject == "CA-1"
    )
    assert question.status == "answered"
    assert [u.type for u in snap.ucas if u.action == "CA-1"] == ["not_provided"]
    notes = [f for f in snap.findings if f.rule == "uca.gate_rejected"]
    assert any("not after" in f.message for f in notes)
