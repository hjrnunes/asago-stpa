"""Tests for the bounded graph walks."""

from itertools import pairwise

import pytest

from asago_stpa.invariants import InvariantError
from asago_stpa.logic.graph import (
    adjacency,
    connected_components,
    node_count,
    reach,
)

CHAIN = {"a": ("b",), "b": ("c",), "c": ()}
DIAMOND = {"a": ("b", "c"), "b": ("d",), "c": ("d",), "d": ()}


def test_reach_within_bound():
    assert reach({"a"}, CHAIN, bound=3) == {"a", "b", "c"}


def test_reach_reports_a_hit_bound():
    with pytest.raises(InvariantError, match="after 2 steps"):
        reach({"a"}, CHAIN, bound=2)


def test_reach_names_the_loop_and_the_bound_in_its_error():
    with pytest.raises(InvariantError) as caught:
        reach({"a"}, CHAIN, bound=1)
    assert str(caught.value) == "reach: nodes still queued after 1 steps"


def test_reach_visits_each_node_of_a_cycle_once():
    assert reach({"a"}, {"a": ("b",), "b": ("a",)}, bound=2) == {"a", "b"}


def test_reach_pops_a_shared_neighbour_once():
    # Four nodes need exactly four pops: a second queue entry for `d` would
    # need a fifth.
    assert reach({"a"}, DIAMOND, bound=4) == {"a", "b", "c", "d"}
    with pytest.raises(InvariantError, match="after 3 steps"):
        reach({"a"}, DIAMOND, bound=3)


def test_reach_ignores_a_repeated_neighbour():
    assert reach({"a"}, {"a": ("b", "b", "b")}, bound=2) == {"a", "b"}


def test_reach_ends_before_a_roomy_bound():
    assert reach({"a"}, CHAIN, bound=50) == {"a", "b", "c"}


def test_reach_includes_the_start_nodes():
    assert reach({"c"}, CHAIN, bound=3) == {"c"}


def test_reach_walks_from_several_start_nodes():
    adj = {"a": ("b",), "x": ("y",)}
    assert reach({"a", "x"}, adj, bound=4) == {"a", "b", "x", "y"}


def test_reach_counts_every_start_node_against_the_bound():
    with pytest.raises(InvariantError, match="after 1 steps"):
        reach({"a", "x"}, {}, bound=1)


def test_reach_follows_edges_one_way():
    assert reach({"c"}, {"a": ("b",), "b": ("c",)}, bound=3) == {"c"}


def test_reach_treats_a_node_without_an_entry_as_a_dead_end():
    assert reach({"a"}, {"a": ("z",)}, bound=2) == {"a", "z"}


def test_reach_from_nothing_is_empty():
    assert reach(set(), CHAIN, bound=0) == frozenset()
    assert reach([], CHAIN, bound=3) == frozenset()


def test_reach_with_no_steps_reports_a_queued_start():
    with pytest.raises(InvariantError, match="after 0 steps"):
        reach({"a"}, CHAIN, bound=0)


def test_reach_accepts_a_generator_of_start_nodes():
    assert reach((n for n in "ab"), CHAIN, bound=3) == {"a", "b", "c"}


def test_reach_returns_a_frozenset():
    assert isinstance(reach({"a"}, CHAIN, bound=3), frozenset)


def test_reach_walks_a_long_chain():
    nodes = [f"n{i}" for i in range(40)]
    adj = {a: (b,) for a, b in pairwise(nodes)}
    assert reach({"n0"}, adj, bound=40) == set(nodes)
    with pytest.raises(InvariantError, match="after 39 steps"):
        reach({"n0"}, adj, bound=39)


def test_adjacency_and_node_count():
    assert adjacency((("a", "b"), ("a", "c")), reverse=True) == {
        "b": ("a",),
        "c": ("a",),
    }
    assert node_count((("a", "b"), ("b", "c")), extra=("d",)) == 4


def test_adjacency_lists_each_neighbour_sorted():
    edges = (("a", "c"), ("a", "b"), ("b", "a"))
    assert adjacency(edges) == {"a": ("b", "c"), "b": ("a",)}


def test_adjacency_keeps_a_repeated_edge_once():
    assert adjacency((("a", "b"), ("a", "b"))) == {"a": ("b",)}


def test_adjacency_of_nothing_is_empty():
    assert adjacency(()) == {}
    assert adjacency((), reverse=True) == {}


def test_adjacency_does_not_reverse_by_default():
    assert adjacency((("a", "b"),)) == {"a": ("b",)}
    assert adjacency((("a", "b"),), reverse=False) == {"a": ("b",)}


def test_adjacency_reads_a_generator_once():
    edges = (pair for pair in (("a", "b"), ("b", "c")))
    assert adjacency(edges, reverse=True) == {"b": ("a",), "c": ("b",)}


def test_adjacency_orders_nodes_by_name():
    adj = adjacency((("b", "x"), ("a", "x"), ("c", "x")))
    assert list(adj) == ["a", "b", "c"]


def test_node_count_counts_each_node_once():
    assert node_count((("a", "b"), ("b", "a"), ("a", "b"))) == 2


def test_node_count_counts_extra_nodes_the_edges_lack():
    assert node_count((), extra=("p", "q")) == 2
    assert node_count((("a", "b"),), extra=("a", "z")) == 3


def test_node_count_of_nothing_is_zero():
    assert node_count(()) == 0


def test_node_count_reads_a_generator_once():
    edges = (pair for pair in (("a", "b"), ("b", "c")))
    assert node_count(edges, extra=(n for n in "cd")) == 4


def test_a_walk_bound_from_node_count_never_trips():
    edges = (("a", "b"), ("b", "c"), ("c", "a"), ("c", "d"))
    adj = adjacency(edges)
    assert reach({"a"}, adj, bound=node_count(edges)) == {"a", "b", "c", "d"}


def test_invariant_error_is_a_runtime_error():
    assert issubclass(InvariantError, RuntimeError)


def test_connected_components_of_a_chain_is_one_component():
    nodes = [f"n{i}" for i in range(1, 31)]
    assert connected_components(nodes, pairwise(nodes)) == (frozenset(nodes),)


def test_connected_components_drops_single_nodes():
    assert connected_components(["a", "b", "c"], [("a", "b")]) == (
        frozenset({"a", "b"}),
    )
    assert connected_components(["a", "b"], []) == ()


def test_connected_components_ignores_edge_direction():
    assert connected_components(["a", "b", "c"], [("c", "b"), ("b", "a")]) == (
        frozenset("abc"),
    )


def test_connected_components_splits_disjoint_groups_in_name_order():
    nodes = ["y", "a", "x", "b", "q"]
    edges = [("y", "x"), ("b", "a")]
    assert connected_components(nodes, edges) == (
        frozenset({"a", "b"}),
        frozenset({"x", "y"}),
    )


def test_connected_components_joins_a_cycle_and_a_tail():
    edges = [("a", "b"), ("b", "c"), ("c", "a"), ("c", "d")]
    assert connected_components("abcd", edges) == (frozenset("abcd"),)


def test_connected_components_reads_a_generator_of_edges():
    edges = (pair for pair in (("a", "b"), ("c", "d")))
    assert connected_components("abcd", edges) == (
        frozenset("ab"),
        frozenset("cd"),
    )


def test_connected_components_of_nothing_is_empty():
    assert connected_components([], []) == ()


def test_connected_components_orders_groups_by_their_smallest_node():
    edges = [("m", "z"), ("a", "n")]
    assert connected_components(["z", "m", "n", "a"], edges) == (
        frozenset({"a", "n"}),
        frozenset({"m", "z"}),
    )


def test_connected_components_reports_an_edge_to_an_unlisted_node():
    # The walk bound is the node count, so a stray node makes it trip.
    with pytest.raises(InvariantError, match="after 1 steps"):
        connected_components(["a"], [("a", "b")])
    with pytest.raises(InvariantError, match="after 2 steps"):
        connected_components(["a", "b"], [("a", "b"), ("b", "c"), ("c", "d")])


def test_connected_components_walks_each_group_from_its_first_node_only():
    # Every node is placed once: ten nodes in one group cost one walk each of
    # at most ten pops, and the walk from the first node reaches all of them.
    nodes = [f"n{i:02d}" for i in range(10)]
    star = [(nodes[0], other) for other in nodes[1:]]
    assert connected_components(nodes, star) == (frozenset(nodes),)
