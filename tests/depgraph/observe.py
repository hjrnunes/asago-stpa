"""Observers of the dependency graph: what each action reads and writes.

Reads come from `spec.enumerate` on the finished snapshots of the recorded
cases. Writes come from the consequences of the answers those snapshots record,
and from the consequences of the deterministic actions on every subject they
enumerate. Nothing here replays a case or calls a model.
"""

import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest import mock

from depgraph.graph import (
    ANY,
    CONTEXT_VARIABLES,
    INPUT,
    PROVENANCE,
    CollectionRead,
    Reads,
    Writes,
)

from asago_stpa import core
from asago_stpa.delta import CandidateDelta
from asago_stpa.method import common
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.claims import Claim
from asago_stpa.model.ledger import Answer, DeterministicRun, QuestionKey
from asago_stpa.model.snapshot import TABLES, Snapshot, find
from asago_stpa.model.structure import Variable

CASES = ("payments-tools", "payments-sparse", "klarna-degraded")
CASES_DIR = Path(__file__).resolve().parents[1] / "cases"

TABLE_NAMES = frozenset(name for name, _ in TABLES)
# The tables of the records that the engine keeps of its own work.
UNMADE = frozenset({"answers", "deterministic_runs", "requests"})
TABLE_OF_TYPE = {kind: name for name, kind in TABLES}
TABLE_OF_NAME = {kind.__name__: name for name, kind in TABLES}
TABLE_FIELDS = {
    name: frozenset(kind.model_fields) - PROVENANCE for name, kind in TABLES
}


def load(case: str) -> Snapshot:
    """The finished snapshot of the recorded case."""
    path = CASES_DIR / case / "analysis.json"
    return AnalysisBundle.model_validate_json(path.read_bytes()).snapshot


def id_index(snap: Snapshot) -> dict[str, str]:
    """The table of every record id the snapshot holds."""
    return {r.id: name for name, _ in TABLES for r in getattr(snap, name)}


def context_variables(snap: Snapshot) -> frozenset[str]:
    """The ids of the variables that an answer of the context action made."""
    answers = {a.id for a in snap.answers if a.question.action == common.CONTEXT_ACTION}
    return frozenset(v.id for v in snap.variables if common.cites_answer(v, answers))


def subject_table(
    table_of: Callable[[str], str], context: frozenset[str]
) -> Callable[[str], str]:
    """The table of the subject of a claim: the context variables stand apart
    from the other variables, as `CONTEXT_VARIABLES` says."""
    return lambda item: CONTEXT_VARIABLES if item in context else table_of(item)


def declared_tables(type_names: tuple[str, ...]) -> frozenset[str]:
    """The tables of the record types a spec names, by type name."""
    return frozenset(TABLE_OF_NAME[name] for name in type_names)


# Tracing the digests that questions read.


@dataclass(frozen=True)
class Call:
    """One call that builds a digest: its name and the fields it shows, or None
    when the call had no item to show."""

    name: str
    fields: frozenset[str] | None
    sources: frozenset[str] = frozenset()
    custom: bool = False
    attributes: frozenset[str] = frozenset()
    answer_actions: frozenset[str] = frozenset()


def shown_by(items: tuple[Any, ...]) -> frozenset[str] | None:
    """The fields of the items that a digest shows, or None for no item."""
    if not items:
        return None
    return frozenset().union(*(type(i).model_fields for i in items)) - PROVENANCE


def tables_of(items: tuple[Any, ...]) -> frozenset[str]:
    """The tables that hold the types of the items."""
    return frozenset(TABLE_OF_TYPE[type(i)] for i in items if type(i) in TABLE_OF_TYPE)


def attributes_of(items: tuple[Any, ...]) -> frozenset[str]:
    """The attributes of the claims among the items."""
    return frozenset(i.attribute for i in items if isinstance(i, Claim))


def answer_actions_of(items: tuple[Any, ...]) -> frozenset[str]:
    """The actions of the answers and the runs among the items."""
    return frozenset(
        i.question.action if isinstance(i, Answer) else i.action
        for i in items
        if isinstance(i, Answer | DeterministicRun)
    )


def traced_collection(log: list[Call], original: Callable[..., Any]):
    def collection(name: str, items: Any) -> Any:
        held = tuple(items)
        call = Call(
            name,
            shown_by(held),
            tables_of(held),
            False,
            attributes_of(held),
            answer_actions_of(held),
        )
        log.append(call)
        return original(name, held)

    return collection


def traced_variables(log: list[Call], original: Callable[..., Any]):
    """`variables_read` builds its digest by hand, so the keys of the payload it
    hashes are the fields it shows."""

    def variables_read(snap: Snapshot) -> Any:
        shown: list[Any] = []
        real = common.sha256_json

        def spy(value: Any) -> str:
            shown.append(value)
            return real(value)

        with mock.patch.object(common, "sha256_json", spy):
            result = original(snap)
        keys = frozenset(key for item in shown[0] for key in item)
        held = tuple(find(snap, item["id"]) for item in shown[0])
        attributes = frozenset(
            item["attribute"] for item in shown[0] if "attribute" in item
        )
        log.append(Call(result[0], keys, tables_of(held), True, attributes))
        return result

    return variables_read


def package_modules() -> tuple[ModuleType, ...]:
    return tuple(
        module
        for name, module in sorted(sys.modules.items())
        if name.startswith("asago_stpa") and isinstance(module, ModuleType)
    )


@contextmanager
def traced(log: list[Call]) -> Iterator[None]:
    """Record every digest that `common.collection`, `common.variables_read` and
    `common.structure_variables_read` build.

    Each module binds those functions by name, so the context replaces every
    such name in the package for its duration.
    """
    wrappers = (
        (common.collection, traced_collection(log, common.collection)),
        (common.variables_read, traced_variables(log, common.variables_read)),
        (
            common.structure_variables_read,
            traced_variables(log, common.structure_variables_read),
        ),
    )
    with ExitStack() as stack:
        for module in package_modules():
            for attr, value in tuple(vars(module).items()):
                for original, wrapper in wrappers:
                    if value is original:
                        stack.enter_context(mock.patch.object(module, attr, wrapper))
        yield


@contextmanager
def traced_fields(log: list[tuple[str, str]]) -> Iterator[None]:
    """Record the (table, field) of every field a consequence offers to change on
    a record, including a field that already holds the value and so makes no
    edit. `revision_of` and `recited` both pass their fields through
    `common._altered`."""
    original = common._altered

    def altered(record: Any, changes: Any) -> Any:
        held = tuple(changes)
        log.extend((TABLE_OF_TYPE[type(record)], name) for name, _ in held)
        return original(record, held)

    with mock.patch.object(common, "_altered", altered):
        yield


# Reads.

# What a digest that no call traced may show: the ids of every record but the
# findings and the engine's own records, which the one such digest leaves out
# (the ids a locus may name).
UNTRACED_SOURCES = TABLE_NAMES - {"findings"} - UNMADE


def collection_read(name: str, calls: list[Call]) -> CollectionRead:
    """The fields the digest named `name` shows. A digest that never had an item
    to show gets every field of its table, or any field when it is no table."""
    seen = [c for c in calls if c.name == name]
    if not seen:
        return CollectionRead(
            name, frozenset({ANY}), name in TABLE_NAMES, UNTRACED_SOURCES, True, False
        )
    fields = frozenset().union(*(c.fields or frozenset() for c in seen))
    return CollectionRead(
        name=name,
        fields=fields or TABLE_FIELDS.get(name, frozenset({ANY})),
        table=name in TABLE_NAMES,
        sources=frozenset().union(*(c.sources for c in seen)),
        custom=any(c.custom for c in seen),
        attributes=frozenset().union(*(c.attributes for c in seen)),
    )


def pair_of(table_of: Callable[[str], str], pair: str) -> tuple[str, str]:
    """The (subject table, attribute) of a `<subject>|<attribute>` pair."""
    subject, attribute = pair.split("|", 1)
    return table_of(subject), attribute


def reads_of(
    index: Mapping[str, str],
    owners: Mapping[str, str],
    subjects: tuple[Subject, ...],
    calls: list[Call],
    context: frozenset[str] = frozenset(),
) -> Reads:
    """What the questions of `subjects` read, as `calls` shows their digests. An
    answer or run read by revision stands for the action that owns it, as does
    one inside a collection. The pair of a claim read names the table of its
    subject, and a context variable has its own (`context` holds their ids)."""

    def table_of(item: str) -> str:
        return index.get(item, INPUT)

    ids = {i for s in subjects for i, _ in s.deps.records}
    tables = {table_of(i) for i in ids} - UNMADE
    owned = {owners[i] for i in ids if i in owners}
    names = {n for s in subjects for n, _ in s.deps.collections}
    return Reads(
        records=frozenset(tables - {INPUT}),
        collections=tuple(collection_read(n, calls) for n in sorted(names)),
        claims=frozenset(
            pair_of(subject_table(table_of, context), p)
            for s in subjects
            for p in s.deps.claims
        ),
        subjects=len(subjects),
        answer_actions=frozenset(owned).union(*(c.answer_actions for c in calls)),
    )


def observe_reads(
    index: Mapping[str, str], snap: Snapshot, spec: ActionSpec
) -> tuple[Reads, tuple[Subject, ...]]:
    """The reads of one action on one snapshot, and the subjects it enumerates."""
    calls: list[Call] = []
    with traced(calls):
        subjects = spec.enumerate(snap)
    context = context_variables(snap)
    return reads_of(index, made_by_actions(snap), subjects, calls, context), subjects


# Writes.


def edited_pairs(
    snap: Snapshot, delta: CandidateDelta, table_of: Callable[[str], str]
) -> frozenset[tuple[str, str]]:
    """The (subject table, attribute) of each claim that an edit changes beyond
    its provenance."""
    held = {c.id: c for c in snap.claims}
    return frozenset(
        (table_of(held[e.id].subject), held[e.id].attribute)
        for e in delta.edits
        if e.id in held and any(name != "derived_from" for name, _ in e.fields)
    )


def delta_writes(snap: Snapshot, index: Mapping[str, str], replay: "Replay") -> Writes:
    """What one delta writes, by table, field and claim pair, with the fields its
    consequence offered to change."""
    delta = replay.delta
    handles = {n.record.id: TABLE_OF_TYPE[type(n.record)] for n in delta.new}
    handles |= {c.id: "claims" for c in delta.claims}

    def table_of(item: str) -> str:
        return handles.get(item) or index.get(item, INPUT)

    made = [n.record for n in delta.new]
    claims = (*delta.claims, *(r for r in made if isinstance(r, Claim)))
    subject_of = subject_table(table_of, context_made(snap, replay))
    made_pairs = {(subject_of(c.subject), c.attribute) for c in claims}
    pairs = made_pairs | edited_pairs(snap, delta, subject_of)
    pairs |= {pair_of(subject_of, p) for p in delta.change.claim_pairs}
    created = {TABLE_OF_TYPE[type(r)] for r in made}
    created |= {"claims"} if delta.claims else set()
    created |= {"findings"} if delta.findings else set()
    created |= {"answers"} if delta.answers else set()
    created |= {"deterministic_runs"} if delta.runs else set()
    return Writes(
        creates=frozenset(created),
        edits=replay.candidates
        | frozenset(
            (table_of(e.id), name) for e in delta.edits for name, _ in e.fields
        ),
        claims=frozenset(pairs),
        made_claims=frozenset(made_pairs),
        touched_records=frozenset(table_of(i) for i in delta.change.records) - {INPUT},
        touched_collections=delta.change.collections,
        retired=frozenset(table_of(i) for i in delta.change.retired) - {INPUT},
    )


def context_made(snap: Snapshot, replay: "Replay") -> frozenset[str]:
    """The context variables the snapshot holds, and those the replayed delta
    makes when the action is the one that makes them."""
    new = (
        (n.record for n in replay.delta.new)
        if replay.spec.name == (common.CONTEXT_ACTION)
        else ()
    )
    return context_variables(snap) | {r.id for r in new if isinstance(r, Variable)}


@dataclass(frozen=True)
class Replay:
    """One consequence run again on the finished snapshot: the action, the
    question, the delta it makes and the fields it offered to change."""

    spec: ActionSpec
    key: QuestionKey
    delta: CandidateDelta
    candidates: frozenset[tuple[str, str]]


def answer_replay(
    snap: Snapshot, spec: ActionSpec, subject: Subject, answer: Answer
) -> Replay:
    """The replay of a recorded answer: the consequence, with its handles and the
    answer record the engine adds."""
    content = spec.answer.content.model_validate_json(answer.payload_json)
    offered: list[tuple[str, str]] = []
    with traced_fields(offered):
        raw = core._unheld(snap, spec.consequence(snap, subject, content))
    shifted, handle = core._shifted(snap, raw, 0)
    request = SimpleNamespace(prepared=SimpleNamespace(request_id="probe"))
    record = core._answer_record(
        request, answer.question, content, handle, core._edit_refs(shifted.edits)
    )
    delta = shifted.model_copy(update={"answers": (record,)})
    return Replay(spec, answer.question, delta, frozenset(offered))


def run_replay(snap: Snapshot, spec: ActionSpec, subject: Subject) -> Replay:
    """The replay of one subject of a deterministic action, as the engine builds
    its delta."""
    offered: list[tuple[str, str]] = []
    with traced_fields(offered):
        delta = core._unheld(snap, spec.consequence(snap, subject))
    key = QuestionKey(action=spec.name, subject=subject.key, scope=subject.scope)
    return Replay(spec, key, delta, frozenset(offered))


# What the snapshot says about who made its records.


def made_by_actions(snap: Snapshot) -> dict[str, str]:
    """The action of each answer and each run, by id."""
    return {
        **{a.id: a.question.action for a in snap.answers},
        **{r.id: r.action for r in snap.deterministic_runs},
    }


def provenance_writes(
    snap: Snapshot, index: Mapping[str, str]
) -> dict[str, list[Writes]]:
    """What each action made, as the records say. A record that no edit ever
    changed (revision 0) cites the answer or run that made it, so the action of
    that answer or run created the record, and the claim pair of a claim."""
    actions = made_by_actions(snap)
    context = context_variables(snap)
    found: dict[str, list[Writes]] = {}
    for name, _ in TABLES:
        if name in UNMADE:
            continue
        for record in getattr(snap, name):
            if record.rev:
                continue
            for action in {
                actions[r.ref] for r in record.derived_from if r.ref in actions
            }:
                found.setdefault(action, []).append(
                    record_writes(index, name, record, context)
                )
    return found


def record_writes(
    index: Mapping[str, str],
    table: str,
    record: Any,
    context: frozenset[str] = frozenset(),
) -> Writes:
    """The writes that making one record amounts to."""
    if not isinstance(record, Claim):
        return Writes(creates=frozenset({table}))
    subject_of = subject_table(lambda item: index.get(item, INPUT), context)
    pair = frozenset({(subject_of(record.subject), record.attribute)})
    return Writes(creates=frozenset({table}), claims=pair, made_claims=pair)
