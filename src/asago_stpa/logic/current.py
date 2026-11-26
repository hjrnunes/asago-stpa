"""What stands in a snapshot when a record replaces another.

A new context table does not edit the table before it, and a new answer to a
question does not edit what the answer before it made. The older table, the
older answer, the records they made and what the method derived from those stay
in the snapshot as history. The latest table of an action is its current table,
and the latest answer to a question defines the judgements and assessments of
that question. A judgement stands while its table and its answer do. A check, a
derivation and a view read the records that stand and nothing else.

A record that cites no answer stands, and so does a record that cites an answer
the snapshot does not hold or a table it does not hold.
"""

from collections.abc import Iterable, Iterator
from typing import Protocol

from asago_stpa.model.base import Record
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.scenarios import CausalFactor, ScenarioSeed
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.ucas import (
    UCA,
    ContextKnowledgeAssessment,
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


def _replaced_answers(snap: Snapshot) -> frozenset[str]:
    """The ids of the answers that a later answer to their question replaced."""
    newest = {answer.question: answer.id for answer in snap.answers}
    return frozenset(a.id for a in snap.answers if newest[a.question] != a.id)


def _cites_answer(record: Record, answers: frozenset[str]) -> bool:
    """Whether the record cites one of the answers as its provenance."""
    return any(p.kind == "answer" and p.ref in answers for p in record.derived_from)


def current_region_judgements(snap: Snapshot) -> tuple[RegionJudgement, ...]:
    """The region judgements that stand: those of a table no later table of its
    action replaced, made by an answer no later answer replaced."""
    tables, answers = _replaced_tables(snap), _replaced_answers(snap)
    return tuple(
        j
        for j in snap.region_judgements
        if j.table not in tables and not _cites_answer(j, answers)
    )


def current_function_judgements(snap: Snapshot) -> tuple[FunctionJudgement, ...]:
    """The function judgements that stand, as the region judgements do."""
    tables, answers = _replaced_tables(snap), _replaced_answers(snap)
    return tuple(
        j
        for j in snap.function_judgements
        if j.table not in tables and not _cites_answer(j, answers)
    )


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


def current_seeds(snap: Snapshot) -> tuple[ScenarioSeed, ...]:
    """The seeds derived from the unsafe control actions that stand. A seed whose
    action the snapshot does not hold is no seed of one that stands."""
    standing = frozenset(u.id for u in current_ucas(snap))
    return tuple(s for s in snap.seeds if s.derived_from_uca in standing)


def current_factors(snap: Snapshot) -> tuple[CausalFactor, ...]:
    """The factors that no seed in history carries. A seed is in history when the
    snapshot holds it and no unsafe control action that stands does. A factor of a
    seed the snapshot does not hold stands: only the structure check reports it."""
    standing = frozenset(s.id for s in current_seeds(snap))
    history = frozenset(s.id for s in snap.seeds) - standing
    return tuple(f for f in snap.causal_factors if f.seed not in history)


def _cited_runs(conflict: ControlConflict, runs: frozenset[str]) -> Iterator[str]:
    """The ids of the runs among `runs` that the conflict cites."""
    for cited in conflict.derived_from:
        if cited.kind == "deterministic" and cited.ref in runs:
            yield cited.ref


def _newest_runs(snap: Snapshot, history: frozenset[str]) -> frozenset[str]:
    """The ids of the newest run of each action, subject and scope that read no
    record in `history`. A run that read one is no answer for its subject any
    more, and an older run is the answer that stands."""
    newest = {
        (run.action, run.subject, run.scope): run.id
        for run in snap.deterministic_runs
        if history.isdisjoint(record for record, _ in run.deps.records)
    }
    return frozenset(newest.values())


def resting_on(snap: Snapshot, replaced: Iterable[str]) -> frozenset[str]:
    """The ids of the unsafe control actions derived from a judgement that is
    among `replaced` or lies on a table among them."""
    gone = frozenset(replaced)
    judgements = (*snap.region_judgements, *snap.function_judgements)
    cited = frozenset(j.id for j in judgements if j.id in gone or j.table in gone)
    return frozenset(u.id for u in snap.ucas if not cited.isdisjoint(u.from_judgements))


def retired_by(snap: Snapshot, replaced: Iterable[str]) -> frozenset[str]:
    """The ids of the records that become history when the tables and judgements
    among `replaced` do: the unsafe control actions that rest on them, the seeds
    of those actions, the loss scenarios that join one of the seeds and the
    factors of the seeds."""
    ucas = resting_on(snap, replaced)
    seeds = frozenset(s.id for s in snap.seeds if s.derived_from_uca in ucas)
    scenarios = frozenset(
        s.id for s in snap.loss_scenarios if not seeds.isdisjoint(s.seeds)
    )
    factors = frozenset(f.id for f in snap.causal_factors if f.seed in seeds)
    return ucas | seeds | scenarios | factors


def current_conflicts(snap: Snapshot) -> tuple[ControlConflict, ...]:
    """The conflicts that the newest run of their action found on a table and
    judgements that stand. A run over judgements that did not change finds the
    conflicts of the run before again, so only the newest run counts."""
    newest = _newest_runs(snap, _history(snap))
    held = frozenset(run.id for run in snap.deterministic_runs)
    return tuple(
        c for c in snap.control_conflicts if newest.issuperset(_cited_runs(c, held))
    )


def current_assessments(snap: Snapshot) -> tuple[ContextKnowledgeAssessment, ...]:
    """The assessments of what the controller knows that no later answer to their
    question replaced."""
    answers = _replaced_answers(snap)
    return tuple(a for a in snap.context_knowledge if not _cites_answer(a, answers))


def made_by(snap: Snapshot, question: QuestionKey) -> tuple[Record, ...]:
    """The judgements and assessments that any answer to the question made,
    whether or not they stand."""
    answers = frozenset(a.id for a in snap.answers if a.question == question)
    made = (
        *snap.region_judgements,
        *snap.function_judgements,
        *snap.context_knowledge,
    )
    return tuple(r for r in made if _cites_answer(r, answers))
