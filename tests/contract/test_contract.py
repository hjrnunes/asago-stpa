"""Contract tests: the published fixtures match the schema and their builders."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from asago_stpa.export.schema import schema_bytes
from asago_stpa.model.base import Placeholder, references
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.snapshot import all_records, find
from contract.builders import (
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)

FIXTURES = Path("tests/fixtures/analysis")
CASES = [
    ("payments-complete", "complete", "closed_with_unknowns"),
    ("payments-partial", "partial", "incomplete"),
    ("payments-blocked", "blocked", "incomplete"),
    ("empty-complete", "blocked", "closed"),
]
BUILDERS = (payments_complete, payments_partial, payments_blocked, empty_complete)


@pytest.mark.parametrize("name,status,run_status", CASES)
def test_fixtures_validate_and_round_trip(name, status, run_status):
    data = json.loads((FIXTURES / f"{name}.json").read_text())
    schema = json.loads(Path("schema/stpa-analysis-v1.schema.json").read_text())
    Draft202012Validator(schema).validate(data)
    bundle = AnalysisBundle.model_validate(data)
    assert bundle.schema_version == "stpa-analysis-v1"
    assert (bundle.handoff.status, bundle.run.status) == (status, run_status)
    assert bundle.out_of_scope == (
        "Scheming or deliberately subversive model behaviour is out of scope.",
    )


def test_blocked_and_empty_offer_nothing():
    blocked = AnalysisBundle.model_validate_json(
        (FIXTURES / "payments-blocked.json").read_text()
    )
    empty = AnalysisBundle.model_validate_json(
        (FIXTURES / "empty-complete.json").read_text()
    )
    assert blocked.handoff.agent_testable_scenarios == ()
    assert empty.handoff.agent_testable_scenarios == ()
    assert empty.snapshot.loss_scenarios == () and empty.unavailable == ()


def test_scenario_facts_are_per_seed():
    facts = {f.loss_scenario: f for f in payments_complete().handoff.scenario_facts}
    assert [s.uca_occurs for s in facts["LS-3"].seeds] == [False]
    assert (
        facts["LS-1"].adversarial is True
        and facts["LS-1"].seeds[0].causal_category == "inadequate_information"
    )


@pytest.mark.parametrize("builder", BUILDERS)
def test_scenario_facts_list_every_placeholder_of_their_seeds(builder):
    bundle = builder()
    seeds = {seed.id: seed for seed in bundle.snapshot.seeds}
    scenarios = {item.id: item for item in bundle.snapshot.loss_scenarios}
    for facts in bundle.handoff.scenario_facts:
        open_links = {
            part.missing
            for seed_id in scenarios[facts.loss_scenario].seeds
            for part in (seeds[seed_id].flows, seeds[seed_id].path)
            if isinstance(part, Placeholder)
        }
        assert open_links, facts.loss_scenario
        assert facts.placeholders == tuple(sorted(open_links)), facts.loss_scenario


def test_scenario_facts_name_both_open_links_of_the_payments_seeds():
    for facts in payments_complete().handoff.scenario_facts:
        assert facts.placeholders == (
            "the flows the decision read",
            "the path the action took",
        )


def test_labels_resolve_to_ids():
    labels = json.loads((FIXTURES / "labels.json").read_text())
    assert labels["payments-partial"]["mixed_requirement"] == "REQ-3"
    partial = payments_partial()
    assert "REQ-3" in {i.id for i in partial.handoff.ineligible}


def test_both_schema_copies_are_identical():
    assert (
        Path("schema/stpa-analysis-v1.schema.json").read_bytes()
        == Path("src/asago_stpa/schema/stpa-analysis-v1.schema.json").read_bytes()
        == schema_bytes()
    )


def test_generated_files_are_current():
    completed = subprocess.run(
        [sys.executable, "scripts/gen_contract.py", "--check"], capture_output=True
    )
    assert completed.returncode == 0


def test_blocked_builder_agrees_with_its_fixture():
    blocked = payments_blocked()
    assert blocked.handoff.status == "blocked" and blocked.handoff.requirements == ()
    complete = payments_complete()
    assert complete.handoff.status == "complete"
    partial = payments_partial()
    assert partial.handoff.status == "partial"
    empty = empty_complete()
    assert empty.handoff.status == "blocked"
    assert empty.handoff.agent_testable_scenarios == ()


@pytest.mark.parametrize("builder", BUILDERS)
def test_every_reference_of_every_record_resolves(builder):
    snapshot = builder().snapshot
    risk_ids = {risk.risk_id for risk in snapshot.input.risks}
    for record in all_records(snapshot):
        for path, target in references(record):
            resolved = find(snapshot, target) is not None or target in risk_ids
            assert resolved, f"{record.id}.{path} names {target}, which no table holds"


@pytest.mark.parametrize("builder", BUILDERS)
def test_every_question_subject_resolves(builder):
    snapshot = builder().snapshot
    held = {record.id for record in all_records(snapshot)}
    held |= {risk.risk_id for risk in snapshot.input.risks}
    for question in snapshot.questions:
        for _, target in references(question):
            assert target in held, f"{question.key.text()} names {target}"


@pytest.mark.parametrize("builder", BUILDERS)
def test_the_risk_question_is_asked_once_per_risk(builder):
    snapshot = builder().snapshot
    asked = [
        question
        for question in snapshot.questions
        if question.key.action == "relate_risks_to_losses"
    ]
    assert [q.key.subject for q in asked] == [r.risk_id for r in snapshot.input.risks]
    assert [q.subjects for q in asked] == [(q.key.subject,) for q in asked]


def test_empty_fixture_regions_are_all_excluded():
    empty = AnalysisBundle.model_validate_json(
        (FIXTURES / "empty-complete.json").read_text()
    )
    judgements = empty.snapshot.region_judgements
    assert judgements, "the empty fixture holds no region judgement"
    tables = {table.id for table in empty.snapshot.context_tables}
    for judgement in judgements:
        assert judgement.verdict == "excluded", f"{judgement.id} is not excluded"
        assert judgement.table in tables, f"{judgement.id} cites no held table"
