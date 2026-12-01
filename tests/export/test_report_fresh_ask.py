"""Tests that report.md names the questions that were asked again.

A question that had its fresh ask has attempts one past the correction bound of
the run's budgets. The report lists those questions with their final status, and
a run with none has no such group.
"""

import pytest
from contract.builders import payments_complete

from asago_stpa.export.report import render_report
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.ledger import Budgets, Question, QuestionKey, QuestionStatus

LABEL = "Asked again after invalid replies"


def _entry(subject: str, status: QuestionStatus, attempts: int) -> Question:
    return Question(
        key=QuestionKey(action="assess_context_knowledge", subject=subject),
        status=status,
        deps=QuestionDeps(),
        subjects=(subject,),
        template_hash="h",
        attempts=attempts,
    )


def _with(*questions: Question, bound: int = 2) -> AnalysisBundle:
    bundle = payments_complete()
    run = bundle.run.model_copy(update={"budgets": Budgets(max_corrections=bound)})
    snap = bundle.snapshot.model_copy(update={"questions": questions})
    return bundle.model_copy(update={"run": run, "snapshot": snap})


def _group(report: str) -> list[str]:
    section = report.split("## Conflicts and blocked work\n", 1)[1].split("\n## ", 1)[0]
    lines = section.split("\n\n")
    held = [i for i, x in enumerate(lines) if x.startswith(LABEL)]
    assert len(held) == 1
    return lines[held[0] + 1].splitlines()


def test_the_questions_asked_again_are_listed_with_their_status_and_a_count():
    report = render_report(
        _with(
            _entry("S1", "answered", 3),
            _entry("S2", "unknown", 3),
            _entry("S3", "answered", 2),
            _entry("S4", "answered", 0),
        )
    )
    assert f"{LABEL} (2):" in report
    assert _group(report) == [
        "- assess_context_knowledge|S1| (answered)",
        "- assess_context_knowledge|S2| (unknown)",
    ]


@pytest.mark.parametrize(("bound", "attempts"), [(0, 1), (1, 2), (3, 4), (5, 6)])
def test_the_mark_is_one_past_the_bound_of_the_run(bound, attempts):
    below = _entry("S1", "answered", attempts - 1)
    mark = _entry("S2", "answered", attempts)
    report = render_report(_with(below, mark, bound=bound))
    assert _group(report) == ["- assess_context_knowledge|S2| (answered)"]


def test_the_group_comes_after_the_work_groups_and_before_the_handoff():
    report = render_report(_with(_entry("S1", "answered", 3)))
    assert report.index("Unfinished questions:") < report.index(LABEL)
    assert report.index(LABEL) < report.index("Withheld from the handoff:")


@pytest.mark.parametrize("attempts", [0, 1, 2])
def test_a_run_with_no_question_asked_again_has_no_such_group(attempts):
    bundle = _with(_entry("S1", "answered", attempts), _entry("S2", "unknown", 2))
    assert LABEL not in render_report(bundle)


def test_a_report_that_asked_nothing_again_is_the_report_it_always_was():
    plain = payments_complete()
    assert LABEL not in render_report(plain)
    assert render_report(
        _with(bound=2).model_copy(update={"snapshot": plain.snapshot})
    ) == (render_report(plain))
