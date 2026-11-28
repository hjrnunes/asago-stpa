"""The dependency graph of the method, as pure functions over data.

A question reads records by revision, collections by name and digest, and claims
by `<subject>|<attribute>` pair. An action writes records, edits fields of
records and touches names the engine compares (see `core.change_of`). The
functions here turn what the observers (`observe.py`, `probe.py`) found into
edges from the action that writes to the action whose questions that write can
stale, and into the lint that lists every edge that runs back to an action at or
before its writer.

Nothing in this module imports the package under test, so a test builds the data
by hand and shows that each lint reports a broken graph.

Run `uv run --frozen python tests/depgraph/graph.py` to print the audit report.
"""

import sys
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

# The field of an edit, or the attribute of a claim, that stands for any value.
ANY = "*"
# `via` of an edge caused by what a delta says it changes, beside its records.
TOUCH = "touch"
# `via` of an edge caused by a new record.
CREATE = "create"
# `via` of an edge caused by records that become history.
RETIRE = "retire"
# The tables of the records that the engine keeps of each answer and run.
BOOKKEEPING = frozenset({"answers", "deterministic_runs"})
# The table of an id that no record holds: a risk, a tool or a document.
INPUT = "input"
# The subject table of the claims on a variable that an answer of
# `select_context_variables` made. The variables table also holds the variables of
# the steps before, and no question that reads the claims on those reads the
# claims on a context variable, so the two are kept apart.
CONTEXT_VARIABLES = "context_variables"
# The claims that an action writes and no recorded case shows, as (subject table,
# attribute), as an observation names a pair. An access claim names the locus of
# an attack, which is any element the analysis holds, so its subject table is
# `ANY`. A claim of `select_context_variables` is the domain of a variable it
# creates. An action that a case shows writing a claim needs no entry, and an
# action that writes claims and has no entry stands for any claim.
UNSEEN_CLAIMS: Mapping[str, frozenset[tuple[str, str]]] = {
    "consider_attacked_information": frozenset({(ANY, "access")}),
    "explain_control_path": frozenset({(ANY, "access")}),
    "explain_process_behaviour": frozenset({(ANY, "access")}),
    "select_context_variables": frozenset({(CONTEXT_VARIABLES, "domain")}),
}

# What a record says about where it came from, which no question reads as
# content.
PROVENANCE = frozenset({"rev", "derived_from"})

RECORD_REV = "record-rev"
COLLECTION = "collection"
CLAIM = "claim"
ANSWER = "answer"
MECHANISMS = (RECORD_REV, COLLECTION, CLAIM, ANSWER)

BENIGN = "benign"
HAZARD = "hazard"
STATUSES = (BENIGN, HAZARD)

ALLOWLIST = (
    Path(__file__).resolve().parents[1] / "conformance" / ("dependency_backedges.toml")
)


@dataclass(frozen=True)
class Node:
    """One action: its place in the method order and its grouping."""

    name: str
    index: int
    kind: str
    family: str | None
    step: str
    requires: tuple[str, ...] = ()


@dataclass(frozen=True)
class CollectionRead:
    """A collection a question reads.

    `fields` are the fields of its items that the digest shows, `sources` the
    tables of those items and `attributes` the attributes of the claims among
    them, when the name is no table. `table` says the name is a snapshot table, so
    a write to that table can touch it by name. `custom` says the action builds
    the digest by hand.
    """

    name: str
    fields: frozenset[str]
    table: bool
    sources: frozenset[str] = frozenset()
    custom: bool = False
    traced: bool = True
    attributes: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Reads:
    """What the questions of one action read, over the cases that enumerate it.

    `subjects` counts the questions enumerated. No subject means no observation.
    `answer_actions` holds the actions whose answers or runs the questions read,
    by revision or inside a collection.
    """

    records: frozenset[str] = frozenset()
    collections: tuple[CollectionRead, ...] = ()
    claims: frozenset[tuple[str, str]] = frozenset()
    subjects: int = 0
    answer_actions: frozenset[str] = frozenset()

    @property
    def observed(self) -> bool:
        return self.subjects > 0


@dataclass(frozen=True)
class Writes:
    """What one action writes.

    `creates` holds tables with new records. `edits` holds (table, field) pairs;
    the field is `ANY` for a table the spec declares and no case showed.
    `claims` holds the (subject table, attribute) of each claim the action
    creates or edits beyond its provenance, `made_claims` those it creates.
    `touched_records` and
    `touched_collections` hold what `delta.change` names beside the records, and
    `retired` the tables of the records it makes history.
    `declared_creates` holds the tables in `creates` that only the spec names.
    """

    creates: frozenset[str] = frozenset()
    declared_creates: frozenset[str] = frozenset()
    edits: frozenset[tuple[str, str]] = frozenset()
    claims: frozenset[tuple[str, str]] = frozenset()
    made_claims: frozenset[tuple[str, str]] = frozenset()
    touched_records: frozenset[str] = frozenset()
    touched_collections: frozenset[str] = frozenset()
    retired: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Edge:
    """The writes of `writer` can stale a question of `reader`.

    `resource` is the table, or the `<subject table>|<attribute>` of a claim.
    `via` lists what in the write reaches the read: `create`, `retire`, `touch` or
    the edited fields. `ordered` says the reader requires the writer, so the
    writer is complete before the reader asks its first question.
    """

    writer: str
    reader: str
    mechanism: str
    resource: str
    via: tuple[str, ...]
    back: bool
    same_family: bool
    same_step: bool
    ordered: bool

    @property
    def key(self) -> tuple[str, str, str, str, str]:
        via = "+".join(self.via)
        return (self.writer, self.reader, self.mechanism, self.resource, via)


@dataclass(frozen=True)
class Entry:
    """One line of the allowlist: a back-edge, and why it stands."""

    writer: str
    reader: str
    mechanism: str
    resource: str
    via: str
    status: str
    reason: str
    fix: str
    cycle: bool = False

    @property
    def key(self) -> tuple[str, str, str, str, str]:
        return (self.writer, self.reader, self.mechanism, self.resource, self.via)


# Merging what several cases observed.


def merged_reads(parts: Iterable[Reads]) -> Reads:
    """The reads of every part together: the union of what each read."""
    held = tuple(parts)
    named: dict[str, list[CollectionRead]] = {}
    for part in held:
        for read in part.collections:
            named.setdefault(read.name, []).append(read)
    return Reads(
        records=frozenset().union(*(p.records for p in held)),
        collections=tuple(merged_collection(named[n]) for n in sorted(named)),
        claims=frozenset().union(*(p.claims for p in held)),
        subjects=sum(p.subjects for p in held),
        answer_actions=frozenset().union(*(p.answer_actions for p in held)),
    )


def merged_collection(reads: Sequence[CollectionRead]) -> CollectionRead:
    """One read of the collection the reads name, with all their fields."""
    return CollectionRead(
        name=reads[0].name,
        fields=frozenset().union(*(r.fields for r in reads)),
        table=any(r.table for r in reads),
        sources=frozenset().union(*(r.sources for r in reads)),
        custom=any(r.custom for r in reads),
        traced=all(r.traced for r in reads),
        attributes=frozenset().union(*(r.attributes for r in reads)),
    )


def merged_writes(parts: Iterable[Writes]) -> Writes:
    """The writes of every part together."""
    held = tuple(parts)
    return Writes(
        creates=frozenset().union(*(p.creates for p in held)),
        declared_creates=frozenset().union(*(p.declared_creates for p in held)),
        edits=frozenset().union(*(p.edits for p in held)),
        claims=frozenset().union(*(p.claims for p in held)),
        made_claims=frozenset().union(*(p.made_claims for p in held)),
        touched_records=frozenset().union(*(p.touched_records for p in held)),
        touched_collections=frozenset().union(*(p.touched_collections for p in held)),
        retired=frozenset().union(*(p.retired for p in held)),
    )


def with_declared(
    observed: Writes,
    creates: frozenset[str],
    revises: frozenset[str],
    unseen: frozenset[tuple[str, str]] = frozenset(),
) -> Writes:
    """The observed writes and what the spec declares beside them.

    A declared created table that no case showed joins `creates`. A declared
    revised table that no case edited gets the field `ANY`. A declared claim
    write that no case showed gets the pairs of `unseen`, the claims the action
    is known to write (`UNSEEN_CLAIMS`), and the pair (`ANY`, `ANY`) when it has
    none.
    """
    edited = {table for table, _ in observed.edits}
    declared_edits = frozenset((t, ANY) for t in sorted(revises - edited))
    written = unseen or frozenset({(ANY, ANY)})
    made_unseen = "claims" in creates and not observed.made_claims
    edit_unseen = "claims" in creates | revises and not observed.claims
    return Writes(
        creates=observed.creates | creates,
        declared_creates=creates - observed.creates,
        edits=observed.edits | declared_edits,
        claims=observed.claims | (written if edit_unseen else frozenset()),
        made_claims=observed.made_claims | (written if made_unseen else frozenset()),
        touched_records=observed.touched_records,
        touched_collections=observed.touched_collections,
        retired=observed.retired,
    )


def outside_declared(
    observed: Writes, creates: frozenset[str], revises: frozenset[str]
) -> tuple[str, ...]:
    """What an action wrote that its spec does not declare: a created table
    outside `creates`, an edited table outside `revises`. The answer and the run
    that every action records are no output of the method."""
    made = sorted(observed.creates - creates - BOOKKEEPING)
    edited = sorted({t for t, _ in observed.edits} - revises)
    return (*(f"creates {t}" for t in made), *(f"edits {t}" for t in edited))


# The edges.


def provenance_only(writes: Writes) -> frozenset[str]:
    """The tables whose edits change nothing but the provenance."""
    fields: dict[str, set[str]] = {}
    for table, name in writes.edits:
        fields.setdefault(table, set()).add(name)
    return frozenset(t for t, names in fields.items() if names == {"derived_from"})


def record_via(table: str, writes: Writes, digest: bool) -> tuple[str, ...]:
    """What reaches a record that a question or run reads by revision: every edit
    of the table, provenance included. A question also goes stale on a record
    the delta names, so `touch` counts unless the reader reads by `digest`. A
    reader by `digest` holds the ids it read, which a new record of the table can
    replace and a record that becomes history leaves."""
    via = {name for t, name in writes.edits if t == table}
    if table in writes.touched_records and not digest:
        via.add(TOUCH)
    if table in writes.creates and digest:
        via.add(CREATE)
    if table in writes.retired and digest:
        via.add(RETIRE)
    return tuple(sorted(via))


def shows(name: str, fields: frozenset[str]) -> bool:
    """Whether a digest of `fields` moves when the field `name` changes."""
    if name in PROVENANCE:
        return False
    return name == ANY or ANY in fields or name in fields


def collection_tables(read: CollectionRead, digest: bool) -> frozenset[str]:
    """The tables whose writes reach the read. A question goes stale on the name
    of a table alone; a run that reads by `digest` reads the tables of the items
    whatever the name. The engine's own records are no source: a collection of
    answers holds the answers of one action, which no other action's answer
    moves."""
    named = frozenset({read.name}) if read.table else frozenset()
    return named | (read.sources - BOOKKEEPING) if digest else named


def claims_via(read: CollectionRead, writes: Writes) -> set[str]:
    """What reaches a collection of the claims of some attributes: a claim of one
    of them, new or edited."""
    wanted = read.attributes | {ANY}
    via = {CREATE} if any(a in wanted for _, a in writes.made_claims) else set()
    if any(a in wanted for _, a in writes.claims):
        via |= {n for t, n in writes.edits if t == "claims" and shows(n, read.fields)}
    return via


def collection_via(
    read: CollectionRead, writes: Writes, digest: bool
) -> tuple[str, ...]:
    """What reaches a collection a reader reads: a new record of its table, an
    edit of a field its digest shows, and for a question a name the delta
    touches. A collection of the claims of some attributes only moves with a
    claim of one of them."""
    tables = collection_tables(read, digest)
    by_attribute = bool(read.attributes) and not read.table
    others = tables - {"claims"} if by_attribute else tables
    via = {CREATE} if others & writes.creates else set()
    via |= {RETIRE} if digest and others & writes.retired else set()
    via |= {n for t, n in writes.edits if t in others and shows(n, read.fields)}
    if by_attribute and "claims" in tables:
        via |= claims_via(read, writes)
    if read.name in writes.touched_collections and not digest:
        via.add(TOUCH)
    return tuple(sorted(via))


def pair_matches(read: tuple[str, str], write: tuple[str, str]) -> bool:
    """Whether a written claim can be the one a reader reads: the same subject
    table and attribute, where the write may stand for any."""
    return all(w in (r, ANY) for r, w in zip(read, write, strict=True))


def claim_resources(reads: Reads, writes: Writes, digest: bool) -> tuple[str, ...]:
    """The `<subject table>|<attribute>` of each claim pair that a write reaches.
    A run that reads by `digest` holds the set of pairs, which only a new claim
    moves."""
    written = writes.made_claims if digest else writes.claims
    return tuple(
        f"{subject}|{attribute}"
        for subject, attribute in sorted(reads.claims)
        if any(pair_matches((subject, attribute), w) for w in written)
    )


Found = tuple[str, str, tuple[str, ...]]


def resources(reads: Reads, writes: Writes, digest: bool = False) -> tuple[Found, ...]:
    """Every (mechanism, resource, via) by which `writes` reach `reads`.

    `digest` says the reader is a deterministic action, whose run is due again
    when the digest of what it reads differs from the one it ran on. A question
    goes stale on what the delta names (`core.change_of`) and, for a collection,
    on a changed digest.
    """
    found: list[Found] = []
    for table in sorted(reads.records):
        if via := record_via(table, writes, digest):
            found.append((RECORD_REV, table, via))
    for read in reads.collections:
        if via := collection_via(read, writes, digest):
            found.append((COLLECTION, read.name, via))
    found.extend((CLAIM, r, (CLAIM,)) for r in claim_resources(reads, writes, digest))
    return tuple(found)


def answer_resources(reads: Reads, writer: str, writes: Writes) -> tuple[Found, ...]:
    """The edge from a writer whose answers or runs the reader reads. A new
    answer or run of the writer changes what the reader reads, whatever record
    the answer made."""
    reached = writer in reads.answer_actions and writes.creates & BOOKKEEPING
    return ((ANSWER, "answers", (ANSWER,)),) if reached else ()


def is_back(reader: Node, writer: Node) -> bool:
    """Whether the edge runs back: the reader is the writer or comes before it."""
    return reader.index <= writer.index


def required_by(node: Node, nodes: Mapping[str, Node]) -> frozenset[str]:
    """The names of the actions that `node` requires, directly or not."""
    seen: set[str] = set()
    pending = list(node.requires)
    for _ in range(len(nodes) + 1):
        if not pending:
            break
        name = pending.pop()
        if name not in seen:
            seen.add(name)
            pending.extend(nodes[name].requires)
    return frozenset(seen)


def edge_between(
    writer: Node, reader: Node, found: Found, required: frozenset[str]
) -> Edge:
    mechanism, resource, via = found
    return Edge(
        writer=writer.name,
        reader=reader.name,
        mechanism=mechanism,
        resource=resource,
        via=via,
        back=is_back(reader, writer),
        same_family=writer.family is not None and writer.family == reader.family,
        same_step=writer.step == reader.step,
        ordered=writer.name in required,
    )


def build_edges(
    nodes: Sequence[Node],
    reads: Mapping[str, Reads],
    writes: Mapping[str, Writes],
) -> tuple[Edge, ...]:
    """Every edge of the graph, forward and back, sorted by writer, reader,
    mechanism and resource. A reader that no case enumerates has none."""
    named = {n.name: n for n in nodes}
    required = {n.name: required_by(n, named) for n in nodes}
    return tuple(
        sorted(
            (
                edge_between(writer, reader, found, required[reader.name])
                for writer in nodes
                for reader in nodes
                if reads[reader.name].observed
                for found in (
                    *resources(
                        reads[reader.name],
                        writes[writer.name],
                        digest=reader.kind == "deterministic",
                    ),
                    *answer_resources(
                        reads[reader.name], writer.name, writes[writer.name]
                    ),
                )
            ),
            key=lambda e: e.key,
        )
    )


def back_edges(edges: Iterable[Edge]) -> tuple[Edge, ...]:
    return tuple(e for e in edges if e.back)


# The cycles.


def reachability(edges: Iterable[Edge]) -> dict[str, frozenset[str]]:
    """The actions each action reaches by one or more edges, writer to reader: the
    actions whose questions or runs its writes can reopen, and then theirs."""
    ahead: dict[str, set[str]] = {}
    for e in edges:
        ahead.setdefault(e.writer, set()).add(e.reader)
    found: dict[str, frozenset[str]] = {}
    for start in ahead:
        seen: set[str] = set()
        pending = [start]
        while pending:
            for nxt in ahead.get(pending.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    pending.append(nxt)
        found[start] = frozenset(seen)
    return found


def closes_cycle(edge: Edge, reach: Mapping[str, frozenset[str]]) -> bool:
    """Whether the reader of the edge reaches its writer again, or is the writer:
    the write reopens a question whose answer can reopen the write."""
    return edge.writer == edge.reader or edge.writer in reach.get(
        edge.reader, frozenset()
    )


def components(
    names: Sequence[str], reach: Mapping[str, frozenset[str]]
) -> tuple[tuple[str, ...], ...]:
    """The strongly connected components that hold a cycle: more than one action,
    or one that reaches itself. Largest first, members in method order."""
    none: frozenset[str] = frozenset()
    found: dict[tuple[str, ...], None] = {}
    for name in names:
        members = tuple(
            m
            for m in names
            if m == name or (m in reach.get(name, none) and name in reach.get(m, none))
        )
        if len(members) > 1 or name in reach.get(name, none):
            found[members] = None
    return tuple(sorted(found, key=lambda c: (-len(c), names.index(c[0]))))


def cycle_mismatches(
    edges: Iterable[Edge], entries: Iterable[Entry]
) -> tuple[Entry, ...]:
    """The entries whose `cycle` flag differs from the graph: a fix that breaks
    a cycle, or a change that makes one, must update the file."""
    held = tuple(edges)
    reach = reachability(held)
    closing = {e.key: closes_cycle(e, reach) for e in back_edges(held)}
    return tuple(e for e in entries if e.key in closing and closing[e.key] != e.cycle)


def touched_names(
    nodes: Sequence[Node], writes: Mapping[str, Writes]
) -> frozenset[str]:
    return frozenset().union(*(writes[n.name].touched_collections for n in nodes))


def name_blind(
    nodes: Sequence[Node],
    reads: Mapping[str, Reads],
    writes: Mapping[str, Writes],
) -> tuple[tuple[str, str], ...]:
    """The (action, name) of each collection that a judgement action reads and no
    write can touch by name: the name is no table and no action touches it, so
    the question never goes stale on that read. A deterministic action reads by
    digest and has no such read."""
    touched = touched_names(nodes, writes)
    return tuple(
        (node.name, read.name)
        for node in nodes
        if node.kind == "judgement"
        for read in reads[node.name].collections
        if not read.table and read.name not in touched
    )


def input_only(
    nodes: Sequence[Node], reads: Mapping[str, Reads]
) -> tuple[tuple[str, str], ...]:
    """The (action, name) of each collection read that shows no record of any
    table, so no write of the analysis can change it: a risk, a tool, a document."""
    return tuple(
        (node.name, read.name)
        for node in nodes
        for read in reads[node.name].collections
        if not read.table and not read.sources
    )


# The allowlist.


def load_entries(path: Path = ALLOWLIST) -> tuple[Entry, ...]:
    """The entries of the allowlist file, in file order."""
    data = tomllib.loads(path.read_text())
    rows = data.get("backedge", ())
    for row in rows:
        if not isinstance(row.get("cycle"), bool):
            label = f"{row.get('writer')}|{row.get('reader')}"
            raise ValueError(f"entry {label}: no cycle flag")
    return tuple(Entry(**row) for row in rows)


def single_problems(entry: Entry) -> tuple[str, ...]:
    """What is wrong with one entry."""
    label = "|".join(entry.key)
    found = []
    if not entry.reason.strip():
        found.append(f"{label}: empty reason")
    if entry.mechanism not in MECHANISMS:
        found.append(f"{label}: unknown mechanism {entry.mechanism}")
    if entry.status not in STATUSES:
        found.append(f"{label}: unknown status {entry.status}")
    if entry.status == HAZARD and not entry.fix.strip():
        found.append(f"{label}: a hazard names no fix")
    if entry.status == BENIGN and entry.fix.strip():
        found.append(f"{label}: a benign entry names a fix")
    return tuple(found)


def entry_problems(entries: Iterable[Entry]) -> tuple[str, ...]:
    """What is wrong with the entries: an empty reason, an unknown mechanism or
    status, a hazard with no fix, a benign entry with one, a repeated key."""
    held = tuple(entries)
    problems = [p for e in held for p in single_problems(e)]
    repeated = [k for k, n in Counter(e.key for e in held).items() if n > 1]
    return (*problems, *(f"repeated entry {'|'.join(k)}" for k in sorted(repeated)))


def unlisted(edges: Iterable[Edge], entries: Iterable[Entry]) -> tuple[Edge, ...]:
    """The back-edges that no entry names."""
    listed = {e.key for e in entries}
    return tuple(e for e in back_edges(edges) if e.key not in listed)


def stale_entries(edges: Iterable[Edge], entries: Iterable[Entry]) -> tuple[Entry, ...]:
    """The entries that name no back-edge of the graph."""
    current = {e.key for e in back_edges(edges)}
    return tuple(e for e in entries if e.key not in current)


# The probe.


def pairs_of(matrix: Mapping[tuple[str, str], int]) -> frozenset[tuple[str, str]]:
    """The (writer, reader) pairs that the probe saw go stale."""
    return frozenset(pair for pair, count in matrix.items() if count > 0)


def missing_pairs(
    matrix: Mapping[tuple[str, str], int], edges: Iterable[Edge]
) -> tuple[tuple[str, str], ...]:
    """The pairs the probe saw go stale that the graph has no edge for: what the
    static model misses."""
    known = {(e.writer, e.reader) for e in edges}
    return tuple(sorted(pairs_of(matrix) - known))


def confirmed(
    matrix: Mapping[tuple[str, str], int], edges: Iterable[Edge]
) -> tuple[Edge, ...]:
    """The edges whose (writer, reader) pair the probe saw go stale."""
    seen = pairs_of(matrix)
    return tuple(e for e in edges if (e.writer, e.reader) in seen)


def unlisted_pairs(
    matrix: Mapping[tuple[str, str], int],
    nodes: Sequence[Node],
    entries: Iterable[Entry],
) -> tuple[tuple[str, str], ...]:
    """The pairs the probe saw go stale, back to the writer or at it, that no
    entry names."""
    index = {n.name: n.index for n in nodes}
    listed = {(e.writer, e.reader) for e in entries}
    return tuple(
        sorted(
            (w, r)
            for w, r in pairs_of(matrix)
            if index[r] <= index[w] and (w, r) not in listed
        )
    )


def main() -> int:
    """Print the Markdown report of the real registry."""
    tests = str(Path(__file__).resolve().parents[1])
    if tests not in sys.path:
        sys.path.insert(0, tests)
    from depgraph.report import render

    sys.stdout.write(render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
