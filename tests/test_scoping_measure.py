"""The measurement script: mechanisms across inputs and cost across runs."""

import json

from scoping_measure import cost, defaulted, main, mechanisms


def print_of(label, category="controller_decision", uca_type="provided"):
    return {
        "action_label": label,
        "uca_type": uca_type,
        "causal_category": category,
        "locus_kind": "Entity",
        "origin": "agent_flaw",
    }


def analysis(scenarios: dict[str, list[dict]], flagged=(), requests=()) -> dict:
    return {
        "run": {
            "requests": len(requests),
            "questions": 3,
            "input_tokens": sum(r["input_tokens"] for r in requests),
            "output_tokens": sum(r["output_tokens"] for r in requests),
        },
        "snapshot": {
            "findings": [
                {"rule": "scenarios.vulnerabilities_defaulted", "subjects": [s]}
                for s in flagged
            ],
            "requests": list(requests),
        },
        "handoff": {
            "scenario_facts": [
                {"loss_scenario": k, "fingerprints": v} for k, v in scenarios.items()
            ]
        },
    }


def test_a_scenario_with_defaulted_vulnerabilities_is_counted_apart():
    a = analysis({"LS-1": [print_of("a")], "LS-2": []}, flagged=["LS-2", "LS-2"])
    assert defaulted(a) == {"LS-2"}


def test_a_pitch_mechanism_is_found_again_by_structure_not_by_label():
    pitch = analysis(
        {
            "LS-1": [print_of("send a note")],
            "LS-2": [print_of("send a note", "control_path", "not_provided")],
        }
    )
    production = analysis(
        {
            "LS-7": [print_of("email the owner")],
            "LS-8": [print_of("pay", "inadequate_information")],
        }
    )
    result = mechanisms(pitch, production)
    assert result["pitch_mechanisms"] == 2
    assert result["found_in_production"] == 1
    assert result["missing_in_production"] == [
        "not_provided / control_path / Entity / agent_flaw"
    ]
    assert result["only_in_production"] == 1
    assert result["same_action_label_and_mechanism"] == 0


def test_a_defaulted_scenario_is_left_out_of_the_comparison():
    pitch = analysis({"LS-1": [print_of("a")]}, flagged=["LS-1"])
    production = analysis({"LS-2": [print_of("b")]}, flagged=["LS-2"])
    result = mechanisms(pitch, production)
    assert result["pitch_mechanisms"] == 0
    assert result["defaulted_vulnerability_scenarios"] == {"pitch": 1, "production": 1}


def request(family, tokens, outcome="applied"):
    return {
        "family": family,
        "input_tokens": tokens,
        "output_tokens": tokens * 2,
        "outcome": outcome,
    }


def test_the_cost_counts_requests_and_tokens_by_family_with_the_change():
    before = analysis(
        {}, requests=[request("a", 10), request("a", 10), request("b", 5)]
    )
    after = analysis({}, requests=[request("a", 10, "decode_failed"), request("c", 20)])
    result = cost(before, after)
    assert result["before"]["requests"] == 3 and result["after"]["requests"] == 2
    assert result["change_percent"]["requests"] == -33.3
    assert result["families_before"]["a"] == {
        "requests": 2,
        "input_tokens": 20,
        "output_tokens": 40,
        "not_applied": 0,
    }
    assert result["families_after"]["a"]["not_applied"] == 1
    assert result["change_percent"]["questions"] == 0.0


def test_a_change_from_nothing_is_not_a_percentage():
    result = cost(analysis({}), analysis({}, requests=[request("a", 1)]))
    assert result["change_percent"]["requests"] is None


def test_the_command_prints_json(tmp_path, capsys):
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    one.write_text(json.dumps(analysis({"LS-1": [print_of("a")]})))
    two.write_text(json.dumps(analysis({"LS-1": [print_of("a")]})))
    assert main(["mechanisms", str(one), str(two)]) == 0
    assert json.loads(capsys.readouterr().out)["found_in_production"] == 1
    assert main(["cost", str(one), str(two)]) == 0
    assert "families_before" in json.loads(capsys.readouterr().out)
