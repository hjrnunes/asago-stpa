"""Tests for the plain-language report additions: preface, section guides,
plain finding rule meanings, plain unanswered questions, plain UCA layout and
the standalone re-render script."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from contract.builders import payments_complete
from logic.logic_helpers import defaults_for, finding_record, uca

from asago_stpa.export.plain import (
    ADVICE_TEXT,
    PREFACE,
    RULE_BY_NAME,
    RULE_PLAIN,
    SECTION_GUIDES,
    TASKS,
)
from asago_stpa.export.report import SECTIONS, render_report
from asago_stpa.model.base import ProvenanceRef, QuestionDeps, cube
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.findings import RULES
from asago_stpa.model.ledger import (
    IDENTICAL_FAILURE,
    INVALID_AFTER_CORRECTIONS,
    Answer,
    Question,
    QuestionKey,
)
from asago_stpa.model.snapshot import get, with_added, with_replaced
from asago_stpa.model.structure import Param
from asago_stpa.pipeline.schemas import STAGE_SCHEMAS

ROOT = Path(__file__).resolve().parents[2]
RENDER_SCRIPT = ROOT / "scripts" / "render_report.py"


def _section(report: str, title: str) -> str:
    return report.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]


def _on(bundle: AnalysisBundle, **tables: tuple) -> AnalysisBundle:
    return bundle.model_copy(
        update={"snapshot": bundle.snapshot.model_copy(update=tables)}
    )


# Completeness of the plain-language tables.


def test_every_finding_rule_has_one_plain_meaning_and_valid_advice():
    expected = {r.name for r in RULES}
    listed = [r.rule for r in RULE_PLAIN]
    assert len(listed) == len(set(listed))
    assert set(listed) == expected
    for entry in RULE_PLAIN:
        assert entry.meaning.strip()
        assert entry.advice in ADVICE_TEXT


def test_every_stage_call_family_has_a_plain_task_description():
    families = {name for name, _ in STAGE_SCHEMAS}
    assert set(TASKS) == families
    for task in TASKS.values():
        assert task.asked.strip()
        assert task.effect.strip()


def test_every_report_section_has_a_guide_and_the_preface_defines_key_terms():
    report = render_report(payments_complete())
    assert len(SECTION_GUIDES) == len(SECTIONS)
    for line in PREFACE:
        if line:
            assert line in report
    for title, guide in SECTION_GUIDES.items():
        section = _section(report, title)
        assert f"*{guide}*" in section


# Plain UCA layout.


@pytest.mark.parametrize(
    ("uca_type", "expected"),
    [
        ("not_provided", "unsafe if not done"),
        ("provided", "unsafe if done"),
        ("too_early", "too early"),
        ("too_late", "too late"),
        ("out_of_order", "out of order"),
        ("stopped_too_soon", "stopped too soon"),
        ("applied_too_long", "applied too long"),
    ],
)
def test_every_uca_type_renders_in_plain_words(uca_type: str, expected: str):
    item = uca(
        uca_type,
        id="UCA-9",
        from_judgements=(),
        statement="Formal sentence.",
        **defaults_for(uca_type),
    )
    bundle = payments_complete()
    report = render_report(
        bundle.model_copy(update={"snapshot": with_added(bundle.snapshot, item)})
    )
    section = _section(report, "UCAs per control action")
    assert f"- **UCA-9**: {expected}, `pay_invoice` (vulnerabilities: V-1)" in section
    assert "  - Formal statement: Formal sentence." in section


@pytest.mark.parametrize(
    ("param", "phrase"),
    [
        ("wrong_direction", "with the wrong invoice id"),
        ("excessive", "with invoice id too large"),
        ("insufficient", "with invoice id too small"),
        ("other_mode", "with other mode invoice id"),
    ],
)
def test_parameter_deviation_names_the_sole_action_parameter(param: str, phrase: str):
    item = uca(
        "provided",
        id="UCA-9",
        parameter=param,
        from_judgements=(),
        statement="Formal parameter sentence.",
    )
    bundle = payments_complete()
    ca = get(bundle.snapshot, "CA-1").model_copy(
        update={"rev": 1, "params": (Param(name="invoice_id", tool_arg=None),)}
    )
    snap = with_added(with_replaced(bundle.snapshot, ca), item)
    section = _section(
        render_report(bundle.model_copy(update={"snapshot": snap})),
        "UCAs per control action",
    )
    assert (
        f"- **UCA-9**: unsafe with a wrong value: `pay_invoice` "
        f"{phrase} (vulnerabilities: V-1)"
    ) in section


def test_parameter_uca_uses_stage4_answer_parameter_names_and_falls_back():
    ans = Answer(
        id="ANS-99",
        question=QuestionKey(action="stage4_judge_action", subject="CA-1"),
        request_id="REQ-99",
        content_digest="d",
        payload_json=json.dumps(
            {
                "regions": [
                    {"parameter": "wrong_direction", "parameter_name": "account_id"},
                    {"parameter": "wrong_direction", "parameter_name": "currency_code"},
                    {"parameter": "excessive", "parameter_name": "amount"},
                ]
            }
        ),
        premises=QuestionDeps(),
    )
    named = uca(
        "provided",
        id="UCA-9",
        parameter="wrong_direction",
        derived_from=(ProvenanceRef(kind="answer", ref="ANS-99", rev=0),),
        from_judgements=(),
    )
    fallback = uca(
        "provided",
        id="UCA-10",
        parameter="wrong_direction",
        from_judgements=(),
    )
    bundle = payments_complete()
    ca = get(bundle.snapshot, "CA-1").model_copy(update={"rev": 1, "params": ()})
    snap = with_added(with_replaced(bundle.snapshot, ca), ans, named, fallback)
    section = _section(
        render_report(bundle.model_copy(update={"snapshot": snap})),
        "UCAs per control action",
    )
    assert (
        "- **UCA-9**: unsafe with a wrong value: `pay_invoice` "
        "with the wrong account id and currency code (vulnerabilities: V-1)"
    ) in section
    assert (
        "- **UCA-10**: unsafe with a wrong value: `pay_invoice` "
        "with the wrong parameter (vulnerabilities: V-1)"
    ) in section


def test_uca_context_lists_variables_with_or_joined_values_and_handles_empty_context():
    multi = uca(
        "not_provided",
        id="UCA-9",
        context=cube({"X-1": ["alpha", "beta"], "X-99": ["single"]}),
        qualified_by=("X-2",),
        vulnerabilities=(),
        from_judgements=(),
        statement="Formal multi.",
    )
    uncond = uca(
        "not_provided",
        id="UCA-10",
        context=(),
        from_judgements=(),
        statement="Formal unconditional.",
    )
    bundle = payments_complete()
    report = render_report(
        bundle.model_copy(
            update={"snapshot": with_added(bundle.snapshot, multi, uncond)}
        )
    )
    section = _section(report, "UCAs per control action")
    assert "- **UCA-9**: unsafe if not done, `pay_invoice`" in section
    assert "    - delegation state: alpha or beta" in section
    assert "    - X-99: single" in section
    assert "  - Regardless of: supplier names on the list" in section
    assert (
        "- **UCA-10**: unsafe if not done, `pay_invoice` (vulnerabilities: V-1)"
        in section
    )
    assert "  - When: any context" in section


# Plain findings by rule.


@pytest.mark.parametrize(
    ("rule", "expected_advice"),
    [
        ("claim.reanchored", ADVICE_TEXT["skip"]),
        ("structure.review_note", ADVICE_TEXT["look"]),
        ("uca.unconditional_claimed", ADVICE_TEXT["look"]),
        ("coordination.models_inconsistent", ADVICE_TEXT["act"]),
    ],
)
def test_finding_group_shows_plain_meaning_code_rule_and_reviewer_hint(
    rule: str, expected_advice: str
):
    finding = finding_record("FND-9", rule=rule)
    bundle = payments_complete()
    report = render_report(
        bundle.model_copy(update={"snapshot": with_added(bundle.snapshot, finding)})
    )
    section = _section(report, "Findings by rule")
    meaning = RULE_BY_NAME[rule].meaning
    assert f"**{meaning}** (`{rule}`, {finding.kind})" in section
    assert f"*{expected_advice}*" in section


# Plain questions to resolve.


def _q(action: str, subject: str, status: str, reason: str | None) -> Question:
    return Question(
        key=QuestionKey(action=action, subject=subject, scope=""),
        status=status,
        deps=QuestionDeps(),
        subjects=(subject,) if subject else (),
        template_hash="h",
        reason=reason,
    )


def test_questions_to_resolve_renders_plain_sentences_for_each_unknown_case():
    qs = (
        _q(
            "stage5_uca_analysis",
            "UCA-17",
            "unknown",
            f"{INVALID_AFTER_CORRECTIONS}: actor_ref missing",
        ),
        _q("stage4_judge_action", "CA-1", "unknown", INVALID_AFTER_CORRECTIONS),
        _q("stage3_process_model", "E-2", "unknown", IDENTICAL_FAILURE),
        _q("stage1_purpose", "doc-use-case", "not_assessable", None),
        _q("custom_action", "", "unknown", "custom detail"),
    )
    section = _section(
        render_report(_on(payments_complete(), questions=qs)), "Questions to resolve"
    )
    assert (
        "- Asked to explain why UCA-17 could happen and to derive requirements. "
        "Ended unknown because the model's reply stayed invalid after corrections. "
        "As a result, UCA-17 has no loss scenarios or requirements. "
        "(detail: actor_ref missing; key `stage5_uca_analysis|UCA-17|`, unknown)"
    ) in section
    assert (
        "- Asked to judge when CA-1 is unsafe. Ended unknown because the model's "
        "reply stayed invalid after corrections. As a result, CA-1 has no UCAs "
        "from this judgement. (key `stage4_judge_action|CA-1|`, unknown)"
    ) in section
    assert (
        "- Asked to describe what the controller believes about E-2. Ended unknown "
        "because the model repeated the same invalid reply. As a result, the "
        "controller's beliefs about E-2 are not recorded. "
        "(key `stage3_process_model|E-2|`, unknown)"
    ) in section
    assert (
        "- Asked to set the purpose (losses, vulnerabilities and constraints) for "
        "doc-use-case. Ended not assessable because the sources do not give enough "
        "to judge. As a result, the analysis has no losses, vulnerabilities or "
        "constraints from doc-use-case. (key `stage1_purpose|doc-use-case|`, "
        "not_assessable)"
    ) in section
    assert (
        "- Asked to run custom_action. Ended unknown because no usable answer was "
        "recorded. As a result, that step produced no result. "
        "(detail: custom detail; key `custom_action||`, unknown)"
    ) in section


# Re-render script.


def test_render_report_script_matches_render_report_to_file_and_stdout(tmp_path: Path):
    bundle = payments_complete()
    src = tmp_path / "analysis.json"
    out = tmp_path / "report.md"
    src.write_text(json.dumps(bundle.model_dump(mode="json")), encoding="utf-8")
    expected = render_report(bundle)

    to_file = subprocess.run(
        [sys.executable, str(RENDER_SCRIPT), str(src), "-o", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert to_file.returncode == 0
    assert out.read_text(encoding="utf-8") == expected

    to_stdout = subprocess.run(
        [sys.executable, str(RENDER_SCRIPT), str(src)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert to_stdout.returncode == 0
    assert to_stdout.stdout == expected
