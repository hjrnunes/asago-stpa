"""Stage 4: context tables, UCA judgements and deterministic minimisation.

Per control action, a context selection runs first and then `stage4_votes`
holistic judgements of the same prompt run together; a cell is kept when a
majority of the votes agree on it. The actions run concurrently. The replies are
validated, then code builds the table, the judgements, the cells, the conflicts,
the UCAs that pass the quality gates, their constraints and their seeds, one
action at a time in action-id order, so ids never depend on completion order.
"""

import asyncio
from dataclasses import dataclass
from typing import cast

from pydantic import BaseModel

from asago_stpa.logic.fsm import envelope_of
from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.ledger import INVALID_AFTER_CORRECTIONS, QuestionKey
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import ControlAction, DomainConstraint
from asago_stpa.pipeline.calls import (
    Call,
    CallResult,
    Check,
    ask,
    no_problems,
    record_calls,
)
from asago_stpa.pipeline.prompts.s4 import judge_messages, select_messages
from asago_stpa.pipeline.schemas.s4 import Stage4ActionJudgement, Stage4ContextSelection
from asago_stpa.pipeline.stage import StageContext, StageSpec
from asago_stpa.pipeline.stages.s4_facts import (
    Domains,
    actions_of,
    candidates,
    constraints_of,
    event_ids,
)
from asago_stpa.pipeline.stages.s4_records import (
    Note,
    Vote,
    Written,
    make_findings,
    selection_notes,
    write_action,
)
from asago_stpa.pipeline.validators.s4 import (
    JudgeFacts,
    Problems,
    SelectFacts,
    check_judgement,
    check_selection,
    fit_to_rows,
    read_selection,
)

SELECT_FAMILY = "stage4_select_context"
JUDGE_FAMILY = "stage4_judge_action"


@dataclass(frozen=True)
class Analysis:
    """The calls made for one action and the columns its table uses."""

    action: ControlAction
    columns: Domains
    select: CallResult | None
    judges: tuple[CallResult, ...]
    trimmed: tuple[str, ...] = ()
    notes: tuple[Note, ...] = ()

    @property
    def results(self) -> tuple[CallResult, ...]:
        found = (self.select, *self.judges)
        return tuple(r for r in found if r is not None)

    @property
    def judge(self) -> CallResult | None:
        """The first vote, None when no judgement was asked."""
        return self.judges[0] if self.judges else None


def _key(family: str, action: ControlAction, scope: str = "") -> QuestionKey:
    return QuestionKey(action=family, subject=action.id, scope=scope)


def vote_scopes(votes: int) -> tuple[str, ...]:
    """The key scope of each vote: the empty scope for one vote, else `v1`, `v2`, ..."""
    return ("",) if votes == 1 else tuple(f"v{i}" for i in range(1, votes + 1))


def _span_ids(snap: Snapshot) -> tuple[str, ...]:
    return tuple(s.id for s in snap.spans)


def select_facts(
    action: ControlAction,
    pool: Domains,
    ctx: StageContext,
    constraints: tuple[DomainConstraint, ...] = (),
) -> SelectFacts:
    limits = ctx.limits
    return SelectFacts(
        action=action.id,
        candidates=pool,
        max_vars=limits.max_context_vars,
        max_rows=limits.max_table_rows,
        constraints=constraints,
    )


async def select_context(
    snap: Snapshot, action: ControlAction, pool: Domains, ctx: StageContext
) -> CallResult:
    """Ask which of the controller's variables make the table of `action`."""
    facts = select_facts(action, pool, ctx, constraints_of(snap, action))
    limits = ctx.limits

    def check(output: BaseModel) -> Problems:
        return check_selection(cast(Stage4ContextSelection, output), facts)

    system, user = select_messages(
        snap, action, pool, limits.max_context_vars, limits.max_table_rows
    )
    call = Call(
        key=_key(SELECT_FAMILY, action),
        system=system,
        user=user,
        output=Stage4ContextSelection,
        subjects=(action.id,),
    )
    # The last attempt takes the refs it can use; `read_selection` sets the rest
    # aside with a finding.
    return await ask(ctx, call, check, no_problems)


async def judge_action(
    snap: Snapshot, action: ControlAction, columns: Domains, ctx: StageContext
) -> tuple[CallResult, ...]:
    """Ask for the regions of every UCA type over the table of `action`, once
    for each vote, all with the same prompt. The results are in vote order."""
    events = event_ids(snap)
    facts = JudgeFacts(
        action=action.id,
        continuous=action.temporality == "continuous",
        columns=columns,
        vulnerabilities=tuple(v.id for v in snap.vulnerabilities),
        functions=tuple(f.id for f in snap.system_functions),
        events=events,
        spans=_span_ids(snap),
        parameter_names=tuple(p.name for p in action.params),
        forbidden_events=envelope_of(snap, action.id).downstream_forbidden,
    )

    def checker(held: JudgeFacts) -> Check:
        return lambda output: check_judgement(cast(Stage4ActionJudgement, output), held)

    # The last attempt takes the reply as it is; the gates then drop or doubt
    # only the regions that still have a defect.
    final = facts.model_copy(update={"final": True})

    system, user = judge_messages(snap, action, columns, events)
    calls = tuple(
        Call(
            key=_key(JUDGE_FAMILY, action, scope),
            system=system,
            user=user,
            output=Stage4ActionJudgement,
            subjects=(action.id,),
        )
        for scope in vote_scopes(ctx.limits.stage4_votes)
    )
    return tuple(
        await asyncio.gather(
            *(ask(ctx, c, checker(facts), checker(final)) for c in calls)
        )
    )


def columns_of(
    pool: Domains, selection: CallResult | None, facts: SelectFacts
) -> tuple[Domains, tuple[str, ...], tuple[Note, ...]]:
    """The columns the selection chose, in its order, cut to the first variables
    whose table fits `max_rows`, the variables cut, and a note for everything
    the selection set aside. None without a selection."""
    if selection is None:
        return (), (), ()
    refs = (
        cast(Stage4ContextSelection, selection.output).variable_refs
        if selection.output is not None
        else ()
    )
    reading = read_selection(refs, facts)
    kept, left = fit_to_rows(reading.refs, pool, facts.max_rows, facts.constraints)
    domains = dict(pool)
    columns = tuple((var, domains[var]) for var in kept)
    return columns, left, selection_notes(facts.action, reading, selection.reason)


def _usable(selection: CallResult | None) -> bool:
    """A selection that answered, or whose reply stayed invalid after every
    correction: the table then takes the first candidates, with a finding."""
    if selection is None:
        return True
    return selection.answered or str(selection.reason).startswith(
        INVALID_AFTER_CORRECTIONS
    )


async def analyse(snap: Snapshot, action: ControlAction, ctx: StageContext) -> Analysis:
    """The two calls of one action. An action whose selection fails for a reason
    other than an invalid reply gets no judgement call."""
    pool = candidates(snap, action)
    selection = await select_context(snap, action, pool, ctx) if pool else None
    if not _usable(selection):
        return Analysis(action, (), selection, ())
    columns, trimmed, notes = columns_of(
        pool,
        selection,
        select_facts(action, pool, ctx, constraints_of(snap, action)),
    )
    judges = await judge_action(snap, action, columns, ctx)
    return Analysis(action, columns, selection, judges, trimmed, notes)


def answer_ref(snap: Snapshot, result: CallResult | None) -> ProvenanceRef | None:
    """The provenance of the answer to a call, or None without one."""
    if result is None:
        return None
    held = next((a for a in snap.answers if a.question == result.call.key), None)
    return None if held is None else ProvenanceRef(kind="answer", ref=held.id, rev=0)


def unanalysed(snap: Snapshot, analysis: Analysis) -> Snapshot:
    """The snapshot with a finding that the action has no judgement."""
    failed = next((r for r in analysis.results if not r.answered), None)
    why = "the model call did not run" if failed is None else failed.reason
    note = (
        "uca.unassessed_cells",
        (analysis.action.id,),
        f"{analysis.action.id} has no UCAs: {why}",
    )
    return with_added(snap, *make_findings(snap, (), (note,)))


def surviving_votes(snap: Snapshot, analysis: Analysis) -> tuple[Vote, ...]:
    """The votes that answered, in vote order whatever order the calls ended in."""
    held = ((answer_ref(snap, j), j.output) for j in analysis.judges)
    return tuple(
        Vote(ref, cast(Stage4ActionJudgement, output))
        for ref, output in held
        if ref is not None and output is not None
    )


def apply(snap: Snapshot, analysis: Analysis) -> Snapshot:
    """The records of one analysed action, or a finding when none of its judgement
    votes answered."""
    votes = surviving_votes(snap, analysis)
    if not votes:
        return unanalysed(snap, analysis)
    return write_action(
        snap,
        Written(
            action=analysis.action,
            columns=analysis.columns,
            select_ref=answer_ref(snap, analysis.select),
            judge_ref=votes[0].ref,
            judgement=votes[0].judgement,
            trimmed=analysis.trimmed,
            notes=analysis.notes,
            more_votes=votes[1:],
            asked=len(analysis.judges),
        ),
    )


async def run(snap: Snapshot, ctx: StageContext) -> Snapshot:
    """Return `snap` with the tables of stage 4 filled."""
    analyses = await asyncio.gather(*(analyse(snap, a, ctx) for a in actions_of(snap)))
    snap = record_calls(snap, tuple(r for a in analyses for r in a.results))
    for analysis in analyses:
        snap = apply(snap, analysis)
    return snap


STAGE = StageSpec(number=4, name="stage4_ucas", run=run)
