"""Stage 5 after scoping: category dispositions, vulnerabilities, observables,
access basis and the split of the handoff."""

import asyncio
import json

import pytest
from contract.builders import payments_complete
from helpers import FakeAcquirer, budgets
from pydantic import ValidationError
from s5_helpers import (
    category_of_seed,
    frozen_snapshot,
    reply_dict,
    scenario,
    seeds_of,
)

from asago_stpa.logic.eligibility import build_handoff, route_of
from asago_stpa.model.requirements import (
    ObservabilityAssessment,
    is_placeholder,
)
from asago_stpa.model.scenarios import CategoryDisposition
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE
from asago_stpa.pipeline.validators import s5 as rules
from asago_stpa.pipeline.validators.s5 import check_output, slice_of
from asago_stpa.vocabulary.load import load_agent_test, observables_for

KEY = "stage5_uca_analysis|UCA-1|"
SNAP = frozen_snapshot(1)
SLICE = slice_of(SNAP, "UCA-1")


def parse(data: dict) -> Stage5UcaOutput:
    return Stage5UcaOutput.model_validate_json(json.dumps(data))


def run(*replies: dict):
    acquirer = FakeAcquirer({KEY: [json.dumps(r) for r in replies]})
    return asyncio.run(
        run_pipeline(SNAP, acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,))
    ).snapshot


def without_process_factor(**edit) -> dict:
    """UCA-1 where the controlled_process seed has no cause."""
    data = reply_dict("UCA-1")
    sd = seeds_of("UCA-1")
    data["causal_factors"].pop(3)
    data["loss_scenarios"][1] = scenario("s2", [sd[3]], ["f3"])
    data["category_dispositions"] = [
        {"causal_category": category_of_seed(sd[4]), "reason": "No process."}
    ]
    return data | edit


def problems(data: dict) -> tuple[str, ...]:
    return check_output(SLICE, parse(data))


# Category dispositions.


def test_a_disposition_accounts_for_a_seed_and_becomes_a_record():
    snap = run(without_process_factor())
    (record,) = snap.category_dispositions
    assert (record.id, record.seed) == ("CD-1", seeds_of("UCA-1")[4])
    assert record.causal_category == "controlled_process"
    assert (record.status, record.reason) == ("not_applicable", "No process.")
    assert not [f for f in snap.findings if f.rule.startswith("scenarios.seed")]


def test_a_seed_with_neither_a_factor_nor_a_disposition_is_a_problem():
    data = without_process_factor(category_dispositions=[])
    assert problems(data) == (
        "analysis: does not account for the causal category (give it a causal "
        "factor, or a category_dispositions entry with one sentence of reason): "
        "controlled_process",
    )


def test_a_disposition_names_a_known_seed_once_with_a_reason():
    sd = seeds_of("UCA-1")
    data = without_process_factor(
        category_dispositions=[
            {"causal_category": category_of_seed(sd[4]), "reason": " "},
            {"causal_category": category_of_seed(sd[4]), "reason": "again"},
            {"causal_category": category_of_seed("SD-99"), "reason": "x"},
        ]
    )
    found = problems(data)
    assert (
        "category_dispositions: repeats the causal_category controlled_process" in found
    )
    assert any("category_dispositions.reason" in p for p in found)


def test_a_disposition_for_a_seed_with_a_factor_is_a_problem_until_the_last_try():
    sd = seeds_of("UCA-1")
    data = reply_dict("UCA-1")
    data["category_dispositions"] = [
        {"causal_category": category_of_seed(sd[1]), "reason": "none"}
    ]
    assert problems(data) == (
        "category_dispositions: gives a reason for a causal category that also "
        "has a causal factor (keep one): controller_decision",
    )
    assert check_output(SLICE, parse(data), final=True) == ()
    kept, notes = rules.drop_contradicted(parse(data))
    assert kept.category_dispositions == ()
    assert [rule for rule, _ in notes] == ["scenarios.disposition_contradicted"]


def test_a_seed_left_bare_by_a_dropped_factor_gets_a_noted_disposition():
    out = parse(without_process_factor(category_dispositions=[]))
    whole, notes = rules.account_for_seeds(SLICE, out)
    (added,) = whole.category_dispositions
    assert added.causal_category == "controlled_process"
    assert [rule for rule, _ in notes] == ["scenarios.seed_unaccounted"]
    again, none = rules.account_for_seeds(SLICE, whole)
    assert again == whole and none == ()


def test_dispositions_merge_by_seed_in_seed_order():
    data = without_process_factor()
    sd = seeds_of("UCA-1")
    data["category_dispositions"] = [
        {"causal_category": category_of_seed(sd[4]), "reason": "b"},
        {"causal_category": category_of_seed(sd[2]), "reason": "z"},
        {"causal_category": category_of_seed(sd[4]), "reason": "a"},
    ]
    merged = rules.consolidate(parse(data), 0.85, 0.9)
    assert [(d.causal_category, d.reason) for d in merged.category_dispositions] == [
        ("inadequate_information", "z"),
        ("controlled_process", "a"),
    ]


def test_a_disposition_record_needs_a_reason():
    with pytest.raises(ValidationError, match="reason"):
        CategoryDisposition(
            id="CD-1",
            seed="SD-1",
            causal_category="control_path",
            status="not_applicable",
            reason=" ",
        )


# Vulnerabilities.


def bare_scenario() -> dict:
    data = reply_dict("UCA-1")
    data["loss_scenarios"][0]["vulnerability_refs"] = []
    return data


def test_a_refined_scenario_without_a_vulnerability_is_a_problem():
    assert problems(bare_scenario()) == (
        "loss_scenarios: is refined without a vulnerability_ref (name at least one "
        "of V-1): s1",
    )
    assert check_output(SLICE, parse(bare_scenario()), final=True) == ()


def test_the_last_attempt_gives_the_scenario_the_vulnerabilities_of_its_uca():
    fixed, notes = rules.default_vulnerabilities(SLICE, parse(bare_scenario()))
    assert fixed.loss_scenarios[0].vulnerability_refs == SLICE.vulnerabilities
    assert [rule for rule, _ in notes] == ["scenarios.vulnerabilities_defaulted"]
    assert "took the vulnerabilities of its UCA" in notes[0][1]
    untouched, none = rules.default_vulnerabilities(SLICE, fixed)
    assert untouched == fixed and none == ()


def test_a_uca_without_vulnerabilities_leaves_the_scenario_open():
    sl = SLICE.model_copy(update={"vulnerabilities": ()})
    data = bare_scenario()
    data["loss_scenarios"][1]["vulnerability_refs"] = []
    out = parse(data)
    assert any("names no vulnerability" in p for p in check_output(sl, out))
    assert check_output(sl, out, final=True) == ()
    fixed, notes = rules.default_vulnerabilities(sl, out)
    first = fixed.loss_scenarios[0]
    assert (first.status, first.reason) == ("open", "its UCA has no vulnerability")
    assert all("s1" not in r.loss_scenario_refs for r in fixed.requirements)
    assert any("is left open" in m for _, m in notes)
    assert any("not kept" in m or "left out" in m for _, m in notes)


def test_the_stage_repairs_a_bare_scenario_and_says_so():
    data = bare_scenario()
    snap = run(data, data, data)
    assert all(s.vulnerabilities for s in snap.loss_scenarios)
    rule = "scenarios.vulnerabilities_defaulted"
    assert len([f for f in snap.findings if f.rule == rule]) == 1


# Observables and placeholders.


def with_observability(**over) -> dict:
    data = reply_dict("UCA-1")
    data["requirements"][0]["observability"].update(over)
    return data


def test_a_requirement_names_the_observable_a_test_reads():
    found = problems(with_observability(observable=None))
    assert found == (
        "requirements[r1]: observable None cannot carry evidence_kind outcome; "
        "use reply or tool_call or post_run_state",
    )
    unknown = with_observability(
        observable=None, evidence_kind="unknown", residual=None
    )
    assert problems(unknown) == ()


def test_an_observable_must_suit_the_evidence_kind():
    found = problems(
        with_observability(
            evidence_kind="state",
            observable="reply",
            completion="a stored state does not show the effect",
        )
    )
    assert found == (
        "requirements[r1]: observable 'reply' cannot carry evidence_kind state; "
        "use post_run_state",
    )
    suited = with_observability(
        evidence_kind="state",
        observable="post_run_state",
        completion="a stored state does not show the effect",
    )
    assert problems(suited) == ()


def test_the_kinds_an_observable_carries_come_from_the_vocabulary():
    assert observables_for("attempt") == ("reply", "tool_call")
    assert observables_for("result") == ("tool_call",)
    assert observables_for("outcome") == ("reply", "tool_call", "post_run_state")
    assert observables_for("unknown") == ()


def test_a_missing_observable_takes_the_first_that_suits_on_the_last_attempt():
    out = parse(with_observability(evidence_kind="reply", observable=None))
    assert rules.observability_notes(out)
    kept = rules.fill_observables(out).requirements[0]
    assert kept.observability.observable == "reply"
    named = parse(with_observability(evidence_kind="state", observable="reply"))
    assert rules.observability_notes(named)
    fixed = rules.fill_observables(named).requirements[0]
    assert fixed.observability.observable == "post_run_state"
    suited = parse(with_observability(evidence_kind="outcome", observable="tool_call"))
    kept = rules.fill_observables(suited).requirements[0]
    assert kept.observability.observable == "tool_call"
    unknown = parse(with_observability(evidence_kind="unknown", observable="reply"))
    cleared = rules.fill_observables(unknown).requirements[0]
    assert cleared.observability.observable is None


def test_observables_are_the_ones_of_the_agent_test_vocabulary():
    names = {o.name for o in load_agent_test().observe}
    assert names == {"reply", "tool_call", "post_run_state"}
    with pytest.raises(ValueError, match="observable"):
        parse(with_observability(observable="screen"))


@pytest.mark.parametrize("text", ["null", " None ", "N/A", "n/a"])
def test_a_placeholder_is_a_problem_in_completion_and_residual(text):
    assert is_placeholder(text)
    for name in ("completion", "residual"):
        found = problems(with_observability(**{name: text}))
        assert found == (
            f"requirements[r1]: {name} is the placeholder {text!r}; write a "
            "statement or null",
        )


def test_real_text_and_a_real_null_are_not_placeholders():
    assert not is_placeholder("Nothing was observed")
    assert not is_placeholder(None)
    assert problems(with_observability(completion=None)) == ()


def test_the_stage_reads_a_placeholder_on_the_last_attempt_as_no_text():
    data = with_observability(
        evidence_kind="outcome",
        observation_role="source",
        completion="null",
        source_outcome=None,
    )
    snap = run(data, data, data)
    assert all(o.completion is None for o in snap.observability)
    found = [f for f in snap.findings if f.rule == "scenarios.observability_incomplete"]
    assert found and "placeholder" in found[0].message


def test_an_assessment_record_rejects_a_placeholder():
    with pytest.raises(ValidationError, match="placeholder"):
        ObservabilityAssessment(
            id="OBS-1",
            requirement="REQ-1",
            evidence_kind="outcome",
            observable="post_run_state",
            completion=None,
            observation_role="source",
            source_outcome=None,
            residual="N/A",
        )


# Access basis.


def with_adversary(**over) -> dict:
    data = reply_dict("UCA-1")
    data["adversary_assumptions"][0].update(over)
    return data


def test_assumed_access_needs_a_rationale_and_evidenced_access_does_not():
    assert any(
        "rationale" in p
        for p in problems(with_adversary(access_basis="assumed", rationale=" "))
    )
    cited = with_adversary(access_basis="evidenced", rationale=None, spans=["SP-3"])
    assert problems(cited) == ()


def test_evidenced_access_needs_a_sentence_or_an_outsider_flow():
    found = problems(
        with_adversary(access_basis="evidenced", spans=[], locus_ref="E-2")
    )
    assert found == (
        "adversary_assumptions: has access_basis evidenced with no cited sentence "
        "and no locus that carries content an outsider writes (cite a sentence, or "
        "use assumed with a rationale): adv1",
    )
    sl = SLICE.model_copy(update={"untrusted": frozenset({"IF-1"})})
    data = with_adversary(access_basis="evidenced", spans=[], locus_ref="IF-1")
    assert check_output(sl, parse(data)) == ()


def test_the_stage_records_how_each_access_is_backed():
    cited = with_adversary(access_basis="evidenced", rationale=None, spans=["SP-3"])
    (evidenced,) = run(cited).adversary_assumptions
    assert evidenced.access_basis == "evidenced"
    assert evidenced.hypothetical is None
    assert [e.ref for e in evidenced.evidence] == ["SP-3", "IF-1"]
    (assumed,) = run(reply_dict("UCA-1")).adversary_assumptions
    assert assumed.access_basis == "assumed"
    assert assumed.hypothetical == assumed.uses
    assert assumed.evidence == ()


def test_merged_adversary_assumptions_keep_the_evidenced_basis():
    data = reply_dict("UCA-1")
    twin = dict(data["adversary_assumptions"][0], temp_id="adv2")
    twin["access_basis"] = "evidenced"
    data["adversary_assumptions"].append(twin)
    data["causal_factors"][2]["adversary_ref"] = "adv2"
    merged = rules.consolidate(parse(data), 0.85, 0.9)
    (only,) = merged.adversary_assumptions
    assert only.access_basis == "evidenced"
    assert only.rationale == "Anyone can mail the accounts mailbox."


# The split of the handoff.


def test_a_scenario_is_agent_testable_when_one_seed_keeps_its_uca():
    snap = payments_complete().snapshot
    assert route_of(snap, "LS-1") == "agent"
    assert route_of(snap, "LS-3") == "downstream"
    handoff = build_handoff(snap, "closed")
    assert handoff.agent_testable_scenarios == ("LS-1", "LS-2")
    assert handoff.downstream_fault_scenarios == ("LS-3",)
    assert handoff.bypass_scenarios == ()


def test_an_adversary_acting_without_the_agent_is_not_offered_to_anyone():
    snap = payments_complete().snapshot
    adversarial = tuple(
        f.model_copy(update={"origin": "adversarial", "adversary": "ADV-1"})
        if f.id == "FAC-4"
        else f
        for f in snap.causal_factors
    )
    snap = snap.model_copy(update={"causal_factors": adversarial})
    assert route_of(snap, "LS-3") == "bypass"
    handoff = build_handoff(snap, "closed")
    assert handoff.bypass_scenarios == ("LS-3",)
    assert handoff.downstream_fault_scenarios == ()
    assert [f.loss_scenario for f in handoff.scenario_facts] == ["LS-1", "LS-2"]


def test_a_run_with_only_downstream_faults_is_not_adequate():
    snap = payments_complete().snapshot
    held_back = tuple(
        s.model_copy(update={"status": "open", "reason": "not yet"})
        if s.id in {"LS-1", "LS-2"}
        else s
        for s in snap.loss_scenarios
    )
    handoff = build_handoff(
        snap.model_copy(update={"loss_scenarios": held_back}), "closed"
    )
    assert handoff.downstream_fault_scenarios == ("LS-3",)
    assert handoff.agent_testable_scenarios == ()
    assert handoff.status == "blocked"
