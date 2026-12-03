"""Stage 3 on the recorded replies of the first live run (reasoning off,
payments-tools). The model put the monthly paste and the nightly sync on two
updates of one belief (E-2) or on an update with no flow (E-1); no claim
conflict came out."""

import asyncio
import json
from pathlib import Path

from helpers import FakeAcquirer, budgets, scoped, stage_idle

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.stage import DEFAULT_LIMITS, StageSpec
from asago_stpa.pipeline.stages.s3_process_models import STAGE

DATA = Path(__file__).parent / "data"


def recorded() -> tuple[Snapshot, dict[str, list[str]]]:
    snap = scoped(
        Snapshot.model_validate_json((DATA / "s3_live1_snapshot.json").read_text())
    )
    return snap, json.loads((DATA / "s3_live1_replies.json").read_text())


def run_recorded():
    snap, replies = recorded()
    idle = [StageSpec(number=n, name=f"t{n}", run=stage_idle) for n in (1, 2, 4, 5)]
    stages = (idle[0], idle[1], STAGE, idle[2], idle[3])
    return asyncio.run(
        run_pipeline(
            snap, FakeAcquirer(replies), budgets(), DEFAULT_LIMITS, None, stages
        )
    )


def cited(snap: Snapshot, conflict) -> set[str]:
    ids = {claim_id for claim_id, _ in conflict.claims}
    return {e.ref for c in snap.claims if c.id in ids for e in c.evidence}


def test_the_recorded_cadences_of_the_supplier_list_are_claim_conflicts():
    result = run_recorded()
    snap = result.snapshot
    assert (result.stopped, result.stage) == ("checkpoint", 3)
    assert len(snap.claim_conflicts) == 1
    for conflict in snap.claim_conflicts:
        assert conflict.attribute == "freshness"
        assert {"SP-11", "SP-13"} <= cited(snap, conflict)


def test_the_one_conflict_names_every_belief_that_cited_the_sentences():
    snap = run_recorded().snapshot
    (conflict,) = snap.claim_conflicts
    assert len(conflict.overlap.items) == 3
    assert set(conflict.overlap.items) <= {b.id for b in snap.beliefs}


def test_each_moved_reading_is_recorded_as_a_finding():
    snap = run_recorded().snapshot
    notes = [f for f in snap.findings if f.rule == "claim.reanchored"]
    moved = [f for f in notes if "freshness claim" in f.message]
    assert moved
    claim_ids = {c.id for c in snap.claims}
    for f in moved:
        claim, anchor = f.subjects
        assert claim in claim_ids
        assert f"moved it to {anchor}" in f.message
    assert any("no flow" in f.message for f in moved)
    assert any("on flow IF-" in f.message for f in moved)
    assert len({f.subjects[0] for f in moved}) == len(moved)
