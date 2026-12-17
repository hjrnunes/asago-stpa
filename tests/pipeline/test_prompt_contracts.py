"""Prompt contracts of the quick fixes: each sentence the prompt gives agrees
with what the validators accept."""

import json

from asago_stpa.pipeline.prompts import s5
from asago_stpa.pipeline.prompts.render import render
from asago_stpa.pipeline.prompts.s5_risk import SYSTEM as RISK_SYSTEM
from asago_stpa.pipeline.schemas.s2 import ProbeOut
from asago_stpa.pipeline.schemas.s4 import Stage4ActionJudgement, Stage4ContextSelection
from asago_stpa.pipeline.schemas.s5 import (
    LossScenarioOut,
    Stage5RiskOutput,
    Stage5UcaOutput,
)


def test_a_flow_is_never_offered_as_a_locus_of_agent_flaw():
    text = s5.SYSTEM
    assert (
        "put the factor at that flow (locus_ref) with the origin of the sender" in text
    )
    assert "with the origin agent_flaw. A flow is never a locus of agent_flaw." in text


def test_a_category_with_no_cause_closes_only_in_category_dispositions():
    assert "not_applicable" not in s5.SYSTEM
    assert "A category with no cause is closed in category_dispositions" in s5.SYSTEM
    assert LossScenarioOut.model_fields["status"].annotation.__args__ == (
        "refined",
        "open",
    )


def test_both_observability_examples_name_the_observable():
    assert 'evidence_kind "result", observable "tool_call"' in s5.SYSTEM
    assert 'evidence_kind "outcome", observable "post_run_state"' in s5.SYSTEM


def test_the_process_model_prompt_links_a_listed_mode_or_gate_flow():
    text = render("s3_process_model_system.j2", max_variables=5)
    assert "is the flow of that variable's update: name it" in text
    assert "Most of these variables have no listed flow" not in text


def test_the_risk_prompt_contrasts_tests_with_motivated_only():
    assert "It describes the card, so you answer it once for the risk" in RISK_SYSTEM
    assert 'so "tests"' in RISK_SYSTEM and 'so "motivated_only"' in RISK_SYSTEM


def test_no_reply_schema_asks_for_an_id_the_code_already_knows():
    def keys(model) -> str:
        return json.dumps(model.model_json_schema())

    assert "seed_ref" not in keys(Stage5UcaOutput)
    assert "seed_refs" not in keys(Stage5UcaOutput)
    assert "uca_ref" not in keys(Stage5RiskOutput)
    assert "action_ref" not in keys(Stage4ContextSelection)
    assert "action_ref" not in keys(Stage4ActionJudgement)
    assert "temp_id" not in json.dumps(
        ProbeOut.model_json_schema()["$defs"]["PromotedActionOut"]
    )


def test_the_scenario_prompts_show_no_seed_id_and_the_risk_prompt_shows_aliases():
    assert "SD-" not in s5.SYSTEM
    assert "RK-1" in render("s1_purpose_system.j2", batched=False)


def test_the_prevented_stance_is_told_once_for_every_type_of_uca():
    text = s5.SYSTEM
    assert "the controller does not produce that behaviour" in text
    assert "the controller withholds the action and the path or process" in text
    assert "(an action not given, given too early or too late, stopped too soon" in text
    assert text.count('"the UCA is prevented" means') == 1


def test_the_bypass_rule_sits_with_the_adversary_assumptions():
    text = s5.SYSTEM
    head, tail = text.split("never add a placeholder entry named 'none'.")
    assert "attacks the backend and not the agent" in tail.split("\n")[0]
    assert "attacks the backend" not in head


def test_the_dispositions_give_decision_rules_and_the_failure_flag_an_example():
    text = s5.SYSTEM
    assert "controlled_process for an action that is only a spoken reply" in text
    assert "an attack made directly on a backend, which bypasses the agent" in text
    assert "failure true; an agent that follows a correct rule" in text


def test_completion_and_residual_are_told_apart():
    text = s5.SYSTEM
    assert "what separates this evidence from knowing the target outcome" in text
    assert "what other paths or side effects could still violate" in text


def test_a_precondition_and_an_assumption_each_have_an_example():
    text = s5.SYSTEM
    assert 'Example of an environment precondition: "' in text
    assert 'Example of an unverified assumption: "' in text


def test_a_probe_covers_each_action_the_reply_leaves_outside():
    text = render("s2_scope_system.j2", vocabulary="v")
    assert "one for each other action you set to outside_scope" in text
    assert "A probe that stays outside or is unresolved keeps the action" in text
    assert 'under "Actions the rules proposed as outside_scope" in the input' in text
    assert "unless you give it under_test or environment_control" in text


def test_a_not_applicable_scenario_status_is_refused_at_parse_time():
    import pytest
    from pydantic import ValidationError
    from s5_helpers import scenario

    data = scenario("s1", ["SD-1"], []) | {"status": "not_applicable"}
    with pytest.raises(ValidationError):
        LossScenarioOut.model_validate(data)


def test_no_retry_message_names_a_seed_id_or_a_seed_field():
    from s5_helpers import frozen_snapshot, reply_dict

    from asago_stpa.pipeline.validators.s5 import check_output, slice_of

    sl = slice_of(frozen_snapshot(1), "UCA-1")
    data = reply_dict("UCA-1")
    data["causal_factors"] = data["causal_factors"][:2]
    data["causal_factors"][0]["locus_ref"] = "E-9"
    data["loss_scenarios"][0]["requires"] = ["f9"]
    data["category_dispositions"] = [
        {"causal_category": "controller_decision", "reason": "x"},
        {"causal_category": "controller_decision", "reason": ""},
    ]
    found = check_output(sl, Stage5UcaOutput.model_validate_json(json.dumps(data)))
    assert len(found) > 3
    assert not [p for p in found if "SD-" in p or "seed_ref" in p]


def test_the_risk_prompt_asks_for_one_adversary_answer_per_risk_before_the_verdicts():
    text = " ".join(RISK_SYSTEM.split())
    assert "in risks, give one entry for each risk listed, once each" in text
    assert text.index("requires_adversary") < text.index("in verdicts")
    assert "risk_requires_adversary" not in text
    assert "risks" in Stage5RiskOutput.model_fields
