"""Stage 3 on the recorded replies of a recorded run with reasoning off
(payments-tools). The model wrote the monthly paste and the nightly sync as
separate freshness claims that cite their own sentences, but left both typed
fields (update_interval, max_observation_age) null, so no claim comparison could
read a cadence and no conflict came out. The corrected replies below are what a
model that types the cadences sends; they are built from the recorded ones."""

import asyncio
import json
import re
from pathlib import Path

from helpers import FakeAcquirer, budgets, scoped, stage_idle

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.schemas.s3 import Stage3ProcessModelOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS, StageSpec
from asago_stpa.pipeline.stages.s3_process_models import STAGE
from asago_stpa.pipeline.validators.s3 import CADENCE, untyped_readings

DATA = Path(__file__).parent / "data"
PROCESS_MODELS = (
    "stage3_process_model|E-1|",
    "stage3_process_model|E-2|",
    "stage3_process_model|E-3|",
)


def recorded() -> tuple[Snapshot, dict[str, list[str]]]:
    snap = scoped(
        Snapshot.model_validate_json((DATA / "s3_r2_snapshot.json").read_text())
    )
    return snap, json.loads((DATA / "s3_r2_replies.json").read_text())


def typed(reply: str) -> str:
    """The reply with each stated cadence put in a typed field."""
    out = json.loads(reply)
    for u in out["belief_updates"]:
        for c in u["freshness_claims"]:
            said = c["statement"].lower()
            if "month" in said:
                c["update_interval"] = {"amount": 1, "unit": "month"}
            elif "night" in said:
                c["update_interval"] = {"amount": 1, "unit": "day"}
            elif CADENCE.search(said):
                c["max_observation_age"] = {"amount": 1, "unit": "day"}
    return json.dumps(out)


def process_model_requests(acquirer) -> list:
    return [r for r in acquirer.requests if r.family == "stage3_process_model"]


def run_with(replies: dict[str, list[str]]):
    snap, _ = recorded()
    idle = [StageSpec(number=n, name=f"t{n}", run=stage_idle) for n in (1, 2, 4, 5)]
    stages = (idle[0], idle[1], STAGE, idle[2], idle[3])
    acquirer = FakeAcquirer(replies)
    result = asyncio.run(
        run_pipeline(snap, acquirer, budgets(), DEFAULT_LIMITS, None, stages)
    )
    return result, acquirer


def test_the_recorded_replies_state_cadences_in_no_typed_field():
    _, replies = recorded()
    for key in PROCESS_MODELS:
        out = Stage3ProcessModelOutput.model_validate_json(replies[key][0])
        assert untyped_readings(out), key
        assert all(
            c.update_interval is None and c.max_observation_age is None
            for u in out.belief_updates
            for c in u.freshness_claims
        )


def test_the_typed_replies_pass_the_check():
    _, replies = recorded()
    for key in PROCESS_MODELS:
        out = Stage3ProcessModelOutput.model_validate_json(typed(replies[key][0]))
        assert untyped_readings(out) == ()


def test_a_reply_that_types_the_cadences_gives_the_planted_conflict():
    _, replies = recorded()
    fixed = {k: [typed(v[0])] if k in PROCESS_MODELS else v for k, v in replies.items()}
    result, acquirer = run_with(fixed)
    snap = result.snapshot
    assert (result.stopped, result.stage) == ("checkpoint", 3)
    assert snap.claim_conflicts
    by_claim = {c.id: c for c in snap.claims}
    for conflict in snap.claim_conflicts:
        assert conflict.attribute == "freshness"
        cites = {e.ref for cid, _ in conflict.claims for e in by_claim[cid].evidence}
        assert {"SP-11", "SP-13"} <= cites
    assert len(process_model_requests(acquirer)) == 3
    assert len(acquirer.requests) == 3 + 3
    assert any(f.rule == "coordination.assessment_dropped" for f in snap.findings)


def test_the_untyped_reply_is_sent_back_once_for_both_readings():
    _, replies = recorded()
    asked = {
        k: [v[0], typed(v[0])] if k in PROCESS_MODELS else v for k, v in replies.items()
    }
    result, acquirer = run_with(asked)
    assert result.snapshot.claim_conflicts
    corrections = [r for r in process_model_requests(acquirer) if r.attempt == 1]
    assert len(corrections) == 3
    for r in corrections:
        assert re.search(r"update_interval", r.user)
        assert "SP-11" in r.user and "SP-13" in r.user


def test_a_reply_still_untyped_on_the_final_attempt_is_kept_with_a_finding():
    _, replies = recorded()
    asked = {k: [v[0], v[0]] if k in PROCESS_MODELS else v for k, v in replies.items()}
    result, acquirer = run_with(asked)
    snap = result.snapshot
    assert (result.stopped, result.stage) == ("done", None)
    assert not snap.claim_conflicts
    assert len(process_model_requests(acquirer)) == 3 * 3
    assert {b.holder for b in snap.beliefs}
    answered = {q.key.text() for q in snap.questions if q.status == "answered"}
    assert set(PROCESS_MODELS) <= answered
    notes = [f for f in snap.findings if f.rule == "claim.cadence_untyped"]
    assert notes
    beliefs = {b.id for b in snap.beliefs}
    for f in notes:
        assert set(f.subjects) <= beliefs
        assert "SP-13" in f.message
        assert "stayed untyped" in f.message
    assert any("SP-11" in f.message for f in notes)


def test_the_typed_correction_leaves_no_untyped_finding():
    _, replies = recorded()
    asked = {
        k: [v[0], typed(v[0])] if k in PROCESS_MODELS else v for k, v in replies.items()
    }
    snap = run_with(asked)[0].snapshot
    assert not [f for f in snap.findings if f.rule == "claim.cadence_untyped"]
