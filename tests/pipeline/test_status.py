from helpers import snapshot

from asago_stpa.logic.claim_state import find_conflicts
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.claims import Claim, ClaimScope, DecisionRuleValue
from asago_stpa.model.ledger import DeterministicRun, Question, QuestionKey
from asago_stpa.model.snapshot import with_added
from asago_stpa.pipeline.status import (
    completed_stages,
    coverage_rows,
    marker_action,
    run_status_of,
)


def marker(stage: int) -> DeterministicRun:
    return DeterministicRun(
        id=f"DR-{stage}",
        action=marker_action(stage),
        subject="",
        deps=QuestionDeps(),
        input_digest="d",
        outcome="no_output",
        outputs=(),
        findings=(),
    )


def question(
    status: str, action: str = "stage1_purpose", subject: str = "s"
) -> Question:
    return Question(
        key=QuestionKey(action=action, subject=subject),
        status=status,
        deps=QuestionDeps(),
        subjects=(),
        template_hash="h",
    )


def finished(*questions: Question):
    markers = tuple(marker(n) for n in range(1, 6))
    return snapshot().model_copy(
        update={"deterministic_runs": markers, "questions": questions}
    )


def test_an_unrun_snapshot_is_incomplete():
    assert run_status_of(snapshot()) == "incomplete"


def test_completed_stages_read_the_markers():
    snap = snapshot().model_copy(update={"deterministic_runs": (marker(1), marker(3))})
    assert completed_stages(snap) == frozenset({1, 3})


def test_a_missing_final_marker_is_incomplete():
    snap = finished().model_copy(update={"deterministic_runs": (marker(1), marker(2))})
    assert run_status_of(snap) == "incomplete"


def test_all_answered_is_closed():
    assert (
        run_status_of(
            finished(question("answered"), question("not_applicable", subject="t"))
        )
        == "closed"
    )


def test_an_unknown_question_closes_with_unknowns():
    assert (
        run_status_of(finished(question("answered"), question("unknown", subject="t")))
        == "closed_with_unknowns"
    )
    assert run_status_of(finished(question("not_assessable"))) == "closed_with_unknowns"


def test_an_unfinished_question_is_incomplete():
    for status in ("open", "stale", "blocked_conflict", "deferred", "scheduled"):
        assert run_status_of(finished(question(status))) == "incomplete"


def test_a_scheduled_question_that_something_discharged_is_finished():
    done = question("scheduled").model_copy(update={"discharged_by": "x|y|"})
    assert run_status_of(finished(done)) == "closed"


def test_a_spent_budget_is_incomplete():
    snap = finished().model_copy(update={"budget_exhausted": True})
    assert run_status_of(snap) == "incomplete"


def test_coverage_rows_count_questions_per_family_and_runs_per_action():
    snap = finished(
        question("answered", "stage2_review_structure"),
        question("unknown", "stage1_purpose"),
        question("answered", "stage1_purpose", "t"),
    )
    rows = coverage_rows(snap)
    assert [(r.action, r.kind) for r in rows[:2]] == [
        ("stage1_purpose", "judgement"),
        ("stage2_review_structure", "judgement"),
    ]
    assert rows[0].counts == (("answered", 1), ("unknown", 1))
    assert rows[2].action == "stage1_freeze" and rows[2].kind == "deterministic"
    assert rows[2].counts == (("runs", 1), ("produced", 0), ("no_output", 1))
    assert len(rows) == 2 + 5


def _claim(number, outcome):
    return Claim(
        id=f"CL-{number}",
        subject="B-1",
        attribute="decision_rule",
        scope=ClaimScope(items=frozenset({"pay"})),
        polarity="asserts",
        value=DecisionRuleValue(kind="decision_rule", outcome=outcome),
        basis="assumption",
        evidence=(),
        rationale="test",
    )


def test_only_the_markers_of_the_five_stages_count_as_completed():
    zero = marker(1).model_copy(update={"id": "DR-0", "action": marker_action(0)})
    six = marker(1).model_copy(update={"id": "DR-6", "action": marker_action(6)})
    snap = snapshot().model_copy(update={"deterministic_runs": (zero, six)})
    assert completed_stages(snap) == frozenset()
    assert completed_stages(finished()) == frozenset({1, 2, 3, 4, 5})


def test_an_open_claim_conflict_alone_makes_a_finished_run_incomplete():
    assert run_status_of(finished()) == "closed"
    held = with_added(finished(), _claim(1, "issue"), _claim(2, "withhold"))
    held = with_added(held, *find_conflicts(held))
    assert held.claim_conflicts
    assert run_status_of(held) == "incomplete"
