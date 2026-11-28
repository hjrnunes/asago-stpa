"""The dynamic check: give an answer again and see what goes stale.

For a recorded answer, the probe builds the delta its consequence makes on the
finished snapshot, runs the steps of `core.apply` that decide staleness, and
counts the questions that turn stale, by the action of the answer and the action
of the question. It also counts the new records that repeat a record the
snapshot holds.
"""

import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from depgraph.observe import TABLE_OF_TYPE

from asago_stpa import core
from asago_stpa.delta import CandidateDelta
from asago_stpa.ledger import generate
from asago_stpa.logic.current import live_snapshot
from asago_stpa.logic.ledger_state import Change, mark_stale
from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.base import Record
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import TABLES, Snapshot
from asago_stpa.reuse import kept_answer, reused, without_restated
from asago_stpa.rewrite import renamed_delta, swap

# What a record holds that says nothing about its content.
IDENTITY = {"id", "rev", "derived_from"}
# The tables that no consequence adds a record to.
UNHELD = frozenset({"answers", "deterministic_runs", "requests"})


@dataclass
class ProbeResult:
    """What the probes found: `matrix` counts the questions that went stale by
    (writer, reader), `probed` the deltas by writer, `idle` the deltas that add and
    change nothing, `made` and `repeated` the new records and the repeats of held
    ones by (writer, table)."""

    matrix: Counter[tuple[str, str]] = field(default_factory=Counter)
    probed: Counter[str] = field(default_factory=Counter)
    idle: Counter[str] = field(default_factory=Counter)
    made: Counter[tuple[str, str]] = field(default_factory=Counter)
    repeated: Counter[tuple[str, str]] = field(default_factory=Counter)

    def add(self, other: "ProbeResult") -> None:
        self.matrix.update(other.matrix)
        self.probed.update(other.probed)
        self.idle.update(other.idle)
        self.made.update(other.made)
        self.repeated.update(other.repeated)


def specs_of_kind(kind: str):
    return tuple(s for s in ACTION_SPECS if s.kind == kind)


def stale_after(
    snap: Snapshot, allocated: CandidateDelta, exclude: frozenset[QuestionKey]
) -> Counter[str]:
    """The questions that go stale by the action of the question, when the
    allocated delta applies: those the change touches, as `core.apply` finds."""
    change = core.change_of(snap, allocated)
    current = core._current_deps(snap, change, exclude, allocated)
    marked = mark_stale(snap, change, exclude, current)
    return Counter(
        after.key.action
        for before, after in zip(snap.questions, marked.questions, strict=True)
        if before.status != after.status
    )


def due_runs(snap: Snapshot) -> Counter[str]:
    """The subjects of each deterministic action that ran once and that no run
    covers now: those whose digest differs from every digest a run holds. A
    subject that no run names is new work, not a run gone stale."""
    ran = {(r.action, r.subject, r.scope) for r in snap.deterministic_runs}
    live = live_snapshot(snap)
    return Counter(
        spec.name
        for spec in specs_of_kind("deterministic")
        for s in generate._unrun(live, spec)
        if (spec.name, s.key, s.scope) in ran
    )


def due_after(
    snap: Snapshot, allocated: CandidateDelta, base: Counter[str]
) -> Counter[str]:
    """The deterministic subjects that become due when the allocated delta
    applies, by action, beyond the `base` that are due on `snap`."""
    after = core.record_conflicts(
        core.bind_answers(core.add_outputs(snap, allocated), allocated)
    )
    return due_runs(after) - base


def reduced(snap: Snapshot, spec: ActionSpec, key: QuestionKey, delta: CandidateDelta):
    """The delta of a recorded answer as the engine applies it on `snap`: the
    records the newest answer to the question made are not made again, and a
    question that its current answer already answers keeps it."""
    if spec.kind != "judgement" or not spec.dedupes or not delta.answers:
        return delta
    (answer,) = delta.answers
    bare = reused(snap, key, delta.model_copy(update={"answers": ()}))
    kept = kept_answer(snap, key, answer.content_digest, bare)
    if kept is None:
        return bare.model_copy(update={"answers": (answer,)})
    moved = renamed_delta(snap, bare, swap({answer.id: kept.id}), {})
    return without_restated(snap, moved)


def has_effect(delta: CandidateDelta) -> bool:
    """Whether the delta adds, edits or names anything besides its answer and
    run."""
    return bool(delta.new or delta.claims or delta.edits or delta.change != Change())


def rewritten(value: Any, renamed: Mapping[str, str]) -> Any:
    """The JSON value with each string that names a renamed id replaced."""
    if isinstance(value, str):
        return renamed.get(value, value)
    if isinstance(value, list):
        return [rewritten(v, renamed) for v in value]
    if isinstance(value, dict):
        return {k: rewritten(v, renamed) for k, v in value.items()}
    return value


def content_of(record: Record, renamed: Mapping[str, str]) -> str:
    """The record as canonical JSON without its identity, with the ids of
    `renamed` replaced."""
    data = record.model_dump(mode="json", exclude=IDENTITY)
    return json.dumps(rewritten(data, renamed), sort_keys=True)


def held_contents(snap: Snapshot) -> dict[str, dict[str, str]]:
    """The id of each record the snapshot holds, by table and content."""
    return {
        name: {content_of(r, {}): r.id for r in getattr(snap, name)}
        for name, _ in TABLES
        if name not in UNHELD
    }


def made_records(delta: CandidateDelta) -> tuple[Record, ...]:
    return (*(n.record for n in delta.new), *delta.claims)


def repeats(
    held: Mapping[str, Mapping[str, str]], delta: CandidateDelta
) -> dict[str, str]:
    """The new ids of the delta, each with the id of the record it repeats.

    A record repeats one that the snapshot holds when it says the same besides
    its identity, once the new ids it names are the ids of the records they
    repeat. The search runs until no record matches more.
    """
    pending = list(made_records(delta))
    renamed: dict[str, str] = {}
    for _ in range(len(pending) + 1):
        hits = {
            r.id: found
            for r in pending
            if (found := held[TABLE_OF_TYPE[type(r)]].get(content_of(r, renamed)))
        }
        if not hits:
            break
        renamed |= hits
        pending = [r for r in pending if r.id not in hits]
    return renamed


def shape_of(writer: str, delta: CandidateDelta, index: Mapping[str, str]) -> str:
    """What decides which tables a delta reaches: the tables of the new records,
    the claims by table of the subject and attribute, the fields edited by table,
    and the retired tables. Two deltas of one shape reach the same tables, so
    the probe runs the first and counts the rest alike. A reader of one record
    by revision may see only one of them, so the count of a pair is the count of
    the first delta times the number alike, and the set of pairs holds the pairs
    of the first delta of each shape."""
    claims = sorted((index.get(c.subject, "?"), c.attribute) for c in delta.claims)
    new = sorted(TABLE_OF_TYPE[type(n.record)] for n in delta.new)
    edits = sorted(
        (index.get(e.id, "?"), sorted(name for name, _ in e.fields))
        for e in delta.edits
    )
    retired = sorted(index.get(i, "?") for i in delta.change.retired)
    return json.dumps([writer, new, claims, edits, retired])


Staled = dict[str, Counter[str]]


def probe_delta(
    snap: Snapshot,
    held: Mapping[str, Mapping[str, str]],
    base: Counter[str],
    writer: str,
    delta: CandidateDelta,
    exclude: frozenset[QuestionKey],
    seen: Staled | None = None,
    index: Mapping[str, str] | None = None,
) -> ProbeResult:
    """What one delta of `writer` does on `snap`, where `base` counts the
    deterministic subjects due on it. `seen` holds what the deltas of each shape
    staled, so a delta of a shape met before costs no run."""
    result = ProbeResult()
    if not has_effect(delta):
        result.idle[writer] += 1
        return result
    allocated = core.allocate_handles(snap, delta)
    result.probed[writer] += 1
    shape = shape_of(writer, delta, index or {})
    if seen is None or shape not in seen:
        staled = stale_after(snap, allocated, exclude) + due_after(
            snap, allocated, base
        )
        if seen is not None:
            seen[shape] = staled
    else:
        staled = seen[shape]
    for reader, count in staled.items():
        result.matrix[(writer, reader)] += count
    renamed = repeats(held, allocated)
    for record in made_records(allocated):
        table = TABLE_OF_TYPE[type(record)]
        result.made[(writer, table)] += 1
        result.repeated[(writer, table)] += record.id in renamed
    return result
