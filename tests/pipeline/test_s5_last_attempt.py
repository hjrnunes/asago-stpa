"""The last attempt: a factor that says nothing is dropped with a finding."""

import asyncio
import json

from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, reply_dict, reply_json

from asago_stpa.contract import validate_bundle
from asago_stpa.export.bundle import build_bundle, bundle_bytes
from asago_stpa.model.ledger import Budgets
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE, _checker, _lenient
from asago_stpa.pipeline.validators.s5 import drop_degenerate, slice_of

KEY = "stage5_uca_analysis|UCA-1|"
RULE = "scenarios.factor_degenerate"


def run(acquirer):
    snap = frozen_snapshot(1)
    return asyncio.run(
        run_pipeline(snap, acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,))
    ).snapshot


def bare(factors=("f1",), **edit):
    data = reply_dict("UCA-1")
    for f in data["causal_factors"]:
        if f["temp_id"] in factors:
            f["explanation"] = ","
    for key, value in edit.items():
        data[key] = value
    return json.dumps(data)


def degenerate_findings(snap):
    return [f for f in snap.findings if f.rule == RULE]


def test_the_strict_check_rejects_and_the_lenient_check_accepts():
    sl = slice_of(frozen_snapshot(1), "UCA-1")
    out = Stage5UcaOutput.model_validate_json(bare())
    assert _checker(sl)(out) and _lenient(sl)(out) == ()


def test_a_bare_factor_is_dropped_on_the_last_attempt_with_a_finding():
    acquirer = FakeAcquirer({KEY: [bare(), bare(), bare()]})
    snap = run(acquirer)
    assert len(acquirer.requests) == 3
    assert snap.questions[0].status == "answered" and snap.questions[0].attempts == 2
    assert len(snap.causal_factors) == 3
    (finding,) = degenerate_findings(snap)
    assert finding.subjects == ("UCA-1",) and finding.kind == "coverage_gap"
    assert "factor f1 dropped" in finding.message and "','" in finding.message
    assert len(snap.loss_scenarios) == 2 and len(snap.requirements) == 2


def test_a_scenario_left_without_a_factor_is_dropped_with_its_requirement():
    data = reply_dict("UCA-1")
    data["loss_scenarios"][0]["requires"] = ["f1"]
    data["causal_factors"][0]["explanation"] = "."
    reply = json.dumps(data)
    snap = run(FakeAcquirer({KEY: [reply, reply, reply]}))
    notes = sorted(f.message for f in degenerate_findings(snap))
    assert len(notes) == 3
    assert any("scenario s1 dropped" in m for m in notes)
    assert any("requirement" in m and "dropped" in m for m in notes)
    assert len(snap.loss_scenarios) == 1 and len(snap.requirements) == 1
    assert snap.questions[0].status == "answered"


def test_an_earlier_attempt_is_strict_and_a_good_reply_leaves_no_finding():
    acquirer = FakeAcquirer({KEY: [bare(), reply_json("UCA-1")]})
    snap = run(acquirer)
    assert len(acquirer.requests) == 2 and snap.questions[0].attempts == 1
    assert len(snap.causal_factors) == 4 and degenerate_findings(snap) == []


def test_another_problem_on_the_last_attempt_still_fails_the_uca():
    data = reply_dict("UCA-1")
    data["causal_factors"][1]["seed_ref"] = "SD-99"
    worse = bare(causal_factors=data["causal_factors"])
    snap = run(FakeAcquirer({KEY: [bare(), bare(), worse]}))
    assert snap.questions[0].status == "unknown"
    assert [f.rule for f in snap.findings] == ["scenarios.uca_unanalysed"]


def test_nothing_is_dropped_from_a_sound_reply():
    sl = slice_of(frozen_snapshot(1), "UCA-1")
    out = Stage5UcaOutput.model_validate_json(reply_json("UCA-1"))
    assert drop_degenerate(sl, out) == (out, ())


def test_an_observable_that_does_not_suit_the_kind_is_repaired_into_a_valid_bundle():
    data = reply_dict("UCA-1")
    data["requirements"][0]["observability"].update(
        evidence_kind="state", observable="reply"
    )
    reply = json.dumps(data)
    snap = run(FakeAcquirer({KEY: [reply, reply, reply]}))
    assert snap.questions[0].status == "answered"
    assert {o.observable for o in snap.observability} >= {"post_run_state"}
    assert all(
        o.observable in ("post_run_state", "reply", "tool_call")
        for o in snap.observability
    )
    notes = [f for f in snap.findings if f.rule == "scenarios.observability_incomplete"]
    assert any("cannot carry evidence_kind state" in f.message for f in notes)
    bundle = build_bundle(snap, snap.input, Budgets())
    assert validate_bundle(json.loads(bundle_bytes(bundle))) == ()
