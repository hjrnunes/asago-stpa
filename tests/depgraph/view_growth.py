"""How each question's rendered view grows with the record tables.

A view that lists a whole table for every child of a request grows with
children x records. Live models inflate some tables far beyond the scripted
cases (217 control actions against 6 recorded, 274 variables of which 232
repeat a name), so a view that lists such a table unscoped makes a request grow
quadratically. This module finds those views from the code and the recorded
cases, and `tests/conformance/test_view_growth.py` fails on one that
`tests/conformance/view_growth_allowlist.toml` does not list.

The probe
---------

1. Samples. For each judgement action, it enumerates the subjects on each of
   the three recorded cases and takes the first child and the child with the
   largest view (every extension of the family requested). A sample is one such
   child of one case.
2. Clones. For each table T it builds a snapshot in which every record of T
   appears `FACTOR` times (the record and `FACTOR - 1` clones with the id
   `<id>~x<n>`; the clones keep every other field, references included, so a
   clone looks like a live model's duplicate of a record about the same
   subject). It renders the same children again, without enumerating again, and
   compares the JSON length of every field with the baseline. A field is every
   top-level field of the view and every list at any depth, named by a dotted
   path with `[]` for the items of a list (`responsibilities[].links`). The
   lengths of a nested list add up over the items of its parent. A field
   *scales* with T when its length rises by more than `GROWTH - 1` (25%) or
   when it shows the id of a clone: a list that holds several tables, such as
   the whole control structure, rises by less than a quarter when one table
   triples, yet it lists the clones.
3. Dangling clones. A field that scales may list T because the records relate
   to the subject of the child (FILTERED) or because it lists the whole table
   (UNFILTERED). To tell the two apart, the probe builds the snapshot again
   with clones whose every string, at any depth, that equals the id of a record
   of the snapshot or of an input risk is `ZZ-0`, which names no record. The
   clone then relates to nothing. A field that still grows lists T without
   relating it to the subject: UNFILTERED. A field that stops growing is
   FILTERED. The substitution walks the clone with `model_copy` and never
   validates, so it needs no id syntax.
4. Requests. For each family, the real request (`core.prepare` over a
   `WorkItem` that `core.batches` makes from the open questions of the family,
   at most `batch_child_cap` children each) with the largest user prompt over
   the cases, at baseline and with tables tripled. Sizes are characters of the
   system and user prompts; the token estimate is characters / 4, a rule of
   thumb.

Tables. The probe covers every table of the snapshot, ledger tables included
(`answers`, `deterministic_runs`, `findings`): no view reads them today, and
the probe is how a view that starts to would fail the test. `spans` and
`tool_elements` are input tables; the probe keeps them so the allowlist records
that their growth is benign (the use case and the tool catalog bound them)
instead of assuming it. The pseudo table `input_risks` clones the risk cards of
the input, which `snapshot.input` holds outside any table.

Limits.

- A clone is a duplicate of a record about the same subject, which is the shape
  of a live model's repeat. One table grows at a time, and a clone refers to
  the originals, never to another clone. A view that reaches a record only
  through a chain of records that all grow (a control action that a clone of
  its control flow carries, a responsibility that a clone of its allocation
  holds) therefore shows no growth: the probe understates such views.
- The dangling variant replaces ids only. A relation through a name (a tool
  name, a document id) survives it, so the probe may call UNFILTERED a field
  that the name scopes, such as the arguments of one tool.
- The children stay the same. When a live model also makes more children,
  every UNFILTERED field multiplies the request once more.
- A ratio against an empty list is large and means little; read the clone
  count beside it.
"""

import json
import sys
import tomllib
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from functools import cache, partial
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from asago_stpa.core import PreparedRequest, WorkItem, batches, prepare
from asago_stpa.logic.current import live_snapshot
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.model.base import Frozen, Record
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.ledger import Budgets, Question, QuestionKey
from asago_stpa.model.snapshot import TABLES, Snapshot, all_records
from asago_stpa.views.project import EXTENSIONS, _identity, _project

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = ROOT / "tests" / "conformance" / "view_growth_allowlist.toml"
CASES = ("payments-tools", "payments-sparse", "klarna-degraded")

# Each record of a table appears this many times in an inflated snapshot.
FACTOR = 3
# A field scales with a table when its length rises by more than this share, or
# when it shows a clone of a record of the table.
GROWTH = 1.25
# What the id of a clone holds, so a view that lists a clone shows it.
CLONE_MARK = "~x"
# The id that names no record.
DANGLING = "ZZ-0"
# Tables that `snapshot.input` holds outside `TABLES`.
PSEUDO_TABLES = ("input_risks",)
CHILD_CAP = Budgets().batch_child_cap


# Measuring a view.


class FieldSize(Frozen):
    """The JSON length of one field of a view, its item count for a list, and the
    number of clone ids the field shows."""

    path: str
    chars: int
    items: int | None
    clones: int = 0


def _field(path: str, value: Any, items: int | None) -> FieldSize:
    text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return FieldSize(
        path=path, chars=len(text), items=items, clones=text.count(CLONE_MARK)
    )


def _below(value: Any, path: str) -> Iterator[FieldSize]:
    if isinstance(value, dict):
        for name, part in value.items():
            yield from _visit(part, f"{path}.{name}", False)
    elif isinstance(value, list):
        for item in value:
            yield from _below(item, f"{path}[]")


def _visit(value: Any, path: str, top: bool) -> Iterator[FieldSize]:
    if isinstance(value, list):
        yield _field(path, value, len(value))
    elif top:
        yield _field(path, value, None)
    yield from _below(value, path)


def _plus(a: FieldSize, b: FieldSize) -> FieldSize:
    items = None if a.items is None or b.items is None else a.items + b.items
    return FieldSize(
        path=a.path, chars=a.chars + b.chars, items=items, clones=a.clones + b.clones
    )


def _merged(parts: Iterable[FieldSize]) -> tuple[FieldSize, ...]:
    totals: dict[str, FieldSize] = {}
    for part in parts:
        held = totals.get(part.path)
        totals[part.path] = part if held is None else _plus(held, part)
    return tuple(totals.values())


def measure(view: BaseModel) -> tuple[FieldSize, ...]:
    """The size of every top-level field of `view` and of every list below it,
    in the order of the fields. A nested list adds up over the items of its
    parent."""
    dumped = view.model_dump(mode="json")
    return _merged(s for name, part in dumped.items() for s in _visit(part, name, True))


def sizes(view: BaseModel) -> dict[str, FieldSize]:
    return {f.path: f for f in measure(view)}


class Growth(Frozen):
    """How a field changed: its length over the baseline length, and the clone
    ids it shows beyond the baseline."""

    ratio: float
    clones: int


def exceeds(ratio: float) -> bool:
    """Whether a field that became `ratio` times as long grew more than `GROWTH`."""
    return ratio > GROWTH


def grew(growth: Growth) -> bool:
    """Whether a field scales with the table: it grew more than `GROWTH`, or it
    lists a clone. The second test finds a list of several tables, whose length
    one table moves by less than a quarter."""
    return exceeds(growth.ratio) or growth.clones > 0


def _growth(held: FieldSize | None, grown: FieldSize) -> Growth:
    base = held or FieldSize(path=grown.path, chars=0, items=None)
    return Growth(
        ratio=grown.chars / max(base.chars, 1), clones=grown.clones - base.clones
    )


def growths(
    base: dict[str, FieldSize], grown: dict[str, FieldSize]
) -> dict[str, Growth]:
    """The growth of each field of `grown` over the field of `base`; a field
    `base` lacks counts from one character."""
    return {path: _growth(base.get(path), size) for path, size in grown.items()}


# Inflating a snapshot.


def probe_tables() -> tuple[str, ...]:
    return (*(name for name, _ in TABLES), *PSEUDO_TABLES)


def _ids(snap: Snapshot) -> frozenset[str]:
    return frozenset(r.id for r in all_records(snap)) | {
        card.risk_id for card in snap.input.risks
    }


def _remap(value: Any, ids: frozenset[str]) -> Any:
    """`value` with every string that is one of `ids` replaced by `DANGLING`, at
    any depth of tuples, sets and models."""
    if isinstance(value, str):
        return DANGLING if value in ids else value
    if isinstance(value, tuple):
        return tuple(_remap(v, ids) for v in value)
    if isinstance(value, frozenset):
        return frozenset(_remap(v, ids) for v in value)
    if isinstance(value, BaseModel):
        parts = {
            name: _remap(getattr(value, name), ids) for name in type(value).model_fields
        }
        return value.model_copy(update=parts)
    return value


def _clone(record: Record, number: int, ids: frozenset[str]) -> Record:
    clone = record.model_copy(update={"id": f"{record.id}~x{number}"})
    return _remap(clone, ids) if ids else clone


def _inflated_risks(snap: Snapshot) -> Snapshot:
    risks = snap.input.risks
    extra = tuple(
        card.model_copy(update={"risk_id": f"{card.risk_id}~x{n}"})
        for n in range(1, FACTOR)
        for card in risks
    )
    held = snap.input.model_copy(update={"risks": (*risks, *extra)})
    return snap.model_copy(update={"input": held})


def inflate(snap: Snapshot, table: str, dangling: bool = False) -> Snapshot:
    """`snap` with every record of `table` `FACTOR` times: the records, then
    clones with the ids `<id>~x<n>`. A clone keeps every other field. With
    `dangling`, each string of a clone that is the id of a record of `snap`, or
    of an input risk, becomes `DANGLING`, so the clone refers to nothing."""
    if table == "input_risks":
        return _inflated_risks(snap)
    held = getattr(snap, table)
    ids = _ids(snap) if dangling else frozenset()
    extra = tuple(_clone(r, n, ids) for n in range(1, FACTOR) for r in held)
    return snap.model_copy(update={table: (*held, *extra)})


# The probe.

Render = Callable[[Snapshot], BaseModel]
Renders = tuple[tuple[str, Render], ...]
Variant = Literal["clones", "dangling"]


class Failure(Frozen):
    """A view that raised on an inflated snapshot."""

    label: str
    table: str
    variant: Variant
    error: str


class Row(Frozen):
    """A field that scales with a table: its largest growth over the children,
    and the growth it keeps with dangling clones (None when the dangling
    variant failed)."""

    label: str
    field: str
    table: str
    growth: Growth
    dangling: Growth | None

    @property
    def ratio(self) -> float:
        return self.growth.ratio

    @property
    def unfiltered(self) -> bool:
        return self.dangling is not None and grew(self.dangling)


class Probe(Frozen):
    rows: tuple[Row, ...]
    failures: tuple[Failure, ...]


Outcome = tuple[dict[str, Growth], Failure | None]
Bases = tuple[dict[str, FieldSize], ...]


def _outcome(
    variant: Snapshot,
    base: dict[str, FieldSize],
    named: tuple[str, Render],
    table: str,
    kind: Variant,
) -> Outcome:
    label, render = named
    try:
        return growths(base, sizes(render(variant))), None
    except Exception as error:  # a view that raises is reported, never hidden
        found = Failure(
            label=label,
            table=table,
            variant=kind,
            error=f"{type(error).__name__}: {error}",
        )
        return {}, found


def _outcomes(
    variant: Snapshot,
    renders: Renders,
    bases: Bases,
    table: str,
    kind: Variant,
) -> tuple[Outcome, ...]:
    return tuple(
        _outcome(variant, base, named, table, kind)
        for named, base in zip(renders, bases, strict=True)
    )


def _scales(outcomes: tuple[Outcome, ...]) -> bool:
    return any(grew(g) for found, _ in outcomes for g in found.values())


_STILL = Growth(ratio=1.0, clones=0)


def _rows(
    renders: Renders,
    table: str,
    grown: tuple[Outcome, ...],
    dangled: tuple[Outcome, ...],
) -> Iterator[Row]:
    for (label, _), (clones, _), (kept, failed) in zip(
        renders, grown, dangled, strict=True
    ):
        for path, growth in clones.items():
            if grew(growth):
                still = None if failed else kept.get(path, _STILL)
                yield Row(
                    label=label, field=path, table=table, growth=growth, dangling=still
                )


def _probe_table(snap: Snapshot, renders: Renders, bases: Bases, table: str) -> Probe:
    grown = _outcomes(inflate(snap, table), renders, bases, table, "clones")
    failures = [f for _, f in grown if f]
    if not _scales(grown):
        return Probe(rows=(), failures=tuple(failures))
    dangled = _outcomes(inflate(snap, table, True), renders, bases, table, "dangling")
    failures += [f for _, f in dangled if f]
    rows = tuple(_rows(renders, table, grown, dangled))
    return Probe(rows=rows, failures=tuple(failures))


def probe(snap: Snapshot, renders: Renders, tables: Iterable[str]) -> Probe:
    """The fields of the views `renders` make on `snap` that scale with each of
    `tables`. Each render names its view (a family) and makes it on a snapshot;
    the probe renders it on `snap` and on the snapshots `inflate` makes."""
    bases = tuple(sizes(render(snap)) for _, render in renders)
    found = tuple(_probe_table(snap, renders, bases, t) for t in tables)
    return Probe(
        rows=tuple(r for p in found for r in p.rows),
        failures=tuple(f for p in found for f in p.failures),
    )


def merge(rows: Iterable[Row]) -> tuple[Row, ...]:
    """One row per (label, field, table) with the largest ratios, in the order
    of first appearance."""
    held: dict[tuple[str, str, str], Row] = {}
    for row in rows:
        key = (row.label, row.field, row.table)
        held[key] = row if key not in held else _larger(held[key], row)
    return tuple(held.values())


def _wider(parts: Iterable[Growth]) -> Growth:
    held = tuple(parts)
    return Growth(ratio=max(g.ratio for g in held), clones=max(g.clones for g in held))


def _larger(a: Row, b: Row) -> Row:
    kept = [d for d in (a.dangling, b.dangling) if d is not None]
    return a.model_copy(
        update={
            "growth": _wider((a.growth, b.growth)),
            "dangling": _wider(kept) if kept else None,
        }
    )


def _inside(field: str, outer: str) -> bool:
    return field.startswith((f"{outer}[]", f"{outer}."))


def collapse(rows: Iterable[Row]) -> tuple[Row, ...]:
    """The rows without those that an enclosing field of the same label and table
    already explains: a list below a field that scales with the table, when the
    enclosing field is UNFILTERED or the list is FILTERED."""
    held = tuple(rows)

    def explained(row: Row) -> bool:
        return any(
            o.label == row.label
            and o.table == row.table
            and _inside(row.field, o.field)
            and (o.unfiltered or not row.unfiltered)
            for o in held
        )

    return tuple(r for r in held if not explained(r))


# The recorded cases and their samples.


@cache
def snapshots() -> tuple[tuple[str, Snapshot], ...]:
    """The final snapshot of each recorded case, read from its bundle."""
    return tuple(
        (name, AnalysisBundle.model_validate_json(_bundle(name).read_bytes()).snapshot)
        for name in CASES
    )


def _bundle(name: str) -> Path:
    return ROOT / "tests" / "cases" / name / "analysis.json"


def view_of(
    snap: Snapshot, family: str, key: QuestionKey, extensions: frozenset[str]
) -> BaseModel:
    """The view of one question with every id as its own alias."""
    return _project(live_snapshot(snap), family, key, extensions, _identity)


def all_extensions(family: str) -> frozenset[str]:
    return frozenset(dict(EXTENSIONS)[family])


class Candidate(Frozen):
    case: str
    family: str
    action: str
    key: QuestionKey
    chars: int


class Sample(Frozen):
    """One child whose view the probe follows, with its baseline sizes: the
    JSON length of the view with no extension and with every extension, and the
    fields of the second."""

    case: str
    family: str
    action: str
    key: QuestionKey
    pick: Literal["first", "largest", "first and largest"]
    plain: int
    full: int
    fields: tuple[FieldSize, ...]


def _asked_actions() -> tuple[tuple[str, str], ...]:
    """The (family, action) pairs of the judgement actions, in method order."""
    return tuple((s.family, s.name) for s in ACTION_SPECS if s.family)


def candidates(case: str, snap: Snapshot) -> tuple[Candidate, ...]:
    """Every child of the judgement actions on `snap`, with the length of its
    view with every extension. A subject another action asks later is no child."""
    found = []
    for family, action in _asked_actions():
        for subject in by_name(action).enumerate(snap):
            if subject.scheduled_into is None:
                key = QuestionKey(
                    action=action, subject=subject.key, scope=subject.scope
                )
                view = view_of(snap, family, key, all_extensions(family))
                found.append(
                    Candidate(
                        case=case,
                        family=family,
                        action=action,
                        key=key,
                        chars=len(view.model_dump_json()),
                    )
                )
    return tuple(found)


def _sample(found: dict[str, Snapshot], c: Candidate, pick: str) -> Sample:
    snap = found[c.case]
    full = view_of(snap, c.family, c.key, all_extensions(c.family))
    plain = view_of(snap, c.family, c.key, frozenset())
    return Sample(
        case=c.case,
        family=c.family,
        action=c.action,
        key=c.key,
        pick=pick,  # type: ignore[arg-type]
        plain=len(plain.model_dump_json()),
        full=len(full.model_dump_json()),
        fields=measure(full),
    )


def choose(
    found: dict[str, Snapshot], cands: Iterable[Candidate]
) -> tuple[Sample, ...]:
    """For each action, its first child and its child with the largest view over
    the cases; one sample when they are the same child."""
    by_action: dict[str, list[Candidate]] = defaultdict(list)
    for c in cands:
        by_action[c.action].append(c)
    samples = []
    for held in by_action.values():
        first, largest = held[0], max(held, key=lambda c: c.chars)
        if first == largest:
            samples.append(_sample(found, first, "first and largest"))
        else:
            samples += [
                _sample(found, first, "first"),
                _sample(found, largest, "largest"),
            ]
    return tuple(samples)


@cache
def samples() -> tuple[Sample, ...]:
    held = dict(snapshots())
    return choose(
        held, (c for name, snap in held.items() for c in candidates(name, snap))
    )


def renders_of(case: str, chosen: Iterable[Sample]) -> Renders:
    """The renders of the samples of one case, named by family. Each renders the
    same child, with every extension, on the snapshot it is given."""
    return tuple(
        (
            s.family,
            partial(
                view_of, family=s.family, key=s.key, extensions=all_extensions(s.family)
            ),
        )
        for s in chosen
        if s.case == case
    )


# The audit over the cases.


class Audit(Frozen):
    rows: tuple[Row, ...]
    failures: tuple[Failure, ...]


@cache
def audit() -> Audit:
    """Every field of every family that scales with a table, over the cases."""
    chosen = samples()
    probes = tuple(
        probe(snap, renders_of(name, chosen), probe_tables())
        for name, snap in snapshots()
    )
    rows = collapse(merge(r for p in probes for r in p.rows))
    failures = dict.fromkeys(f for p in probes for f in p.failures)
    return Audit(rows=rows, failures=tuple(failures))


# The allowlist.


class Entry(Frozen):
    """One allowed UNFILTERED growth. `status` is `benign` (a method rule or
    the input bounds the table) or `hazard` (a live model inflates the table);
    a hazard names its `fix`."""

    family: str
    field: str
    table: str
    reason: str
    status: str
    fix: str = ""


def load_allowlist(path: Path = ALLOWLIST) -> tuple[Entry, ...]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return tuple(Entry(**item) for item in data.get("entry", ()))


def _where(item: Row | Entry) -> tuple[str, str, str]:
    label = item.label if isinstance(item, Row) else item.family
    return (label, item.field, item.table)


def unlisted(rows: Iterable[Row], entries: Iterable[Entry]) -> tuple[Row, ...]:
    """The UNFILTERED rows that no entry lists."""
    listed = {_where(e) for e in entries}
    return tuple(r for r in rows if r.unfiltered and _where(r) not in listed)


def stale(rows: Iterable[Row], entries: Iterable[Entry]) -> tuple[Entry, ...]:
    """The entries that match no UNFILTERED row."""
    live = {_where(r) for r in rows if r.unfiltered}
    return tuple(e for e in entries if _where(e) not in live)


def entry_problems(entries: Iterable[Entry]) -> tuple[str, ...]:
    """What is wrong with the entries themselves: a blank reason, a status that
    is neither `benign` nor `hazard`, a hazard without a fix, a repeat."""
    found: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for e in entries:
        name = "/".join(_where(e))
        found += [f"{name}: {p}" for p in _entry_faults(e)]
        found += [f"{name}: listed twice"] if _where(e) in seen else []
        seen.add(_where(e))
    return tuple(found)


def _entry_faults(entry: Entry) -> Iterator[str]:
    if not entry.reason.strip():
        yield "blank reason"
    if entry.status not in ("benign", "hazard"):
        yield f"status {entry.status!r} is neither benign nor hazard"
    if entry.status == "hazard" and not entry.fix.strip():
        yield "a hazard names a fix"


# The tables that live runs made far larger than the scripted cases: 48 entities
# and responsibilities against 9 and 17, 274 variables, 217 control actions
# against 6.
LIVE_INFLATED = (
    "entities",
    "responsibilities",
    "variables",
    "beliefs",
    "control_actions",
    "claims",
)


def inflated_tables(entries: Iterable[Entry]) -> tuple[str, ...]:
    """The tables a live model inflates: those of `LIVE_INFLATED` and those of
    the hazard entries, in table order."""
    named = {e.table for e in entries if e.status == "hazard"} | set(LIVE_INFLATED)
    return tuple(t for t in probe_tables() if t in named)


# Requests.


class RequestSize(Frozen):
    """The prompts of one request, in characters."""

    family: str
    case: str
    children: int
    user: int
    system: int

    @property
    def tokens(self) -> int:
        """Rule of thumb: four characters to a token."""
        return (self.user + self.system) // 4


class Worst(Frozen):
    """The request of a family with the largest user prompt over the cases."""

    item: WorkItem
    size: RequestSize


def open_snapshot(snap: Snapshot, family: str) -> Snapshot:
    """`snap` whose questions are one open question for each child of the family
    that an action asks."""
    held = next(f for f in FAMILIES if f.name == family)
    rows = tuple(
        Question(
            key=QuestionKey(action=name, subject=s.key, scope=s.scope),
            status="open",
            deps=s.deps,
            subjects=s.subjects,
            template_hash="t" * 8,
        )
        for name in held.actions
        for s in by_name(name).enumerate(snap)
        if s.scheduled_into is None
    )
    return snap.model_copy(update={"questions": rows})


def _sized(case: str, item: WorkItem, prepared: PreparedRequest) -> RequestSize:
    return RequestSize(
        family=prepared.family,
        case=case,
        children=len(item.children),
        user=len(prepared.user),
        system=len(prepared.system),
    )


def _worst_in(case: str, snap: Snapshot, family: str) -> Worst | None:
    opened = open_snapshot(snap, family)
    sizes = [
        Worst(item=item, size=_sized(case, item, prepare(opened, item)))
        for item in batches(opened, opened.questions, CHILD_CAP)
    ]
    return max(sizes, key=lambda w: w.size.user, default=None)


@cache
def worst_requests() -> tuple[Worst, ...]:
    """For each family with children, its request with the largest user prompt
    over the cases, at baseline."""
    found = [
        _worst_in(case, snap, family.name)
        for family in FAMILIES
        for case, snap in snapshots()
    ]
    best: dict[str, Worst] = {}
    for w in (w for w in found if w):
        held = best.get(w.size.family)
        best[w.size.family] = (
            w if held is None or w.size.user > held.size.user else held
        )
    return tuple(best[f.name] for f in FAMILIES if f.name in best)


class Tripled(Frozen):
    """The worst request of a family with tables inflated, or the error."""

    family: str
    tables: tuple[str, ...]
    size: RequestSize | None
    error: str = ""


def tripled(worst: Worst, tables: tuple[str, ...]) -> Tripled:
    """The request of `worst` prepared again on its case with each of `tables`
    inflated, one after the other."""
    size = worst.size
    snap = open_snapshot(dict(snapshots())[size.case], size.family)
    try:
        for table in tables:
            snap = inflate(snap, table)
        return Tripled(
            family=size.family,
            tables=tables,
            size=_sized(size.case, worst.item, prepare(snap, worst.item)),
        )
    except Exception as error:  # a request that fails to prepare is reported
        found = f"{type(error).__name__}: {error}"
        return Tripled(family=size.family, tables=tables, size=None, error=found)


# Request ceilings.

# A request whose user prompt is longer than this must have a ceiling in the
# allowlist file. 60,000 characters are about 15,000 tokens, a tenth of the
# 150,000 tokens that the live runs showed one request can reach.
TARGET_CHARS = 60_000


class Ceiling(Frozen):
    """A family whose worst request exceeds `TARGET_CHARS` today, and the length
    the request may not exceed."""

    family: str
    chars: int
    reason: str


def load_ceilings(path: Path = ALLOWLIST) -> tuple[Ceiling, ...]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return tuple(Ceiling(**item) for item in data.get("ceiling", ()))


def _request_faults(user: int, ceiling: Ceiling | None) -> Iterator[str]:
    if ceiling is None:
        if user > TARGET_CHARS:
            yield f"{user} chars exceed {TARGET_CHARS} and no ceiling lists the family"
        return
    if user > ceiling.chars:
        yield f"{user} chars exceed the ceiling {ceiling.chars}"
    if user <= TARGET_CHARS:
        yield f"the ceiling is stale: {user} chars no longer exceed {TARGET_CHARS}"
    if not ceiling.reason.strip():
        yield "blank reason"


def request_problems(
    worst: Iterable[Worst], ceilings: Iterable[Ceiling]
) -> tuple[str, ...]:
    """What is wrong with the baseline requests against the ceilings: a request
    over `TARGET_CHARS` without a ceiling, a request over its ceiling, a ceiling
    that no request needs, a blank reason, a family that does not exist."""
    held = {c.family: c for c in ceilings}
    seen = {w.size.family for w in worst}
    found = [
        f"{name}: names no family with children" for name in held if name not in seen
    ]
    for w in worst:
        family = w.size.family
        found += [
            f"{family}: {p}" for p in _request_faults(w.size.user, held.get(family))
        ]
    return tuple(found)


# The report.


def _ratio(value: float) -> str:
    return f"{value:.1f}x" if value < 10 else ">10x"


def _cell(row: Row) -> str:
    kind = "UNFILTERED" if row.unfiltered else "FILTERED"
    return f"{row.table} {_ratio(row.ratio)} {kind}"


def _table(head: tuple[str, ...], lines: Iterable[tuple[str, ...]]) -> str:
    rule = tuple("---" for _ in head)
    return "\n".join("| " + " | ".join(r) + " |" for r in (head, rule, *lines))


def _view_lines() -> Iterator[tuple[str, ...]]:
    found = samples()
    for w in worst_requests():
        s = w.size
        mine = [x for x in found if x.family == s.family]
        yield (
            f"`{s.family}`",
            s.case,
            str(s.children),
            str(max(x.plain for x in mine)),
            str(max(x.full for x in mine)),
            str(s.user),
            str(s.user // s.children),
            str(s.system),
            str(s.tokens),
        )


def _field_lines(rows: tuple[Row, ...]) -> Iterator[tuple[str, ...]]:
    held: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for row in rows:
        held[(row.label, row.field)].append(row)
    for (label, field), mine in held.items():
        yield (f"`{label}`", f"`{field}`", "; ".join(_cell(r) for r in mine))


def _moved(w: Worst, tables: tuple[str, ...]) -> str:
    """The user prompt of `w` with `tables` tripled, over its baseline."""
    result = tripled(w, tables)
    if result.size is None:
        return f"failed ({result.error})"
    return f"{result.size.user} ({_ratio(result.size.user / w.size.user)})"


def _each_table(w: Worst, tables: Iterable[str]) -> str:
    """The tables whose tripling lengthens the user prompt of `w` by more than
    10%, with the ratio."""
    found = []
    for table in tables:
        result = tripled(w, (table,))
        ratio = None if result.size is None else result.size.user / w.size.user
        if ratio is None:
            found.append(f"{table} failed ({result.error})")
        elif ratio > 1.1:
            found.append(f"{table} {_ratio(ratio)}")
    return "; ".join(found) or "none"


def _tripled_lines(hazards: tuple[str, ...]) -> Iterator[tuple[str, ...]]:
    rows = audit().rows
    for w in worst_requests():
        mine = dict.fromkeys(r.table for r in rows if r.label == w.size.family)
        yield (
            f"`{w.size.family}`",
            str(w.size.user),
            _moved(w, hazards),
            _each_table(w, mine),
        )


def report(entries: tuple[Entry, ...] | None = None) -> str:
    """The audit as Markdown tables, the same text on every run."""
    hazards = inflated_tables(load_allowlist() if entries is None else entries)
    found = audit()
    request_head = (
        "family",
        "case",
        "children",
        "view chars",
        "view chars +ext",
        "user chars",
        "user chars per child",
        "system chars",
        "tokens (chars/4)",
    )
    tripled_head = (
        "family",
        "baseline user chars",
        "inflated tables tripled",
        "tables whose tripling adds more than 10%",
    )
    parts = [
        "### Worst request of each family at baseline",
        _table(request_head, _view_lines()),
        f"### Fields that scale with a table (each table tripled, x{FACTOR})",
        _table(("family", "field", "scales with"), _field_lines(found.rows)),
        "### Worst request with tables tripled",
        f"Inflated tables tripled together: {', '.join(hazards)}. The children stay"
        " the same; if the children grow with the table, a request grows by"
        " another factor for every UNFILTERED field.",
        _table(tripled_head, _tripled_lines(hazards)),
    ]
    if found.failures:
        parts += ["### Failures", *(f"- {f.model_dump_json()}" for f in found.failures)]
    return "\n\n".join(parts) + "\n"


if __name__ == "__main__":
    sys.stdout.write(report())
