"""Tests for the canonical id prefixes and their allocation."""

import re
from typing import get_args

import pytest

import asago_stpa.model.base as base
from asago_stpa.ids import PREFIXES, constraint_id, id_prefix, next_ids, prefix_of

EXPECTED_PREFIXES = {
    "Span": "SP",
    "EntityScope": "ES",
    "ActionScope": "AS",
    "ToolElement": "TL",
    "Scope": "SCO",
    "Stakeholder": "ST",
    "Value": "VAL",
    "Loss": "L",
    "RiskDisposition": "RD",
    "Vulnerability": "V",
    "SystemConstraint": "SC",
    "SystemFunction": "F",
    "Entity": "E",
    "Responsibility": "R",
    "ResponsibilityAllocation": "RAL",
    "ResponsibilityConstraint": "RC",
    "Variable": "X",
    "Belief": "B",
    "ControlAction": "CA",
    "ControlFlow": "CF",
    "InformationItem": "II",
    "InformationFlow": "IF",
    "BeliefUpdate": "BU",
    "LoopConditionAssessment": "LA",
    "ConstraintActionAssessment": "CEA",
    "CoordinationAssessment": "COA",
    "ContextSelection": "CSN",
    "DomainConstraint": "DC",
    "ValueOrder": "VO",
    "ActionTransition": "AT",
    "VarDynamics": "VD",
    "ItemClassification": "IC",
    "Claim": "CL",
    "ClaimConflict": "CCF",
    "ClaimResolution": "RES",
    "ContextTable": "CT",
    "RegionJudgement": "RJ",
    "FunctionJudgement": "FJ",
    "UCA": "UCA",
    "ControlConflict": "CTC",
    "ControllerConstraint": "CC",
    "ContextKnowledgeAssessment": "CKA",
    "ScenarioSeed": "SD",
    "Actor": "A",
    "AdversaryAssumption": "ADV",
    "CausalFactor": "FAC",
    "CategoryDisposition": "CD",
    "RiskAttribution": "RAT",
    "LossScenario": "LS",
    "Requirement": "REQ",
    "ObservabilityAssessment": "OBS",
    "Finding": "FND",
    "Answer": "ANS",
    "DeterministicRun": "DR",
}


def test_next_ids_continue_after_highest():
    assert next_ids(["L-1", "L-7", "V-9"], "L", 2) == ("L-8", "L-9")


def test_constraint_ids():
    assert constraint_id("V-2", "prevent") == "SC-2a"
    assert constraint_id("V-2", "detect_minimise") == "SC-2b"


def test_prefixes_hold_the_planned_values():
    assert dict(PREFIXES) == EXPECTED_PREFIXES


def test_prefixes_are_unique_pairs_of_names_and_prefixes():
    names = [name for name, _ in PREFIXES]
    prefixes = [prefix for _, prefix in PREFIXES]
    assert len(set(names)) == len(names)
    assert len(set(prefixes)) == len(prefixes)
    assert all(re.fullmatch(r"[A-Z]+", prefix) for prefix in prefixes)


@pytest.mark.parametrize(
    ("record_type", "prefix"),
    [
        ("Stakeholder", "ST"),
        ("ClaimConflict", "CCF"),
        ("ClaimResolution", "RES"),
        ("Finding", "FND"),
        ("Answer", "ANS"),
        ("DeterministicRun", "DR"),
        ("Loss", "L"),
        ("UCA", "UCA"),
    ],
)
def test_prefix_of_names_the_prefix_of_a_record_type(record_type, prefix):
    assert prefix_of(record_type) == prefix


def test_prefix_of_rejects_an_unknown_record_type():
    with pytest.raises(KeyError, match="Question"):
        prefix_of("Question")
    with pytest.raises(KeyError):
        prefix_of("loss")


def test_alias_prefixes_are_known_prefixes():
    known = {prefix for _, prefix in PREFIXES}
    used = set()
    for name in dir(base):
        args = get_args(getattr(base, name))
        if len(args) == 2 and isinstance(args[1], base.Ref):
            used |= set(args[1].prefixes)
    assert used - known == {"TA"}


def test_next_ids_start_at_one_without_existing_ids():
    assert next_ids([], "L", 3) == ("L-1", "L-2", "L-3")
    assert next_ids(["V-1", "UCA-4"], "L", 1) == ("L-1",)


def test_next_ids_allocates_nothing_for_a_zero_count():
    assert next_ids(["L-1"], "L", 0) == ()


def test_next_ids_ignore_other_prefixes_that_share_a_start():
    existing = ["LS-9", "L-2", "A-3", "ADV-8", "L-x", "L-2a", "XL-40", "L-"]
    assert next_ids(existing, "L", 1) == ("L-3",)
    assert next_ids(existing, "A", 1) == ("A-4",)
    assert next_ids(existing, "ADV", 2) == ("ADV-9", "ADV-10")


def test_next_ids_compare_numbers_not_text():
    assert next_ids(["L-9", "L-10", "L-2"], "L", 1) == ("L-11",)


def test_next_ids_accept_any_iterable_once():
    assert next_ids((f"L-{i}" for i in (3, 1)), "L", 1) == ("L-4",)


def test_next_ids_do_not_skip_gaps_or_reuse_numbers():
    assert next_ids(["L-1", "L-5"], "L", 3) == ("L-6", "L-7", "L-8")


@pytest.mark.parametrize(
    ("vuln", "form", "expected"),
    [
        ("V-1", "prevent", "SC-1a"),
        ("V-12", "prevent", "SC-12a"),
        ("V-12", "detect_minimise", "SC-12b"),
    ],
)
def test_constraint_id_follows_the_vulnerability_number(vuln, form, expected):
    assert constraint_id(vuln, form) == expected


@pytest.mark.parametrize("bad", ["L-2", "V-", "V-2a", "SC-2", "V2", "", "V-2 "])
def test_constraint_id_rejects_anything_but_a_vulnerability_id(bad):
    with pytest.raises(ValueError, match="vulnerability"):
        constraint_id(bad, "prevent")


@pytest.mark.parametrize(
    ("item_id", "prefix"),
    [
        ("L-1", "L"),
        ("UCA-12", "UCA"),
        ("CCF-3", "CCF"),
        ("SC-2a", "SC"),
        ("SC-10b", "SC"),
        ("doc-use-case-4", "doc-use-case"),
    ],
)
def test_id_prefix_is_the_part_before_the_number(item_id, prefix):
    assert id_prefix(item_id) == prefix


@pytest.mark.parametrize(
    "item_id",
    ["R1", "", "L-", "-1", "L-x", "L-1ab", "L-1A", "L-1-", "L-1 ", "L-1\n"],
)
def test_id_prefix_of_an_id_without_the_shape_is_none(item_id):
    assert id_prefix(item_id) is None


def test_id_prefix_undoes_next_ids():
    for prefix in ("L", "RJ", "UCA"):
        assert {id_prefix(item) for item in next_ids([], prefix, 12)} == {prefix}
    assert id_prefix(constraint_id("V-7", "prevent")) == prefix_of("SystemConstraint")
