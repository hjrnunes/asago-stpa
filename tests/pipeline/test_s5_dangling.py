"""A requirement that cites a scenario the reply does not have."""

import asyncio
import json

from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, reply_dict

from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE, _checker, _lenient
from asago_stpa.pipeline.validators.s5 import drop_dangling, slice_of, trim_requirements

KEY = "stage5_uca_analysis|UCA-1|"
RULE = "scenarios.requirement_dangling"


def dangling(extra=False):
    data = reply_dict("UCA-1")
    data["requirements"][0]["loss_scenario_refs"].append("s9")
    if extra:
        orphan = json.loads(json.dumps(data["requirements"][1]))
        orphan["temp_id"] = "r9"
        orphan["loss_scenario_refs"] = ["s9"]
        data["requirements"].append(orphan)
    return json.dumps(data)


def run(replies):
    acquirer = FakeAcquirer({KEY: replies})
    snap = asyncio.run(
        run_pipeline(
            frozen_snapshot(1), acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,)
        )
    ).snapshot
    return snap, acquirer


def test_trimming_a_requirement_with_an_unknown_ref_does_not_crash():
    out = Stage5UcaOutput.model_validate_json(dangling())
    trimmed, notes = trim_requirements(out)
    assert notes == () and "s9" in trimmed.requirements[0].loss_scenario_refs


def test_the_strict_check_corrects_it_and_the_lenient_check_accepts():
    out = Stage5UcaOutput.model_validate_json(dangling(extra=True))
    sl = slice_of(frozen_snapshot(1), "UCA-1")
    assert any("s9" in p for p in _checker(sl)(out))
    assert _lenient(sl)(out) == ()


def test_a_good_second_reply_is_taken_with_no_finding():
    snap, acquirer = run([dangling(), json.dumps(reply_dict("UCA-1"))])
    assert len(acquirer.requests) == 2
    assert not [f for f in snap.findings if f.rule == RULE]
    assert len(snap.requirements) == 2


def test_the_last_attempt_drops_the_ref_and_the_orphan_with_findings():
    snap, acquirer = run([dangling(True)] * 3)
    assert len(acquirer.requests) == 3
    assert snap.questions[0].status == "answered"
    notes = [f.message for f in snap.findings if f.rule == RULE]
    assert len(notes) == 2
    assert any("not kept" in m for m in notes)
    assert len(snap.requirements) == 2
    assert all(f.rule != "scenarios.uca_unanalysed" for f in snap.findings)


def test_drop_dangling_leaves_a_sound_reply_alone():
    out = Stage5UcaOutput.model_validate_json(json.dumps(reply_dict("UCA-1")))
    same, notes = drop_dangling(out)
    assert same == out and notes == ()
