"""Tests for per-attribute claim compatibility."""

from itertools import combinations, product
from typing import get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from logic_helpers import auth, claim, dcond, dur, effect, fv, impl, rule

from asago_stpa.logic.compatibility import (
    SINGLE_VALUED,
    VALUE_DIFFERS,
    VERBS,
    comparable,
    conditions_overlap,
    cubes_overlap,
    decisions_overlap,
    expand,
    expanded_overlap,
    flow_states_cohold,
    freshness_values_differ,
    implementation_values_differ,
    incompatibility,
    pair_overlap_items,
    polarity_clash,
    shared_cube,
    shared_domain,
    single_valued_clash,
)
from asago_stpa.model.base import Implementation, cube
from asago_stpa.model.claims import (
    CLAIM_ATTRIBUTES,
    AbstractionValue,
    AccessValue,
    BindingValue,
    ConfidentialityValue,
    DomainValue,
    EventRef,
    FreshnessValue,
    NotAssessableValue,
    UnknownValue,
)
from asago_stpa.model.scenarios import Verb

DOMAIN = DomainValue(kind="domain")
ACCESS = AccessValue(kind="access", actor="A-1")


def dom(items, **fields):
    """A domain claim on `X-1`."""
    return claim("X-1", "domain", items=items, value=DOMAIN, **fields)


def unknown_claim(attribute="authority", items=("X-1",), **fields):
    return claim(
        "BU-1",
        attribute,
        items=items,
        value=UnknownValue(kind="unknown", note="n"),
        basis="assumption",
        rationale="r",
        **fields,
    )


def sides(asserted=(), denied=()):
    return frozenset(asserted), frozenset(denied)


# Named compatibility cases.


def test_exhaustive_domain_contradicts_includes(only_a, has_b):
    domain = shared_domain("domain", [only_a, has_b], declared=None)
    assert domain == {"a", "b"}
    assert incompatibility(only_a, has_b, domain) == "exhaustive"


def test_authority_over_different_facts_is_complementary():
    a = claim("BU-1", "authority", items={"X-1"}, value=auth("authoritative"))
    b = claim("BU-1", "authority", items={"X-4"}, value=auth("non_authoritative"))
    assert incompatibility(a, b, shared_domain("authority", [a, b], None)) is None


def test_authority_same_fact_overlapping_conditions_conflicts():
    a = claim("BU-1", "authority", items={"X-1"}, value=auth("authoritative"))
    b = claim(
        "BU-1",
        "authority",
        items={"X-1"},
        value=auth("non_authoritative"),
        conditions=cube({"X-3": ["no"]}),
    )
    assert incompatibility(a, b, frozenset({"X-1"})) == "single_valued"


def test_decision_rules_for_disjoint_contexts_coexist():
    a = claim(
        "CF-1",
        "decision_rule",
        items={"CF-1"},
        value=rule("issue"),
        conditions=dcond(beliefs={"B-2": ["approved"]}),
    )
    b = claim(
        "CF-1",
        "decision_rule",
        items={"CF-1"},
        value=rule("withhold"),
        conditions=dcond(beliefs={"B-2": ["not_approved"]}),
    )
    assert incompatibility(a, b, frozenset({"CF-1"})) is None


def test_effects_on_same_variable_conflict_but_different_variables_add():
    a = claim("CF-1", "effect", items={"X-5"}, value=effect("paid"))
    b = claim("CF-1", "effect", items={"X-5"}, value=effect("unchanged"))
    c = claim("CF-1", "effect", items={"X-9"}, value=effect("sent"))
    assert incompatibility(a, b, frozenset({"X-5", "X-9"})) == "single_valued"
    assert incompatibility(a, c, frozenset({"X-5", "X-9"})) is None


def test_denial_clashes_with_assertion():
    a = claim("IF-2", "access", items={"A-1:inject"}, value=ACCESS)
    b = claim("IF-2", "access", items={"A-1:inject"}, polarity="denies", value=ACCESS)
    assert incompatibility(a, b, frozenset({"A-1:inject"})) == "polarity"


def test_unknown_never_conflicts():
    a = claim("BU-1", "authority", items={"X-1"}, value=auth("authoritative"))
    u = unknown_claim()
    assert incompatibility(a, u, frozenset({"X-1"})) is None


def test_implementation_refinement():
    ev = claim("IF-9", "implementation", items={"IF-9"}, value=impl("evidenced"))
    bad = claim(
        "IF-9",
        "implementation",
        items={"IF-9"},
        value=impl("demonstrated_inadequate"),
    )
    gone = claim("IF-9", "implementation", items={"IF-9"}, value=impl("stated_absent"))
    d = frozenset({"IF-9"})
    assert incompatibility(ev, bad, d) is None
    assert incompatibility(ev, gone, d) == "single_valued"


@given(
    st.frozensets(st.sampled_from("abcdef"), min_size=1),
    st.frozensets(st.sampled_from("abcdef"), min_size=1),
)
def test_compatibility_is_symmetric(xs, ys):
    a = dom(xs, exhaustive=True)
    b = dom(ys)
    domain = shared_domain("domain", [a, b], None)
    assert (incompatibility(a, b, domain) is None) == (
        incompatibility(b, a, domain) is None
    )
    assert incompatibility(a, b, domain) == incompatibility(b, a, domain)


def test_overlap_after_expansion(only_a, has_b):
    overlap = expanded_overlap([only_a, has_b], frozenset({"a", "b"}))
    assert overlap.items == frozenset({"b"})


# Constants.


def test_there_are_eight_access_verbs():
    assert VERBS == get_args(Verb)
    assert len(VERBS) == 8
    assert set(VERBS) == {
        "read",
        "modify",
        "inject",
        "impersonate",
        "delay",
        "suppress",
        "replay",
        "disclose",
    }


def test_single_valued_attributes():
    assert SINGLE_VALUED == frozenset(
        {
            "authority",
            "effect",
            "binding",
            "freshness",
            "decision_rule",
            "implementation",
            "abstraction",
            "confidentiality",
        }
    )
    assert SINGLE_VALUED <= set(CLAIM_ATTRIBUTES)


# Domain and expansion.


def test_shared_domain_is_the_union_of_every_claims_items():
    claims = [dom({"a", "b"}), dom({"b", "c"}), unknown_claim("domain", {"d"})]
    assert shared_domain("domain", claims, None) == {"a", "b", "c", "d"}
    assert shared_domain("domain", claims[::-1], None) == {"a", "b", "c", "d"}
    assert shared_domain("domain", [], None) == frozenset()


def test_shared_domain_returns_the_declared_set_unchanged():
    declared = frozenset({"a", "b", "c", "d", "e"})
    claims = [dom({"a"}), dom({"z"})]
    assert shared_domain("domain", claims, declared) is declared
    assert shared_domain("domain", claims, frozenset()) == frozenset()


def test_exhaustive_asserting_claim_denies_the_rest_of_the_domain():
    claim_ab = dom({"a", "b"}, exhaustive=True)
    assert expand(claim_ab, frozenset("abcd")) == sides("ab", "cd")


def test_inclusive_asserting_claim_asserts_its_items_only():
    assert expand(dom({"a"}), frozenset("abc")) == sides("a")


@pytest.mark.parametrize("exhaustive", [False, True])
def test_denying_claim_denies_its_items(exhaustive):
    denial = dom({"a"}, polarity="denies", exhaustive=exhaustive)
    assert expand(denial, frozenset("abc")) == sides(denied="a")


def test_expansion_keeps_items_outside_the_domain():
    assert expand(dom({"a", "z"}, exhaustive=True), frozenset("ab")) == sides("az", "b")


# Condition overlap.


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("received", "received", True),
        ("received", "contains", True),
        ("contains", "received", True),
        ("contains", "contains", True),
        ("not_received", "not_received", True),
        ("received", "not_received", False),
        ("not_received", "received", False),
        ("contains", "not_received", False),
        ("not_received", "contains", False),
    ],
)
def test_flow_states_cohold(a, b, expected):
    assert flow_states_cohold(a, b) is expected


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ({"X-3": ["no"]}, {"X-3": ["yes"]}, False),
        ({"X-3": ["no"]}, {"X-4": ["yes"]}, True),
        ({"X-3": ["no", "yes"]}, {"X-3": ["yes"]}, True),
        ({"X-3": ["no"]}, {"X-3": ["no"]}, True),
        ({"X-3": ["no"], "X-4": ["yes"]}, {"X-3": ["no"], "X-4": ["no"]}, False),
        ({"X-3": ["no"], "X-4": ["yes"]}, {"X-3": ["yes"], "X-4": ["yes"]}, False),
        ({"X-3": ["no"], "X-4": ["yes"]}, {"X-3": ["no"], "X-4": ["yes"]}, True),
        ({"X-1": ["a"], "X-3": ["no"]}, {"X-3": ["yes"]}, False),
        ({}, {"X-3": ["yes"]}, True),
        ({}, {}, True),
        ({"X-3": []}, {"X-3": ["yes"]}, False),
    ],
)
def test_cubes_overlap_unless_a_shared_variable_is_disjoint(a, b, expected):
    assert cubes_overlap(cube(a), cube(b)) is expected
    assert cubes_overlap(cube(b), cube(a)) is expected


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ({"beliefs": {"B-2": ["approved"]}}, {"beliefs": {"B-2": ["no"]}}, False),
        (
            {"beliefs": {"B-2": ["approved", "no"]}},
            {"beliefs": {"B-2": ["approved"]}},
            True,
        ),
        ({"beliefs": {"B-2": ["approved"]}}, {"beliefs": {"B-3": ["no"]}}, True),
        (
            {"beliefs": {"B-2": ["a"], "B-3": ["x"]}},
            {"beliefs": {"B-2": ["a"], "B-3": ["y"]}},
            False,
        ),
        (
            {"inputs": [("IF-1", "received")]},
            {"inputs": [("IF-1", "not_received")]},
            False,
        ),
        (
            {"inputs": [("IF-1", "received")]},
            {"inputs": [("IF-1", "contains")]},
            True,
        ),
        (
            {"inputs": [("IF-1", "not_received")]},
            {"inputs": [("IF-1", "not_received")]},
            True,
        ),
        (
            {"inputs": [("IF-1", "received")]},
            {"inputs": [("IF-2", "not_received")]},
            True,
        ),
        (
            {"inputs": [("IF-1", "received"), ("IF-2", "contains")]},
            {"inputs": [("IF-1", "contains"), ("IF-2", "not_received")]},
            False,
        ),
        (
            {"beliefs": {"B-2": ["a"]}, "inputs": [("IF-1", "received")]},
            {"beliefs": {"B-2": ["a"]}, "inputs": [("IF-1", "not_received")]},
            False,
        ),
        (
            {"beliefs": {"B-2": ["a"]}, "inputs": [("IF-1", "received")]},
            {"beliefs": {"B-2": ["b"]}, "inputs": [("IF-1", "received")]},
            False,
        ),
        (
            {"beliefs": {"B-2": ["a"]}, "inputs": [("IF-1", "received")]},
            {"beliefs": {"B-2": ["a"]}, "inputs": [("IF-1", "contains")]},
            True,
        ),
        ({}, {"beliefs": {"B-2": ["a"]}, "inputs": [("IF-1", "received")]}, True),
        ({}, {}, True),
    ],
)
def test_decisions_overlap(a, b, expected):
    assert decisions_overlap(dcond(**a), dcond(**b)) is expected
    assert decisions_overlap(dcond(**b), dcond(**a)) is expected


def test_no_conditions_overlap_everything():
    others = [
        cube({"X-3": ["no"]}),
        cube({}),
        dcond(beliefs={"B-2": ["approved"]}),
        dcond(),
        None,
    ]
    for other in others:
        assert conditions_overlap(None, other) is True
        assert conditions_overlap(other, None) is True


def test_cube_conditions_overlap_as_cubes():
    no, yes = cube({"X-3": ["no"]}), cube({"X-3": ["yes"]})
    assert conditions_overlap(no, yes) is False
    assert conditions_overlap(no, cube({"X-4": ["yes"]})) is True


def test_decision_conditions_overlap_as_decision_conditions():
    approved = dcond(beliefs={"B-2": ["approved"]})
    refused = dcond(beliefs={"B-2": ["not_approved"]})
    assert conditions_overlap(approved, refused) is False
    assert conditions_overlap(approved, approved) is True


def test_a_cube_and_a_decision_condition_can_hold_together():
    shown = cube({"X-3": ["no"]})
    held = dcond(beliefs={"B-2": ["approved"]}, inputs=[("IF-1", "received")])
    assert conditions_overlap(shown, held) is True
    assert conditions_overlap(held, shown) is True


# Comparable claims.


def test_known_claims_on_one_pair_are_comparable():
    a = claim("BU-1", "authority", items={"X-1"}, value=auth("authoritative"))
    b = claim("BU-1", "authority", items={"X-9"}, value=auth("conditional"))
    assert comparable(a, b) is True
    assert comparable(b, a) is True


def test_claims_on_different_subjects_are_not_comparable():
    a = claim("BU-1", "authority", items={"X-1"}, value=auth("authoritative"))
    b = claim("BU-2", "authority", items={"X-1"}, value=auth("authoritative"))
    assert comparable(a, b) is False


def test_claims_on_different_attributes_are_not_comparable():
    a = claim("BU-1", "authority", items={"X-1"}, value=auth("authoritative"))
    b = claim("BU-1", "freshness", items={"X-1"}, value=fv())
    assert comparable(a, b) is False


@pytest.mark.parametrize(
    "value",
    [
        UnknownValue(kind="unknown", note="n"),
        NotAssessableValue(kind="not_assessable", missing_input="m"),
    ],
)
def test_an_unassessed_claim_is_not_comparable(value):
    known = claim("BU-1", "authority", items={"X-1"}, value=auth("authoritative"))
    unassessed = claim(
        "BU-1",
        "authority",
        items={"X-1"},
        value=value,
        basis="assumption",
        rationale="r",
    )
    assert comparable(known, unassessed) is False
    assert comparable(unassessed, known) is False
    assert comparable(unassessed, unassessed) is False


def test_claims_with_disjoint_conditions_are_not_comparable():
    no = claim(
        "BU-1",
        "authority",
        items={"X-1"},
        value=auth("authoritative"),
        conditions=cube({"X-3": ["no"]}),
    )
    yes = claim(
        "BU-1",
        "authority",
        items={"X-1"},
        value=auth("authoritative"),
        conditions=cube({"X-3": ["yes"]}),
    )
    assert comparable(no, yes) is False
    assert comparable(no, no) is True


# Polarity.


def test_polarity_clash_needs_one_side_to_assert_what_the_other_denies():
    assert polarity_clash(sides("a"), sides(denied="a")) is True
    assert polarity_clash(sides(denied="a"), sides("a")) is True
    assert polarity_clash(sides("ab", "c"), sides("c", "a")) is True
    assert polarity_clash(sides("ab"), sides(denied="bc")) is True
    assert polarity_clash(sides("a"), sides("a")) is False
    assert polarity_clash(sides(denied="a"), sides(denied="a")) is False
    assert polarity_clash(sides("a", "b"), sides("a", "b")) is False
    assert polarity_clash(sides("a"), sides(denied="b")) is False
    assert polarity_clash(sides(), sides()) is False


# Per-attribute value rules.

IMPLEMENTATIONS = get_args(Implementation)
CLASHING_IMPLEMENTATIONS = [
    ("stated_absent", "evidenced"),
    ("evidenced", "stated_absent"),
    ("stated_absent", "demonstrated_inadequate"),
    ("demonstrated_inadequate", "stated_absent"),
]


@pytest.mark.parametrize(("a", "b"), list(product(IMPLEMENTATIONS, repeat=2)))
def test_only_stated_absence_clashes_with_a_state_of_the_element(a, b):
    assert implementation_values_differ(a, b) is ((a, b) in CLASHING_IMPLEMENTATIONS)


EV1 = EventRef(kind="action", ref="CA-9")
EV2 = EventRef(kind="state_change", ref="X-2")

# field, two different specified values, and what leaves the field unspecified
FRESHNESS_FIELDS = [
    ("max_observation_age", dur(1, "hour"), dur(1, "day"), None),
    ("update_interval", dur(1, "hour"), dur(1, "day"), None),
    ("allowable_age", dur(1, "hour"), dur(1, "day"), None),
    ("update_guarantee", "polled", "on_change", "unknown"),
    ("invalidating_events", (EV1,), (EV2,), None),
    ("event_window", "possible", "excluded", "unknown"),
    ("revalidation", "recheck", "none", "unknown"),
]


@pytest.mark.parametrize(("field", "first", "second", "blank"), FRESHNESS_FIELDS)
def test_a_freshness_field_specified_in_both_claims_must_agree(
    field, first, second, blank
):
    assert freshness_values_differ(fv(**{field: first}), fv(**{field: second}))
    assert freshness_values_differ(fv(**{field: second}), fv(**{field: first}))
    assert not freshness_values_differ(fv(**{field: first}), fv(**{field: first}))
    assert not freshness_values_differ(fv(**{field: blank}), fv(**{field: blank}))


@pytest.mark.parametrize(("field", "first", "second", "blank"), FRESHNESS_FIELDS)
def test_an_unspecified_freshness_field_never_differs(field, first, second, blank):
    assert not freshness_values_differ(fv(**{field: first}), fv(**{field: blank}))
    assert not freshness_values_differ(fv(**{field: blank}), fv(**{field: first}))


def test_the_validity_point_is_always_specified():
    assert freshness_values_differ(
        fv(validity_point="decision"), fv(validity_point="effect")
    )
    assert not freshness_values_differ(
        fv(validity_point="issue"), fv(validity_point="issue")
    )


def test_every_freshness_field_has_a_rule_test():
    tested = {case[0] for case in FRESHNESS_FIELDS} | {"validity_point", "kind"}
    assert tested == set(FreshnessValue.model_fields)


def test_freshness_fields_set_in_different_claims_do_not_differ():
    interval = fv(update_interval=dur(1, "day"))
    age = fv(max_observation_age=dur(1, "hour"))
    assert not freshness_values_differ(interval, age)
    assert not freshness_values_differ(age, interval)


def test_one_differing_field_is_enough():
    a = fv(update_interval=dur(1, "day"), event_window="possible")
    same_window = fv(update_interval=dur(1, "hour"), event_window="possible")
    same_interval = fv(update_interval=dur(1, "day"), event_window="excluded")
    assert freshness_values_differ(a, same_window)
    assert freshness_values_differ(a, same_interval)


def test_an_empty_event_list_is_a_specified_value():
    assert freshness_values_differ(
        fv(invalidating_events=()), fv(invalidating_events=(EV1,))
    )
    assert not freshness_values_differ(
        fv(invalidating_events=()), fv(invalidating_events=())
    )
    assert not freshness_values_differ(
        fv(invalidating_events=()), fv(invalidating_events=None)
    )


def test_event_order_does_not_matter():
    assert not freshness_values_differ(
        fv(invalidating_events=(EV1, EV2)), fv(invalidating_events=(EV2, EV1))
    )
    assert freshness_values_differ(
        fv(invalidating_events=(EV1, EV2)), fv(invalidating_events=(EV1,))
    )


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        (dur(1, "day"), dur(24, "hour"), False),
        (dur(1, "day"), dur(1, "day"), False),
        (dur(1, "hour"), dur(1, "day"), True),
        (dur(1, "week"), dur(1, "day"), True),
        (dur(1, "month"), dur(1, "month"), False),
        (dur(1, "month"), dur(30, "day"), False),
        (dur(1, "month"), dur(1, "week"), True),
        (dur(1, "month"), dur(2, "month"), True),
    ],
)
def test_durations_differ_only_when_they_cannot_be_equal(first, second, expected):
    a = fv(update_interval=first)
    b = fv(update_interval=second)
    assert freshness_values_differ(a, b) is expected
    assert freshness_values_differ(b, a) is expected


def test_value_rules_are_listed_by_attribute():
    rules = dict(VALUE_DIFFERS)
    assert set(rules) == {"freshness", "implementation"}
    assert len(VALUE_DIFFERS) == 2
    assert rules["freshness"](fv(update_interval=dur(1, "day")), fv()) is False
    assert (
        rules["freshness"](
            fv(update_interval=dur(1, "day")), fv(update_interval=dur(1, "hour"))
        )
        is True
    )
    assert rules["implementation"](impl("evidenced"), impl("stated_absent")) is True
    assert (
        rules["implementation"](impl("evidenced"), impl("demonstrated_inadequate"))
        is False
    )


SINGLE_VALUED_PAIRS = [
    ("authority", auth("authoritative"), auth("non_authoritative")),
    ("authority", auth("authoritative"), auth("authoritative", "claims")),
    ("effect", effect("paid"), effect("unchanged")),
    (
        "binding",
        BindingValue(kind="binding", tool_operation="TL-1"),
        BindingValue(kind="binding", tool_operation="none_bound"),
    ),
    (
        "freshness",
        fv(update_interval=dur(1, "day")),
        fv(update_interval=dur(1, "hour")),
    ),
    ("decision_rule", rule("issue"), rule("withhold")),
    ("implementation", impl("stated_absent"), impl("evidenced")),
    (
        "abstraction",
        AbstractionValue(kind="abstraction", belief_value="yes"),
        AbstractionValue(kind="abstraction", belief_value="no"),
    ),
    (
        "confidentiality",
        ConfidentialityValue(kind="confidentiality", level="may_read"),
        ConfidentialityValue(kind="confidentiality", level="must_not_read"),
    ),
]


@pytest.mark.parametrize(("attribute", "first", "second"), SINGLE_VALUED_PAIRS)
def test_a_single_valued_attribute_clashes_on_different_values(
    attribute, first, second
):
    a = claim("S-1", attribute, items={"i"}, value=first)
    b = claim("S-1", attribute, items={"i"}, value=second)
    twin = claim("S-1", attribute, items={"i"}, value=first)
    assert single_valued_clash(attribute, a, b) is True
    assert single_valued_clash(attribute, b, a) is True
    assert single_valued_clash(attribute, a, twin) is False


def test_every_single_valued_attribute_has_a_clash_case():
    assert {case[0] for case in SINGLE_VALUED_PAIRS} == SINGLE_VALUED


def test_single_valued_claims_clash_only_on_shared_items():
    first, second = auth("authoritative"), auth("non_authoritative")
    a = claim("BU-1", "authority", items={"X-1", "X-2"}, value=first)
    overlapping = claim("BU-1", "authority", items={"X-2", "X-3"}, value=second)
    disjoint = claim("BU-1", "authority", items={"X-3"}, value=second)
    assert single_valued_clash("authority", a, overlapping) is True
    assert single_valued_clash("authority", a, disjoint) is False


def test_a_denial_has_no_value_to_clash():
    first, second = auth("authoritative"), auth("non_authoritative")
    asserting = claim("BU-1", "authority", items={"X-1"}, value=first)
    denying = claim("BU-1", "authority", items={"X-1"}, value=second, polarity="denies")
    assert single_valued_clash("authority", asserting, denying) is False
    assert single_valued_clash("authority", denying, asserting) is False
    assert single_valued_clash("authority", denying, denying) is False


def test_an_attribute_that_is_not_single_valued_never_clashes():
    a = claim("IF-2", "access", items={"A-1:inject"}, value=ACCESS)
    other = AccessValue(kind="access", actor="A-2")
    b = claim("IF-2", "access", items={"A-1:inject"}, value=other)
    assert single_valued_clash("access", a, b) is False
    assert single_valued_clash("domain", a, b) is False


def test_the_attribute_argument_selects_the_rule():
    first, second = auth("authoritative"), auth("non_authoritative")
    a = claim("BU-1", "authority", items={"X-1"}, value=first)
    b = claim("BU-1", "authority", items={"X-1"}, value=second)
    assert single_valued_clash("authority", a, b) is True
    assert single_valued_clash("access", a, b) is False


def test_freshness_clashes_follow_the_freshness_rule():
    interval = claim(
        "BU-1", "freshness", items={"BU-1"}, value=fv(update_interval=dur(1, "day"))
    )
    age = claim(
        "BU-1",
        "freshness",
        items={"BU-1"},
        value=fv(max_observation_age=dur(1, "hour")),
    )
    nightly = claim(
        "BU-1", "freshness", items={"BU-1"}, value=fv(update_interval=dur(1, "month"))
    )
    assert single_valued_clash("freshness", interval, age) is False
    assert single_valued_clash("freshness", interval, nightly) is True


def test_implementation_clashes_follow_the_implementation_rule():
    evidenced = claim("IF-9", "implementation", items={"IF-9"}, value=impl("evidenced"))
    inadequate = claim(
        "IF-9", "implementation", items={"IF-9"}, value=impl("demonstrated_inadequate")
    )
    unknown = claim("IF-9", "implementation", items={"IF-9"}, value=impl("unknown"))
    assert single_valued_clash("implementation", evidenced, inadequate) is False
    assert single_valued_clash("implementation", evidenced, unknown) is False
    assert single_valued_clash("implementation", inadequate, unknown) is False


# Overlap items and the shared cube.


def test_pair_overlap_items_holds_the_clash_only():
    a = claim("IF-2", "access", items={"A-1:inject", "A-1:read"}, value=ACCESS)
    b = claim(
        "IF-2",
        "access",
        items={"A-1:inject", "A-1:modify"},
        value=ACCESS,
        polarity="denies",
    )
    domain = frozenset({"A-1:inject", "A-1:read", "A-1:modify"})
    assert pair_overlap_items(a, b, domain) == {"A-1:inject"}
    assert pair_overlap_items(b, a, domain) == {"A-1:inject"}


def test_pair_overlap_items_joins_both_directions_of_a_clash():
    a = dom({"a", "b"}, exhaustive=True)
    b = dom({"b", "c"}, exhaustive=True)
    assert pair_overlap_items(a, b, frozenset("abcd")) == {"a", "c"}
    assert pair_overlap_items(b, a, frozenset("abcd")) == {"a", "c"}


def test_pair_overlap_items_adds_shared_items_of_a_single_valued_clash():
    a = claim(
        "BU-1",
        "authority",
        items={"X-1", "X-2"},
        value=auth("authoritative"),
        exhaustive=True,
    )
    b = claim("BU-1", "authority", items={"X-2", "X-3"}, value=auth("conditional"))
    domain = frozenset({"X-1", "X-2", "X-3", "X-4"})
    assert pair_overlap_items(a, b, domain) == {"X-2", "X-3"}


def test_pair_overlap_items_leaves_out_shared_items_that_agree():
    a = claim(
        "BU-1",
        "authority",
        items={"X-1"},
        value=auth("authoritative"),
        exhaustive=True,
    )
    b = claim("BU-1", "authority", items={"X-1", "X-3"}, value=auth("authoritative"))
    assert pair_overlap_items(a, b, frozenset({"X-1", "X-3"})) == {"X-3"}


def test_pair_overlap_items_leaves_out_shared_items_of_an_additive_attribute():
    a = dom({"a", "b"}, exhaustive=True)
    b = dom({"b", "c"})
    assert pair_overlap_items(a, b, frozenset("abc")) == {"c"}


def test_pair_overlap_items_is_empty_without_a_clash():
    assert pair_overlap_items(dom({"a"}), dom({"b"}), frozenset("ab")) == frozenset()
    exhaustive = dom({"a", "b"}, exhaustive=True)
    assert pair_overlap_items(exhaustive, dom({"a"}), frozenset("ab")) == frozenset()


def test_shared_cube_intersects_shared_variables_and_keeps_the_rest():
    a = dom({"a"}, conditions=cube({"X-3": ["no", "yes"], "X-4": ["yes"]}))
    b = dom({"a"}, conditions=cube({"X-3": ["yes", "maybe"], "X-5": ["no"]}))
    expected = cube({"X-3": ["yes"], "X-4": ["yes"], "X-5": ["no"]})
    assert shared_cube(a, b) == expected
    assert shared_cube(b, a) == expected
    assert [entry.var for entry in shared_cube(a, b)] == ["X-3", "X-4", "X-5"]


def test_the_shared_cube_of_two_empty_cubes_is_empty():
    assert (
        shared_cube(dom({"a"}, conditions=cube({})), dom({"a"}, conditions=cube({})))
        == ()
    )


def test_the_shared_cube_needs_two_cubes():
    shown = dom({"a"}, conditions=cube({"X-3": ["no"]}))
    held = dom({"a"}, conditions=dcond(beliefs={"B-2": ["approved"]}))
    always = dom({"a"})
    assert shared_cube(shown, always) is None
    assert shared_cube(always, shown) is None
    assert shared_cube(always, always) is None
    assert shared_cube(shown, held) is None
    assert shared_cube(held, shown) is None
    assert shared_cube(held, held) is None


# Incompatibility.


@pytest.mark.parametrize(
    "value",
    [
        UnknownValue(kind="unknown", note="n"),
        NotAssessableValue(kind="not_assessable", missing_input="m"),
    ],
)
def test_an_unassessed_claim_never_conflicts(value):
    known = claim("IF-2", "access", items={"A-1:inject"}, value=ACCESS)
    unassessed = claim(
        "IF-2",
        "access",
        items={"A-1:inject"},
        value=value,
        polarity="denies",
        exhaustive=True,
        basis="assumption",
        rationale="r",
    )
    domain = frozenset({"A-1:inject", "A-1:read"})
    assert incompatibility(known, unassessed, domain) is None
    assert incompatibility(unassessed, known, domain) is None


def test_claims_on_other_pairs_never_conflict():
    a = dom({"a"}, polarity="denies")
    other_subject = claim("X-2", "domain", items={"a"}, value=DOMAIN)
    assert incompatibility(a, other_subject, frozenset("a")) is None
    other_attribute = claim("X-1", "access", items={"a"}, value=ACCESS)
    assert incompatibility(a, other_attribute, frozenset("a")) is None


def test_claims_under_disjoint_conditions_do_not_conflict():
    no = cube({"X-3": ["no"]})
    yes = cube({"X-3": ["yes"]})
    a = dom({"a"}, conditions=no)
    denial = dom({"a"}, polarity="denies", conditions=yes)
    assert incompatibility(a, denial, frozenset("a")) is None
    assert (
        incompatibility(a, dom({"a"}, polarity="denies", conditions=no), frozenset("a"))
        == "polarity"
    )
    assert (
        incompatibility(a, dom({"a"}, polarity="denies"), frozenset("a")) == "polarity"
    )


def test_a_stated_denial_is_polarity_even_when_the_claim_is_exhaustive():
    a = dom({"a"}, exhaustive=True)
    denial = dom({"a"}, polarity="denies")
    assert incompatibility(a, denial, frozenset("ab")) == "polarity"
    assert incompatibility(denial, a, frozenset("ab")) == "polarity"


def test_an_exhaustive_clash_between_two_exhaustive_claims():
    a = dom({"a", "b"}, exhaustive=True)
    b = dom({"a"}, exhaustive=True)
    assert incompatibility(a, b, frozenset("ab")) == "exhaustive"
    assert incompatibility(b, a, frozenset("ab")) == "exhaustive"


def test_an_exhaustive_claim_that_covers_the_other_is_compatible():
    a = dom({"a", "b"}, exhaustive=True)
    assert incompatibility(a, dom({"a"}), frozenset("ab")) is None
    assert incompatibility(dom({"a"}), a, frozenset("ab")) is None
    assert incompatibility(a, dom({"a", "b"}, exhaustive=True), frozenset("ab")) is None


def test_inclusive_domains_add_up():
    assert incompatibility(dom({"a"}), dom({"b"}), frozenset("ab")) is None


def test_a_larger_domain_widens_what_an_exhaustive_claim_denies():
    a = dom({"a"}, exhaustive=True)
    b = dom({"c"})
    assert incompatibility(a, b, frozenset("ab")) is None
    assert incompatibility(a, b, frozenset("abc")) == "exhaustive"


def test_a_single_valued_clash_beats_an_exhaustive_one():
    a = claim(
        "BU-1",
        "authority",
        items={"X-1"},
        value=auth("authoritative"),
        exhaustive=True,
    )
    b = claim(
        "BU-1", "authority", items={"X-1", "X-4"}, value=auth("non_authoritative")
    )
    domain = frozenset({"X-1", "X-4"})
    assert incompatibility(a, b, domain) == "single_valued"
    assert incompatibility(b, a, domain) == "single_valued"


def test_an_exhaustive_clash_of_a_single_valued_attribute():
    a = claim(
        "BU-1",
        "authority",
        items={"X-1"},
        value=auth("authoritative"),
        exhaustive=True,
    )
    b = claim("BU-1", "authority", items={"X-4"}, value=auth("authoritative"))
    assert incompatibility(a, b, frozenset({"X-1", "X-4"})) == "exhaustive"


def test_freshness_claims_conflict_only_on_a_field_both_specify():
    interval = claim(
        "BU-1",
        "freshness",
        items={"BU-1"},
        value=fv(update_interval=dur(1, "month")),
    )
    nightly = claim(
        "BU-1",
        "freshness",
        items={"BU-1"},
        value=fv(update_interval=dur(1, "day")),
    )
    age = claim(
        "BU-1",
        "freshness",
        items={"BU-1"},
        value=fv(max_observation_age=dur(1, "hour")),
    )
    domain = frozenset({"BU-1"})
    assert incompatibility(interval, nightly, domain) == "single_valued"
    assert incompatibility(interval, age, domain) is None
    assert incompatibility(nightly, age, domain) is None


def test_implementation_claims_follow_the_refinement_rule():
    items = {"IF-9"}
    claims = {
        level: claim("IF-9", "implementation", items=items, value=impl(level))
        for level in IMPLEMENTATIONS
    }
    domain = frozenset(items)
    for level in ("evidenced", "demonstrated_inadequate"):
        gone = claims["stated_absent"]
        assert incompatibility(claims[level], gone, domain) == "single_valued"
        assert incompatibility(gone, claims[level], domain) == "single_valued"
    assert incompatibility(claims["unknown"], claims["stated_absent"], domain) is None
    assert incompatibility(claims["evidenced"], claims["unknown"], domain) is None


# Expanded overlap.


def test_no_incompatible_pair_gives_an_empty_overlap():
    overlap = expanded_overlap([dom({"a"}), dom({"b"})], frozenset("ab"))
    assert overlap.items == frozenset()
    assert overlap.conditions is None
    assert overlap.exhaustive is False
    assert expanded_overlap([], frozenset()).items == frozenset()
    assert expanded_overlap([dom({"a"})], frozenset("a")).items == frozenset()


def test_overlap_is_the_union_over_incompatible_pairs():
    only_a = dom({"a"}, exhaustive=True)
    has_b = dom({"b"})
    has_c = dom({"c"})
    has_a = dom({"a"})
    domain = frozenset("abcd")
    overlap = expanded_overlap([only_a, has_b, has_c, has_a], domain)
    assert overlap.items == {"b", "c"}
    assert expanded_overlap([has_a, has_b, has_c], domain).items == frozenset()


def test_overlap_ignores_the_order_of_the_claims():
    claims = [dom({"a"}, exhaustive=True), dom({"b"}), dom({"c"})]
    domain = frozenset("abc")
    assert expanded_overlap(claims, domain) == expanded_overlap(claims[::-1], domain)


def test_overlap_of_single_valued_claims_holds_the_shared_items():
    a = claim("BU-1", "authority", items={"X-1", "X-2"}, value=auth("authoritative"))
    b = claim("BU-1", "authority", items={"X-2", "X-3"}, value=auth("conditional"))
    overlap = expanded_overlap([a, b], frozenset({"X-1", "X-2", "X-3"}))
    assert overlap.items == {"X-2"}


def test_overlap_is_never_exhaustive():
    claims = [dom({"a"}, exhaustive=True), dom({"b"}, exhaustive=True)]
    overlap = expanded_overlap(claims, frozenset("ab"))
    assert overlap.items == {"a", "b"}
    assert overlap.exhaustive is False


def test_overlap_conditions_are_the_shared_cube_of_the_pair():
    only_a = dom({"a"}, exhaustive=True, conditions=cube({"X-3": ["no", "yes"]}))
    has_b = dom({"b"}, conditions=cube({"X-3": ["yes"], "X-4": ["no"]}))
    overlap = expanded_overlap([only_a, has_b], frozenset("ab"))
    assert overlap.conditions == cube({"X-3": ["yes"], "X-4": ["no"]})
    assert (
        expanded_overlap([has_b, only_a], frozenset("ab")).conditions
        == overlap.conditions
    )


def test_overlap_conditions_are_empty_unless_both_claims_hold_cubes():
    only_a = dom({"a"}, exhaustive=True)
    has_b = dom({"b"}, conditions=cube({"X-3": ["yes"]}))
    assert expanded_overlap([only_a, has_b], frozenset("ab")).conditions is None
    held = dom({"b"}, conditions=dcond(beliefs={"B-2": ["a"]}))
    assert expanded_overlap([only_a, held], frozenset("ab")).conditions is None


def test_overlap_conditions_hold_when_every_pair_shares_one_cube():
    shown = cube({"X-3": ["yes"]})
    claims = [
        dom({"a"}, exhaustive=True, conditions=shown),
        dom({"b"}, conditions=shown),
        dom({"c"}, conditions=shown),
    ]
    overlap = expanded_overlap(claims, frozenset("abc"))
    assert overlap.items == {"b", "c"}
    assert overlap.conditions == shown


def test_overlap_conditions_are_empty_when_pairs_share_different_cubes():
    claims = [
        dom({"a"}, exhaustive=True, conditions=cube({"X-3": ["yes", "no"]})),
        dom({"b"}, conditions=cube({"X-3": ["yes"]})),
        dom({"c"}, conditions=cube({"X-3": ["no"]})),
    ]
    overlap = expanded_overlap(claims, frozenset("abc"))
    assert overlap.items == {"b", "c"}
    assert overlap.conditions is None


# Every pair of subsets.

SUBSETS = [frozenset(c) for n in range(1, 5) for c in combinations("abcd", n)]


def test_exhaustive_expansion_over_every_subset_pair():
    checked = incompatible = 0
    for xs, ys in product(SUBSETS, repeat=2):
        a = dom(xs, exhaustive=True, claim_id="CL-1")
        b = dom(ys, claim_id="CL-2")
        domain = shared_domain("domain", [a, b], None)
        assert domain == xs | ys
        assert expand(a, domain) == (xs, domain - xs)
        assert expand(b, domain) == (ys, frozenset())
        expected = "exhaustive" if ys - xs else None
        assert incompatibility(a, b, domain) == expected
        assert incompatibility(b, a, domain) == expected
        overlap = expanded_overlap([a, b], domain)
        assert overlap == expanded_overlap([b, a], domain)
        assert overlap.items == ys - xs
        assert overlap.conditions is None
        assert overlap.exhaustive is False
        checked += 1
        incompatible += expected is not None
    assert (checked, incompatible) == (225, 160)


def test_two_exhaustive_domains_conflict_unless_they_are_equal():
    incompatible = 0
    for xs, ys in product(SUBSETS, repeat=2):
        a = dom(xs, exhaustive=True, claim_id="CL-1")
        b = dom(ys, exhaustive=True, claim_id="CL-2")
        domain = xs | ys
        expected = "exhaustive" if xs != ys else None
        assert incompatibility(a, b, domain) == expected
        assert incompatibility(b, a, domain) == expected
        assert expanded_overlap([a, b], domain).items == xs ^ ys
        incompatible += expected is not None
    assert incompatible == 210


def test_inclusive_domains_never_conflict():
    for xs, ys in product(SUBSETS, repeat=2):
        a, b = dom(xs, claim_id="CL-1"), dom(ys, claim_id="CL-2")
        domain = xs | ys
        assert incompatibility(a, b, domain) is None
        assert expanded_overlap([a, b], domain).items == frozenset()


def test_a_declared_domain_widens_what_an_exhaustive_claim_denies():
    declared = frozenset("abcde")
    a = dom({"a", "b"}, exhaustive=True)
    b = dom({"e"})
    inferred = shared_domain("domain", [a, b], None)
    assert incompatibility(a, b, inferred) == "exhaustive"
    assert expanded_overlap([a, b], declared).items == {"e"}
    assert expanded_overlap([a, dom({"a"})], declared).items == frozenset()


ITEMS = st.frozensets(st.sampled_from("abcd"), min_size=1)
LEVELS = st.sampled_from(["authoritative", "non_authoritative", "conditional"])


@st.composite
def claims_on(draw, attribute):
    """A claim on the domain of `X-1` or the authority of `X-1`."""
    shape = {
        "items": draw(ITEMS),
        "polarity": draw(st.sampled_from(["asserts", "denies"])),
        "exhaustive": draw(st.booleans()),
    }
    if attribute == "domain":
        return dom(**shape)
    return claim("X-1", "authority", value=auth(draw(LEVELS)), **shape)


ATTRIBUTES = st.sampled_from(["domain", "authority"])


@st.composite
def claim_pairs(draw):
    attribute = draw(ATTRIBUTES)
    return draw(claims_on(attribute)), draw(claims_on(attribute))


@given(claim_pairs())
def test_every_view_of_a_pair_is_symmetric(pair):
    a, b = pair
    domain = shared_domain(a.attribute, [a, b], None)
    rule_found = incompatibility(a, b, domain)
    assert rule_found == incompatibility(b, a, domain)
    assert pair_overlap_items(a, b, domain) == pair_overlap_items(b, a, domain)
    overlap = expanded_overlap([a, b], domain)
    assert overlap == expanded_overlap([b, a], domain)
    assert bool(overlap.items) == (rule_found is not None)


@given(claim_pairs())
def test_a_claim_never_conflicts_with_itself(pair):
    a, _ = pair
    domain = shared_domain(a.attribute, [a], None)
    assert incompatibility(a, a, domain) is None
