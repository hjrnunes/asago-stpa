"""Tests for typed claims, conflicts and resolutions."""

import inspect
from itertools import product
from typing import get_args

import pytest
from model_builders import make_claim
from pydantic import BaseModel, ValidationError

import asago_stpa.model.claims as claims_module
from asago_stpa.model.base import (
    Duration,
    EvidenceRef,
    RefField,
    cube,
    reference_fields,
    references,
)
from asago_stpa.model.claims import (
    CLAIM_ATTRIBUTES,
    AbstractionValue,
    AccessValue,
    AuthorityValue,
    BindingValue,
    Claim,
    ClaimAttribute,
    ClaimConflict,
    ClaimResolution,
    ClaimScope,
    ClaimState,
    ClaimValue,
    ConfidentialityValue,
    ControlledByValue,
    DecisionRuleValue,
    DomainValue,
    EffectValue,
    EventRef,
    Examined,
    FreshnessValue,
    ImplementationValue,
    NotAssessableValue,
    Standing,
    UnknownValue,
)
from asago_stpa.model.structure import (
    BeliefCondition,
    DecisionCondition,
    InputCondition,
)

SPAN = EvidenceRef(kind="span", ref="SP-1")


def test_eleven_attributes_in_order():
    assert CLAIM_ATTRIBUTES == (
        "authority",
        "access",
        "effect",
        "binding",
        "freshness",
        "decision_rule",
        "implementation",
        "controlled_by",
        "abstraction",
        "confidentiality",
        "domain",
    )


def test_status_comes_from_payload():
    c = make_claim(
        value=UnknownValue(kind="unknown", note="not stated"),
        basis="assumption",
        rationale="no source",
    )
    assert c.status == "unknown"


def test_value_kind_must_match_attribute():
    with pytest.raises(ValidationError):
        make_claim(attribute="authority", value=DomainValue(kind="domain"))


def test_resolution_outcome_shapes():
    with pytest.raises(ValidationError):
        ClaimResolution(
            id="RES-1",
            conflict="CCF-1",
            against=(("CL-1", 0), ("CL-2", 0)),
            outcome="withdraw",
            keep=(),
            new_claims=(make_claim(),),
            reason="r",
            resolved_by="maria",
        )


# One valid value of every kind, keyed by its kind.

FRESHNESS_FIELDS = {
    "max_observation_age": None,
    "update_guarantee": "unknown",
    "update_interval": None,
    "invalidating_events": None,
    "validity_point": "decision",
    "allowable_age": None,
}
ATTRIBUTE_VALUES = {
    "authority": AuthorityValue(
        kind="authority", level="authoritative", observation="measures"
    ),
    "access": AccessValue(kind="access", actor="A-1"),
    "effect": EffectValue(kind="effect", result="paid"),
    "binding": BindingValue(kind="binding", tool_operation="TL-1"),
    "freshness": FreshnessValue(kind="freshness", **FRESHNESS_FIELDS),
    "decision_rule": DecisionRuleValue(kind="decision_rule", outcome="issue"),
    "implementation": ImplementationValue(
        kind="implementation", implementation="evidenced"
    ),
    "controlled_by": ControlledByValue(kind="controlled_by"),
    "abstraction": AbstractionValue(kind="abstraction", belief_value="approved"),
    "confidentiality": ConfidentialityValue(kind="confidentiality", level="may_read"),
    "domain": DomainValue(kind="domain"),
}
NON_ANSWERS = {
    "unknown": UnknownValue(kind="unknown", note="not stated"),
    "not_assessable": NotAssessableValue(
        kind="not_assessable", missing_input="the supplier list"
    ),
}
ALL_VALUES = ATTRIBUTE_VALUES | NON_ANSWERS

FITTING = [
    (attribute, kind)
    for attribute, kind in product(CLAIM_ATTRIBUTES, ALL_VALUES)
    if kind == attribute or kind in NON_ANSWERS
]
MISFITTING = [
    (attribute, kind)
    for attribute, kind in product(CLAIM_ATTRIBUTES, ALL_VALUES)
    if kind != attribute and kind not in NON_ANSWERS
]


def pair_id(pair):
    return f"{pair[0]}-{pair[1]}"


def test_the_value_union_has_one_model_per_attribute_and_non_answer():
    members = get_args(get_args(ClaimValue)[0])
    kinds = {get_args(model.model_fields["kind"].annotation)[0] for model in members}
    assert len(members) == 13
    assert kinds == set(CLAIM_ATTRIBUTES) | {"unknown", "not_assessable"}
    assert set(ALL_VALUES) == kinds


def test_the_attribute_literal_lists_the_same_eleven_attributes():
    assert get_args(ClaimAttribute) == CLAIM_ATTRIBUTES
    assert get_args(Claim.model_fields["attribute"].annotation) == CLAIM_ATTRIBUTES


def test_the_fit_tables_split_every_pairing():
    assert len(FITTING) == 11 + 11 * 2
    assert len(MISFITTING) == 11 * 13 - len(FITTING)


@pytest.mark.parametrize(("attribute", "kind"), FITTING, ids=pair_id)
def test_a_value_of_the_attribute_or_a_non_answer_fits(attribute, kind):
    claim = make_claim(attribute=attribute, value=ALL_VALUES[kind])
    assert claim.value == ALL_VALUES[kind]


@pytest.mark.parametrize(("attribute", "kind"), MISFITTING, ids=pair_id)
def test_a_value_of_another_attribute_is_rejected(attribute, kind):
    with pytest.raises(ValidationError, match="does not fit attribute"):
        make_claim(attribute=attribute, value=ALL_VALUES[kind])


@pytest.mark.parametrize(
    ("kind", "status"),
    [(kind, "known") for kind in ATTRIBUTE_VALUES]
    + [("unknown", "unknown"), ("not_assessable", "not_assessable")],
)
def test_the_status_follows_the_value_kind(kind, status):
    attribute = kind if kind in ATTRIBUTE_VALUES else "authority"
    assert make_claim(attribute=attribute, value=ALL_VALUES[kind]).status == status


def test_the_status_is_computed_not_stored():
    assert "status" not in Claim.model_fields
    assert "status" not in make_claim().model_dump()


# Evidence is required unless the basis is an assumption; a rationale is
# required unless the basis is the source itself.
BASIS_CASES = [
    ("source", (SPAN,), None, None),
    ("source", (SPAN,), "why", None),
    ("source", (), None, "evidence"),
    ("source", (), "why", "evidence"),
    ("inference", (SPAN,), "why", None),
    ("inference", (SPAN,), None, "rationale"),
    ("inference", (SPAN,), "", "rationale"),
    ("inference", (SPAN,), "   ", "rationale"),
    ("inference", (), "why", "evidence"),
    ("inference", (), None, "evidence|rationale"),
    ("assumption", (), "why", None),
    ("assumption", (SPAN,), "why", None),
    ("assumption", (), None, "rationale"),
    ("assumption", (SPAN,), None, "rationale"),
    ("assumption", (), "", "rationale"),
]


@pytest.mark.parametrize(
    ("basis", "evidence", "rationale", "problem"),
    BASIS_CASES,
    ids=[f"{b}-{len(e)}ev-{r!r}" for b, e, r, _ in BASIS_CASES],
)
def test_evidence_and_rationale_rules_follow_the_basis(
    basis, evidence, rationale, problem
):
    build = {"basis": basis, "evidence": evidence, "rationale": rationale}
    if problem is None:
        claim = make_claim(**build)
        assert (claim.evidence, claim.rationale) == (evidence, rationale)
    else:
        with pytest.raises(ValidationError, match=problem):
            make_claim(**build)


def test_a_claim_names_itself_in_a_basis_error():
    with pytest.raises(ValidationError, match="CL-7"):
        make_claim(id="CL-7", basis="source", evidence=())


def test_an_unknown_basis_is_rejected():
    with pytest.raises(ValidationError):
        make_claim(basis="guess")


def test_a_claim_needs_every_field_but_the_record_defaults():
    required = {name for name, f in Claim.model_fields.items() if f.is_required()}
    assert required == {
        "id",
        "subject",
        "attribute",
        "scope",
        "polarity",
        "value",
        "basis",
        "evidence",
        "rationale",
    }
    claim = make_claim()
    assert (claim.rev, claim.derived_from) == (0, ())


# Defaults the value and scope models promise.


def test_freshness_defaults_the_event_facts_to_unknown():
    value = FreshnessValue(kind="freshness", **FRESHNESS_FIELDS)
    assert (value.event_window, value.revalidation) == ("unknown", "unknown")
    required = {n for n, f in FreshnessValue.model_fields.items() if f.is_required()}
    assert required == {"kind", *FRESHNESS_FIELDS}


def test_effect_delays_and_withdrawability_default_to_none():
    value = EffectValue(kind="effect", result="paid")
    assert value.dispatch_delay is None
    assert value.delay is None
    assert value.withdrawable is None


def test_effect_keeps_the_two_delays_apart():
    value = EffectValue(
        kind="effect",
        result="paid",
        dispatch_delay=Duration(amount=1, unit="hour"),
        delay=Duration(amount=2, unit="day"),
        withdrawable=True,
    )
    assert value.dispatch_delay == Duration(amount=1, unit="hour")
    assert value.delay == Duration(amount=2, unit="day")
    assert value.withdrawable is True


def test_a_scope_applies_always_and_non_exhaustively_by_default():
    scope = ClaimScope(items=frozenset({"X-1"}))
    assert scope.conditions is None
    assert scope.exhaustive is False


def test_event_reference_has_no_condition_by_default():
    assert EventRef(kind="action", ref="CA-1").condition is None


def test_a_scope_accepts_a_cube_a_decision_condition_or_nothing():
    cube_condition = cube({"X-3": ["no", "maybe"]})
    decision = DecisionCondition(
        beliefs=(BeliefCondition(belief="B-2", values=frozenset({"approved"})),),
        inputs=(InputCondition(flow="IF-1", state="received", label=None),),
    )
    for conditions in (cube_condition, decision, None):
        scope = ClaimScope(items=frozenset({"X-3"}), conditions=conditions)
        again = ClaimScope.model_validate_json(scope.model_dump_json())
        assert again == scope
        assert type(again.conditions) is type(conditions)


def test_a_scope_rejects_other_conditions():
    with pytest.raises(ValidationError):
        ClaimScope(items=frozenset({"X-3"}), conditions="when it rains")


def test_scope_items_serialise_sorted():
    scope = ClaimScope(items=frozenset({"b", "c", "a"}))
    assert scope.model_dump_json() == (
        '{"items":["a","b","c"],"conditions":null,"exhaustive":false}'
    )


def test_a_binding_names_a_tool_operation_or_none_bound():
    assert BindingValue(kind="binding", tool_operation="TL-4").tool_operation == "TL-4"
    none = BindingValue(kind="binding", tool_operation="none_bound")
    assert none.tool_operation == "none_bound"
    with pytest.raises(ValidationError):
        BindingValue(kind="binding", tool_operation=4)


# Closed vocabularies.

VOCABULARIES = [
    (AuthorityValue, "level", {"authoritative", "non_authoritative", "conditional"}),
    (AuthorityValue, "observation", {"measures", "claims"}),
    (
        FreshnessValue,
        "update_guarantee",
        {"on_change", "polled", "periodic_copy", "none", "unknown"},
    ),
    (FreshnessValue, "validity_point", {"decision", "issue", "effect"}),
    (FreshnessValue, "event_window", {"possible", "excluded", "unknown"}),
    (FreshnessValue, "revalidation", {"recheck", "withdraw", "none", "unknown"}),
    (DecisionRuleValue, "outcome", {"issue", "withhold", "ask"}),
    (
        ImplementationValue,
        "implementation",
        {"evidenced", "unknown", "stated_absent", "demonstrated_inadequate"},
    ),
    (ConfidentialityValue, "level", {"may_read", "must_not_read"}),
    (EventRef, "kind", {"action", "state_change", "information_received"}),
    (Claim, "polarity", {"asserts", "denies"}),
    (
        ClaimState,
        "status",
        {"known", "unknown", "not_assessable", "conflicting"},
    ),
    (ClaimConflict, "rule", {"polarity", "exhaustive", "single_valued"}),
]


def make(cls, **changes):
    return cls(**{**MINIMAL[cls], **changes})


@pytest.mark.parametrize(
    ("cls", "field", "allowed"),
    VOCABULARIES,
    ids=[f"{cls.__name__}.{field}" for cls, field, _ in VOCABULARIES],
)
def test_closed_vocabularies_accept_only_their_values(cls, field, allowed):
    assert set(get_args(cls.model_fields[field].annotation)) == allowed
    for value in allowed:
        assert getattr(make(cls, **{field: value}), field) == value
    with pytest.raises(ValidationError):
        make(cls, **{field: "invented"})


def test_standings_are_active_superseded_or_withdrawn():
    assert get_args(Standing) == ("active", "superseded", "withdrawn")


def test_the_duration_fields_hold_durations():
    with pytest.raises(ValidationError):
        make(EffectValue, delay="a day")
    with pytest.raises(ValidationError):
        make(FreshnessValue, allowable_age=Duration(amount=1, unit="fortnight"))


# Conflicts: two or more claims at stated revisions.


def make_conflict(**changes):
    return make(ClaimConflict, **changes)


def test_a_conflict_with_two_claims_is_valid():
    conflict = make_conflict()
    assert conflict.claims == (("CL-1", 0), ("CL-2", 0))


def test_a_conflict_with_three_claims_is_valid():
    conflict = make_conflict(claims=(("CL-1", 0), ("CL-2", 1), ("CL-3", 0)))
    assert len(conflict.claims) == 3


def test_a_conflict_with_one_claim_is_rejected():
    with pytest.raises(ValidationError, match="at least two"):
        make_conflict(claims=(("CL-1", 0),))


def test_a_conflict_with_no_claim_is_rejected():
    with pytest.raises(ValidationError, match="at least two"):
        make_conflict(claims=())


def test_a_conflict_needs_an_overlap_and_a_rule():
    for field in ("overlap", "rule"):
        fields = {k: v for k, v in MINIMAL[ClaimConflict].items() if k != field}
        with pytest.raises(ValidationError):
            ClaimConflict(**fields)


# Resolutions: which outcome takes which claims.


def make_resolution(outcome, keep, new_claims):
    return make(ClaimResolution, outcome=outcome, keep=keep, new_claims=new_claims)


REPLACEMENT = (make_claim(id="CL-3"),)
SHAPES = [
    ("keep", (), (), True),
    ("keep", ("CL-1",), (), True),
    ("keep", ("CL-1", "CL-2"), (), True),
    ("keep", ("CL-1",), REPLACEMENT, False),
    ("keep", (), REPLACEMENT, False),
    ("withdraw", (), (), True),
    ("withdraw", ("CL-1",), (), False),
    ("withdraw", (), REPLACEMENT, False),
    ("withdraw", ("CL-1",), REPLACEMENT, False),
    ("replace", (), REPLACEMENT, True),
    ("replace", (), (), False),
    ("replace", ("CL-1",), REPLACEMENT, False),
    ("replace", ("CL-1",), (), False),
    ("narrow_scopes", (), REPLACEMENT, True),
    ("narrow_scopes", (), (), False),
    ("narrow_scopes", ("CL-1",), REPLACEMENT, False),
    ("narrow_scopes", ("CL-1",), (), False),
]


@pytest.mark.parametrize(
    ("outcome", "keep", "new_claims", "valid"),
    SHAPES,
    ids=[f"{o}-keep{len(k)}-new{len(n)}" for o, k, n, _ in SHAPES],
)
def test_every_outcome_takes_only_its_own_shape(outcome, keep, new_claims, valid):
    if valid:
        resolution = make_resolution(outcome, keep, new_claims)
        assert (resolution.keep, resolution.new_claims) == (keep, new_claims)
    else:
        with pytest.raises(ValidationError):
            make_resolution(outcome, keep, new_claims)


def test_a_withdraw_with_new_claims_names_the_outcome():
    with pytest.raises(ValidationError, match="withdraw"):
        make_resolution("withdraw", (), REPLACEMENT)


def test_a_replace_without_new_claims_says_it_needs_them():
    with pytest.raises(ValidationError, match="needs new claims"):
        make_resolution("replace", (), ())


def test_a_replace_with_a_keep_list_says_it_keeps_nothing():
    with pytest.raises(ValidationError, match="keep"):
        make_resolution("replace", ("CL-1",), REPLACEMENT)


def test_an_unknown_outcome_is_rejected():
    with pytest.raises(ValidationError):
        make_resolution("merge", (), REPLACEMENT)


def test_the_outcomes_are_the_four_the_method_names():
    outcomes = get_args(ClaimResolution.model_fields["outcome"].annotation)
    assert outcomes == ("keep", "replace", "narrow_scopes", "withdraw")


def test_new_claims_are_validated_like_any_claim():
    with pytest.raises(ValidationError):
        make_resolution("replace", (), (make_claim(), "CL-4"))


# Every model: frozen, closed, round-tripping, byte-stable.

MINIMAL: dict[type[BaseModel], dict] = {
    EventRef: {"kind": "action", "ref": "CA-1"},
    Examined: {"sink": "E-6", "spans": ("SP-1",), "flows": ("IF-1",)},
    ClaimScope: {"items": frozenset({"X-1"})},
    **{type(value): value.model_dump() for value in ALL_VALUES.values()},
    Claim: make_claim().model_dump(),
    ClaimState: {
        "subject": "BU-1",
        "attribute": "authority",
        "status": "known",
        "claims": ("CL-1",),
        "history": ("CL-0",),
        "conflicts": (),
    },
    ClaimConflict: {
        "id": "CCF-1",
        "subject": "BU-1",
        "attribute": "freshness",
        "claims": (("CL-1", 0), ("CL-2", 0)),
        "overlap": ClaimScope(items=frozenset({"BU-1"})),
        "rule": "single_valued",
    },
    ClaimResolution: {
        "id": "RES-1",
        "conflict": "CCF-1",
        "against": (("CL-1", 0), ("CL-2", 0)),
        "outcome": "keep",
        "keep": ("CL-1",),
        "new_claims": (),
        "reason": "the owner confirmed the nightly copy",
        "resolved_by": "maria",
    },
}
ALL = sorted(MINIMAL, key=lambda cls: cls.__name__)


def name_of(cls):
    return cls.__name__


def defined_models():
    for _, member in inspect.getmembers(claims_module, inspect.isclass):
        if (
            issubclass(member, BaseModel)
            and member.__module__ == claims_module.__name__
        ):
            yield member


def test_the_table_covers_every_model_the_module_defines():
    assert set(defined_models()) == set(MINIMAL)


@pytest.mark.parametrize("cls", ALL, ids=name_of)
def test_every_model_is_frozen_and_closed(cls):
    item = make(cls)
    first_field = next(iter(cls.model_fields))
    with pytest.raises(ValidationError):
        setattr(item, first_field, getattr(item, first_field))
    with pytest.raises(ValidationError):
        cls(**item.model_dump(), extra_field=1)


@pytest.mark.parametrize("cls", ALL, ids=name_of)
def test_every_model_round_trips_through_json(cls):
    item = make(cls)
    dumped = item.model_dump_json()
    assert cls.model_validate_json(dumped) == item
    assert cls.model_validate_json(dumped).model_dump_json() == dumped


@pytest.mark.parametrize("kind", list(ALL_VALUES))
def test_a_claim_decodes_its_value_by_kind(kind):
    attribute = kind if kind in ATTRIBUTE_VALUES else "authority"
    claim = make_claim(attribute=attribute, value=ALL_VALUES[kind])
    decoded = Claim.model_validate_json(claim.model_dump_json())
    assert type(decoded.value) is type(ALL_VALUES[kind])
    assert decoded == claim


def test_a_claim_value_with_an_unknown_kind_is_rejected():
    dumped = make_claim().model_dump(mode="json")
    dumped["value"] = {"kind": "invented"}
    with pytest.raises(ValidationError):
        Claim.model_validate(dumped)


def test_a_claim_dumps_to_fixed_bytes():
    assert make_claim().model_dump_json() == (
        '{"id":"CL-1","rev":0,"derived_from":[],"subject":"BU-1",'
        '"attribute":"authority","scope":{"items":["X-1"],"conditions":null,'
        '"exhaustive":false},"polarity":"asserts","value":{"kind":"authority",'
        '"level":"authoritative","observation":"measures"},"basis":"source",'
        '"evidence":[{"kind":"span","ref":"SP-1"}],"rationale":null}'
    )


def test_item_insertion_order_never_changes_the_bytes():
    forward = ClaimScope(items=frozenset(["a", "b", "c"]))
    backward = ClaimScope(items=frozenset(["c", "b", "a"]))
    assert forward.model_dump_json() == backward.model_dump_json()


def test_a_resolution_carries_whole_claims_through_json():
    resolution = make_resolution("replace", (), REPLACEMENT)
    again = ClaimResolution.model_validate_json(resolution.model_dump_json())
    assert again == resolution
    assert again.new_claims[0].value == REPLACEMENT[0].value


# Reference positions.


def ref(path, namespace, *prefixes):
    return RefField(path=path, namespace=namespace, prefixes=prefixes)


def condition_refs(path):
    return {
        ref(f"{path}[].var", "element", "X"),
        ref(f"{path}.beliefs[].belief", "element", "B"),
        ref(f"{path}.inputs[].flow", "element", "IF"),
    }


EVENT_REFS = {ref("ref", "element"), ref("condition[].var", "element", "X")}
EXAMINED_REFS = {
    ref("source", "element"),
    ref("sink", "element"),
    ref("spans[]", "span", "SP"),
    ref("flows[]", "element", "IF"),
}
VALUE_REFS = {
    *{ref(f"value.examined.{r.path}", r.namespace, *r.prefixes) for r in EXAMINED_REFS},
    ref("value.actor", "element", "A"),
    ref("value.tool_operation", "tool", "TL"),
    ref("value.invalidating_events[].ref", "element"),
    ref("value.invalidating_events[].condition[].var", "element", "X"),
}
CLAIM_REFS = {ref("subject", "element")} | condition_refs("scope.conditions")
CLAIM_REFS |= VALUE_REFS

# Every position typed with an ID alias. A model that is absent here has none.
EXPECTED_REFERENCES = {
    EventRef: EVENT_REFS,
    Examined: EXAMINED_REFS,
    NotAssessableValue: {
        ref(f"examined.{r.path}", r.namespace, *r.prefixes) for r in EXAMINED_REFS
    },
    ClaimScope: condition_refs("conditions"),
    AccessValue: {ref("actor", "element", "A")},
    BindingValue: {ref("tool_operation", "tool", "TL")},
    FreshnessValue: {
        ref("invalidating_events[].ref", "element"),
        ref("invalidating_events[].condition[].var", "element", "X"),
    },
    Claim: CLAIM_REFS,
    ClaimState: {
        ref("subject", "element"),
        ref("claims[]", "element", "CL"),
        ref("history[]", "element", "CL"),
        ref("conflicts[]", "element", "CCF"),
    },
    ClaimConflict: {
        ref("subject", "element"),
        ref("claims[][0]", "element", "CL"),
    }
    | condition_refs("overlap.conditions"),
    ClaimResolution: {
        ref("conflict", "element", "CCF"),
        ref("against[][0]", "element", "CL"),
        ref("keep[]", "element", "CL"),
    }
    | {ref(f"new_claims[].{r.path}", r.namespace, *r.prefixes) for r in CLAIM_REFS},
}


@pytest.mark.parametrize("cls", ALL, ids=name_of)
def test_reference_fields_name_every_id_position(cls):
    found = reference_fields(cls)
    assert len(found) == len(set(found))
    assert set(found) == EXPECTED_REFERENCES.get(cls, set())


def test_a_conflict_references_its_subject_and_claims():
    assert references(make_conflict()) == (
        ("subject", "BU-1"),
        ("claims[][0]", "CL-1"),
        ("claims[][0]", "CL-2"),
    )


def test_none_bound_is_not_a_reference():
    assert references(BindingValue(kind="binding", tool_operation="none_bound")) == ()
    assert references(BindingValue(kind="binding", tool_operation="TL-4")) == (
        ("tool_operation", "TL-4"),
    )


def test_a_claim_references_its_subject_and_the_variables_of_its_cube():
    scope = ClaimScope(items=frozenset({"X-1"}), conditions=cube({"X-3": ["no"]}))
    assert references(make_claim(scope=scope)) == (
        ("subject", "BU-1"),
        ("scope.conditions[].var", "X-3"),
    )


def test_a_freshness_claim_references_the_events_it_names():
    events = (
        EventRef(kind="action", ref="CA-9", condition=cube({"X-2": ["open"]})),
        EventRef(kind="state_change", ref="X-6"),
    )
    value = FreshnessValue(
        kind="freshness", **{**FRESHNESS_FIELDS, "invalidating_events": events}
    )
    claim = make_claim(attribute="freshness", value=value)
    assert references(claim) == (
        ("subject", "BU-1"),
        ("value.invalidating_events[].ref", "CA-9"),
        ("value.invalidating_events[].condition[].var", "X-2"),
        ("value.invalidating_events[].ref", "X-6"),
    )


def test_a_decision_rule_claim_references_beliefs_and_flows():
    decision = DecisionCondition(
        beliefs=(BeliefCondition(belief="B-2", values=frozenset({"approved"})),),
        inputs=(InputCondition(flow="IF-1", state="contains", label="paid"),),
    )
    scope = ClaimScope(items=frozenset({"CF-1"}), conditions=decision)
    claim = make_claim(
        attribute="decision_rule",
        scope=scope,
        value=DecisionRuleValue(kind="decision_rule", outcome="withhold"),
    )
    assert references(claim) == (
        ("subject", "BU-1"),
        ("scope.conditions.beliefs[].belief", "B-2"),
        ("scope.conditions.inputs[].flow", "IF-1"),
    )
