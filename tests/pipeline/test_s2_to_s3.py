"""Stage 3 reads what stage 2 writes: the controllers, the responsibilities, the
information flows and the control actions of the payments-tools case."""

import asyncio

import s1_helpers
import s2_helpers
import s3_helpers
from contract.builders import empty_complete
from helpers import FakeAcquirer, budgets

from asago_stpa.export.bundle import build_bundle
from asago_stpa.export.report import render_report
from asago_stpa.logic.eligibility import snapshot_adequacy
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import with_added
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s3_process_models import STAGE as STAGE3
from asago_stpa.pipeline.status import run_status_of
from asago_stpa.pipeline.validators.s1 import Note, findings_of


def after_stage_two():
    return s2_helpers.run2(FakeAcquirer(s2_helpers.replies())).snapshot


def run_three(owner: str):
    stage_two = after_stage_two()
    queues = {**s2_helpers.replies(), **s3_helpers.replies(stage_two)}
    queues[s3_helpers.KEYS["owner"]] = [owner]
    return asyncio.run(
        run_pipeline(
            s1_helpers.payments_snapshot(),
            FakeAcquirer(queues),
            budgets(),
            DEFAULT_LIMITS,
            None,
            (*s2_helpers.STAGES, STAGE3),
        )
    ).snapshot


def test_stage_three_asks_one_process_model_for_each_agent_stage_two_scoped():
    snap = after_stage_two()
    keys = {s3_helpers.KEYS["assistant"]}
    assert {e.id for e in snap.entities if e.kind in ("human", "llm_agent")} == {
        "E-1",
        "E-2",
    }
    done = run_three(s3_helpers.owner_reply().replace('"R-3"', '"R-4"'))
    asked = {
        f"{q.key.action}|{q.key.subject}|{q.key.scope}"
        for q in done.questions
        if q.key.action == s3_helpers.PM
    }
    assert asked == keys
    assert all(q.status == "answered" for q in done.questions)
    assert {r.action for r in done.deterministic_runs} >= {"stage3_freeze"}


def test_an_environment_entity_gets_no_process_model():
    done = run_three(s3_helpers.owner_reply())
    assert not [q for q in done.questions if q.key.subject == "E-1"]


def test_the_two_cadences_of_the_supplier_list_become_one_open_conflict():
    done = run_three(s3_helpers.owner_reply().replace('"R-3"', '"R-4"'))
    (conflict,) = done.claim_conflicts
    assert conflict.attribute == "freshness"
    assert len(conflict.claims) == 2


# A controller whose process model was never obtained.


def stage_three_without_assistant_model():
    queues = {**s2_helpers.replies(), **s3_helpers.replies(after_stage_two())}
    queues[s3_helpers.KEYS["assistant"]] = ["not json"]
    return asyncio.run(
        run_pipeline(
            s1_helpers.payments_snapshot(),
            FakeAcquirer(queues),
            budgets(),
            DEFAULT_LIMITS,
            None,
            (*s2_helpers.STAGES, STAGE3),
        )
    ).snapshot


def test_a_missing_process_model_is_a_finding_that_names_the_controller():
    snap = stage_three_without_assistant_model()
    (gap,) = [f for f in snap.findings if f.rule == "structure.process_model_missing"]
    assert gap.subjects == ("E-2",)
    assert "not obtained" in gap.message
    assert snapshot_adequacy(snap) == "process_model_missing"


def test_a_missing_process_model_blocks_the_handoff_and_shows_in_the_report():
    snap = stage_three_without_assistant_model()
    bundle = build_bundle(snap, snap.input, Budgets())
    assert bundle.run.adequacy == "process_model_missing"
    assert bundle.handoff.status == "blocked"
    status = render_report(bundle).split("## Status")[1].split("\n## ")[0]
    assert "- Run adequacy: process_model_missing" in status
    assert "- Process model not obtained for: E-2" in status
    assert "Stage 4 ran without context" in status


def test_an_action_under_test_without_a_stage_four_judgement_is_listed():
    snap = stage_three_without_assistant_model()
    bundle = build_bundle(snap, snap.input, Budgets())
    status = render_report(bundle).split("## Status")[1].split("\n## ")[0]
    ids = sorted(s.action for s in snap.action_scopes if s.scope == "under_test")
    assert ids
    line = next(x for x in status.splitlines() if "No unsafe-action judgement" in x)
    assert all(i in line for i in ids)


def test_a_run_that_lacks_a_process_model_never_reports_closed():
    snap = empty_complete().snapshot
    assert run_status_of(snap) == "closed"
    gap = Note("structure.process_model_missing", ("E-1",), "not obtained")
    held = with_added(snap, *findings_of(snap, (gap,), ()))
    assert run_status_of(held) == "closed_with_unknowns"


def test_one_agent_under_test_never_asks_for_the_coordination_check():
    done = run_three(s3_helpers.owner_reply())
    assert not [q for q in done.questions if q.key.action == "stage3_coordination"]
