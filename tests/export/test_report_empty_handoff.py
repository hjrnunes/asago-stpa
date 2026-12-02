"""Tests for the lines of the report Status that say where an analysis stopped
when its handoff offers nothing."""

from typing import get_args

import pytest
from contract.builders import empty_complete, payments_complete

from asago_stpa.export.report import FUNNEL_STAGES, render_report
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.bundle import AnalysisBundle, CoverageRow, RiskBranch
from asago_stpa.model.ledger import Question, QuestionKey, QuestionStatus

REACH = "- The furthest stage any branch reached is"
UNKNOWN = "- Questions that ended not_assessable:"
ACTION = "- The first action with no answered question is"


def _status(bundle: AnalysisBundle) -> list[str]:
    report = render_report(bundle)
    section = report.split("## Status\n", 1)[1].split("\n## ", 1)[0]
    _, _, body = section.lstrip("\n").partition("\n\n")
    return body.strip().splitlines()


def _question(
    status: QuestionStatus,
    subject: str,
    *,
    action: str = "check_things",
    discharged_by: str | None = None,
) -> Question:
    return Question(
        key=QuestionKey(action=action, subject=subject, scope=""),
        status=status,
        deps=QuestionDeps(),
        subjects=(subject,),
        template_hash="hash",
        discharged_by=discharged_by,
    )


def _branch(stage: str, index: int) -> RiskBranch:
    return RiskBranch(
        risk_id=f"RA{index}", path=(f"RA{index}",), stage=stage, status="open"
    )


def _shaped(
    *,
    questions: tuple[Question, ...] = (),
    funnel: tuple[RiskBranch, ...] = (),
    coverage: tuple[CoverageRow, ...] = (),
) -> AnalysisBundle:
    """The empty bundle with these questions, funnel rows and coverage rows."""
    base = empty_complete()
    return base.model_copy(
        update={
            "snapshot": base.snapshot.model_copy(update={"questions": questions}),
            "funnel": funnel,
            "coverage": coverage,
        }
    )


def _row(action: str, *counts: tuple[str, int]) -> CoverageRow:
    return CoverageRow(action=action, kind="judgement", counts=counts)


def _stuck_at_loss() -> AnalysisBundle:
    """A run that ends as a live run once did: every branch stops at the loss,
    and the vulnerability questions all end not_assessable."""
    return _shaped(
        questions=tuple(
            _question("not_assessable", f"R-{n}", action="identify_vulnerabilities")
            for n in range(7)
        ),
        funnel=tuple(_branch("loss", n) for n in range(6)),
        coverage=(
            _row("define_scope", ("answered", 1)),
            _row("identify_vulnerabilities", ("not_assessable", 7)),
            _row("derive_system_constraints"),
        ),
    )


def test_the_stages_are_those_of_a_funnel_branch_in_order():
    assert FUNNEL_STAGES == get_args(RiskBranch.model_fields["stage"].annotation)


def test_a_run_stuck_at_the_loss_stage_says_where_it_stopped():
    status = _status(_stuck_at_loss())
    assert status[6:] == [
        "- The furthest stage any branch reached is `loss`: "
        "6 of 6 funnel branches ended there.",
        "- Questions that ended not_assessable: 7; unknown: 0 "
        "(listed under Questions to resolve).",
        "- The first action with no answered question is "
        "`identify_vulnerabilities` (7 not_assessable).",
    ]


def test_an_empty_funnel_says_that_no_risk_reached_any_stage():
    status = _status(_shaped())
    assert "- The funnel holds no branch, so no risk reached any stage." in status
    assert not [line for line in status if line.startswith(REACH)]


def test_one_branch_is_not_pluralised():
    status = _status(_shaped(funnel=(_branch("uca", 1),)))
    assert f"{REACH} `uca`: 1 of 1 funnel branch ended there." in status


def test_the_furthest_stage_is_the_latest_one_in_funnel_order():
    funnel = (
        _branch("requirement", 1),
        _branch("loss", 2),
        _branch("loss_scenario", 3),
        _branch("uca", 4),
        _branch("requirement", 5),
    )
    status = _status(_shaped(funnel=funnel))
    assert f"{REACH} `requirement`: 2 of 5 funnel branches ended there." in status


@pytest.mark.parametrize("stage", FUNNEL_STAGES)
def test_each_stage_is_ranked_above_the_one_before_it(stage):
    earlier = FUNNEL_STAGES[: FUNNEL_STAGES.index(stage)]
    funnel = (*(_branch(s, n) for n, s in enumerate(earlier)), _branch(stage, 9))
    status = _status(_shaped(funnel=funnel))
    assert f"{REACH} `{stage}`: 1 of {len(funnel)}" in "\n".join(status)


def test_the_counts_tell_unknown_from_not_assessable():
    questions = (
        _question("unknown", "a"),
        _question("unknown", "b"),
        _question("not_assessable", "c"),
        _question("answered", "d"),
        _question("not_applicable", "e"),
    )
    status = _status(_shaped(questions=questions))
    assert f"{UNKNOWN} 1; unknown: 2 (listed under Questions to resolve)." in status


def test_a_question_that_another_discharged_is_not_counted():
    questions = (
        _question("unknown", "a"),
        _question("unknown", "b", discharged_by="check_things|a|"),
    )
    status = _status(_shaped(questions=questions))
    assert f"{UNKNOWN} 0; unknown: 1 (listed under Questions to resolve)." in status


def test_no_unknown_question_gives_zero_counts_and_no_action_line():
    status = _status(_shaped(questions=(_question("answered", "a"),)))
    assert f"{UNKNOWN} 0; unknown: 0 (listed under Questions to resolve)." in status
    assert not [line for line in status if line.startswith(ACTION)]


def test_the_action_line_names_the_first_action_that_got_no_answer():
    coverage = (
        _row("first", ("answered", 2), ("unknown", 1)),
        _row("second", ("not_applicable", 3)),
        _row("third", ("unknown", 2), ("not_assessable", 1), ("not_applicable", 1)),
        _row("fourth", ("not_assessable", 4)),
    )
    status = _status(_shaped(coverage=coverage))
    assert f"{ACTION} `third` (2 unknown, 1 not_assessable)." in status
    assert len([line for line in status if line.startswith(ACTION)]) == 1


def test_a_deterministic_row_is_never_the_action_that_got_no_answer():
    check = CoverageRow(
        action="check_things",
        kind="deterministic",
        counts=(("runs", 1), ("produced", 0), ("no_output", 1)),
    )
    status = _status(_shaped(coverage=(check,)))
    assert not [line for line in status if line.startswith(ACTION)]


def test_a_handoff_that_offers_something_gets_none_of_the_lines():
    status = _status(payments_complete())
    assert len(status) == 5
    assert not [line for line in status if line.startswith((REACH, UNKNOWN, ACTION))]


def test_the_lines_come_in_a_fixed_order_after_the_handoff_sentence():
    assert _status(_stuck_at_loss()) == _status(_stuck_at_loss())
    kinds = [line.split(":")[0] for line in _status(_stuck_at_loss())[5:]]
    assert kinds[0].startswith("- The handoff offers no loss scenario")
    assert len(kinds) == 4
