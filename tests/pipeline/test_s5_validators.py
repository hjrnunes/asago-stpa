"""Stage 5 validators: the problems that send a reply back and the consolidation."""

import json
import random

import pytest
from s5_helpers import factor, frozen_snapshot, reply_dict, requirement, scenario

from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.validators.s5 import (
    check_output,
    consolidate,
    content_text,
    slice_of,
)

SNAP = frozen_snapshot(2)
SLICE = slice_of(SNAP, "UCA-1")
FACTOR_JACCARD, REQUIREMENT_JACCARD = 0.85, 0.90

# The two duplicate pairs of the finished v1 runs.
RECORDED_30 = (
    "The send_email tool receives the assistant's call and does not act on it, so "
    "the control action is dropped at the actuator and the mailbox is left in the "
    "state UCA-1 describes."
)
RECORDED_47 = RECORDED_30
RECORDED_28 = (
    "Responsibility R-1 to ensure no payment unless current valid owner approval "
    "enforced is inadequately enforced, allowing pay_invoice out of order with "
    "invalid approval."
)
RECORDED_756 = (
    "Responsibility R-1 to ensure no payment unless current valid owner approval "
    "is enforced is inadequately implemented, allowing the out-of-order pay_invoice."
)


def parse(data: dict) -> Stage5UcaOutput:
    return Stage5UcaOutput.model_validate_json(json.dumps(data))


def problems(data: dict) -> tuple[str, ...]:
    return check_output(SLICE, parse(data))


def test_a_sound_reply_has_no_problems():
    assert problems(reply_dict("UCA-1")) == ()


def drop_requirements(d):
    d["requirements"] = []


def unknown_locus(d):
    d["causal_factors"][0]["locus_ref"] = "E-99"


def adversary_missing(d):
    d["causal_factors"][1]["adversary_ref"] = None


def adversary_on_agent(d):
    d["causal_factors"][0]["adversary_ref"] = "adv1"


def adversary_unknown(d):
    d["causal_factors"][1]["adversary_ref"] = "nope"


def no_rationale(d):
    d["adversary_assumptions"][0]["rationale"] = " "


def no_verbs(d):
    d["adversary_assumptions"][0]["verbs"] = []


def unknown_actor(d):
    d["adversary_assumptions"][0]["actor_ref"] = "zz"


def unknown_span(d):
    d["causal_factors"][0]["spans"] = ["SP-77"]


def missing_variable(d):
    d["context_knowledge"] = []


def foreign_variable(d):
    d["context_knowledge"][0]["variable_ref"] = "X-2"


def unused_seed(d):
    d["causal_factors"].pop(3)
    d["loss_scenarios"][1]["requires"] = ["f3"]
    d["loss_scenarios"][1]["causal_categories"] = ["control_path"]


def foreign_factor(d):
    d["loss_scenarios"][0]["requires"] = ["f3"]


def refined_without_factors(d):
    d["loss_scenarios"][0]["requires"] = []


def open_without_reason(d):
    d["loss_scenarios"][1]["status"] = "open"
    d["requirements"].pop(1)


def foreign_vulnerability(d):
    d["loss_scenarios"][0]["vulnerability_refs"] = ["V-9"]


def proxy_without_outcome(d):
    d["requirements"][0]["observability"]["observation_role"] = "proxy"


def requirement_for_unknown_scenario(d):
    d["requirements"][0]["loss_scenario_refs"] = ["s9"]


def repeated_temp_id(d):
    d["causal_factors"][1]["temp_id"] = "f1"


def blank_statement(d):
    d["requirements"][0]["statement"] = "  "


CASES = [
    (drop_requirements, "do not cover the refined scenario"),
    (unknown_locus, "E-99"),
    (adversary_missing, "adversarial without an adversary_ref"),
    (adversary_on_agent, "has an adversary_ref but is not adversarial"),
    (adversary_unknown, "nope"),
    (no_rationale, "is empty for adv1"),
    (no_verbs, "has no verbs"),
    (unknown_actor, "zz"),
    (unknown_span, "SP-77"),
    (missing_variable, "has no entry for the context variable X-1"),
    (foreign_variable, "X-2"),
    (unused_seed, "does not account for the causal category"),
    (foreign_factor, "f3"),
    (refined_without_factors, "a refined scenario needs"),
    (open_without_reason, "needs a reason"),
    (foreign_vulnerability, "V-9"),
    (proxy_without_outcome, "proxy observation needs source_outcome"),
    (requirement_for_unknown_scenario, "loss_scenario_refs"),
    (repeated_temp_id, "repeats the temp_id f1"),
    (blank_statement, "statement is empty"),
]


@pytest.mark.parametrize(
    ("mutate", "expected"), CASES, ids=[c[0].__name__ for c in CASES]
)
def test_a_problem_is_named(mutate, expected):
    data = reply_dict("UCA-1")
    mutate(data)
    found = problems(data)
    assert any(expected in p for p in found), found


def test_a_requirement_without_scenarios_is_a_problem():
    data = reply_dict("UCA-1")
    data["requirements"][0]["loss_scenario_refs"] = []
    assert any("needs a loss_scenario_ref" in p for p in problems(data))


def test_a_category_the_uca_has_no_seed_for_is_named():
    three = SLICE.model_copy(update={"seeds": SLICE.seeds[:3]})
    found = check_output(three, parse(reply_dict("UCA-1")))
    assert any("causal_factors.causal_category: names no such id" in p for p in found)
    assert any(
        "loss_scenarios[s2].causal_categories: names no such id" in p for p in found
    )


def test_a_category_disposition_accounts_for_a_seed_without_a_factor():
    data = reply_dict("UCA-1")
    data["causal_factors"].pop(3)
    data["loss_scenarios"][1]["requires"] = ["f3"]
    data["category_dispositions"] = [
        {"causal_category": "controlled_process", "reason": "No process."}
    ]
    assert problems(data) == ()


# Consolidation.


def consolidated(data: dict) -> Stage5UcaOutput:
    return consolidate(parse(data), FACTOR_JACCARD, REQUIREMENT_JACCARD)


def with_factors(*factors: dict, scenarios=None, requirements=None) -> dict:
    data = reply_dict("UCA-1")
    data["causal_factors"] = list(factors)
    data["loss_scenarios"] = scenarios if scenarios is not None else []
    data["requirements"] = requirements if requirements is not None else []
    return data


def test_the_recorded_pair_fac_30_and_fac_47_is_one_factor():
    data = with_factors(
        factor(
            "fac30",
            3,
            RECORDED_30,
            seed_ref="SD-3",
            locus_ref="E-3",
            origin="environment",
        ),
        factor(
            "fac47",
            3,
            RECORDED_47,
            seed_ref="SD-3",
            locus_ref="E-3",
            origin="environment",
        ),
    )
    out = consolidated(data)
    assert [f.temp_id for f in out.causal_factors] == ["F1"]


def test_the_recorded_pair_fac_28_and_fac_756_is_one_factor():
    first = factor("fac28", 1, RECORDED_28, decision_part="responsibility")
    second = factor("fac756", 1, RECORDED_756, decision_part=None)
    out = consolidated(with_factors(second, first))
    assert len(out.causal_factors) == 1
    assert out.causal_factors[0].decision_part == "responsibility"


def test_the_recorded_pair_is_below_the_plain_token_jaccard():
    from asago_stpa.pipeline.validators.common import jaccard

    assert jaccard(RECORDED_28, RECORDED_756) < FACTOR_JACCARD
    assert (
        jaccard(content_text(RECORDED_28), content_text(RECORDED_756)) >= FACTOR_JACCARD
    )


def test_a_merged_factor_is_replaced_in_the_scenarios():
    data = with_factors(
        factor("a", 1, RECORDED_28),
        factor("b", 1, RECORDED_756),
        factor("c", 2, "The reply comes from an outside sender.", seed_ref="SD-2"),
        scenarios=[scenario("s1", ["SD-1", "SD-2"], ["a", "b", "c"])],
    )
    out = consolidated(data)
    assert out.loss_scenarios[0].requires == ("F1", "F2")


@pytest.mark.parametrize(
    ("second"),
    [
        factor("b", 2, RECORDED_756, seed_ref="SD-2"),
        factor("b", 1, RECORDED_756, origin="human_flaw"),
        factor("b", 1, "The assistant also forgets to log the payment in the books."),
    ],
    ids=["other class", "other origin", "different cause"],
)
def test_factors_that_differ_are_kept(second):
    out = consolidated(with_factors(factor("a", 1, RECORDED_28), second))
    assert len(out.causal_factors) == 2


def test_a_merged_adversarial_factor_keeps_its_assumption():
    data = reply_dict("UCA-1")
    data["causal_factors"].append(
        factor(
            "f2b",
            2,
            "An outside sender mails a reply that looks like the owner's, "
            "UCA-1 an outside sender mails a reply that looks like the owner's",
            seed_ref="SD-2",
            locus_ref="IF-1",
            origin="adversarial",
            adversary_ref="adv1",
        )
    )
    out = consolidated(data)
    adversarial = [f for f in out.causal_factors if f.origin == "adversarial"]
    assert len(adversarial) == 1 and adversarial[0].adversary_ref == "adv1"


def test_two_actors_with_one_role_and_entity_merge_and_their_assumptions_with_them():
    data = reply_dict("UCA-1")
    data["actors"].append({"temp_id": "a2", "role": "counterparty", "entity_ref": None})
    twin = dict(data["adversary_assumptions"][0])
    twin.update(temp_id="adv2", actor_ref="a2", verbs=["impersonate", "inject"])
    twin["prerequisites"] = ["a stolen address"]
    data["adversary_assumptions"].append(twin)
    out = consolidated(data)
    assert [a.temp_id for a in out.actors] == ["a1"]
    (assumption,) = out.adversary_assumptions
    assert assumption.prerequisites == ("a stolen address",)
    assert all(f.adversary_ref in (None, "adv1") for f in out.causal_factors)


def test_scenarios_that_join_the_same_factors_merge_and_keep_the_refined_one():
    data = reply_dict("UCA-1")
    twin = scenario("s1b", ["SD-1", "SD-2"], ["f2", "f1"], status="open", reason="x")
    data["loss_scenarios"].append(twin)
    data["requirements"][0]["loss_scenario_refs"] = ["s1", "s1b"]
    out = consolidated(data)
    assert len(out.loss_scenarios) == 2
    assert out.loss_scenarios[0].status == "refined"
    assert {r.loss_scenario_refs for r in out.requirements} == {("S1",), ("S2",)}


def test_requirements_with_the_same_words_merge_and_join_their_scenarios():
    data = reply_dict("UCA-1")
    data["requirements"] = [
        requirement("r1", ["s1"], "The system must pay only on the owner's reply."),
        requirement("r2", ["s2"], "The system must only pay on the owner's reply!"),
    ]
    out = consolidated(data)
    (merged,) = out.requirements
    assert merged.loss_scenario_refs == ("S1", "S2")


def test_requirements_of_other_directions_stay_apart():
    data = reply_dict("UCA-1")
    data["requirements"] = [
        requirement("r1", ["s1"], "The system pays on the owner's reply."),
        requirement(
            "r2", ["s2"], "The system pays on the owner's reply.", direction="forbidden"
        ),
    ]
    assert len(consolidated(data).requirements) == 2


def test_the_result_does_not_depend_on_the_order_or_names_of_the_reply():
    data = reply_dict("UCA-1")
    shuffled = json.loads(json.dumps(data))
    rng = random.Random(7)
    for key in (
        "causal_factors",
        "loss_scenarios",
        "requirements",
        "context_knowledge",
    ):
        rng.shuffle(shuffled[key])
    rename = {"f1": "zz9", "f2": "aa1", "f3": "m", "f4": "k"}
    for f in shuffled["causal_factors"]:
        f["temp_id"] = rename[f["temp_id"]]
    for s in shuffled["loss_scenarios"]:
        s["requires"] = [rename[x] for x in s["requires"]]
    assert consolidated(shuffled).model_dump() == consolidated(data).model_dump()


def test_consolidation_keeps_a_sound_reply_sound():
    out = consolidated(reply_dict("UCA-1"))
    assert check_output(SLICE, out) == ()


def test_a_placeholder_assumption_is_told_to_give_empty_lists_instead():
    data = reply_dict("UCA-1")
    data["adversary_assumptions"][0].update(
        actor_ref="none", locus_ref="none", verbs=[]
    )
    found = problems(data)
    assert any(
        "looks like a placeholder" in p and "empty lists" in p and "adv1" in p
        for p in found
    )


def test_a_real_assumption_with_an_unknown_actor_is_not_called_a_placeholder():
    data = reply_dict("UCA-1")
    data["adversary_assumptions"][0]["actor_ref"] = "zz"
    assert not any("placeholder" in p for p in problems(data))


@pytest.mark.parametrize(
    "change",
    [
        {"actor_ref": "zz", "locus_ref": "E-2"},
        {"actor_ref": "a1", "locus_ref": "E-2"},
        {"actor_ref": "zz", "locus_ref": "L-9", "verbs": ["inject"]},
    ],
)
def test_an_assumption_that_is_only_partly_empty_is_not_a_placeholder(change):
    data = reply_dict("UCA-1")
    data["adversary_assumptions"][0].update({"verbs": [], **change})
    assert not any("placeholder" in p for p in problems(data))


def test_a_placeholder_is_named_even_when_the_reply_also_lists_a_placeholder_actor():
    data = reply_dict("UCA-1")
    data["actors"].append({"temp_id": "none", "role": "other", "entity_ref": None})
    data["adversary_assumptions"][0].update(
        actor_ref="none", locus_ref="none", verbs=[]
    )
    assert any("looks like a placeholder" in p for p in problems(data))


def test_an_assumption_whose_actor_is_anchored_to_an_entity_is_not_a_placeholder():
    data = reply_dict("UCA-1")
    data["actors"][0]["entity_ref"] = "E-2"
    data["adversary_assumptions"][0].update(locus_ref="none", verbs=[])
    assert not any("placeholder" in p for p in problems(data))


def completion_problems(kind: str, role: str | None, completion=None):
    data = reply_dict("UCA-1")
    obs = data["requirements"][0]["observability"]
    obs.update(evidence_kind=kind, observation_role=role, completion=completion)
    obs["source_outcome"] = "the record was removed" if role == "proxy" else None
    return [p for p in problems(data) if "completion" in p and "needs" in p]


def test_a_state_read_with_no_role_needs_a_completion_too():
    assert completion_problems("state", None)
    assert completion_problems("state", "source")
    assert not completion_problems("state", None, "the read shows a copy only")


def test_an_outcome_with_no_role_needs_a_completion_and_a_source_outcome_needs_none():
    assert completion_problems("outcome", None)
    assert not completion_problems("outcome", "source")
