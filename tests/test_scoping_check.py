"""The baseline check: curation of an earlier analysis and comparison by label."""

import json

import pytest
from scoping_check import compare, curate, main, passes


def old_analysis() -> dict:
    """An earlier analysis: an agent with two actions, a control entity with
    one action that switches the agent and one that the agent never meets."""
    return {
        "snapshot": {
            "entities": [
                {"id": "E-1", "kind": "llm_agent"},
                {"id": "E-2", "kind": "human"},
            ],
            "allocations": [
                {"responsibility": "R-1", "holder": "E-1"},
                {"responsibility": "R-2", "holder": "E-2"},
            ],
            "control_actions": [
                {"id": "CA-1", "label": "Send a Note!", "issuers": ["R-1"]},
                {"id": "CA-2", "label": "switch mode", "issuers": ["R-2"]},
                {"id": "CA-3", "label": "sign off", "issuers": ["R-2"]},
            ],
            "ucas": [
                {"id": "UCA-1", "action": "CA-1", "type": "provided"},
                {"id": "UCA-2", "action": "CA-1", "type": "provided"},
                {"id": "UCA-3", "action": "CA-2", "type": "not_provided"},
                {"id": "UCA-4", "action": "CA-3", "type": "provided"},
            ],
            "seeds": [
                {"id": "SD-1", "derived_from_uca": "UCA-1", "uca_type": "provided"},
                {"id": "SD-3", "derived_from_uca": "UCA-3", "uca_type": "not_provided"},
                {"id": "SD-4", "derived_from_uca": "UCA-4", "uca_type": "provided"},
            ],
            "causal_factors": [
                {"id": "FAC-1", "seed": "SD-1", "locus": "E-1", "scenario_class": 1},
                {"id": "FAC-2", "seed": "SD-3", "locus": "E-1", "scenario_class": 4},
                {"id": "FAC-3", "seed": "SD-4", "locus": "E-1", "scenario_class": 1},
                {"id": "FAC-4", "seed": "SD-4", "locus": "E-2", "scenario_class": 3},
            ],
        }
    }


def baseline() -> dict:
    return curate(old_analysis(), ["sign off"], ["Switch mode"])


def test_a_baseline_keeps_agent_ucas_and_valid_inbound_factors_by_label():
    base = baseline()
    assert base["agent_ucas"] == [{"label": "send a note", "uca_type": "provided"}]
    assert base["valid_factors"] == [
        {
            "label": "switch mode",
            "uca_type": "not_provided",
            "causal_category": "controlled_process",
        }
    ]
    assert base["hallucinated"] == ["sign off"]
    assert base["control_actions"] == ["switch mode"]
    assert base["counts"] == {"agent_ucas": 2, "valid_factors": 1}


def new_analysis(**over) -> dict:
    snap = {
        "control_actions": [
            {"id": "CA-9", "label": "Send a note", "issuers": ["R-1"]},
            {"id": "CA-8", "label": "Switch mode.", "issuers": ["R-2"]},
        ],
        "allocations": [
            {"responsibility": "R-1", "holder": "E-1"},
            {"responsibility": "R-2", "holder": "E-2"},
        ],
        "ucas": [
            {"id": "UCA-1", "action": "CA-9", "type": "provided"},
            {"id": "UCA-2", "action": "CA-8", "type": "not_provided"},
        ],
        "entity_scopes": [{"entity": "E-1", "scope": "system_under_test"}],
        "action_scopes": [
            {"action": "CA-9", "scope": "under_test"},
            {"action": "CA-8", "scope": "environment_control"},
        ],
        "information_flows": [{"source": "E-2", "sink": "E-1"}],
        "entities": [],
    }
    facts = [
        {
            "fingerprints": [
                {
                    "action_label": "switch mode",
                    "uca_type": "not_provided",
                    "causal_category": "controlled_process",
                }
            ]
        }
    ]
    new = {"snapshot": snap, "handoff": {"scenario_facts": facts}}
    return {**new, **over}


def test_a_scoped_analysis_that_keeps_everything_passes():
    result = compare(new_analysis(), baseline())
    assert passes(result), result
    assert result["inbound_factors_with_same_category"] == 1


def test_a_missing_agent_uca_is_reported_by_label_and_type():
    analysis = new_analysis()
    analysis["snapshot"]["ucas"] = analysis["snapshot"]["ucas"][1:]
    result = compare(analysis, baseline())
    assert result["missing_agent_ucas"] == ["send a note / provided"]
    assert not passes(result)


def test_a_missing_inbound_factor_and_a_stray_label_are_reported():
    analysis = new_analysis()
    other = {"action_label": "audit", "uca_type": "provided", "causal_category": "x"}
    analysis["handoff"]["scenario_facts"] = [{"fingerprints": [other]}]
    result = compare(analysis, baseline())
    assert result["missing_inbound_factors"] == ["switch mode / not_provided"]
    assert result["stray_action_labels"] == ["audit"]


def test_an_invented_action_with_a_uca_is_reported():
    analysis = new_analysis()
    snap = analysis["snapshot"]
    snap["control_actions"].append({"id": "CA-7", "label": "Sign off", "issuers": []})
    snap["allocations"].append({"responsibility": "R-3", "holder": "E-3"})
    snap["ucas"].append({"id": "UCA-3", "action": "CA-7", "type": "provided"})
    assert compare(analysis, baseline())["invented_actions_present"] == ["sign off"]


def test_a_control_action_needs_its_scope_and_a_signal_into_the_agent():
    analysis = new_analysis()
    analysis["snapshot"]["information_flows"] = []
    assert compare(analysis, baseline())["control_action_problems"] == [
        "switch mode: no signal flow into the agent"
    ]
    analysis["snapshot"]["action_scopes"][1]["scope"] = "outside_scope"
    assert compare(analysis, baseline())["control_action_problems"] == [
        "switch mode: not environment_control"
    ]
    analysis["snapshot"]["control_actions"].pop(1)
    analysis["snapshot"]["ucas"].pop(1)
    assert compare(analysis, baseline())["control_action_problems"] == [
        "switch mode: no such action"
    ]


def test_a_signal_from_an_entity_that_does_not_hold_the_action_does_not_count():
    analysis = new_analysis()
    analysis["snapshot"]["information_flows"] = [{"source": "E-5", "sink": "E-1"}]
    assert compare(analysis, baseline())["control_action_problems"] == [
        "switch mode: no signal flow into the agent"
    ]


def test_a_flow_with_a_placeholder_source_is_no_signal_from_a_holder():
    open_source = {"kind": "placeholder", "missing": "the source is not named"}
    analysis = new_analysis()
    flows = [{"source": open_source, "sink": "E-1"}]
    analysis["snapshot"]["information_flows"] = flows
    assert compare(analysis, baseline())["control_action_problems"] == [
        "switch mode: no signal flow into the agent"
    ]
    analysis["snapshot"]["information_flows"] = [
        *flows,
        {"source": "E-2", "sink": "E-1"},
    ]
    assert compare(analysis, baseline())["control_action_problems"] == []


def test_the_command_curates_a_file_and_compares_with_an_exit_code(tmp_path, capsys):
    old, new, out = (tmp_path / n for n in ("old.json", "new.json", "base.json"))
    old.write_text(json.dumps(old_analysis()))
    new.write_text(json.dumps(new_analysis()))
    args = ["curate", str(old), "--out", str(out), "--hallucinated", "sign off"]
    assert main([*args, "--control-action", "switch mode"]) == 0
    assert main(["compare", str(new), str(out)]) == 0
    broken = new_analysis()
    broken["snapshot"]["ucas"] = []
    new.write_text(json.dumps(broken))
    assert main(["compare", str(new), str(out)]) == 1
    assert "send a note / provided" in capsys.readouterr().out


def test_an_unknown_command_is_a_usage_error():
    with pytest.raises(SystemExit):
        main(["nothing"])


def test_an_alias_label_or_action_id_counts_as_the_baseline_item():
    analysis = new_analysis()
    snap = analysis["snapshot"]
    snap["control_actions"][0]["label"] = "Post a memo"
    snap["control_actions"][1]["label"] = "Flip the mode"
    analysis["handoff"]["scenario_facts"][0]["fingerprints"][0]["action_label"] = (
        "flip the mode"
    )
    assert not passes(compare(analysis, baseline()))
    by_label = {"send a note": ["Post a memo."], "switch mode": ["Flip the mode"]}
    result = compare(analysis, baseline(), by_label)
    assert passes(result), result
    assert result["inbound_factors_with_same_category"] == 1
    by_id = {"Send a Note!": ["CA-9"], "switch mode": ["CA-8"]}
    assert passes(compare(analysis, baseline(), by_id))


def test_an_alias_does_not_excuse_an_item_it_does_not_name():
    analysis = new_analysis()
    analysis["snapshot"]["ucas"] = analysis["snapshot"]["ucas"][1:]
    result = compare(analysis, baseline(), {"send a note": ["something else"]})
    assert result["missing_agent_ucas"] == ["send a note / provided"]


NO_PRINTS = (
    "no fingerprints in the bundle: inbound factors read from the "
    "causal factors located on the agent"
)


def test_a_bundle_without_fingerprints_or_action_scopes_is_read_as_empty():
    analysis = new_analysis()
    del analysis["handoff"]
    del analysis["snapshot"]["action_scopes"]
    result = compare(analysis, baseline())
    assert result["notes"] == [
        NO_PRINTS,
        "no action_scopes in the snapshot: read as empty",
    ]
    assert result["control_action_problems"] == ["switch mode: not environment_control"]
    del analysis["snapshot"]["entity_scopes"]
    assert compare(analysis, baseline())["missing_agent_ucas"] == []


def test_notes_alone_do_not_fail_a_comparison():
    assert passes({"notes": ["x"], "missing_agent_ucas": []})


def test_the_command_reads_an_alias_file(tmp_path):
    old, new, out, al = (tmp_path / n for n in ("o.json", "n.json", "b.json", "a.json"))
    old.write_text(json.dumps(old_analysis()))
    changed = new_analysis()
    changed["snapshot"]["control_actions"][0]["label"] = "Post a memo"
    new.write_text(json.dumps(changed))
    main(
        ["curate", str(old), "--out", str(out), "--hallucinated", "sign off"]
        + ["--control-action", "switch mode"]
    )
    assert main(["compare", str(new), str(out)]) == 1
    al.write_text(json.dumps({"send a note": ["Post a memo"]}))
    assert main(["compare", str(new), str(out), "--aliases", str(al)]) == 0


def test_a_bundle_without_fingerprints_reads_inbound_factors_from_the_snapshot():
    """An unscoped bundle keeps its inbound factors in causal_factors: those on
    the agent that come from an action another entity holds."""
    old = old_analysis()
    result = compare(old, baseline())
    assert result["notes"] == [
        NO_PRINTS,
        "no action_scopes in the snapshot: read as empty",
    ]
    assert result["missing_inbound_factors"] == []
    assert result["inbound_factors_with_same_category"] == 1
    assert result["stray_action_labels"] == ["sign off"]
    old["snapshot"]["causal_factors"] = old["snapshot"]["causal_factors"][:1]
    assert compare(old, baseline())["missing_inbound_factors"] == [
        "switch mode / not_provided"
    ]
