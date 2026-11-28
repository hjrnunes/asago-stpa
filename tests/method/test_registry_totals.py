"""Tests for the registry as a whole: the totals of the method, the families, the
old codes, the counts of each step, and how the registry, the ownership tables and
the manifest agree."""

from collections import Counter

import pytest
from contract.builders import (
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)
from manifest import ACTION_MANIFEST
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES

from asago_stpa.logic.ledger_state import DESTINATION_STEPS
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import ACTION_SPECS, by_name, method_digest
from asago_stpa.views.project import EXTENSIONS

FOUR = (payments_complete, payments_partial, payments_blocked, empty_complete)
NAMES = [spec.name for spec in ACTION_SPECS]
OURS = {
    "relate_risks_to_losses",
    "check_risk_loss_tracing",
    "segment_sources",
    "seed_from_tool_schemas",
    "assess_belief_updates",
    "assess_requirement_observability",
    "check_claim_conflicts",
}
# Per step: the actions, the judgement and the deterministic ones; then the
# transcription, operationalisation and ours labels.
STEP_COUNTS = {
    "define_purpose": ((13, 11, 2), (5, 6, 2)),
    "model_control_structure": ((19, 14, 5), (5, 11, 3)),
    "identify_ucas": ((17, 8, 9), (7, 10, 0)),
    "identify_loss_scenarios": ((13, 10, 3), (7, 6, 0)),
    "derive_requirements": ((3, 2, 1), (0, 2, 1)),
    "all": ((1, 0, 1), (0, 0, 1)),
}


def test_method_totals():
    assert len(ACTION_SPECS) == 66
    assert Counter(s.kind for s in ACTION_SPECS) == {
        "judgement": 45,
        "deterministic": 21,
    }
    assert Counter(s.label for s in ACTION_SPECS) == {
        "transcription": 24,
        "operationalisation": 35,
        "ours": 7,
    }
    assert {s.name for s in ACTION_SPECS if s.label == "ours"} == OURS
    assert {c.name for c in ACTION_MANIFEST} == {s.name for s in ACTION_SPECS}


def test_every_judgement_action_is_in_exactly_one_family():
    fam = Counter(a for f in FAMILIES for a in f.actions)
    assert {s.name for s in ACTION_SPECS if s.kind == "judgement"} == set(fam)
    assert set(fam.values()) == {1}


def test_old_codes_resolve():
    assert by_name("C13").name == "assess_belief_updates"
    assert by_name("assess_source_authority").name == "assess_belief_updates"


def test_every_old_code_names_one_action_and_no_current_name():
    codes = [code for s in ACTION_SPECS for code in s.renamed_from]
    assert len(set(codes)) == len(codes)
    assert not set(codes) & set(NAMES)
    for spec in ACTION_SPECS:
        assert all(by_name(code) is spec for code in spec.renamed_from)


def test_the_registry_holds_sixty_six_distinct_names():
    assert len(set(NAMES)) == len(NAMES) == 66
    assert NAMES[-1] == "check_claim_conflicts"


@pytest.mark.parametrize("step", STEP_COUNTS)
def test_each_step_holds_the_planned_counts(step):
    held = [s for s in ACTION_SPECS if s.step == step]
    kinds = Counter(s.kind for s in held)
    labels = Counter(s.label for s in held)
    (total, judgement, deterministic), (cited, operational, ours) = STEP_COUNTS[step]
    assert (len(held), kinds["judgement"], kinds["deterministic"]) == (
        total,
        judgement,
        deterministic,
    )
    assert (
        labels["transcription"],
        labels["operationalisation"],
        labels["ours"],
    ) == (cited, operational, ours)


def test_the_steps_add_up_to_the_totals():
    assert sum(total for (total, _, _), _ in STEP_COUNTS.values()) == 66
    assert sum(judged for (_, judged, _), _ in STEP_COUNTS.values()) == 45
    assert sum(machine for (_, _, machine), _ in STEP_COUNTS.values()) == 21
    assert {s.step for s in ACTION_SPECS} == set(STEP_COUNTS)


def test_the_registry_runs_the_steps_in_method_order_with_the_claim_check_last():
    order = list(STEP_COUNTS)
    seen = [s.step for s in ACTION_SPECS]
    assert [step for step in order if step in seen] == list(dict.fromkeys(seen))
    assert seen[-1] == "all" and seen.count("all") == 1


def test_every_family_is_used_and_each_has_actions():
    assert len(FAMILIES) == 18
    assert all(f.actions for f in FAMILIES)
    used = {s.family for s in ACTION_SPECS if s.kind == "judgement"}
    assert used == {f.name for f in FAMILIES}


@pytest.mark.parametrize(
    "spec", [s for s in ACTION_SPECS if s.kind == "judgement"], ids=lambda s: s.name
)
def test_a_judgement_action_allows_the_extensions_of_its_family_row(spec):
    # An action that shows a group by default no longer allows it, though the
    # family row keeps it for the action that does not.
    assert set(spec.allowed_extensions) <= set(dict(EXTENSIONS)[spec.family])
    assert spec.allowed_extensions == tuple(
        e for e in dict(EXTENSIONS)[spec.family] if e in spec.allowed_extensions
    )


def test_a_deterministic_action_allows_no_extension():
    held = [s for s in ACTION_SPECS if s.kind == "deterministic"]
    assert len(held) == 21
    assert all(s.allowed_extensions == () for s in held)


def test_every_requires_and_gate_names_a_registered_action():
    for spec in ACTION_SPECS:
        assert set(spec.requires) <= set(NAMES), spec.name
        assert set(spec.gates) <= set(NAMES), spec.name


def test_every_action_follows_the_actions_it_requires():
    for position, spec in enumerate(ACTION_SPECS):
        assert set(spec.requires) <= set(NAMES[:position]), spec.name


def test_the_ownership_tables_hold_an_entry_for_every_action():
    assert set(OWNERSHIP_CREATES) == set(NAMES)
    assert set(OWNERSHIP_REVISES) == set(NAMES)
    for spec in ACTION_SPECS:
        assert set(spec.creates) == OWNERSHIP_CREATES[spec.name]
        assert set(spec.revises) == OWNERSHIP_REVISES[spec.name]


def test_the_manifest_holds_one_row_for_every_action_in_registry_order():
    assert [case.name for case in ACTION_MANIFEST] == NAMES
    assert len(ACTION_MANIFEST) == 66


def test_the_deterministic_actions_are_the_manifest_rows_with_no_answer():
    deterministic = {s.name for s in ACTION_SPECS if s.kind == "deterministic"}
    bare = {c.name for c in ACTION_MANIFEST if not c.answer_fields}
    assert len(deterministic) == 21
    assert deterministic == bare


def test_every_destination_names_a_registered_action_of_its_step():
    by_action = {s.name: s for s in ACTION_SPECS}
    for destination, step in DESTINATION_STEPS:
        assert by_action[destination].step == step


def test_every_scheduled_item_names_a_registered_action():
    for build in FOUR:
        snap = build().snapshot
        for spec in ACTION_SPECS:
            for subject in spec.enumerate(snap):
                assert subject.scheduled_into in (None, *NAMES), spec.name


def test_the_method_digest_is_stable_hex():
    first = method_digest()
    assert first == method_digest()
    assert len(first) == 64 and set(first) <= set("0123456789abcdef")
