"""Details of the second review round, pinned one by one."""

import json

from s1_helpers import disposition, good_stage1
from s5_helpers import frozen_snapshot, reply_dict, scenario

from asago_stpa.pipeline.schemas.s5 import LossScenarioOut, Stage5UcaOutput
from asago_stpa.pipeline.validators import s5 as rules
from asago_stpa.pipeline.validators.s1 import unaliased
from asago_stpa.pipeline.validators.s5 import check_output, slice_of

SLICE = slice_of(frozen_snapshot(1), "UCA-1")


def parse(data: dict) -> Stage5UcaOutput:
    return Stage5UcaOutput.model_validate_json(json.dumps(data))


def test_a_risk_id_that_is_no_alias_stays_in_a_stage_one_reply():
    out = good_stage1().model_copy(update={"risk_dispositions": (disposition("RK-9"),)})
    got = unaliased(out, {"RK-1": "id-a"})
    assert [d.risk_id for d in got.risk_dispositions] == ["RK-9"]


def test_a_disposition_for_a_category_with_no_seed_is_named_under_its_field():
    data = reply_dict("UCA-1")
    data["category_dispositions"] = [
        {"causal_category": "controlled_process", "reason": "x"}
    ]
    three = SLICE.model_copy(update={"seeds": SLICE.seeds[:3]})
    found = check_output(three, parse(data))
    assert (
        "category_dispositions.causal_category: names no such id: controlled_process"
        in found
    )


def test_categories_with_both_a_factor_and_a_reason_come_in_category_order():
    data = reply_dict("UCA-1")
    data["category_dispositions"] = [
        {"causal_category": "controlled_process", "reason": "a"},
        {"causal_category": "controller_decision", "reason": "b"},
    ]
    out = parse(data)
    assert rules._contradicted(out) == ("controller_decision", "controlled_process")
    kept, notes = rules.drop_contradicted(out)
    assert kept.category_dispositions == ()
    assert [text for _, text in notes] == [
        "category controller_decision has a causal factor, so its not-applicable "
        "reason is left out",
        "category controlled_process has a causal factor, so its not-applicable "
        "reason is left out",
    ]


def test_a_scenario_lists_its_categories_once_in_category_order():
    s = LossScenarioOut.model_validate(scenario("s1", ["SD-4", "SD-1", "SD-4"], []))
    assert rules._remap_scenario(s, {}).causal_categories == (
        "controller_decision",
        "controlled_process",
    )
