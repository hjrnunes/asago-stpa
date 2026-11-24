"""Claim compatibility: which claims on one attribute can hold together.

Two known claims on one subject and attribute conflict only where their scopes
overlap and they say incompatible things there. An exhaustive claim speaks about
the whole shared domain, so it denies every item it does not list. Claims over
disjoint items or conditions are complementary and both stand.
"""

import operator
from collections.abc import Callable, Sequence
from itertools import combinations
from typing import Any, Literal, get_args

from asago_stpa.model.base import Cube, Duration, compare, cube
from asago_stpa.model.claims import (
    Claim,
    ClaimScope,
    FreshnessValue,
    ImplementationValue,
)
from asago_stpa.model.scenarios import Verb
from asago_stpa.model.structure import DecisionCondition

Conditions = Cube | DecisionCondition | None
# What a claim asserts and what it denies, after expansion.
Sides = tuple[frozenset[str], frozenset[str]]
Rule = Literal["polarity", "exhaustive", "single_valued"]

# The access verbs an actor can hold at a locus.
VERBS: tuple[str, ...] = get_args(Verb)

# Attributes whose value must agree over the items two claims share.
SINGLE_VALUED: frozenset[str] = frozenset(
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

# Implementation states that cannot both describe one element.
_ABSENCE_CLASHES = frozenset(
    {
        frozenset({"stated_absent", "evidenced"}),
        frozenset({"stated_absent", "demonstrated_inadequate"}),
    }
)


def shared_domain(
    attribute: str, claims: Sequence[Claim], declared: frozenset[str] | None
) -> frozenset[str]:
    """The items an exhaustive claim speaks about.

    The caller passes `declared` when the attribute has a declared domain, such
    as a variable's values. Otherwise the domain is every item the claims name.
    The attribute does not change the choice, because the claims already belong
    to one attribute.
    """
    if declared is not None:
        return declared
    return frozenset().union(*(c.scope.items for c in claims))


def expand(claim: Claim, domain: frozenset[str]) -> Sides:
    """The items a claim asserts and the items it denies over `domain`.

    An exhaustive asserting claim denies every item of the domain it does not
    list. A denying claim denies its items whether or not it is exhaustive.
    """
    items = claim.scope.items
    if claim.polarity == "denies":
        return frozenset(), items
    if claim.scope.exhaustive:
        return items, domain - items
    return items, frozenset()


def _stated(claim: Claim) -> Sides:
    """What a claim says before any expansion."""
    return expand(claim, frozenset())


def flow_states_cohold(a: str, b: str) -> bool:
    """Whether two states of one flow can hold together."""
    return (a == "not_received") == (b == "not_received")


def cubes_overlap(a: Cube, b: Cube) -> bool:
    """Whether two cubes share a context: no shared variable has disjoint values."""
    return all(x.values & y.values for x in a for y in b if x.var == y.var)


def _beliefs_overlap(a: DecisionCondition, b: DecisionCondition) -> bool:
    return all(
        x.values & y.values
        for x in a.beliefs
        for y in b.beliefs
        if x.belief == y.belief
    )


def _inputs_cohold(a: DecisionCondition, b: DecisionCondition) -> bool:
    return all(
        flow_states_cohold(x.state, y.state)
        for x in a.inputs
        for y in b.inputs
        if x.flow == y.flow
    )


def decisions_overlap(a: DecisionCondition, b: DecisionCondition) -> bool:
    """Whether two decision conditions can hold together.

    They cannot when a shared belief has disjoint values or a shared flow has
    states that exclude each other.
    """
    return _beliefs_overlap(a, b) and _inputs_cohold(a, b)


def conditions_overlap(a: Conditions, b: Conditions) -> bool:
    """Whether two conditions can hold together.

    No condition holds always. A cube and a decision condition speak about
    different things, so nothing shows that they exclude each other.
    """
    # A missing second condition counts as another kind.
    if a is None or type(a) is not type(b):
        return True
    if isinstance(a, DecisionCondition):
        return decisions_overlap(a, b)
    return cubes_overlap(a, b)


def comparable(a: Claim, b: Claim) -> bool:
    """Whether two claims say something about the same thing at once."""
    return (
        a.status == "known"
        and b.status == "known"
        and a.subject == b.subject
        and a.attribute == b.attribute
        and conditions_overlap(a.scope.conditions, b.scope.conditions)
    )


def polarity_clash(a: Sides, b: Sides) -> bool:
    """Whether one side asserts an item that the other denies."""
    a_asserted, a_denied = a
    b_asserted, b_denied = b
    return bool(a_asserted & b_denied) or bool(b_asserted & a_denied)


def implementation_values_differ(a: str, b: str) -> bool:
    """Whether two implementation states exclude each other.

    Only a stated absence clashes, with an evidenced or inadequate
    implementation. An inadequate implementation refines an evidenced one, and
    an unknown one says nothing.
    """
    return frozenset({a, b}) in _ABSENCE_CLASHES


def _implementation_claims_differ(
    a: ImplementationValue, b: ImplementationValue
) -> bool:
    return implementation_values_differ(a.implementation, b.implementation)


def _durations_differ(a: Duration, b: Duration) -> bool:
    return compare(a.interval(), b.interval()) in ("lt", "gt")


def _unspecified(value: object) -> bool:
    return value is None or value == "unknown"


def _field_differs(a: object, b: object) -> bool:
    if _unspecified(a) or _unspecified(b):
        return False
    if isinstance(a, Duration):
        return _durations_differ(a, b)
    if isinstance(a, tuple):
        return frozenset(a) != frozenset(b)
    return a != b


def freshness_values_differ(a: FreshnessValue, b: FreshnessValue) -> bool:
    """Whether two freshness values disagree on a field both specify.

    A field is unspecified when it is None or `unknown`. Two durations differ
    only when they cannot be equal, so a month and thirty days do not. Event
    lists compare as sets.
    """
    return any(
        _field_differs(getattr(a, name), getattr(b, name))
        for name in FreshnessValue.model_fields
    )


# Attribute to the rule that says whether two values differ. Every other
# attribute compares its values with `!=`.
VALUE_DIFFERS: tuple[tuple[str, Callable[[Any, Any], bool]], ...] = (
    ("freshness", freshness_values_differ),
    ("implementation", _implementation_claims_differ),
)


def single_valued_clash(attribute: str, a: Claim, b: Claim) -> bool:
    """Whether two known claims give a single-valued attribute two values.

    Both claims must assert a shared item, so a denial never clashes this way.
    """
    if attribute not in SINGLE_VALUED:
        return False
    if not _stated(a)[0] & _stated(b)[0]:
        return False
    differs = dict(VALUE_DIFFERS).get(attribute, operator.ne)
    return differs(a.value, b.value)


def pair_overlap_items(a: Claim, b: Claim, domain: frozenset[str]) -> frozenset[str]:
    """The items where two known claims clash, after expansion.

    That is each item one claim asserts and the other denies, plus the items
    both assert when the attribute is single-valued and their values differ.
    """
    a_asserted, a_denied = expand(a, domain)
    b_asserted, b_denied = expand(b, domain)
    items = (a_asserted & b_denied) | (b_asserted & a_denied)
    if single_valued_clash(a.attribute, a, b):
        items |= a_asserted & b_asserted
    return items


def shared_cube(a: Claim, b: Claim) -> Cube | None:
    """The contexts both claims hold in, when both conditions are cubes."""
    first, second = a.scope.conditions, b.scope.conditions
    if not (isinstance(first, tuple) and isinstance(second, tuple)):
        return None
    values: dict[str, frozenset[str]] = {}
    for entry in (*first, *second):
        values[entry.var] = values.get(entry.var, entry.values) & entry.values
    return cube(values)


def _stated_rule(a: Claim, b: Claim) -> Rule | None:
    if polarity_clash(_stated(a), _stated(b)):
        return "polarity"
    if single_valued_clash(a.attribute, a, b):
        return "single_valued"
    return None


def incompatibility(a: Claim, b: Claim, domain: frozenset[str]) -> Rule | None:
    """The rule by which two claims cannot both hold, or None.

    Claims that are not comparable never conflict. A clash in what the claims
    state is `polarity` or `single_valued`. A clash that appears only after an
    exhaustive claim denies the rest of `domain` is `exhaustive`.
    """
    if not comparable(a, b):
        return None
    stated = _stated_rule(a, b)
    if stated is not None:
        return stated
    if polarity_clash(expand(a, domain), expand(b, domain)):
        return "exhaustive"
    return None


def _incompatible_pairs(
    claims: Sequence[Claim], domain: frozenset[str]
) -> tuple[tuple[Claim, Claim], ...]:
    return tuple(
        (a, b)
        for a, b in combinations(claims, 2)
        if incompatibility(a, b, domain) is not None
    )


def _overlap_conditions(pairs: Sequence[tuple[Claim, Claim]]) -> Cube | None:
    """The one cube every pair shares, else None (the overlap holds always)."""
    cubes = {shared_cube(a, b) for a, b in pairs}
    return cubes.pop() if len(cubes) == 1 else None


def expanded_overlap(claims: Sequence[Claim], domain: frozenset[str]) -> ClaimScope:
    """Where the incompatible pairs among `claims` clash.

    The items are the union of each pair's clash. The conditions are the cube the
    pairs share, or None when the pairs share different cubes or any condition
    is not a cube. The scope is never exhaustive.
    """
    pairs = _incompatible_pairs(claims, domain)
    items = frozenset().union(*(pair_overlap_items(a, b, domain) for a, b in pairs))
    return ClaimScope(items=items, conditions=_overlap_conditions(pairs))
