"""The Markdown report of the dependency audit.

`render` prints the graph of the registry, its edges, the probe and what the
observation leaves open, in a fixed order so two runs print the same text.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

from depgraph import graph
from depgraph.audit import Audit, build_audit
from depgraph.graph import ANY, Edge, Entry, Reads, Writes
from depgraph.observe import TABLE_FIELDS


def table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    """A Markdown table; a cell holds no pipe."""
    lines = [f"| {' | '.join(headers)} |", f"|{'---|' * len(headers)}"]
    lines += [
        f"| {' | '.join(str(c).replace('|', '/') for c in row)} |" for row in rows
    ]
    return [*lines, ""]


def shown(read: graph.CollectionRead) -> str:
    """A collection read: the name, marked when no write reaches it by name or
    its digest is untraced, and the fields when they are not all of its table."""
    mark = "" if read.traced else "!"
    if not read.table and not read.sources:
        mark += "#"
    elif not read.table:
        mark += "~"
    whole = read.fields == TABLE_FIELDS.get(read.name, None)
    fields = (
        "" if whole or read.fields == {ANY} else f"{{{','.join(sorted(read.fields))}}}"
    )
    return f"{read.name}{mark}{fields}"


def reads_cell(reads: Reads) -> str:
    if not reads.observed:
        return "unobserved"
    parts = []
    if reads.records:
        parts.append(f"rev: {', '.join(sorted(reads.records))}")
    if reads.collections:
        parts.append(f"col: {', '.join(shown(c) for c in reads.collections)}")
    if reads.claims:
        parts.append(f"claims: {', '.join(sorted('|'.join(p) for p in reads.claims))}")
    if reads.answer_actions:
        parts.append(f"answers of: {', '.join(sorted(reads.answer_actions))}")
    return "; ".join(parts) or "-"


def edits_cell(writes: Writes) -> str:
    fields: dict[str, list[str]] = defaultdict(list)
    for name_table, name in sorted(writes.edits):
        fields[name_table].append(name)
    only = graph.provenance_only(writes)
    return ", ".join(
        f"{t}.{'/'.join(f)}{' (prov)' if t in only else ''}" for t, f in fields.items()
    )


def writes_cell(writes: Writes) -> str:
    parts = []
    if writes.creates:
        made = sorted(writes.creates - graph.BOOKKEEPING)
        names = (f"{t}~" if t in writes.declared_creates else t for t in made)
        parts.append(f"new: {', '.join(names)}")
    if writes.edits:
        parts.append(f"edit: {edits_cell(writes)}")
    if writes.claims:
        parts.append(f"claims: {', '.join(sorted('|'.join(p) for p in writes.claims))}")
    if writes.touched_records or writes.touched_collections:
        names = sorted(writes.touched_records | writes.touched_collections)
        parts.append(f"touch: {', '.join(names)}")
    if writes.retired:
        parts.append(f"retire: {', '.join(sorted(writes.retired))}")
    return "; ".join(parts) or "-"


def graph_section(audit: Audit) -> list[str]:
    rows = []
    for node in audit.nodes:
        counts = "/".join(str(c.reads[node.name].subjects) for c in audit.cases)
        rows.append(
            (
                node.index,
                node.name,
                node.kind[0],
                node.step,
                ", ".join(node.requires) or "-",
                counts,
                reads_cell(audit.reads[node.name]),
                writes_cell(audit.writes[node.name]),
            )
        )
    cases = " / ".join(c.case for c in audit.cases)
    return [
        "## 1. Reads and writes per action",
        "",
        f"Subjects are counted per case ({cases}). Marks: `~` a table that only the "
        "spec declares; `!` a digest no call traced (assumed to show every table); "
        "`#` a collection of inputs no write reaches; `~` after a collection name "
        "is one that is no table; `(prov)` edits that change only the provenance; "
        "`{...}` the fields a digest shows, when not all.",
        "",
        *table(
            ("#", "action", "k", "step", "requires", "subjects", "reads", "writes"),
            rows,
        ),
    ]


def status_of(edge: Edge, entries: Mapping[tuple[str, ...], Entry]) -> str:
    entry = entries.get(edge.key)
    return entry.status if entry else "unlisted"


def flags_of(edge: Edge) -> str:
    flags = [
        "family" if edge.same_family else "",
        "step" if edge.same_step else "",
        "ordered" if edge.ordered else "",
    ]
    return ",".join(f for f in flags if f) or "-"


def edge_section(audit: Audit, entries: Sequence[Entry]) -> list[str]:
    by_key = {e.key: e for e in entries}
    matrix = audit.probe.matrix
    back = graph.back_edges(audit.edges)
    reach = graph.reachability(audit.edges)
    rows = [
        (
            e.writer,
            e.reader,
            e.mechanism,
            e.resource,
            "+".join(e.via),
            flags_of(e),
            "yes" if graph.closes_cycle(e, reach) else "no",
            matrix.get((e.writer, e.reader), 0),
            status_of(e, by_key),
        )
        for e in sorted(
            back, key=lambda e: (index(audit, e.writer), index(audit, e.reader), e.key)
        )
    ]
    forward = defaultdict(int)
    backward = defaultdict(int)
    for e in audit.edges:
        (backward if e.back else forward)[e.writer] += 1
    counts = [(n.name, forward[n.name], backward[n.name]) for n in audit.nodes]
    return [
        "## 2. Edges",
        "",
        f"{len(audit.edges)} edges: {len(audit.edges) - len(back)} forward, "
        f"{len(back)} back. An edge is a back-edge when its reader comes at or "
        "before its writer in method order. `ordered` marks a reader that requires "
        "the writer; `probe` is the count of the pair in the probe.",
        "",
        "### 2.1 Back-edges",
        "",
        *table(
            (
                "writer",
                "reader",
                "mechanism",
                "resource",
                "via",
                "flags",
                "cycle",
                "probe",
                "status",
            ),
            rows,
        ),
        "### 2.2 Edges per writer",
        "",
        *table(("writer", "forward", "back"), counts),
    ]


def cycle_section(audit: Audit) -> list[str]:
    reach = graph.reachability(audit.edges)
    names = [n.name for n in audit.nodes]
    parts = graph.components(names, reach)
    closing = [e for e in graph.back_edges(audit.edges) if graph.closes_cycle(e, reach)]
    lines = [
        "## 3. Cycles",
        "",
        "A back-edge closes a cycle when its reader reaches its writer again through "
        "the edges, or is the writer. The others reopen an action that no later "
        "write of its own can reach back to the writer.",
        "",
        f"{len(parts)} components hold a cycle; {len(closing)} of "
        f"{len(graph.back_edges(audit.edges))} back-edges close one.",
        "",
    ]
    for number, members in enumerate(parts, 1):
        mine = [e for e in closing if e.writer in members]
        lines += [
            f"### 3.{number} Component of {len(members)}: {', '.join(members)}",
            "",
            *table(
                ("writer", "reader", "mechanism", "resource", "via"),
                [
                    (e.writer, e.reader, e.mechanism, e.resource, "+".join(e.via))
                    for e in sorted(mine, key=lambda e: (index(audit, e.writer), e.key))
                ],
            ),
        ]
    return lines


def index(audit: Audit, name: str) -> int:
    return next(n.index for n in audit.nodes if n.name == name)


def probe_section(audit: Audit) -> list[str]:
    result = audit.probe
    names = [n.name for n in audit.nodes]
    by_writer: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for (writer, reader), count in sorted(
        result.matrix.items(),
        key=lambda kv: (names.index(kv[0][0]), names.index(kv[0][1])),
    ):
        if count:
            by_writer[writer].append((reader, count))
    rows = [
        (
            w,
            len(found),
            sum(c for _, c in found),
            sum(1 for r, _ in found if names.index(r) <= names.index(w)),
            ", ".join(
                f"{r}{'^' if names.index(r) <= names.index(w) else ''}:{c}"
                for r, c in found
            ),
        )
        for w, found in by_writer.items()
    ]
    idle = [
        (n, result.probed[n], result.idle[n])
        for n in names
        if result.probed[n] or result.idle[n]
    ]
    repeats = [
        (
            w,
            t,
            result.made[(w, t)],
            result.repeated[(w, t)],
            f"{result.made[(w, t)] / max(result.probed[w], 1):.2f}",
        )
        for (w, t) in sorted(result.made, key=lambda k: (names.index(k[0]), k[1]))
    ]
    return [
        "## 4. Probe",
        "",
        "Each recorded answer of kind `answer`, and each deterministic action over all "
        "its subjects, runs again on the finished snapshot of its case. The matrix "
        "counts questions that go stale and runs that become due again, by writer and "
        "reader, summed over the cases. A `^` marks a reader at or before the writer "
        "(a back cascade).",
        "",
        "### 4.1 Stale and due by writer",
        "",
        *table(("writer", "readers", "total", "back", "readers:count"), rows),
        "### 4.2 Deltas probed and idle",
        "",
        "An idle delta adds and changes nothing: it only records the answer or run.",
        "",
        *table(("action", "probed", "idle"), idle),
        "### 4.3 New records and repeats",
        "",
        "`repeated` counts new records that say the same, besides id, revision and "
        "provenance, as a record the snapshot holds. `per answer` is the new "
        "records divided by the deltas of the writer probed.",
        "",
        *table(("writer", "table", "new", "repeated", "per answer"), repeats),
    ]


def open_section(audit: Audit) -> list[str]:
    reads, writes = audit.reads, audit.writes
    blind = graph.name_blind(audit.nodes, reads, writes)
    inputs = graph.input_only(audit.nodes, reads)
    untraced = [
        (n.name, c.name)
        for n in audit.nodes
        for c in reads[n.name].collections
        if not c.traced
    ]
    return [
        "## 5. What the observation leaves open",
        "",
        "### 5.1 Actions no case enumerates",
        "",
        "Their reads are unobserved, so the graph has no edge into them.",
        "",
        *[f"- `{name}`" for name in audit.unobserved],
        "",
        "### 5.2 Reads that no write reaches by name",
        "",
        "A judgement action reads these collections, and no table or touch carries "
        "their name, so a question never goes stale on them.",
        "",
        *table(("action", "collection"), blind),
        "### 5.3 Reads of inputs only",
        "",
        *table(("action", "collection"), inputs),
        "### 5.4 Digests no call traced",
        "",
        *table(("action", "collection"), untraced),
        "### 5.5 Writes outside the spec",
        "",
        *table(("action", "write"), audit.outside),
        "### 5.6 Failures and skips",
        "",
        *[f"- {note}" for note in audit.notes],
        "",
    ]


def summary_section(audit: Audit) -> list[str]:
    back = graph.back_edges(audit.edges)
    pairs = graph.pairs_of(audit.probe.matrix)
    lacking = graph.missing_pairs(audit.probe.matrix, audit.edges)
    reach = graph.reachability(audit.edges)
    parts = graph.components([n.name for n in audit.nodes], reach)
    closing = [e for e in back if graph.closes_cycle(e, reach)]
    return [
        "# Dependency audit",
        "",
        f"- Actions: {len(audit.nodes)}",
        f"- Edges: {len(audit.edges)} ({len(audit.edges) - len(back)} forward, "
        f"{len(back)} back)",
        f"- Cycles: {len(parts)} components, {len(closing)} back-edges close one",
        f"- Pairs the probe saw go stale: {len(pairs)}",
        f"- Pairs the probe saw that the graph lacks: {len(lacking)}",
        "",
    ]


def render(audit: Audit | None = None, entries: Sequence[Entry] | None = None) -> str:
    """The whole report as Markdown."""
    held = audit or build_audit()
    listed = (
        graph.load_entries()
        if entries is None and graph.ALLOWLIST.exists()
        else entries or ()
    )
    sections = (
        summary_section(held),
        graph_section(held),
        edge_section(held, listed),
        cycle_section(held),
        probe_section(held),
        open_section(held),
    )
    return "\n".join(line for part in sections for line in part).rstrip() + "\n"
