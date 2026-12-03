"""Stage 4's real output feeds stage 5: the seeds and variables it writes give
stage 5 scenarios and requirements, and the result passes the contract."""

import asyncio
import json

import s3_helpers
import s5_helpers
from helpers import FakeAcquirer, budgets
from s4_helpers import replies as s4_replies
from s4_helpers import run_stage

from asago_stpa.contract import check_document
from asago_stpa.export.bundle import build_bundle
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import with_added
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE

# The loci of the stage 4 fixture: it has no information flow and one entity.
LOCI = {"E-3": "E-1", "E-2": "E-1"}


def stage_five_replies(snap) -> dict[str, list[str]]:
    out = {}
    for uca in snap.ucas:
        text = json.dumps(s5_helpers.reply_dict(uca.id))
        for old, new in LOCI.items():
            text = text.replace(f'"{old}"', f'"{new}"')
        out[f"stage5_uca_analysis|{uca.id}|"] = [text]
    return out


def test_stage_four_output_feeds_stage_five():
    four = run_stage(FakeAcquirer(s4_replies()))
    assert four.stopped == "done"
    # The stage 4 fixture names IF-1 in a belief update and a seed but never holds it.
    held = with_added(four.snapshot, s3_helpers.flow("IF-1", "II-1", "E-1", "E-1"))
    result = asyncio.run(
        run_pipeline(
            held,
            FakeAcquirer(stage_five_replies(held)),
            budgets(),
            DEFAULT_LIMITS,
            None,
            (STAGE,),
        )
    )
    snap = result.snapshot
    assert result.stopped == "done"
    assert snap.loss_scenarios and snap.requirements
    bundle = build_bundle(snap, snap.input, Budgets())
    checked = check_document(json.loads(bundle.model_dump_json()))
    assert not isinstance(checked, tuple), [(i.code, i.detail) for i in checked]
