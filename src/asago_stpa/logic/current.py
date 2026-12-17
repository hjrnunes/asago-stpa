"""What stands in a snapshot when a record replaces another.

A new context table does not edit the table before it, and a new answer to a
question does not edit what the answer before it made. The older table, the
older answer, the records they made and what the method derived from those stay
in the snapshot as history. The latest table of an action is its current table,
and the latest answer to a question defines the judgements and assessments of
that question. A judgement stands while its table and its answer do. A check, a
derivation and a view read the records that stand and nothing else.

A derivation that runs again makes the unsafe control actions of the run before
once more, whether or not their judgements changed, so only the unsafe control
actions of the newest run of an action stand. An unsafe control action that a later
step made from a seed stands while the unsafe control action of that seed does.

A seed stands with its unsafe control action. A loss scenario stands unless it joins
a seed in history or cites an answer that a later answer to the same question
replaced, and a requirement unless it covers a loss scenario in history.

A record that cites no answer stands, and so does a record that cites an answer
the snapshot does not hold or a table it does not hold. A record that cites no run
stands as well.

A claim that cites an answer a later answer to the same question replaced is
history too: it holds its subject up or down no more, forms no conflict and is no
claim of its pair. The claim of an answer that is lost for another reason, such as
a question that waits to be asked again, stands until a later answer replaces it.

A view and the subjects of an action read the live snapshot (`live_snapshot`):
the snapshot without the records that cite an answer a later answer replaced and
that no record which stands names. The records of a run that a later run replaced
stay, because the method still reads them (see `_superseded_runs`).

Each answer to the question of a risk adds a disposition of the risk and never
edits the one before it. The latest disposition of a risk is its current one, and
the earlier ones are history.
"""

from collections.abc import Callable, Iterable, Iterator
from typing import Protocol

from asago_stpa.ids import id_prefix
from asago_stpa.memo import per_object
from asago_stpa.model.base import Record, reference_fields, references
from asago_stpa.model.ledger import Answer, DeterministicRun, QuestionKey
from asago_stpa.model.purpose import RiskDisposition
from asago_stpa.model.requirements import Requirement
from asago_stpa.model.scenarios import CausalFactor, LossScenario, ScenarioSeed
from asago_stpa.model.snapshot import TABLES, Snapshot
from asago_stpa.model.structure import ControlFlow, Variable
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


def current_dispositions(snap: Snapshot) -> tuple[RiskDisposition, ...]:
    """The disposition of each risk that stands: the last one the snapshot holds
    for it, in snapshot order. The status of a disposition plays no part, so an
    unresolved disposition replaces a settled one before it, and the other way
    round.

    A disposition cites the answer that made it. Records keep the order they were
    added in and `apply` adds the records of the answers in the order it applies
    them, so the last disposition of a risk comes from its newest answer. A
    disposition that cites no answer stands by its place in the same way.
    """
    newest = {d.risk: d.id for d in snap.risk_dispositions}
    return tuple(d for d in snap.risk_dispositions if newest[d.risk] == d.id)


def _replaced_tables(snap: Snapshot) -> frozenset[str]:
    """The ids of the tables that a later table of their action replaced."""
    newest = {table.action: table.id for table in snap.context_tables}
    return frozenset(t.id for t in snap.context_tables if newest[t.action] != t.id)


def _asked(answer: Answer) -> tuple[str, str, str]:
    """What an answer answers, as a tuple of strings: the question key itself is a
    model, and hashing one for every answer on every read is slow."""
    asked = answer.question
    return asked.action, asked.subject, asked.scope


@per_object
def history_answers(snap: Snapshot) -> frozenset[str]:
    """The ids of the answers that a later answer to their question replaced."""
    newest = {_asked(answer): answer.id for answer in snap.answers}
    return frozenset(a.id for a in snap.answers if newest[_asked(a)] != a.id)


def _cites_answer(record: Record, answers: frozenset[str]) -> bool:
    """Whether the record cites one of the answers as its provenance."""
    return any(p.kind == "answer" and p.ref in answers for p in record.derived_from)


# The tables whose rows stay in a live snapshot whatever they cite. An answer
# is no record that an answer made, a run and a finding keep the place the ledger
# and the checks give them, and the spans and the tool elements are the input.
_KEPT_TABLES = frozenset(
    {"answers", "deterministic_runs", "findings", "spans", "tool_elements"}
)


def _superseded(snap: Snapshot) -> dict[str, Record]:
    """The records that cite an answer that is history, by id."""
    answers = history_answers(snap)
    if not answers:
        return {}
    return {
        record.id: record
        for name, _ in TABLES
        if name not in _KEPT_TABLES
        for record in getattr(snap, name)
        if _cites_answer(record, answers)
    }


# Stands for any prefix: a reference position that allows every element id, or an
# id with no prefix.
_ANY = "*"


def _named_prefixes(model: type[Record]) -> frozenset[str]:
    """The id prefixes that a record of the model can name among the elements."""
    return frozenset(
        prefix
        for field in reference_fields(model)
        if field.namespace == "element"
        for prefix in field.prefixes or (_ANY,)
    )


# For each table, the prefixes that its records can name. The walk that finds the
# references of a record is the one cost of `dead_ids` that grows with the
# snapshot, and a table that cannot name a superseded record needs no walk.
_NAMEABLE = {name: _named_prefixes(model) for name, model in TABLES}


def _can_name(table: str, prefixes: frozenset[str]) -> bool:
    """Whether a record of the table can name an id with one of the prefixes."""
    named = _NAMEABLE[table]
    return _ANY in named or _ANY in prefixes or bool(named & prefixes)


def _standing_that_can_name(
    snap: Snapshot, held: dict[str, Record]
) -> Iterator[Record]:
    """The records that are not in `held`, of the tables whose records can name one
    of them."""
    prefixes = frozenset(id_prefix(item) or _ANY for item in held)
    for name, _ in TABLES:
        if _can_name(name, prefixes):
            yield from (r for r in getattr(snap, name) if r.id not in held)


def _names(held: dict[str, Record], record: Record) -> list[str]:
    """The ids of `held` that the record names in one of its fields."""
    return [target for _, target in references(record) if target in held]


def _named_by(held: dict[str, Record], standing: Iterable[Record]) -> frozenset[str]:
    """The ids of `held` that a record of `standing` names in one of its fields,
    and those that a record of `held` so kept names in turn."""
    named: set[str] = set()
    pending = {target for record in standing for target in _names(held, record)}
    # Every round names at least one id that is new, so the rounds stop at |held|.
    for _ in range(len(held) + 1):
        if not pending:
            break
        named |= pending
        pending = _named_next(held, pending, named)
    return frozenset(named)


def _named_next(
    held: dict[str, Record], pending: set[str], named: set[str]
) -> set[str]:
    """The ids that the records of `pending` name and `named` does not hold."""
    return {
        target
        for item in pending
        for target in _names(held, held[item])
        if target not in named
    }


def _without(held: dict[str, Record], ids: frozenset[str]) -> dict[str, Record]:
    return {item: record for item, record in held.items() if item not in ids}


def _decomposing(snap: Snapshot, held: dict[str, Record]) -> frozenset[str]:
    """The ids of the superseded variables that are computed from a variable that
    stands, or from another of these.

    A variable that stands and is part of a superseded one would list as a variable
    of its own without it: what lists the variables leaves out the parts of the
    others."""
    parents = _parts(held)
    kept = {v.id for v in snap.variables if v.id not in held}
    found: set[str] = set()
    # Every round that goes on adds a variable, so the rounds stop at |parents|.
    for _ in range(len(parents) + 1):
        names = {item for item, parts in parents.items() if parts & kept}
        if names <= found:
            break
        found |= names
        kept |= names
    return frozenset(found)


def _parts(held: dict[str, Record]) -> dict[str, frozenset[str]]:
    """For each variable of `held`, the variables it is computed from."""
    return {
        item: frozenset(record.computed_from_variables)
        for item, record in held.items()
        if isinstance(record, Variable)
    }


def dead_ids(snap: Snapshot) -> frozenset[str]:
    """The ids of the records that a later answer to their question superseded:
    those that cite, in their provenance, an answer that is history, and that no
    record that stands names.

    A record that cites no answer, or cites only answers that are the latest of
    their questions, stands, and so does a record of a run. One superseded answer
    among the references of a record is enough to supersede it. A superseded record
    that a record which stands still names stays, with what it names in turn: the
    record that names it was made on it and moves on when its question is asked
    again, so the snapshot holds no reference that does not resolve. So does a
    superseded variable that a variable which stands is a part of (see
    `_decomposing`).
    """
    held = _superseded(snap)
    if not held:
        return frozenset()
    held = _without(held, _decomposing(snap, held))
    return frozenset(held) - _named_by(held, _standing_that_can_name(snap, held))


def live_snapshot(snap: Snapshot) -> Snapshot:
    """`snap` without the records that a later answer superseded, or `snap` itself
    when no record is superseded. The ledger, the runs, the findings and the input
    stay as they are, so ids and revisions of what remains do not move.

    Finding the records that a record names costs a walk of the snapshot, so a
    caller that reads many subjects or views of one snapshot finds the live
    snapshot once and hands it on."""
    dead = dead_ids(snap)
    if not dead:
        return snap
    return snap.model_copy(update=_shrunk_tables(snap, dead))


def _shrunk_tables(
    snap: Snapshot, dead: frozenset[str]
) -> dict[str, tuple[Record, ...]]:
    """The tables that lose a record to `dead`, each without those records."""
    held = {
        name: tuple(r for r in getattr(snap, name) if r.id not in dead)
        for name, _ in TABLES
        if name not in _KEPT_TABLES
    }
    return {n: rows for n, rows in held.items() if len(rows) != len(getattr(snap, n))}


def history_claims(snap: Snapshot) -> frozenset[str]:
    """The ids of the claims that cite an answer a later answer to the same question
    replaced. A claim that cites no answer, or an answer the snapshot does not hold,
    is no history, and neither is the claim of an answer that is lost for another
    reason: the question of a stale answer waits to be asked again, and until a later
    answer replaces it, its claims stand."""
    answers = history_answers(snap)
    return frozenset(c.id for c in snap.claims if _cites_answer(c, answers))


def current_region_judgements(snap: Snapshot) -> tuple[RegionJudgement, ...]:
    """The region judgements that stand: those of a table no later table of its
    action replaced, made by an answer no later answer replaced."""
    tables, answers = _replaced_tables(snap), history_answers(snap)
    return tuple(
        j
        for j in snap.region_judgements
        if j.table not in tables and not _cites_answer(j, answers)
    )


def current_function_judgements(snap: Snapshot) -> tuple[FunctionJudgement, ...]:
    """The function judgements that stand, as the region judgements do."""
    tables, answers = _replaced_tables(snap), history_answers(snap)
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


def _run_key(run: DeterministicRun) -> tuple[str, str, str]:
    """What a run answers for: its action, its subject and its scope."""
    return run.action, run.subject, run.scope


def _superseded_runs(snap: Snapshot) -> frozenset[str]:
    """The ids of the runs that a later run of their action, subject and scope
    replaced."""
    newest = {_run_key(run): run.id for run in snap.deterministic_runs}
    return frozenset(
        run.id for run in snap.deterministic_runs if newest[_run_key(run)] != run.id
    )


def _cited_runs(record: Record, runs: frozenset[str]) -> Iterator[str]:
    """The ids of the runs among `runs` that the record cites."""
    for cited in record.derived_from:
        if cited.kind == "deterministic" and cited.ref in runs:
            yield cited.ref


def _unstanding(snap: Snapshot) -> frozenset[str]:
    """The ids of the unsafe control actions derived from a judgement in history,
    or made by a run that a later run of the same derivation replaced."""
    history, superseded = _history(snap), _superseded_runs(snap)
    return frozenset(
        u.id
        for u in snap.ucas
        if not history.isdisjoint(u.from_judgements) or any(_cited_runs(u, superseded))
    )


def _seeded_from(snap: Snapshot, uca: UCA) -> frozenset[str]:
    """The ids of the unsafe control actions that own the seeds the unsafe control
    action cites."""
    owners = {s.id: s.derived_from_uca for s in snap.seeds}
    return frozenset(
        owners[cited.ref]
        for cited in uca.derived_from
        if cited.kind == "record" and cited.ref in owners
    )


def _with_step_made(snap: Snapshot, gone: frozenset[str]) -> frozenset[str]:
    """The ids in `gone` and of the unsafe control actions that a step made from a
    seed of one of them, and from a seed of those in turn. An unsafe control action
    comes after the one that owns the seed it cites, so one pass in order finds
    them all."""
    reached = set(gone)
    for uca in snap.ucas:
        if not _seeded_from(snap, uca).isdisjoint(reached):
            reached.add(uca.id)
    return frozenset(reached)


def current_ucas(snap: Snapshot) -> tuple[UCA, ...]:
    """The unsafe control actions that stand: those derived from judgements that
    stand by the newest run of their action, and those a later step made from their
    seeds. A run over judgements that did not change makes the unsafe control
    actions of the run before again, so only the newest run counts."""
    gone = _with_step_made(snap, _unstanding(snap))
    return tuple(u for u in snap.ucas if u.id not in gone)


def current_seeds(snap: Snapshot) -> tuple[ScenarioSeed, ...]:
    """The seeds derived from the unsafe control actions that stand. A seed whose
    action the snapshot does not hold is no seed of one that stands."""
    standing = frozenset(u.id for u in current_ucas(snap))
    return tuple(s for s in snap.seeds if s.derived_from_uca in standing)


def _seeds_in_history(snap: Snapshot) -> frozenset[str]:
    """The ids of the seeds that the snapshot holds and no unsafe control action
    that stands owns."""
    standing = frozenset(s.id for s in current_seeds(snap))
    return frozenset(s.id for s in snap.seeds) - standing


def current_factors(snap: Snapshot) -> tuple[CausalFactor, ...]:
    """The factors that no seed in history carries. A factor of a seed the snapshot
    does not hold stands: only the structure check reports it."""
    history = _seeds_in_history(snap)
    return tuple(f for f in snap.causal_factors if f.seed not in history)


def current_scenarios(snap: Snapshot) -> tuple[LossScenario, ...]:
    """The loss scenarios that join no seed in history and that no later answer to
    their question replaced. A scenario of a seed the snapshot does not hold
    stands, and so does a scenario that joins no seed. A question that is asked
    again assembles its scenarios again, so the scenarios of its earlier answer
    would stand beside those of the new one."""
    history, answers = _seeds_in_history(snap), history_answers(snap)
    return tuple(
        s
        for s in snap.loss_scenarios
        if history.isdisjoint(s.seeds) and not _cites_answer(s, answers)
    )


def current_requirements(snap: Snapshot) -> tuple[Requirement, ...]:
    """The requirements that cover no loss scenario in history. A scenario is in
    history when the snapshot holds it and it does not stand, so a requirement of a
    scenario the snapshot does not hold stands, and so does one that covers none."""
    standing = frozenset(s.id for s in current_scenarios(snap))
    history = frozenset(s.id for s in snap.loss_scenarios) - standing
    return tuple(r for r in snap.requirements if history.isdisjoint(r.loss_scenarios))


def _newest_runs(snap: Snapshot, history: frozenset[str]) -> frozenset[str]:
    """The ids of the newest run of each action, subject and scope that read no
    record in `history`. A run that read one is no answer for its subject any
    more, and an older run is the answer that stands."""
    newest = {
        _run_key(run): run.id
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


def made_by_runs(
    snap: Snapshot, action: str, subject: str, scope: str = ""
) -> frozenset[str]:
    """The ids of the unsafe control actions that the runs of the action on the
    subject and scope made, whether or not they stand."""
    runs = frozenset(
        run.id
        for run in snap.deterministic_runs
        if _run_key(run) == (action, subject, scope)
    )
    return frozenset(u.id for u in snap.ucas if any(_cited_runs(u, runs)))


def _naming[R: Record](
    records: Iterable[R], ids: frozenset[str], names: Callable[[R], Iterable[str]]
) -> frozenset[str]:
    """The ids of the records that name one of `ids`."""
    return frozenset(r.id for r in records if not ids.isdisjoint(names(r)))


def _with_dependents(snap: Snapshot, ucas: frozenset[str]) -> frozenset[str]:
    """The unsafe control actions and those a step made from their seeds, the seeds
    of those actions, the loss scenarios that join one of the seeds, the factors of
    the seeds and the requirements that cover one of the scenarios."""
    ucas = _with_step_made(snap, ucas)
    seeds = _naming(snap.seeds, ucas, lambda s: (s.derived_from_uca,))
    scenarios = _naming(snap.loss_scenarios, seeds, lambda s: s.seeds)
    factors = _naming(snap.causal_factors, seeds, lambda f: (f.seed,))
    requirements = _naming(snap.requirements, scenarios, lambda r: r.loss_scenarios)
    return ucas | seeds | scenarios | factors | requirements


def retired_by(snap: Snapshot, replaced: Iterable[str]) -> frozenset[str]:
    """The ids of the records that become history when the tables and judgements
    among `replaced` do: the unsafe control actions that rest on them, the seeds
    of those actions, the loss scenarios that join one of the seeds, the factors
    of the seeds and the requirements that cover one of the scenarios."""
    return _with_dependents(snap, resting_on(snap, replaced))


def retired_by_run(
    snap: Snapshot, action: str, subject: str, scope: str = ""
) -> frozenset[str]:
    """The ids of the records that become history when a new run of the action on
    the subject and scope replaces the runs before it: the unsafe control actions
    they made, with the seeds, loss scenarios, factors and requirements that rest on
    them."""
    return _with_dependents(snap, made_by_runs(snap, action, subject, scope))


def current_conflicts(snap: Snapshot) -> tuple[ControlConflict, ...]:
    """The conflicts that the newest run of their action found on a table and
    judgements that stand. A run over judgements that did not change finds the
    conflicts of the run before again, so only the newest run counts."""
    newest = _newest_runs(snap, _history(snap))
    held = frozenset(run.id for run in snap.deterministic_runs)
    return tuple(
        c for c in snap.control_conflicts if newest.issuperset(_cited_runs(c, held))
    )


def current_control_flows(snap: Snapshot) -> tuple[ControlFlow, ...]:
    """The control flows that no later answer to their question replaced. A question
    asked again makes the flow of its new answer beside the flows of the answers
    before; the live snapshot still holds a replaced flow that a record which
    stands names, such as a decision rule on it, so a reader of the flows of an
    action filters them here."""
    answers = history_answers(snap)
    return tuple(f for f in snap.control_flows if not _cites_answer(f, answers))


def current_assessments(snap: Snapshot) -> tuple[ContextKnowledgeAssessment, ...]:
    """The assessments of what the controller knows that no later answer to their
    question replaced."""
    answers = history_answers(snap)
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
