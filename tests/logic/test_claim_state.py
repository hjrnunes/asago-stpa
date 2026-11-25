"""Tests for claim states, the conflict lifecycle and resolutions."""

from itertools import pairwise

import pytest
from contract.builders import payments_partial
from logic_helpers import (
    claim,
    dur,
    effect,
    effect_claim,
    freshness_claim,
    freshness_conflict,
    fv,
    resolution,
    snap_with,
)

from asago_stpa.logic.claim_state import (
    RULE_PRECEDENCE,
    active_claims,
    against_mismatch,
    apply_resolution,
    claim_state,
    components,
    conflict_not_open,
    conflict_rule,
    conflict_state,
    connected_components,
    empty_keep,
    find_conflicts,
    incompatible_edges,
    keep_outside_conflict,
    new_claim_problems,
    open_conflicts,
    payload_state,
    residual_incompatibility,
    resolution_problems,
    standings,
)
from asago_stpa.model.base import ProvenanceRef, cube
from asago_stpa.model.claims import (
    AuthorityValue,
    ClaimScope,
    DomainValue,
    NotAssessableValue,
    UnknownValue,
)
from asago_stpa.model.snapshot import get, with_added, with_replaced

UNKNOWN = UnknownValue(kind="unknown", note="not stated")
MISSING = NotAssessableValue(
    kind="not_assessable", missing_input="the retention policy"
)


def unknown_freshness(claim_id, subject="BU-1"):
    return claim(
        subject, "freshness", items={subject}, value=UNKNOWN, claim_id=claim_id
    )


def missing_freshness(claim_id, subject="BU-1"):
    return claim(
        subject, "freshness", items={subject}, value=MISSING, claim_id=claim_id
    )


def domain_claim(claim_id, items, **fields):
    return claim(
        "X-1",
        "domain",
        items=items,
        value=DomainValue(kind="domain"),
        claim_id=claim_id,
        **fields,
    )


def outside_claim(claim_id, amount, unit):
    """A freshness claim on the `BU-1` pair about an item no other claim names."""
    return claim(
        "BU-1",
        "freshness",
        items={"BU-9"},
        value=fv(update_interval=dur(amount, unit)),
        claim_id=claim_id,
    )


def effect_on_x(claim_id, result, items, **fields):
    return claim(
        "CF-1", "effect", items=items, value=effect(result), claim_id=claim_id, **fields
    )


def replacing(snap, *new_claims, outcome="replace"):
    """A resolution whose new claims skip the model's own validation.

    Building the resolution with an invalid claim fails at construction, so the
    claims go in by copy, as they would from a record that was never validated.
    """
    base = resolution(snap, outcome, new_claims=(freshness_claim("CL-9", 2, "day"),))
    return base.model_copy(update={"new_claims": new_claims})


def standing_of(snap):
    return dict(standings(snap))


def ids_of(claims):
    return tuple(c.id for c in claims)


# Finding conflicts.


def test_three_mutually_incompatible_claims_are_one_conflict(snap_three_latencies):
    found = find_conflicts(snap_three_latencies)
    assert len(found) == 1 and {c for c, _ in found[0].claims} == {
        "CL-1",
        "CL-2",
        "CL-3",
    }
    snap = with_added(snap_three_latencies, *found)
    assert find_conflicts(snap) == ()
    assert claim_state(snap, "BU-1", "freshness").status == "conflicting"


def test_a_found_conflict_describes_its_component(snap_three_latencies):
    (found,) = find_conflicts(snap_three_latencies)
    assert found.id == "CCF-1"
    assert found.rev == 0
    assert found.subject == "BU-1"
    assert found.attribute == "freshness"
    assert found.claims == (("CL-1", 0), ("CL-2", 0), ("CL-3", 0))
    assert found.overlap == ClaimScope(items=frozenset({"BU-1"}))
    assert found.rule == "single_valued"


def test_finding_conflicts_twice_gives_the_same_answer(snap_three_latencies):
    first = find_conflicts(snap_three_latencies)
    second = find_conflicts(snap_three_latencies)
    assert first == second
    assert [c.model_dump_json() for c in first] == [c.model_dump_json() for c in second]


def test_compatible_claims_raise_no_conflict(payments_input):
    snap = snap_with(
        payments_input,
        freshness_claim("CL-1", 1, "day"),
        freshness_claim("CL-2", 24, "hour"),
    )
    assert find_conflicts(snap) == ()


def test_unknown_and_not_assessable_claims_never_conflict(payments_input):
    snap = snap_with(
        payments_input,
        freshness_claim("CL-1", 1, "day"),
        unknown_freshness("CL-2"),
        missing_freshness("CL-3"),
    )
    assert find_conflicts(snap) == ()
    assert components(snap, "BU-1", "freshness") == ()


def test_conflicts_get_the_next_free_ids_in_pair_order(
    snap_two_attributes_conflicted,
):
    bare = snap_two_attributes_conflicted.model_copy(update={"claim_conflicts": ()})
    found = find_conflicts(bare)
    assert found == snap_two_attributes_conflicted.claim_conflicts
    assert [c.id for c in found] == ["CCF-1", "CCF-2"]


def test_only_the_unrecorded_conflict_is_new(snap_two_attributes_conflicted):
    first, _ = snap_two_attributes_conflicted.claim_conflicts
    partial = snap_two_attributes_conflicted.model_copy(
        update={"claim_conflicts": (first,)}
    )
    (found,) = find_conflicts(partial)
    assert (found.id, found.subject, found.attribute) == ("CCF-2", "CF-1", "effect")


def test_new_claim_joining_a_component_makes_the_old_conflict_historical(
    conflicted, nightly_claim
):
    snap = with_added(conflicted, nightly_claim)  # CL-3 clashes with CL-1 only
    assert conflict_state(snap, get(snap, "CCF-1")) == "historical"
    new = find_conflicts(snap)
    assert {c for c, _ in new[0].claims} == {"CL-1", "CL-2", "CL-3"}


def test_a_joining_claim_yields_one_new_conflict_and_leaves_one_open(
    conflicted, nightly_claim
):
    snap = with_added(conflicted, nightly_claim)
    (new,) = find_conflicts(snap)
    assert new.id == "CCF-2"
    joined = with_added(snap, new)
    assert open_conflicts(joined) == (new,)
    assert claim_state(joined, "BU-1", "freshness").conflicts == ("CCF-2",)
    assert find_conflicts(joined) == ()


def test_a_revised_claim_makes_the_conflict_historical(conflicted):
    revised = get(conflicted, "CL-2").model_copy(update={"rev": 1})
    snap = with_replaced(conflicted, revised)
    assert conflict_state(snap, get(snap, "CCF-1")) == "historical"
    (new,) = find_conflicts(snap)
    assert new.claims == (("CL-1", 0), ("CL-2", 1))


def test_a_found_conflict_carries_each_claims_revision(payments_input):
    older = freshness_claim("CL-1", 1, "month").model_copy(update={"rev": 3})
    snap = snap_with(payments_input, older, freshness_claim("CL-2", 1, "day"))
    (found,) = find_conflicts(snap)
    assert found.claims == (("CL-1", 3), ("CL-2", 0))


def test_a_second_component_on_a_recorded_pair_is_new(payments_input):
    snap = snap_with(
        payments_input,
        domain_claim("CL-1", {"a"}),
        domain_claim("CL-2", {"a"}, polarity="denies"),
        domain_claim("CL-3", {"c"}),
        domain_claim("CL-4", {"c"}, polarity="denies"),
    )
    first, second = find_conflicts(snap)
    assert [c for c, _ in first.claims] == ["CL-1", "CL-2"]
    assert [c for c, _ in second.claims] == ["CL-3", "CL-4"]
    assert (first.id, second.id) == ("CCF-1", "CCF-2")
    recorded = with_added(snap, first)
    (rest,) = find_conflicts(recorded)
    assert rest.id == "CCF-2"
    assert [c for c, _ in rest.claims] == ["CL-3", "CL-4"]


def test_exhaustive_overlap_is_expanded(snap_domain_exhaustive_vs_inclusive):
    c = find_conflicts(snap_domain_exhaustive_vs_inclusive)[0]
    assert c.rule == "exhaustive" and c.overlap.items == frozenset({"b"})


def test_a_polarity_conflict_is_named_by_its_rule(payments_input):
    snap = snap_with(
        payments_input,
        domain_claim("CL-1", {"a"}),
        domain_claim("CL-2", {"a"}, polarity="denies"),
    )
    (found,) = find_conflicts(snap)
    assert found.rule == "polarity"
    assert found.overlap.items == frozenset({"a"})


def test_the_overlap_keeps_the_conditions_both_claims_share(payments_input):
    first = claim(
        "BU-1",
        "freshness",
        items={"BU-1"},
        value=fv(update_interval=dur(1, "month")),
        conditions=cube({"X-1": ["a", "b"]}),
        claim_id="CL-1",
    )
    second = claim(
        "BU-1",
        "freshness",
        items={"BU-1"},
        value=fv(update_interval=dur(1, "day")),
        conditions=cube({"X-1": ["b", "c"]}),
        claim_id="CL-2",
    )
    (found,) = find_conflicts(snap_with(payments_input, first, second))
    assert found.overlap.conditions == cube({"X-1": ["b"]})
    assert found.overlap.items == frozenset({"BU-1"})


def test_the_rule_with_the_highest_precedence_names_the_conflict(payments_input):
    polarity = snap_with(
        payments_input,
        effect_on_x("CL-1", "refund", {"x"}),
        effect_on_x("CL-2", "charge", {"x"}, polarity="denies"),
        effect_on_x("CL-3", "charge", {"x"}),
    )
    (found,) = find_conflicts(polarity)
    assert found.rule == "polarity"
    assert [c for c, _ in found.claims] == ["CL-1", "CL-2", "CL-3"]
    exhaustive = snap_with(
        payments_input,
        effect_on_x("CL-1", "refund", {"a"}, exhaustive=True),
        effect_on_x("CL-2", "charge", {"b"}),
        effect_on_x("CL-3", "charge", {"a"}),
    )
    (found,) = find_conflicts(exhaustive)
    assert found.rule == "exhaustive"
    assert [c for c, _ in found.claims] == ["CL-1", "CL-2", "CL-3"]
    assert found.overlap.items == frozenset({"a", "b"})


def test_conflict_rule_follows_the_precedence():
    assert RULE_PRECEDENCE == ("polarity", "exhaustive", "single_valued")
    assert conflict_rule(["single_valued", "exhaustive", "polarity"]) == "polarity"
    assert conflict_rule(["exhaustive", "polarity"]) == "polarity"
    assert conflict_rule(["single_valued", "polarity"]) == "polarity"
    assert conflict_rule(["single_valued", "exhaustive"]) == "exhaustive"
    assert conflict_rule(iter(["single_valued", "single_valued"])) == "single_valued"
    assert conflict_rule(["exhaustive"]) == "exhaustive"


def test_conflict_rule_needs_a_known_rule():
    with pytest.raises(ValueError, match="no conflict rule"):
        conflict_rule([])
    with pytest.raises(ValueError, match="no conflict rule"):
        conflict_rule(["unheard_of"])


def test_incompatible_edges_name_each_clashing_pair(snap_three_latencies):
    claims = snap_three_latencies.claims
    domain = frozenset({"BU-1"})
    assert incompatible_edges(claims, domain) == (
        ("CL-1", "CL-2", "single_valued"),
        ("CL-1", "CL-3", "single_valued"),
        ("CL-2", "CL-3", "single_valued"),
    )


def test_incompatible_edges_skip_compatible_pairs(conflicted, nightly_claim):
    claims = (*conflicted.claims, nightly_claim)
    assert incompatible_edges(claims, frozenset({"BU-1"})) == (
        ("CL-1", "CL-2", "single_valued"),
        ("CL-1", "CL-3", "single_valued"),
    )
    assert incompatible_edges((), frozenset()) == ()
    assert incompatible_edges(claims[:1], frozenset()) == ()


def test_incompatible_edges_report_the_rule_of_each_pair():
    claims = (
        domain_claim("CL-1", {"a"}),
        domain_claim("CL-2", {"a"}, polarity="denies"),
        domain_claim("CL-3", {"z"}, exhaustive=True),
    )
    assert incompatible_edges(claims, frozenset({"a", "z"})) == (
        ("CL-1", "CL-2", "polarity"),
        ("CL-1", "CL-3", "exhaustive"),
    )


# Components.


def test_components_of_a_conflicted_pair(conflicted):
    assert components(conflicted, "BU-1", "freshness") == (frozenset({"CL-1", "CL-2"}),)


def test_components_of_other_pairs_are_empty(conflicted):
    assert components(conflicted, "BU-1", "effect") == ()
    assert components(conflicted, "BU-2", "freshness") == ()


def test_components_split_a_pair_by_connection(payments_input):
    snap = snap_with(
        payments_input,
        domain_claim("CL-3", {"c"}),
        domain_claim("CL-4", {"c"}, polarity="denies"),
        domain_claim("CL-1", {"a"}),
        domain_claim("CL-2", {"a"}, polarity="denies"),
        domain_claim("CL-5", {"q"}),
    )
    assert components(snap, "X-1", "domain") == (
        frozenset({"CL-1", "CL-2"}),
        frozenset({"CL-3", "CL-4"}),
    )


def test_an_exhaustive_claim_joins_the_claims_it_denies(payments_input):
    snap = snap_with(
        payments_input,
        domain_claim("CL-1", {"a"}),
        domain_claim("CL-2", {"b"}, exhaustive=True),
        domain_claim("CL-3", {"c"}),
    )
    assert components(snap, "X-1", "domain") == (frozenset({"CL-1", "CL-2", "CL-3"}),)


def test_claims_over_disjoint_conditions_are_complementary(payments_input):
    snap = snap_with(
        payments_input,
        claim(
            "BU-1",
            "freshness",
            items={"BU-1"},
            value=fv(update_interval=dur(1, "month")),
            conditions=cube({"X-1": ["a"]}),
            claim_id="CL-1",
        ),
        claim(
            "BU-1",
            "freshness",
            items={"BU-1"},
            value=fv(update_interval=dur(1, "day")),
            conditions=cube({"X-1": ["b"]}),
            claim_id="CL-2",
        ),
    )
    assert components(snap, "BU-1", "freshness") == ()
    assert find_conflicts(snap) == ()


def test_components_read_only_active_claims(conflicted):
    snap = apply_resolution(conflicted, resolution(conflicted, "keep", keep=("CL-2",)))
    assert components(snap, "BU-1", "freshness") == ()


def test_long_conflict_chain_is_one_component():
    nodes = [f"CL-{i}" for i in range(1, 31)]
    assert connected_components(nodes, pairwise(nodes)) == (frozenset(nodes),)


# Claim states.


def test_the_published_partial_fixture_holds_one_open_conflict():
    snap = payments_partial().snapshot
    ccf = get(snap, "CCF-1")
    claim_ids = {c for c, _ in ccf.claims}
    assert conflict_state(snap, ccf) == "open"
    assert all(standing_of(snap)[c] == "active" for c in claim_ids)
    state = claim_state(snap, ccf.subject, ccf.attribute)
    assert state.status == "conflicting"
    assert set(ids_of(active_claims(snap, ccf.subject, ccf.attribute))) == claim_ids
    assert components(snap, ccf.subject, ccf.attribute) == (frozenset(claim_ids),)
    assert find_conflicts(snap) == ()


def test_the_published_partial_fixture_conflict_is_found_again():
    snap = payments_partial().snapshot
    ccf = get(snap, "CCF-1")
    bare = snap.model_copy(update={"claim_conflicts": ()})
    (found,) = find_conflicts(bare)
    assert found == ccf
    assert found.model_dump_json() == ccf.model_dump_json()
    assert [c.model_dump_json() for c in find_conflicts(bare)] == [
        found.model_dump_json()
    ]


def test_claim_state_of_a_conflicted_pair(conflicted):
    state = claim_state(conflicted, "BU-1", "freshness")
    assert state.status == "conflicting"
    assert (state.subject, state.attribute) == ("BU-1", "freshness")
    assert state.claims == ("CL-1", "CL-2")
    assert state.history == ()
    assert state.conflicts == ("CCF-1",)


def test_claims_in_a_component_stay_known_until_the_conflict_is_recorded(
    snap_three_latencies,
):
    state = claim_state(snap_three_latencies, "BU-1", "freshness")
    assert state.status == "known"
    assert state.conflicts == ()


def test_a_conflict_on_another_pair_does_not_make_this_one_conflicting(
    snap_two_attributes_conflicted,
):
    snap = apply_resolution(
        snap_two_attributes_conflicted,
        resolution(snap_two_attributes_conflicted, "keep", keep=("CL-1",)),
    )
    assert claim_state(snap, "BU-1", "freshness").status == "known"
    effect_state = claim_state(snap, "CF-1", "effect")
    assert effect_state.status == "conflicting"
    assert effect_state.conflicts == ("CCF-2",)
    assert claim_state(snap, "CF-1", "freshness").status == "unknown"


def test_a_pair_without_claims_is_unknown(payments_input):
    state = claim_state(snap_with(payments_input), "BU-1", "freshness")
    assert state.status == "unknown"
    assert (state.claims, state.history, state.conflicts) == ((), (), ())


def test_a_known_claim_makes_the_pair_known(payments_input):
    snap = snap_with(
        payments_input, unknown_freshness("CL-1"), freshness_claim("CL-2", 1, "day")
    )
    state = claim_state(snap, "BU-1", "freshness")
    assert state.status == "known"
    assert state.claims == ("CL-1", "CL-2")


def test_claim_state_lists_claims_in_snapshot_order(payments_input):
    snap = snap_with(
        payments_input,
        freshness_claim("CL-2", 1, "day"),
        freshness_claim("CL-1", 1, "day"),
    )
    assert claim_state(snap, "BU-1", "freshness").claims == ("CL-2", "CL-1")


def test_claim_state_follows_the_payloads_when_nothing_is_known(payments_input):
    only_unknown = snap_with(payments_input, unknown_freshness("CL-1"))
    assert claim_state(only_unknown, "BU-1", "freshness").status == "unknown"
    only_missing = snap_with(payments_input, missing_freshness("CL-1"))
    assert claim_state(only_missing, "BU-1", "freshness").status == "not_assessable"


def test_payload_state_orders_known_over_not_assessable_over_unknown():
    known = freshness_claim("CL-1", 1, "day")
    unknown = unknown_freshness("CL-2")
    missing = missing_freshness("CL-3")
    assert payload_state([]) == "unknown"
    assert payload_state([known]) == "known"
    assert payload_state([unknown, known, missing]) == "known"
    assert payload_state([missing]) == "not_assessable"
    assert payload_state([missing, missing]) == "not_assessable"
    assert payload_state([missing, unknown]) == "unknown"
    assert payload_state([unknown]) == "unknown"


def test_claim_state_keeps_superseded_claims_as_history(conflicted):
    snap = apply_resolution(conflicted, resolution(conflicted, "keep", keep=("CL-2",)))
    state = claim_state(snap, "BU-1", "freshness")
    assert state.status == "known"
    assert state.claims == ("CL-2",)
    assert state.history == ("CL-1",)
    assert state.conflicts == ()


def test_withdrawing_every_claim_leaves_the_pair_unknown(conflicted):
    snap = apply_resolution(conflicted, resolution(conflicted, "withdraw"))
    state = claim_state(snap, "BU-1", "freshness")
    assert state.status == "unknown"
    assert state.claims == ()
    assert state.history == ("CL-1", "CL-2")


def test_withdrawing_falls_back_to_the_other_active_claims(conflicted):
    snap = with_added(conflicted, outside_claim("CL-3", 1, "hour"))
    after = apply_resolution(snap, resolution(snap, "withdraw"))
    state = claim_state(after, "BU-1", "freshness")
    assert state.status == "known"
    assert state.claims == ("CL-3",)
    assert state.history == ("CL-1", "CL-2")


def test_a_historical_conflict_is_not_listed_on_the_pair(conflicted, nightly_claim):
    snap = with_added(conflicted, nightly_claim)
    assert claim_state(snap, "BU-1", "freshness").status == "known"
    assert claim_state(snap, "BU-1", "freshness").conflicts == ()


# Active claims, standings and conflict states.


def test_active_claims_select_one_subject_and_attribute(
    snap_two_attributes_conflicted,
):
    snap = snap_two_attributes_conflicted
    assert ids_of(active_claims(snap, "BU-1", "freshness")) == ("CL-1", "CL-2")
    assert ids_of(active_claims(snap, "CF-1", "effect")) == ("CL-3", "CL-4")
    assert active_claims(snap, "BU-1", "effect") == ()
    assert active_claims(snap, "CF-1", "freshness") == ()


def test_active_claims_include_claims_that_are_not_known(payments_input):
    snap = snap_with(
        payments_input, unknown_freshness("CL-1"), missing_freshness("CL-2")
    )
    assert ids_of(active_claims(snap, "BU-1", "freshness")) == ("CL-1", "CL-2")


def test_active_claims_leave_out_superseded_and_withdrawn_claims(conflicted):
    kept = apply_resolution(conflicted, resolution(conflicted, "keep", keep=("CL-2",)))
    assert ids_of(active_claims(kept, "BU-1", "freshness")) == ("CL-2",)
    gone = apply_resolution(conflicted, resolution(conflicted, "withdraw"))
    assert active_claims(gone, "BU-1", "freshness") == ()


def test_every_claim_starts_active(conflicted):
    assert standings(conflicted) == (("CL-1", "active"), ("CL-2", "active"))


def test_an_empty_snapshot_has_no_standings(payments_input):
    assert standings(snap_with(payments_input)) == ()


def test_keep_one_of_three_resolves_with_no_residue(snap_three_conflicted):
    snap = apply_resolution(
        snap_three_conflicted,
        resolution(snap_three_conflicted, "keep", keep=("CL-2",)),
    )
    assert (
        dict(standings(snap))["CL-1"] == dict(standings(snap))["CL-3"] == "superseded"
    )
    assert open_conflicts(snap) == () and find_conflicts(snap) == ()


def test_keep_leaves_the_kept_claim_active_and_supersedes_the_rest(
    snap_three_conflicted,
):
    snap = apply_resolution(
        snap_three_conflicted,
        resolution(snap_three_conflicted, "keep", keep=("CL-2",)),
    )
    assert standings(snap) == (
        ("CL-1", "superseded"),
        ("CL-2", "active"),
        ("CL-3", "superseded"),
    )


def test_keep_may_name_several_compatible_claims(conflicted, nightly_claim):
    snap = with_added(conflicted, nightly_claim)
    snap = with_added(snap, find_conflicts(snap)[0])
    res = resolution(snap, "keep", keep=("CL-2", "CL-3"), conflict="CCF-2")
    after = apply_resolution(snap, res)
    assert standing_of(after) == {
        "CL-1": "superseded",
        "CL-2": "active",
        "CL-3": "active",
    }


@pytest.mark.parametrize(
    "outcome,expected",
    [
        ("keep", {"CL-1": "active", "CL-2": "superseded"}),
        ("withdraw", {"CL-1": "withdrawn", "CL-2": "withdrawn"}),
    ],
)
def test_standings_after_resolution(conflicted, outcome, expected):
    res = resolution(conflicted, outcome, keep=("CL-1",) if outcome == "keep" else ())
    snap = apply_resolution(conflicted, res)
    assert {k: v for k, v in standings(snap) if k in expected} == expected


def test_replace_supersedes_every_old_claim_and_adds_an_active_one(conflicted):
    new = freshness_claim("CL-9", 2, "day")
    res = resolution(conflicted, "replace", new_claims=(new,))
    snap = apply_resolution(conflicted, res)
    assert standings(snap) == (
        ("CL-1", "superseded"),
        ("CL-2", "superseded"),
        ("CL-3", "active"),
    )
    assert conflict_state(snap, get(snap, "CCF-1")) == "resolved"
    assert open_conflicts(snap) == () and find_conflicts(snap) == ()


def test_narrow_scopes_supersedes_every_old_claim_and_adds_the_narrowed_ones(
    conflicted,
):
    monthly = claim(
        "BU-1",
        "freshness",
        items={"BU-1"},
        value=fv(update_interval=dur(1, "month")),
        conditions=cube({"X-1": ["a"]}),
        claim_id="CL-8",
    )
    nightly = claim(
        "BU-1",
        "freshness",
        items={"BU-1"},
        value=fv(update_interval=dur(1, "day")),
        conditions=cube({"X-1": ["b"]}),
        claim_id="CL-9",
    )
    res = resolution(conflicted, "narrow_scopes", new_claims=(monthly, nightly))
    snap = apply_resolution(conflicted, res)
    assert standings(snap) == (
        ("CL-1", "superseded"),
        ("CL-2", "superseded"),
        ("CL-3", "active"),
        ("CL-4", "active"),
    )
    assert components(snap, "BU-1", "freshness") == ()
    assert find_conflicts(snap) == ()
    assert claim_state(snap, "BU-1", "freshness").status == "known"


def test_resolutions_stack_across_conflicts(snap_two_attributes_conflicted):
    first = apply_resolution(
        snap_two_attributes_conflicted,
        resolution(snap_two_attributes_conflicted, "keep", keep=("CL-1",)),
    )
    second = apply_resolution(first, resolution(first, "withdraw", conflict="CCF-2"))
    assert standing_of(second) == {
        "CL-1": "active",
        "CL-2": "superseded",
        "CL-3": "withdrawn",
        "CL-4": "withdrawn",
    }
    assert open_conflicts(second) == ()


def test_a_kept_claim_can_be_withdrawn_by_a_later_resolution(conflicted):
    first = apply_resolution(conflicted, resolution(conflicted, "keep", keep=("CL-2",)))
    # The new claim clashes with the kept one, so a new conflict opens.
    snap = with_added(first, freshness_claim("CL-3", 1, "hour"))
    (found,) = find_conflicts(snap)
    assert found.id == "CCF-2"
    assert found.claims == (("CL-2", 0), ("CL-3", 0))
    snap = with_added(snap, found)
    assert conflict_state(snap, get(snap, "CCF-1")) == "resolved"
    assert conflict_state(snap, found) == "open"
    done = apply_resolution(snap, resolution(snap, "withdraw", conflict="CCF-2"))
    assert standing_of(done) == {
        "CL-1": "superseded",
        "CL-2": "withdrawn",
        "CL-3": "withdrawn",
    }


def test_a_claim_that_clashes_with_the_active_set_opens_a_new_conflict(conflicted):
    kept = apply_resolution(conflicted, resolution(conflicted, "keep", keep=("CL-2",)))
    snap = with_added(kept, freshness_claim("CL-3", 1, "hour"))
    (found,) = find_conflicts(snap)
    assert found.claims == (("CL-2", 0), ("CL-3", 0))
    assert conflict_state(snap, get(snap, "CCF-1")) == "resolved"


def test_conflict_state_is_open_for_a_current_component(conflicted):
    assert conflict_state(conflicted, get(conflicted, "CCF-1")) == "open"


def test_conflict_state_is_resolved_once_a_resolution_names_it(conflicted):
    snap = apply_resolution(conflicted, resolution(conflicted, "keep", keep=("CL-1",)))
    assert conflict_state(snap, get(snap, "CCF-1")) == "resolved"


def test_conflict_state_is_resolved_even_when_it_also_looks_historical(conflicted):
    snap = apply_resolution(conflicted, resolution(conflicted, "withdraw"))
    # No component matches the conflict any more, yet it is resolved, not historical.
    assert components(snap, "BU-1", "freshness") == ()
    assert conflict_state(snap, get(snap, "CCF-1")) == "resolved"


def test_a_recorded_conflict_that_no_component_matches_is_historical(
    payments_input,
):
    snap = snap_with(
        payments_input,
        freshness_claim("CL-1", 1, "day"),
        freshness_claim("CL-2", 24, "hour"),
        freshness_conflict("CCF-1", "CL-1", "CL-2"),
    )
    assert conflict_state(snap, get(snap, "CCF-1")) == "historical"
    assert open_conflicts(snap) == ()


def test_open_conflicts_lists_the_open_ones_in_snapshot_order(
    snap_two_attributes_conflicted,
):
    snap = snap_two_attributes_conflicted
    assert [c.id for c in open_conflicts(snap)] == ["CCF-1", "CCF-2"]
    after = apply_resolution(
        snap, resolution(snap, "keep", keep=("CL-3",), conflict="CCF-2")
    )
    assert [c.id for c in open_conflicts(after)] == ["CCF-1"]


def test_open_conflicts_of_an_empty_snapshot_is_empty(payments_input):
    assert open_conflicts(snap_with(payments_input)) == ()


# Resolution checks.


def test_a_valid_resolution_has_no_problems(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",))
    assert resolution_problems(conflicted, res) == ()
    assert conflict_not_open(conflicted, res) == ()
    assert against_mismatch(conflicted, res) == ()
    assert new_claim_problems(conflicted, res) == ()
    assert residual_incompatibility(conflicted, res) == ()


def test_unrelated_open_conflict_does_not_block(snap_two_attributes_conflicted):
    res = resolution(
        snap_two_attributes_conflicted, "keep", keep=("CL-1",), conflict="CCF-1"
    )
    assert resolution_problems(snap_two_attributes_conflicted, res) == ()
    snap = apply_resolution(snap_two_attributes_conflicted, res)
    assert [c.id for c in open_conflicts(snap)] == ["CCF-2"]


def test_resolution_leaving_incompatible_pair_is_rejected(conflicted):
    with pytest.raises(ValueError, match="CCF-1"):
        apply_resolution(
            conflicted, resolution(conflicted, "keep", keep=("CL-1", "CL-2"))
        )


def test_the_remaining_pair_is_named(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1", "CL-2"))
    assert residual_incompatibility(conflicted, res) == (
        "CCF-1: CL-1 and CL-2 remain incompatible (single_valued)",
    )
    assert resolution_problems(conflicted, res) == residual_incompatibility(
        conflicted, res
    )


def test_every_remaining_pair_is_named(snap_three_conflicted):
    res = resolution(snap_three_conflicted, "keep", keep=("CL-1", "CL-2", "CL-3"))
    assert residual_incompatibility(snap_three_conflicted, res) == (
        "CCF-1: CL-1 and CL-2 remain incompatible (single_valued)",
        "CCF-1: CL-1 and CL-3 remain incompatible (single_valued)",
        "CCF-1: CL-2 and CL-3 remain incompatible (single_valued)",
    )


def test_keeping_two_of_three_still_leaves_a_pair(snap_three_conflicted):
    res = resolution(snap_three_conflicted, "keep", keep=("CL-1", "CL-3"))
    assert residual_incompatibility(snap_three_conflicted, res) == (
        "CCF-1: CL-1 and CL-3 remain incompatible (single_valued)",
    )


def test_an_exhaustive_claim_left_active_still_clashes(
    snap_domain_exhaustive_vs_inclusive,
):
    snap = snap_domain_exhaustive_vs_inclusive
    snap = with_added(snap, find_conflicts(snap)[0])
    res = resolution(snap, "keep", keep=("CL-1", "CL-2"))
    assert residual_incompatibility(snap, res) == (
        "CCF-1: CL-1 and CL-2 remain incompatible (exhaustive)",
    )
    ok = resolution(snap, "keep", keep=("CL-2",))
    assert resolution_problems(snap, ok) == ()


def test_replacement_claims_that_clash_are_rejected(conflicted):
    res = resolution(
        conflicted,
        "replace",
        new_claims=(
            freshness_claim("CL-8", 1, "hour"),
            freshness_claim("CL-9", 1, "week"),
        ),
    )
    assert residual_incompatibility(conflicted, res) == (
        "CCF-1: CL-3 and CL-4 remain incompatible (single_valued)",
    )
    with pytest.raises(ValueError, match="CL-3 and CL-4"):
        apply_resolution(conflicted, res)


def test_a_replacement_that_clashes_with_an_outside_claim_is_rejected(conflicted):
    # CL-3 sits on the pair but outside the conflict, and it stays active.
    snap = with_added(conflicted, outside_claim("CL-3", 1, "hour"))
    clash = outside_claim("CL-9", 5, "minute")
    res = resolution(snap, "replace", new_claims=(clash,))
    assert residual_incompatibility(snap, res) == (
        "CCF-1: CL-3 and CL-4 remain incompatible (single_valued)",
    )


def test_stale_against_revision_is_rejected(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",), against_revs=(0, 7))
    assert any("revision" in p for p in resolution_problems(conflicted, res))


def test_a_stale_revision_is_named_with_its_claim_and_both_revisions(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",), against_revs=(0, 7))
    assert against_mismatch(conflicted, res) == (
        "CCF-1: against has CL-2 at revision 7, but the conflict holds revision 0",
    )
    assert conflict_not_open(conflicted, res) == ()
    assert residual_incompatibility(conflicted, res) == ()


def test_every_stale_revision_is_named(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",), against_revs=(4, 7))
    assert [p.split(" at ")[0] for p in against_mismatch(conflicted, res)] == [
        "CCF-1: against has CL-1",
        "CCF-1: against has CL-2",
    ]


def test_against_must_name_the_conflicts_claims(snap_three_conflicted):
    res = resolution(snap_three_conflicted, "keep", keep=("CL-1",)).model_copy(
        update={"against": (("CL-1", 0), ("CL-2", 0))}
    )
    assert against_mismatch(snap_three_conflicted, res) == (
        "CCF-1: against and the conflict name different claims: CL-3",
    )
    extra = resolution(snap_three_conflicted, "keep", keep=("CL-1",)).model_copy(
        update={"against": (("CL-1", 0), ("CL-2", 0), ("CL-3", 0), ("CL-4", 0))}
    )
    assert against_mismatch(snap_three_conflicted, extra) == (
        "CCF-1: against and the conflict name different claims: CL-4",
    )


def test_every_claim_the_conflict_names_alone_is_listed(snap_three_conflicted):
    res = resolution(snap_three_conflicted, "keep", keep=("CL-1",)).model_copy(
        update={"against": (("CL-1", 0),)}
    )
    assert against_mismatch(snap_three_conflicted, res) == (
        "CCF-1: against and the conflict name different claims: CL-2, CL-3",
    )


def test_keeping_a_claim_outside_the_conflict_is_a_problem(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-9",))
    problem = "CCF-1: keep names CL-9, which the conflict does not hold"
    assert keep_outside_conflict(res) == (problem,)
    assert resolution_problems(conflicted, res) == (problem,)
    with pytest.raises(ValueError) as caught:
        apply_resolution(conflicted, res)
    assert str(caught.value) == problem


def test_every_foreign_kept_claim_is_named_once_in_order(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-9", "CL-7", "CL-1", "CL-9"))
    assert keep_outside_conflict(res) == (
        "CCF-1: keep names CL-7, which the conflict does not hold",
        "CCF-1: keep names CL-9, which the conflict does not hold",
    )
    assert resolution_problems(conflicted, res) == keep_outside_conflict(res)


def test_keeping_claims_of_the_conflict_is_not_a_foreign_keep(
    conflicted, snap_three_conflicted
):
    assert keep_outside_conflict(resolution(conflicted, "keep", keep=("CL-1",))) == ()
    both = resolution(conflicted, "keep", keep=("CL-1", "CL-2"))
    assert keep_outside_conflict(both) == ()
    two = resolution(snap_three_conflicted, "keep", keep=("CL-1", "CL-3"))
    assert keep_outside_conflict(two) == ()


@pytest.mark.parametrize("outcome", ["withdraw", "replace"])
def test_an_outcome_without_a_keep_list_has_no_foreign_keep(conflicted, outcome):
    new_claims = (freshness_claim("CL-9", 2, "day"),) if outcome == "replace" else ()
    res = resolution(conflicted, outcome, new_claims=new_claims)
    assert keep_outside_conflict(res) == ()


EMPTY_KEEP = (
    "CCF-1: outcome keep names no claim to keep; use withdraw to withdraw them all"
)


def test_a_keep_that_keeps_no_claim_is_a_problem(conflicted):
    res = resolution(conflicted, "keep")
    assert empty_keep(res) == (EMPTY_KEEP,)
    assert resolution_problems(conflicted, res) == (EMPTY_KEEP,)
    with pytest.raises(ValueError) as caught:
        apply_resolution(conflicted, res)
    assert str(caught.value) == EMPTY_KEEP


def test_the_empty_keep_problem_names_the_conflict_of_the_resolution(conflicted):
    res = resolution(conflicted, "keep").model_copy(update={"conflict": "CCF-7"})
    assert empty_keep(res) == (
        "CCF-7: outcome keep names no claim to keep; use withdraw to withdraw them all",
    )


def test_a_keep_that_names_a_claim_of_the_conflict_has_no_empty_keep(
    conflicted, snap_three_conflicted
):
    one = resolution(conflicted, "keep", keep=("CL-1",))
    assert empty_keep(one) == ()
    assert resolution_problems(conflicted, one) == ()
    both = resolution(conflicted, "keep", keep=("CL-1", "CL-2"))
    assert empty_keep(both) == ()
    two = resolution(snap_three_conflicted, "keep", keep=("CL-1", "CL-3"))
    assert empty_keep(two) == ()


def test_a_keep_of_a_foreign_claim_is_not_an_empty_keep(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-9",))
    assert empty_keep(res) == ()


@pytest.mark.parametrize("outcome", ["withdraw", "replace", "narrow_scopes"])
def test_an_outcome_other_than_keep_may_leave_keep_empty(conflicted, outcome):
    replacing_outcome = outcome != "withdraw"
    new_claims = (freshness_claim("CL-9", 2, "day"),) if replacing_outcome else ()
    res = resolution(conflicted, outcome, new_claims=new_claims)
    assert res.keep == ()
    assert empty_keep(res) == ()
    assert EMPTY_KEEP not in resolution_problems(conflicted, res)


def test_an_empty_keep_is_reported_with_the_other_problems_of_the_resolution(
    conflicted,
):
    stale = resolution(conflicted, "keep", against_revs=(0, 7))
    problems = resolution_problems(conflicted, stale)
    assert problems == (
        *against_mismatch(conflicted, stale),
        *empty_keep(stale),
    )
    assert len(problems) == 2 and "revision" in problems[0]
    assert problems[1] == EMPTY_KEEP


def test_a_kept_claim_is_judged_against_the_claims_the_resolution_names(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-2",)).model_copy(
        update={"against": (("CL-1", 0),)}
    )
    assert keep_outside_conflict(res) == (
        "CCF-1: keep names CL-2, which the conflict does not hold",
    )


def test_the_foreign_keep_check_follows_the_revision_check(conflicted):
    stale = resolution(conflicted, "keep", keep=("CL-9",), against_revs=(0, 7))
    resolved = apply_resolution(
        conflicted, resolution(conflicted, "keep", keep=("CL-1",))
    )
    for snap in (conflicted, resolved):
        assert resolution_problems(snap, stale) == (
            *conflict_not_open(snap, stale),
            *against_mismatch(snap, stale),
            *keep_outside_conflict(stale),
            *new_claim_problems(snap, stale),
            *residual_incompatibility(snap, stale),
        )
    counts = [len(resolution_problems(snap, stale)) for snap in (conflicted, resolved)]
    assert counts == [2, 3]
    revision, foreign = resolution_problems(conflicted, stale)
    assert "revision" in revision and "CL-9" in foreign


def test_a_resolution_of_a_missing_conflict_is_rejected(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",)).model_copy(
        update={"conflict": "CCF-9"}
    )
    assert resolution_problems(conflicted, res) == (
        "CCF-9: the snapshot holds no such conflict",
    )


def test_each_check_needs_a_conflict_the_snapshot_holds(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",)).model_copy(
        update={"conflict": "CCF-9"}
    )
    for check in (
        conflict_not_open,
        against_mismatch,
        new_claim_problems,
        residual_incompatibility,
    ):
        with pytest.raises(KeyError, match="CCF-9"):
            check(conflicted, res)


def test_a_resolution_of_something_else_than_a_conflict_is_rejected(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",)).model_copy(
        update={"conflict": "CL-1"}
    )
    assert resolution_problems(conflicted, res) == (
        "CL-1: the snapshot holds no such conflict",
    )


def test_a_resolved_conflict_is_not_open(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",))
    snap = apply_resolution(conflicted, res)
    assert conflict_not_open(snap, res) == (
        "CCF-1: the conflict is resolved, not open",
    )
    assert resolution_problems(snap, res) != ()


def test_a_historical_conflict_is_not_open(conflicted, nightly_claim):
    snap = with_added(conflicted, nightly_claim)
    res = resolution(snap, "keep", keep=("CL-1",))
    assert conflict_not_open(snap, res) == (
        "CCF-1: the conflict is historical, not open",
    )


def test_the_checks_run_in_a_fixed_order(conflicted, nightly_claim):
    res = resolution(conflicted, "keep", keep=("CL-1", "CL-2"), against_revs=(0, 7))
    resolved = apply_resolution(
        conflicted, resolution(conflicted, "keep", keep=("CL-1",))
    )
    historical = with_added(conflicted, nightly_claim)
    off_target = effect_claim("CL-5", "refund")
    replacing = resolution(
        conflicted,
        "replace",
        new_claims=(
            freshness_claim("CL-8", 1, "hour"),
            freshness_claim("CL-9", 1, "week"),
            off_target,
        ),
    )
    cases = [
        (conflicted, res),
        (resolved, res),
        (historical, res),
        (conflicted, replacing),
    ]
    for snap, case in cases:
        assert resolution_problems(snap, case) == (
            *conflict_not_open(snap, case),
            *against_mismatch(snap, case),
            *new_claim_problems(snap, case),
            *residual_incompatibility(snap, case),
        )
    assert [len(resolution_problems(snap, case)) for snap, case in cases] == [
        2,
        2,
        4,
        2,
    ]
    first, second, *_ = resolution_problems(historical, res)
    assert "historical" in first and "revision" in second
    assert "resolved" in resolution_problems(resolved, res)[0]
    new_problem, residual = resolution_problems(conflicted, replacing)
    assert "new claim CL-5" in new_problem and "remain incompatible" in residual


def test_new_claims_must_target_the_conflicts_pair(conflicted):
    elsewhere = effect_claim("CL-9", "refund")
    res = resolution(conflicted, "replace", new_claims=(elsewhere,))
    assert new_claim_problems(conflicted, res) == (
        "CCF-1: new claim CL-9 is about CF-1 effect, not BU-1 freshness",
    )
    assert resolution_problems(conflicted, res) == new_claim_problems(conflicted, res)


def test_a_new_claim_on_another_subject_is_not_the_conflicts_pair(conflicted):
    other_subject = freshness_claim("CL-9", 1, "day", subject="BU-2")
    res = resolution(conflicted, "replace", new_claims=(other_subject,))
    assert new_claim_problems(conflicted, res) == (
        "CCF-1: new claim CL-9 is about BU-2 freshness, not BU-1 freshness",
    )


def test_a_new_claim_must_pass_validation(conflicted):
    unreasoned = freshness_claim("CL-9", 2, "day").model_copy(
        update={"basis": "inference", "rationale": None}
    )
    res = replacing(conflicted, unreasoned)
    (problem,) = new_claim_problems(conflicted, res)
    assert problem.startswith("CCF-1: new claim CL-9 is invalid: ")
    assert "needs a rationale" in problem


def test_every_validation_error_of_a_new_claim_is_reported(conflicted):
    broken = freshness_claim("CL-9", 2, "day").model_copy(
        update={"polarity": "maybe", "basis": "guess"}
    )
    res = replacing(conflicted, broken)
    (problem,) = new_claim_problems(conflicted, res)
    assert "'denies'; Input should be 'source'" in problem


def test_a_new_claim_with_a_value_of_the_wrong_kind_is_invalid(conflicted):
    wrong = freshness_claim("CL-9", 2, "day").model_copy(
        update={
            "value": AuthorityValue(
                kind="authority", level="authoritative", observation="measures"
            )
        }
    )
    res = replacing(conflicted, wrong)
    (problem,) = new_claim_problems(conflicted, res)
    assert "does not fit attribute" in problem


def test_each_new_claim_is_checked(conflicted):
    unreasoned = freshness_claim("CL-8", 2, "day").model_copy(
        update={"basis": "inference", "rationale": None}
    )
    elsewhere = effect_claim("CL-9", "refund")
    res = replacing(conflicted, unreasoned, elsewhere, outcome="narrow_scopes")
    problems = new_claim_problems(conflicted, res)
    assert len(problems) == 2
    assert "CL-8" in problems[0] and "CL-9" in problems[1]


def test_a_new_claim_that_is_both_off_target_and_invalid_reports_both(conflicted):
    both = effect_claim("CL-9", "refund").model_copy(
        update={"basis": "assumption", "rationale": None}
    )
    res = replacing(conflicted, both)
    problems = new_claim_problems(conflicted, res)
    assert len(problems) == 2
    assert "is about CF-1 effect" in problems[0]
    assert "is invalid" in problems[1]


# Applying a resolution.


def test_applying_a_resolution_adds_it_and_changes_nothing_else(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",))
    snap = apply_resolution(conflicted, res)
    assert snap.claim_resolutions == (res,)
    assert snap.claims == conflicted.claims
    assert snap.claim_conflicts == conflicted.claim_conflicts
    assert conflicted.claim_resolutions == ()


def test_apply_rejects_with_every_problem_in_the_message(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1", "CL-2"), against_revs=(0, 7))
    with pytest.raises(ValueError) as caught:
        apply_resolution(conflicted, res)
    message = str(caught.value)
    assert message == "; ".join(resolution_problems(conflicted, res))
    assert "revision" in message and "remain incompatible" in message


def test_a_resolution_cannot_be_applied_twice(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",))
    snap = apply_resolution(conflicted, res)
    before = snap.model_dump_json()
    assert resolution_problems(snap, res) != ()
    with pytest.raises(ValueError, match="CCF-1"):
        apply_resolution(snap, res)
    assert snap.model_dump_json() == before


def test_the_same_resolution_gives_the_same_snapshot_twice(conflicted):
    res = resolution(conflicted, "keep", keep=("CL-1",))
    first = apply_resolution(conflicted, res)
    second = apply_resolution(conflicted, res)
    assert first == second
    assert first.model_dump_json() == second.model_dump_json()


def test_a_held_resolution_id_is_rejected(snap_two_attributes_conflicted):
    first = apply_resolution(
        snap_two_attributes_conflicted,
        resolution(snap_two_attributes_conflicted, "keep", keep=("CL-1",)),
    )
    reused = resolution(
        first, "keep", keep=("CL-3",), conflict="CCF-2", resolution_id="RES-1"
    )
    assert resolution_problems(first, reused) == ()
    with pytest.raises(ValueError, match="RES-1"):
        apply_resolution(first, reused)


def test_new_claims_get_the_next_free_ids_and_name_the_resolution(conflicted):
    first = freshness_claim("CL-1", 2, "day")  # its id is already taken
    second = freshness_claim("CL-2", 2, "day")
    res = resolution(conflicted, "replace", new_claims=(first, second))
    snap = apply_resolution(conflicted, res)
    added = snap.claims[2:]
    assert ids_of(added) == ("CL-3", "CL-4")
    origin = ProvenanceRef(kind="resolution", ref="RES-1", rev=0)
    assert [c.derived_from for c in added] == [(origin,), (origin,)]
    assert snap.claim_resolutions[0].new_claims == added


def test_new_claims_are_numbered_after_the_highest_claim_id(payments_input):
    snap = snap_with(
        payments_input,
        freshness_claim("CL-1", 1, "month"),
        freshness_claim("CL-2", 1, "day"),
        freshness_claim("CL-7", 1, "hour", subject="BU-5"),
        freshness_conflict("CCF-1", "CL-1", "CL-2"),
    )
    res = resolution(snap, "replace", new_claims=(freshness_claim("CL-9", 2, "day"),))
    after = apply_resolution(snap, res)
    assert after.claims[-1].id == "CL-8"


def test_a_new_claim_keeps_its_content_and_loses_its_old_provenance(conflicted):
    old = ProvenanceRef(kind="input", ref="doc-use-case", rev=0)
    new = freshness_claim("CL-9", 2, "day").model_copy(update={"derived_from": (old,)})
    res = resolution(conflicted, "replace", new_claims=(new,))
    added = apply_resolution(conflicted, res).claims[-1]
    assert added.derived_from == (ProvenanceRef(kind="resolution", ref="RES-1", rev=0),)
    assert added.model_dump(exclude={"id", "derived_from"}) == new.model_dump(
        exclude={"id", "derived_from"}
    )


def test_the_resolution_names_its_revision_in_the_provenance(conflicted):
    new = freshness_claim("CL-9", 2, "day")
    res = resolution(conflicted, "replace", new_claims=(new,)).model_copy(
        update={"rev": 4}
    )
    added = apply_resolution(conflicted, res).claims[-1]
    assert added.derived_from == (ProvenanceRef(kind="resolution", ref="RES-1", rev=4),)


def test_the_published_partial_fixture_resolves_by_every_outcome():
    snap = payments_partial().snapshot
    keep = apply_resolution(snap, resolution(snap, "keep", keep=("CL-1",)))
    assert standing_of(keep) == {"CL-1": "active", "CL-2": "superseded"}
    assert conflict_state(keep, get(keep, "CCF-1")) == "resolved"
    assert open_conflicts(keep) == () and find_conflicts(keep) == ()

    withdraw = apply_resolution(snap, resolution(snap, "withdraw"))
    assert standing_of(withdraw) == {"CL-1": "withdrawn", "CL-2": "withdrawn"}

    changed = get(snap, "CL-1").model_copy(
        update={
            "value": get(snap, "CL-1").value.model_copy(
                update={"update_guarantee": "periodic_copy"}
            )
        }
    )
    replace = apply_resolution(snap, resolution(snap, "replace", new_claims=(changed,)))
    assert standing_of(replace) == {
        "CL-1": "superseded",
        "CL-2": "superseded",
        "CL-3": "active",
    }
    assert replace.claims[-1].derived_from[0].ref == "RES-1"


def test_the_published_partial_fixture_rejects_a_bad_resolution():
    snap = payments_partial().snapshot
    with pytest.raises(ValueError, match="CCF-1"):
        apply_resolution(snap, resolution(snap, "keep", keep=("CL-1", "CL-2")))
    stale = resolution(snap, "keep", keep=("CL-1",), against_revs=(0, 7))
    assert any("revision" in p for p in resolution_problems(snap, stale))


def test_a_joining_claim_on_the_published_partial_fixture_makes_it_historical():
    snap = payments_partial().snapshot
    first = get(snap, "CL-1")
    joiner = first.model_copy(
        update={
            "id": "CL-3",
            "value": first.value.model_copy(update={"update_guarantee": "polled"}),
        }
    )
    joined = with_added(snap, joiner)
    assert conflict_state(joined, get(joined, "CCF-1")) == "historical"
    assert "CCF-1" not in [c.id for c in open_conflicts(joined)]
    (new,) = find_conflicts(joined)
    assert {c for c, _ in new.claims} == {"CL-1", "CL-2", "CL-3"}


def test_three_domain_claims_chain_through_the_exhaustive_one(payments_input):
    snap = snap_with(
        payments_input,
        domain_claim("CL-1", {"a"}),
        domain_claim("CL-2", {"b"}, exhaustive=True),
        domain_claim("CL-3", {"c"}),
    )
    assert components(snap, "X-1", "domain") == (frozenset({"CL-1", "CL-2", "CL-3"}),)
    assert incompatible_edges(snap.claims, frozenset("abc")) == (
        ("CL-1", "CL-2", "exhaustive"),
        ("CL-2", "CL-3", "exhaustive"),
    )
