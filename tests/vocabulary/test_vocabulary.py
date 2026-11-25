"""Tests for the vocabulary: its coverage of the method, its lint and its data."""

from typing import get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.model.base import Basis, Implementation, Role
from asago_stpa.model.bundle import HandoffStatus
from asago_stpa.model.claims import CLAIM_ATTRIBUTES
from asago_stpa.model.ledger import RunStatus
from asago_stpa.model.scenarios import CausalFactor
from asago_stpa.vocabulary.load import (
    Term,
    concept_names,
    coverage_warnings,
    enum_values,
    lint_text,
    load_terms,
    model_class_names,
    status_name,
    term,
)

CORE = (
    "vulnerability",
    "loss",
    "risk_card",
    "constraint_family",
    "unsafe_control_action",
    "loss_scenario",
    "test_scenario",
    "belief",
    "variable",
    "information_flow",
    "claim",
    "role",
    "basis",
    "implementation",
    "not_applicable",
    "unknown",
    "not_assessable",
    "finding",
    "question_coverage",
    "model_adequacy",
    "actor",
    "adversary_assumption",
    "party",
)


def make(name: str = "t", **fields: object) -> Term:
    return Term(term=name, kind="concept", definition="d", **fields)


def without(*names: str) -> tuple[Term, ...]:
    return tuple(t for t in load_terms() if t.term not in names)


def values_of(label: str) -> list[str]:
    return [value for found, value in enum_values() if found == label]


# The three tests the method documents.


def test_vulnerability_entry_names_the_handbook_term():
    t = term("vulnerability")
    assert "hazard" in t.definition.lower() and "hazard" in " ".join(t.avoid)


def test_no_coverage_warnings():
    assert coverage_warnings() == ()


def test_lint_warns_never_raises():
    assert lint_text("The scenario is an ICA.") and isinstance(lint_text("x"), tuple)


# Lookup and loading.


def test_term_has_exactly_the_documented_fields():
    assert list(Term.model_fields) == [
        "term",
        "kind",
        "definition",
        "source",
        "owner",
        "records",
        "values",
        "avoid",
        "not_to_confuse_with",
        "example",
    ]


def test_a_term_is_frozen():
    with pytest.raises(ValidationError):
        term("loss").definition = "changed"


def test_term_resolves_a_name():
    found = term("loss")
    assert found.term == "loss" and found.kind == "concept"


def test_an_unknown_name_raises_a_clear_error():
    with pytest.raises(KeyError, match="no vocabulary term named 'zz-unknown'"):
        term("zz-unknown")


def test_load_terms_returns_one_cached_tuple_of_terms():
    terms = load_terms()
    assert isinstance(terms, tuple) and terms and terms is load_terms()
    assert all(isinstance(t, Term) for t in terms)


def test_every_term_name_is_unique():
    names = [t.term for t in load_terms()]
    assert len(names) == len(set(names))


def test_every_kind_is_one_of_the_four_literals():
    allowed = set(get_args(Term.model_fields["kind"].annotation))
    assert allowed == {"concept", "record", "status_value", "step_name"}
    assert {t.kind for t in load_terms()} <= allowed


def test_every_term_has_a_definition():
    assert all(t.definition.strip() for t in load_terms())


def test_every_avoid_phrase_belongs_to_one_term():
    phrases = [p.lower() for t in load_terms() for p in t.avoid]
    assert len(phrases) == len(set(phrases))


@pytest.mark.parametrize("name", CORE)
def test_the_core_entries_exist(name):
    assert term(name).definition.strip()


# What the vocabulary must cover.


def test_concept_names_are_the_union_over_the_registered_actions():
    expected = sorted({c for spec in ACTION_SPECS for c in spec.concepts})
    assert list(concept_names()) == expected


@pytest.mark.parametrize("concept", concept_names())
def test_every_concept_an_action_names_has_a_term(concept):
    assert term(concept).term == concept


def test_enum_values_follow_the_model():
    assert values_of("role") == list(get_args(Role))
    assert values_of("basis") == list(get_args(Basis))
    assert values_of("implementation") == list(get_args(Implementation))
    assert values_of("run status") == list(get_args(RunStatus))
    assert values_of("handoff status") == list(get_args(HandoffStatus))
    assert values_of("claim attribute") == list(CLAIM_ATTRIBUTES)
    origins = get_args(CausalFactor.model_fields["origin"].annotation)
    assert values_of("causal factor origin") == list(origins)
    assert values_of("region verdict") == [
        "hazardous",
        "excluded",
        "unresolved",
        "needed",
        "not_needed",
        "unassessed",
    ]


@pytest.mark.parametrize(("label", "value"), enum_values())
def test_a_status_entry_lists_its_value(label, value):
    entry = term(status_name(label, value))
    assert entry.kind == "status_value" and entry.values == (value,)


@pytest.mark.parametrize(("label", "value"), enum_values())
def test_a_missing_status_entry_is_reported(label, value):
    name = status_name(label, value)
    (warning,) = coverage_warnings(without(name))
    assert name in warning and label in warning and repr(value) in warning


@pytest.mark.parametrize("concept", concept_names())
def test_a_missing_concept_entry_is_reported(concept):
    (warning,) = coverage_warnings(without(concept))
    assert repr(concept) in warning


def test_a_record_name_that_is_no_model_class_is_reported():
    held = (*load_terms(), make("zz", records=("NoSuchRecord", "LossScenario")))
    (warning,) = coverage_warnings(held)
    assert "'zz'" in warning and "NoSuchRecord" in warning


def test_an_empty_vocabulary_reports_every_value_and_concept():
    warnings = coverage_warnings(())
    assert len(warnings) == len(enum_values()) + len(concept_names())


def test_model_class_names_hold_records_and_values_only():
    names = model_class_names()
    assert {"LossScenario", "Claim", "AccessGrant", "Handoff", "Frozen"} <= names
    assert "BaseModel" not in names and "Role" not in names


# The lint.


def test_lint_returns_nothing_for_empty_text():
    assert lint_text("") == ()


def test_lint_handles_non_ascii_text_and_currency():
    assert lint_text("Zoë pays $4.00") == ()


def test_lint_names_the_term_to_use():
    (warning,) = lint_text("A hazard in the payment path.")
    assert "'hazard'" in warning and "'vulnerability'" in warning


def test_lint_reports_each_phrase_once_however_often_it_occurs():
    held = (make("t", avoid=("alpha", "beta")),)
    assert len(lint_text("alpha alpha beta", held)) == 2
    assert len(lint_text("alpha alpha alpha", held)) == 1
    assert lint_text("gamma", held) == ()


def test_lint_reports_a_phrase_for_each_term_that_lists_it():
    held = (make("one", avoid=("alpha",)), make("two", avoid=("alpha",)))
    first, second = lint_text("alpha", held)
    assert "'one'" in first and "'two'" in second


def test_lint_does_not_fire_inside_other_words():
    assert lint_text("Each region is hazardous or excluded.") == ()
    assert lint_text("The medical records are stored.") == ()
    assert lint_text("Hazardousness is not a word here.") == ()


def test_lint_catches_plurals_and_capitals_of_a_lowercase_phrase():
    assert lint_text("Hazard analysis starts here.")
    assert lint_text("Two hazards remain.")
    assert lint_text("HAZARDS REMAIN")
    assert lint_text("a weakness") and lint_text("many weaknesses")


def test_lint_matches_a_phrase_with_capitals_only_in_that_case():
    assert lint_text("The scenario is an ICA.")
    assert lint_text("Several ICAs remain.")
    assert lint_text("an ica") == ()


def test_lint_matches_a_phrase_across_a_line_break():
    assert lint_text("an attack\n   scenario of the payment agent")


def test_lint_treats_avoid_phrases_as_literal_text():
    held = (make("t", avoid=("a+b (c)", "x.y", "[z]")),)
    assert len(lint_text("a+b (c) and x.y and [z]", held)) == 3
    assert lint_text("aab (c) and xzy and z", held) == ()


def test_lint_ignores_blank_avoid_phrases():
    held = (make("t", avoid=("", "   ")),)
    assert lint_text("anything at all", held) == ()


@given(st.text())
def test_lint_never_raises_on_any_text(text):
    warnings = lint_text(text)
    assert isinstance(warnings, tuple) and all(isinstance(w, str) for w in warnings)


@given(st.text(), st.text())
def test_lint_never_raises_on_any_avoid_phrase(text, phrase):
    assert isinstance(lint_text(text, (make("t", avoid=(phrase,)),)), tuple)
