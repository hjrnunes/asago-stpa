"""A refined scenario may hold its factors in alternatives alone."""

import asyncio
import json

from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, reply_dict
from test_s5_prompt_export import exported

from asago_stpa.contract import check_document
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE

KEY = "stage5_uca_analysis|UCA-1|"


def alternatives_only():
    data = reply_dict("UCA-1")
    first = data["loss_scenarios"][0]
    first["alternatives"] = [[f] for f in first["requires"]]
    first["requires"] = []
    return json.dumps(data)


def test_a_refined_scenario_with_alternatives_only_is_accepted_and_exported():
    acquirer = FakeAcquirer({KEY: [alternatives_only()]})
    done = asyncio.run(
        run_pipeline(
            frozen_snapshot(1), acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,)
        )
    ).snapshot
    scenario = next(s for s in done.loss_scenarios if s.status == "refined")
    assert scenario.requires == () and scenario.alternatives
    assert not [f for f in done.findings if f.rule == "scenarios.uca_unanalysed"]
    bundle, document = exported(done)
    assert not isinstance(check_document(document), tuple)
    assert bundle.handoff.agent_testable_scenarios
