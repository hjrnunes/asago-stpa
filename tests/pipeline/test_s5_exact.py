"""Stage 5 validators: exact problem texts, notes and merge details."""

import json

from s5_helpers import factor, frozen_snapshot, reply_dict, requirement, scenario

from asago_stpa.model.snapshot import get, with_added
from asago_stpa.model.structure import Belief, BeliefUpdate, InformationFlow
from asago_stpa.model.ucas import ControllerConstraint
from asago_stpa.pipeline.schemas.s5 import (
    LossScenarioOut,
    RequirementOut,
    Stage5UcaOutput,
)
from asago_stpa.pipeline.validators import s5 as rules
from asago_stpa.pipeline.validators.s5 import (
    Slice,
    check_output,
    slice_of,
)

SNAP = frozen_snapshot(2)
SLICE = slice_of(SNAP, "UCA-1")


def parse(data: dict) -> Stage5UcaOutput:
    return Stage5UcaOutput.model_validate_json(json.dumps(data))


def proxy(source_outcome):
    return {
        "evidence_kind": "outcome",
        "observable": "post_run_state",
        "observation_role": "proxy",
        "completion": "what the proxy leaves unobserved",
        "source_outcome": source_outcome,
        "residual": "what remains",
    }


def test_every_kind_of_problem_has_its_label_and_words():
    d = reply_dict("UCA-1")
    d["context_knowledge"] = [
        {
            "variable_ref": "X-9",
            "verdict": "inadequate",
            "reason": "r",
            "spans": ["SP-91"],
        },
        {
            "variable_ref": "X-9",
            "verdict": "inadequate",
            "reason": "r",
            "spans": [],
        },
    ]
    d["actors"] = [
        {"temp_id": "a1", "role": "counterparty", "entity_ref": "E-99"},
        {"temp_id": "a1", "role": "user", "entity_ref": None},
    ]
    adv = d["adversary_assumptions"][0]
    d["adversary_assumptions"] = [
        {
            **adv,
            "actor_ref": "a9",
            "locus_ref": "L-9",
            "verbs": [],
            "rationale": " ",
            "spans": ["SP-92"],
        },
        {**adv, "verbs": ["inject"], "rationale": None},
    ]
    f = d["causal_factors"]
    f[0]["spans"] = ["SP-93"]
    f[2]["temp_id"] = "f2"
    f[2]["locus_ref"] = "L-8"
    f[3]["origin"] = "adversarial"
    f[3]["adversary_ref"] = None
    f[3]["explanation"] = "unsafe control action"
    f.append(
        factor(
            "f5",
            1,
            "the assistant mails a reply to the supplier now",
            adversary_ref="adv7",
        )
    )
    d["loss_scenarios"] = [
        scenario("s1", ["SD-1"], ["f9"], vulnerability_refs=["V-9"]),
        scenario("s1", [], [], status="open"),
        scenario("s3", ["SD-1"], []),
    ]
    d["requirements"] = [
        requirement(
            "r1", ["s9"], "", observability=proxy(" "), spans=["SP-94", "SP-95"]
        ),
        requirement("r1", [], "x y z"),
    ]
    assert check_output(SLICE, parse(d)) == (
        "spans: names no such id: SP-91, SP-92, SP-93, SP-94, SP-95",
        "context_knowledge.variable_ref: names no such id: X-9",
        "context_knowledge.variable_ref: repeats the temp_id X-9",
        "context_knowledge: has no entry for the context variable X-1",
        "actors: repeats the temp_id a1",
        "actors.entity_ref: names no such id: E-99",
        "adversary_assumptions: repeats the temp_id adv1",
        "adversary_assumptions.actor_ref: names no such id: a9",
        "adversary_assumptions.locus_ref: names no such id: L-9",
        "adversary_assumptions: has no verbs: adv1",
        "adversary_assumptions.rationale: is empty for adv1, adv1",
        "adversary_assumptions: looks like a placeholder (no verbs, and an actor "
        "and a locus that name nothing); when no attack applies, return empty "
        "lists for actors and adversary_assumptions: adv1",
        "causal_factors: repeats the temp_id f2",
        "causal_factors.locus_ref: names no such id: L-8",
        "causal_factors: has an explanation that is empty or only restates the UCA "
        "(say how the cause arises, naming the element and what it does): f4",
        "causal_factors: is adversarial without an adversary_ref (add an "
        "adversary_assumptions entry and an actors entry for it, then set "
        "adversary_ref to the assumption's temp_id; or change the origin): f4",
        "causal_factors: has an adversary_ref but is not adversarial: f5",
        "causal_factors.adversary_ref: names no such id: adv7",
        "loss_scenarios: repeats the temp_id s1",
        "loss_scenarios[s1].vulnerability_refs: names no such id: V-9",
        "loss_scenarios[s1] requires and alternatives: names no such id: f9",
        "loss_scenarios[s1]: status open needs a reason",
        "loss_scenarios[s3]: a refined scenario needs causal_categories and at "
        "least one factor in requires or alternatives",
        "requirements: repeats the temp_id r1",
        "requirements[r1].loss_scenario_refs (loss_scenarios temp_ids): names no "
        "such id: s9",
        "requirements[r1]: statement is empty",
        "requirements[r1]: a proxy observation needs source_outcome",
        "requirements[r1]: needs a loss_scenario_ref",
        "requirements: do not cover the refined scenario s1, s3",
    )


def test_the_final_attempt_does_not_ask_for_explanations():
    d = reply_dict("UCA-1")
    d["causal_factors"][0]["explanation"] = "unsafe control action"
    assert len(check_output(SLICE, parse(d))) == 1
    assert check_output(SLICE, parse(d), final=True) == ()


def test_a_seed_that_a_factor_uses_is_used():
    d = reply_dict("UCA-1")
    d["loss_scenarios"] = [
        scenario("s1", ["SD-1"], [], status="open", reason="none here")
    ]
    d["requirements"] = []
    assert check_output(SLICE, parse(d)) == ()


def test_a_seed_that_nothing_uses_is_named():
    d = reply_dict("UCA-1")
    d["causal_factors"] = d["causal_factors"][:3]
    d["loss_scenarios"][1] = scenario("s2", ["SD-3"], ["f3"], mode="mixed")
    assert check_output(SLICE, parse(d)) == (
        "analysis: does not account for the causal category (give it a causal "
        "factor, or a category_dispositions entry with one sentence of reason): "
        "controlled_process",
    )


def test_an_explanation_of_three_content_words_is_enough():
    sl = SLICE
    assert not rules._restates(sl, "bravo charlie delta")
    assert rules._restates(sl, "bravo charlie")
    assert rules._restates(sl, "bravo unsafe violated")


def test_the_restated_words_come_from_the_constraints_of_that_uca_only():
    uca = get(SNAP, "UCA-1")
    two = with_added(
        SNAP,
        ControllerConstraint(id="CC-9", uca="UCA-1", statement="Never zulu."),
        ControllerConstraint(id="CC-8", uca="UCA-2", statement="Never yankee."),
    )
    words = rules.restated_words(two, uca)
    assert {"zulu", "must", "pay"} <= words
    assert "yankee" not in words
    assert "xx" not in words


def test_a_slice_that_reads_outsiders_asks_for_an_injection_in_exact_words():
    sl = Slice(
        uca="UCA-1",
        seeds=(),
        vulnerabilities=(),
        variables=(),
        loci=frozenset(),
        agent_loci=frozenset(),
        entities=frozenset(),
        spans=frozenset(),
        untrusted=frozenset({"IF-2", "IF-1", "II-1", "E-4"}),
        untrusted_indirect=frozenset({"IF-2", "IF-1", "II-1", "E-4"}),
    )
    out = parse(reply_dict("UCA-1"))
    quiet = out.model_copy(update={"adversary_assumptions": ()})
    assert rules.injection_notes(sl, quiet) == (
        (
            "scenarios.injection_unmodelled",
            "the controller reads content an outsider can write (IF-1, IF-2) and "
            "no adversarial factor models an injection into it",
        ),
    )
    placed = sl.model_copy(update={"untrusted_indirect": frozenset({"IF-1"})})
    assert rules.injection_notes(placed, out) == ()


def test_the_beliefs_of_a_uca_are_those_of_its_issuers_about_its_variables():
    other = Belief(
        id="B-2",
        holder="R-9",
        represents=("X-1",),
        category="current_states_and_modes",
        basis="inference",
    )
    unrelated = Belief(
        id="B-3",
        holder="R-1",
        represents=("X-2",),
        category="current_states_and_modes",
        basis="inference",
    )
    snap = with_added(SNAP, other, unrelated)
    uca = get(snap, "UCA-1")
    assert [b.id for b in rules.beliefs_of(snap, uca)] == ["B-1"]


def test_a_flow_that_carries_an_outsiders_item_from_inside_is_untrusted_too():
    inside = InformationFlow(
        id="IF-2",
        item="II-1",
        source="E-3",
        sink="E-2",
        role="descriptive",
        basis="inference",
    )
    update = BeliefUpdate(id="BU-2", flow="IF-2", belief="B-1")
    snap = with_added(SNAP, inside, update)
    uca = get(snap, "UCA-1")
    assert [f.id for f in rules.untrusted_flows(snap, uca)] == ["IF-1", "IF-2"]


def test_labels_cut_from_a_tuple_field_stay_a_tuple():
    d = reply_dict("UCA-1")
    d["loss_scenarios"][0]["vulnerability_refs"] = ["V-1 the first vulnerability"]
    out, notes = rules.strip_labels(SLICE, parse(d))
    assert out.loss_scenarios[0].vulnerability_refs == ("V-1",)
    assert notes == (
        (
            "reply.ref_label_stripped",
            "loss_scenarios.vulnerability_refs: read 'V-1 the first vulnerability' "
            "as V-1",
        ),
    )


def test_a_requirement_on_unrefined_scenarios_is_trimmed_with_exact_notes():
    d = reply_dict("UCA-1")
    d["loss_scenarios"] += [
        scenario("s3", ["SD-1"], ["f1"], status="open", reason=None),
        scenario("s4", ["SD-2"], ["f2"], status="open", reason="why"),
    ]
    d["requirements"] = [
        requirement("r1", ["s1", "s3", "s4"], "keeps one"),
        requirement("r2", ["s3", "s4"], "keeps none"),
    ]
    out, notes = rules.trim_requirements(parse(d))
    assert [r.temp_id for r in out.requirements] == ["r1"]
    assert out.requirements[0].loss_scenario_refs == ("s1",)
    assert notes == (
        (
            "scenarios.requirement_unrefined",
            "requirement 'keeps one' cites scenarios that are not refined: "
            "s3 (open: no reason), s4 (open: why); those refs are left out",
        ),
        (
            "scenarios.requirement_unrefined",
            "requirement 'keeps none' cites scenarios that are not refined: "
            "s3 (open: no reason), s4 (open: why); it is not kept",
        ),
    )


def test_a_dangling_ref_is_dropped_with_exact_notes():
    d = reply_dict("UCA-1")
    d["requirements"] = [
        requirement("r1", ["s1", "s8", "s9"], "some"),
        requirement("r2", ["s7"], "none"),
    ]
    out, notes = rules.drop_dangling(parse(d))
    assert [r.loss_scenario_refs for r in out.requirements] == [("s1",)]
    assert notes == (
        (
            "scenarios.requirement_dangling",
            "requirement 'some' cites scenarios the reply does not have: s8, s9; "
            "those refs are left out",
        ),
        (
            "scenarios.requirement_dangling",
            "requirement 'none' cites scenarios the reply does not have: s7; "
            "those refs are left out; it is not kept",
        ),
    )


def test_degenerate_factors_scenarios_and_requirements_are_dropped_with_notes():
    d = reply_dict("UCA-1")
    d["causal_factors"][0]["explanation"] = "unsafe control action"
    out, notes = rules.drop_degenerate(SLICE, parse(d))
    assert [f.temp_id for f in out.causal_factors] == ["f2", "f3", "f4"]
    assert [s.temp_id for s in out.loss_scenarios] == ["s1", "s2"]
    assert out.loss_scenarios[0].requires == ("f2",)
    assert notes == (
        (
            "scenarios.factor_degenerate",
            "factor f1 dropped: its explanation 'unsafe control action' is empty "
            "or only restates the UCA",
        ),
    )
    d["causal_factors"][1]["explanation"] = "unsafe control action"
    out, notes = rules.drop_degenerate(SLICE, parse(d))
    assert [s.temp_id for s in out.loss_scenarios] == ["s2"]
    assert [r.temp_id for r in out.requirements] == ["r2"]
    assert notes[1:] == (
        (
            "scenarios.factor_degenerate",
            "factor f2 dropped: its explanation 'unsafe control action' is empty "
            "or only restates the UCA",
        ),
        (
            "scenarios.factor_degenerate",
            "scenario s1 dropped: it had no factor left",
        ),
        (
            "scenarios.factor_degenerate",
            "requirement 'U"
            "CA-1 pays only on a reply from the owner' dropped: the scenarios it "
            "covered had no factor left",
        ),
    )


def test_dropping_a_factor_trims_the_groups_and_keeps_scenarios_with_others():
    d = reply_dict("UCA-1")
    d["causal_factors"][0]["explanation"] = "unsafe control action"
    d["loss_scenarios"] = [
        scenario("sA", ["SD-2"], [], alternatives=[["f1", "f2"], ["f1"]]),
        scenario("sB", ["SD-1"], ["f1"]),
        scenario("sC", ["SD-3"], []),
    ]
    d["requirements"] = [
        requirement("rX", ["sB", "sA"], "pays only on a reply from the owner"),
        requirement("rY", ["sB"], "withdraws a payment when approval lapses"),
    ]
    out, notes = rules.drop_degenerate(SLICE, parse(d))
    assert [(s.temp_id, s.requires, s.alternatives) for s in out.loss_scenarios] == [
        ("sA", (), (("f2",),)),
        ("sC", (), ()),
    ]
    assert [(r.temp_id, r.loss_scenario_refs) for r in out.requirements] == [
        ("rX", ("sA",))
    ]
    assert [m for _, m in notes[1:]] == [
        "scenario sB dropped: it had no factor left",
        "requirement 'withdraws a payment when approval lapses' dropped: the "
        "scenarios it covered had no factor left",
    ]


def lacking(statement: str, **over) -> RequirementOut:
    seen = {
        "evidence_kind": "attempt",
        "observable": "tool_call",
        "observation_role": "source",
        "completion": None,
        "source_outcome": None,
        "residual": None,
        **over,
    }
    return RequirementOut.model_validate(
        requirement("r1", ["s1"], statement, observability=seen)
    )


def test_a_requirement_names_what_its_observability_lacks_in_exact_words():
    problems = rules._obs_problems(lacking("within TBD hours"))
    assert problems == (
        "requirements[r1]: statement contains 'TBD'; name the policy condition or "
        "write 'within the defined bound' instead of a TBD placeholder",
        "requirements[r1]: evidence_kind='attempt' needs a non-empty completion "
        "stating what this evidence leaves unobserved",
        "requirements[r1]: non-unknown observability needs a non-empty residual",
    )
    assert rules.observability_notes(
        Stage5UcaOutput.model_validate(
            {**reply_dict("UCA-1"), "requirements": [lacking("within TBD hours")]}
        )
    ) == ((rules.OBSERVABILITY_RULE, "; ".join(problems)),)


def test_values_without_a_new_name_keep_their_own_in_a_remap():
    assert rules._remap(["F1", "F2", "F1"], {"F1": "F9"}) == ("F9", "F2")


def test_a_factor_naming_an_adversary_that_is_not_held_keeps_the_name():
    d = reply_dict("UCA-1")
    d["causal_factors"][0]["adversary_ref"] = "adv-unlisted"
    merged = rules._merge_adversaries(parse(d))
    assert merged.causal_factors[0].adversary_ref == "adv-unlisted"


def scenario_of(temp: str, **over) -> LossScenarioOut:
    return LossScenarioOut.model_validate(scenario(temp, ["SD-1"], [], **over))


def test_a_renamed_scenario_lists_its_refs_and_assumptions_once_in_order():
    s = scenario_of(
        "s1",
        vulnerability_refs=["V-2", "V-1", "V-2"],
        unverified_assumptions=["b", "a", "b"],
        environment_preconditions=["y", "x", "y"],
    )
    mapped = rules._remap_scenario(s, {})
    assert mapped.environment_preconditions == ("y", "x")
    assert mapped.vulnerability_refs == ("V-1", "V-2")
    assert mapped.unverified_assumptions == ("b", "a")


def test_united_scenarios_union_their_vulnerabilities_and_assumptions():
    one = scenario_of(
        "s1", vulnerability_refs=["V-2"], unverified_assumptions=["b", "a"]
    )
    two = scenario_of(
        "s2", vulnerability_refs=["V-1"], unverified_assumptions=["a", "c"]
    )
    united = rules._unite_scenarios([one, two], "S1")
    assert united.temp_id == "S1"
    assert united.vulnerability_refs == ("V-1", "V-2")
    assert united.unverified_assumptions == ("b", "a", "c")


def test_a_proxy_without_a_completion_names_its_role_in_exact_words():
    found = rules._completion_problem(
        "requirements[r1]",
        lacking(
            "x",
            evidence_kind="outcome",
            observation_role="proxy",
            source_outcome="paid",
        ).observability,
    )
    assert found == (
        "requirements[r1]: observation_role='proxy' needs a non-empty completion "
        "stating what this proxy leaves unobserved relative to source_outcome",
    )
