"""The actions that choose the context variables of a control action, build its
context table and judge each region of the table: the variables proposed as
context, the selection among them, the table, the judgements of providing, not
providing, timing and duration, and the need of a system function.

Each action is one `ActionSpec`, built as in the structure_sources module. A
consequence numbers the records it creates `n1`, `n2`, ... and cites the answer
or run that produced them under the reserved ref `n0`; `apply` allocates the
canonical ids.

The questions come from the snapshot, never from a recorded run. The proposal
and the selection ask once for each confirmed control action. The table is built
for each action that has a selection, and each judgement asks for each action
that has a table; the latest selection and the latest table stand. A question
about several elements joins their ids with `+`, which no id holds.

A region is a cube over the columns of the table. The consequence of a
judgement refuses a region that names a variable the table lacks or a value the
column does not hold, so every judgement it records lies inside its table.
"""

import re
from collections.abc import Callable, Iterable
from typing import Annotated, Literal, NamedTuple, Self

from pydantic import AfterValidator, Field, model_validator

from asago_stpa.delta import CandidateDelta
from asago_stpa.logic.candidates import context_variable_candidates
from asago_stpa.logic.checks import SEVERITIES
from asago_stpa.logic.claim_state import active_claims
from asago_stpa.logic.context_table import (
    ROW_BUDGET,
    ROW_SEPARATOR,
    TableBuild,
    build_table,
)
from asago_stpa.method.common import (
    RUN_REF,
    added,
    collection,
    deps,
    evidence,
    next_handles,
    numbered,
    provenance,
    template_path,
)
from asago_stpa.method.define_purpose import SOURCE, THESIS, UNSTATED_DOMAIN
from asago_stpa.method.replies import AnswerSchema, Handle, HandleOr
from asago_stpa.method.spec import ActionSpec, Citation, Subject
from asago_stpa.method.structure_sources import Text
from asago_stpa.model.base import (
    Cube,
    Frozen,
    FunctionId,
    ProvenanceRef,
    SpanId,
    VarId,
    VulnId,
    deps_digest,
)
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.snapshot import Snapshot, get
from asago_stpa.model.structure import ContextSelection, ControlAction, Variable
from asago_stpa.model.ucas import (
    ContextTable,
    DurationSpec,
    FunctionJudgement,
    RegionJudgement,
    TimingSpec,
)

STEP = "identify_ucas"
FAMILY = "judge_control_actions"
EXTENSIONS = ("loss_statements", "tool_schema")
PROPOSAL_ACTION = "propose_context_variables"
TABLE_ACTION = "build_context_table"
# Joins the ids of one question; no id holds it.
KEY_JOINER = "+"

_HANDLE = re.compile(r"n[1-9][0-9]*")


# Answers.


def _once(items: Iterable[str], what: str) -> None:
    """Raise when two of `items` are the same."""
    held = list(items)
    if len(set(held)) != len(held):
        raise ValueError(f"{what} twice")


def _context_is_usable(context: Cube) -> Cube:
    """Raise when the context names a variable twice or a variable with no value.
    An empty context stands for every row."""
    _once((entry.var for entry in context), "the context names a variable")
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
        declared = [item.handle for item in self.new]
        if len(set(declared)) != len(declared):
            raise ValueError("a handle names two new variables")
        _once(self.selected, "selected names a variable")
        named = {item for item in self.selected if _HANDLE.fullmatch(item)}
        if named != set(declared):
            raise ValueError(
                "selected must name each new variable by its handle, "
                "and no other handle"
            )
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
        _once(self.vulnerabilities, "the region names a vulnerability")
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
        _once(self.functions, "the region names a function")
        return self


class JudgeFunctionNeedAnswer(Frozen):
    kind: Literal["answer"]
    regions: tuple[NeedRegion, ...] = Field(min_length=1)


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
    them stand, each as one collection."""
    held = set(variables)
    domains = (c for c in snap.claims if c.attribute == "domain" and c.subject in held)
    return (
        collection("domain_claims", domains),
        collection("claim_resolutions", snap.claim_resolutions),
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


def _latest[R: ContextSelection | ContextTable](
    records: Iterable[R], action_id: str
) -> R | None:
    """The newest record of the action, or None."""
    held = [record for record in records if record.action == action_id]
    return held[-1] if held else None


def table_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed action that has a selection: the action and its
    latest selection. It reads the selected variables and their domain claims."""
    subjects = []
    for action in _confirmed(snap):
        selection = _latest(snap.context_selections, action.id)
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
    """Each confirmed action that has a table, with its latest table."""
    pairs = ((a, _latest(snap.context_tables, a.id)) for a in _confirmed(snap))
    return tuple((action, table) for action, table in pairs if table is not None)


def _judged(
    snap: Snapshot, pairs: Iterable[tuple[ControlAction, ContextTable]]
) -> tuple[Subject, ...]:
    """One subject per action and table. It reads both and the vulnerabilities
    that a hazardous region may name."""
    reads = (collection("vulnerabilities", snap.vulnerabilities),)
    return tuple(
        Subject(
            key=action.id,
            subjects=(action.id, table.id),
            deps=deps(snap, (action, table), reads),
        )
        for action, table in pairs
    )


def region_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed action that has a table."""
    return _judged(snap, _tabled(snap))


def duration_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed continuous action that has a table. A stop
    command is an action of its own, judged under its own temporality."""
    continuous = (
        (action, table)
        for action, table in _tabled(snap)
        if action.temporality == "continuous"
    )
    return _judged(snap, continuous)


def need_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed action that has a table and per system function.
    It reads the action, the table and the function."""
    return tuple(
        Subject(
            key=KEY_JOINER.join((action.id, function.id)),
            subjects=(action.id, table.id, function.id),
            deps=deps(snap, (action, table, function)),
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


def _domain_claim(
    handle: str, item: NewContextVariable, origin: tuple[ProvenanceRef, ...]
) -> Claim:
    """The values the new variable may take, as the reply lists them."""
    return Claim(
        id=handle,
        subject=item.handle,
        attribute="domain",
        scope=ClaimScope(items=frozenset(item.domain), exhaustive=True),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="source" if item.spans else "assumption",
        evidence=evidence(item.spans),
        rationale=None if item.spans else UNSTATED_DOMAIN,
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
    those."""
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
            _domain_claim(h, item, origin)
            for h, item in zip(claim_handles, answer.new, strict=True)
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
    handle: str, rule: str, subjects: tuple[str, ...], message: str
) -> Finding:
    """An open finding of `rule` under `handle`, citing the run."""
    kind = next(spec.kind for spec in RULES if spec.name == rule)
    return Finding(
        id=handle,
        rule=rule,
        kind=kind,
        severity=dict(SEVERITIES)[kind],
        subjects=subjects,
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


def table_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The table under `n1`, and a finding for each note on it under the handles
    after. The columns follow the selection; a variable with no usable domain is
    left out of them and named in `omitted`."""
    action_id, selection_id = subject.subjects
    selection = next(s for s in snap.context_selections if s.id == selection_id)
    columns, gaps = _columns_and_gaps(snap, selection.variables)
    built = build_table("n1", action_id, columns, tuple(g.variable for g in gaps))
    table = built.table.model_copy(update={"derived_from": (RUN_REF,)})
    notes = _table_notes(action_id, gaps, built)
    return CandidateDelta(
        new=added((table,)),
        findings=tuple(_finding(f"n{n}", *note) for n, note in enumerate(notes, 2)),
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
            raise ValueError(f"{entry.var} is not a column of {table.id}")
        stray = sorted(entry.values - set(domains[entry.var]))
        if stray:
            raise ValueError(
                f"{stray[0]!r} is not a value of {entry.var} in {table.id}"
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


def _judged_regions(
    snap: Snapshot,
    subject: Subject,
    regions: tuple[JudgedRegion, ...],
    shape: Callable[[JudgedRegion], dict[str, object]],
) -> CandidateDelta:
    """One judgement for each region, under the handles `n1`, `n2`, ..."""
    table = _table_of(snap, subject)
    origin = provenance(snap, subject)

    def build(handle: str, region: JudgedRegion) -> RegionJudgement:
        return _judgement(handle, subject, table, region, shape(region), origin)

    return CandidateDelta(new=numbered(regions, build))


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
        answer.regions,
        lambda r: {"type": "provided", "parameter": r.parameter},
    )


def not_providing_consequence(
    snap: Snapshot, subject: Subject, answer: JudgeNotProvidingAnswer
) -> CandidateDelta:
    """The regions as judgements of not providing."""
    return _judged_regions(
        snap, subject, answer.regions, lambda r: {"type": "not_provided"}
    )


def timing_consequence(
    snap: Snapshot, subject: Subject, answer: JudgeTimingAnswer
) -> CandidateDelta:
    """The regions as judgements of the timing type each names."""
    return _judged_regions(
        snap,
        subject,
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
        answer.regions,
        lambda r: {"type": r.type, "duration": r.duration},
    )


def need_consequence(
    snap: Snapshot, subject: Subject, answer: JudgeFunctionNeedAnswer
) -> CandidateDelta:
    """One function judgement for each region. The function a region names is the
    one the question asks about."""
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

    return CandidateDelta(new=numbered(answer.regions, build))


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
        "Read the control action, its issuer and the candidate variables with "
        "the values each may take.",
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
    allowed_extensions=EXTENSIONS,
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
    gates=(),
    stop_when="The enumerator yields no new subject: every action with a table "
    "has its regions judged for providing.",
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
    gates=(),
    stop_when="The enumerator yields no new subject: every action with a table "
    "has its regions judged for not providing.",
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
        "Read the control action, its context table and the vulnerabilities of "
        "the analysis.",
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
    enumerate=region_subjects,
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
    gates=(),
    stop_when="The enumerator yields no new subject: every action with a table "
    "has its regions judged for timing and order.",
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
        "Read the continuous control action, its context table and the "
        "vulnerabilities of the analysis.",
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
    gates=(),
    stop_when="The enumerator yields no new subject: every continuous action "
    "with a table has its regions judged for duration.",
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
    gates=(),
    stop_when="The enumerator yields no new subject: every action with a table "
    "has its need of each system function judged.",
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
)
