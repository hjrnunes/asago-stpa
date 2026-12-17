"""evidence_kind: an enforced verdict needs an implemented mechanism."""

import pytest
from s2_helpers import good_review

from asago_stpa.pipeline.schemas.s2 import ConstraintAssessmentOut
from asago_stpa.pipeline.validators import s2 as rules
from asago_stpa.pipeline.validators import s2_checks as checks
from asago_stpa.pipeline.validators.s2 import Renamed

SERVED = {"CA-1": frozenset({"SC-1a"})}


def verdict(status, kind):
    return ConstraintAssessmentOut(
        constraint_ref="SC-1a",
        action_refs=("CA-1",),
        status=status,
        evidence_kind=kind,
        reason="the action enforces it by a gate",
        spans=("SP-1",),
    )


@pytest.mark.parametrize("kind", ["policy_rule_only", "none"])
def test_enforced_without_an_implemented_mechanism_is_corrected(kind):
    problems = checks.kind_problems((verdict("enforced", kind),))
    assert len(problems) == 1
    assert "SC-1a" in problems[0] and "implemented_mechanism" in problems[0]


def test_enforced_with_an_implemented_mechanism_passes():
    assert checks.kind_problems((verdict("enforced", "implemented_mechanism"),)) == ()
    kept = rules.graded(
        verdict("enforced", "implemented_mechanism"), SERVED, Renamed({})
    )
    assert kept.status == "enforced"


@pytest.mark.parametrize("status", ["no_action", "not_assessable"])
@pytest.mark.parametrize("kind", ["implemented_mechanism", "policy_rule_only", "none"])
def test_other_verdicts_pass_with_any_kind(status, kind):
    assert checks.kind_problems((verdict(status, kind),)) == ()
    assert rules.graded(verdict(status, kind), SERVED, Renamed({})).status == status


def test_the_final_attempt_downgrades_with_the_existing_note():
    graded = rules.graded(verdict("enforced", "policy_rule_only"), SERVED, Renamed({}))
    assert graded.status == "not_assessable"
    assert graded.reason == rules.DOWNGRADED + "the action enforces it by a gate"


def test_review_problems_ask_on_early_attempts_only():
    rev = good_review().model_copy(
        update={"constraint_assessments": (verdict("enforced", "policy_rule_only"),)}
    )
    assert any("implemented_mechanism" in p for p in rules.strict_review_problems(rev))
