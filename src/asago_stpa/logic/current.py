"""What stands in a snapshot when a record replaces another.

A new context table does not edit the table before it. The older table, the
judgements on it and what the method derived from them stay in the snapshot as
history. The latest table of an action is its current table, and a judgement
stands while its table does. A check, a derivation and a view read the records
that stand and nothing else.

A record that cites no judgement stands, and so does a judgement that names a
table the snapshot does not hold.
"""

from collections.abc import Iterable, Iterator
from typing import Protocol

from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.ucas import (
    UCA,
    ContextTable,
    ControlConflict,
    FunctionJudgement,
    RegionJudgement,
)


class _OfAction(Protocol):
    @property
    def action(self) -> str: ...


def latest[R: _OfAction](records: Iterable[R], action_id: str) -> R | None:
    """The newest record of the action, or None. Records keep the order they were
    added in, so the last one is the newest."""
    held = [record for record in records if record.action == action_id]
    return held[-1] if held else None


def current_table(snap: Snapshot, action_id: str) -> ContextTable | None:
    """The latest context table of the action, or None."""
    return latest(snap.context_tables, action_id)


def _replaced_tables(snap: Snapshot) -> frozenset[str]:
    """The ids of the tables that a later table of their action replaced."""
    newest = {table.action: table.id for table in snap.context_tables}
    return frozenset(t.id for t in snap.context_tables if newest[t.action] != t.id)


def current_region_judgements(snap: Snapshot) -> tuple[RegionJudgement, ...]:
    """The region judgements that stand: those of a table no later table of its
    action replaced."""
    replaced = _replaced_tables(snap)
    return tuple(j for j in snap.region_judgements if j.table not in replaced)


def current_function_judgements(snap: Snapshot) -> tuple[FunctionJudgement, ...]:
    """The function judgements that stand, as the region judgements do."""
    replaced = _replaced_tables(snap)
    return tuple(j for j in snap.function_judgements if j.table not in replaced)


def judgements_on(snap: Snapshot, table: ContextTable) -> tuple[RegionJudgement, ...]:
    """The region judgements of the table that stand."""
    return tuple(j for j in current_region_judgements(snap) if j.table == table.id)


def needs_on(snap: Snapshot, table: ContextTable) -> tuple[FunctionJudgement, ...]:
    """The function judgements of the table that stand."""
    return tuple(j for j in current_function_judgements(snap) if j.table == table.id)


def _history(snap: Snapshot) -> frozenset[str]:
    """The ids of the tables that a later table replaced and of the judgements
    that no longer stand."""
    standing = {
        j.id
        for j in (*current_region_judgements(snap), *current_function_judgements(snap))
    }
    judged = {j.id for j in (*snap.region_judgements, *snap.function_judgements)}
    return _replaced_tables(snap) | (judged - standing)


def current_ucas(snap: Snapshot) -> tuple[UCA, ...]:
    """The unsafe control actions derived from judgements that stand."""
    history = _history(snap)
    return tuple(u for u in snap.ucas if history.isdisjoint(u.from_judgements))


def _read_by(
    conflict: ControlConflict, runs: dict[str, DeterministicRun]
) -> Iterator[str]:
    """The ids of the records read by the run that found the conflict."""
    for cited in conflict.derived_from:
        run = runs.get(cited.ref) if cited.kind == "deterministic" else None
        if run is not None:
            yield from (record for record, _ in run.deps.records)


def current_conflicts(snap: Snapshot) -> tuple[ControlConflict, ...]:
    """The conflicts that a run found on a table and judgements that stand."""
    history = _history(snap)
    runs = {run.id: run for run in snap.deterministic_runs}
    return tuple(
        c for c in snap.control_conflicts if history.isdisjoint(_read_by(c, runs))
    )
