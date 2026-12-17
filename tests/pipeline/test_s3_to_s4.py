"""Stage 3's real output feeds stage 4: the domain claims it writes give stage 4
a non-empty context table."""

import asyncio

import s3_helpers as s3
from helpers import FakeAcquirer, budgets
from s4_helpers import cond, judgement, region, selection

from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.stages.s4_facts import domain_of
from asago_stpa.pipeline.stages.s4_ucas import STAGE


def after_stage_three():
    result = s3.run_stages(FakeAcquirer(s3.replies(s3.initial())))
    assert result.stopped == "checkpoint"
    return result.snapshot


def test_stage_three_domains_reach_stage_four():
    snap = after_stage_three()
    assert domain_of(snap, "X-2") == ("known supplier", "not a known supplier")
    replies = {
        "stage4_select_context|CA-1|": [selection("CA-1", "X-2", "X-3")],
        "stage4_judge_action|CA-1|": [
            judgement(
                "CA-1",
                (region("not_provided", (cond("X-2", "not a known supplier"),)),),
            )
        ],
        "stage4_select_context|CA-2|": [selection("CA-2", "X-2", "X-4")],
        "stage4_judge_action|CA-2|": [judgement("CA-2", ())],
        "stage4_select_context|CA-3|": [selection("CA-3", "X-1")],
        "stage4_judge_action|CA-3|": [judgement("CA-3", ())],
    }
    result = asyncio.run(
        run_pipeline(
            snap,
            FakeAcquirer(replies),
            budgets(),
            Limits(stage4_votes=1),
            None,
            (STAGE,),
        )
    )
    out = result.snapshot
    assert result.stopped == "done"
    assert [t.action for t in out.context_tables] == ["CA-1", "CA-2", "CA-3"]
    assert all(t.rows for t in out.context_tables)
    assert out.ucas
