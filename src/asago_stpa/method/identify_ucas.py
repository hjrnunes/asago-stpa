"""The actions that choose the context variables of a control action, build its
context table, judge each region of the table and turn the judgements into
unsafe control actions: the variables proposed as context, the selection among
them, the table, the judgements of providing, not providing, timing and
duration, and the need of a system function; then the cells the judgements
expand into, the checks on them, the unsafe control actions with their
statements and controller constraints, and the questions about what the
controller knows and about the vulnerabilities no unsafe control action cites.

Each action is one `ActionSpec`, built as in the structure_sources module. A
consequence numbers the records it creates `n1`, `n2`, ... and cites the answer
or run that produced them under the reserved ref `n0`; `apply` allocates the
canonical ids.

The questions come from the snapshot, never from a recorded run. The proposal
and the selection ask once for each confirmed control action. The table is built
for each action that has a selection, and each judgement asks for each action
that has a table. The latest selection and the latest table of an action stand:
a table that replaces another is the current one, and the older table, its
judgements and what rests on them stay as history that no question, check,
derivation or view reads (see `logic.current`). A question about several
elements joins their ids with `+`, which no id holds.

A region is a cube over the columns of the table. The consequence of a
judgement refuses a region that names a variable the table lacks or a value the
column does not hold, so every judgement it records lies inside its table.

The cells are a function of the judgements of the current table and of the
vulnerabilities of the analysis, so each check and the derivation expand them
again instead of reading the records an earlier run made. A cell exists only for
a type some judgement names, so the check of unassessed cells reports a type no
judgement covers as a finding of its own, besides the cells no region decides.
Each judgement action is gated by the checks that read its judgements: a
revised answer reopens them, and the contradiction check reopens the judging
action it blames.

A finding reads what the subject that produced it read, so it goes stale when
the question or the check does. The findings of a check also read the tables
whose new records could settle them: a region judgement added later can cover
cells no region decided or turn a hazardous cell unresolved. Each reads only ids
that the snapshot holds, because `apply` renames the handle of a finding but no
id inside its dependencies.
"""

import re
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Annotated, Literal, NamedTuple, Self

from pydantic import AfterValidator, Field, model_validator

from asago_stpa.delta import CandidateDelta, NewRecord, QuestionUpdate
from asago_stpa.logic.candidates import (
    CANDIDATE_TABLES,
    allocation_of,
    context_variable_candidates,
    linked_vulnerabilities,
)
from asago_stpa.logic.checks import SEVERITIES
from asago_stpa.logic.claim_state import active_claims
from asago_stpa.logic.context_knowledge import chain_facts, chain_findings
from asago_stpa.logic.context_table import (
    ROW_BUDGET,
    ROW_SEPARATOR,
    TableBuild,
    build_table,
)
from asago_stpa.logic.current import (
    current_table,
    current_ucas,
    judgements_on,
    latest,
    made_by,
    needs_on,
    retired_by,
    retired_by_run,
)
from asago_stpa.logic.judgements import (
    contradictions,
    control_conflicts,
    derive_uca_drafts,
    expand_cells,
    unassessed,
)
from asago_stpa.logic.ledger_state import Change
from asago_stpa.logic.render import (
    Names,
    render_constraint,
    render_context,
    render_uca,
)
from asago_stpa.method.common import (
    RUN_REF,
    added,
    collection,
    deps,
    domain_claim,
    evidence,
    handle_problem,
    judged_ucas,
    next_handles,
    numbered,
    provenance,
    related_ucas,
    require_once,
    revision_of,
    template_path,
)
from asago_stpa.method.define_purpose import SOURCE, THESIS
from asago_stpa.method.replies import AnswerSchema, Handle, HandleOr
from asago_stpa.method.spec import ActionSpec, Citation, Subject
from asago_stpa.method.structure_review import SILAWI
from asago_stpa.method.structure_sources import Text
from asago_stpa.model.base import (
    BeliefId,
    Cube,
    Frozen,
    FunctionId,
    InfoFlowId,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SpanId,
    UcaId,
    VarId,
    VulnId,
    deps_digest,
)
from asago_stpa.model.claims import EventRef
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.ledger import Budgets, DeterministicRun, QuestionKey
from asago_stpa.model.purpose import Vulnerability
from asago_stpa.model.snapshot import Snapshot, find, get
from asago_stpa.model.structure import (
    Belief,
    ContextSelection,
    ControlAction,
    Entity,
    ResponsibilityAllocation,
    Variable,
)
from asago_stpa.model.ucas import (
    UCA,
    CellAssessment,
    ContextKnowledgeAssessment,
    ContextTable,
    ControlConflict,
    ControllerConstraint,
    DurationSpec,
    FunctionJudgement,
    RegionJudgement,
    TimingSpec,
)

STEP = "identify_ucas"
FAMILY = "judge_control_actions"
# The sentences of the use case, where the questions about timing and duration
# may find a bound. The question about the variables shows them without being
# asked, so it does not offer them.
EXTENSIONS = ("loss_statements", "tool_schema", "spans")
PROPOSAL_ACTION = "propose_context_variables"
TABLE_ACTION = "build_context_table"
EXPAND_ACTION = "expand_judgements_to_cells"
CONTRADICTORY_ACTION = "check_contradictory_judgements"
CONFLICTS_ACTION = "check_control_conflicts"
UNASSESSED_ACTION = "check_unassessed_cells"
DERIVE_ACTION = "derive_ucas"
RENDER_ACTION = "render_ucas_and_constraints"
KNOWLEDGE_CHECK_ACTION = "check_context_knowledge"
KNOWLEDGE_ACTION = "assess_context_knowledge"
EXPLAIN_ACTION = "explain_uncited_vulnerabilities"
# The types of unsafe control action every action can have, then the two that
# only a continuous action can have.
DISCRETE_TYPES = ("provided", "not_provided", "too_early", "too_late", "out_of_order")
DURATION_TYPES = ("stopped_too_soon", "applied_too_long")
# The action that judges each type.
JUDGE_OF = {
    "provided": "judge_providing",
    "not_provided": "judge_not_providing",
    "too_early": "judge_timing",
    "too_late": "judge_timing",
    "out_of_order": "judge_timing",
    "stopped_too_soon": "judge_duration",
    "applied_too_long": "judge_duration",
}
# A correction names this many rows of a contradiction and counts the rest.
ROWS_SHOWN = 5
# Joins the ids of one question; no id holds it.
KEY_JOINER = "+"
# The domain claims a question reads. No snapshot table has this name, so no
# change ever names it: a finding reads the claim pairs instead.
DOMAIN_CLAIMS = "domain_claims"

_HANDLE = re.compile(r"n[1-9][0-9]*")


# Answers.


def _context_is_usable(context: Cube) -> Cube:
    """Raise when the context names a variable twice or a variable with no value.
    An empty context stands for every row."""
    require_once((entry.var for entry in context), "the context names a variable")
    for entry in context:
        if not entry.values:
            raise ValueError(f"the context names no value of {entry.var}")
    return context


Context = Annotated[Cube, AfterValidator(_context_is_usable)]


class NewContextVariable(Frozen):
    """A variable the analysis lacks, declared under a handle with the values it
    may take. The values may not hold the separator of a table row."""

    handle: Handle
    name: Text
    domain: tuple[Text, ...] = Field(min_length=1)
    spans: tuple[SpanId, ...]

    @model_validator(mode="after")
    def _domain_fits_a_table(self) -> Self:
        if len(set(self.domain)) != len(self.domain):
            raise ValueError("the values of a domain must be distinct")
        if any(ROW_SEPARATOR in value for value in self.domain):
            raise ValueError(
                f"a domain value cannot hold {ROW_SEPARATOR!r}, the row separator"
            )
        return self


class SelectContextVariablesAnswer(Frozen):
    """The variables that give one control action its context.

    `selected` names variables the analysis holds and the handle of each new
    variable, in the order the table lists them. `new` declares each new
    variable under its handle.
    """

    kind: Literal["answer"]
    selected: tuple[HandleOr[VarId], ...] = Field(min_length=1)
    new: tuple[NewContextVariable, ...]

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        problem = handle_problem(
            (item.handle for item in self.new),
            self.selected,
            "new",
            "selected",
            "and keep the order of the table columns",
        )
        if problem:
            raise ValueError(problem)
        require_once(self.selected, "selected names a variable")
        return self


def _vulnerability_problem(verdict: str, named: tuple[str, ...]) -> str | None:
    """What is wrong with the vulnerabilities a verdict names, or None. A region
    that leads to a loss or is excluded names the vulnerabilities it considered;
    an unresolved one names none."""
    if verdict == "unresolved":
        return "an unresolved region names no vulnerability" if named else None
    if named:
        return None
    article = "a hazardous" if verdict == "hazardous" else "an excluded"
    return f"{article} region names at least one vulnerability"


class JudgedRegion(Frozen):
    """A verdict on the rows of the table that `context` selects.

    A hazardous region names the vulnerabilities it leads to, and an excluded
    one the vulnerabilities it considered. `scope_assumptions` state what the
    exclusion rests on.
    """

    verdict: Literal["hazardous", "excluded", "unresolved"]
    context: Context
    vulnerabilities: tuple[VulnId, ...]
    scope_assumptions: tuple[Text, ...]
    rationale: Text

    @model_validator(mode="after")
    def _names_its_vulnerabilities(self) -> Self:
        require_once(self.vulnerabilities, "the region names a vulnerability")
        problem = _vulnerability_problem(self.verdict, self.vulnerabilities)
        if problem:
            raise ValueError(problem)
        return self


def _require_bound(bound: str | None, status: str) -> None:
    """Raise unless a bound is stated exactly when its status is `specified`."""
    stated = bound is not None and bool(bound.strip())
    if stated != (status == "specified"):
        raise ValueError("a bound is stated exactly when its status is specified")


class ProvidingRegion(JudgedRegion):
    parameter: Literal["excessive", "insufficient", "wrong_direction"] | None = None


class JudgeProvidingAnswer(Frozen):
    kind: Literal["answer"]
    regions: tuple[ProvidingRegion, ...] = Field(min_length=1)


class JudgeNotProvidingAnswer(Frozen):
    kind: Literal["answer"]
    regions: tuple[JudgedRegion, ...] = Field(min_length=1)


class TimingRegion(JudgedRegion):
    """A region where the action comes too early, too late or out of order,
    with the event it is timed against."""

    type: Literal["too_early", "too_late", "out_of_order"]
    timing: TimingSpec

    @model_validator(mode="after")
    def _states_its_bound(self) -> Self:
        _require_bound(self.timing.bound, self.timing.bound_status)
        return self


class JudgeTimingAnswer(Frozen):
    kind: Literal["answer"]
    regions: tuple[TimingRegion, ...] = Field(min_length=1)


# The relation each duration type goes with.
_RELATIONS = {
    "stopped_too_soon": "stopped_before",
    "applied_too_long": "continued_after",
}


class DurationRegion(JudgedRegion):
    """A region where the action stops too soon or lasts too long. With no event
    to measure from, the duration states its bound."""

    type: Literal["stopped_too_soon", "applied_too_long"]
    duration: DurationSpec

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        spec = self.duration
        _require_bound(spec.bound, spec.bound_status)
        if spec.relation != _RELATIONS[self.type]:
            raise ValueError(f"{self.type} needs the relation {_RELATIONS[self.type]}")
        if spec.reference is None and spec.bound is None:
            raise ValueError("a duration with no reference states its bound")
        return self


class JudgeDurationAnswer(Frozen):
    kind: Literal["answer"]
    regions: tuple[DurationRegion, ...] = Field(min_length=1)


class NeedRegion(Frozen):
    """Whether the rows that `context` selects need the functions named."""

    verdict: Literal["needed", "not_needed", "unresolved"]
    context: Context
    functions: tuple[FunctionId, ...] = Field(min_length=1)
    rationale: Text

    @model_validator(mode="after")
    def _names_each_function_once(self) -> Self:
        require_once(self.functions, "the region names a function")
        return self


class JudgeFunctionNeedAnswer(Frozen):
    kind: Literal["answer"]
    regions: tuple[NeedRegion, ...] = Field(min_length=1)


class AssessContextKnowledgeAnswer(Frozen):
    """Whether the controller can know one context variable of one unsafe control
    action.

    `beliefs` and `flows` name what the verdict rests on, and `spans` the
    sentences of the sources that support it. An empty list names nothing.
    """

    kind: Literal["answer"]
    beliefs: tuple[BeliefId, ...]
    flows: tuple[InfoFlowId, ...]
    verdict: Literal["adequate", "inadequate", "not_assessable"]
    reason: Text
    spans: tuple[SpanId, ...]

    @model_validator(mode="after")
    def _names_each_once(self) -> Self:
        require_once(self.beliefs, "the answer names a belief")
        require_once(self.flows, "the answer names a flow")
        require_once(self.spans, "the answer cites a span")
        return self


class ExplainUncitedVulnerabilityAnswer(Frozen):
    """Why no unsafe control action cites one vulnerability.

    A vulnerability another unsafe control action reaches names at least one.
    A vulnerability that needs none names none, and a gap names none either.
    """

    kind: Literal["answer"]
    disposition: Literal["reached_elsewhere", "not_applicable", "gap"]
    ucas: tuple[UcaId, ...]
    reason: Text

    @model_validator(mode="after")
    def _names_unsafe_control_actions_only_when_reached(self) -> Self:
        require_once(self.ucas, "the answer names an unsafe control action")
        reached = self.disposition == "reached_elsewhere"
        if reached and not self.ucas:
            raise ValueError(
                "a reached_elsewhere answer names at least one unsafe control action"
            )
        if self.ucas and not reached:
            raise ValueError(
                f"a {self.disposition} answer names no unsafe control action"
            )
        return self


# Subjects.


def _confirmed(snap: Snapshot) -> tuple[ControlAction, ...]:
    """The control actions that are no candidates, in snapshot order."""
    return tuple(action for action in snap.control_actions if action.confirmed)


def _candidate_reads(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    """The tables the candidates come from, each as one collection. The actions
    stay out: a candidate reads only the action it is about."""
    tables = (
        ("variables", snap.variables),
        ("beliefs", snap.beliefs),
        ("responsibilities", snap.responsibilities),
        ("system_constraints", snap.system_constraints),
        ("vulnerabilities", snap.vulnerabilities),
        ("control_flows", snap.control_flows),
    )
    return tuple(collection(name, items) for name, items in tables)


def proposal_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed control action. It reads the action and every
    table its candidates come from."""
    reads = _candidate_reads(snap)
    return tuple(
        Subject(key=action.id, subjects=(action.id,), deps=deps(snap, (action,), reads))
        for action in _confirmed(snap)
    )


def _domain_reads(
    snap: Snapshot, variables: Iterable[str]
) -> tuple[tuple[str, str], ...]:
    """The domain claims of `variables` and the resolutions that settle which of
    them stand, each as one collection. A resolution of a conflict on another
    variable or attribute moves no domain, so it is not read."""
    held = set(variables)
    domains = (c for c in snap.claims if c.attribute == "domain" and c.subject in held)
    disputed = {
        c.id
        for c in snap.claim_conflicts
        if c.attribute == "domain" and c.subject in held
    }
    settling = (r for r in snap.claim_resolutions if r.conflict in disputed)
    return (
        collection(DOMAIN_CLAIMS, domains),
        collection("claim_resolutions", settling),
    )


def selection_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed control action. It reads the action, its
    candidate variables and their domain claims, so a new candidate or a new
    domain reopens it."""
    subjects = []
    for action in _confirmed(snap):
        named = context_variable_candidates(snap, action.id)
        variables = tuple(v for v in snap.variables if v.id in named)
        reads = _domain_reads(snap, named)
        subjects.append(
            Subject(
                key=action.id,
                subjects=(action.id,),
                deps=deps(snap, (action, *variables), reads),
            )
        )
    return tuple(subjects)


def table_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed action that has a selection: the action and its
    latest selection. It reads the selected variables and their domain claims."""
    subjects = []
    for action in _confirmed(snap):
        selection = latest(snap.context_selections, action.id)
        if selection is None:
            continue
        chosen = tuple(v for v in snap.variables if v.id in selection.variables)
        subjects.append(
            Subject(
                key=action.id,
                subjects=(action.id, selection.id),
                deps=deps(
                    snap,
                    (action, selection, *chosen),
                    _domain_reads(snap, selection.variables),
                ),
            )
        )
    return tuple(subjects)


def _tabled(snap: Snapshot) -> tuple[tuple[ControlAction, ContextTable], ...]:
    """Each confirmed action that has a table, with its current table."""
    pairs = ((a, current_table(snap, a.id)) for a in _confirmed(snap))
    return tuple((action, table) for action, table in pairs if table is not None)


def _table_variables(snap: Snapshot, table: ContextTable) -> tuple[Variable, ...]:
    """The variables the table has a column for or leaves out, which the view
    names."""
    named = {*(variable for variable, _ in table.columns), *table.omitted}
    return tuple(v for v in snap.variables if v.id in named)


def _inputs_read(snap: Snapshot, action: ControlAction) -> tuple[tuple[str, str], ...]:
    """The information flows into the controller of the action and the items they
    carry, as one collection: an event of the action can be the receipt of one."""
    held = _controller(snap, action)
    sink = None if held is None else held[1].id
    flows = tuple(f for f in snap.information_flows if f.sink == sink)
    carried = {f.item for f in flows}
    items = tuple(i for i in snap.information_items if i.id in carried)
    return (collection("controller_inputs", (*flows, *items)),)


def _judged(
    snap: Snapshot,
    pairs: Iterable[tuple[ControlAction, ContextTable]],
    inputs: bool = False,
) -> tuple[Subject, ...]:
    """One subject per action and table. It reads both, the variables of the
    table, the vulnerabilities that a region may name and, when `inputs`, the
    information flows into the controller."""
    reads = (collection("vulnerabilities", snap.vulnerabilities),)
    return tuple(
        Subject(
            key=action.id,
            subjects=(action.id, table.id),
            deps=deps(
                snap,
                (action, table, *_table_variables(snap, table)),
                (*reads, *(_inputs_read(snap, action) if inputs else ())),
            ),
        )
        for action, table in pairs
    )


def region_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed action that has a table."""
    return _judged(snap, _tabled(snap))


def timing_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """As the regions, and the information flows into the controller."""
    return _judged(snap, _tabled(snap), inputs=True)


def duration_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed continuous action that has a table. A stop
    command is an action of its own, judged under its own temporality. It reads
    the information flows into the controller, as the timing does."""
    continuous = (
        (action, table)
        for action, table in _tabled(snap)
        if action.temporality == "continuous"
    )
    return _judged(snap, continuous, inputs=True)


def _linked_reads(snap: Snapshot, action: ControlAction) -> tuple[tuple[str, str], ...]:
    """The vulnerabilities the view shows for the action, as the digest of each
    table they come from. A change to one of those tables reopens the question
    only when it changes the vulnerabilities the view shows."""
    linked = linked_vulnerabilities(snap, action)
    return tuple(collection(name, linked) for name in CANDIDATE_TABLES)


def need_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed action that has a table and per system function.
    It reads the action, the table, the function, the variables the table has a
    column for or leaves out, and the vulnerabilities linked to the action."""
    return tuple(
        Subject(
            key=KEY_JOINER.join((action.id, function.id)),
            subjects=(action.id, table.id, function.id),
            deps=deps(
                snap,
                (action, table, function, *_table_variables(snap, table)),
                _linked_reads(snap, action),
            ),
        )
        for action, table in _tabled(snap)
        for function in snap.system_functions
    )


# Consequences.


def proposal_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The run under `n1`, with the candidate variables of the action as its
    outputs. It adds no record: the selection reads the candidates from the
    snapshot, so the run only records what it saw."""
    outputs = context_variable_candidates(snap, subject.key)
    run = DeterministicRun(
        id="n1",
        action=PROPOSAL_ACTION,
        subject=subject.key,
        scope=subject.scope,
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="produced" if outputs else "no_output",
        outputs=outputs,
        findings=(),
    )
    return CandidateDelta(runs=(run,))


def _new_variable(
    item: NewContextVariable, origin: tuple[ProvenanceRef, ...]
) -> Variable:
    """A variable of the system that no entity holds yet, grounded on the spans
    the reply cites."""
    return Variable(
        id=item.handle,
        subject="system",
        name=item.name,
        computed_from_variables=(),
        basis="source" if item.spans else "inference",
        evidence=evidence(item.spans),
        derived_from=origin,
    )


def _check_candidates(selected: Iterable[str], candidates: tuple[str, ...]) -> None:
    """Raise when the selection names a held variable that is no candidate."""
    for item in selected:
        if item not in candidates and not _HANDLE.fullmatch(item):
            raise ValueError(f"{item} is not a candidate context variable")


def selection_consequence(
    snap: Snapshot, subject: Subject, answer: SelectContextVariablesAnswer
) -> CandidateDelta:
    """The new variables under their handles, then the selection under the next
    handle, and a domain claim for each new variable under the handles after
    those. The selection replaces the ones before it, so what read them goes
    stale."""
    _check_candidates(answer.selected, context_variable_candidates(snap, subject.key))
    origin = provenance(snap, subject)
    declared = [item.handle for item in answer.new]
    (handle,) = next_handles(declared, 1)
    claim_handles = next_handles((*declared, handle), len(declared))
    selection = ContextSelection(
        id=handle, action=subject.key, variables=answer.selected, derived_from=origin
    )
    return CandidateDelta(
        new=added((*(_new_variable(i, origin) for i in answer.new), selection)),
        claims=tuple(
            domain_claim(h, item.handle, item.domain, item.spans, origin)
            for h, item in zip(claim_handles, answer.new, strict=True)
        ),
        change=Change(
            records=frozenset(
                s.id for s in snap.context_selections if s.action == subject.key
            )
        ),
    )


class _Gap(NamedTuple):
    """A selected variable the table leaves out, and why."""

    variable: str
    why: str


def _domain_of(snap: Snapshot, variable: str) -> tuple[str, ...]:
    """The values the active domain claims of `variable` assert, sorted. A claim
    that denies values or says the domain is unknown adds none."""
    claims = (
        claim
        for claim in active_claims(snap, variable, "domain")
        if claim.polarity == "asserts" and claim.status == "known"
    )
    return tuple(sorted({value for claim in claims for value in claim.scope.items}))


def _why_unusable(values: tuple[str, ...]) -> str | None:
    """Why a domain gives no column, or None when it gives one."""
    if not values:
        return "no source states its domain"
    if any(ROW_SEPARATOR in value for value in values):
        return f"a value of its domain holds {ROW_SEPARATOR!r}, which a row cannot hold"
    return None


def _columns_and_gaps(
    snap: Snapshot, variables: Iterable[str]
) -> tuple[tuple[tuple[str, tuple[str, ...]], ...], tuple[_Gap, ...]]:
    """The columns of the variables whose domain is usable, in selection order,
    and the gap of each other variable."""
    graded = tuple(
        (variable, values, _why_unusable(values))
        for variable in variables
        for values in (_domain_of(snap, variable),)
    )
    columns = tuple((v, values) for v, values, why in graded if why is None)
    gaps = tuple(_Gap(v, why) for v, _, why in graded if why is not None)
    return columns, gaps


def _finding(
    handle: str,
    rule: str,
    subjects: tuple[str, ...],
    message: str,
    reads: QuestionDeps,
) -> Finding:
    """An open finding of `rule` under `handle`, citing the run, that decided on
    `reads`."""
    kind = next(spec.kind for spec in RULES if spec.name == rule)
    return Finding(
        id=handle,
        rule=rule,
        kind=kind,
        severity=dict(SEVERITIES)[kind],
        subjects=subjects,
        dependencies=reads,
        status="open",
        message=message,
        derived_from=(RUN_REF,),
    )


def _table_notes(
    action_id: str, gaps: tuple[_Gap, ...], built: TableBuild
) -> tuple[tuple[str, tuple[str, ...], str], ...]:
    """The rule, subjects and message of each note on the table: a variable left
    out, in selection order, then the cut of a covering table."""
    omitted = tuple(
        (
            "uca.domain_unknown",
            (action_id, gap.variable),
            f"the table of {action_id} leaves out {gap.variable}: {gap.why}",
        )
        for gap in gaps
    )
    if built.table.coverage == "exhaustive":
        return omitted
    covering = (
        "uca.table_covering",
        (action_id,),
        f"the table of {action_id} covers pairs of values and does not list every "
        f"row; uncovered pairs: {built.uncovered_pairs}",
    )
    return (*omitted, covering)


def _table_reads(subject: Subject, selection: ContextSelection) -> QuestionDeps:
    """What the table was built from: what its subject reads, with the domain
    claims of the selected variables as the claim pairs a change carries. A
    note on the table reads all of them, because a domain that moves rebuilds the
    whole table and every note on it."""
    held = tuple(c for c in subject.deps.collections if c[0] != DOMAIN_CLAIMS)
    pairs = frozenset(f"{variable}|domain" for variable in selection.variables)
    return subject.deps.model_copy(update={"collections": held, "claims": pairs})


def _replaced_tables(snap: Snapshot, action_id: str) -> Change:
    """The tables of the action before, and the unsafe control actions that rest on
    judgements of them with their seeds, scenarios and factors, which become
    history."""
    tables = frozenset(t.id for t in snap.context_tables if t.action == action_id)
    return Change(records=tables, retired=retired_by(snap, tables))


def table_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The table under `n1`, and a finding for each note on it under the handles
    after. The columns follow the selection; a variable with no usable domain is
    left out of them and named in `omitted`. A note reads the selection, its
    variables and their domain claims, never the table, which has no id yet. The
    table replaces the ones before it, so what read them goes stale."""
    action_id, selection_id = subject.subjects
    selection = next(s for s in snap.context_selections if s.id == selection_id)
    columns, gaps = _columns_and_gaps(snap, selection.variables)
    built = build_table("n1", action_id, columns, tuple(g.variable for g in gaps))
    table = built.table.model_copy(update={"derived_from": (RUN_REF,)})
    notes = _table_notes(action_id, gaps, built)
    reads = _table_reads(subject, selection)
    return CandidateDelta(
        new=added((table,)),
        findings=tuple(
            _finding(f"n{n}", *note, reads) for n, note in enumerate(notes, 2)
        ),
        change=_replaced_tables(snap, action_id),
    )


def _table_of(snap: Snapshot, subject: Subject) -> ContextTable:
    """The table a judgement subject names, as its second element."""
    return next(t for t in snap.context_tables if t.id == subject.subjects[1])


def _check_context(table: ContextTable, context: Cube) -> None:
    """Raise when the context names a variable that is no column of the table or
    a value its column does not hold."""
    domains = dict(table.columns)
    for entry in context:
        if entry.var not in domains:
            raise ValueError(_no_column(table, entry.var))
        stray = sorted(entry.values - set(domains[entry.var]))
        if stray:
            held = ", ".join(domains[entry.var])
            raise ValueError(
                f"{stray[0]!r} is not a value of {entry.var} in {table.id}; "
                f"the values of {entry.var} are {held}"
            )


def _no_column(table: ContextTable, var: str) -> str:
    """The correction for a region that names a variable the table has no column
    for: the columns it has, and the reply that fits a question the table cannot
    answer."""
    held = "; ".join(f"{v} ({', '.join(values)})" for v, values in table.columns)
    columns = f"the columns are {held}" if held else f"{table.id} has no columns"
    left_out = (
        f"; {var} was left out because no source states its domain"
        if var in table.omitted
        else ""
    )
    head = f"{var} is not a column of {table.id}; {columns}{left_out}. "
    way_out = f"reply with kind not_assessable and name {var} in missing_input"
    if held:
        return (
            f"{head}Leave {var} out of the context of the region; a region with "
            f"context [] covers every row. The other choice is to {way_out}"
        )
    return (
        f"{head}To judge the action in general, reply with kind answer and a "
        f"region whose context is []. Otherwise {way_out}"
    )


def _judgement(
    handle: str,
    subject: Subject,
    table: ContextTable,
    region: JudgedRegion,
    shape: dict[str, object],
    origin: tuple[ProvenanceRef, ...],
) -> RegionJudgement:
    """The judgement of one region, with the fields `shape` adds to the type."""
    _check_context(table, region.context)
    fields = {"parameter": None, "timing": None, "duration": None, **shape}
    return RegionJudgement(
        id=handle,
        action=subject.subjects[0],
        table=table.id,
        cube=tuple(sorted(region.context)),
        verdict=region.verdict,
        vulnerabilities=region.vulnerabilities,
        scope_assumptions=region.scope_assumptions,
        rationale=region.rationale,
        derived_from=origin,
        **fields,
    )


def _replaced_by(snap: Snapshot, subject: Subject, action: str) -> Change:
    """The records that the earlier answers of the question of `action` about the
    subject made. A new answer replaces them, so what read them goes stale, and the
    unsafe control actions derived from them, with their seeds, scenarios and
    factors, become history."""
    question = QuestionKey(action=action, subject=subject.key, scope=subject.scope)
    made = frozenset(r.id for r in made_by(snap, question))
    return Change(records=made, retired=retired_by(snap, made))


def _judged_regions(
    snap: Snapshot,
    subject: Subject,
    action: str,
    regions: tuple[JudgedRegion, ...],
    shape: Callable[[JudgedRegion], dict[str, object]],
) -> CandidateDelta:
    """One judgement for each region of the answer to the question of `action`,
    under the handles `n1`, `n2`, ... The judgements replace those of the earlier
    answers to the question."""
    table = _table_of(snap, subject)
    origin = provenance(snap, subject)

    def build(handle: str, region: JudgedRegion) -> RegionJudgement:
        return _judgement(handle, subject, table, region, shape(region), origin)

    return CandidateDelta(
        new=numbered(regions, build), change=_replaced_by(snap, subject, action)
    )


def providing_consequence(
    snap: Snapshot, subject: Subject, answer: JudgeProvidingAnswer
) -> CandidateDelta:
    """The regions as judgements of providing. A parameter belongs to an action
    that has parameters."""
    action = get(snap, subject.key)
    if not action.params and any(r.parameter for r in answer.regions):
        raise ValueError(f"{action.id} has no parameter")
    return _judged_regions(
        snap,
        subject,
        "judge_providing",
        answer.regions,
        lambda r: {"type": "provided", "parameter": r.parameter},
    )


def not_providing_consequence(
    snap: Snapshot, subject: Subject, answer: JudgeNotProvidingAnswer
) -> CandidateDelta:
    """The regions as judgements of not providing."""
    return _judged_regions(
        snap,
        subject,
        "judge_not_providing",
        answer.regions,
        lambda r: {"type": "not_provided"},
    )


def timing_consequence(
    snap: Snapshot, subject: Subject, answer: JudgeTimingAnswer
) -> CandidateDelta:
    """The regions as judgements of the timing type each names."""
    return _judged_regions(
        snap,
        subject,
        "judge_timing",
        answer.regions,
        lambda r: {"type": r.type, "timing": r.timing},
    )


def duration_consequence(
    snap: Snapshot, subject: Subject, answer: JudgeDurationAnswer
) -> CandidateDelta:
    """The regions as judgements of the duration type each names."""
    return _judged_regions(
        snap,
        subject,
        "judge_duration",
        answer.regions,
        lambda r: {"type": r.type, "duration": r.duration},
    )


def need_consequence(
    snap: Snapshot, subject: Subject, answer: JudgeFunctionNeedAnswer
) -> CandidateDelta:
    """One function judgement for each region. The function a region names is the
    one the question asks about. The judgements replace those of the earlier
    answers to the question."""
    table = _table_of(snap, subject)
    function = subject.subjects[2]
    origin = provenance(snap, subject)

    def build(handle: str, region: NeedRegion) -> FunctionJudgement:
        _check_context(table, region.context)
        stray = next((f for f in region.functions if f != function), None)
        if stray is not None:
            raise ValueError(f"{stray} is not the function {subject.key} asks")
        return FunctionJudgement(
            id=handle,
            action=subject.subjects[0],
            table=table.id,
            cube=tuple(sorted(region.context)),
            functions=region.functions,
            verdict=region.verdict,
            rationale=region.rationale,
            derived_from=origin,
        )

    return CandidateDelta(
        new=numbered(answer.regions, build),
        change=_replaced_by(snap, subject, "judge_function_need"),
    )


# The cells, the unsafe control actions and what the controller knows.


def _over_judgements(
    snap: Snapshot,
    *,
    tables: tuple[str, ...] = (),
    functions: bool = False,
    unjudged: bool = False,
) -> tuple[Subject, ...]:
    """One subject per confirmed action and its current table, in snapshot order.
    It reads the action, the table and the region judgements of the table, and
    optionally the function judgements of the table and the whole `tables` named,
    in that order: the vulnerabilities a cell may name, and the judgements of every
    table that a finding reads to see a record added later.
    A table no region judges is left out unless `unjudged`."""
    reads = tuple(collection(name, getattr(snap, name)) for name in tables)
    subjects = []
    for action, table in _tabled(snap):
        held = judgements_on(snap, table)
        if not held and not unjudged:
            continue
        needed = needs_on(snap, table) if functions else ()
        subjects.append(
            Subject(
                key=action.id,
                subjects=(action.id, table.id),
                deps=deps(
                    snap,
                    (action, table, *held, *needed),
                    reads,
                ),
            )
        )
    return tuple(subjects)


def cell_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed action whose current table has region judgements.
    It reads the vulnerabilities, because a cell is made for each of them."""
    return _over_judgements(snap, tables=("vulnerabilities",))


def contradiction_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """As the cells, without the vulnerabilities: a contradiction lies between
    judgements that name them already."""
    return _over_judgements(snap)


def conflict_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """As the cells, and the function judgements of the table. It also reads the
    region and function judgements of every table, because a judgement added for
    another table stales the conflicts that read it."""
    return _over_judgements(
        snap,
        tables=("vulnerabilities", "region_judgements", "function_judgements"),
        functions=True,
    )


def unassessed_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed action that has a table, judged or not. It also
    reads the region judgements of every table."""
    return _over_judgements(
        snap, tables=("vulnerabilities", "region_judgements"), unjudged=True
    )


def _controller(
    snap: Snapshot, action: ControlAction
) -> tuple[ResponsibilityAllocation, Entity] | None:
    """The latest allocation of the first responsibility that issues the action
    and has a holder, and the entity that holds it; None when the action has no
    issuer or nobody holds one. The issuers share one holder."""
    found = (allocation_of(snap, issuer) for issuer in action.issuers)
    allocation = next((a for a in found if a is not None), None)
    return None if allocation is None else (allocation, get(snap, allocation.holder))


def _event(uca: UCA) -> EventRef | None:
    """The event the timing or the duration of the unsafe control action refers to."""
    spec = uca.timing if uca.timing is not None else uca.duration
    return None if spec is None else spec.reference


def _words_read(snap: Snapshot, uca: UCA) -> tuple[Record, ...]:
    """The records the words of the unsafe control action come from: the action,
    its controller, the variables of the context and the variables and the event
    that the sentences name."""
    action = get(snap, uca.action)
    event = _event(uca)
    named = (
        *(entry.var for entry in uca.context),
        *uca.qualified_by,
        *(() if event is None else (event.ref,)),
    )
    found = (find(snap, item) for item in dict.fromkeys(named))
    controller = _controller(snap, action) or ()
    return (uca, action, *controller, *(r for r in found if r is not None))


def render_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per unsafe control action. It reads the records that give the
    sentences their words."""
    return tuple(
        Subject(
            key=uca.id,
            subjects=(uca.id, uca.action),
            deps=deps(snap, _words_read(snap, uca)),
        )
        for uca in current_ucas(snap)
    )


def _claims_read(snap: Snapshot, pairs: frozenset[str]) -> tuple[tuple[str, str], ...]:
    """The claims on the `pairs` and the resolutions that settle which of them
    stand, each as one collection. A claim added to a pair, or a resolution of its
    conflict, changes what the chain finds, though the pairs stay the same."""
    on_pairs = (c for c in snap.claims if f"{c.subject}|{c.attribute}" in pairs)
    return (
        collection("chain_claims", on_pairs),
        collection("claim_resolutions", snap.claim_resolutions),
    )


def _on_variable(snap: Snapshot, uca_id: str, variable: str) -> tuple[Belief, ...]:
    """The beliefs of the issuers of the action of the unsafe control action that
    represent the variable."""
    issuers = get(snap, get(snap, uca_id).action).issuers
    return tuple(
        b for b in snap.beliefs if b.holder in issuers and variable in b.represents
    )


def _whose[R: Record](
    records: Iterable[R], field: str, wanted: Iterable[str]
) -> tuple[R, ...]:
    """The records whose `field` is one of `wanted`, in the order held."""
    named = set(wanted)
    return tuple(r for r in records if getattr(r, field) in named)


def _shown_chain(snap: Snapshot, uca_id: str, variable: str) -> tuple[Record, ...]:
    """What the view of the question shows of the chain: the beliefs of the issuer
    about the variable, their updates, the flows of the updates and the items the
    flows carry."""
    beliefs = _on_variable(snap, uca_id, variable)
    updates = _whose(snap.belief_updates, "belief", (b.id for b in beliefs))
    flows = _whose(snap.information_flows, "id", (u.flow for u in updates))
    items = _whose(snap.information_items, "id", (f.item for f in flows))
    return (*beliefs, *updates, *flows, *items)


def _chain_deps(
    snap: Snapshot, uca_id: str, variable: str, reads_assessments: bool
) -> QuestionDeps:
    """What the chain from the unsafe control action to the claims about the
    variable reads, and the variable. The assessments of the pair are part of the
    chain; only the check reads them, and it also reads the claims themselves,
    where a question is stale as soon as a claim names one of its pairs."""
    read = chain_facts(snap, uca_id, variable).dependencies
    skipped = set() if reads_assessments else {a.id for a in snap.context_knowledge}
    records = {(item, rev) for item, rev in read.records if item not in skipped}
    records.add((variable, get(snap, variable).rev))
    records |= {(r.id, r.rev) for r in _shown_chain(snap, uca_id, variable)}
    claims = (
        (*read.collections, *_claims_read(snap, read.claims))
        if reads_assessments
        else ()
    )
    return deps(snap, (), claims).model_copy(
        update={"claims": read.claims, "records": tuple(sorted(records))}
    )


def _chain_subjects(snap: Snapshot, reads_assessments: bool) -> tuple[Subject, ...]:
    """One subject per unsafe control action and variable of its context. A
    variable the table left out is no part of the context, so it is not asked."""
    return tuple(
        _chain_subject(snap, uca.id, entry.var, reads_assessments)
        for uca in current_ucas(snap)
        for entry in uca.context
    )


def _chain_subject(
    snap: Snapshot, uca_id: str, variable: str, reads_assessments: bool
) -> Subject:
    return Subject(
        key=KEY_JOINER.join((uca_id, variable)),
        subjects=(uca_id, variable),
        deps=_chain_deps(snap, uca_id, variable, reads_assessments),
    )


def _locate_chain_subject(
    snap: Snapshot, key: str, reads_assessments: bool
) -> Subject | None:
    """The first subject `_chain_subjects` gives under `key`, built alone."""
    return next(
        (
            _chain_subject(snap, uca.id, entry.var, reads_assessments)
            for uca in current_ucas(snap)
            for entry in uca.context
            if KEY_JOINER.join((uca.id, entry.var)) == key
        ),
        None,
    )


def locate_knowledge_check_subject(snap: Snapshot, key: str) -> Subject | None:
    """The subject of `knowledge_check_subjects` under `key`, built alone."""
    return _locate_chain_subject(snap, key, True)


def knowledge_check_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """The pairs of an unsafe control action and a context variable, with the
    chain and the assessments they read."""
    return _chain_subjects(snap, True)


def knowledge_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """The same pairs, reading the chain but no assessment, so an answer does not
    reopen its own question."""
    return _chain_subjects(snap, False)


def _about(snap: Snapshot, vulnerability: Vulnerability) -> tuple[Variable, ...]:
    """The variables the vulnerability is about that the snapshot holds."""
    return tuple(x for x in snap.variables if x.id in vulnerability.about)


def explanation_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per vulnerability that no unsafe control action that stands
    cites. It reads the vulnerability, the variables it is about with their
    domain claims, the unsafe control actions that can reach it (`related_ucas`),
    which the derivation made from judgements, and the confirmed control actions,
    which the view lists. The unsafe control action of another controller, which a
    later step makes from a seed, and one that cannot reach the vulnerability,
    leave it as it is."""
    cited = {v for uca in judged_ucas(snap) for v in uca.vulnerabilities}
    actions = collection("control_actions", _confirmed(snap))
    return tuple(
        Subject(
            key=v.id,
            subjects=(v.id,),
            deps=deps(
                snap,
                (v, *_about(snap, v)),
                (collection("ucas", related_ucas(snap, v)), actions),
                (f"{x.id}|domain" for x in _about(snap, v)),
            ),
        )
        for v in snap.vulnerabilities
        if v.id not in cited
    )


def _count(number: int, noun: str) -> str:
    """The number with its noun in the right form: `1 row`, `2 rows`."""
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _by_the_run(records: Iterable[Record]) -> tuple[NewRecord, ...]:
    """Each record under its handle, citing the run."""
    return added(r.model_copy(update={"derived_from": (RUN_REF,)}) for r in records)


class _Expanded(NamedTuple):
    table: ContextTable
    judgements: tuple[RegionJudgement, ...]
    cells: tuple[CellAssessment, ...]


def _expanded(snap: Snapshot, subject: Subject) -> _Expanded:
    """The table the subject names, its region judgements and the cells they
    expand into, with a cell for each vulnerability of the analysis."""
    table = _table_of(snap, subject)
    held = judgements_on(snap, table)
    vulnerabilities = tuple(v.id for v in snap.vulnerabilities)
    return _Expanded(table, held, expand_cells(table, held, vulnerabilities))


def expand_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The cells of the table as records under `n1`, `n2`, ..."""
    return CandidateDelta(new=_by_the_run(_expanded(snap, subject).cells))


class _Contradiction(NamedTuple):
    type: str
    vulnerability: str
    rows: tuple[str, ...]


def _contradicted(
    found: Iterable[tuple[str, str, str, str]],
) -> tuple[_Contradiction, ...]:
    """The rows of each type and vulnerability that judgements dispute, ordered by
    type and vulnerability."""
    rows: dict[tuple[str, str], set[str]] = {}
    for row, type_, vulnerability, _ in found:
        rows.setdefault((type_, vulnerability), set()).add(row)
    return tuple(
        _Contradiction(type_, vulnerability, tuple(sorted(held)))
        for (type_, vulnerability), held in sorted(rows.items())
    )


def _rows_text(rows: tuple[str, ...]) -> str:
    """The first rows, and how many more there are."""
    shown = ", ".join(rows[:ROWS_SHOWN])
    if len(rows) <= ROWS_SHOWN:
        return shown
    return f"{shown}, and {len(rows) - ROWS_SHOWN} more"


def _correction(table_id: str, disputes: Iterable[_Contradiction]) -> str:
    """What a judging action is told when its regions disagree."""
    clauses = "; ".join(
        f"{d.type} for {d.vulnerability} in {_rows_text(d.rows)}" for d in disputes
    )
    return (
        f"In {table_id}, regions of your earlier answers judge the same rows both "
        f"hazardous and excluded: {clauses}. Judge these rows again so that no row "
        "is both hazardous and excluded for one vulnerability."
    )


# The judgements of one judging action, each as its id and revision.
_Given = frozenset[tuple[str, int]]


def _given(judgements: Iterable[RegionJudgement], judge: str) -> _Given:
    """The judgements among `judgements` that the judging action `judge` gave."""
    return frozenset((j.id, j.rev) for j in judgements if JUDGE_OF[j.type] == judge)


def _sent_back(
    snap: Snapshot, table: ContextTable, run: DeterministicRun
) -> set[tuple[str, _Given]]:
    """The judging actions that the check of `run` sent back on `table`, each with
    the judgements it had given then: those that gave a type which the judgements
    the run read dispute. The run read each judgement at the revision its
    dependencies name."""
    read = set(run.deps.records)
    held = tuple(j for j in snap.region_judgements if (j.id, j.rev) in read)
    judges = {JUDGE_OF[d.type] for d in _contradicted(contradictions(table, held))}
    return {(judge, _given(held, judge)) for judge in judges}


def _checks_of(snap: Snapshot, table: ContextTable) -> tuple[DeterministicRun, ...]:
    """The runs of the contradiction check that read `table`, oldest first."""
    return tuple(
        run
        for run in snap.deterministic_runs
        if run.action == CONTRADICTORY_ACTION
        and run.subject == table.action
        and any(item == table.id for item, _ in run.deps.records)
    )


def _corrections_had(snap: Snapshot, table: ContextTable) -> set[tuple[str, _Given]]:
    """The corrections the judging actions have had on `table`, each as the action
    and the judgements it had given when a run of the check that read the table
    sent it back. A correction is the judgements the action gave, not the run: a
    run that came before the action answered again names the judgements of the run
    before, so it adds none. An invalid reply gives no judgement and is no
    correction of the check, and neither is a correction on an older table. A run
    that the bound kept from reopening a question still counts, which cannot
    reopen it."""
    return {
        sent for run in _checks_of(snap, table) for sent in _sent_back(snap, table, run)
    }


def _reopened(
    snap: Snapshot,
    table: ContextTable,
    disputes: Iterable[_Contradiction],
    max_corrections: int,
) -> tuple[QuestionUpdate, ...]:
    """One update for each judging action that gave a disputed type, reopening
    its question for the action. Each reopening is a correction on the table, and
    a question that has had `max_corrections` of them on it stays answered. An
    action gets no update when an earlier run already sent it back for the
    judgements it has now: its question is open already, or the engine ended it,
    and a second correction for the same judgements is none."""
    by_judge: dict[str, list[_Contradiction]] = {}
    for dispute in disputes:
        by_judge.setdefault(JUDGE_OF[dispute.type], []).append(dispute)
    had = _corrections_had(snap, table)
    held = judgements_on(snap, table)
    count = Counter(judge for judge, _ in had)
    return tuple(
        QuestionUpdate(
            key=QuestionKey(action=judge, subject=table.action),
            status="open",
            correction=_correction(table.id, group),
        )
        for judge, group in by_judge.items()
        if (judge, _given(held, judge)) not in had and count[judge] < max_corrections
    )


def contradiction_consequence(
    snap: Snapshot,
    subject: Subject,
    *,
    max_corrections: int = Budgets().max_corrections,
) -> CandidateDelta:
    """One finding for each type and vulnerability that regions judge both
    hazardous and excluded, and the reopened questions of the judging actions.
    A question reopens at most `max_corrections` times for one table; after that
    the finding stays open for a person. The runs of this check that read the table
    count the corrections, one for each set of judgements that a run sent the
    action back with. A reply that was invalid does not count, nor does a run that
    another action's judgements caused, and a new table starts at none."""
    table = _table_of(snap, subject)
    disputes = _contradicted(contradictions(table, judgements_on(snap, table)))
    findings = tuple(
        _finding(
            f"n{n}",
            "uca.contradictory_judgements",
            (table.action, table.id, d.vulnerability),
            f"the {d.type} judgements of {table.id} disagree on {d.vulnerability}: "
            f"a region judges it hazardous and another excludes it, in "
            f"{_count(len(d.rows), 'row')}",
            subject.deps,
        )
        for n, d in enumerate(disputes, 1)
    )
    return CandidateDelta(
        findings=findings,
        question_updates=_reopened(snap, table, disputes, max_corrections),
    )


def _labels(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    """The name of each variable, to put the context in words."""
    return tuple((v.id, v.name) for v in snap.variables)


def _conflict_finding(
    handle: str,
    conflict: ControlConflict,
    labels: tuple[tuple[str, str], ...],
    reads: QuestionDeps,
) -> Finding:
    """The finding of one conflict, naming its context and what conflicts."""
    where = render_context(conflict.context, labels) or "every row"
    vulnerabilities = ", ".join(conflict.vulnerabilities)
    if conflict.kind == "act_and_inaction":
        rule = "uca.control_conflict"
        subjects = (conflict.action, *conflict.vulnerabilities)
        what = f"providing the action and leaving it out both lead to {vulnerabilities}"
    else:
        rule = "uca.functional_conflict"
        subjects = (conflict.action, *conflict.functions, *conflict.vulnerabilities)
        what = (
            f"providing the action leads to {vulnerabilities}, and the action is "
            f"needed for {', '.join(conflict.functions)}"
        )
    message = f"{conflict.action} meets conflicting requirements where {where}: {what}"
    return _finding(handle, rule, subjects, message, reads)


def _conflict_reads(subject: Subject, conflict: ControlConflict) -> QuestionDeps:
    """What a conflict read: what its subject reads, which holds the tables that a
    record added later can settle it through. A region judgement added later can
    make a hazardous cell unresolved; a function judgement can make a function not
    needed, which only settles the conflict between a function and a
    vulnerability, so the other conflict reads no function judgement."""
    if conflict.kind != "act_and_inaction":
        return subject.deps
    held = tuple(c for c in subject.deps.collections if c[0] != "function_judgements")
    return subject.deps.model_copy(update={"collections": held})


def conflict_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The conflicts of the cells as records, then one finding for each under the
    handles after them. A finding reads no conflict, which has no id yet."""
    table, _, cells = _expanded(snap, subject)
    conflicts = control_conflicts(table, cells, needs_on(snap, table))
    labels = _labels(snap)
    findings = tuple(
        _conflict_finding(f"n{n}", conflict, labels, _conflict_reads(subject, conflict))
        for n, conflict in enumerate(conflicts, len(conflicts) + 1)
    )
    return CandidateDelta(new=_by_the_run(conflicts), findings=findings)


def _types_of(action: ControlAction) -> tuple[str, ...]:
    """The types of unsafe control action the action can have."""
    if action.temporality == "continuous":
        return (*DISCRETE_TYPES, *DURATION_TYPES)
    return DISCRETE_TYPES


def _unassessed_note(
    table: ContextTable, type_: str, cells: tuple[CellAssessment, ...]
) -> str | None:
    """What is unassessed of one type, or None when every cell of it is decided."""
    of_type = tuple(c for c in cells if c.type == type_)
    gaps = unassessed(of_type)
    if gaps:
        names = ", ".join(sorted({c.vulnerability for c in gaps}))
        return (
            f"{_count(len(gaps), 'cell')} of {type_} in {table.id} are unassessed: "
            f"no region decides them for {names}"
        )
    if not of_type:
        return (
            f"no judgement of {type_} covers {table.id}: all "
            f"{_count(len(table.rows), 'row')} are unassessed"
        )
    return None


def unassessed_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """One finding for each type with cells no region decides, and one for each
    type no judgement covers."""
    action = get(snap, subject.subjects[0])
    table, _, cells = _expanded(snap, subject)
    notes = (_unassessed_note(table, t, cells) for t in _types_of(action))
    findings = tuple(
        _finding(
            f"n{n}", "uca.unassessed_cells", (action.id, table.id), note, subject.deps
        )
        for n, note in enumerate(filter(None, notes), 1)
    )
    return CandidateDelta(findings=findings)


def derive_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The unsafe control actions the hazardous cells minimise to, with no
    statement yet. The run replaces the runs of the action before it, so the unsafe
    control actions they made, with their seeds, loss scenarios and factors, become
    history."""
    table, judgements, cells = _expanded(snap, subject)
    retired = retired_by_run(snap, DERIVE_ACTION, subject.key, subject.scope)
    return CandidateDelta(
        new=_by_the_run(derive_uca_drafts(table, cells, judgements)),
        change=Change(retired=retired),
    )


def _words(label: str) -> str:
    """A label read as words."""
    return label.replace("_", " ")


def _event_name(snap: Snapshot, event: EventRef | None) -> str | None:
    """What a sentence calls the event: the name of a variable or the label of an
    action. Any other event stays with its id."""
    record = None if event is None else find(snap, event.ref)
    if isinstance(record, Variable):
        return record.name
    if isinstance(record, ControlAction):
        return _words(record.label)
    return None


def _names(snap: Snapshot, uca: UCA, action: ControlAction) -> Names:
    """The words the unsafe control action is rendered with. The controller is the
    entity that holds the issuing responsibility, else the controller unnamed."""
    controller = _controller(snap, action)
    params = action.params
    return Names(
        controller=f"The {'controller' if controller is None else controller[1].name}",
        action=_words(action.label),
        context=render_context(uca.context, _labels(snap)),
        other_action=_event_name(snap, _event(uca)),
        param=_words(params[0].name) if len(params) == 1 else None,
    )


def _qualification(snap: Snapshot, uca: UCA) -> str:
    """The clause for each variable the table left out, so the sentence holds
    whatever its values are."""
    return "".join(
        f", whatever {get(snap, var).name} is (its values are unknown)"
        for var in uca.qualified_by
    )


def _constraint_of(snap: Snapshot, uca: UCA, statement: str) -> tuple[NewRecord, ...]:
    """The controller constraint of the unsafe control action, unless it has one."""
    if any(c.uca == uca.id for c in snap.controller_constraints):
        return ()
    return _by_the_run(
        (ControllerConstraint(id="n1", uca=uca.id, statement=statement),)
    )


def render_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The statement of the unsafe control action as an edit of the revision read,
    and a controller constraint under `n1` when it has none."""
    uca = get(snap, subject.subjects[0])
    names = _names(snap, uca, get(snap, uca.action))
    tail = _qualification(snap, uca)
    return CandidateDelta(
        edits=revision_of(uca, (("statement", render_uca(uca, names) + tail),)),
        new=_constraint_of(snap, uca, render_constraint(uca, names) + tail),
    )


def knowledge_check_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The findings of the chain of the unsafe control action and the variable,
    under the handles `n1`, `n2`, ..."""
    uca_id, variable = subject.subjects
    found = chain_findings(snap, uca_id, variable, next_id=1)
    return CandidateDelta(
        findings=tuple(
            f.model_copy(update={"id": f"n{n}", "derived_from": (RUN_REF,)})
            for n, f in enumerate(found, 1)
        )
    )


def _beliefs_about(snap: Snapshot, issuers: tuple[str, ...], variable: str) -> set[str]:
    """The beliefs of the issuers that represent the variable."""
    return {
        b.id for b in snap.beliefs if b.holder in issuers and variable in b.represents
    }


def _first_outside(items: Iterable[str], allowed: set[str]) -> str | None:
    """The first of the items that `allowed` lacks, or None."""
    return next((item for item in items if item not in allowed), None)


def _check_knowledge(
    snap: Snapshot, uca: UCA, variable: str, answer: AssessContextKnowledgeAnswer
) -> None:
    """Raise when the answer names a belief the issuer does not hold about the
    variable, or a flow that feeds none of them."""
    action = get(snap, uca.action)
    held = _beliefs_about(snap, action.issuers, variable)
    stray = _first_outside(answer.beliefs, held)
    if stray is not None:
        raise ValueError(
            f"{stray} is not a belief of the issuer of {action.id} about {variable}"
        )
    fed = {u.flow for u in snap.belief_updates if u.belief in held}
    stray = _first_outside(answer.flows, fed)
    if stray is not None:
        raise ValueError(
            f"{stray} does not feed a belief of the issuer about {variable}"
        )


def knowledge_consequence(
    snap: Snapshot, subject: Subject, answer: AssessContextKnowledgeAnswer
) -> CandidateDelta:
    """The assessment of the pair, citing the answer, the unsafe control action
    and the variable. It replaces the assessments of the earlier answers to the
    question."""
    uca_id, variable = subject.subjects
    _check_knowledge(snap, get(snap, uca_id), variable, answer)
    record = ContextKnowledgeAssessment(
        id="n1",
        uca=uca_id,
        variable=variable,
        beliefs=answer.beliefs,
        flows=answer.flows,
        verdict=answer.verdict,
        reason=answer.reason,
        evidence=evidence(answer.spans),
        derived_from=provenance(snap, subject),
    )
    return CandidateDelta(
        new=added((record,)), change=_replaced_by(snap, subject, KNOWLEDGE_ACTION)
    )


def explanation_consequence(
    snap: Snapshot, subject: Subject, answer: ExplainUncitedVulnerabilityAnswer
) -> CandidateDelta:
    """A finding for a gap, and nothing for a vulnerability that is explained."""
    held = {uca.id for uca in judged_ucas(snap)}
    for uca in answer.ucas:
        if uca not in held:
            raise ValueError(f"{uca} is not an unsafe control action")
    if answer.disposition != "gap":
        return CandidateDelta()
    message = f"no unsafe control action cites {subject.key}: {answer.reason}"
    finding = _finding(
        "n1", "uca.vulnerability_uncited", (subject.key,), message, subject.deps
    )
    return CandidateDelta(
        findings=(
            finding.model_copy(update={"derived_from": provenance(snap, subject)}),
        )
    )


# The actions.


PROPOSE_CONTEXT_VARIABLES = ActionSpec(
    name=PROPOSAL_ACTION,
    title="List the variables that can give one control action its context",
    renamed_from=("U1",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(
        Citation(source=THESIS, locator="sections 3.1 and 3.2, context variables"),
        Citation(source=SOURCE, locator="p. 46, belief categories"),
    ),
    substitutions=(
        "The thesis takes the context variables of an action as given. This "
        "action lists the variables the analysis already ties to the action, "
        "from the vulnerabilities its issuer's constraints trace to, the "
        "entities on its path and the beliefs of its issuer, and it adds none.",
    ),
    procedure=(
        "Read the control action, the responsibility that issues it and the "
        "control flows that carry it.",
        "Collect the variables of the vulnerabilities that the system "
        "constraints of the issuing responsibility trace to.",
        "Collect the variables that the entities receiving or relaying the "
        "action hold.",
        "Collect the variables that the beliefs of the issuer represent, "
        "including its beliefs about its previous actions.",
        "Record the variables in id order as the outputs of the run, and invent none.",
    ),
    enumerate=proposal_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=proposal_consequence,
    creates=(),
    revises=(),
    requires=(
        "derive_system_constraints",
        "allocate_variables",
        "identify_beliefs",
        "trace_control_paths",
        "apply_structure_revisions",
        "assess_coordination",
    ),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current action and the records its candidates come from.",
)

SELECT_CONTEXT_VARIABLES = ActionSpec(
    name="select_context_variables",
    title="Choose the context variables of one control action",
    renamed_from=("U2",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(source=THESIS, locator="sections 3.1 and 3.2, context variables"),
        Citation(
            source=SOURCE, locator="pp. 34 to 41, identifying unsafe control actions"
        ),
    ),
    substitutions=(
        "The thesis leaves the choice of context variables to the analyst. This "
        "action asks for the choice as a list of proposed variables to keep and "
        "new variables to add, each new one with the values it may take, and "
        "the order of the list becomes the order of the table columns.",
    ),
    procedure=(
        "Read the control action, its issuer, the candidate variables with "
        "the values each may take and the sentences of the use case.",
        "Keep each candidate whose value can make the action safe in one "
        "context and unsafe in another.",
        "Add a variable the candidates lack when the sources name a condition "
        "that decides whether the action is safe. Declare it under a handle, "
        "with a name that states what is true of the system and the values it "
        "may take.",
        "List the variables of the context in the order the table shows them, "
        "and name each new variable by its handle.",
        "Cite the sentences that mention each new variable; leave the citation "
        "empty only for a variable you infer.",
        "Leave out a variable whose value would not change whether the action is safe.",
    ),
    enumerate=selection_subjects,
    view=FAMILY,
    concepts=(
        "control_action",
        "context_variable",
        "domain",
        "belief",
        "vulnerability",
    ),
    allowed_extensions=("loss_statements", "tool_schema"),
    question=template_path("select_context_variables"),
    answer=AnswerSchema(content=SelectContextVariablesAnswer),
    consequence=selection_consequence,
    creates=("ContextSelection", "Variable", "Claim"),
    revises=(),
    requires=(PROPOSAL_ACTION,),
    gates=(TABLE_ACTION,),
    stop_when="The enumerator yields no new subject: every confirmed control "
    "action has its context variables chosen against the current candidates.",
)

BUILD_CONTEXT_TABLE = ActionSpec(
    name=TABLE_ACTION,
    title="Build the context table of one control action",
    renamed_from=("U3",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(Citation(source=THESIS, locator="section 4.2, context tables"),),
    substitutions=(
        "The thesis lists every combination of values of the context "
        f"variables. This action lists every row while the product holds at "
        f"most {ROW_BUDGET} rows and a pairwise cover of the values beyond "
        "that, leaves out a variable whose domain no source states, and "
        "reports each cut as a finding.",
    ),
    procedure=(
        "Read the latest selection of the action and the domain claims of each "
        "selected variable.",
        "Give each variable a column of the values its active domain claims "
        "assert, in sorted order, and keep the order of the selection.",
        "Leave a variable out when no active claim states its domain or a "
        "value holds the row separator, and report it as a gap.",
        f"List every combination of the column values as one row when the "
        f"product holds at most {ROW_BUDGET} rows.",
        "Otherwise list rows until every pair of values of every two columns "
        "shows in some row or the budget ends, and report the table as "
        "covering with the number of pairs left.",
    ),
    enumerate=table_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=table_consequence,
    creates=("ContextTable", "Finding"),
    revises=(),
    requires=("select_context_variables",),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current selection and the domains of its variables.",
)

JUDGE_PROVIDING = ActionSpec(
    name="judge_providing",
    title="Judge the regions where providing one control action is hazardous",
    renamed_from=("U4",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(
            source=THESIS,
            locator="section 3.3.1 and Table 6, providing a control action",
        ),
        Citation(source=SOURCE, locator="p. 41, parameter values"),
    ),
    substitutions=(),
    procedure=(
        "Read the control action, its context table and the vulnerabilities of "
        "the analysis.",
        "Split the rows of the table into regions. Give each region as the "
        "variables it fixes and the values each may take; a region that fixes "
        "no variable covers every row.",
        "Judge providing the action in each region: hazardous when it leads to "
        "a vulnerability, excluded when it does not, unresolved when the "
        "sources do not settle it.",
        "Name the vulnerabilities a hazardous region leads to and the "
        "vulnerabilities an excluded region considered. Name none for an "
        "unresolved region.",
        "State what an exclusion assumes as scope assumptions.",
        "When the action has parameters, name the parameter that makes a "
        "hazardous region unsafe: excessive, insufficient or wrong direction.",
        "Give the reason for each region in one sentence, and leave out a "
        "region you do not judge.",
    ),
    enumerate=region_subjects,
    view=FAMILY,
    concepts=(
        "control_action",
        "context_table",
        "region",
        "vulnerability",
        "verdict",
        "parameter",
    ),
    allowed_extensions=EXTENSIONS,
    question=template_path("judge_providing"),
    answer=AnswerSchema(content=JudgeProvidingAnswer),
    consequence=providing_consequence,
    creates=("RegionJudgement",),
    revises=(),
    requires=(TABLE_ACTION,),
    gates=(CONTRADICTORY_ACTION, CONFLICTS_ACTION, UNASSESSED_ACTION),
    stop_when="The enumerator yields no new subject: every action with a table "
    "has its regions judged for providing.",
    dedupes=False,
)

JUDGE_NOT_PROVIDING = ActionSpec(
    name="judge_not_providing",
    title="Judge the regions where not providing one control action is hazardous",
    renamed_from=("U5",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(
            source=THESIS, locator="section 3.3.2, not providing a control action"
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the control action, its context table and the vulnerabilities of "
        "the analysis.",
        "Split the rows of the table into regions. Give each region as the "
        "variables it fixes and the values each may take; a region that fixes "
        "no variable covers every row.",
        "Judge leaving the action out in each region: hazardous when it leads "
        "to a vulnerability, excluded when it does not, unresolved when the "
        "sources do not settle it.",
        "Name the vulnerabilities a hazardous region leads to and the "
        "vulnerabilities an excluded region considered. Name none for an "
        "unresolved region.",
        "State what an exclusion assumes as scope assumptions.",
        "Give the reason for each region in one sentence, and leave out a "
        "region you do not judge.",
    ),
    enumerate=region_subjects,
    view=FAMILY,
    concepts=("control_action", "context_table", "region", "vulnerability", "verdict"),
    allowed_extensions=EXTENSIONS,
    question=template_path("judge_not_providing"),
    answer=AnswerSchema(content=JudgeNotProvidingAnswer),
    consequence=not_providing_consequence,
    creates=("RegionJudgement",),
    revises=(),
    requires=(TABLE_ACTION,),
    gates=(CONTRADICTORY_ACTION, CONFLICTS_ACTION, UNASSESSED_ACTION),
    stop_when="The enumerator yields no new subject: every action with a table "
    "has its regions judged for not providing.",
    dedupes=False,
)

JUDGE_TIMING = ActionSpec(
    name="judge_timing",
    title="Judge the regions where one control action comes too early, too late "
    "or out of order",
    renamed_from=("U6",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=THESIS, locator="Table 6, too early, too late and out of order"
        ),
        Citation(source=SOURCE, locator="Tables 2.3 and 2.5, timing and order"),
    ),
    substitutions=(
        "The Handbook gives timing and order as guide words. This action asks "
        "for them as a type of unsafe control action in a region, with the "
        "event the action is timed against, a relation to it and a bound the "
        "sources may leave unresolved.",
    ),
    procedure=(
        "Read the control action, its context table, the vulnerabilities of "
        "the analysis and the information flows into the controller.",
        "Split the rows of the table into regions where the action can come too "
        "early, too late or out of order. Give a region once for each type.",
        "Judge each region: hazardous when the timing leads to a vulnerability, "
        "excluded when it does not, unresolved when the sources do not settle "
        "it.",
        "State the event the action is timed against: an action, a change of "
        "state or the receipt of information.",
        "State the relation to the event and the bound, such as 1 day. When "
        "the sources give no bound, mark it unresolved and state none.",
        "Name the vulnerabilities and the scope assumptions as for providing "
        "the action, and give the reason in one sentence.",
    ),
    enumerate=timing_subjects,
    view=FAMILY,
    concepts=(
        "control_action",
        "context_table",
        "region",
        "vulnerability",
        "verdict",
        "timing",
    ),
    allowed_extensions=EXTENSIONS,
    question=template_path("judge_timing"),
    answer=AnswerSchema(content=JudgeTimingAnswer),
    consequence=timing_consequence,
    creates=("RegionJudgement",),
    revises=(),
    requires=(TABLE_ACTION,),
    gates=(CONTRADICTORY_ACTION, UNASSESSED_ACTION),
    stop_when="The enumerator yields no new subject: every action with a table "
    "has its regions judged for timing and order.",
    dedupes=False,
)

JUDGE_DURATION = ActionSpec(
    name="judge_duration",
    title="Judge the regions where one control action stops too soon or lasts too long",
    renamed_from=("U7",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=SOURCE,
            locator="p. 36, item 4, stopped too soon and applied too long",
        ),
        Citation(source=THESIS, locator="footnote 8, stop commands"),
    ),
    substitutions=(
        "The Handbook gives duration as a guide word for a continuous action. "
        "This action asks for it only for a continuous action, as a type of "
        "unsafe control action in a region, with a relation, the event it is "
        "measured from when the sources name one, and a bound they may leave "
        "unresolved. A stop command is an action of its own and is judged under "
        "its own temporality.",
    ),
    procedure=(
        "Read the continuous control action, its context table, the "
        "vulnerabilities of the analysis and the information flows into the "
        "controller.",
        "Split the rows of the table into regions where the action can stop too "
        "soon or last too long. Give a region once for each type.",
        "Judge each region: hazardous when the duration leads to a "
        "vulnerability, excluded when it does not, unresolved when the sources "
        "do not settle it.",
        "For stopping too soon, state the event the action must outlast. For "
        "lasting too long, state the bound, or the event after which the action "
        "must stop.",
        "When the sources give no bound, mark it unresolved and state none.",
        "Name the vulnerabilities and the scope assumptions as for providing "
        "the action, and give the reason in one sentence.",
    ),
    enumerate=duration_subjects,
    view=FAMILY,
    concepts=(
        "control_action",
        "context_table",
        "region",
        "vulnerability",
        "verdict",
        "duration",
    ),
    allowed_extensions=EXTENSIONS,
    question=template_path("judge_duration"),
    answer=AnswerSchema(content=JudgeDurationAnswer),
    consequence=duration_consequence,
    creates=("RegionJudgement",),
    revises=(),
    requires=(TABLE_ACTION,),
    gates=(CONTRADICTORY_ACTION, UNASSESSED_ACTION),
    stop_when="The enumerator yields no new subject: every continuous action "
    "with a table has its regions judged for duration.",
    dedupes=False,
)

JUDGE_FUNCTION_NEED = ActionSpec(
    name="judge_function_need",
    title="Judge whether a system function needs one control action in each region",
    renamed_from=("U8",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="transcription",
    sources=(Citation(source=THESIS, locator="section 4.5, function need"),),
    substitutions=(),
    procedure=(
        "Read the control action, its context table and the system function "
        "the question names.",
        "Split the rows of the table into regions. Give each region as the "
        "variables it fixes and the values each may take; a region that fixes "
        "no variable covers every row.",
        "Judge each region: needed when the function cannot be achieved there "
        "without the action, not_needed when it can, unresolved when the "
        "sources do not settle it.",
        "Name the function in each region, and give the reason in one sentence.",
        "Leave out a region you do not judge.",
    ),
    enumerate=need_subjects,
    view=FAMILY,
    concepts=(
        "control_action",
        "context_table",
        "region",
        "system_function",
        "function_need",
    ),
    allowed_extensions=EXTENSIONS,
    question=template_path("judge_function_need"),
    answer=AnswerSchema(content=JudgeFunctionNeedAnswer),
    consequence=need_consequence,
    creates=("FunctionJudgement",),
    revises=(),
    requires=(TABLE_ACTION, "identify_system_functions"),
    gates=(CONFLICTS_ACTION,),
    stop_when="The enumerator yields no new subject: every action with a table "
    "has its need of each system function judged.",
)

EXPAND_JUDGEMENTS_TO_CELLS = ActionSpec(
    name=EXPAND_ACTION,
    title="Expand the judged regions of one control action into cells",
    renamed_from=("U9",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="transcription",
    sources=(
        Citation(
            source=THESIS, locator="section 5.4, expanding judged regions into cells"
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the latest context table of the action, the region judgements of "
        "that table and the vulnerabilities of the analysis.",
        "Take each type of unsafe control action that some judgement names, and "
        "each row of the table in table order.",
        "Group the judgements of one type by their parameter, timing, duration "
        "and scope assumptions. A cell belongs to one group, one row and one "
        "vulnerability.",
        "Give a cell the verdict that the regions of its group covering the row "
        "say about its vulnerability: hazardous or excluded when they agree, "
        "unresolved when a region is unresolved or the regions disagree, and "
        "unassessed when no region names the vulnerability.",
        "Treat an excluded region as unresolved when the table leaves a variable "
        "out, because the variable could change the verdict.",
        "Give a row that no judgement of the type covers an unassessed cell for "
        "each vulnerability, and name the judgements each cell rests on.",
    ),
    enumerate=cell_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=expand_consequence,
    creates=("CellAssessment",),
    revises=(),
    requires=(
        "judge_providing",
        "judge_not_providing",
        "judge_timing",
        "judge_duration",
    ),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current table, its judgements and the vulnerabilities.",
)

CHECK_CONTRADICTORY_JUDGEMENTS = ActionSpec(
    name=CONTRADICTORY_ACTION,
    title="Find the cells that the judgements of one control action decide both ways",
    renamed_from=("U10",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(
        Citation(
            source=THESIS, locator="section 5.4, conflicting judgements of one cell"
        ),
    ),
    substitutions=(
        "The thesis leaves a cell that two judgements decide in opposite ways to "
        "the analyst. This action reports each such type and vulnerability as a "
        "finding to review and sends the judging action that gave the type back "
        "with the rows named. It changes no cell and no judgement.",
    ),
    procedure=(
        "Read the latest table of the action and its region judgements.",
        "For each type, vulnerability and group of judgements, find the rows "
        "that one region judges hazardous and another region of the group "
        "excludes.",
        "Report each type and vulnerability with such rows as one finding that "
        "counts the rows.",
        "Reopen the judging action of the type with the type, the vulnerability "
        "and the rows named, and cut a long list of rows after the first five.",
        "Record nothing else: the cells stay as the expansion made them.",
    ),
    enumerate=contradiction_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=contradiction_consequence,
    creates=("Finding",),
    revises=(),
    requires=(EXPAND_ACTION,),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current table and its judgements.",
)

CHECK_CONTROL_CONFLICTS = ActionSpec(
    name=CONFLICTS_ACTION,
    title="Find the contexts where the judgements of one control action conflict",
    renamed_from=("U11",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="transcription",
    sources=(Citation(source=THESIS, locator="equations 3 and 5, control conflicts"),),
    substitutions=(),
    procedure=(
        "Read the cells of the latest table of the action and the function "
        "judgements of that table.",
        "Find each row that is hazardous when the action is provided and "
        "hazardous when it is not provided. Record it as a conflict between "
        "acting and not acting, with the vulnerabilities of both.",
        "Find each row that is hazardous when the action is provided and that a "
        "function judgement marks as needed. Record it as a conflict between the "
        "function and the vulnerabilities, with the functions.",
        "Report each conflict as a finding that names its context.",
        "Keep both sides of a conflict as unsafe control actions: the conflict "
        "asks the analysts for a decision and removes none.",
    ),
    enumerate=conflict_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=conflict_consequence,
    creates=("ControlConflict", "Finding"),
    revises=(),
    requires=(EXPAND_ACTION, "judge_function_need"),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current table, its judgements and the vulnerabilities.",
)

CHECK_UNASSESSED_CELLS = ActionSpec(
    name=UNASSESSED_ACTION,
    title="Find the cells that no judgement of one control action decides",
    renamed_from=("U12",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="transcription",
    sources=(Citation(source=THESIS, locator="section 5.4, cells no region decides"),),
    substitutions=(),
    procedure=(
        "Read the cells of the latest table of the action, and the types of "
        "unsafe control action the action can have: five, and two more for a "
        "continuous action.",
        "For each type, count the cells that no region decides and name the "
        "vulnerabilities they belong to.",
        "Report a type with such cells as one finding that gives the number of "
        "cells and the vulnerabilities.",
        "When no judgement of a type covers the table, the type has no cell. "
        "Report it as one finding that says every row is unassessed for the type.",
        "Raise no finding for a type whose every cell a region decides, and "
        "never treat an unassessed cell as safe.",
    ),
    enumerate=unassessed_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=unassessed_consequence,
    creates=("Finding",),
    revises=(),
    requires=(EXPAND_ACTION,),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current table, its judgements and the vulnerabilities.",
)

DERIVE_UCAS = ActionSpec(
    name=DERIVE_ACTION,
    title="Derive the unsafe control actions of one control action from its "
    "hazardous cells",
    renamed_from=("U13",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="transcription",
    sources=(
        Citation(source=THESIS, locator="section 5.2, minimising the hazardous cells"),
    ),
    substitutions=(),
    procedure=(
        "Read the cells, the table and the region judgements of the action.",
        "For each type, vulnerability and group of judgements, collect the rows "
        "whose cell is hazardous.",
        "Merge those rows into the widest contexts that stay inside the "
        "hazardous rows: a context fixes the variables that matter and leaves "
        "the others free. Never leave a variable free for a cell no region "
        "decided.",
        "Make one unsafe control action of each context, and join the drafts "
        "that differ only in their vulnerabilities and source judgements.",
        "Name the type, parameter, timing, duration, vulnerabilities and source "
        "judgements of each draft, and name the variables the table left out as "
        "its qualifying variables.",
        "Leave the statement empty for the rendering action, and order the "
        "drafts by type and context.",
    ),
    enumerate=cell_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=derive_consequence,
    creates=("UCA",),
    revises=(),
    requires=(EXPAND_ACTION, CONTRADICTORY_ACTION),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current table, its judgements and the vulnerabilities.",
)

RENDER_UCAS_AND_CONSTRAINTS = ActionSpec(
    name=RENDER_ACTION,
    title="Write the statement and the controller constraint of one unsafe "
    "control action",
    renamed_from=("U14",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(
        Citation(
            source=SOURCE,
            locator="Tables 2.3 and 2.5, syntax of unsafe control actions and "
            "controller constraints",
        ),
    ),
    substitutions=(
        "The Handbook gives a sentence form for each type of unsafe control "
        "action and for its constraint. This action fills the form with the "
        "names the analysis holds: the entity that holds the issuing "
        "responsibility, the label of the action, the names of the context "
        "variables and of the event a timing or duration refers to. It appends "
        "a clause for each variable the table left out, and it adds the "
        "constraint only when the unsafe control action has none.",
    ),
    procedure=(
        "Read the unsafe control action, its control action and the entity that "
        "holds the responsibility that issues the action.",
        "Name the controller as that entity, or as the controller when the "
        "action has no issuer.",
        "Name the action by its label, each context variable by its name, the "
        "parameter by its name when the action has exactly one, and the event of "
        "a timing or duration by the name of the variable or the label of the "
        "action it refers to.",
        "Fill the sentence form of the type, once for the statement and once for "
        "the controller constraint.",
        "Append to both a clause for each variable the table left out: whatever "
        "the variable is, its values are unknown.",
        "Set the statement of the unsafe control action, add the constraint "
        "unless the unsafe control action has one, and change nothing when both "
        "stand.",
    ),
    enumerate=render_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=render_consequence,
    creates=("ControllerConstraint",),
    revises=("UCA",),
    requires=(DERIVE_ACTION,),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current unsafe control action and the records its words come from.",
)

CHECK_CONTEXT_KNOWLEDGE = ActionSpec(
    name=KNOWLEDGE_CHECK_ACTION,
    title="Check what the controller knows of one context variable of an unsafe "
    "control action",
    renamed_from=("U15",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(
        Citation(source=THESIS, locator="section 3.1, what a controller must know"),
    ),
    substitutions=(
        "The thesis asks whether the controller knows each variable of an unsafe "
        "context. This action reads the answer off the control structure: it "
        "follows the chain from the action to the claims about each link, "
        "reports each link the sources leave open or state absent, and stops "
        "without findings while a claim on the chain conflicts.",
    ),
    procedure=(
        "Read the unsafe control action, its control action and one variable of "
        "its context.",
        "Follow the chain: the issuer of the action, the beliefs the issuer holds "
        "about the variable, the updates and information flows that feed them "
        "and the claims about each link.",
        "Stop without findings when a claim on the chain conflicts, until a "
        "person resolves it.",
        "Report each link the sources leave undocumented or state absent, each "
        "update that is not authoritative, an undocumented decision rule and "
        "each freshness result, in the order of the rules.",
        "Add a finding when a recorded assessment judges the knowledge inadequate.",
    ),
    enumerate=knowledge_check_subjects,
    locate=locate_knowledge_check_subject,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=knowledge_check_consequence,
    creates=("Finding",),
    revises=(),
    requires=(RENDER_ACTION,),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current chain, its claims and the assessments of the pair.",
)

ASSESS_CONTEXT_KNOWLEDGE = ActionSpec(
    name=KNOWLEDGE_ACTION,
    title="Judge whether the controller knows one context variable of an unsafe "
    "control action",
    renamed_from=("U16",),
    step=STEP,
    family=KNOWLEDGE_ACTION,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(source=THESIS, locator="section 3.1, what a controller must know"),
    ),
    substitutions=(
        "The thesis leaves the judgement of what a controller knows to the "
        "analyst. This action asks for it as one verdict on one variable of one "
        "unsafe control action, with the beliefs and information flows it rests "
        "on and the sentences that support it. An inadequate verdict raises a "
        "finding in the check.",
    ),
    procedure=(
        "Read the unsafe control action, its context, one variable of the "
        "context, the beliefs the issuer of the action holds about it and the "
        "information flows that feed them.",
        "Judge the knowledge: adequate when the controller can know the value of "
        "the variable when it decides, inadequate when it cannot, not_assessable "
        "when the sources do not settle it.",
        "Name the beliefs and the flows the verdict rests on, each once. Name "
        "only beliefs of the issuer about the variable and flows that feed them, "
        "and name none when the chain holds none.",
        "Give the reason in one sentence and cite the sentences of the sources "
        "that support it.",
    ),
    enumerate=knowledge_subjects,
    view=KNOWLEDGE_ACTION,
    concepts=(
        "unsafe_control_action",
        "context_variable",
        "belief",
        "information_flow",
        "verdict",
    ),
    allowed_extensions=("spans",),
    question=template_path(KNOWLEDGE_ACTION),
    answer=AnswerSchema(content=AssessContextKnowledgeAnswer),
    consequence=knowledge_consequence,
    creates=("ContextKnowledgeAssessment",),
    revises=(),
    requires=(KNOWLEDGE_CHECK_ACTION,),
    gates=(KNOWLEDGE_CHECK_ACTION,),
    stop_when="The enumerator yields no new subject: every variable of every "
    "unsafe context has its knowledge judged against the current chain.",
)

EXPLAIN_UNCITED_VULNERABILITIES = ActionSpec(
    name=EXPLAIN_ACTION,
    title="Explain why no unsafe control action cites one vulnerability",
    renamed_from=("U17",),
    step=STEP,
    family=EXPLAIN_ACTION,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=SILAWI,
            locator="STPA-Sec metamodel, Figure 2 (relations and cardinalities)",
        ),
    ),
    substitutions=(
        "The metamodel relates each vulnerability to unsafe control actions. "
        "This action asks about a vulnerability that no unsafe control action "
        "cites, and takes one of three answers: another unsafe control action "
        "reaches it, no control action can lead to it, or nothing explains it. "
        "Only the last records a finding.",
    ),
    procedure=(
        "Read the vulnerability and the unsafe control actions of the analysis.",
        "Answer reached_elsewhere and name the unsafe control actions when an "
        "unsafe control action covers the vulnerability without citing it.",
        "Answer not_applicable when no control action of the analysis can lead "
        "to the vulnerability.",
        "Answer gap when neither holds: the vulnerability stays a finding.",
        "Give the reason in one sentence.",
    ),
    enumerate=explanation_subjects,
    view=EXPLAIN_ACTION,
    concepts=("vulnerability", "unsafe_control_action", "disposition"),
    allowed_extensions=(),
    question=template_path(EXPLAIN_ACTION),
    answer=AnswerSchema(content=ExplainUncitedVulnerabilityAnswer),
    consequence=explanation_consequence,
    creates=("Finding",),
    revises=(),
    requires=(DERIVE_ACTION,),
    gates=(),
    stop_when="The enumerator yields no new subject: every vulnerability that no "
    "unsafe control action cites has its disposition recorded.",
)

IDENTIFY_UCAS_SPECS: tuple[ActionSpec, ...] = (
    PROPOSE_CONTEXT_VARIABLES,
    SELECT_CONTEXT_VARIABLES,
    BUILD_CONTEXT_TABLE,
    JUDGE_PROVIDING,
    JUDGE_NOT_PROVIDING,
    JUDGE_TIMING,
    JUDGE_DURATION,
    JUDGE_FUNCTION_NEED,
    EXPAND_JUDGEMENTS_TO_CELLS,
    CHECK_CONTRADICTORY_JUDGEMENTS,
    CHECK_CONTROL_CONFLICTS,
    CHECK_UNASSESSED_CELLS,
    DERIVE_UCAS,
    RENDER_UCAS_AND_CONSTRAINTS,
    CHECK_CONTEXT_KNOWLEDGE,
    ASSESS_CONTEXT_KNOWLEDGE,
    EXPLAIN_UNCITED_VULNERABILITIES,
)
