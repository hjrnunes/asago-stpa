"""Tests for a new assessment of what the controller knows replacing the one before.

An assessment of a pair of an unsafe control action and a variable is asked again
when what it read changes. The new assessment is the one that stands: the finding
that the assessment before caused goes stale, and the next check reads the new
one. The assessment of another pair stays as it is. The answers go through the
engine (`answered`), never by hand.
"""

from answer_helpers import answered
from rerun_helpers import checked, due, open_findings, statuses

from asago_stpa.logic.current import current_assessments

CHECK = "check_context_knowledge"
ASSESS = "assess_context_knowledge"
INADEQUATE = "context.knowledge_inadequate"


def _assessed(snap, subject, verdict):
    """`snap` after the engine applied an assessment of the pair `subject`."""
    return answered(
        snap,
        ASSESS,
        subject,
        beliefs=[],
        flows=[],
        verdict=verdict,
        reason="Judged for the test.",
        spans=[],
    )


def _inadequate(snap):
    """`snap` after the pairs `UCA-1+X-1` and `UCA-1+X-2` were assessed inadequate
    and the check reported both."""
    both = _assessed(
        _assessed(snap, "UCA-1+X-1", "inadequate"), "UCA-1+X-2", "inadequate"
    )
    return checked(both, CHECK)


def _ids(records):
    return [record.id for record in records]


def test_a_new_assessment_replaces_the_one_before_it_for_the_pair(
    pay_snapshot_rendered,
):
    snap = _assessed(_inadequate(pay_snapshot_rendered), "UCA-1+X-1", "adequate")
    assert _ids(snap.context_knowledge) == ["CKA-1", "CKA-2", "CKA-3"]
    assert _ids(current_assessments(snap)) == ["CKA-2", "CKA-3"]


def test_an_adequate_assessment_stales_the_finding_of_the_inadequate_one(
    pay_snapshot_rendered,
):
    snap = _inadequate(pay_snapshot_rendered)
    first, second = open_findings(snap, INADEQUATE)
    assert (first.subjects, second.subjects) == (("UCA-1", "X-1"), ("UCA-1", "X-2"))
    after = _assessed(snap, "UCA-1+X-1", "adequate")
    assert statuses(after)[first.id] == "stale"
    assert statuses(after)[second.id] == "open"


def test_the_check_after_an_adequate_assessment_finds_the_pair_adequate(
    pay_snapshot_rendered,
):
    snap = checked(
        _assessed(_inadequate(pay_snapshot_rendered), "UCA-1+X-1", "adequate"), CHECK
    )
    assert [f.subjects for f in open_findings(snap, INADEQUATE)] == [("UCA-1", "X-2")]
    assert due(snap, CHECK) == ()


def test_an_assessment_that_is_inadequate_again_gives_a_new_finding(
    pay_snapshot_rendered,
):
    snap = _inadequate(pay_snapshot_rendered)
    (before,) = open_findings(snap, INADEQUATE, ("UCA-1", "X-1"))
    again = checked(_assessed(snap, "UCA-1+X-1", "inadequate"), CHECK)
    (held,) = open_findings(again, INADEQUATE, ("UCA-1", "X-1"))
    assert held.id != before.id
    assert statuses(again)[before.id] == "stale"


def test_a_new_assessment_leaves_the_assessment_of_another_pair(pay_snapshot_rendered):
    snap = _assessed(_inadequate(pay_snapshot_rendered), "UCA-1+X-1", "adequate")
    other = [a for a in current_assessments(snap) if a.variable == "X-2"]
    assert [(a.uca, a.verdict) for a in other] == [("UCA-1", "inadequate")]
