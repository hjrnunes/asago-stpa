"""Tests for revision-bound availability and the trace edges behind it."""

from typing import get_args

import pytest
from contract.builders import (
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)
from logic_helpers import (
    deps_v,
    derive,
    key,
    make_unavailable,
    one_reference_per_type,
    question_changed,
    question_row,
    ref,
    reference_pairs,
    resolution,
    revised,
    run_record,
    snap_with,
    with_questions,
)

from asago_stpa.logic.availability import (
    REF_CHECKS,
    answer_ref_satisfied,
    blocking_conflicts,
    claim_edges,
    claim_ref_satisfied,
    conflict_edges,
    dependency_edges,
    deterministic_ref_satisfied,
    directly_unavailable,
    input_ref_satisfied,
    observability_edges,
    propagate,
    provenance_edges,
    question_nodes,
    record_ref_satisfied,
    ref_satisfied,
    reference_edges,
    resolution_ref_satisfied,
    trace_edges,
    unavailable_ids,
)
from asago_stpa.logic.eligibility import build_handoff
from asago_stpa.model.base import (
    ProvenanceRef,
    QuestionDeps,
    deps_digest,
    reference_fields,
    references,
)
from asago_stpa.model.inputs import (
    AnalysisInput,
    SourceDocument,
    ToolCatalog,
    ToolSpec,
)
from asago_stpa.model.ledger import TERMINAL
from asago_stpa.model.purpose import SystemConstraint
from asago_stpa.model.snapshot import (
    TABLES,
    Snapshot,
    all_records,
    get,
    with_added,
)

BUILDERS = (payments_complete, payments_partial, payments_blocked, empty_complete)
NOT_TERMINAL = ("open", "scheduled", "deferred", "stale", "blocked_conflict")


def input_with_tools(base: AnalysisInput, count: int) -> AnalysisInput:
    """`base` with a second document and a catalog of `count` tools."""
    tools = tuple(
        ToolSpec(
            name=f"tool-{n}",
            description="A made-up tool.",
            input_schema_json="{}",
            output_schema_json=None,
            annotations_json="{}",
            params=(),
        )
        for n in range(1, count + 1)
    )
    return base.model_copy(
        update={
            "tools": ToolCatalog(
                tools=tools,
                completeness="complete",
                source_format="mcp",
                raw_digest="digest",
            ),
            "supporting_sources": (
                SourceDocument(id="doc-notes", kind="supporting", text="Notes."),
            ),
        }
    )


def keep_first(snap: Snapshot) -> Snapshot:
    """`snap` with `CCF-1` resolved by keeping `CL-1` and superseding `CL-2`."""
    return with_added(snap, resolution(snap, "keep", keep=["CL-1"]))


# Answers.


def test_superseded_answer_stays_unavailable(snap_answered_twice):
    gone = unavailable_ids(snap_answered_twice)
    assert {"ANS-1", "CL-1"} <= gone
    assert not {"ANS-2", "CL-2"} & gone


def test_superseded_answer_stays_unavailable_with_the_current_premises(
    snap_answered_twice,
):
    snap = revised(snap_answered_twice, "ANS-1", premises=deps_v(2))
    assert ref_satisfied(snap, ref("answer", "ANS-2"))
    assert not ref_satisfied(snap, ref("answer", "ANS-1"))
    assert "ANS-1" in unavailable_ids(snap)


@pytest.mark.parametrize("status", TERMINAL)
def test_an_answer_to_a_finished_question_is_available(snap_answered_twice, status):
    snap = question_changed(snap_answered_twice, key(), status=status)
    assert answer_ref_satisfied(snap, ref("answer", "ANS-2"))
    assert "ANS-2" not in unavailable_ids(snap)


@pytest.mark.parametrize("status", NOT_TERMINAL)
def test_an_answer_to_an_unfinished_question_is_unavailable(
    snap_answered_twice, status
):
    snap = question_changed(snap_answered_twice, key(), status=status)
    assert not answer_ref_satisfied(snap, ref("answer", "ANS-2"))
    assert {"ANS-2", "CL-2"} <= unavailable_ids(snap)


def test_an_answer_bound_against_other_dependencies_is_unavailable(
    snap_answered_twice,
):
    snap = question_changed(snap_answered_twice, key(), deps=deps_v(3))
    assert not answer_ref_satisfied(snap, ref("answer", "ANS-2"))
    assert {"ANS-2", "CL-2"} <= unavailable_ids(snap)


def test_an_answer_without_its_question_is_unavailable(snap_answered_twice):
    snap = with_questions(snap_answered_twice)
    assert not answer_ref_satisfied(snap, ref("answer", "ANS-2"))
    other = question_row(key("assess_authority", "BU-2"), deps_v(2), answer="ANS-2")
    assert not answer_ref_satisfied(
        with_questions(snap_answered_twice, other), ref("answer", "ANS-2")
    )


def test_an_answer_the_question_does_not_name_is_unavailable(snap_answered_twice):
    snap = question_changed(snap_answered_twice, key(), answer=None)
    assert not answer_ref_satisfied(snap, ref("answer", "ANS-2"))


def test_a_reference_to_a_missing_answer_is_not_satisfied(snap_answered_twice):
    assert not answer_ref_satisfied(snap_answered_twice, ref("answer", "ANS-9"))


# Records and their revisions.


def test_record_derived_at_an_old_revision_is_unavailable(snap_old_rev_dependent):
    assert "SC-1a" in unavailable_ids(snap_old_rev_dependent)


def test_only_the_dependent_is_unavailable_when_its_source_moved(
    snap_old_rev_dependent,
):
    assert unavailable_ids(snap_old_rev_dependent) == {"SC-1a"}


def test_a_dependent_stays_available_while_its_source_keeps_the_revision(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot,
        SystemConstraint(
            id="SC-1a",
            vulnerabilities=("V-1",),
            form="prevent",
            statement="The assistant asks first.",
            derived_from=(ref("record", "V-1", 0),),
        ),
    )
    assert unavailable_ids(snap) == frozenset()


def test_unavailability_follows_a_chain_of_derivations(snap_old_rev_dependent):
    snap = with_added(
        snap_old_rev_dependent,
        SystemConstraint(
            id="SC-1b",
            vulnerabilities=(),
            form="detect_minimise",
            statement="The assistant reports what it paid.",
            derived_from=(ref("record", "SC-1a", 0),),
        ),
    )
    assert unavailable_ids(snap) == {"SC-1a", "SC-1b"}


def test_record_ref_needs_the_exact_revision(complete_snapshot):
    assert record_ref_satisfied(complete_snapshot, ref("record", "V-1", 0))
    assert not record_ref_satisfied(complete_snapshot, ref("record", "V-1", 1))
    assert not record_ref_satisfied(complete_snapshot, ref("record", "V-9", 0))
    moved = revised(complete_snapshot, "V-1")
    assert record_ref_satisfied(moved, ref("record", "V-1", 1))
    assert not record_ref_satisfied(moved, ref("record", "V-1", 0))


def test_a_record_derived_from_a_missing_record_is_unavailable(complete_snapshot):
    snap = derive(complete_snapshot, "V-1", ref("record", "V-9", 0))
    gone = unavailable_ids(snap)
    assert {"V-1", "UCA-1", "SD-1", "FAC-1", "LS-1", "REQ-1", "OBS-1"} <= gone
    assert not {"SCO-1", "L-1", "X-1", "IF-1"} & gone


# Claims, resolutions and inputs.


def test_claim_ref_needs_an_active_claim_at_its_revision(conflicted):
    assert claim_ref_satisfied(conflicted, ref("claim", "CL-1", 0))
    assert not claim_ref_satisfied(conflicted, ref("claim", "CL-1", 1))
    assert not claim_ref_satisfied(conflicted, ref("claim", "CL-9", 0))


def test_claim_ref_fails_once_a_resolution_supersedes_the_claim(conflicted):
    snap = with_added(conflicted, resolution(conflicted, "keep", keep=["CL-1"]))
    assert claim_ref_satisfied(snap, ref("claim", "CL-1", 0))
    assert not claim_ref_satisfied(snap, ref("claim", "CL-2", 0))


def test_claim_ref_fails_once_a_resolution_withdraws_the_claim(conflicted):
    snap = with_added(conflicted, resolution(conflicted, "withdraw"))
    assert not claim_ref_satisfied(snap, ref("claim", "CL-1", 0))


def test_resolution_ref_needs_the_resolution(conflicted):
    snap = with_added(conflicted, resolution(conflicted, "withdraw"))
    assert resolution_ref_satisfied(snap, ref("resolution", "RES-1"))
    assert not resolution_ref_satisfied(snap, ref("resolution", "RES-2"))
    assert not resolution_ref_satisfied(conflicted, ref("resolution", "RES-1"))


def test_input_ref_names_a_document_a_risk_or_a_tool(payments_input):
    snap = snap_with(input_with_tools(payments_input, 2))
    for named in ("doc-use-case", "doc-notes", "R1", "TL-1", "TL-2"):
        assert input_ref_satisfied(snap, ref("input", named)), named
    for named in ("doc-other", "R2", "TL-0", "TL-3", "TA-1", "SP-1"):
        assert not input_ref_satisfied(snap, ref("input", named)), named


def test_input_ref_to_a_tool_needs_a_catalog(payments_input):
    snap = snap_with(payments_input)
    assert not input_ref_satisfied(snap, ref("input", "TL-1"))
    assert input_ref_satisfied(snap, ref("input", "R1"))


def test_a_record_derived_from_a_missing_input_is_unavailable(complete_snapshot):
    snap = derive(complete_snapshot, "SCO-1", ref("input", "doc-use-case"))
    assert unavailable_ids(snap) == frozenset()
    snap = derive(complete_snapshot, "SCO-1", ref("input", "doc-gone"))
    assert "SCO-1" in unavailable_ids(snap)


# Deterministic runs.


@pytest.fixture
def snap_with_run(complete_snapshot):
    """`DR-1` read `V-1` at revision 0 and recorded the digest of those reads."""
    read = QuestionDeps(records=(("V-1", 0),))
    return with_added(
        complete_snapshot, run_record("DR-1", "V-1", read, deps_digest(read))
    )


def test_deterministic_ref_needs_the_run_and_the_records_it_read(snap_with_run):
    assert deterministic_ref_satisfied(snap_with_run, ref("deterministic", "DR-1"))
    assert not deterministic_ref_satisfied(snap_with_run, ref("deterministic", "DR-9"))
    moved = revised(snap_with_run, "V-1")
    assert not deterministic_ref_satisfied(moved, ref("deterministic", "DR-1"))


def test_a_record_derived_from_a_stale_run_is_unavailable(snap_with_run):
    fresh = derive(snap_with_run, "SCO-1", ref("deterministic", "DR-1"))
    assert unavailable_ids(fresh) == frozenset()
    moved = revised(fresh, "V-1")
    assert "SCO-1" in unavailable_ids(moved)


def test_a_run_read_a_missing_record_is_stale(complete_snapshot):
    read = QuestionDeps(records=(("V-9", 0),))
    snap = with_added(
        complete_snapshot, run_record("DR-1", "V-9", read, deps_digest(read))
    )
    assert not deterministic_ref_satisfied(snap, ref("deterministic", "DR-1"))


def test_current_deps_replace_the_staleness_check(snap_with_run):
    read = QuestionDeps(records=(("V-1", 0),))
    other = QuestionDeps(records=(("V-1", 3),))
    target = ref("deterministic", "DR-1")
    assert ref_satisfied(snap_with_run, target, {"V-1": read})
    assert not ref_satisfied(snap_with_run, target, {"V-1": other})
    assert not ref_satisfied(snap_with_run, target, {"V-2": read})
    assert not ref_satisfied(snap_with_run, ref("deterministic", "DR-9"), {"V-1": read})


def test_current_deps_decide_even_when_the_records_moved(snap_with_run):
    read = QuestionDeps(records=(("V-1", 0),))
    moved = revised(snap_with_run, "V-1")
    assert ref_satisfied(moved, ref("deterministic", "DR-1"), {"V-1": read})


def test_current_deps_leave_other_kinds_alone(complete_snapshot):
    assert ref_satisfied(complete_snapshot, ref("record", "V-1", 0), {})
    assert not ref_satisfied(complete_snapshot, ref("record", "V-1", 1), {})


def test_ref_checks_cover_every_kind_once():
    kinds = get_args(ProvenanceRef.model_fields["kind"].annotation)
    assert [kind for kind, _ in REF_CHECKS] == sorted(kinds)


def test_ref_satisfied_dispatches_on_the_kind(snap_answered_twice):
    assert ref_satisfied(snap_answered_twice, ref("answer", "ANS-2"))
    assert not ref_satisfied(snap_answered_twice, ref("answer", "ANS-1"))
    assert ref_satisfied(snap_answered_twice, ref("record", "ANS-2", 0))
    assert not ref_satisfied(snap_answered_twice, ref("record", "ANS-2", 1))


# Edges.


def test_reference_edges_run_from_the_record_to_its_target(complete_snapshot):
    edges = reference_edges(complete_snapshot)
    assert ("FAC-4", "IF-1") in edges and ("IF-1", "FAC-4") not in edges
    assert ("LS-3", "FAC-4") in edges
    assert len(edges) == sum(len(references(r)) for r in all_records(complete_snapshot))


def test_observability_edges_run_from_the_requirement(complete_snapshot):
    assert observability_edges(complete_snapshot) == (
        ("REQ-1", "OBS-1"),
        ("REQ-2", "OBS-2"),
    )


def test_claim_edges_run_from_an_element_to_its_active_claims(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    assert claim_edges(snap) == (("IF-1", "CL-1"), ("IF-1", "CL-2"))
    assert claim_edges(keep_first(snap)) == (("IF-1", "CL-1"),)


def test_claim_edges_skip_a_subject_the_snapshot_lacks(conflicted):
    assert claim_edges(conflicted) == ()


def test_conflict_edges_run_from_each_claim_to_its_open_conflict(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    assert conflict_edges(snap) == (("CL-1", "CCF-1"), ("CL-2", "CCF-1"))
    assert conflict_edges(keep_first(snap)) == ()


def test_trace_edges_join_the_four_kinds_in_order(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    assert trace_edges(snap) == (
        *reference_edges(snap),
        *observability_edges(snap),
        *claim_edges(snap),
        *conflict_edges(snap),
    )


def test_provenance_edges_run_from_a_record_to_what_it_cites(snap_answered_twice):
    assert provenance_edges(snap_answered_twice) == (
        ("CL-1", "ANS-1"),
        ("CL-2", "ANS-2"),
    )


def test_dependency_edges_add_provenance_to_the_trace(snap_answered_twice):
    assert dependency_edges(snap_answered_twice) == (
        *trace_edges(snap_answered_twice),
        *provenance_edges(snap_answered_twice),
    )


# Direct unavailability.


def test_claims_in_an_open_conflict_are_directly_unavailable(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    assert directly_unavailable(snap) == {"CL-1", "CL-2"}


def test_a_claim_a_resolution_superseded_is_directly_unavailable(
    snap_factor_in_conflict_without_provenance,
):
    snap = keep_first(snap_factor_in_conflict_without_provenance)
    assert directly_unavailable(snap) == {"CL-2"}


def test_a_resolved_conflict_frees_the_elements_and_their_dependants(
    snap_factor_in_conflict_without_provenance,
):
    snap = keep_first(snap_factor_in_conflict_without_provenance)
    gone = unavailable_ids(snap)
    assert gone == {"CL-2", "CCF-1", "RES-1"}
    assert not {"CL-1", "IF-1", "FAC-4", "LS-3"} & gone


def test_directly_unavailable_holds_the_answer_and_the_record_citing_it(
    snap_answered_twice,
):
    assert directly_unavailable(snap_answered_twice) == {"ANS-1", "CL-1"}


def test_directly_unavailable_holds_a_record_with_a_stale_reference(
    snap_old_rev_dependent,
):
    assert directly_unavailable(snap_old_rev_dependent) == {"SC-1a"}


def test_nothing_is_directly_unavailable_in_a_sound_snapshot(complete_snapshot):
    assert directly_unavailable(complete_snapshot) == frozenset()


# Propagation.


def test_propagation_crosses_a_chain_as_long_as_the_graph():
    nodes = [f"n{i}" for i in range(40)]
    edges = tuple(zip(nodes[1:], nodes, strict=False))
    assert propagate(frozenset({"n0"}), edges) == frozenset(nodes)


def test_propagation_over_a_snapshot_without_edges_keeps_the_seed(payments_input):
    snap = snap_with(payments_input)
    assert dependency_edges(snap) == ()
    assert propagate(frozenset({"a"}), dependency_edges(snap)) == {"a"}


def test_propagation_runs_from_a_target_to_its_dependants():
    edges = (("b", "a"), ("c", "b"), ("d", "x"))
    assert propagate(frozenset({"b"}), edges) == {"b", "c"}
    assert propagate(frozenset({"a"}), edges) == {"a", "b", "c"}


def test_propagation_keeps_seeds_that_no_edge_names():
    assert propagate(frozenset({"p", "q"}), ()) == {"p", "q"}
    assert propagate(frozenset({"p", "q"}), (("b", "a"),)) == {"p", "q"}


def test_propagation_of_nothing_is_nothing():
    assert propagate(frozenset(), (("b", "a"),)) == frozenset()


def test_propagation_stops_in_a_cycle():
    edges = (("a", "b"), ("b", "c"), ("c", "a"))
    assert propagate(frozenset({"a"}), edges) == {"a", "b", "c"}


def test_propagation_takes_a_one_shot_iterator():
    edges = iter((("b", "a"), ("c", "b")))
    assert propagate(frozenset({"a"}), edges) == {"a", "b", "c"}


# Every reference is an edge.


def test_every_reference_field_is_an_edge():
    for name, model in TABLES:
        for field in reference_fields(model):
            assert field.namespace in {"element", "risk", "span", "tool", "tool_arg"}, (
                name,
                field,
            )
    snapshot = payments_complete().snapshot
    for record, target in one_reference_per_type(snapshot):
        assert record.id in unavailable_ids(make_unavailable(snapshot, target))


def test_every_reference_position_of_the_fixture_is_an_edge():
    snapshot = payments_complete().snapshot
    assert unavailable_ids(snapshot) == frozenset()
    seen = set()
    for record, path, target in reference_pairs(snapshot):
        if (type(record), path) in seen:
            continue
        seen.add((type(record), path))
        broken = unavailable_ids(make_unavailable(snapshot, target))
        assert record.id in broken, (record.id, path, target)
    assert len(seen) >= 30


def test_one_reference_per_type_has_one_pair_for_each_type():
    pairs = one_reference_per_type(payments_complete().snapshot)
    types = [type(record) for record, _ in pairs]
    assert len(types) == len(set(types)) >= 15


def test_making_a_target_unavailable_blocks_only_what_depends_on_it(complete_snapshot):
    broken = unavailable_ids(make_unavailable(complete_snapshot, "FAC-4"))
    assert broken == {"FAC-4", "LS-3", "REQ-2", "OBS-2"}


def test_a_structural_reference_to_a_conflicted_element_blocks(
    snap_factor_in_conflict_without_provenance,
):
    gone = unavailable_ids(snap_factor_in_conflict_without_provenance)
    assert {"CCF-1", "CL-1", "CL-2", "IF-1", "FAC-4", "LS-3"} <= gone
    assert not {"LS-1", "LS-2", "FAC-1", "FAC-2", "FAC-3"} & gone


def test_structural_reference_alone_blocks(
    snap_factor_in_conflict_without_provenance,
):
    h = build_handoff(snap_factor_in_conflict_without_provenance, "incomplete")
    assert "LS-3" in {i.id for i in h.ineligible}


# Blocking conflicts.


def deps_on(*pairs: str) -> QuestionDeps:
    return QuestionDeps(claims=frozenset(pairs))


def ask(snap: Snapshot, deps: QuestionDeps, subject: str = "IF-1") -> Snapshot:
    """`snap` with one ledger entry on `deps` and the key `key("ask")`."""
    return with_questions(snap, question_row(key("ask", subject), deps, status="open"))


def test_a_question_on_conflicting_claims_is_blocked(
    snap_factor_in_conflict_without_provenance,
):
    snap = ask(snap_factor_in_conflict_without_provenance, deps_on("IF-1|freshness"))
    assert blocking_conflicts(snap, key("ask", "IF-1")) == ("CCF-1",)


def test_a_question_on_other_claims_is_not_blocked(
    snap_factor_in_conflict_without_provenance,
):
    snap = ask(snap_factor_in_conflict_without_provenance, deps_on("IF-1|domain"))
    assert blocking_conflicts(snap, key("ask", "IF-1")) == ()


def test_a_question_on_a_record_that_reaches_the_conflict_is_blocked(
    snap_factor_in_conflict_without_provenance,
):
    for record_id in ("IF-1", "FAC-4", "LS-3", "REQ-2"):
        deps = QuestionDeps(records=((record_id, 0),))
        snap = ask(snap_factor_in_conflict_without_provenance, deps)
        assert blocking_conflicts(snap, key("ask", "IF-1")) == ("CCF-1",), record_id


def test_a_question_on_a_record_that_misses_the_conflict_is_not_blocked(
    snap_factor_in_conflict_without_provenance,
):
    deps = QuestionDeps(records=(("LS-1", 0), ("V-1", 0)))
    snap = ask(snap_factor_in_conflict_without_provenance, deps)
    assert blocking_conflicts(snap, key("ask", "IF-1")) == ()


def test_collections_and_sources_block_nothing(
    snap_factor_in_conflict_without_provenance,
):
    deps = QuestionDeps(
        collections=(("IF-1", "digest"),), sources=(("CCF-1", "digest"),)
    )
    snap = ask(snap_factor_in_conflict_without_provenance, deps)
    assert blocking_conflicts(snap, key("ask", "IF-1")) == ()


def test_a_question_the_ledger_lacks_is_blocked_by_nothing(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    assert blocking_conflicts(snap, key("ask", "IF-1")) == ()
    snap = ask(snap, deps_on("IF-1|freshness"))
    assert blocking_conflicts(snap, key("ask", "IF-2")) == ()


def test_a_resolved_conflict_blocks_nothing(
    snap_factor_in_conflict_without_provenance,
):
    snap = keep_first(snap_factor_in_conflict_without_provenance)
    snap = ask(snap, deps_on("IF-1|freshness"))
    assert blocking_conflicts(snap, key("ask", "IF-1")) == ()


def test_blocking_conflicts_come_sorted(snap_two_attributes_conflicted):
    snap = snap_two_attributes_conflicted.model_copy(
        update={
            "claim_conflicts": tuple(
                reversed(snap_two_attributes_conflicted.claim_conflicts)
            )
        }
    )
    both = ask(snap, deps_on("BU-1|freshness", "CF-1|effect"), "BU-1")
    assert blocking_conflicts(both, key("ask", "BU-1")) == ("CCF-1", "CCF-2")
    one = ask(snap, deps_on("CF-1|effect"), "BU-1")
    assert blocking_conflicts(one, key("ask", "BU-1")) == ("CCF-2",)


def test_a_question_counts_its_own_nodes_toward_the_bound(payments_input):
    asked = question_row(
        key("ask", "X-1"), QuestionDeps(records=(("X-1", 0), ("X-2", 0)))
    )
    snap = with_questions(Snapshot(input=payments_input), asked)
    assert blocking_conflicts(snap, key("ask", "X-1")) == ()


def test_question_nodes_hold_the_active_claims_of_each_pair(conflicted):
    asked = deps_on("BU-1|freshness")
    assert question_nodes(conflicted, asked) == {"CL-1", "CL-2"}
    assert question_nodes(keep_first(conflicted), asked) == {"CL-1"}


def test_question_nodes_leave_out_claims_of_other_pairs(conflicted):
    assert question_nodes(conflicted, deps_on("BU-1|effect")) == frozenset()
    assert question_nodes(conflicted, deps_on("IF-1|freshness")) == frozenset()


def test_question_nodes_hold_the_records_and_ignore_the_rest(conflicted):
    deps = QuestionDeps(
        records=(("V-1", 0), ("UCA-1", 2)),
        collections=(("vulnerabilities", "digest-1"),),
        sources=(("doc-use-case", "digest-2"),),
    )
    assert question_nodes(conflicted, deps) == {"V-1", "UCA-1"}


def test_a_conflict_the_walk_cannot_reach_is_not_reported(
    snap_two_attributes_conflicted,
):
    snap = ask(snap_two_attributes_conflicted, deps_on("BU-1|freshness"), "BU-1")
    assert blocking_conflicts(snap, key("ask", "BU-1")) == ("CCF-1",)


def test_blocking_conflicts_cross_a_long_derivation_chain(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    previous = "IF-1"
    for n in range(1, 41):
        item = f"SC-{n}a"
        snap = with_added(
            snap,
            SystemConstraint(
                id=item,
                vulnerabilities=(),
                form="prevent",
                statement="A link in the chain.",
                derived_from=(ref("record", previous, 0),),
            ),
        )
        previous = item
    snap = ask(snap, QuestionDeps(records=((previous, 0),)))
    assert blocking_conflicts(snap, key("ask", "IF-1")) == ("CCF-1",)


def test_given_the_edges_of_the_snapshot_blocking_conflicts_are_unchanged(
    snap_factor_in_conflict_without_provenance,
):
    edges = dependency_edges(snap_factor_in_conflict_without_provenance)
    for deps in (
        deps_on("IF-1|freshness"),
        deps_on("IF-1|domain"),
        QuestionDeps(records=(("LS-3", 0),)),
        QuestionDeps(records=(("V-1", 0),)),
    ):
        snap = ask(snap_factor_in_conflict_without_provenance, deps)
        assert blocking_conflicts(snap, key("ask", "IF-1"), edges) == (
            blocking_conflicts(snap, key("ask", "IF-1"))
        )


def test_blocking_conflicts_walk_the_edges_they_are_given(
    snap_factor_in_conflict_without_provenance,
):
    snap = ask(
        snap_factor_in_conflict_without_provenance,
        QuestionDeps(records=(("V-1", 0),)),
    )
    asked = key("ask", "IF-1")
    assert blocking_conflicts(snap, asked) == ()
    assert blocking_conflicts(snap, asked, (("V-1", "CCF-1"),)) == ("CCF-1",)
    blocked = ask(snap_factor_in_conflict_without_provenance, deps_on("IF-1|freshness"))
    assert blocking_conflicts(blocked, asked) == ("CCF-1",)
    assert blocking_conflicts(blocked, asked, ()) == ()


def test_the_edges_given_set_the_bound_of_the_walk(
    snap_factor_in_conflict_without_provenance,
):
    chain = tuple((f"N-{n}", f"N-{n + 1}") for n in range(1, 30))
    snap = ask(
        snap_factor_in_conflict_without_provenance,
        QuestionDeps(records=(("N-1", 0),)),
    )
    asked = key("ask", "IF-1")
    assert blocking_conflicts(snap, asked, (*chain, ("N-30", "CCF-1"))) == ("CCF-1",)


# The published fixtures.


@pytest.mark.parametrize("builder", BUILDERS)
def test_unavailable_ids_match_the_published_fixture(builder):
    bundle = builder()
    assert sorted(unavailable_ids(bundle.snapshot)) == list(bundle.unavailable)


@pytest.mark.parametrize("builder", BUILDERS)
def test_two_computations_agree(builder):
    snapshot = builder().snapshot
    assert unavailable_ids(snapshot) == unavailable_ids(snapshot)
    assert sorted(unavailable_ids(snapshot)) == sorted(unavailable_ids(snapshot))


def test_a_record_derived_from_an_older_revision_blocks_its_dependants():
    s = payments_complete().snapshot
    v = get(s, "V-1")
    s1 = with_added(
        s,
        SystemConstraint(
            id="SC-99",
            vulnerabilities=("V-1",),
            form="prevent",
            statement="probe",
            derived_from=(ProvenanceRef(kind="record", ref="V-1", rev=v.rev),),
        ),
    )
    assert "SC-99" not in unavailable_ids(s1)
    s2 = revised(s1, "V-1")
    assert "SC-99" in unavailable_ids(s2)
    assert "V-1" not in unavailable_ids(s2)
    assert unavailable_ids(s2) == unavailable_ids(s2)


def test_an_open_conflict_makes_exactly_its_dependants_unavailable():
    partial = payments_partial().snapshot
    complete = payments_complete().snapshot
    assert unavailable_ids(complete) == frozenset()
    expected = {
        "CCF-1",
        "CL-1",
        "CL-2",
        "FAC-4",
        "IF-1",
        "LS-3",
        "OBS-2",
        "REQ-2",
        "REQ-3",
    }
    assert unavailable_ids(partial) == expected
