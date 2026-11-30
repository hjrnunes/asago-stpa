"""Fixed minimal views: what a model sees of the snapshot in one request.

Each request family has one view type. `project` builds the view of one question
from the snapshot. The view holds the records the question needs and nothing
else. An extension adds one more field group, and the group stays `None` until a
request asks for it, so a model cites only what its request shows.

A view holds aliases. Each risk, span, tool and tool argument shows under its
alias in the request's alias table, and an element is its own alias. `view_ids`
lists the ids a view shows, so a caller can build the alias table before it
projects: it projects once with an identity alias function and reads the
references of the result.
"""

import json
from collections import defaultdict
from collections.abc import Callable, Container, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, NamedTuple

from pydantic import BaseModel

from asago_stpa.aliasing import AliasTable, ViewRefs, _order
from asago_stpa.logic.candidates import (
    acting_on,
    context_variable_candidates,
    linked_vulnerabilities,
    rival_actions,
    shared_candidates,
)
from asago_stpa.logic.claim_state import standings
from asago_stpa.logic.current import (
    current_control_flows,
    current_scenarios,
    current_table,
    current_ucas,
    live_snapshot,
)
from asago_stpa.method.common import (
    CONTEXT_ACTION,
    constraints_sharing,
    documents,
    listed_variables,
    related_ucas,
    relevant_variables,
    structure_variables,
)
from asago_stpa.method.derive_requirements import OBSERVABILITY_ACTION
from asago_stpa.method.identify_loss_scenarios import (
    ATTACKED_INFORMATION_ACTION,
    BELIEF_COMPONENTS,
    BELIEF_UPDATE_ACTION,
    SCHEDULED,
)
from asago_stpa.method.identify_ucas import JUDGE_OF, KEY_JOINER
from asago_stpa.method.structure_sources import candidate_flows, flow_ends
from asago_stpa.model.base import (
    CAId,
    ClaimId,
    ElementRef,
    EntityId,
    FactorId,
    Frozen,
    LsId,
    Placeholder,
    Record,
    ReqId,
    RespId,
    RiskRef,
    SeedId,
    SpanId,
    ToolArgId,
    ToolId,
    VarId,
    VulnId,
    reference_fields,
    references,
)
from asago_stpa.model.claims import CLAIM_ATTRIBUTES, Claim
from asago_stpa.model.inputs import RiskInput, Span, ToolElement, ToolSpec
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.purpose import Loss, Scope, SystemConstraint, Vulnerability
from asago_stpa.model.requirements import Requirement
from asago_stpa.model.scenarios import Actor, CausalFactor, LossScenario, ScenarioSeed
from asago_stpa.model.snapshot import Snapshot, all_records
from asago_stpa.model.structure import (
    Belief,
    BeliefUpdate,
    ControlAction,
    Entity,
    InformationFlow,
    Responsibility,
    Variable,
)
from asago_stpa.model.ucas import UCA

Alias = Callable[[str, str], str]

# The actions whose question reads more of its family's view than the others.
SCOPE_ACTION = "define_scope"
FINDING_ACTION = "identify_vulnerabilities"

# The tables a view leaves out of a question because only later questions make
# them: the question would read an empty table as input that is missing. The
# purpose questions run in the order of their tables (stakeholders, values,
# losses); the question that traces the control paths runs before the questions
# that make the beliefs.
NOT_YET_MADE: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("define_scope", "define_purpose", frozenset({"stakeholders", "values", "losses"})),
    ("identify_stakeholders", "define_purpose", frozenset({"values", "losses"})),
    ("identify_stakeholder_values", "define_purpose", frozenset({"losses"})),
    ("trace_control_paths", "identify_beliefs_and_updates", frozenset({"beliefs"})),
)

# The record tables of the control structure, in the order a reader takes them.
_STRUCTURE = (
    "entities",
    "responsibilities",
    "allocations",
    "responsibility_constraints",
    "variables",
    "beliefs",
    "control_actions",
    "control_flows",
    "information_items",
    "information_flows",
    "belief_updates",
)

# The tables of the control structure that the review sees: the beliefs and the
# information come after it.
_REVIEWED = tuple(
    table
    for table in _STRUCTURE
    if table
    not in ("beliefs", "information_items", "information_flows", "belief_updates")
)

# The tables whose records can name a subject of coordination: the structure,
# the functions it serves and the vulnerabilities it can bring about.
_NEIGHBOURS = (*_STRUCTURE, "system_functions", "vulnerabilities")

# The claim attributes other than access, which a request may show on its own.
_NOT_ACCESS = frozenset(CLAIM_ATTRIBUTES) - {"access"}

# The fields that hold the words of a record, in the order a reader takes them.
_WORDS = (
    "statement",
    "name",
    "label",
    "condition",
    "purpose",
    "skeleton",
    "explanation",
    "category",
)


# Rows: the parts a view is made of.


class Item(Frozen):
    """One record: its kind, its words, a detail and what it names.

    `links` are the elements the record names and `risks` the input risks, by
    alias.
    """

    ref: ElementRef
    kind: str
    detail: str
    text: str
    links: tuple[ElementRef, ...] = ()
    risks: tuple[RiskRef, ...] = ()


class SpanLine(Frozen):
    span: SpanId
    text: str


class RiskCard(Frozen):
    risk: RiskRef
    name: str
    description: str


class VariableLine(Frozen):
    ref: VarId
    name: str
    subject: EntityId | Literal["system"]
    domain: tuple[str, ...]


class StateLine(Frozen):
    """A variable as the questions that name states see it: the entity that holds
    it is left out, because a step after them allocates it."""

    ref: VarId
    name: str
    domain: tuple[str, ...]


class HolderLine(Frozen):
    """One allocation: the entity that holds a responsibility, by name, and the
    share it holds."""

    responsibility: RespId
    holder: EntityId
    name: str
    share: str


class ParamLine(Frozen):
    name: str
    arg: ToolArgId | None


class ActionLine(Frozen):
    """A control action, the entity that controls it and the tool it uses."""

    ref: CAId
    label: str
    issuers: tuple[RespId, ...]
    controller: ElementRef | None
    params: tuple[ParamLine, ...]
    tool: ToolId | None


class ClaimLine(Frozen):
    """An active claim. `value` is the JSON of its payload without the kind;
    `bound` is set for a binding claim."""

    ref: ClaimId
    subject: ElementRef
    attribute: str
    polarity: str
    status: str
    items: tuple[str, ...]
    value: str
    bound: ToolId | Literal["none_bound"] | None


class ToolLine(Frozen):
    tool: ToolId
    name: str
    description: str


class ToolArg(Frozen):
    arg: ToolArgId
    name: str


class ToolSchema(Frozen):
    tool: ToolId
    name: str
    description: str
    args: tuple[ToolArg, ...]
    input_schema: str
    output_schema: str | None
    annotations: str


class ToolOutput(Frozen):
    """What a tool returns: the names its output schema declares."""

    tool: ToolId
    name: str
    fields: tuple[str, ...]
    declared: bool


class RequirementLine(Frozen):
    ref: ReqId
    statement: str
    direction: str
    covers: str
    loss_scenarios: tuple[LsId, ...]


class ScenarioLine(Frozen):
    """A loss scenario by the factors it joins: `requires` all hold and one factor
    of each group of `alternatives` holds."""

    ref: LsId
    seeds: tuple[SeedId, ...]
    requires: tuple[FactorId, ...]
    alternatives: tuple[tuple[FactorId, ...], ...]
    vulnerabilities: tuple[VulnId, ...]
    mode: str
    assumptions: tuple[str, ...]


# Views, one per request family.


class DefinePurposeView(Frozen):
    """What the purpose questions read.

    `spans` holds the sentences of the use case. The extension
    `supporting_sources` adds the sentences of the supporting documents; the
    question that fixes the scope shows them without being asked. A loss shows its
    words and its values, not the risks it comes from: the risk questions write
    those links. A table that only a later question makes (`NOT_YET_MADE`) stays
    `None`, so an empty table never reads as input the view lacks.
    """

    subject: Item | None
    scope: Item | None
    stakeholders: tuple[Item, ...] | None
    values: tuple[Item, ...] | None
    losses: tuple[Item, ...] | None
    spans: tuple[SpanLine, ...]
    risk_cards: tuple[RiskCard, ...]
    supporting_sources: tuple[SpanLine, ...] | None = None


class IdentifyVulnerabilitiesView(Frozen):
    """What the vulnerability questions read.

    `loss_values` and `loss_risk_cards` hold the values and the risk cards the
    subject loss comes from; the question that finds the vulnerabilities of a
    loss shows them, and the questions about one vulnerability leave them
    `None`. The extension `risk_cards` adds every input risk card.
    """

    subject: Item | None
    scope: Item | None
    loss_values: tuple[Item, ...] | None
    loss_risk_cards: tuple[RiskCard, ...] | None
    losses: tuple[Item, ...]
    vulnerabilities: tuple[Item, ...]
    risk_cards: tuple[RiskCard, ...] | None = None


class IdentifyVariablesView(Frozen):
    """What the variable questions read. Each of the two actions of the family
    fills the fields its procedure reads and leaves the other `None`, which the
    prompt omits. `spans` holds the sentences of the use case and those that the
    variables it shows cite."""

    subject: Item | None
    vulnerability: Item | None
    constraints: tuple[Item, ...]
    variables: tuple[StateLine, ...] | None
    own: tuple[StateLine, ...] | None
    parts: tuple[StateLine, ...] | None
    spans: tuple[SpanLine, ...]


class ReadSourcesView(Frozen):
    span: SpanLine | None
    document_kind: str | None
    scope: Item | None


class AssignResponsibilitiesView(Frozen):
    """The view of the four actions of the family. Each action fills the fields
    its procedure reads and leaves the others `None`, which the prompt omits. Only
    `spans`, the extension, has a default."""

    subject: Item | None
    constraints: tuple[Item, ...] | None
    functions: tuple[Item, ...] | None
    entities: tuple[Item, ...] | None
    responsibilities: tuple[Item, ...] | None
    holder: Item | None
    actions: tuple[Item, ...] | None
    tool_seeds: tuple[ToolLine, ...] | None
    spans: tuple[SpanLine, ...] | None = None


class IdentifyBeliefsAndUpdatesView(Frozen):
    subject: Item | None
    responsibilities: tuple[Item, ...]
    holder: Item | None
    actions: tuple[Item, ...] | None
    beliefs: tuple[Item, ...] | None
    variables: tuple[VariableLine, ...]
    entities: tuple[Item, ...]
    flows: tuple[Item, ...] | None
    tools: tuple[ToolLine, ...]
    spans: tuple[SpanLine, ...] | None = None
    tool_schema: tuple[ToolSchema, ...] | None = None


class ProfileControllersView(Frozen):
    controller: Item | None
    responsibilities: tuple[Item, ...]
    actions: tuple[Item, ...]
    beliefs: tuple[Item, ...]
    updates: tuple[Item, ...]
    variables: tuple[VariableLine, ...]
    entities: tuple[Item, ...]
    flows: tuple[Item, ...]
    spans: tuple[SpanLine, ...] | None = None


class AssessLoopConditionsView(Frozen):
    subject: Item | None
    vulnerabilities: tuple[Item, ...]
    variables: tuple[VariableLine, ...]
    responsibilities: tuple[Item, ...]
    holders: tuple[HolderLine, ...]
    actions: tuple[Item, ...]
    beliefs: tuple[Item, ...]
    updates: tuple[Item, ...]
    flows: tuple[Item, ...]
    spans: tuple[SpanLine, ...] | None = None


class AssessCoordinationView(Frozen):
    subjects: tuple[Item, ...]
    records: tuple[Item, ...]
    variables: tuple[VariableLine, ...]
    effects: tuple[ClaimLine, ...]
    other_controllers: tuple[Item, ...] | None = None
    spans: tuple[SpanLine, ...] | None = None


class ReviewControlStructureView(Frozen):
    """The control structure so far, the system constraints it answers to and the
    sentences its records cite. It holds no feedback and no information: later
    steps make them."""

    structure: tuple[Item, ...]
    constraints: tuple[Item, ...]
    spans: tuple[SpanLine, ...]


class JudgeControlActionsView(Frozen):
    """What the questions about one control action read.

    `selected_variables` hold the values of the columns of the context table of
    the action, and no value for a variable the table leaves out. `flows` are the
    information flows into the controller, which only the questions about timing
    and duration show; for the others it holds `None`. `vulnerabilities` hold
    every vulnerability of the analysis for a question that judges a region, else
    those that concern the action.
    `spans` hold the sentences of the use case: the question that chooses the
    context variables shows them, and the questions about timing and duration
    show them on request. `table_note` holds the way out for a table with no
    columns and is empty for every other table.
    """

    action: ActionLine | None
    responsibilities: tuple[Item, ...]
    constraints: tuple[Item, ...]
    tool: ToolLine | None
    candidate_variables: tuple[VariableLine, ...]
    selected_variables: tuple[VariableLine, ...]
    vulnerabilities: tuple[Item, ...]
    functions: tuple[Item, ...]
    function: Item | None
    flows: tuple[Item, ...] | None
    issuer_actions: tuple[ActionLine, ...]
    other_controller_actions: tuple[ActionLine, ...]
    loss_statements: tuple[Item, ...] | None = None
    tool_schema: tuple[ToolSchema, ...] | None = None
    spans: tuple[SpanLine, ...] | None = None
    table_note: str = ""


class AssessContextKnowledgeView(Frozen):
    """The beliefs of the issuer about the variable, the updates that feed them,
    the flows of those updates and the information items the flows carry."""

    uca: Item | None
    variable: VariableLine | None
    beliefs: tuple[Item, ...]
    updates: tuple[Item, ...]
    flows: tuple[Item, ...]
    items: tuple[Item, ...]
    claims: tuple[ClaimLine, ...]
    spans: tuple[SpanLine, ...] | None = None


class ExplainUncitedVulnerabilitiesView(Frozen):
    vulnerability: Item | None
    variables: tuple[VariableLine, ...]
    ucas: tuple[Item, ...]
    actions: tuple[Item, ...]


class ExplainControllerCausesView(Frozen):
    """What the questions about the decision of a controller read.

    A field that holds `None` is one the question does not read: the
    responsibility and its constraints belong to component A, the variables and
    the updates to the components C and D and to the faults of an update, and the
    actions of the other controllers to the faults of an update.
    """

    seed: Item | None
    uca: Item | None
    action: Item | None
    responsibilities: tuple[Item, ...] | None
    constraints: tuple[Item, ...] | None
    belief: Item | None
    beliefs: tuple[Item, ...]
    variables: tuple[VariableLine, ...] | None
    updates: tuple[Item, ...] | None
    other_controller_actions: tuple[ActionLine, ...] | None
    decision_rules: tuple[ClaimLine, ...]
    inputs: tuple[Item, ...]
    spans: tuple[SpanLine, ...] | None = None


class ExplainInformationCausesView(Frozen):
    """What the questions about the information a controller receives read.

    `ends` are the entities at the ends of the flows. `scheduled` is the
    responsibility or the controller whose sensors a marked question asks about.
    `actors` and `access_evidence` hold `None` unless the question asks whether
    an adversary can attack the information.
    """

    seed: Item | None
    uca: Item | None
    flows: tuple[Item, ...]
    ends: tuple[Item, ...]
    missing: str | None
    scheduled: Item | None
    claims: tuple[ClaimLine, ...]
    actors: tuple[Item, ...] | None
    access_evidence: tuple[ClaimLine, ...] | None
    spans: tuple[SpanLine, ...] | None = None


class ExplainPathAndProcessCausesView(Frozen):
    """`process` is the entity that the control action reaches. `scheduled` is the
    responsibility or the controller whose actuators a marked question asks
    about."""

    uca: Item | None
    seeds: tuple[Item, ...]
    path: tuple[Item, ...]
    process: tuple[Item, ...]
    missing: str | None
    scheduled: Item | None
    effects: tuple[ClaimLine, ...]
    spans: tuple[SpanLine, ...] | None = None
    tool_schema: tuple[ToolSchema, ...] | None = None


class AssembleScenariosView(Frozen):
    uca: Item | None
    vulnerabilities: tuple[Item, ...]
    seeds: tuple[Item, ...]
    factors: tuple[Item, ...]
    spans: tuple[SpanLine, ...] | None = None


class DeriveRequirementsView(Frozen):
    requirement: RequirementLine | None
    ucas: tuple[Item, ...]
    scenarios: tuple[ScenarioLine, ...]
    factors: tuple[Item, ...]
    constraints: tuple[Item, ...]
    effects: tuple[ClaimLine, ...]
    bindings: tuple[ClaimLine, ...]
    freshness: tuple[ClaimLine, ...]
    tool_outputs: tuple[ToolOutput, ...]
    feedback: tuple[Item, ...]
    spans: tuple[SpanLine, ...] | None = None
    tool_schema: tuple[ToolSchema, ...] | None = None


# One view type per family, in the order of the families.
VIEWS: tuple[tuple[str, type[BaseModel]], ...] = (
    ("define_purpose", DefinePurposeView),
    ("identify_vulnerabilities", IdentifyVulnerabilitiesView),
    ("identify_variables", IdentifyVariablesView),
    ("read_sources", ReadSourcesView),
    ("assign_responsibilities", AssignResponsibilitiesView),
    ("identify_beliefs_and_updates", IdentifyBeliefsAndUpdatesView),
    ("profile_controllers", ProfileControllersView),
    ("assess_loop_conditions", AssessLoopConditionsView),
    ("assess_coordination", AssessCoordinationView),
    ("review_control_structure", ReviewControlStructureView),
    ("judge_control_actions", JudgeControlActionsView),
    ("assess_context_knowledge", AssessContextKnowledgeView),
    ("explain_uncited_vulnerabilities", ExplainUncitedVulnerabilitiesView),
    ("explain_controller_causes", ExplainControllerCausesView),
    ("explain_information_causes", ExplainInformationCausesView),
    ("explain_path_and_process_causes", ExplainPathAndProcessCausesView),
    ("assemble_scenarios", AssembleScenariosView),
    ("derive_requirements", DeriveRequirementsView),
)

# The extra field groups a request may ask for, by family. Each name is a field
# of the family's view that holds `None` until the request asks.
EXTENSIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("define_purpose", ("supporting_sources",)),
    ("identify_vulnerabilities", ("risk_cards",)),
    ("identify_variables", ()),
    ("read_sources", ()),
    ("assign_responsibilities", ("spans",)),
    ("identify_beliefs_and_updates", ("spans", "tool_schema")),
    ("profile_controllers", ("spans",)),
    ("assess_loop_conditions", ("spans",)),
    ("assess_coordination", ("other_controllers", "spans")),
    ("review_control_structure", ()),
    ("judge_control_actions", ("loss_statements", "tool_schema", "spans")),
    ("assess_context_knowledge", ("spans",)),
    ("explain_uncited_vulnerabilities", ()),
    ("explain_controller_causes", ("spans",)),
    ("explain_information_causes", ("spans",)),
    ("explain_path_and_process_causes", ("spans", "tool_schema")),
    ("assemble_scenarios", ("spans",)),
    ("derive_requirements", ("spans", "tool_schema")),
)

# The extension kinds that the view of an action holds without a request, by
# action. The procedure of such an action reads or cites that context, so the
# action does not offer the kind (its `allowed_extensions` omit it).
SHOWN_BY_DEFAULT: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("assess_constraint_enforcement", ("spans",)),
    ("identify_control_actions", ("spans",)),
    ("identify_responsibility_constraints", ("spans",)),
)


def _with_defaults(key: QuestionKey, extensions: frozenset[str]) -> frozenset[str]:
    """`extensions` with the kinds that the view of the action of `key` shows
    by default."""
    return extensions.union(
        *(kinds for action, kinds in SHOWN_BY_DEFAULT if action == key.action)
    )


# The projection.


@dataclass(frozen=True)
class _Ctx:
    """What a reader needs of the snapshot, indexed once per projection."""

    snap: Snapshot
    alias: Alias
    index: dict[str, Record]
    holders: dict[str, str]
    live: frozenset[str]
    spans: dict[str, Span]
    specs: dict[str, ToolSpec]
    kinds: dict[str, str]
    tools: frozenset[str]
    args: frozenset[str]
    risks: frozenset[str]


Reader = Callable[[_Ctx, QuestionKey, frozenset[str]], BaseModel]


def project(
    snap: Snapshot,
    family: str,
    key: QuestionKey,
    aliases: AliasTable,
    extensions: frozenset[str] = frozenset(),
) -> BaseModel:
    """The view of one question: the view type of `family`, with the field group
    of each extension filled.

    Every risk, span, tool and tool argument shows under its alias in
    `aliases`; an element is its own alias. The snapshot need not enumerate the
    question: a subject the snapshot lacks gives a view without its records.

    The view reads the live snapshot (`live_snapshot`). Raises `ValueError` for a
    family that does not exist, for an extension the family does not offer and for
    an id that `aliases` lacks.
    """
    return project_live(live_snapshot(snap), family, key, aliases, extensions)


def project_live(
    live: Snapshot,
    family: str,
    key: QuestionKey,
    aliases: AliasTable,
    extensions: frozenset[str] = frozenset(),
) -> BaseModel:
    """`project` for `live`, a snapshot that is already live: a caller that
    projects many views from one snapshot finds the live snapshot once."""
    return _project(live, family, key, extensions, _lookup(aliases))


def view_ids(
    snap: Snapshot,
    family: str,
    key: QuestionKey,
    extensions: frozenset[str] = frozenset(),
) -> ViewRefs:
    """The ids the view of one question shows, by namespace.

    The view is projected once with an identity alias function and its
    references are read. A tool argument brings the tool that owns it, because
    the alias of an argument carries the alias of its tool.
    """
    return view_ids_live(live_snapshot(snap), family, key, extensions)


def view_ids_live(
    live: Snapshot,
    family: str,
    key: QuestionKey,
    extensions: frozenset[str] = frozenset(),
) -> ViewRefs:
    """`view_ids` for `live`, a snapshot that is already live."""
    found = _by_namespace(_project(live, family, key, extensions, _identity))
    return ViewRefs(
        elements=frozenset(found["element"]),
        risks=frozenset(found["risk"]),
        spans=frozenset(found["span"]),
        tools=frozenset(found["tool"]) | _home_tools(live, found["tool_arg"]),
        tool_args=frozenset(found["tool_arg"]),
    )


def _project(
    snap: Snapshot,
    family: str,
    key: QuestionKey,
    extensions: frozenset[str],
    alias: Alias,
) -> BaseModel:
    reader = _READERS.get(family)
    if reader is None:
        raise ValueError(f"{family} is not a request family")
    extra = extensions - set(dict(EXTENSIONS)[family])
    if extra:
        raise ValueError(f"{family} offers no extension {', '.join(sorted(extra))}")
    return reader(_context(snap, alias), key, _with_defaults(key, extensions))


def _identity(namespace: str, target: str) -> str:
    return target


def _lookup(table: AliasTable) -> Alias:
    known = {(e.namespace, e.target): e.alias for e in table.entries}

    def alias(namespace: str, target: str) -> str:
        if (namespace, target) not in known:
            raise ValueError(f"{namespace} {target} has no alias in this request")
        return known[(namespace, target)]

    return alias


def _by_namespace(value: BaseModel) -> defaultdict[str, list[str]]:
    """The ids `value` holds, by the namespace of the field that holds them, in
    the order of its fields."""
    where = {f.path: f.namespace for f in reference_fields(type(value))}
    found: defaultdict[str, list[str]] = defaultdict(list)
    for path, ident in references(value):
        found[where[path]].append(ident)
    return found


def _home_tools(snap: Snapshot, args: Iterable[str]) -> frozenset[str]:
    """The tools that own the arguments `args`, matched by tool name."""
    wanted = set(args)
    owners = {e.tool for e in snap.tool_elements if e.id in wanted}
    return frozenset(
        e.id for e in snap.tool_elements if e.kind == "tool" and e.tool in owners
    )


def _context(snap: Snapshot, alias: Alias) -> _Ctx:
    specs = _specs(snap)
    held = tuple(e for e in snap.tool_elements if e.tool in specs)
    return _Ctx(
        snap=snap,
        alias=alias,
        index=_index(snap),
        holders=_holders(snap),
        live=_live(snap),
        spans={s.id: s for s in snap.spans},
        specs=specs,
        kinds={d.id: d.kind for d in documents(snap)},
        tools=_ids(held, "tool"),
        args=_ids(held, "tool_arg"),
        risks=frozenset(card.risk_id for card in snap.input.risks),
    )


def _holders(snap: Snapshot) -> dict[str, str]:
    """The entity that holds each responsibility."""
    return {a.responsibility: a.holder for a in snap.allocations}


def _live(snap: Snapshot) -> frozenset[str]:
    """The ids of the claims that no resolution has superseded or withdrawn."""
    return frozenset(c for c, standing in standings(snap) if standing == "active")


def _specs(snap: Snapshot) -> dict[str, ToolSpec]:
    catalog = snap.input.tools
    return {} if catalog is None else {tool.name: tool for tool in catalog.tools}


def _index(snap: Snapshot) -> dict[str, Record]:
    """Every record other records can name, by id. A span or a tool element
    stands for an input, not for an element, so it stays out."""
    return {
        r.id: r for r in all_records(snap) if not isinstance(r, (Span, ToolElement))
    }


def _ids(elements: Iterable[ToolElement], kind: str) -> frozenset[str]:
    return frozenset(e.id for e in elements if e.kind == kind)


# Small readers of the key, of records and of options.


def _part(key: QuestionKey, number: int) -> str:
    """The id at `number` of the subject, which joins its ids with `+`, or the
    empty string when the subject has fewer."""
    parts = key.subject.split(KEY_JOINER)
    return parts[number] if number < len(parts) else ""


def _at(ctx: _Ctx, key: QuestionKey, number: int) -> Record | None:
    return ctx.index.get(_part(key, number))


def _typed[R: Record](ctx: _Ctx, ident: str | None, kind: type[R]) -> R | None:
    record = ctx.index.get(ident or "")
    return record if isinstance(record, kind) else None


def _rid(record: Record | None) -> str:
    return "" if record is None else record.id


def _when[T](extensions: frozenset[str], name: str, make: Callable[[], T]) -> T | None:
    return make() if name in extensions else None


def _not_yet_made(key: QuestionKey) -> frozenset[str]:
    """The view fields that the question of `key` leaves out (`NOT_YET_MADE`)."""
    return frozenset().union(
        *(fields for action, _, fields in NOT_YET_MADE if action == key.action)
    )


def _unless[T](omitted: Container[str], name: str, make: Callable[[], T]) -> T | None:
    return None if name in omitted else make()


def _opt[T, R](make: Callable[[_Ctx, T], R], ctx: _Ctx, value: T | None) -> R | None:
    return None if value is None else make(ctx, value)


def _among[R: Record](records: Iterable[R], ids: Iterable[str]) -> tuple[R, ...]:
    """The records whose id is one of `ids`, in the order of `records`."""
    wanted = set(ids)
    return tuple(r for r in records if r.id in wanted)


def _ordered(ctx: _Ctx, ids: Iterable[str]) -> tuple[Record, ...]:
    """The records the snapshot holds among `ids`, in the order of `ids`."""
    return tuple(ctx.index[i] for i in dict.fromkeys(ids) if i in ctx.index)


def _listed(value: tuple[str, ...] | Placeholder | None) -> tuple[str, ...]:
    """The ids of a link that a placeholder may stand in for."""
    return value if isinstance(value, tuple) else ()


def _gap(value: object) -> str | None:
    """What a placeholder says is missing, or None for a link the sources give."""
    return value.missing if isinstance(value, Placeholder) else None


# Items: any record, by its words and what it names.


def _own_words(record: object) -> str:
    return next((str(w) for f in _WORDS if (w := getattr(record, f, None))), "")


def _scope_text(scope: Scope) -> str:
    """The purpose of a scope, then its system, properties and boundary: what
    lies inside, the environment and what the analysis leaves out. A part the
    scope leaves empty stays out."""
    parts = (
        ("purpose", scope.purpose),
        ("system", scope.system),
        ("properties", "; ".join(scope.properties)),
        ("inside", "; ".join(scope.inside)),
        ("environment", "; ".join(scope.environment)),
        ("exclusions", "; ".join(scope.exclusions)),
    )
    return " | ".join(f"{name}: {words}" for name, words in parts if words)


def _wording(ctx: _Ctx, record: Record) -> str:
    """The words of a record, else the words of the record it carries: a flow
    carries an item and a control flow an action."""
    if isinstance(record, Scope):
        return _scope_text(record)
    carried = getattr(record, "item", None) or getattr(record, "action", None)
    return _own_words(record) or _own_words(ctx.index.get(carried or ""))


def _detail(record: Record) -> str:
    if isinstance(record, CausalFactor):
        return f"{record.origin}, {'failure' if record.failure else 'as specified'}"
    if isinstance(record, Actor):
        return record.role
    return str(
        getattr(record, "kind", None)
        or getattr(record, "type", None)
        or getattr(record, "share", None)
        or ""
    )


def _item(ctx: _Ctx, record: Record) -> Item:
    named = _by_namespace(record)
    return Item(
        ref=record.id,
        kind=type(record).__name__,
        detail=_detail(record),
        text=_wording(ctx, record),
        links=tuple(i for i in dict.fromkeys(named["element"]) if i in ctx.index),
        risks=tuple(
            ctx.alias("risk", i) for i in dict.fromkeys(named["risk"]) if i in ctx.risks
        ),
    )


def _items(ctx: _Ctx, records: Iterable[Record]) -> tuple[Item, ...]:
    return tuple(_item(ctx, record) for record in records)


def _one(ctx: _Ctx, record: Record | None) -> Item | None:
    return _opt(_item, ctx, record)


def _latest(ctx: _Ctx, records: Sequence[Record]) -> Item | None:
    """The record the snapshot holds last, as the questions that track the scope
    ask about the newest one."""
    return _one(ctx, records[-1] if records else None)


def _subject(ctx: _Ctx, key: QuestionKey) -> Item | None:
    return _one(ctx, _at(ctx, key, 0))


# Spans and risks.


def _lines(ctx: _Ctx, spans: Iterable[Span]) -> tuple[SpanLine, ...]:
    return tuple(SpanLine(span=ctx.alias("span", s.id), text=s.text) for s in spans)


def _cited(
    ctx: _Ctx, records: Iterable[object], also: Iterable[str] = ()
) -> tuple[SpanLine, ...]:
    """The sentences that the evidence of `records` cites, with the sentences
    `also` names, that the snapshot holds, in the order of the text."""
    cited = {
        e.ref for r in records for e in getattr(r, "evidence", ()) if e.kind == "span"
    }
    held = sorted((cited | set(also)) & ctx.spans.keys(), key=_order)
    return _lines(ctx, (ctx.spans[i] for i in held))


def _use_case_ids(ctx: _Ctx) -> tuple[str, ...]:
    """The ids of the sentences of the use case."""
    return tuple(
        s.id for s in ctx.snap.spans if ctx.kinds.get(s.document) == "use_case"
    )


def _document_spans(ctx: _Ctx, kind: str) -> tuple[SpanLine, ...]:
    """The sentences of the documents of one kind."""
    return _lines(ctx, (s for s in ctx.snap.spans if ctx.kinds.get(s.document) == kind))


def _cards(ctx: _Ctx, cards: Iterable[RiskInput]) -> tuple[RiskCard, ...]:
    return tuple(
        RiskCard(
            risk=ctx.alias("risk", card.risk_id),
            name=card.name,
            description=card.description,
        )
        for card in cards
    )


def _risk_cards(ctx: _Ctx) -> tuple[RiskCard, ...]:
    return _cards(ctx, ctx.snap.input.risks)


# Tools.


def _tool_elements(ctx: _Ctx, ids: Iterable[str]) -> tuple[ToolElement, ...]:
    wanted = set(ids) & ctx.tools
    return tuple(e for e in ctx.snap.tool_elements if e.id in wanted)


def _first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[0] if lines else ""


def _tool_lines(ctx: _Ctx, ids: Iterable[str]) -> tuple[ToolLine, ...]:
    return tuple(
        ToolLine(
            tool=ctx.alias("tool", e.id),
            name=e.name,
            description=_first_line(ctx.specs[e.tool].description),
        )
        for e in _tool_elements(ctx, ids)
    )


def _tool_args(ctx: _Ctx, tool: ToolElement) -> tuple[ToolArg, ...]:
    return tuple(
        ToolArg(arg=ctx.alias("tool_arg", e.id), name=e.name)
        for e in ctx.snap.tool_elements
        if e.id in ctx.args and e.tool == tool.tool
    )


def _tool_schemas(ctx: _Ctx, ids: Iterable[str]) -> tuple[ToolSchema, ...]:
    return tuple(
        ToolSchema(
            tool=ctx.alias("tool", e.id),
            name=e.name,
            description=ctx.specs[e.tool].description,
            args=_tool_args(ctx, e),
            input_schema=ctx.specs[e.tool].input_schema_json,
            output_schema=ctx.specs[e.tool].output_schema_json,
            annotations=ctx.specs[e.tool].annotations_json,
        )
        for e in _tool_elements(ctx, ids)
    )


def _output_names(spec: ToolSpec) -> tuple[str, ...]:
    schema = json.loads(spec.output_schema_json or "{}")
    return tuple(sorted(schema.get("properties", {})))


def _tool_outputs(ctx: _Ctx, ids: Iterable[str]) -> tuple[ToolOutput, ...]:
    return tuple(
        ToolOutput(
            tool=ctx.alias("tool", e.id),
            name=e.name,
            fields=_output_names(ctx.specs[e.tool]),
            declared=ctx.specs[e.tool].output_schema_json is not None,
        )
        for e in _tool_elements(ctx, ids)
    )


# Claims.


def _claims_on(
    ctx: _Ctx, subjects: Iterable[str], attributes: Container[str] | None = None
) -> tuple[Claim, ...]:
    """The active claims on `subjects`, of the given attributes or of any."""
    wanted = set(subjects)
    return tuple(
        c
        for c in ctx.snap.claims
        if c.subject in wanted
        and c.id in ctx.live
        and (attributes is None or c.attribute in attributes)
    )


def _asserted(claim: Claim) -> bool:
    return claim.polarity == "asserts" and claim.status == "known"


def _binding(ctx: _Ctx, claim: Claim) -> str | None:
    operation = getattr(claim.value, "tool_operation", None)
    if operation in ctx.tools:
        return ctx.alias("tool", operation)
    return operation if operation == "none_bound" else None


def _claim_line(ctx: _Ctx, claim: Claim) -> ClaimLine:
    value = claim.value.model_dump(
        mode="json", exclude_defaults=True, exclude={"kind", "tool_operation"}
    )
    return ClaimLine(
        ref=claim.id,
        subject=claim.subject,
        attribute=claim.attribute,
        polarity=claim.polarity,
        status=claim.status,
        items=tuple(sorted(claim.scope.items)),
        value=json.dumps(value, sort_keys=True),
        bound=_binding(ctx, claim),
    )


def _claim_lines(ctx: _Ctx, claims: Iterable[Claim]) -> tuple[ClaimLine, ...]:
    return tuple(_claim_line(ctx, c) for c in claims)


# Variables and actions.


def _domain(ctx: _Ctx, variable: str) -> tuple[str, ...]:
    claims = _claims_on(ctx, (variable,), {"domain"})
    return tuple(sorted({i for c in claims if _asserted(c) for i in c.scope.items}))


def _variable_line(
    ctx: _Ctx, variable: Variable, domain: tuple[str, ...] | None = None
) -> VariableLine:
    return VariableLine(
        ref=variable.id,
        name=variable.name,
        subject=variable.subject,
        domain=_domain(ctx, variable.id) if domain is None else domain,
    )


def _variable_lines(
    ctx: _Ctx, variables: Iterable[Variable]
) -> tuple[VariableLine, ...]:
    return tuple(_variable_line(ctx, v) for v in variables)


def _state_lines(ctx: _Ctx, variables: Iterable[Variable]) -> tuple[StateLine, ...]:
    return tuple(
        StateLine(ref=v.id, name=v.name, domain=_domain(ctx, v.id)) for v in variables
    )


def _named_lines(variables: Iterable[Variable]) -> tuple[StateLine, ...]:
    """The variables by name only, to be named again."""
    return tuple(StateLine(ref=v.id, name=v.name, domain=()) for v in variables)


def _bound_tool(ctx: _Ctx, action: ControlAction | None) -> str | None:
    """The tool an action uses: the tool of its active binding claim, else the
    tool that seeded it. A binding to no tool leaves the action without one."""
    named = [
        c.value.tool_operation
        for c in _claims_on(ctx, (_rid(action),), {"binding"})
        if _asserted(c)
    ]
    chosen = named[0] if named else getattr(action, "seeded_from", None)
    return chosen if chosen in ctx.tools else None


def _arg(ctx: _Ctx, arg: str | None) -> str | None:
    return ctx.alias("tool_arg", arg) if arg in ctx.args else None


def _action_line(ctx: _Ctx, action: ControlAction) -> ActionLine:
    tool = _bound_tool(ctx, action)
    return ActionLine(
        ref=action.id,
        label=action.label,
        issuers=action.issuers,
        controller=_controller_of(ctx, action),
        params=tuple(
            ParamLine(name=p.name, arg=_arg(ctx, p.tool_arg)) for p in action.params
        ),
        tool=None if tool is None else ctx.alias("tool", tool),
    )


def _action_lines(
    ctx: _Ctx, actions: Iterable[ControlAction]
) -> tuple[ActionLine, ...]:
    return tuple(_action_line(ctx, a) for a in actions)


def _candidates(ctx: _Ctx, action: str) -> tuple[str, ...]:
    """The candidate context variables of an action, in the order of the ids;
    none for an id that is no control action."""
    try:
        found = context_variable_candidates(ctx.snap, action)
    except KeyError:
        return ()
    return tuple(sorted(found, key=_order))


def _selected(ctx: _Ctx, action: str) -> tuple[str, ...]:
    chosen = [s.variables for s in ctx.snap.context_selections if s.action == action]
    return chosen[-1] if chosen else ()


# The structure around a responsibility, an entity or an action.


def _owners(ctx: _Ctx, record: Record | None) -> tuple[str, ...]:
    """The responsibilities a record belongs to: the one it is, the one that holds
    a belief, or the ones that issue an action."""
    if isinstance(record, BeliefUpdate):
        return _owners(ctx, ctx.index.get(record.belief))
    if isinstance(record, Belief):
        return (record.holder,)
    if isinstance(record, ControlAction):
        return record.issuers
    return () if record is None else (record.id,)


def _issued_by(ctx: _Ctx, responsibility: str) -> tuple[ControlAction, ...]:
    return tuple(a for a in ctx.snap.control_actions if responsibility in a.issuers)


def _issued_by_any(
    ctx: _Ctx, responsibilities: Iterable[str]
) -> tuple[ControlAction, ...]:
    """The actions that any of the responsibilities issues."""
    wanted = frozenset(responsibilities)
    return tuple(a for a in ctx.snap.control_actions if wanted.intersection(a.issuers))


def _beliefs_of(ctx: _Ctx, responsibility: str) -> tuple[Belief, ...]:
    return _beliefs_of_all(ctx, (responsibility,))


def _beliefs_of_all(ctx: _Ctx, responsibilities: Iterable[str]) -> tuple[Belief, ...]:
    """The beliefs that any of the responsibilities holds."""
    wanted = frozenset(responsibilities)
    return tuple(b for b in ctx.snap.beliefs if b.holder in wanted)


def _flows_into(ctx: _Ctx, entity: str | None) -> tuple[Record, ...]:
    return tuple(f for f in ctx.snap.information_flows if f.sink == entity)


def _flows_touching(ctx: _Ctx, entity: str) -> tuple[Record, ...]:
    """The information flows that leave or reach an entity."""
    return tuple(f for f in ctx.snap.information_flows if entity in (f.source, f.sink))


def _control_flows(ctx: _Ctx, actions: Iterable[ControlAction]) -> tuple[Record, ...]:
    wanted = {a.id for a in actions}
    return tuple(f for f in current_control_flows(ctx.snap) if f.action in wanted)


def _action_ids(ctx: _Ctx, action: ControlAction | None) -> tuple[str, ...]:
    """The ids an action's claims may be on: the action and its control flows."""
    flows = _control_flows(ctx, () if action is None else (action,))
    return (_rid(action), *(f.id for f in flows))


def _updates_for(ctx: _Ctx, flows: Iterable[str]) -> tuple[BeliefUpdate, ...]:
    wanted = set(flows)
    return tuple(u for u in ctx.snap.belief_updates if u.flow in wanted)


def _updates_of(ctx: _Ctx, beliefs: Iterable[Belief]) -> tuple[BeliefUpdate, ...]:
    wanted = {b.id for b in beliefs}
    return tuple(u for u in ctx.snap.belief_updates if u.belief in wanted)


def _controller_of(ctx: _Ctx, action: ControlAction | None) -> str | None:
    """The entity that issues the action. Its issuers share one holder, so the
    first that has one decides."""
    held = (ctx.holders.get(i) for i in (() if action is None else action.issuers))
    return next((h for h in held if h is not None), None)


def _uca_of(ctx: _Ctx, record: Record | None) -> UCA | None:
    """The UCA a record is or the UCA a seed derives from."""
    if isinstance(record, UCA):
        return record
    return _typed(ctx, getattr(record, "derived_from_uca", None), UCA)


# Readers: one per family.


def _define_purpose(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    snap = ctx.snap
    later = _not_yet_made(key)
    return DefinePurposeView(
        subject=_subject(ctx, key),
        scope=_latest(ctx, snap.scopes),
        stakeholders=_unless(
            later, "stakeholders", lambda: _items(ctx, snap.stakeholders)
        ),
        values=_unless(later, "values", lambda: _items(ctx, snap.values)),
        losses=_unless(later, "losses", lambda: _listed_losses(ctx)),
        spans=_document_spans(ctx, "use_case"),
        risk_cards=_risk_cards(ctx),
        supporting_sources=_when(
            ext | _scope_extensions(key),
            "supporting_sources",
            lambda: _document_spans(ctx, "supporting"),
        ),
    )


def _listed_losses(ctx: _Ctx) -> tuple[Item, ...]:
    """The losses with their words and the values they come from, and not the
    risks they come from: the risk questions write those links, so a view that
    showed them would change under the siblings of each answer."""
    return tuple(
        _item(ctx, loss).model_copy(update={"risks": ()}) for loss in ctx.snap.losses
    )


def _scope_extensions(key: QuestionKey) -> frozenset[str]:
    """The field groups the question that fixes the scope shows without being
    asked: it reads the supporting sources, and it asks once."""
    shown = frozenset({"supporting_sources"})
    return shown if key.action == SCOPE_ACTION else frozenset()


def _losses_shown(snap: Snapshot, reviewed: Vulnerability | None) -> tuple[Record, ...]:
    """Every loss for the question about a loss, which names the losses of each
    vulnerability it states; the losses of the vulnerability for a question that
    judges one vulnerability."""
    if reviewed is None:
        return snap.losses
    return _among(snap.losses, reviewed.losses)


def _vulnerabilities_shown(
    snap: Snapshot, subject: Record | None
) -> tuple[Record, ...]:
    """The vulnerabilities that already lead to the loss a question asks about,
    so that the answer states none again. A question that judges one vulnerability
    shows it as the subject and no other."""
    if not isinstance(subject, Loss):
        return ()
    return tuple(v for v in snap.vulnerabilities if subject.id in v.losses)


def _identify_vulnerabilities(
    ctx: _Ctx, key: QuestionKey, ext: frozenset[str]
) -> BaseModel:
    snap = ctx.snap
    subject = _at(ctx, key, 0)
    reviewed = subject if isinstance(subject, Vulnerability) else None
    loss = _typed(ctx, _part(key, 0), Loss) if key.action == FINDING_ACTION else None
    return IdentifyVulnerabilitiesView(
        subject=_subject(ctx, key),
        scope=_latest(ctx, snap.scopes),
        loss_values=_opt(_loss_values, ctx, loss),
        loss_risk_cards=_opt(_loss_cards, ctx, loss),
        losses=_items(ctx, _losses_shown(snap, reviewed)),
        vulnerabilities=_items(ctx, _vulnerabilities_shown(snap, loss)),
        risk_cards=_when(ext, "risk_cards", lambda: _risk_cards(ctx)),
    )


def _loss_values(ctx: _Ctx, loss: Loss) -> tuple[Item, ...]:
    """The values a loss comes from."""
    return _items(ctx, _among(ctx.snap.values, loss.from_values))


def _loss_cards(ctx: _Ctx, loss: Loss) -> tuple[RiskCard, ...]:
    """The risk cards a loss comes from, in the order of the cards."""
    wanted = set(loss.from_risks)
    return _cards(ctx, (c for c in ctx.snap.input.risks if c.risk_id in wanted))


def _concerns(vulnerability: Vulnerability, record: Record | None) -> bool:
    if isinstance(record, Variable):
        return record.id in vulnerability.about
    return isinstance(record, SystemConstraint) and (
        vulnerability.id in record.vulnerabilities
    )


def _vulnerability_of(ctx: _Ctx, head: str) -> Vulnerability | None:
    """The vulnerability a record is: itself, the first one a variable is about
    or the first one a constraint prevents."""
    record = ctx.index.get(head)
    if isinstance(record, Vulnerability):
        return record
    return next((v for v in ctx.snap.vulnerabilities if _concerns(v, record)), None)


def _identify_variables(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    """The view of the family, by the action asked. Naming the states of a
    vulnerability needs the variables of the analysis, to name one again; saying
    what one variable is a function of needs that variable and its own parts."""
    if key.action == "decompose_variables":
        return _decomposition(ctx, key, ext)
    vulnerability = _vulnerability_of(ctx, _part(key, 0))
    variables = listed_variables(ctx.snap)
    own = set(getattr(vulnerability, "about", ()))
    return IdentifyVariablesView(
        subject=_subject(ctx, key),
        vulnerability=_one(ctx, vulnerability),
        constraints=_items(ctx, _addressing(ctx, vulnerability)),
        variables=_named_lines(variables),
        own=_state_lines(ctx, (v for v in variables if v.id in own)),
        parts=None,
        spans=_cited(ctx, variables, _use_case_ids(ctx)),
    )


def _addressing(
    ctx: _Ctx, vulnerability: Vulnerability | None
) -> tuple[SystemConstraint, ...]:
    """The system constraints that address the vulnerability."""
    return tuple(
        c
        for c in ctx.snap.system_constraints
        if _rid(vulnerability) in c.vulnerabilities
    )


def _decomposition(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    """The variable, the vulnerability it is first about with its constraints,
    and the parts the variable already has, so that a question asked again names
    a part it made before in the words it has."""
    variable = _typed(ctx, _part(key, 0), Variable)
    vulnerability = _vulnerability_of(ctx, _part(key, 0))
    held = set(getattr(variable, "computed_from_variables", ()))
    parts = tuple(v for v in ctx.snap.variables if v.id in held)
    return IdentifyVariablesView(
        subject=_subject(ctx, key),
        vulnerability=_one(ctx, vulnerability),
        constraints=_items(ctx, _addressing(ctx, vulnerability)),
        variables=None,
        own=None,
        parts=_state_lines(ctx, parts),
        spans=_cited(ctx, (variable, *parts), _use_case_ids(ctx)),
    )


def _read_sources(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    span = ctx.spans.get(_part(key, 0))
    shown = _lines(ctx, () if span is None else (span,))
    return ReadSourcesView(
        span=next(iter(shown), None),
        document_kind=ctx.kinds.get(getattr(span, "document", "")),
        scope=_latest(ctx, ctx.snap.scopes),
    )


def _shown(**fields: object) -> BaseModel:
    """The view of the family with the fields given and the others not shown."""
    nothing = {name: None for name in AssignResponsibilitiesView.model_fields}
    return AssignResponsibilitiesView.model_validate({**nothing, **fields})


def _assign_responsibilities(
    ctx: _Ctx, key: QuestionKey, ext: frozenset[str]
) -> BaseModel:
    """The view of the family, by the action asked: each action shows what its
    procedure reads. The assignment of a constraint needs every function, entity
    and responsibility, to name holders and to avoid a second entity for the
    same part; the actions that follow one responsibility need only its own
    slice, so their prompts do not grow with the analysis."""
    reader = _FAMILY_READERS.get(key.action, _assignment)
    return reader(ctx, key, ext)


def _cites(ctx: _Ctx) -> tuple[Record, ...]:
    """The records whose cited sentences the family offers on request: the
    entities and the responsibilities. The sentences are the ones of the
    sources, so they grow with the sources and not with the analysis."""
    return (*ctx.snap.entities, *ctx.snap.responsibilities)


def _assignment(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    """The constraint, the constraints that address a vulnerability it addresses,
    the functions and entities of the analysis, and the responsibilities already
    traced to the constraint, so that a question asked again names one in the words
    it has."""
    snap = ctx.snap
    constraint = _typed(ctx, _part(key, 0), SystemConstraint)
    related = () if constraint is None else constraints_sharing(snap, constraint)
    traced = tuple(r for r in snap.responsibilities if _rid(constraint) in r.traces_to)
    return _shown(
        subject=_subject(ctx, key),
        constraints=_items(ctx, related),
        functions=_items(ctx, snap.system_functions),
        entities=_items(ctx, snap.entities),
        responsibilities=_items(ctx, traced),
        tool_seeds=_tool_lines(ctx, ctx.tools),
        spans=_when(ext, "spans", lambda: _cited(ctx, _cites(ctx))),
    )


def _responsibility_constraints(
    ctx: _Ctx, key: QuestionKey, ext: frozenset[str]
) -> BaseModel:
    """The responsibility, the system constraints it traces to and the sentences
    that the responsibility and its holder cite, which the procedure tells the
    model to cite for each constraint it writes. The constraints hold no
    sentences of their own."""
    responsibility = _typed(ctx, _part(key, 0), Responsibility)
    traced = _ordered(ctx, () if responsibility is None else responsibility.traces_to)
    holder = ctx.index.get(ctx.holders.get(_rid(responsibility), ""))
    return _shown(
        subject=_subject(ctx, key),
        constraints=_items(ctx, traced),
        spans=_cited(ctx, (responsibility, holder, *traced)),
    )


def _control_actions(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    """The responsibility, its holder, the actions it already issues, the tools
    whose seeded candidates it can confirm and the sentences that the
    responsibility and its holder cite, which the procedure tells the model to
    cite for each action. A request for more sentences adds those that every
    entity and responsibility cite."""
    responsibility = _typed(ctx, _part(key, 0), Responsibility)
    holder = ctx.index.get(ctx.holders.get(_rid(responsibility), ""))
    issued = _issued_by(ctx, _rid(responsibility))
    wide = "spans" in ext
    return _shown(
        subject=_subject(ctx, key),
        holder=_one(ctx, holder),
        actions=_items(ctx, issued),
        tool_seeds=_tool_lines(ctx, ctx.tools),
        spans=_cited(ctx, _cites(ctx) if wide else (responsibility, holder)),
    )


def _allocation(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    """The variable and the entities that may hold it."""
    snap = ctx.snap
    return _shown(
        subject=_subject(ctx, key),
        entities=_items(ctx, snap.entities),
        spans=_when(ext, "spans", lambda: _cited(ctx, _cites(ctx))),
    )


_FAMILY_READERS: dict[str, Reader] = {
    "assign_responsibilities": _assignment,
    "identify_responsibility_constraints": _responsibility_constraints,
    "identify_control_actions": _control_actions,
    "allocate_variables": _allocation,
}


# The actions whose view lists the variables of the responsibility, not every
# variable: the belief of a responsibility is about the states its constraints
# depend on. The path of a control action may end in any variable.
NARROWED_BELIEF_ACTIONS = ("identify_beliefs", "identify_belief_updates")


def _believed_about(
    ctx: _Ctx, responsibilities: Iterable[Responsibility], beliefs: Iterable[Belief]
) -> tuple[Variable, ...]:
    """The variables the responsibilities depend on (`relevant_variables`) and the
    ones their beliefs already represent, so that a belief shown never names a
    variable the view lacks."""
    wanted = {ref for belief in beliefs for ref in belief.represents}
    for responsibility in responsibilities:
        wanted |= {v.id for v in relevant_variables(ctx.snap, responsibility)}
    return tuple(v for v in structure_variables(ctx.snap) if v.id in wanted)


def _belief_variables(
    ctx: _Ctx,
    action: str,
    responsibilities: Iterable[Responsibility],
    beliefs: Iterable[Belief],
    record: Record | None,
) -> tuple[Variable, ...]:
    """The variables a belief question lists. The question about the update of one
    belief reads only the variables that belief represents; the question about the
    beliefs of a responsibility reads the variables the responsibility depends on;
    the others read every variable of the structure."""
    if action == "identify_belief_updates" and isinstance(record, Belief):
        return _among(structure_variables(ctx.snap), record.represents)
    if action in NARROWED_BELIEF_ACTIONS:
        return _believed_about(ctx, responsibilities, beliefs)
    return structure_variables(ctx.snap)


# The questions of the belief family that read the sentences of the sources, and
# those that name entities. The other questions of the family do not.
_READS_SENTENCES = frozenset(
    {"identify_belief_updates", "trace_control_paths", "assess_belief_updates"}
)
_NAMES_ENTITIES = frozenset({"identify_belief_updates", "trace_control_paths"})


def _belief_flows(
    ctx: _Ctx, action: str, record: Record | None, holder: str | None
) -> tuple[Record, ...]:
    """The flows a belief question reads: for the update of a belief, the flows
    about the variables of the belief; for the assessment of an update, the flow
    that feeds the belief; for the others, the flows into the holder."""
    if action == "identify_belief_updates" and isinstance(record, Belief):
        return candidate_flows(ctx.snap, record)
    if action == "assess_belief_updates" and isinstance(record, BeliefUpdate):
        return _among(ctx.snap.information_flows, (record.flow,))
    return _flows_into(ctx, holder)


def _belief_spans(
    ctx: _Ctx, key: QuestionKey, ext: frozenset[str], cited: Iterable[object]
) -> tuple[SpanLine, ...] | None:
    """The sentences of the sources for a question that reads them; for the
    others, the sentences the records cite, when a request asks."""
    if key.action in _READS_SENTENCES:
        return _lines(ctx, ctx.snap.spans)
    return _when(ext, "spans", lambda: _cited(ctx, cited))


def _held_by(
    ctx: _Ctx, owners: Iterable[str]
) -> tuple[tuple[Responsibility, ...], str | None]:
    """The responsibilities among the owners, and the holder they share; none
    when no responsibility has one."""
    responsibilities = tuple(
        r for r in (_typed(ctx, o, Responsibility) for o in owners) if r is not None
    )
    held = (ctx.holders.get(r.id) for r in responsibilities)
    return responsibilities, next((h for h in held if h is not None), None)


def _beliefs_and_updates(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    record = ctx.index.get(_part(key, 0))
    owners = _owners(ctx, record)
    responsibilities, holder = _held_by(ctx, owners)
    own = key.action == "identify_belief_updates" and isinstance(record, Belief)
    actions = _issued_by_any(ctx, owners)
    beliefs = _beliefs_of_all(ctx, owners)
    later = _not_yet_made(key)
    flows = _belief_flows(ctx, key.action, record, holder)
    entities = ctx.snap.entities if key.action in _NAMES_ENTITIES else ()
    return IdentifyBeliefsAndUpdatesView(
        subject=_subject(ctx, key),
        responsibilities=_items(ctx, responsibilities),
        holder=_one(ctx, ctx.index.get(holder or "")),
        actions=None if own else _items(ctx, actions),
        beliefs=None if own or "beliefs" in later else _items(ctx, beliefs),
        variables=_variable_lines(
            ctx, _belief_variables(ctx, key.action, responsibilities, beliefs, record)
        ),
        entities=_items(ctx, entities),
        flows=_unless(later, "flows", lambda: _items(ctx, flows)),
        tools=_tool_lines(ctx, ctx.tools),
        spans=_belief_spans(ctx, key, ext, (*responsibilities, *actions, *beliefs)),
        tool_schema=_when(ext, "tool_schema", lambda: _tool_schemas(ctx, ctx.tools)),
    )


def _distinct(records: Iterable[Record]) -> tuple[Record, ...]:
    """The records without a repeat of an id, in the order of first sight."""
    return tuple({r.id: r for r in records}.values())


def _received(ctx: _Ctx, entity: str) -> tuple[Record, ...]:
    """The control flows whose recipient is the entity."""
    return tuple(f for f in ctx.snap.control_flows if f.recipient == entity)


def _profile_flows(
    ctx: _Ctx,
    entity: str,
    actions: Iterable[ControlAction],
    updates: Iterable[BeliefUpdate],
) -> tuple[Record, ...]:
    """The flows of a profile: the control flows the controller issues and
    receives, and the information flows that leave or reach it or update its
    beliefs."""
    return _distinct(
        (
            *_control_flows(ctx, actions),
            *_received(ctx, entity),
            *_flows_touching(ctx, entity),
            *_among(ctx.snap.information_flows, (u.flow for u in updates)),
        )
    )


def _profile_controllers(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    entity = _typed(ctx, _part(key, 0), Entity)
    held = tuple(
        r for r in ctx.snap.responsibilities if ctx.holders.get(r.id) == _rid(entity)
    )
    actions = _issued_by_any(ctx, (r.id for r in held))
    beliefs = tuple(b for r in held for b in _beliefs_of(ctx, r.id))
    updates = _updates_of(ctx, beliefs)
    represented = _among(
        structure_variables(ctx.snap), (v for b in beliefs for v in b.represents)
    )
    flows = _profile_flows(ctx, _rid(entity), actions, updates)
    return ProfileControllersView(
        controller=_one(ctx, entity),
        responsibilities=_items(ctx, held),
        actions=_items(ctx, actions),
        beliefs=_items(ctx, beliefs),
        updates=_items(ctx, updates),
        variables=_variable_lines(ctx, represented),
        entities=_items(ctx, flow_ends(ctx.snap, flows, _rid(entity))),
        flows=_items(ctx, flows),
        spans=_when(
            ext, "spans", lambda: _cited(ctx, (entity, *held, *actions, *beliefs))
        ),
    )


# The loop question that reads the beliefs of a variable; the other one, on the
# enforcement of a constraint, reads the responsibilities that trace to it.
_LOOP_ACTION = "assess_loop_conditions"


def _loop_vulnerabilities(
    ctx: _Ctx, record: Record | None
) -> tuple[Vulnerability, ...]:
    """The vulnerabilities a loop question concerns: the one it names, the ones
    that name its variable or the ones its constraint prevents."""
    if isinstance(record, Vulnerability):
        return (record,)
    return tuple(v for v in ctx.snap.vulnerabilities if _concerns(v, record))


def _loop_variables(
    ctx: _Ctx, record: Record | None, vulnerabilities: Iterable[Vulnerability]
) -> tuple[Variable, ...]:
    """The variable a question names, else the variables its vulnerabilities
    are about."""
    if isinstance(record, Variable):
        return (record,)
    return _among(
        structure_variables(ctx.snap), (x for v in vulnerabilities for x in v.about)
    )


def _covering(
    ctx: _Ctx, record: Record | None, vulnerabilities: Iterable[Vulnerability]
) -> tuple[Responsibility, ...]:
    """The responsibilities that trace to the constraint a question names, else
    to a constraint that prevents one of its vulnerabilities."""
    if isinstance(record, SystemConstraint):
        wanted = {record.id}
    else:
        named = {v.id for v in vulnerabilities}
        wanted = {
            c.id for c in ctx.snap.system_constraints if named & set(c.vulnerabilities)
        }
    return tuple(r for r in ctx.snap.responsibilities if wanted & set(r.traces_to))


def _loop_actions(
    ctx: _Ctx, variables: Iterable[str], issuers: Iterable[Responsibility], action: str
) -> tuple[ControlAction, ...]:
    """The actions that act on the variables; for the enforcement of a
    constraint, also the actions its responsibilities issue."""
    chosen = {a.id for a in acting_on(ctx.snap, variables)}
    if action == "assess_constraint_enforcement":
        chosen |= {a.id for r in issuers for a in _issued_by(ctx, r.id)}
    return _among(ctx.snap.control_actions, chosen)


def _holder_lines(
    ctx: _Ctx, responsibilities: Iterable[Responsibility]
) -> tuple[HolderLine, ...]:
    """The allocations of the responsibilities, each holder by name."""
    wanted = {r.id for r in responsibilities}
    names = {e.id: e.name for e in ctx.snap.entities}
    return tuple(
        HolderLine(
            responsibility=a.responsibility,
            holder=a.holder,
            name=names.get(a.holder, ""),
            share=a.share,
        )
        for a in ctx.snap.allocations
        if a.responsibility in wanted
    )


def _loop_flows(
    ctx: _Ctx, variables: Iterable[str], actions: Iterable[ControlAction]
) -> tuple[Record, ...]:
    """The control flows of the actions and the information flows that carry
    the variables: those that update a belief about one and those whose item
    describes one."""
    wanted = set(variables)
    ids = _updating(ctx, wanted) | _describing(ctx, wanted)
    return (
        *_control_flows(ctx, actions),
        *_among(ctx.snap.information_flows, ids),
    )


def _updating(ctx: _Ctx, wanted: set[str]) -> set[str]:
    """The information flows that update a belief about one of `wanted`."""
    beliefs = {b.id for b in ctx.snap.beliefs if wanted & set(b.represents)}
    return {u.flow for u in ctx.snap.belief_updates if u.belief in beliefs}


def _describing(ctx: _Ctx, wanted: set[str]) -> set[str]:
    """The information flows whose item describes one of `wanted`."""
    items = {i.id for i in ctx.snap.information_items if wanted & set(i.describes)}
    return {f.id for f in ctx.snap.information_flows if f.item in items}


def _loop_beliefs(ctx: _Ctx, variables: Iterable[str]) -> tuple[Belief, ...]:
    """The beliefs that represent one of the variables."""
    wanted = set(variables)
    return tuple(b for b in ctx.snap.beliefs if wanted & set(b.represents))


def _loop_conditions(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    record = _at(ctx, key, 0)
    vulnerabilities = _loop_vulnerabilities(ctx, record)
    variables = _loop_variables(ctx, record, vulnerabilities)
    ids = [v.id for v in variables]
    covering = _covering(ctx, record, vulnerabilities)
    actions = _loop_actions(ctx, ids, covering, key.action)
    beliefs = _loop_beliefs(ctx, ids) if key.action == _LOOP_ACTION else ()
    shown = (
        (i for a in actions for i in a.issuers) if key.action == _LOOP_ACTION else ()
    )
    responsibilities = _among(
        ctx.snap.responsibilities, (*(r.id for r in covering), *shown)
    )
    return AssessLoopConditionsView(
        subject=_subject(ctx, key),
        vulnerabilities=_items(ctx, vulnerabilities),
        variables=_variable_lines(ctx, variables),
        responsibilities=_items(ctx, responsibilities),
        holders=_holder_lines(ctx, responsibilities),
        actions=_items(ctx, actions),
        beliefs=_items(ctx, beliefs),
        updates=_items(ctx, _updates_of(ctx, beliefs)),
        flows=_items(ctx, _loop_flows(ctx, ids, actions)),
        spans=_when(
            ext, "spans", lambda: _cited(ctx, (*variables, *actions, *beliefs))
        ),
    )


def _referrers(ctx: _Ctx, ids: Iterable[str]) -> tuple[Record, ...]:
    """The records of the structure that name one of `ids`, but not `ids`."""
    wanted = set(ids)
    return tuple(
        r
        for table in _NEIGHBOURS
        for r in getattr(ctx.snap, table)
        if r.id not in wanted and wanted & set(_by_namespace(r)["element"])
    )


def _other_controllers(
    ctx: _Ctx, ids: Iterable[str], shown: Iterable[Record]
) -> tuple[Entity, ...]:
    """The entities that hold a responsibility and take no part in `shown`. An
    entity takes part when it is a subject or holds a responsibility that a
    shown record names."""
    named = {n for r in shown for n in _by_namespace(r)["element"]}
    involved = {ctx.holders[n] for n in named if n in ctx.holders} | set(ids)
    return tuple(
        e for e in ctx.snap.entities if e.id in set(ctx.holders.values()) - involved
    )


def _controller_scope(ctx: _Ctx, entity: Record | None) -> tuple[Record, ...]:
    """What a controller does: the responsibilities it holds, the actions they
    issue, the control flows of those actions and the entities that receive
    them."""
    held = tuple(
        r for r in ctx.snap.responsibilities if ctx.holders.get(r.id) == _rid(entity)
    )
    actions = _issued_by_any(ctx, (r.id for r in held))
    flows = _control_flows(ctx, actions)
    reached = (f.recipient for f in flows if isinstance(f.recipient, str))
    return (*held, *actions, *flows, *_among(ctx.snap.entities, reached))


def _holder_entities(ctx: _Ctx, responsibility: Record | None) -> tuple[Record, ...]:
    """The entities that hold a responsibility."""
    held = {
        a.holder
        for a in ctx.snap.allocations
        if a.responsibility == _rid(responsibility)
    }
    return _among(ctx.snap.entities, held)


def _model_scope(ctx: _Ctx, variable: Record | None) -> tuple[Record, ...]:
    """Who models a variable: the responsibilities whose beliefs represent it
    and the entities that hold them, then the updates and flows of those
    beliefs."""
    beliefs = tuple(b for b in ctx.snap.beliefs if _rid(variable) in b.represents)
    holders = _among(ctx.snap.responsibilities, (b.holder for b in beliefs))
    updates = _updates_of(ctx, beliefs)
    flows = _among(ctx.snap.information_flows, (u.flow for u in updates))
    entities = _among(ctx.snap.entities, (ctx.holders.get(r.id) for r in holders))
    return (*holders, *entities, *updates, *flows)


def _coordination_scope(
    ctx: _Ctx, kind: str, subjects: tuple[Record, ...]
) -> tuple[Record, ...]:
    """The records beyond the ones that name the subjects that a kind of
    subject needs to be judged."""
    first = next(iter(subjects), None)
    if kind == "multi_process":
        return _controller_scope(ctx, first)
    if kind == "shared_responsibility":
        return _holder_entities(ctx, first)
    if kind == "shared_process_model":
        return _model_scope(ctx, first)
    return ()


def _coordination_variables(
    ctx: _Ctx, subjects: Iterable[Record]
) -> tuple[Variable, ...]:
    """The variables a subject is, or that its vulnerability is about."""
    named = {
        x
        for r in subjects
        for x in (r.about if isinstance(r, Vulnerability) else (r.id,))
    }
    return _among(structure_variables(ctx.snap), named)


def _coordination_related(
    ctx: _Ctx, kind: str, ids: list[str], action: ControlAction | None
) -> tuple[Record, ...]:
    """The records that name the subjects. For an action, a function and a
    vulnerability the judgement turns on the action: its control flows and the
    responsibility that issues it, which links the functions it serves. Every
    responsibility that serves the function names it too, and none of them tells
    more about the action."""
    if kind != "action_function_vulnerability" or action is None:
        return _referrers(ctx, ids)
    issuers = _among(ctx.snap.responsibilities, action.issuers)
    return _distinct((*issuers, *_referrers(ctx, (action.id,))))


def _coordination(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    ids = key.subject.split(KEY_JOINER)
    subjects = tuple(ctx.index[i] for i in ids if i in ctx.index)
    action = next((s for s in subjects if isinstance(s, ControlAction)), None)
    related = _coordination_related(ctx, key.scope, ids, action)
    scope = tuple(
        r for r in _coordination_scope(ctx, key.scope, subjects) if r.id not in ids
    )
    records = _distinct((*related, *scope))
    effects = _claims_on(ctx, _action_ids(ctx, action), {"effect"})
    return AssessCoordinationView(
        subjects=_items(ctx, subjects),
        records=_items(ctx, records),
        variables=_variable_lines(ctx, _coordination_variables(ctx, subjects)),
        effects=_claim_lines(ctx, effects),
        other_controllers=_when(
            ext,
            "other_controllers",
            lambda: _items(ctx, _other_controllers(ctx, ids, (*subjects, *records))),
        ),
        spans=_when(ext, "spans", lambda: _cited(ctx, (*subjects, *records, *effects))),
    )


def _held(ctx: _Ctx, table: str) -> tuple[Record, ...]:
    """The records of a table of the structure. The variables are those of the
    structure, as the questions that read them read them."""
    if table == "variables":
        return structure_variables(ctx.snap)
    return getattr(ctx.snap, table)


def _review_structure(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    records = tuple(r for table in _REVIEWED for r in _held(ctx, table))
    return ReviewControlStructureView(
        structure=_items(ctx, records),
        constraints=_items(ctx, ctx.snap.system_constraints),
        spans=_cited(ctx, records),
    )


# The questions that judge the regions of a context table, and those among them
# that can time the action against the receipt of information.
_JUDGING = frozenset(JUDGE_OF.values())
_EVENTFUL = frozenset({"judge_timing", "judge_duration"})


def _selection_lines(
    ctx: _Ctx, key: QuestionKey, head: str
) -> tuple[VariableLine, ...]:
    """The variables selected for the action. Once the action has a table, each
    shows the values of its column, and none when the table leaves it out: the
    reply names those columns and values. The question that chooses the variables
    shows the domains the sources state."""
    table = None if key.action == CONTEXT_ACTION else current_table(ctx.snap, head)
    if table is None:
        return _variable_lines(ctx, _variables_in(ctx, _selected(ctx, head)))
    columns = dict(table.columns)
    return tuple(
        _variable_line(ctx, v, columns.get(v.id, ()))
        for v in _variables_in(ctx, (*columns, *table.omitted))
    )


NO_COLUMNS_NOTE = (
    "The context table of this action has no columns. The selected variables "
    "that show no values are left out because no source states their domain. To "
    "judge the action in general, reply with kind answer and a region whose "
    "context is []. Otherwise reply with kind not_assessable and name the "
    "missing variables in missing_input."
)


def _table_note(ctx: _Ctx, key: QuestionKey, head: str) -> str:
    """The way out for a question whose table has no columns."""
    if key.action == CONTEXT_ACTION:
        return ""
    table = current_table(ctx.snap, head)
    return NO_COLUMNS_NOTE if table is not None and not table.columns else ""


def _variables_in(ctx: _Ctx, ids: Iterable[str]) -> tuple[Variable, ...]:
    """The variables among `ids`, in the order of `ids`."""
    return tuple(r for r in _ordered(ctx, ids) if isinstance(r, Variable))


def _controller_inputs(
    ctx: _Ctx, key: QuestionKey, action: ControlAction | None
) -> tuple[Record, ...] | None:
    """The information flows into the controller of the action, for a question
    whose event can be the receipt of information."""
    if key.action not in _EVENTFUL:
        return None
    return _flows_into(ctx, _controller_of(ctx, action))


def _judge_spans(
    ctx: _Ctx, key: QuestionKey, ext: frozenset[str], read: Iterable[object]
) -> tuple[SpanLine, ...] | None:
    """The sentences of the use case and those the records cite, for the question
    that chooses the context variables and for a request that asks."""
    if key.action != CONTEXT_ACTION and "spans" not in ext:
        return None
    return _cited(ctx, read, _use_case_ids(ctx))


def _judge(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    head = _part(key, 0)
    action = _typed(ctx, head, ControlAction)
    issuers = _issuers_of(ctx, action)
    candidates = _candidates(ctx, head)
    shown = ctx.snap.vulnerabilities
    if key.action not in _JUDGING:
        shown = linked_vulnerabilities(ctx.snap, action)
    tool = _bound_tool(ctx, action)
    constraints = _constraints_of(ctx, issuers)
    return JudgeControlActionsView(
        action=_opt(_action_line, ctx, action),
        responsibilities=_items(ctx, issuers),
        constraints=_items(ctx, constraints),
        tool=next(iter(_tool_lines(ctx, (tool or "",))), None),
        candidate_variables=_variable_lines(
            ctx, _among(ctx.snap.variables, candidates)
        ),
        selected_variables=_selection_lines(ctx, key, head),
        vulnerabilities=_items(ctx, shown),
        functions=_items(ctx, _among(ctx.snap.system_functions, _served(issuers))),
        function=_one(ctx, _at(ctx, key, 1)),
        flows=_opt(_items, ctx, _controller_inputs(ctx, key, action)),
        issuer_actions=_action_lines(ctx, _siblings(ctx, issuers, head)),
        other_controller_actions=_action_lines(ctx, rival_actions(ctx.snap, action)),
        loss_statements=_when(
            ext, "loss_statements", lambda: _items(ctx, _losses_of(ctx, shown))
        ),
        tool_schema=_when(
            ext, "tool_schema", lambda: _tool_schemas(ctx, (tool or "",))
        ),
        spans=_judge_spans(ctx, key, ext, (action, *issuers, *constraints)),
        table_note=_table_note(ctx, key, head),
    )


def _issuers_of(ctx: _Ctx, action: ControlAction | None) -> tuple[Responsibility, ...]:
    """The responsibilities that issue the action, in the order they came."""
    found = (_typed(ctx, i, Responsibility) for i in (action.issuers if action else ()))
    return tuple(r for r in found if r is not None)


def _constraints_of(
    ctx: _Ctx, responsibilities: Iterable[Responsibility]
) -> tuple[Record, ...]:
    wanted = {r.id for r in responsibilities}
    return tuple(
        c for c in ctx.snap.responsibility_constraints if c.responsibility in wanted
    )


def _served(responsibilities: Iterable[Responsibility]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(s for r in responsibilities for s in r.serves))


def _siblings(
    ctx: _Ctx, responsibilities: Iterable[Responsibility], skip: str
) -> tuple[ControlAction, ...]:
    """The other actions that any of the same responsibilities issues."""
    mine = {r.id for r in responsibilities}
    return tuple(
        a
        for a in ctx.snap.control_actions
        if mine.intersection(a.issuers) and a.id != skip
    )


def _losses_of(
    ctx: _Ctx, vulnerabilities: Iterable[Vulnerability]
) -> tuple[Record, ...]:
    return _among(ctx.snap.losses, (x for v in vulnerabilities for x in v.losses))


def _context_knowledge(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    uca = _typed(ctx, _part(key, 0), UCA)
    variable = _typed(ctx, _part(key, 1), Variable)
    action = _typed(ctx, getattr(uca, "action", None), ControlAction)
    beliefs = tuple(
        b
        for b in _beliefs_of_all(ctx, action.issuers if action else ())
        if _rid(variable) in b.represents
    )
    updates = _updates_of(ctx, beliefs)
    flows = _among(ctx.snap.information_flows, (u.flow for u in updates))
    items = _among(ctx.snap.information_items, (f.item for f in flows))
    subjects = (*(b.id for b in beliefs), *(f.id for f in flows))
    claims = _claims_on(ctx, (*subjects, *(u.id for u in updates)))
    return AssessContextKnowledgeView(
        uca=_one(ctx, uca),
        variable=_opt(_variable_line, ctx, variable),
        beliefs=_items(ctx, beliefs),
        updates=_items(ctx, updates),
        flows=_items(ctx, flows),
        items=_items(ctx, items),
        claims=_claim_lines(ctx, claims),
        spans=_when(ext, "spans", lambda: _cited(ctx, (*beliefs, *flows, *claims))),
    )


def _explain_uncited(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    vulnerability = _typed(ctx, _part(key, 0), Vulnerability)
    uncited = () if vulnerability is None else _uncited(ctx, vulnerability)
    about = _among(ctx.snap.variables, getattr(vulnerability, "about", ()))
    return ExplainUncitedVulnerabilitiesView(
        vulnerability=_one(ctx, vulnerability),
        variables=_variable_lines(ctx, about),
        ucas=_items(ctx, uncited),
        actions=_items(ctx, (a for a in ctx.snap.control_actions if a.confirmed)),
    )


def _uncited(ctx: _Ctx, vulnerability: Vulnerability) -> tuple[UCA, ...]:
    """The UCAs that do not cite the vulnerability and can reach it."""
    return tuple(
        u
        for u in related_ucas(ctx.snap, vulnerability)
        if vulnerability.id not in u.vulnerabilities
    )


_COMPONENT = "component="


class _Scoped(NamedTuple):
    """What only some questions about the decision of a controller read."""

    responsibilities: tuple[Item, ...] | None = None
    constraints: tuple[Item, ...] | None = None
    variables: tuple[VariableLine, ...] | None = None
    updates: tuple[Item, ...] | None = None
    other_actions: tuple[ActionLine, ...] | None = None


def _component(key: QuestionKey) -> str:
    """The component of the decision the question asks, else the empty text."""
    return (
        key.scope.removeprefix(_COMPONENT) if key.scope.startswith(_COMPONENT) else ""
    )


def _represented(beliefs: Iterable[Belief]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(v for b in beliefs for v in b.represents))


def _shared(
    ctx: _Ctx, action: ControlAction | None, rivals: Iterable[ControlAction]
) -> tuple[str, ...]:
    """The candidate variables of the action that an action of another
    controller shares."""
    return tuple(sorted(shared_candidates(ctx.snap, action, rivals), key=_order))


def _scoped(
    ctx: _Ctx, key: QuestionKey, action: ControlAction | None, beliefs: Iterable[Belief]
) -> _Scoped:
    """The responsibility and its constraints for component A. For the components
    C and D and the faults of an update, the variables the beliefs represent and
    the updates of the beliefs; for the faults, also the actions of the other
    controllers and the variables they share with the action."""
    if _component(key) == "A":
        held = _issuers_of(ctx, action)
        return _Scoped(_items(ctx, held), _items(ctx, _constraints_of(ctx, held)))
    fault = key.action == BELIEF_UPDATE_ACTION
    if not fault and _component(key) not in BELIEF_COMPONENTS:
        return _Scoped()
    rivals = rival_actions(ctx.snap, action) if fault else ()
    ids = (*_represented(beliefs), *_shared(ctx, action, rivals))
    return _Scoped(
        variables=_variable_lines(ctx, _variables_in(ctx, dict.fromkeys(ids))),
        updates=_items(ctx, _updates_of(ctx, beliefs)),
        other_actions=_action_lines(ctx, rivals) if fault else None,
    )


def _controller_causes(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    seed = _typed(ctx, _part(key, 0), ScenarioSeed)
    uca = _uca_of(ctx, seed)
    action = _typed(ctx, getattr(uca, "action", None), ControlAction)
    beliefs = _beliefs_of_all(ctx, action.issuers if action else ())
    inputs = _flows_into(ctx, _controller_of(ctx, action))
    rules = _claims_on(ctx, _action_ids(ctx, action), {"decision_rule"})
    scoped = _scoped(ctx, key, action, beliefs)
    return ExplainControllerCausesView(
        seed=_one(ctx, seed),
        uca=_one(ctx, uca),
        action=_one(ctx, action),
        responsibilities=scoped.responsibilities,
        constraints=scoped.constraints,
        belief=_one(ctx, _at(ctx, key, 1)),
        beliefs=_items(ctx, beliefs),
        variables=scoped.variables,
        updates=scoped.updates,
        other_controller_actions=scoped.other_actions,
        decision_rules=_claim_lines(ctx, rules),
        inputs=_items(ctx, inputs),
        spans=_when(
            ext, "spans", lambda: _cited(ctx, (action, *beliefs, *inputs, *rules))
        ),
    )


def _flow_ends(ctx: _Ctx, flows: Iterable[InformationFlow]) -> tuple[Record, ...]:
    """The entities at the ends of the flows: where each comes from and goes to."""
    ends = (e for f in flows for e in (f.source, f.sink) if isinstance(e, str))
    return tuple(r for r in _ordered(ctx, ends) if isinstance(r, Entity))


def _scheduled_item(ctx: _Ctx, key: QuestionKey) -> Item | None:
    """The responsibility or the controller that a question marked by an earlier
    step names: the holder of the sensors or the actuators it asks about."""
    if not key.scope.startswith(SCHEDULED):
        return None
    named = key.scope.removeprefix(SCHEDULED).split(":", 1)[0]
    return _one(ctx, ctx.index.get(named))


def _information_spans(
    ctx: _Ctx,
    key: QuestionKey,
    ext: frozenset[str],
    flows: Iterable[Record],
    claims: Iterable[Claim],
    access: Iterable[Claim],
) -> tuple[SpanLine, ...] | None:
    """The sentences the flows and their claims cite, on request. The question
    about an attack on the information also shows those the access claims cite."""
    attacked = key.action == ATTACKED_INFORMATION_ACTION
    if not attacked and "spans" not in ext:
        return None
    asked = (*flows, *claims) if "spans" in ext else ()
    return _cited(ctx, (*asked, *(access if attacked else ())))


def _information_causes(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    seed = _typed(ctx, _part(key, 0), ScenarioSeed)
    link = getattr(seed, "flows", ())
    flows = _among(ctx.snap.information_flows, _listed(link))
    updates = _updates_for(ctx, (f.id for f in flows))
    on = (*(f.id for f in flows), *(u.id for u in updates))
    claims = _claims_on(ctx, on, _NOT_ACCESS)
    access = _claims_on(ctx, (f.id for f in flows), {"access"})
    attacked = key.action == ATTACKED_INFORMATION_ACTION
    return ExplainInformationCausesView(
        seed=_one(ctx, seed),
        uca=_one(ctx, _uca_of(ctx, seed)),
        flows=_items(ctx, flows),
        ends=_items(ctx, _flow_ends(ctx, flows)),
        missing=_gap(link),
        scheduled=_scheduled_item(ctx, key),
        claims=_claim_lines(ctx, claims),
        actors=_items(ctx, ctx.snap.actors) if attacked else None,
        access_evidence=_claim_lines(ctx, access) if attacked else None,
        spans=_information_spans(ctx, key, ext, flows, claims, access),
    )


def _path_causes(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    uca = _uca_of(ctx, _at(ctx, key, 0))
    action = _typed(ctx, getattr(uca, "action", None), ControlAction)
    seeds = _inverted(ctx, uca)
    path = _ordered(ctx, (e for s in seeds for e in _listed(s.path)))
    effects = _claims_on(ctx, _action_ids(ctx, action), {"effect"})
    tool = _bound_tool(ctx, action) or ""
    return ExplainPathAndProcessCausesView(
        uca=_one(ctx, uca),
        seeds=_items(ctx, seeds),
        path=_items(ctx, path),
        process=_items(ctx, _recipients(ctx, action)),
        missing=_path_gap(key, seeds),
        scheduled=_scheduled_item(ctx, key),
        effects=_claim_lines(ctx, effects),
        spans=_when(ext, "spans", lambda: _cited(ctx, (*path, *effects))),
        tool_schema=_when(ext, "tool_schema", lambda: _tool_schemas(ctx, (tool,))),
    )


def _recipients(ctx: _Ctx, action: ControlAction | None) -> tuple[Record, ...]:
    """The entities the control flows of the action end in: what the action
    reaches, the controlled process."""
    flows = _control_flows(ctx, () if action is None else (action,))
    named = (r for f in flows if isinstance(r := getattr(f, "recipient", None), str))
    return _ordered(ctx, named)


def _path_gap(key: QuestionKey, seeds: Iterable[ScenarioSeed]) -> str | None:
    """What the path of the seed that the key names leaves open. A key that names
    no seed of `seeds` has none, and neither has a seed whose path is known: the
    other seeds of the UCA do not speak for it."""
    named = _part(key, 0)
    return next((_gap(s.path) for s in seeds if s.id == named), None)


def _inverted(ctx: _Ctx, uca: UCA | None) -> tuple[ScenarioSeed, ...]:
    """The seeds of a UCA that invert it: the classes 3 and 4."""
    return tuple(
        s
        for s in ctx.snap.seeds
        if s.derived_from_uca == _rid(uca) and s.scenario_class in (3, 4)
    )


def _assemble(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    uca = _uca_of(ctx, _at(ctx, key, 0))
    seeds = tuple(s for s in ctx.snap.seeds if s.derived_from_uca == _rid(uca))
    held = {s.id for s in seeds}
    factors = tuple(f for f in ctx.snap.causal_factors if f.seed in held)
    return AssembleScenariosView(
        uca=_one(ctx, uca),
        vulnerabilities=_items(
            ctx, _among(ctx.snap.vulnerabilities, getattr(uca, "vulnerabilities", ()))
        ),
        seeds=_items(ctx, seeds),
        factors=_items(ctx, factors),
        spans=_when(
            ext,
            "spans",
            lambda: _cited(ctx, (uca, *seeds, *factors), _use_case_ids(ctx)),
        ),
    )


def _scenarios_of(ctx: _Ctx, record: Record | None) -> tuple[LossScenario, ...]:
    """The loss scenarios a requirement covers or a UCA's seeds lead to."""
    if isinstance(record, Requirement):
        return _among(ctx.snap.loss_scenarios, record.loss_scenarios)
    mine = {
        s.id for s in ctx.snap.seeds if s.derived_from_uca == _rid(_uca_of(ctx, record))
    }
    return tuple(
        s
        for s in current_scenarios(ctx.snap)
        if s.status == "refined" and mine & set(s.seeds)
    )


def _scenario_line(scenario: LossScenario) -> ScenarioLine:
    return ScenarioLine(
        ref=scenario.id,
        seeds=scenario.seeds,
        vulnerabilities=scenario.vulnerabilities,
        requires=scenario.requires,
        alternatives=scenario.alternatives,
        mode=scenario.mode,
        assumptions=scenario.assumptions,
    )


def _ucas_of(
    ctx: _Ctx, record: Record | None, scenarios: Iterable[LossScenario]
) -> tuple[UCA, ...]:
    """The UCA a question names, else the UCAs of the seeds of the scenarios."""
    if isinstance(record, UCA):
        return (record,)
    seeds = {i for s in scenarios for i in s.seeds}
    return _among(
        current_ucas(ctx.snap),
        (s.derived_from_uca for s in ctx.snap.seeds if s.id in seeds),
    )


def _factor_ids(scenarios: Iterable[LossScenario]) -> tuple[str, ...]:
    return tuple(
        f
        for s in scenarios
        for f in (*s.requires, *(a for group in s.alternatives for a in group))
    )


def _requirement_line(ctx: _Ctx, requirement: Requirement) -> RequirementLine:
    return RequirementLine(
        ref=requirement.id,
        statement=requirement.statement,
        direction=requirement.direction,
        covers=requirement.covers,
        loss_scenarios=requirement.loss_scenarios,
    )


class _Cluster(NamedTuple):
    """What a requirement question reads: the scenarios, the UCAs and actions
    behind them and the flows into the entities that hold the actions."""

    scenarios: tuple[LossScenario, ...]
    ucas: tuple[UCA, ...]
    actions: tuple[ControlAction, ...]
    feedback: tuple[Record, ...]


class _Observed(NamedTuple):
    """The active claims on a cluster that a requirement depends on."""

    effects: tuple[Claim, ...]
    bindings: tuple[Claim, ...]
    freshness: tuple[Claim, ...]


def _cluster(ctx: _Ctx, record: Record | None) -> _Cluster:
    scenarios = _scenarios_of(ctx, record)
    ucas = _ucas_of(ctx, record, scenarios)
    actions = _among(ctx.snap.control_actions, (u.action for u in ucas))
    return _Cluster(scenarios, ucas, actions, _feedback(ctx, actions))


def _observed(ctx: _Ctx, cluster: _Cluster) -> _Observed:
    ids = (i for a in cluster.actions for i in _action_ids(ctx, a))
    updates = _updates_for(ctx, (f.id for f in cluster.feedback))
    return _Observed(
        effects=_claims_on(ctx, ids, {"effect"}),
        bindings=_claims_on(ctx, (a.id for a in cluster.actions), {"binding"}),
        freshness=_claims_on(ctx, (u.id for u in updates), {"freshness"}),
    )


def _bound_tools(ctx: _Ctx, actions: Iterable[ControlAction]) -> tuple[str, ...]:
    """The tools the actions use, without the actions that use none."""
    return tuple(t for t in (_bound_tool(ctx, a) for a in actions) if t)


def _constraints_for(ctx: _Ctx, ucas: Iterable[UCA]) -> tuple[Record, ...]:
    held = {u.id for u in ucas}
    return tuple(c for c in ctx.snap.controller_constraints if c.uca in held)


def _requirement_spans(
    ctx: _Ctx, key: QuestionKey, ext: frozenset[str], read: Iterable[object]
) -> tuple[SpanLine, ...] | None:
    """The sentences the requirement and the claims cite: always for the question
    that judges what evidence shows it, else on request."""
    if key.action != OBSERVABILITY_ACTION and "spans" not in ext:
        return None
    return _cited(ctx, read)


def _derive_requirements(ctx: _Ctx, key: QuestionKey, ext: frozenset[str]) -> BaseModel:
    requirement = _typed(ctx, _part(key, 0), Requirement)
    cluster = _cluster(ctx, _at(ctx, key, 0))
    seen = _observed(ctx, cluster)
    tools = _bound_tools(ctx, cluster.actions)
    factors = _among(ctx.snap.causal_factors, _factor_ids(cluster.scenarios))
    return DeriveRequirementsView(
        requirement=_opt(_requirement_line, ctx, requirement),
        ucas=_items(ctx, cluster.ucas),
        scenarios=tuple(_scenario_line(s) for s in cluster.scenarios),
        factors=_items(ctx, factors),
        constraints=_items(ctx, _constraints_for(ctx, cluster.ucas)),
        effects=_claim_lines(ctx, seen.effects),
        bindings=_claim_lines(ctx, seen.bindings),
        freshness=_claim_lines(ctx, seen.freshness),
        tool_outputs=_tool_outputs(ctx, tools),
        feedback=_items(ctx, cluster.feedback),
        spans=_requirement_spans(
            ctx, key, ext, (requirement, *seen.effects, *seen.bindings, *seen.freshness)
        ),
        tool_schema=_when(ext, "tool_schema", lambda: _tool_schemas(ctx, tools)),
    )


def _feedback(ctx: _Ctx, actions: Iterable[ControlAction]) -> tuple[Record, ...]:
    """The information flows into the entities that hold the actions."""
    holders = {_controller_of(ctx, a) for a in actions}
    return tuple(f for f in ctx.snap.information_flows if f.sink in holders)


_READERS: dict[str, Reader] = {
    "define_purpose": _define_purpose,
    "identify_vulnerabilities": _identify_vulnerabilities,
    "identify_variables": _identify_variables,
    "read_sources": _read_sources,
    "assign_responsibilities": _assign_responsibilities,
    "identify_beliefs_and_updates": _beliefs_and_updates,
    "profile_controllers": _profile_controllers,
    "assess_loop_conditions": _loop_conditions,
    "assess_coordination": _coordination,
    "review_control_structure": _review_structure,
    "judge_control_actions": _judge,
    "assess_context_knowledge": _context_knowledge,
    "explain_uncited_vulnerabilities": _explain_uncited,
    "explain_controller_causes": _controller_causes,
    "explain_information_causes": _information_causes,
    "explain_path_and_process_causes": _path_causes,
    "assemble_scenarios": _assemble,
    "derive_requirements": _derive_requirements,
}
