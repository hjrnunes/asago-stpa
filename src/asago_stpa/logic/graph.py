"""Bounded walks over small directed graphs given as edge lists.

Every walk runs in a `for` loop with an explicit bound. A correct run finishes
inside the bound, so reaching it raises `InvariantError`.
"""

from collections import deque
from collections.abc import Iterable, Mapping, Sequence

from asago_stpa.invariants import InvariantError


def adjacency(
    edges: Iterable[tuple[str, str]], reverse: bool = False
) -> dict[str, tuple[str, ...]]:
    """Each node's sorted neighbours. `reverse` flips every edge first.

    A node with no outgoing edge has no entry.
    """
    neighbours: dict[str, set[str]] = {}
    for source, target in edges:
        start, end = (target, source) if reverse else (source, target)
        neighbours.setdefault(start, set()).add(end)
    return {node: tuple(sorted(found)) for node, found in sorted(neighbours.items())}


def node_count(edges: Iterable[tuple[str, str]], extra: Iterable[str] = ()) -> int:
    """The number of distinct nodes in `edges` and `extra`."""
    nodes = set(extra)
    for source, target in edges:
        nodes.update((source, target))
    return len(nodes)


def _enqueue_new(neighbours: Iterable[str], seen: set[str], queue: deque[str]) -> None:
    """Queue each neighbour that no earlier step has seen."""
    for node in neighbours:
        if node not in seen:
            seen.add(node)
            queue.append(node)


def reach(
    start: Iterable[str], adj: Mapping[str, Sequence[str]], bound: int
) -> frozenset[str]:
    """Every node reachable from `start`, `start` included.

    The walk is breadth first and queues a node only when it first sees it, so
    a correct walk pops each node once. It pops at most `bound` nodes. Callers
    pass the node count of the graph they walk, so a node still queued after
    that many steps means the graph holds nodes the caller did not count.
    """
    seen = set(start)
    queue = deque(seen)
    for _ in range(bound):
        if queue:
            _enqueue_new(adj.get(queue.popleft(), ()), seen, queue)
    if queue:
        raise InvariantError(f"reach: nodes still queued after {bound} steps")
    return frozenset(seen)


def connected_components(
    nodes: Sequence[str], edges: Iterable[tuple[str, str]]
) -> tuple[frozenset[str], ...]:
    """The groups of two or more nodes that `edges` join, ignoring direction.

    Each node is walked at most once, and no walk pops more than `len(nodes)`
    nodes. Groups come in the order of their smallest node.
    """
    pairs = tuple(edges)
    both = adjacency((*pairs, *((target, source) for source, target in pairs)))
    placed: set[str] = set()
    found: list[frozenset[str]] = []
    for node in sorted(nodes):
        if node in placed:
            continue
        group = reach({node}, both, bound=len(nodes))
        placed |= group
        if len(group) >= 2:
            found.append(group)
    return tuple(found)
