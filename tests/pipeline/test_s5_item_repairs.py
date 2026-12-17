"""The last attempt drops an unsound factor or knowledge entry, not the UCA."""

import asyncio
import json

from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, reply_dict

from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE, _checker, _lenient
from asago_stpa.pipeline.validators.s5 import (
    ADVERSARY_RULE,
    AGENT_FLAW_RULE,
    KNOWLEDGE_RULE,
    check_survivors,
    drop_unsound,
    slice_of,
)

KEY = "stage5_uca_analysis|UCA-1|"
SL = slice_of(frozen_snapshot(1), "UCA-1")


def parse(data):
    return Stage5UcaOutput.model_validate_json(json.dumps(data))


def misplaced(data, ids=("f1",)):
    for f in data["causal_factors"]:
        if f["temp_id"] in ids:
            f.update(locus_ref="E-3", origin="agent_flaw")
    return data


def unlinked(data):
    data["causal_factors"][1]["adversary_ref"] = None
    return data


def unknown_knowledge(data):
    data["context_knowledge"].append(
        {"variable_ref": "X-99", "verdict": "inadequate", "reason": "r", "spans": []}
    )
    return data


def run(data):
    reply = json.dumps(data)
    snap = frozen_snapshot(1)
    acquirer = FakeAcquirer({KEY: [reply, reply, reply]})
    return asyncio.run(
        run_pipeline(snap, acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,))
    ).snapshot


def rules(snap):
    return [f.rule for f in snap.findings]


def test_each_fault_is_strict_but_not_lenient():
    for make in (misplaced, unlinked, unknown_knowledge):
        out = parse(make(reply_dict("UCA-1")))
        assert _checker(SL)(out), make.__name__
        assert _lenient(SL)(out) == (), make.__name__


def test_only_the_misplaced_factor_is_dropped_and_its_siblings_stay():
    out, notes = drop_unsound(SL, parse(misplaced(reply_dict("UCA-1"))))
    assert [f.temp_id for f in out.causal_factors] == ["f2", "f3", "f4"]
    assert [n[0] for n in notes] == [AGENT_FLAW_RULE]
    assert len(out.loss_scenarios) == 2 and len(out.requirements) == 2
    assert out.loss_scenarios[0].requires and "f1" not in out.loss_scenarios[0].requires


def test_an_adversarial_factor_without_a_ref_is_dropped():
    out, notes = drop_unsound(SL, parse(unlinked(reply_dict("UCA-1"))))
    assert [f.temp_id for f in out.causal_factors] == ["f1", "f3", "f4"]
    assert [n[0] for n in notes] == [ADVERSARY_RULE]


def test_an_unknown_knowledge_variable_is_dropped_and_the_known_one_stays():
    before = parse(unknown_knowledge(reply_dict("UCA-1")))
    out, notes = drop_unsound(SL, before)
    assert (
        len(out.context_knowledge) == 1 and out.causal_factors == before.causal_factors
    )
    assert [n[0] for n in notes] == [KNOWLEDGE_RULE]


def test_a_sound_reply_is_untouched():
    out = parse(reply_dict("UCA-1"))
    assert drop_unsound(SL, out) == (out, ())


def test_a_scenario_left_without_a_factor_cascades_and_the_seeds_are_accounted():
    data = unlinked(misplaced(reply_dict("UCA-1")))
    snap = run(data)
    assert snap.questions[0].status == "answered"
    assert len(snap.causal_factors) == 2
    assert len(snap.loss_scenarios) == 1 and len(snap.requirements) == 1
    found = rules(snap)
    assert AGENT_FLAW_RULE in found and ADVERSARY_RULE in found
    assert "scenarios.seed_unaccounted" in found
    assert "scenarios.factor_degenerate" in found


def test_the_unknown_knowledge_variable_is_recorded_on_the_last_attempt():
    snap = run(unknown_knowledge(reply_dict("UCA-1")))
    assert snap.questions[0].status == "answered"
    assert rules(snap) == [KNOWLEDGE_RULE]


def test_a_reply_with_no_factor_left_still_fails_the_uca():
    data = misplaced(reply_dict("UCA-1"), ("f1", "f2", "f3", "f4"))
    data["loss_scenarios"] = []
    data["requirements"] = []
    out = parse(data)
    assert check_survivors(out, drop_unsound(SL, out)[0])
    assert _lenient(SL)(out)
    snap = run(data)
    assert snap.questions[0].status == "unknown"
    assert rules(snap) == ["scenarios.uca_unanalysed"]
