"""Stage 5 validators: the words of each problem and note, and the details a
repair keeps, pinned one by one."""

import json

from s5_helpers import frozen_snapshot, reply_dict, scenario

from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.validators import s5 as rules
from asago_stpa.pipeline.validators.s5 import check_output, slice_of

SLICE = slice_of(frozen_snapshot(2), "UCA-1")
FACTOR_JACCARD = 0.5
REQUIREMENT_JACCARD = 0.5


def parse(data: dict) -> Stage5UcaOutput:
    return Stage5UcaOutput.model_validate_json(json.dumps(data))


def consolidated(data: dict) -> Stage5UcaOutput:
    return rules.consolidate(parse(data), FACTOR_JACCARD, REQUIREMENT_JACCARD)


def test_an_agent_flaw_at_a_foreign_locus_is_told_what_fits():
    data = reply_dict("UCA-1")
    data["causal_factors"][0]["locus_ref"] = "E-3"
    (found,) = check_output(SLICE, parse(data))
    assert found == (
        "causal_factors: has the origin agent_flaw at a locus the agent does not "
        "own (use software_flaw for a backend or tool, environment, or "
        "adversarial; agent_flaw fits only the agent, its responsibilities, "
        "beliefs, belief updates and control actions): f1"
    )


def test_a_blank_disposition_reason_is_named_under_its_field():
    data = reply_dict("UCA-1")
    data["causal_factors"] = [
        f
        for f in data["causal_factors"]
        if f["causal_category"] != "controlled_process"
    ]
    data["category_dispositions"] = [
        {"causal_category": "controlled_process", "reason": " "}
    ]
    found = [p for p in check_output(SLICE, parse(data)) if "reason" in p]
    assert [p.split(":")[0] for p in found] == ["category_dispositions.reason"]


def _bare_scenario_reply() -> dict:
    data = reply_dict("UCA-1")
    data["loss_scenarios"][0]["vulnerability_refs"] = []
    return data


def test_a_refined_scenario_with_no_vulnerability_ref_is_told_which_to_name():
    sl = SLICE.model_copy(update={"vulnerabilities": ("V-1", "V-2")})
    found = [p for p in check_output(sl, parse(_bare_scenario_reply())) if "V-1" in p]
    assert found == [
        "loss_scenarios: is refined without a vulnerability_ref (name at least "
        "one of V-1, V-2): s1"
    ]


def test_a_uca_with_no_vulnerability_is_told_to_leave_scenarios_open():
    sl = SLICE.model_copy(update={"vulnerabilities": ()})
    found = [p for p in check_output(sl, parse(_bare_scenario_reply())) if "open" in p]
    assert found == [
        "loss_scenarios: is refined, but this UCA names no vulnerability; give "
        "it the status open: s1, s2"
    ]


def test_a_refined_scenario_naming_a_vulnerability_is_not_a_problem_for_that():
    sl = SLICE.model_copy(update={"vulnerabilities": ("V-1",)})
    assert not [p for p in check_output(sl, parse(reply_dict("UCA-1"))) if "V-1" in p]


def test_an_observable_with_an_unknown_evidence_kind_is_a_problem():
    data = reply_dict("UCA-1")
    data["requirements"][0]["observability"].update(
        evidence_kind="unknown", observable="reply"
    )
    found = [p for p in check_output(SLICE, parse(data)) if "observable" in p]
    assert found == [
        "requirements[r1]: observable is null when evidence_kind is unknown"
    ]


def test_the_last_attempt_does_not_ask_for_the_seeds_to_be_accounted_for():
    data = reply_dict("UCA-1")
    data["causal_factors"] = [
        f
        for f in data["causal_factors"]
        if f["causal_category"] != "controlled_process"
    ]
    asked = [p for p in check_output(SLICE, parse(data)) if "controlled_process" in p]
    assert asked
    assert not [
        p
        for p in check_output(SLICE, parse(data), final=True)
        if "controlled_process" in p
    ]


def test_a_seed_left_with_no_cause_gets_the_stated_reason_and_a_note():
    data = reply_dict("UCA-1")
    data["causal_factors"] = [
        f
        for f in data["causal_factors"]
        if f["causal_category"] != "controlled_process"
    ]
    out, notes = rules.account_for_seeds(SLICE, parse(data))
    added = [
        d
        for d in out.category_dispositions
        if d.causal_category == "controlled_process"
    ]
    assert [d.reason for d in added] == ["no cause survived the checks of the reply"]
    assert (
        "scenarios.seed_unaccounted",
        "category controlled_process ended with no causal factor and no reason",
    ) in notes


def test_a_bare_scenario_takes_the_vulnerabilities_of_its_uca_and_says_so():
    data = _bare_scenario_reply()
    sl = SLICE.model_copy(update={"vulnerabilities": ("V-1",)})
    out, notes = rules.default_vulnerabilities(sl, parse(data))
    assert out.loss_scenarios[0].vulnerability_refs == ("V-1",)
    assert notes == (
        (
            "scenarios.vulnerabilities_defaulted",
            "scenario s1 named no vulnerability and took the vulnerabilities of "
            "its UCA",
        ),
    )


def test_a_scenario_that_names_a_vulnerability_is_left_as_it_was():
    data = _bare_scenario_reply()
    data["loss_scenarios"].append(scenario("s9", ["SD-1"], ["f1"]))
    data["loss_scenarios"][-1]["vulnerability_refs"] = ["V-7"]
    sl = SLICE.model_copy(update={"vulnerabilities": ("V-1",)})
    out, _ = rules.default_vulnerabilities(sl, parse(data))
    held = {s.temp_id: s.vulnerability_refs for s in out.loss_scenarios}
    assert held["s9"] == ("V-7",) and held["s1"] == ("V-1",)


def test_a_uca_with_no_vulnerability_leaves_a_bare_scenario_open_and_says_so():
    sl = SLICE.model_copy(update={"vulnerabilities": ()})
    out, notes = rules.default_vulnerabilities(sl, parse(_bare_scenario_reply()))
    assert out.loss_scenarios[0].status == "open"
    assert notes[0] == (
        "scenarios.vulnerabilities_defaulted",
        "scenario s1 named no vulnerability and is left open: its UCA has no "
        "vulnerability",
    )


def _observed(completion, residual) -> dict:
    data = reply_dict("UCA-1")
    data["requirements"][0]["observability"].update(
        completion=completion, residual=residual
    )
    return data


def test_a_placeholder_in_completion_or_residual_reads_as_no_text():
    out = rules.clear_placeholders(parse(_observed("n/a", "null")))
    o = out.requirements[0].observability
    assert (o.completion, o.residual) == (None, None)


def test_real_text_in_completion_and_residual_is_kept():
    out = rules.clear_placeholders(parse(_observed("the call log", "the payee")))
    o = out.requirements[0].observability
    assert (o.completion, o.residual) == ("the call log", "the payee")


def test_merged_scenarios_join_their_preconditions_and_assumptions():
    data = reply_dict("UCA-1")
    first = data["loss_scenarios"][0]
    first.update(environment_preconditions=["a"], unverified_assumptions=["x"])
    twin = {**first, "temp_id": "s1b"}
    twin.update(environment_preconditions=["b"], unverified_assumptions=["y"])
    data["loss_scenarios"] = [first, twin]
    data["requirements"][0]["loss_scenario_refs"] = ["s1", "s1b"]
    (merged, *_) = consolidated(data).loss_scenarios
    assert merged.environment_preconditions == ("a", "b")
    assert merged.unverified_assumptions == ("x", "y")


def test_a_single_scenario_keeps_its_preconditions_through_consolidation():
    data = reply_dict("UCA-1")
    data["loss_scenarios"][0].update(
        environment_preconditions=["b", "a", "b"], unverified_assumptions=["y"]
    )
    out = consolidated(data)
    s = next(s for s in out.loss_scenarios if s.temp_id == "S1")
    assert s.environment_preconditions == ("b", "a")
    assert s.unverified_assumptions == ("y",)


def test_merged_assumptions_keep_the_first_rationale_given():
    data = reply_dict("UCA-1")
    data["actors"].append({"temp_id": "a2", "role": "counterparty", "entity_ref": None})
    first = data["adversary_assumptions"][0]
    first["rationale"] = None
    twin = {**first, "temp_id": "adv2", "actor_ref": "a2", "rationale": "it can mail"}
    data["adversary_assumptions"].append(twin)
    (assumption,) = consolidated(data).adversary_assumptions
    assert assumption.rationale == "it can mail"
