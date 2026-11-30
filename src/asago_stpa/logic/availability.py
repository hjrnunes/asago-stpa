"""Which records stay usable, and which open conflicts block a question.

A record is unavailable when something it rests on no longer holds. The
direct causes are a claim that a resolution replaced or that sits in an open
conflict, an answer its question no longer stands behind, and a record whose
provenance names a revision that has moved on. Unavailability then spreads
along dependency edges, from each target to everything that names it, until
no new record joins. One breadth-first walk over the reversed edges computes
that least fixed point, bounded by the node count.
"""

from collections.abc import Callable, Iterable, Mapping

from asago_stpa.logic.claim_state import open_conflicts, standings
from asago_stpa.logic.graph import adjacency, node_count, reach
from asago_stpa.model.base import (
    ProvenanceRef,
    QuestionDeps,
    Record,
    deps_digest,
    references,
)
from asago_stpa.model.inputs import AnalysisInput
from asago_stpa.model.ledger import TERMINAL, Answer, Question, QuestionKey
from asago_stpa.model.snapshot import Snapshot, all_records, find

# One (item, depends-on) pair per dependency.
Edge = tuple[str, str]
Edges = tuple[Edge, ...]
RefCheck = Callable[[Snapshot, ProvenanceRef], bool]


def _by_id[T: Record](table: Iterable[T], item_id: str) -> T | None:
    """The record of `table` with `item_id`, or None."""
    return next((item for item in table if item.id == item_id), None)


# Provenance references.


def _question_of(snap: Snapshot, answer: Answer) -> Question | None:
    """The ledger entry `answer` answers, or None."""
    return next((row for row in snap.questions if row.key == answer.question), None)


def answer_ref_satisfied(snap: Snapshot, ref: ProvenanceRef) -> bool:
    """Whether the answer is its question's current one, on current dependencies.

    A superseded answer is no longer the entry's `answer`, so it stays
    unsatisfied whatever the question's later status or dependencies.
    """
    answer = _by_id(snap.answers, ref.ref)
    if answer is None:
        return False
    question = _question_of(snap, answer)
    return (
        question is not None
        and question.answer == answer.id
        and question.status in TERMINAL
        and deps_digest(answer.premises) == deps_digest(question.deps)
    )


def record_ref_satisfied(snap: Snapshot, ref: ProvenanceRef) -> bool:
    """Whether the record exists at the revision the reference names."""
    record = find(snap, ref.ref)
    return record is not None and record.rev == ref.rev


def claim_ref_satisfied(snap: Snapshot, ref: ProvenanceRef) -> bool:
    """Whether the claim is active at the revision the reference names."""
    claim = _by_id(snap.claims, ref.ref)
    return (
        claim is not None
        and claim.rev == ref.rev
        and dict(standings(snap))[claim.id] == "active"
    )


def deps_current(snap: Snapshot, deps: QuestionDeps) -> bool:
    """Whether every record `deps` read still has the revision it read."""
    return all(
        record_ref_satisfied(snap, ProvenanceRef(kind="record", ref=item, rev=rev))
        for item, rev in deps.records
    )


def deterministic_ref_satisfied(snap: Snapshot, ref: ProvenanceRef) -> bool:
    """Whether the run exists and the records it read have not moved."""
    run = _by_id(snap.deterministic_runs, ref.ref)
    return run is not None and deps_current(snap, run.deps)


def run_digest_matches(
    snap: Snapshot, ref: ProvenanceRef, current_deps: Mapping[str, QuestionDeps]
) -> bool:
    """Whether the run's input digest is the digest of its subject's current deps."""
    run = _by_id(snap.deterministic_runs, ref.ref)
    return (
        run is not None
        and run.subject in current_deps
        and run.input_digest == deps_digest(current_deps[run.subject])
    )


def resolution_ref_satisfied(snap: Snapshot, ref: ProvenanceRef) -> bool:
    """Whether the resolution exists."""
    return _by_id(snap.claim_resolutions, ref.ref) is not None


def tool_ids(spec: AnalysisInput) -> frozenset[str]:
    """The ids `TL-1` onwards, one per tool of the input catalog."""
    count = 0 if spec.tools is None else len(spec.tools.tools)
    return frozenset(f"TL-{number}" for number in range(1, count + 1))


def input_ids(snap: Snapshot) -> frozenset[str]:
    """The ids of the documents, risks and tools the input holds."""
    spec = snap.input
    documents = (spec.use_case, *spec.supporting_sources)
    return (
        frozenset(document.id for document in documents)
        | frozenset(risk.risk_id for risk in spec.risks)
        | tool_ids(spec)
    )


def input_ref_satisfied(snap: Snapshot, ref: ProvenanceRef) -> bool:
    """Whether the document, risk or tool the reference names is in the input."""
    return ref.ref in input_ids(snap)


# One entry per reference kind.
REF_CHECKS: tuple[tuple[str, RefCheck], ...] = (
    ("answer", answer_ref_satisfied),
    ("claim", claim_ref_satisfied),
    ("deterministic", deterministic_ref_satisfied),
    ("input", input_ref_satisfied),
    ("record", record_ref_satisfied),
    ("resolution", resolution_ref_satisfied),
)


def ref_satisfied(
    snap: Snapshot,
    ref: ProvenanceRef,
    current_deps: Mapping[str, QuestionDeps] | None = None,
) -> bool:
    """Whether what `ref` names still holds in `snap`.

    `current_deps` maps a subject to the dependencies a caller computes for it
    now. When it is given, a deterministic reference holds when the run's input
    digest equals the digest of its subject's entry. Every other check ignores it.
    """
    if current_deps is not None and ref.kind == "deterministic":
        return run_digest_matches(snap, ref, current_deps)
    return dict(REF_CHECKS)[ref.kind](snap, ref)


# Edges.


def reference_edges(snap: Snapshot) -> Edges:
    """Each record to every id it names through a reference field."""
    return tuple(
        (record.id, target)
        for record in all_records(snap)
        for _, target in references(record)
    )


def observability_edges(snap: Snapshot) -> Edges:
    """Each requirement to every observability assessment that names it."""
    return tuple((o.requirement, o.id) for o in snap.observability)


def claim_edges(snap: Snapshot) -> Edges:
    """Each element of the snapshot to every active claim about it."""
    standing = dict(standings(snap))
    held = {record.id for record in all_records(snap)}
    return tuple(
        (claim.subject, claim.id)
        for claim in snap.claims
        if standing[claim.id] == "active" and claim.subject in held
    )


def conflict_edges(snap: Snapshot) -> Edges:
    """Each claim to the open conflict that holds it."""
    return tuple(
        (claim_id, conflict.id)
        for conflict in open_conflicts(snap)
        for claim_id, _ in conflict.claims
    )


def trace_edges(snap: Snapshot) -> Edges:
    """Every (item, depends-on) pair that the structure of the snapshot gives."""
    return (
        *reference_edges(snap),
        *observability_edges(snap),
        *claim_edges(snap),
        *conflict_edges(snap),
    )


def provenance_edges(snap: Snapshot) -> Edges:
    """Each record to every target its provenance cites."""
    return tuple(
        (record.id, ref.ref)
        for record in all_records(snap)
        for ref in record.derived_from
    )


def dependency_edges(snap: Snapshot) -> Edges:
    """The trace edges and the provenance edges."""
    return (*trace_edges(snap), *provenance_edges(snap))


# Unavailability.


def lost_claims(snap: Snapshot) -> frozenset[str]:
    """The claims a resolution replaced and the claims in an open conflict."""
    replaced = {
        claim_id for claim_id, standing in standings(snap) if standing != "active"
    }
    held = {
        claim_id for conflict in open_conflicts(snap) for claim_id, _ in conflict.claims
    }
    return frozenset(replaced | held)


def lost_answers(snap: Snapshot) -> frozenset[str]:
    """The answers whose own reference no longer holds."""
    return frozenset(
        answer.id
        for answer in snap.answers
        if not ref_satisfied(
            snap, ProvenanceRef(kind="answer", ref=answer.id, rev=answer.rev)
        )
    )


def stale_records(snap: Snapshot) -> frozenset[str]:
    """The records with a provenance reference that no longer holds."""
    return frozenset(
        record.id
        for record in all_records(snap)
        if not all(ref_satisfied(snap, ref) for ref in record.derived_from)
    )


def directly_unavailable(snap: Snapshot) -> frozenset[str]:
    """The ids that are unavailable before any propagation."""
    return lost_claims(snap) | lost_answers(snap) | stale_records(snap)


def propagate(seed: frozenset[str], edges: Iterable[Edge]) -> frozenset[str]:
    """`seed` and every item that depends on it, directly or through others.

    Each edge runs from an item to what it depends on, so the walk follows the
    reversed edges. The bound is the node count, so a chain as long as the
    graph still completes.
    """
    pairs = tuple(edges)
    return reach(seed, adjacency(pairs, reverse=True), node_count(pairs, seed))


def unavailable_ids(snap: Snapshot) -> frozenset[str]:
    """Every id that is unavailable, as the least fixed point of the causes."""
    return propagate(directly_unavailable(snap), dependency_edges(snap))


# Blocking conflicts.


def reached_conflicts(snap: Snapshot, nodes: frozenset[str]) -> tuple[str, ...]:
    """The ids of the open conflicts among `nodes`, sorted."""
    return tuple(sorted(c.id for c in open_conflicts(snap) if c.id in nodes))


def question_nodes(snap: Snapshot, deps: QuestionDeps) -> frozenset[str]:
    """The graph nodes a question's dependencies stand for.

    A claim pair `<subject>|<attribute>` stands for its active claims and a
    record pair for the record. Collections and sources name no node.
    """
    active = {claim_id for claim_id, state in standings(snap) if state == "active"}
    claims = {
        claim.id
        for claim in snap.claims
        if claim.id in active and f"{claim.subject}|{claim.attribute}" in deps.claims
    }
    return frozenset(claims | {item for item, _ in deps.records})


def blocking_conflicts(
    snap: Snapshot, key: QuestionKey, edges: Edges | None = None
) -> tuple[str, ...]:
    """The open conflicts that the question's dependencies reach, sorted.

    A question the ledger does not hold has no dependencies to read, so
    nothing blocks it. `edges` are the dependency edges of `snap`: a caller that
    asks about many questions builds them once and passes them in, and without
    them the call builds them itself.
    """
    asked = next((row for row in snap.questions if row.key == key), None)
    if asked is None:
        return ()
    held = dependency_edges(snap) if edges is None else edges
    start = question_nodes(snap, asked.deps)
    reached = reach(start, adjacency(held), node_count(held, start))
    return reached_conflicts(snap, reached)


class ConflictReach:
    """What reaches each open conflict, built once for many questions.

    `blocking_conflicts` walks forward from one question. This reads the same
    graph backwards from each open conflict, once, so asking about a question
    costs its own dependencies and not a walk of the graph.
    """

    def __init__(self, snap: Snapshot, edges: Edges | None = None) -> None:
        held = dependency_edges(snap) if edges is None else edges
        backward = adjacency(held, reverse=True)
        self._ancestors = tuple(
            (
                conflict.id,
                reach((conflict.id,), backward, node_count(held, (conflict.id,))),
            )
            for conflict in open_conflicts(snap)
        )
        active = {claim_id for claim_id, state in standings(snap) if state == "active"}
        pairs: dict[str, set[str]] = {}
        for claim in snap.claims:
            if claim.id in active:
                pairs.setdefault(f"{claim.subject}|{claim.attribute}", set()).add(
                    claim.id
                )
        self._claims_of_pair = pairs

    def nodes(self, deps: QuestionDeps) -> frozenset[str]:
        """The graph nodes `deps` stands for, as `question_nodes` reads them."""
        claims = {
            claim_id
            for pair in deps.claims
            for claim_id in self._claims_of_pair.get(pair, ())
        }
        return frozenset(claims | {item for item, _ in deps.records})

    def blocking(self, deps: QuestionDeps) -> tuple[str, ...]:
        """The open conflicts that `deps` reaches, sorted."""
        start = self.nodes(deps)
        return tuple(
            sorted(
                conflict_id
                for conflict_id, ancestors in self._ancestors
                if not start.isdisjoint(ancestors)
            )
        )
