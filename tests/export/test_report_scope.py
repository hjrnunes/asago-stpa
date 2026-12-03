"""Tests for the sections of the report that show the scope and the input risks."""

from contract.builders import payments_complete

from asago_stpa.export.report import render_report
from asago_stpa.model.bundle import RiskSummary
from asago_stpa.model.findings import Finding
from asago_stpa.model.snapshot import with_added


def _section(report: str, title: str) -> str:
    raw = report.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]
    _, _, rest = raw.lstrip("\n").partition("\n\n")
    return rest


def _feedback(number: int, *entities: str) -> Finding:
    return Finding(
        id=f"FND-{number}",
        rule="structure.feedback_undocumented",
        kind="coverage_gap",
        severity="warning",
        subjects=entities,
        status="open",
        message=f"No feedback is documented for {entities[0]}.",
    )


def _with_scope(bundle, entity: str, scope: str):
    scopes = tuple(
        s.model_copy(update={"scope": scope}) if s.entity == entity else s
        for s in bundle.snapshot.entity_scopes
    )
    snap = bundle.snapshot.model_copy(update={"entity_scopes": scopes})
    return bundle.model_copy(update={"snapshot": snap})


def test_the_scope_audit_lists_each_entity_and_action_with_its_reason():
    audit = _section(render_report(payments_complete()), "Scope audit")
    assert "- E-2 (assistant): system_under_test. The assistant is the agent" in audit
    assert "- E-1 (owner): environment. It surrounds the agent." in audit
    assert "- CA-1 (pay_invoice): under_test. The assistant issues it." in audit
    assert "Causal categories left without a cause:" in audit
    assert "UCA-1 controlled_process: not applicable." in audit


def test_the_input_risks_section_names_who_tests_and_who_is_only_motivated():
    rows = (
        RiskSummary(
            risk="R1",
            tested_by=("FAC-1",),
            motivated_by=("FAC-1", "FAC-2"),
            untested=False,
        ),
        RiskSummary(risk="R2", tested_by=(), motivated_by=(), untested=True),
    )
    bundle = payments_complete().model_copy(update={"risk_summary": rows})
    section = _section(render_report(bundle), "Input risks")
    assert "- R1: tested by FAC-1; motivated only by FAC-2." in section
    assert "- R2: tested by no factor." in section


def test_a_feedback_gap_about_an_outside_entity_is_counted_not_listed():
    bundle = _with_scope(payments_complete(), "E-3", "outside_scope")
    snap = with_added(
        bundle.snapshot, _feedback(1, "E-3"), _feedback(2, "E-3"), _feedback(3, "E-2")
    )
    report = render_report(bundle.model_copy(update={"snapshot": snap}))
    findings = _section(report, "Findings by rule")
    assert "No feedback is documented for E-2." in findings
    assert "No feedback is documented for E-3." not in findings
    assert "2 feedback gaps about entities outside the scope are not listed" in findings


def test_a_gap_naming_an_outside_and_a_live_entity_stays_listed():
    bundle = _with_scope(payments_complete(), "E-3", "outside_scope")
    snap = with_added(bundle.snapshot, _feedback(1, "E-3", "E-2"))
    report = render_report(bundle.model_copy(update={"snapshot": snap}))
    findings = _section(report, "Findings by rule")
    assert "No feedback is documented for E-3." in findings
    assert "not listed here" not in findings
