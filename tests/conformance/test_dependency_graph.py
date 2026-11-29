"""The dependency graph of the method has no back-edge that the allowlist does not
explain, and the lint that says so reports each kind of broken graph.

The first group runs on the real registry and the three recorded cases; the second
builds graphs by hand, so each lint fails on a graph made to break it.
"""

from collections.abc import Sequence
from pathlib import Path

import pytest
from depgraph import graph, observe
from depgraph.audit import Audit, build_audit
from depgraph.graph import (
    ANY,
    CONTEXT_VARIABLES,
    UNSEEN_CLAIMS,
    CollectionRead,
    Edge,
    Entry,
    Node,
    Reads,
    Writes,
)
from depgraph.report import render

from asago_stpa.method.common import domain_claim
from asago_stpa.method.identify_loss_scenarios import AttackAssumption, _access_claim
from asago_stpa.method.registry import by_name
from asago_stpa.method.spec import Subject
from asago_stpa.model.base import QuestionDeps

# Actions that no recorded case enumerates: their reads are unobserved.
UNOBSERVED = (
    "judge_duration",
    "explain_belief_update",
    "hand_off_new_elements",
    "assess_requirement_observability",
)

# The actions that can reopen each other, through any chain of edges, in two
# groups: the steps of the vulnerability wording and the variables of the
# vulnerabilities, and the structure steps.
CYCLE_COMPONENTS = (
    frozenset(
        {
            "derive_system_constraints",
            "identify_vulnerability_variables",
            "review_vulnerability_wording",
        }
    ),
    frozenset(
        {
            "allocate_variables",
            "apply_structure_revisions",
            "assign_responsibilities",
            "decompose_variables",
            "identify_control_actions",
            "identify_responsibility_constraints",
            "review_control_structure",
            "select_context_variables",
            "trace_control_paths",
        }
    ),
)
SELF_CYCLES = frozenset(
    {
        "relate_risks_to_losses",
        "seed_scenarios",
        "render_ucas_and_constraints",
        "identify_belief_updates",
    }
)

# What recorded answers write beside the `creates` and `revises` of the spec.
#
# `classify_source_spans` edits `entities.derived_from` and nothing else: when an
# answer gives again an entity that an earlier answer made, the engine cites the
# held entity for the new answer (`reuse.recited`) instead of making it twice. The
# edit changes the provenance only and keeps the revision, so it is no revision of
# the table, and the action stays outside `revises`: a declared `revises` would
# change the digest of the spec for an edit that no reader sees. Every action whose
# consequence creates records can produce the same edit; this test lists only the
# ones the recorded cases show.
#
# `identify_belief_updates` edits `claims.derived_from` the same way: a belief
# asked again that restates the claim of its earlier answer (the unassessed claim
# of the belief) cites the held claim for the new answer.
OUTSIDE_SPEC = (
    ("classify_source_spans", "edits entities"),
    ("identify_belief_updates", "edits claims"),
)


@pytest.fixture(scope="module")
def audit() -> Audit:
    return build_audit()


@pytest.fixture(scope="module")
def entries() -> tuple[Entry, ...]:
    return graph.load_entries()


def labels(items: Sequence[Edge] | Sequence[Entry]) -> list[str]:
    return ["|".join(i.key) for i in items]


# The real registry.


def test_every_back_edge_is_listed(audit: Audit, entries: tuple[Entry, ...]) -> None:
    assert labels(graph.unlisted(audit.edges, entries)) == []


def test_no_entry_is_stale(audit: Audit, entries: tuple[Entry, ...]) -> None:
    assert labels(graph.stale_entries(audit.edges, entries)) == []


def test_entries_are_well_formed(entries: tuple[Entry, ...]) -> None:
    assert graph.entry_problems(entries) == ()


def test_cycle_flags_match_the_graph(audit: Audit, entries: tuple[Entry, ...]) -> None:
    assert labels(graph.cycle_mismatches(audit.edges, entries)) == []


def test_the_cycles_of_the_registry(audit: Audit) -> None:
    reach = graph.reachability(audit.edges)
    names = [n.name for n in audit.nodes]
    found = {frozenset(c) for c in graph.components(names, reach)}
    assert found == {*CYCLE_COMPONENTS, *(frozenset({n}) for n in SELF_CYCLES)}


def test_review_answer_reaches_the_revisions(audit: Audit) -> None:
    """The review answer is a read by name only, so the loop through the
    revisions exists only once the graph resolves it to the review action."""
    reach = graph.reachability(audit.edges)
    answers = {(e.writer, e.reader) for e in audit.edges if e.mechanism == "answer"}
    assert ("review_control_structure", "apply_structure_revisions") in answers
    assert "review_control_structure" in reach["apply_structure_revisions"]
    assert "apply_structure_revisions" in reach["review_control_structure"]


def test_answers_read_by_revision_resolve_to_their_action(audit: Audit) -> None:
    for reader in ("profile_controllers", "check_information_causes"):
        assert "classify_source_spans" in audit.reads[reader].answer_actions
    assert not any("answers" in r.records for r in audit.reads.values())


def test_probe_stale_pairs_are_static_edges(audit: Audit) -> None:
    assert graph.missing_pairs(audit.probe.matrix, audit.edges) == ()


def test_probe_back_pairs_are_listed(audit: Audit, entries: tuple[Entry, ...]) -> None:
    assert graph.unlisted_pairs(audit.probe.matrix, audit.nodes, entries) == ()


def test_graph_covers_the_registry(audit: Audit) -> None:
    indexes = [n.index for n in audit.nodes]
    assert indexes == list(range(len(indexes)))
    assert audit.unobserved == UNOBSERVED


def test_writes_outside_the_spec_are_the_known_findings(audit: Audit) -> None:
    assert audit.outside == OUTSIDE_SPEC


def test_no_action_reads_findings(audit: Audit) -> None:
    """The reasons that call a re-run of a check benign rest on this."""
    seen = {
        name
        for reads in audit.reads.values()
        for name in (*reads.records, *(c.name for c in reads.collections))
    }
    assert "findings" not in seen


def test_report_is_deterministic(audit: Audit, entries: tuple[Entry, ...]) -> None:
    text = render(audit, entries)
    assert text == render(audit, entries)
    assert "### 2.1 Back-edges" in text


# Graphs by hand.


def node(name: str, index: int, kind: str = "judgement", **more: object) -> Node:
    family = more.get("family")
    return Node(
        name=name,
        index=index,
        kind=kind,
        family=family if isinstance(family, str) else None,
        step="s",
        requires=tuple(more.get("requires", ())),  # type: ignore[arg-type]
    )


def reading(*collections: CollectionRead, records: tuple[str, ...] = ()) -> Reads:
    return Reads(records=frozenset(records), collections=tuple(collections), subjects=1)


def table(name: str, *fields: str, traced: bool = True) -> CollectionRead:
    return CollectionRead(
        name=name,
        fields=frozenset(fields or {ANY}),
        table=True,
        traced=traced,
    )


def creating(*tables: str) -> Writes:
    return Writes(creates=frozenset(tables))


def editing(*pairs: tuple[str, str]) -> Writes:
    return Writes(edits=frozenset(pairs))


def edges_of(
    nodes: Sequence[Node], reads: dict[str, Reads], writes: dict[str, Writes]
) -> tuple[Edge, ...]:
    empty_reads = {n.name: reads.get(n.name, Reads()) for n in nodes}
    empty_writes = {n.name: writes.get(n.name, Writes()) for n in nodes}
    return graph.build_edges(nodes, empty_reads, empty_writes)


def entry(
    edge: Edge, status: str = "benign", reason: str = "why", fix: str = ""
) -> Entry:
    return Entry(*edge.key, status=status, reason=reason, fix=fix)


def test_lint_reports_a_synthetic_back_edge() -> None:
    nodes = (node("early", 0), node("late", 1))
    edges = edges_of(nodes, {"early": reading(table("x"))}, {"late": creating("x")})
    (found,) = graph.unlisted(edges, ())
    assert (found.writer, found.reader, found.back) == ("late", "early", True)
    assert graph.unlisted(edges, (entry(found),)) == ()


def test_lint_reports_a_self_edge() -> None:
    nodes = (node("alone", 0),)
    edges = edges_of(nodes, {"alone": reading(table("x"))}, {"alone": creating("x")})
    (found,) = graph.unlisted(edges, ())
    assert found.writer == found.reader == "alone"


def test_lint_reports_an_edge_between_actions_of_one_index() -> None:
    nodes = (node("a", 3), node("b", 3))
    edges = edges_of(nodes, {"a": reading(table("x"))}, {"b": creating("x")})
    assert [e.back for e in edges] == [True]


@pytest.mark.parametrize(
    ("reader_index", "writer_index", "back"),
    [(2, 1, False), (1, 1, True), (0, 1, True)],
    ids=["reader after writer", "same index", "reader before writer"],
)
def test_order_comparison(reader_index: int, writer_index: int, back: bool) -> None:
    reader, writer = node("r", reader_index), node("w", writer_index)
    assert graph.is_back(reader, writer) is back
    edges = edges_of((reader, writer), {"r": reading(table("x"))}, {"w": creating("x")})
    assert [e.back for e in edges] == [back]
    assert bool(graph.back_edges(edges)) is back


def test_forward_edge_needs_no_entry() -> None:
    nodes = (node("first", 0), node("second", 1))
    edges = edges_of(nodes, {"second": reading(table("x"))}, {"first": creating("x")})
    assert len(edges) == 1
    assert graph.unlisted(edges, ()) == ()


def test_a_reader_no_case_enumerates_has_no_edge() -> None:
    nodes = (node("early", 0), node("late", 1))
    edges = edges_of(nodes, {"early": Reads()}, {"late": creating("x")})
    assert edges == ()


def test_key_of_an_edge_names_what_reaches_the_read() -> None:
    nodes = (node("early", 0), node("late", 1))
    reads = {"early": reading(table("x"))}
    made = edges_of(nodes, reads, {"late": creating("x")})
    edited = edges_of(nodes, reads, {"late": editing(("x", "name"))})
    assert made[0].key != edited[0].key
    assert graph.unlisted(edited, (entry(made[0]),)) == edited


# The digests the graph cannot read off a name.


def test_hand_built_digest_ignores_a_field_it_leaves_out() -> None:
    digest = CollectionRead(
        name="vulnerabilities",
        fields=frozenset({"system", "condition"}),
        table=True,
        custom=True,
    )
    reads = reading(digest)
    assert graph.resources(reads, editing(("vulnerabilities", "about"))) == ()
    found = graph.resources(reads, editing(("vulnerabilities", "system")))
    assert found == (("collection", "vulnerabilities", ("system",)),)


def test_a_digest_no_call_traced_shows_every_field() -> None:
    untraced = table("vulnerabilities", traced=False)
    found = graph.resources(reading(untraced), editing(("vulnerabilities", "about")))
    assert found == (("collection", "vulnerabilities", ("about",)),)


def test_provenance_is_no_part_of_a_collection_digest() -> None:
    reads = reading(table("x"))
    assert graph.resources(reads, editing(("x", "derived_from"))) == ()
    assert graph.resources(reads, editing(("x", "rev"))) == ()


def test_provenance_edit_reaches_a_record_read_by_revision() -> None:
    reads = reading(records=("x",))
    found = graph.resources(reads, editing(("x", "derived_from")))
    assert found == (("record-rev", "x", ("derived_from",)),)


def test_collection_that_is_no_table_is_blind_to_every_write() -> None:
    card = CollectionRead(name="risk_card", fields=frozenset({ANY}), table=False)
    nodes = (node("asks", 0), node("checks", 1, "deterministic"))
    reads = {"asks": reading(card), "checks": reading(card)}
    writes = {"asks": creating("risk_card"), "checks": Writes()}
    assert graph.name_blind(nodes, reads, writes) == (("asks", "risk_card"),)
    assert graph.resources(reads["asks"], writes["asks"]) == ()


def test_a_touch_of_the_name_reaches_a_question_but_is_not_blind() -> None:
    card = CollectionRead(name="notes", fields=frozenset({ANY}), table=False)
    nodes = (node("asks", 0), node("writes", 1))
    touch = Writes(touched_collections=frozenset({"notes"}))
    reads = {"asks": reading(card), "writes": Reads()}
    assert graph.name_blind(nodes, reads, {"asks": Writes(), "writes": touch}) == ()
    assert graph.resources(reads["asks"], touch) == (
        ("collection", "notes", ("touch",)),
    )
    assert graph.resources(reads["asks"], touch, digest=True) == ()


def test_run_reads_the_tables_of_the_items_whatever_the_name() -> None:
    items = CollectionRead(
        name="chain",
        fields=frozenset({ANY}),
        table=False,
        sources=frozenset({"claims", "answers"}),
    )
    reads = reading(items)
    assert graph.resources(reads, creating("claims")) == ()
    found = graph.resources(reads, creating("claims"), digest=True)
    assert found == (("collection", "chain", ("create",)),)
    assert graph.resources(reads, creating("answers"), digest=True) == ()


def test_run_is_due_again_on_a_new_or_retired_record_it_reads_by_revision() -> None:
    reads = reading(records=("ucas",))
    assert graph.resources(reads, creating("ucas")) == ()
    assert graph.resources(reads, creating("ucas"), digest=True) == (
        ("record-rev", "ucas", ("create",)),
    )
    gone = Writes(retired=frozenset({"ucas"}))
    assert graph.resources(reads, gone, digest=True) == (
        ("record-rev", "ucas", ("retire",)),
    )


# Claims.


def claims(*pairs: tuple[str, str]) -> Reads:
    return Reads(claims=frozenset(pairs), subjects=1)


def test_claim_write_reaches_a_read_of_its_pair() -> None:
    made = frozenset({("control_flows", "effect")})
    writes = Writes(claims=made, made_claims=made)
    found = graph.resources(claims(("control_flows", "effect")), writes)
    assert found == (("claim", "control_flows|effect", ("claim",)),)


def test_claim_write_of_another_pair_reaches_nothing() -> None:
    made = frozenset({("control_flows", "access")})
    writes = Writes(claims=made, made_claims=made)
    assert graph.resources(claims(("control_flows", "effect")), writes) == ()


def test_declared_claim_write_stands_for_any_pair() -> None:
    wild = frozenset({(ANY, ANY)})
    writes = Writes(claims=wild, made_claims=wild)
    found = graph.resources(claims(("beliefs", "implementation")), writes)
    assert [f[1] for f in found] == ["beliefs|implementation"]


def test_declared_claim_write_with_known_claims_stands_for_those_pairs() -> None:
    known = frozenset({(ANY, "access")})
    declared = graph.with_declared(Writes(), frozenset({"claims"}), frozenset(), known)
    assert declared.made_claims == known
    assert declared.claims == known
    assert graph.resources(claims(("variables", "domain")), declared) == ()
    found = graph.resources(claims(("information_flows", "access")), declared)
    assert [f[1] for f in found] == ["information_flows|access"]


def test_declared_claim_write_that_a_case_showed_keeps_what_was_shown() -> None:
    shown = frozenset({("beliefs", "implementation")})
    seen = Writes(claims=shown, made_claims=shown)
    known = frozenset({(ANY, "access")})
    declared = graph.with_declared(seen, frozenset({"claims"}), frozenset(), known)
    assert (declared.claims, declared.made_claims) == (shown, shown)


def test_claim_on_a_context_variable_leaves_the_claims_on_the_other_variables() -> None:
    written = frozenset({(CONTEXT_VARIABLES, "domain")})
    writes = Writes(claims=written, made_claims=written)
    assert graph.resources(claims(("variables", "domain")), writes) == ()
    found = graph.resources(claims((CONTEXT_VARIABLES, "domain")), writes)
    assert [f[1] for f in found] == [f"{CONTEXT_VARIABLES}|domain"]


def test_run_holds_the_pairs_so_only_a_new_claim_moves_it() -> None:
    reads = claims(("beliefs", "implementation"))
    edit = Writes(claims=frozenset({("beliefs", "implementation")}))
    assert graph.resources(reads, edit) != ()
    assert graph.resources(reads, edit, digest=True) == ()


# The writes.


def test_declared_revision_that_no_case_edited_stands_for_any_field() -> None:
    declared = graph.with_declared(Writes(), frozenset(), frozenset({"entities"}))
    assert declared.edits == frozenset({("entities", ANY)})
    reads = reading(table("entities", "name"))
    assert graph.resources(reads, declared) != ()


def test_declared_creation_is_marked_as_declared() -> None:
    seen = Writes(creates=frozenset({"x"}))
    declared = graph.with_declared(seen, frozenset({"x", "y"}), frozenset())
    assert declared.creates == frozenset({"x", "y"})
    assert declared.declared_creates == frozenset({"y"})


def test_write_outside_the_spec_is_reported() -> None:
    seen = Writes(
        creates=frozenset({"x", "answers", "z"}), edits=frozenset({("w", "name")})
    )
    found = graph.outside_declared(seen, frozenset({"x"}), frozenset())
    assert found == ("creates z", "edits w")


def test_edit_of_provenance_alone_is_marked() -> None:
    seen = Writes(edits=frozenset({("a", "derived_from"), ("b", "name"), ("b", "rev")}))
    assert graph.provenance_only(seen) == frozenset({"a"})


def test_requirement_chain_marks_an_ordered_edge() -> None:
    nodes = (
        node("a", 0),
        node("b", 1, requires=("a",)),
        node("c", 2, requires=("b",)),
    )
    edges = edges_of(nodes, {"c": reading(table("x"))}, {"a": creating("x")})
    assert [(e.writer, e.ordered) for e in edges] == [("a", True)]


def test_family_and_step_are_marked() -> None:
    nodes = (node("a", 0, family="f"), node("b", 1, family="f"))
    edges = edges_of(nodes, {"a": reading(table("x"))}, {"b": creating("x")})
    assert (edges[0].same_family, edges[0].same_step) == (True, True)


# The allowlist.


def test_stale_entry_is_reported() -> None:
    nodes = (node("early", 0), node("late", 1))
    edges = edges_of(nodes, {"early": reading(table("x"))}, {"late": creating("x")})
    gone = Entry("late", "early", "collection", "y", "create", "benign", "why", "")
    assert graph.stale_entries(edges, (entry(edges[0]), gone)) == (gone,)


def test_forward_edge_entry_is_stale() -> None:
    nodes = (node("first", 0), node("second", 1))
    edges = edges_of(nodes, {"second": reading(table("x"))}, {"first": creating("x")})
    assert graph.stale_entries(edges, (entry(edges[0]),)) != ()


def problems(**changes: str) -> tuple[str, ...]:
    base = {
        "writer": "w",
        "reader": "r",
        "mechanism": "collection",
        "resource": "x",
        "via": "create",
        "status": "benign",
        "reason": "because",
        "fix": "",
    }
    return graph.entry_problems((Entry(**{**base, **changes}),))


def test_a_sound_entry_has_no_problem() -> None:
    assert problems() == ()
    assert problems(status="hazard", fix="do this") == ()


@pytest.mark.parametrize("reason", ["", "   "])
def test_empty_reason_fails(reason: str) -> None:
    assert any("empty reason" in p for p in problems(reason=reason))


def test_hazard_without_a_fix_fails() -> None:
    assert any("names no fix" in p for p in problems(status="hazard"))


def test_benign_entry_with_a_fix_fails() -> None:
    assert any("names a fix" in p for p in problems(fix="do this"))


def test_unknown_status_and_mechanism_fail() -> None:
    assert any("unknown status" in p for p in problems(status="fine"))
    assert any("unknown mechanism" in p for p in problems(mechanism="magic"))


def test_repeated_entry_fails() -> None:
    row = Entry("w", "r", "collection", "x", "create", "benign", "why", "")
    assert graph.entry_problems((row, row)) == (
        "repeated entry w|r|collection|x|create",
    )


ROW = (
    '[[backedge]]\nwriter = "w"\nreader = "r"\nmechanism = "claim"\n'
    'resource = "a|b"\nvia = "claim"\nstatus = "benign"\nreason = "why"\n'
    'fix = ""\n'
)


def test_entries_load_from_a_file(tmp_path: Path) -> None:
    path = tmp_path / "allow.toml"
    path.write_text(ROW + "cycle = true\n")
    (loaded,) = graph.load_entries(path)
    assert loaded.key == ("w", "r", "claim", "a|b", "claim")
    assert loaded.cycle is True


def test_entry_without_a_cycle_flag_fails_to_load(tmp_path: Path) -> None:
    path = tmp_path / "allow.toml"
    path.write_text(ROW)
    with pytest.raises(ValueError, match="no cycle flag"):
        graph.load_entries(path)


# The probe.


def test_probe_pair_that_the_graph_lacks_is_reported() -> None:
    nodes = (node("early", 0), node("late", 1))
    edges = edges_of(nodes, {"early": reading(table("x"))}, {"late": creating("x")})
    matrix = {("late", "early"): 2, ("late", "other"): 1, ("early", "late"): 0}
    assert graph.missing_pairs(matrix, edges) == (("late", "other"),)
    assert graph.missing_pairs({("late", "early"): 2}, edges) == ()


def test_probe_pair_is_confirmed_by_an_edge() -> None:
    nodes = (node("early", 0), node("late", 1))
    edges = edges_of(nodes, {"early": reading(table("x"))}, {"late": creating("x")})
    assert graph.confirmed({("late", "early"): 1}, edges) == edges
    assert graph.confirmed({("late", "early"): 0}, edges) == ()


def test_probe_back_pair_without_an_entry_is_reported() -> None:
    nodes = (node("early", 0), node("late", 1))
    matrix = {("late", "early"): 1, ("early", "late"): 3}
    assert graph.unlisted_pairs(matrix, nodes, ()) == (("late", "early"),)
    row = Entry("late", "early", "collection", "x", "create", "benign", "why", "")
    assert graph.unlisted_pairs(matrix, nodes, (row,)) == ()


# Cycles.


def link(writer: str, reader: str, back: bool = False) -> Edge:
    return Edge(
        writer, reader, "collection", "x", ("create",), back, False, False, False
    )


def chain(*names: str) -> tuple[Edge, ...]:
    return tuple(link(a, b) for a, b in zip(names, names[1:], strict=False))


def test_reachability_follows_a_chain() -> None:
    reach = graph.reachability(chain("a", "b", "c", "d"))
    assert reach["a"] == {"b", "c", "d"}
    assert reach["b"] == {"c", "d"}
    assert "d" not in reach


def test_reachability_of_a_three_cycle_includes_the_start() -> None:
    reach = graph.reachability(chain("a", "b", "c", "a"))
    assert all(reach[n] == {"a", "b", "c"} for n in "abc")


def test_three_cycle_is_one_component() -> None:
    reach = graph.reachability(chain("a", "b", "c", "a"))
    assert graph.components(["a", "b", "c", "z"], reach) == (("a", "b", "c"),)


def test_two_cycles_are_two_components() -> None:
    edges = (*chain("a", "b", "a"), *chain("c", "d", "c"), link("b", "c"))
    reach = graph.reachability(edges)
    found = graph.components(["a", "b", "c", "d"], reach)
    assert found == (("a", "b"), ("c", "d"))


def test_self_cycle_is_a_component_of_one() -> None:
    reach = graph.reachability((link("a", "a", True),))
    assert graph.components(["a", "b"], reach) == (("a",),)
    assert graph.closes_cycle(link("a", "a", True), reach)


def test_acyclic_chain_has_no_component() -> None:
    reach = graph.reachability(chain("a", "b", "c"))
    assert graph.components(["a", "b", "c"], reach) == ()


def test_back_edge_that_reaches_no_way_back_closes_no_cycle() -> None:
    back = link("c", "a", True)
    edges = (*chain("a", "b", "c"), back)
    reach = graph.reachability(edges)
    assert graph.closes_cycle(back, reach)
    lone = link("c", "a", True)
    reach = graph.reachability((lone,))
    assert not graph.closes_cycle(lone, reach)


def test_back_edge_closes_a_cycle_through_other_actions() -> None:
    back = link("c", "a", True)
    reach = graph.reachability((back, link("a", "b"), link("b", "c")))
    assert graph.closes_cycle(back, reach)


def test_cycle_flag_that_differs_from_the_graph_is_reported() -> None:
    back = link("c", "a", True)
    closed = (back, link("a", "c"))
    right = Entry(*back.key, "benign", "why", "", cycle=True)
    wrong = Entry(*back.key, "benign", "why", "", cycle=False)
    assert graph.cycle_mismatches(closed, (right,)) == ()
    assert graph.cycle_mismatches(closed, (wrong,)) == (wrong,)
    assert graph.cycle_mismatches((back,), (right,)) == (right,)


def test_answer_read_makes_an_edge_from_the_owning_action() -> None:
    nodes = (node("asks", 0), node("reads", 1))
    reads = {"reads": Reads(subjects=1, answer_actions=frozenset({"asks"}))}
    writes = {"asks": creating("answers", "x")}
    (found,) = edges_of(nodes, reads, writes)
    assert (found.writer, found.reader, found.mechanism) == ("asks", "reads", "answer")
    assert not found.back


def test_answer_read_of_an_action_that_wrote_no_answer_makes_no_edge() -> None:
    nodes = (node("asks", 0), node("reads", 1))
    reads = {"reads": Reads(subjects=1, answer_actions=frozenset({"asks"}))}
    assert edges_of(nodes, reads, {"asks": creating("x")}) == ()


def test_answer_read_closes_a_loop_a_name_alone_hides() -> None:
    nodes = (node("review", 0), node("apply", 1, "deterministic"))
    reads = {
        "review": reading(table("records")),
        "apply": Reads(subjects=1, answer_actions=frozenset({"review"})),
    }
    writes = {"review": creating("answers"), "apply": editing(("records", "name"))}
    edges = edges_of(nodes, reads, writes)
    reach = graph.reachability(edges)
    (back,) = graph.back_edges(edges)
    assert (back.writer, back.reader) == ("apply", "review")
    assert graph.closes_cycle(back, reach)


def test_edge_to_its_own_writer_closes_a_cycle_whatever_the_reach() -> None:
    assert graph.closes_cycle(link("a", "a", True), {})


# The claims no recorded case shows an action making.


def attack(locus: str) -> AttackAssumption:
    return AttackAssumption(
        actor="A-1",
        verbs=("read",),
        locus=locus,
        spans=("S-1",),
        hypothetical=False,
        rationale=None,
        explanation="An outsider reads the flow.",
    )


@pytest.mark.parametrize("locus", ["IF-1", "E-1", "CA-1"])
def test_the_access_claim_the_attack_questions_make_has_the_attribute_of_the_table(
    locus: str,
) -> None:
    claim = _access_claim("Q-1", attack(locus), ())
    expected = {(ANY, claim.attribute)}
    assert claim.subject == locus
    for name in (
        "consider_attacked_information",
        "explain_control_path",
        "explain_process_behaviour",
    ):
        assert UNSEEN_CLAIMS[name] == expected


def test_the_claim_the_context_selection_makes_is_the_domain_of_a_new_variable() -> (
    None
):
    claim = domain_claim("Q-2", "X-9", ("a", "b"), (), ())
    assert UNSEEN_CLAIMS["select_context_variables"] == {
        (CONTEXT_VARIABLES, claim.attribute)
    }


def test_each_action_with_known_claims_declares_claims_and_no_case_shows_them(
    audit: Audit,
) -> None:
    for name in UNSEEN_CLAIMS:
        assert "claims" in observe.declared_tables(by_name(name).creates)
        assert audit.observed[name].made_claims == frozenset()


def test_a_claim_on_a_context_variable_is_told_from_one_on_another_variable() -> None:
    index = {"X-1": "variables", "X-9": "variables"}
    reading_of = Subject(
        key="q",
        subjects=(),
        deps=QuestionDeps(claims=frozenset({"X-1|domain", "X-9|domain"})),
    )
    reads = observe.reads_of(index, {}, (reading_of,), [], frozenset({"X-9"}))
    assert reads.claims == {("variables", "domain"), (CONTEXT_VARIABLES, "domain")}
    plain = observe.reads_of(index, {}, (reading_of,), [])
    assert plain.claims == {("variables", "domain")}


def test_a_domain_claim_made_by_an_answer_stands_on_its_context_variable() -> None:
    claim = domain_claim("Q-2", "X-9", ("a", "b"), (), ())
    index = {"X-9": "variables"}
    held = observe.record_writes(index, "claims", claim, frozenset({"X-9"}))
    assert held.made_claims == {(CONTEXT_VARIABLES, "domain")}
    other = observe.record_writes(index, "claims", claim)
    assert other.made_claims == {("variables", "domain")}
