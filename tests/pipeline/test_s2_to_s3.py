"""Stage 3 reads what stage 2 writes: the controllers, the responsibilities, the
information flows and the control actions of the payments-tools case."""

import asyncio

import s1_helpers
import s2_helpers
import s3_helpers
from helpers import FakeAcquirer, budgets

from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s3_process_models import STAGE as STAGE3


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


def test_stage_three_asks_one_process_model_for_each_controller_stage_two_wrote():
    snap = after_stage_two()
    keys = {s3_helpers.KEYS["owner"], s3_helpers.KEYS["assistant"]}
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


def test_a_belief_about_a_responsibility_the_owner_does_not_hold_is_not_taken():
    # R-3 is the assistant's in the real stage 2 output; the owner holds R-4.
    done = run_three(s3_helpers.owner_reply())
    owner = next(q for q in done.questions if q.key.subject == "E-1")
    assert owner.status == "unknown"
    assert "not R-3" in (owner.reason or "")


def test_the_two_cadences_of_the_supplier_list_become_one_open_conflict():
    done = run_three(s3_helpers.owner_reply().replace('"R-3"', '"R-4"'))
    (conflict,) = done.claim_conflicts
    assert conflict.attribute == "freshness"
    assert len(conflict.claims) == 2
