"""The audit of the real registry: the graph, the probe and what they leave open.

`build_audit` observes the three recorded cases once and caches the result, so
every test and the report share one computation.
"""

import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cache

from depgraph import graph
from depgraph.graph import Edge, Node, Reads, Writes
from depgraph.observe import (
    CASES,
    Replay,
    answer_replay,
    declared_tables,
    delta_writes,
    id_index,
    load,
    observe_reads,
    provenance_writes,
    run_replay,
)
from depgraph.probe import (
    ProbeResult,
    Staled,
    due_runs,
    held_contents,
    probe_delta,
    reduced,
)

from asago_stpa import core
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot


@dataclass(frozen=True)
class CaseObservation:
    """What one case showed: reads and writes by action, the probe and notes."""

    case: str
    reads: dict[str, Reads]
    writes: dict[str, Writes]
    probe: ProbeResult
    notes: tuple[str, ...]


@dataclass(frozen=True)
class Audit:
    """The graph of the registry, and what was observed to build it.

    `observed` holds the writes the cases showed, `writes` those and the
    declared ones. `outside` lists what an action wrote beyond its spec.
    """

    nodes: tuple[Node, ...]
    cases: tuple[CaseObservation, ...]
    reads: dict[str, Reads]
    observed: dict[str, Writes]
    writes: dict[str, Writes]
    edges: tuple[Edge, ...]
    probe: ProbeResult
    outside: tuple[tuple[str, str], ...]
    notes: tuple[str, ...]

    @property
    def unobserved(self) -> tuple[str, ...]:
        return tuple(n.name for n in self.nodes if not self.reads[n.name].observed)


def nodes_of(specs: Sequence[ActionSpec]) -> tuple[Node, ...]:
    return tuple(
        Node(s.name, i, s.kind, s.family, s.step, s.requires)
        for i, s in enumerate(specs)
    )


def is_answer(payload_json: str) -> bool:
    return json.loads(payload_json).get("kind") == "answer"


def replayed(
    snap: Snapshot, by_key: dict[QuestionKey, Subject], notes: Counter[str]
) -> list[Replay]:
    """The delta of each recorded answer of kind `answer` whose question the
    snapshot still enumerates. What is left out is counted in `notes`."""
    found: list[Replay] = []
    for answer in snap.answers:
        key, spec = answer.question, by_name(answer.question.action)
        if not is_answer(answer.payload_json):
            notes[f"{spec.name}: answer that is no answer, no consequence"] += 1
        elif (subject := by_key.get(key)) is None:
            notes[f"{spec.name}: answer whose question no action enumerates"] += 1
        else:
            try:
                found.append(answer_replay(snap, spec, subject, answer))
            except ValueError as error:
                notes[f"{spec.name}: consequence refused: {error}"[:160]] += 1
    return found


def deterministic_writes(
    snap: Snapshot,
    index: dict[str, str],
    spec: ActionSpec,
    subjects: tuple[Subject, ...],
    notes: Counter[str],
) -> list[Writes]:
    found = []
    for subject in subjects:
        try:
            found.append(delta_writes(snap, index, run_replay(snap, spec, subject)))
        except ValueError as error:
            notes[f"{spec.name}: consequence refused: {error}"[:160]] += 1
    return found


def deterministic_probe(
    snap: Snapshot,
    held: dict[str, dict[str, str]],
    base: Counter[str],
    spec: ActionSpec,
    subjects: tuple[Subject, ...],
    notes: Counter[str],
) -> ProbeResult:
    """The probe of a deterministic action: every subject runs together, as the
    engine runs the due subjects of an action in one item."""
    keys = tuple(
        QuestionKey(action=spec.name, subject=s.key, scope=s.scope) for s in subjects
    )
    item = core.WorkItem(
        kind="deterministic", action=spec.name, family=None, children=keys
    )
    try:
        delta = core.run_deterministic(snap, item)
    except ValueError as error:
        notes[f"{spec.name}: run refused: {error}"[:160]] += 1
        return ProbeResult()
    return probe_delta(snap, held, base, spec.name, delta, frozenset(keys))


def observe_case(case: str) -> CaseObservation:
    """Reads, writes and probe of one recorded case."""
    snap = load(case)
    index, held, base = id_index(snap), held_contents(snap), due_runs(snap)
    reads: dict[str, Reads] = {}
    subjects: dict[str, tuple[Subject, ...]] = {}
    for spec in ACTION_SPECS:
        reads[spec.name], subjects[spec.name] = observe_reads(index, snap, spec)
    by_key = {
        QuestionKey(action=name, subject=s.key, scope=s.scope): s
        for name, found in subjects.items()
        for s in found
    }
    notes: Counter[str] = Counter()
    writes: dict[str, list[Writes]] = defaultdict(list)
    probe = ProbeResult()
    for action, parts in provenance_writes(snap, index).items():
        writes[by_name(action).name] += parts
    deltas = replayed(snap, by_key, notes)
    seen: Staled = {}
    for replay in deltas:
        engine = replace(
            replay, delta=reduced(snap, replay.spec, replay.key, replay.delta)
        )
        writes[replay.spec.name].append(delta_writes(snap, index, replay))
        writes[replay.spec.name].append(delta_writes(snap, index, engine))
        probe.add(
            probe_delta(
                snap,
                held,
                base,
                replay.spec.name,
                engine.delta,
                frozenset({replay.key}),
                seen,
                index,
            )
        )
    for spec in ACTION_SPECS:
        if spec.kind == "deterministic" and subjects[spec.name]:
            writes[spec.name] += deterministic_writes(
                snap, index, spec, subjects[spec.name], notes
            )
            probe.add(
                deterministic_probe(snap, held, base, spec, subjects[spec.name], notes)
            )
    return CaseObservation(
        case=case,
        reads=reads,
        writes={name: graph.merged_writes(parts) for name, parts in writes.items()},
        probe=probe,
        notes=tuple(f"{case}: {text} x{n}" for text, n in sorted(notes.items())),
    )


def assemble(specs: Sequence[ActionSpec], cases: Sequence[CaseObservation]) -> Audit:
    """The audit of `specs` from what the cases showed."""
    nodes = nodes_of(specs)
    reads = {s.name: graph.merged_reads(c.reads[s.name] for c in cases) for s in specs}
    observed = {
        s.name: graph.merged_writes(c.writes.get(s.name, Writes()) for c in cases)
        for s in specs
    }
    declared = {
        s.name: (declared_tables(s.creates), declared_tables(s.revises)) for s in specs
    }
    writes = {
        n: graph.with_declared(
            observed[n], *declared[n], graph.UNSEEN_CLAIMS.get(n, frozenset())
        )
        for n in observed
    }
    outside = tuple(
        (name, what)
        for name in observed
        for what in graph.outside_declared(observed[name], *declared[name])
    )
    probe = ProbeResult()
    for case in cases:
        probe.add(case.probe)
    return Audit(
        nodes=nodes,
        cases=tuple(cases),
        reads=reads,
        observed=observed,
        writes=writes,
        edges=graph.build_edges(nodes, reads, writes),
        probe=probe,
        outside=outside,
        notes=tuple(note for case in cases for note in case.notes),
    )


@cache
def build_audit() -> Audit:
    """The audit of the real registry on the recorded cases."""
    return assemble(ACTION_SPECS, tuple(observe_case(case) for case in CASES))
