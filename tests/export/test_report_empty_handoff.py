"""Tests for the lines of the report Status that say where an analysis stopped
when its handoff offers nothing."""

from contract.builders import empty_complete, payments_complete

from asago_stpa.export.report import render_report
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.bundle import AnalysisBundle, CoverageRow, RiskSummary
from asago_stpa.model.ledger import Question, QuestionKey, QuestionStatus

RISKS = "- Input risks that a causal factor tests:"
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


def _risk(name: str, tested_by: tuple[str, ...] = ()) -> RiskSummary:
    return RiskSummary(
        risk=name, tested_by=tested_by, motivated_by=tested_by, untested=not tested_by
    )


def _shaped(
    *,
    questions: tuple[Question, ...] = (),
    risks: tuple[RiskSummary, ...] = (),
    coverage: tuple[CoverageRow, ...] = (),
) -> AnalysisBundle:
    """The empty bundle with these questions, risk rows and coverage rows."""
    base = empty_complete()
    return base.model_copy(
        update={
            "snapshot": base.snapshot.model_copy(update={"questions": questions}),
            "risk_summary": risks,
            "coverage": coverage,
        }
    )


def _row(action: str, *counts: tuple[str, int]) -> CoverageRow:
    return CoverageRow(action=action, kind="judgement", counts=counts)


def _stuck_at_loss() -> AnalysisBundle:
    """A run that ends as a live run once did: no factor tests any risk,
    and the vulnerability questions all end not_assessable."""
    return _shaped(
        questions=tuple(
            _question("not_assessable", f"R-{n}", action="identify_vulnerabilities")
            for n in range(7)
        ),
        risks=(_risk("R1"), _risk("R2")),
        coverage=(
            _row("define_scope", ("answered", 1)),
            _row("identify_vulnerabilities", ("not_assessable", 7)),
            _row("derive_system_constraints"),
        ),
    )


def test_a_run_stuck_at_the_loss_stage_says_where_it_stopped():
    status = _status(_stuck_at_loss())
    assert status[7:] == [
        f"{RISKS} 0 of 2; no factor tests R1, R2.",
        "- Questions that ended not_assessable: 7; unknown: 0 "
        "(listed under Questions to resolve).",
        "- The first action with no answered question is "
        "`identify_vulnerabilities` (7 not_assessable).",
    ]


def test_a_run_with_no_risk_says_so():
    status = _status(_shaped())
    assert "- The analysis holds no input risk." in status
    assert not [line for line in status if line.startswith(RISKS)]


def test_a_tested_risk_is_counted_and_not_named():
    risks = (_risk("R1", ("FAC-1",)), _risk("R2"))
    status = _status(_shaped(risks=risks))
    assert f"{RISKS} 1 of 2; no factor tests R2." in status


def test_every_risk_tested_leaves_no_tail():
    status = _status(_shaped(risks=(_risk("R1", ("FAC-1",)),)))
    assert f"{RISKS} 1 of 1." in status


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
    assert len(status) == 6
    assert not [line for line in status if line.startswith((RISKS, UNKNOWN, ACTION))]


def test_the_lines_come_in_a_fixed_order_after_the_handoff_sentence():
    assert _status(_stuck_at_loss()) == _status(_stuck_at_loss())
    kinds = [line.split(":")[0] for line in _status(_stuck_at_loss())[6:]]
    assert kinds[0].startswith("- The handoff offers no loss scenario")
    assert len(kinds) == 4
