"""The control-structure actions that read the sources and name what the
controllers hold: source spans, candidate entities, tool seeds,
responsibilities, their constraints, control actions, the allocation of
variables, beliefs and the updates of those beliefs, then the path of each
control action, the profile of each controller and the assessment of each
belief update.

Each action is one `ActionSpec`, built as in the define_purpose module: its
data, an enumerator that yields the questions it asks and a consequence that
turns a reply into a delta. A consequence numbers the records it creates `n1`,
`n2`, ... and cites the answer or run that produced them under the reserved ref
`n0`; `apply` allocates the canonical ids and swaps them in. The two
deterministic actions keep the ids `TL-n` and `TA-n` that the tool catalog
gives its elements.

The path action narrows one reply field per question: `choices` lists the
values the binding may take, and the consequence refuses any other.
"""

import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from typing import Annotated, Literal, NamedTuple, Self, get_args

from pydantic import AfterValidator, Field, ValidationError, model_validator

from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.inputs.spans import segment
from asago_stpa.inputs.tools import seed_from_tool_schemas, tool_elements
from asago_stpa.logic.candidates import controller_of, controller_of_action
from asago_stpa.logic.judgements import with_handles
from asago_stpa.method.common import (
    RUN_REF,
    added,
    collection,
    constraints_sharing,
    deps,
    documents,
    entities_read,
    evidence,
    made_by,
    merged,
    next_handles,
    not_made_by_action,
    numbered,
    open_finding,
    provenance,
    read_ref,
    recited,
    relevant_variables,
    revision_of,
    stray_problem,
    structure_variables,
    template_path,
    words,
)
from asago_stpa.method.replies import AnswerSchema, Handle, HandleOr
from asago_stpa.method.spec import ActionSpec, Citation, Subject
from asago_stpa.model.base import (
    BeliefId,
    ConstraintId,
    Cube,
    Duration,
    ElementRef,
    EntityId,
    EvidenceRef,
    Frozen,
    FunctionId,
    InfoFlowId,
    Placeholder,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SpanId,
    ToolId,
    VarId,
    cube,
)
from asago_stpa.model.claims import (
    AuthorityValue,
    BindingValue,
    Claim,
    ClaimScope,
    ConfidentialityValue,
    ControlledByValue,
    DecisionRuleValue,
    EffectValue,
    EventRef,
    Examined,
    FreshnessValue,
    ImplementationValue,
    NotAssessableValue,
    UnknownValue,
)
from asago_stpa.model.findings import Finding
from asago_stpa.model.inputs import ToolCatalog, ToolElement
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import (
    Belief,
    BeliefCategory,
    BeliefCondition,
    BeliefUpdate,
    ControlAction,
    ControlFlow,
    DecisionCondition,
    Entity,
    InformationFlow,
    InformationItem,
    InputCondition,
    Responsibility,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
    Variable,
)

SOURCE = "STPA Handbook"
THESIS = "Thomas thesis"
FLEMING = "Fleming thesis"
POH = "Poh thesis"
STEP = "model_control_structure"
READ_FAMILY = "read_sources"
FAMILY = "assign_responsibilities"
ACTIONS_ACTION = "identify_control_actions"
BELIEF_UPDATES_ACTION = "identify_belief_updates"
BELIEF_FAMILY = "identify_beliefs_and_updates"

# A belief question names its category in its scope: `category=<name>`.
CATEGORY_PREFIX = "category="
BELIEF_CATEGORIES: tuple[str, ...] = get_args(BeliefCategory)
# The categories the belief action only marks, each with the action that asks it
# later.
SCHEDULED_BELIEFS: tuple[tuple[str, str], ...] = (
    ("actuators", "explain_control_path"),
    ("sensors", "check_information_causes"),
)

# The handles of the records one belief update creates, and the reason a claim
# gives when the reply cites no sentence.
ITEM, FLOW, UPDATE = "n1", "n2", "n3"
UNCITED = "The reply cites no sentence."
UNASSESSED_INPUT = "the inputs name no information that reaches the belief"

# The answers a path gives for its binding besides a tool of the inventory.
NONE_BOUND = "none_bound"
UNKNOWN = "unknown"
NOT_ASSESSABLE = "not_assessable"
UNBOUND_NOTE = "the inputs do not say which tool carries the action out"
NO_INVENTORY = "a tool catalog to bind the action against"
UNSETTLED = "The reply does not settle which tool carries the action out."
UNLISTED = "The analysis holds no tool catalog, so the binding cannot be assessed."
TOOL_ONLY = "The catalog lists the tool; the reply cites no sentence that binds it."

# The profile of a controller is a table of fifteen rows, each asked on its own
# and named `row=<n>` in its scope. Row six holds the control algorithm and row
# twelve the alternative controllers; the other rows only link elements the
# analysis holds. Two rows are marked for a later action, each with the role
# that frees it: a sentence that gives its controller that role asks the row now.
CLASSIFY = "classify_source_spans"
ALLOCATE = "allocate_variables"
ROW_PREFIX = "row="
PROFILE_ROWS = 15
DECISION_ROW = 6
ALTERNATIVES_ROW = 12
MARKED_ROWS: dict[int, tuple[str, str]] = {
    2: ("actuator", "explain_control_path"),
    4: ("sensor", "check_information_causes"),
}

EntityKind = Literal[
    "human",
    "llm_agent",
    "software",
    "external_service",
    "data_store",
    "organization",
]

_HANDLE = re.compile(r"n[1-9][0-9]*")


# Answers.


def _require_distinct(handles: Iterable[str], what: str) -> None:
    """Raise, naming the handle, when two of `handles` are the same."""
    declared = list(handles)
    for handle, count in Counter(declared).items():
        if count > 1:
            raise ValueError(f"{what} {handle} is declared twice")


class SpanTag(Frozen):
    """What one sentence says about an entity: its role in the control
    structure, the behaviour the sentence describes and why it supports the
    role."""

    entity: Handle
    role: Literal["controller", "actuator", "controlled_process", "sensor"]
    behaviour: str
    justification: str


class CandidateEntity(Frozen):
    handle: Handle
    name: str
    kind: EntityKind


class ClassifySourceSpansAnswer(Frozen):
    """The entities one sentence names, each declared under a handle, and a tag
    for each role the sentence gives one of them."""

    kind: Literal["answer"]
    tags: tuple[SpanTag, ...]
    entities: tuple[CandidateEntity, ...]

    @model_validator(mode="after")
    def _tags_name_declared_entities(self) -> Self:
        declared = [entity.handle for entity in self.entities]
        _require_distinct(declared, "an entity handle")
        problem = stray_problem(
            (tag.entity for tag in self.tags), declared, "a tag", "the reply"
        )
        if problem:
            raise ValueError(problem)
        return self


class Holder(Frozen):
    """One holder of a responsibility: a held entity or one the reply declares."""

    entity: HandleOr[EntityId]
    share: Literal["sole", "shared", "backup"]


class ResponsibilityItem(Frozen):
    handle: Handle
    statement: str
    traces_to: tuple[ConstraintId, ...]
    serves: tuple[FunctionId, ...]
    holders: tuple[Holder, ...]


class NewEntity(Frozen):
    handle: Handle
    name: str
    kind: EntityKind
    in_boundary: bool


class AssignResponsibilitiesAnswer(Frozen):
    """The responsibilities that enforce one system constraint, who holds each,
    and the entities the reply adds to hold them.

    A handle is distinct within its list. A responsibility and an entity may
    share one: only holders name handles, and they name entities.
    """

    kind: Literal["answer"]
    responsibilities: tuple[ResponsibilityItem, ...]
    entities: tuple[NewEntity, ...]

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        _require_distinct(
            (item.handle for item in self.responsibilities), "a responsibility handle"
        )
        _require_distinct(
            (entity.handle for entity in self.entities), "an entity handle"
        )
        named = (
            holder.entity
            for item in self.responsibilities
            for holder in item.holders
            if _HANDLE.fullmatch(holder.entity)
        )
        problem = stray_problem(
            named, (entity.handle for entity in self.entities), "a holder", "the reply"
        )
        if problem:
            raise ValueError(problem)
        return self


class ConstraintItem(Frozen):
    statement: str
    spans: tuple[SpanId, ...]


class IdentifyResponsibilityConstraintsAnswer(Frozen):
    kind: Literal["answer"]
    constraints: tuple[ConstraintItem, ...]


class ActionItem(Frozen):
    """One control action of the responsibility.

    `confirms` names the tool whose seeded candidate this action is; the
    candidate is confirmed instead of a second action being created.
    """

    handle: Handle
    label: str
    temporality: Literal["discrete", "continuous"]
    is_stop_command: bool
    confirms: ToolId | None = None
    spans: tuple[SpanId, ...]


class IdentifyControlActionsAnswer(Frozen):
    kind: Literal["answer"]
    actions: tuple[ActionItem, ...]

    @model_validator(mode="after")
    def _handles_are_distinct(self) -> Self:
        _require_distinct((item.handle for item in self.actions), "an action handle")
        return self


class AllocateVariablesAnswer(Frozen):
    """The entity that holds the variable, or `system` when none does."""

    kind: Literal["answer"]
    subject: EntityId | Literal["system"]


class BeliefItem(Frozen):
    """One belief of the holder: the variables it represents and the values the
    holder may believe them to take."""

    handle: Handle
    represents: tuple[VarId, ...] = Field(min_length=1)
    values: tuple[str, ...] = Field(min_length=1)


class IdentifyBeliefsAnswer(Frozen):
    """The beliefs the holder of one responsibility needs in one category."""

    kind: Literal["answer"]
    beliefs: tuple[BeliefItem, ...]

    @model_validator(mode="after")
    def _handles_are_distinct(self) -> Self:
        _require_distinct((item.handle for item in self.beliefs), "a belief handle")
        return self


class IdentifyBeliefUpdatesAnswer(Frozen):
    """What updates one belief: a flow the sentences show, a flow they show falls
    short, a flow they state is absent, or nothing the inputs let anyone assess.

    A reply that names a flow gives its item and sink and cites the sentences. It
    leaves `source` empty when they do not say where the information comes from.
    A `not_assessable` reply may name what it looked at in the same fields; the
    analysis records them and makes no flow or update from them.
    """

    kind: Literal["answer"]
    status: Literal[
        "evidenced",
        "inferred",
        "stated_absent",
        "demonstrated_inadequate",
        "not_assessable",
    ]
    source: ElementRef | None = None
    item: str | None = None
    sink: ElementRef | None = None
    spans: tuple[SpanId, ...] = ()
    flows: tuple[InfoFlowId, ...] = ()

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        if self.status == "not_assessable":
            problem = None
        elif self.status == "inferred":
            problem = _inferred_problem(self)
        else:
            problem = _flow_problem(self)
        if problem:
            raise ValueError(problem)
        return self


# The correction of a reply that names a flow and cites no sentence. The engine
# adds the sentences on offer where it finds this text.
CITE_SPANS = "write their aliases in spans"
NOT_ASSESSABLE_REPLY = '{"kind": "answer", "status": "not_assessable"}'
NO_FLOW = (
    "If no sentence shows it, give kind answer with status not_assessable; the "
    f"simplest reply is {NOT_ASSESSABLE_REPLY}, and a not_assessable reply may name "
    "what you looked at."
)


_INFER = (
    "give kind answer with status inferred and write in flows the aliases of the "
    "flows the view lists that carry the variable to the holder of the belief, "
    "leaving source, item, sink and spans out."
)


def _inferred_problem(answer: IdentifyBeliefUpdatesAnswer) -> str | None:
    """An inferred reply names the flows the analysis holds and nothing else."""
    if answer.source or answer.item or answer.sink or answer.spans:
        return (
            "a reply with status inferred names no source, item, sink or sentence. "
            "Name the flows in flows; if a sentence shows the flow, give status "
            "evidenced and cite it in spans instead."
        )
    if not answer.flows:
        return f"a reply with status inferred must name the flows in flows. {NO_FLOW}"
    return None


def _flow_problem(answer: IdentifyBeliefUpdatesAnswer) -> str | None:
    """What a reply that names a flow leaves out, or None."""
    lead = f"a reply with status {answer.status} must"
    if not (answer.item or "").strip():
        return f"{lead} name the information item in item. {NO_FLOW}"
    if answer.sink is None:
        return f"{lead} name the entity that receives it in sink. {NO_FLOW}"
    if not answer.spans:
        return f"{lead} cite the sentences that say so: {CITE_SPANS}. {NO_FLOW}"
    return None


def _filled(text: str) -> str:
    """Raise when `text` is blank."""
    if not text.strip():
        raise ValueError("a text is blank")
    return text


Text = Annotated[str, Field(min_length=1), AfterValidator(_filled)]


class EffectItem(Frozen):
    """One variable an action changes, and what becomes of it."""

    variable: VarId
    result: Text


class CarriedItem(Frozen):
    """One item of information an action carries to its recipient."""

    item: Text
    describes: tuple[VarId, ...] = Field(min_length=1)


class TraceControlPathsAnswer(Frozen):
    """The path of one control action: who receives it, who relays it, what it
    changes and how fast, what it carries and which tool carries it out.

    `recipient` and `path` stay empty when the sentences do not say; an empty
    `path` means the action reaches the recipient directly. A delay or a
    withdrawal belongs to the effects named. `binding` is a tool of the
    inventory, `none_bound`, `unknown` or `not_assessable`; the question lists
    the values it may take.
    """

    kind: Literal["answer"]
    recipient: ElementRef | None = None
    path: tuple[EntityId, ...] | None = None
    effects: tuple[EffectItem, ...] = ()
    dispatch_delay: Duration | None = None
    delay: Duration | None = None
    withdrawable: bool | None = None
    binding: str
    carried: tuple[CarriedItem, ...] = ()
    spans: tuple[SpanId, ...] = ()

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        _require_distinct((effect.variable for effect in self.effects), "an effect")
        problem = _trace_problem(self)
        if problem:
            raise ValueError(problem)
        return self


def _timing_written(answer: TraceControlPathsAnswer) -> tuple[str, ...]:
    """The timing fields the reply fills, each as `name value`."""
    given = {
        "dispatch_delay": answer.dispatch_delay,
        "delay": answer.delay,
        "withdrawable": answer.withdrawable,
    }
    return tuple(
        f"{name} {_timing_value(value)}"
        for name, value in given.items()
        if value is not None
    )


def _timing_value(value: Duration | bool) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return f"{value.amount} {value.unit}"


def _trace_problem(answer: TraceControlPathsAnswer) -> str | None:
    """What a trace states without the part it depends on, or None."""
    written = _timing_written(answer)
    if written and not answer.effects:
        names = ", ".join(w.split(" ")[0] for w in written)
        return (
            "a delay or a withdrawal belongs to an effect, and effects is empty: "
            f"you wrote {', '.join(written)}. If the action changes a variable, "
            f"name it in effects (variable and result) and keep {names} there; "
            f"if it changes none, write {names} as null"
        )
    if answer.carried and answer.recipient is None:
        return "carried information needs the recipient that receives it"
    return None


class BeliefTest(Frozen):
    """A condition on one belief: it holds one of these values."""

    belief: BeliefId
    values: tuple[str, ...] = Field(min_length=1)


class InputTest(Frozen):
    """A condition on one information flow: the input arrived, did not, or
    carried a labelled content."""

    flow: InfoFlowId
    state: Literal["received", "not_received", "contains"]
    label: str | None = None

    @model_validator(mode="after")
    def _label_fits_the_state(self) -> Self:
        if self.state == "contains" and not (self.label or "").strip():
            raise ValueError("a contains condition names the label")
        if self.state != "contains" and self.label is not None:
            raise ValueError("only a contains condition names a label")
        return self


class RuleConditions(Frozen):
    beliefs: tuple[BeliefTest, ...] = ()
    inputs: tuple[InputTest, ...] = ()


class DecisionRule(Frozen):
    """When the controller issues an action, withholds it or asks."""

    conditions: RuleConditions
    outcome: Literal["issue", "withhold", "ask"]


class ProfileControllersAnswer(Frozen):
    """What one row of a controller's profile holds: the elements it names, or
    nothing.

    On the row of the control algorithm the elements are control flows and the
    reply may give the rule that governs them.
    """

    kind: Literal["answer"]
    refs: tuple[ElementRef, ...]
    none: bool
    decision_rule: DecisionRule | None = None

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        if self.none and (self.refs or self.decision_rule is not None):
            raise ValueError("a reply that finds nothing names no element and no rule")
        if self.decision_rule is not None and not self.refs:
            raise ValueError("a decision rule names the control flows it governs")
        return self


class ConditionEntry(Frozen):
    """A variable and the values that make a condition hold."""

    variable: VarId
    values: tuple[str, ...] = Field(min_length=1)


def _one_per_variable(
    entries: tuple[ConditionEntry, ...],
) -> tuple[ConditionEntry, ...]:
    _require_distinct((entry.variable for entry in entries), "a condition variable")
    return entries


Conditions = Annotated[tuple[ConditionEntry, ...], AfterValidator(_one_per_variable)]


class AuthorityReading(Frozen):
    """The facts one belief update may establish, whether it is authoritative
    for them and under which conditions."""

    facts: tuple[VarId, ...] = Field(min_length=1)
    level: Literal["authoritative", "non_authoritative", "conditional"]
    observation: Literal["measures", "claims"]
    conditions: Conditions = ()
    spans: tuple[SpanId, ...] = ()


class InvalidatingEvent(Frozen):
    kind: Literal["action", "state_change", "information_received"]
    ref: ElementRef
    condition: Conditions = ()


class FreshnessReading(Frozen):
    """How old the information of one belief update may be.

    A duration left empty is one the sentences do not give. `invalidating_events`
    left empty says the sentences do not name the events; an empty list says
    none exists.
    """

    max_observation_age: Duration | None
    update_guarantee: Literal["on_change", "polled", "periodic_copy", "none", "unknown"]
    update_interval: Duration | None
    invalidating_events: tuple[InvalidatingEvent, ...] | None
    validity_point: Literal["decision", "issue", "effect"]
    allowable_age: Duration | None
    event_window: Literal["possible", "excluded", "unknown"] = "unknown"
    revalidation: Literal["recheck", "withdraw", "none", "unknown"] = "unknown"
    spans: tuple[SpanId, ...] = ()


class AssessBeliefUpdatesAnswer(Frozen):
    """The authority and the freshness readings of one belief update; either
    part may be empty when the sentences give nothing."""

    kind: Literal["answer"]
    authority: AuthorityReading | None
    freshness_readings: tuple[FreshnessReading, ...]


# Enumerators.


def source_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per source document; it reads that document only."""
    return tuple(
        Subject(
            key=document.id,
            subjects=(document.id,),
            deps=QuestionDeps(sources=((document.id, document.digest),)),
        )
        for document in documents(snap)
    )


def span_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per span; the question reads the span and the latest scope."""
    return tuple(
        Subject(
            key=span.id,
            subjects=(span.id,),
            deps=deps(snap, (span, *snap.scopes[-1:])),
        )
        for span in snap.spans
    )


def _grouped(elements: tuple[ToolElement, ...]) -> tuple[tuple[ToolElement, ...], ...]:
    """The elements of one tool each: the tool, then its arguments."""
    groups: list[list[ToolElement]] = []
    for element in elements:
        if element.kind == "tool":
            groups.append([])
        groups[-1].append(element)
    return tuple(tuple(group) for group in groups)


def tool_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per catalog tool, keyed by its tool id; it reads that tool
    only. No catalog, or an empty one, gives none."""
    catalog = snap.input.tools
    if catalog is None:
        return ()
    groups = _grouped(tool_elements(catalog))
    return tuple(
        Subject(
            key=group[0].id,
            subjects=(group[0].id,),
            deps=deps(snap, (), (collection("tool", (spec,)),)),
        )
        for group, spec in zip(groups, catalog.tools, strict=True)
    )


def _asked(snap: Snapshot, records: Iterable[Record], *reads) -> tuple[Subject, ...]:
    """One subject per record, keyed by its id; each also reads `reads`."""
    return tuple(
        Subject(key=r.id, subjects=(r.id,), deps=deps(snap, (r,), tuple(reads)))
        for r in records
    )


def assignment_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per system constraint. It reads the constraint and the ones that
    address a vulnerability it addresses, the functions, the tool elements and the
    entities that the sources name, so a new one of those reopens it.

    It does not read the entities that a reply declares: those come from this
    action, and a question that read what its siblings make would reopen each time
    one of them declared an entity. The view lists them, and a reply that declares
    one again by its words names the entity held (`_redirects`)."""
    functions = collection("system_functions", snap.system_functions)
    elements = collection("tool_elements", snap.tool_elements)
    entities = entities_read(snap)
    return tuple(
        Subject(
            key=c.id,
            subjects=(c.id,),
            deps=deps(
                snap,
                constraints_sharing(snap, c),
                (functions, entities, elements),
            ),
        )
        for c in snap.system_constraints
    )


def _traced(snap: Snapshot, responsibility: Responsibility) -> tuple[Record, ...]:
    """The system constraints the responsibility traces to, which the view of
    its constraints shows."""
    wanted = set(responsibility.traces_to)
    return tuple(c for c in snap.system_constraints if c.id in wanted)


def responsibility_constraint_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per responsibility. It reads the responsibility and the
    system constraints it traces to, and nothing its siblings make."""
    return tuple(
        Subject(
            key=r.id,
            subjects=(r.id,),
            deps=deps(snap, (r, *_traced(snap, r))),
        )
        for r in snap.responsibilities
    )


def _holder_read(snap: Snapshot, responsibility: Responsibility) -> tuple[Record, ...]:
    """The entity that holds the responsibility, which the view of its actions
    shows."""
    held = {a.holder for a in snap.allocations if a.responsibility == responsibility.id}
    return tuple(e for e in snap.entities if e.id in held)


def action_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per responsibility. It reads the responsibility, its holder,
    its allocations and the tool elements the seeds come from, and nothing its
    siblings make: an action that another responsibility issues or confirms
    reopens no question. The view also shows the actions the responsibility
    issues, but the question does not read them. They are its own earlier
    output, and a question that read its own output would reopen each time it
    answered."""
    return tuple(
        Subject(
            key=r.id,
            subjects=(r.id,),
            deps=deps(
                snap,
                (r, *_holder_read(snap, r)),
                (
                    collection(
                        "allocations",
                        (a for a in snap.allocations if a.responsibility == r.id),
                    ),
                    collection("tool_elements", snap.tool_elements),
                ),
            ),
        )
        for r in snap.responsibilities
    )


def _allocated(snap: Snapshot) -> dict[str, str]:
    """The entity that the latest answer to the allocation question of each
    variable named. A reply that names no entity, such as unknown, counts for
    nothing."""
    made: dict[str, str] = {}
    for answer in snap.answers:
        if answer.question.action != ALLOCATE:
            continue
        try:
            content = AllocateVariablesAnswer.model_validate_json(answer.payload_json)
        except ValidationError:
            continue
        made[answer.question.subject] = content.subject
    return made


def allocation_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per variable that stands at system level, and per variable
    that stands where its own answer put it: the answer moves the variable off
    system level, and the question must go on enumerating it, or it settles
    stale. A variable that another edit moved since is no subject.

    The question reads the entities, so a new one reopens it, and its variable by
    revision. Its own answer moves the variable on without reopening it. The
    decomposition of the variable moves it on and reopens the question once: the
    answer to this question cites the revision it made. A question that only
    cites the variable again leaves the revision as it is.
    """
    made = _allocated(snap)
    entities = collection("entities", snap.entities)
    return tuple(
        Subject(
            key=variable.id,
            subjects=(variable.id,),
            deps=deps(snap, (variable,), (entities,)),
        )
        for variable in snap.variables
        if variable.subject in ("system", made.get(variable.id))
    )


def _held_actions(snap: Snapshot, responsibility: Responsibility) -> tuple[str, str]:
    """The control actions the responsibility issues, as one collection read."""
    issued = (a for a in snap.control_actions if responsibility.id in a.issuers)
    return collection("control_actions", issued)


def _belief_questions(
    snap: Snapshot, responsibility: Responsibility
) -> tuple[Subject, ...]:
    """One subject per belief category for the responsibility. Every category
    reads what the responsibility reads."""
    variables = collection("variables", relevant_variables(snap, responsibility))
    reads = deps(
        snap, (responsibility,), (_held_actions(snap, responsibility), variables)
    )
    destinations = dict(SCHEDULED_BELIEFS)
    return tuple(
        Subject(
            key=responsibility.id,
            scope=f"{CATEGORY_PREFIX}{category}",
            subjects=(responsibility.id,),
            deps=reads,
            scheduled_into=destinations.get(category),
        )
        for category in BELIEF_CATEGORIES
    )


def belief_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per responsibility and belief category, responsibility by
    responsibility. The actuator and sensor categories name the action that asks
    them later. A question reads the responsibility, the actions it issues and
    the variables that its constraints depend on (`relevant_variables`), so a new
    action or one of those variables reopens it, and a variable that another
    vulnerability or a later step adds does not."""
    return tuple(
        subject
        for responsibility in snap.responsibilities
        for subject in _belief_questions(snap, responsibility)
    )


def candidate_items(snap: Snapshot, belief: Belief) -> tuple[InformationItem, ...]:
    """The information items held that describe a variable the belief
    represents."""
    return tuple(
        item
        for item in snap.information_items
        if not set(item.describes).isdisjoint(belief.represents)
    )


def candidate_flows(snap: Snapshot, belief: Belief) -> tuple[InformationFlow, ...]:
    """The flows that carry information about a variable the belief represents
    and that no answer to a belief update question made. The flows of the other
    updates are no part of the question: each answer made one that the next
    belief on a shared variable would read, and every belief reopened the others
    without end."""
    carried = {item.id for item in candidate_items(snap, belief)}
    return not_made_by_action(
        snap,
        BELIEF_UPDATES_ACTION,
        (flow for flow in snap.information_flows if flow.item in carried),
    )


def _carried(
    snap: Snapshot, flows: Iterable[InformationFlow]
) -> tuple[InformationItem, ...]:
    """The information items that the flows carry, which a view shows by their
    words."""
    named = {flow.item for flow in flows}
    return tuple(item for item in snap.information_items if item.id in named)


def belief_update_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per belief. It reads the candidate flows and the items they
    carry, and the entities the sources name, which the reply may name as source
    or sink, so a new flow about the variables the belief represents, or a renamed
    entity, reopens it. An entity that a reply declares reopens nothing.
    An item no flow carries is no part of the view, and the answer to the question
    of another belief makes its item before it makes its flow, so it reads none.
    The items are a collection, not records: a question asked again that states
    its flow again cites its item again, which would move the revision of an item
    that another belief reads and reopen that belief, without end."""
    entities = entities_read(snap)
    return tuple(
        Subject(
            key=belief.id,
            subjects=(belief.id,),
            deps=deps(
                snap,
                (belief,),
                (
                    collection("information_flows", flows),
                    collection("information_items", _carried(snap, flows)),
                    collection(
                        "allocations",
                        (
                            a
                            for a in snap.allocations
                            if a.responsibility == belief.holder
                        ),
                    ),
                    entities,
                ),
            ),
        )
        for belief in snap.beliefs
        for flows in (candidate_flows(snap, belief),)
    )


def _inventory(snap: Snapshot) -> tuple[ToolCatalog, ...]:
    """The tool catalog of the inputs as a collection: none when the analysis
    has no catalog, so that adding one reopens every path."""
    catalog = snap.input.tools
    return () if catalog is None else (catalog,)


def path_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per confirmed control action; a seeded candidate waits for
    its confirmation. It reads the entities, the variables and the tool
    inventory, so a new one reopens every path.

    It reads the action and the entities without their names or labels, as
    collections. The review of the structure renames actions and entities and the
    paths come before it: a renamed record is what it was, so its traced path
    stays. Any other change of either reopens the path."""
    shared = (
        _unnamed(snap.entities),
        collection("variables", structure_variables(snap)),
        collection("tool_catalog", _inventory(snap)),
    )
    return tuple(
        Subject(
            key=action.id,
            subjects=(action.id,),
            deps=deps(snap, (), (_unlabelled(action), *shared)),
        )
        for action in snap.control_actions
        if action.confirmed
    )


def _unnamed(entities: Iterable[Entity]) -> tuple[str, str]:
    """The entities as a collection that leaves their names out."""
    return collection(
        "entities", tuple(e.model_copy(update={"name": ""}) for e in entities)
    )


def _unlabelled(action: ControlAction) -> tuple[str, str]:
    """The action as a collection that leaves its label out."""
    return collection(
        f"control_action:{action.id}", (action.model_copy(update={"label": ""}),)
    )


def _bindings_allowed(catalog: ToolCatalog | None) -> tuple[str, ...]:
    """The values the binding of an action may take. A complete catalog can show
    that no tool carries the action out; a partial one cannot; no catalog leaves
    the binding beyond assessment."""
    if catalog is None:
        return (NOT_ASSESSABLE,)
    tools = tuple(
        element.id for element in tool_elements(catalog) if element.kind == "tool"
    )
    if catalog.completeness == "partial":
        return (*tools, UNKNOWN)
    return (*tools, NONE_BOUND, UNKNOWN)


def binding_choices(
    snap: Snapshot, subject: Subject
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Narrow the `binding` field of one path question to the inventory."""
    return (("binding", _bindings_allowed(snap.input.tools)),)


def _among[T](
    items: Iterable[T], key: Callable[[T], object], wanted: Collection[object]
) -> tuple[T, ...]:
    """The items whose `key` is one of `wanted`."""
    return tuple(item for item in items if key(item) in wanted)


class _Held(NamedTuple):
    """What one controller holds: its allocations, the responsibilities they
    name, and the actions, flows, beliefs and updates of those responsibilities."""

    allocations: tuple[ResponsibilityAllocation, ...]
    responsibilities: tuple[Responsibility, ...]
    actions: tuple[ControlAction, ...]
    flows: tuple[ControlFlow, ...]
    received: tuple[ControlFlow, ...]
    beliefs: tuple[Belief, ...]
    updates: tuple[BeliefUpdate, ...]
    information: tuple[InformationFlow, ...]
    variables: tuple[Variable, ...]


def _information_of(
    snap: Snapshot, entity: str, updates: Iterable[BeliefUpdate]
) -> tuple[InformationFlow, ...]:
    """The information flows that update a belief of the controller or that leave
    or reach it."""
    feeding = {update.flow for update in updates}
    return tuple(
        f
        for f in snap.information_flows
        if f.id in feeding or entity in (f.source, f.sink)
    )


def _represented_by(snap: Snapshot, beliefs: Iterable[Belief]) -> tuple[Variable, ...]:
    """The variables the beliefs represent."""
    named = {item for belief in beliefs for item in belief.represents}
    return _among(structure_variables(snap), lambda v: v.id, named)


def _held(snap: Snapshot, entity: str) -> _Held:
    allocations = _among(snap.allocations, lambda a: a.holder, {entity})
    owned = {allocation.responsibility for allocation in allocations}
    actions = tuple(a for a in snap.control_actions if owned.intersection(a.issuers))
    beliefs = _among(snap.beliefs, lambda b: b.holder, owned)
    updates = _among(
        snap.belief_updates, lambda u: u.belief, {belief.id for belief in beliefs}
    )
    return _Held(
        allocations=allocations,
        responsibilities=_among(snap.responsibilities, lambda r: r.id, owned),
        actions=actions,
        flows=_among(
            snap.control_flows, lambda f: f.action, {action.id for action in actions}
        ),
        received=_among(snap.control_flows, lambda f: f.recipient, {entity}),
        beliefs=beliefs,
        updates=updates,
        information=_information_of(snap, entity, updates),
        variables=_represented_by(snap, beliefs),
    )


def _controllers(snap: Snapshot) -> tuple[Entity, ...]:
    """The confirmed entities that hold a responsibility, each once, in the
    order the snapshot lists them."""
    holders = {allocation.holder for allocation in snap.allocations}
    return _among(
        (entity for entity in snap.entities if entity.confirmed),
        lambda e: e.id,
        holders,
    )


def _classifications(snap: Snapshot) -> dict[str, Answer]:
    """The latest accepted classification of each sentence, by span id."""
    return {
        answer.question.subject: answer
        for answer in snap.answers
        if answer.question.action == CLASSIFY
    }


def _cited_classifications(
    controller: Entity, classified: dict[str, Answer]
) -> tuple[Answer, ...]:
    """The classifications of the sentences the controller cites."""
    spans = sorted({cite.ref for cite in controller.evidence if cite.kind == "span"})
    return tuple(classified[span] for span in spans if span in classified)


def _tag_roles(answer: Answer) -> frozenset[str]:
    """The roles an accepted classification tags. A payload that is no
    classification tags none."""
    try:
        content = ClassifySourceSpansAnswer.model_validate_json(answer.payload_json)
    except ValidationError:
        return frozenset()
    return frozenset(tag.role for tag in content.tags)


def _marked_for(row: int, named: frozenset[str]) -> str | None:
    """The action that asks the row later, or None when the row is asked now:
    it is no marked row, or a sentence gives the controller the role that frees
    it."""
    marked = MARKED_ROWS.get(row)
    if marked is None or marked[0] in named:
        return None
    return marked[1]


def flow_ends(
    snap: Snapshot, flows: Iterable[ControlFlow | InformationFlow], besides: str
) -> tuple[Entity, ...]:
    """The entities, but the one named `besides`, that the flows name as recipient,
    route, source or sink, in the order the snapshot lists them."""
    named: set[str] = set()
    for flow in flows:
        if isinstance(flow, ControlFlow):
            via = flow.via if isinstance(flow.via, tuple) else ()
            ends = (flow.recipient, *via)
        else:
            ends = (flow.source, flow.sink)
        named.update(end for end in ends if isinstance(end, str))
    return _among(snap.entities, lambda e: e.id, named - {besides})


def _profile_reads(
    snap: Snapshot, held: _Held, entity: str
) -> tuple[tuple[str, str], ...]:
    """The collections a profile question reads, limited to what the controller
    holds or receives. It reads the entities its flows name, which a row may name,
    and the variables its beliefs represent as records (`_profile_records`)."""
    return (
        collection("control_actions", held.actions),
        collection("control_flows", (*held.flows, *held.received)),
        collection("beliefs", held.beliefs),
        collection("belief_updates", held.updates),
        collection("information_flows", held.information),
    )


def _profile_records(snap: Snapshot, held: _Held, entity: str) -> tuple[Record, ...]:
    """The records a profile question reads at their revisions: the entities its
    flows name and the variables its beliefs represent. A new entity or variable
    that no flow or belief names is no part of the view, so a collection of the
    table would reopen the rows for it."""
    flows = (*held.flows, *held.received, *held.information)
    return (*flow_ends(snap, flows, entity), *held.variables)


def _profile_rows(
    snap: Snapshot, controller: Entity, classified: dict[str, Answer]
) -> tuple[Subject, ...]:
    """The fifteen rows of one controller. Every row reads the same records."""
    held = _held(snap, controller.id)
    cited = _cited_classifications(controller, classified)
    reads = deps(
        snap,
        (
            controller,
            *held.allocations,
            *held.responsibilities,
            *cited,
            *_profile_records(snap, held, controller.id),
        ),
        _profile_reads(snap, held, controller.id),
        (f"{variable.id}|domain" for variable in held.variables),
    )
    named = frozenset(role for answer in cited for role in _tag_roles(answer))
    return tuple(
        Subject(
            key=controller.id,
            scope=f"{ROW_PREFIX}{row}",
            subjects=(controller.id,),
            deps=reads,
            scheduled_into=_marked_for(row, named),
        )
        for row in range(1, PROFILE_ROWS + 1)
    )


def profile_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """The rows of the profile of each controller, controller by controller. A
    controller is a confirmed entity that holds a responsibility. A question
    reads the controller, its allocations and responsibilities, what they hold
    and the classification of each sentence the controller cites, so a change to
    any of them reopens the rows of that controller only."""
    classified = _classifications(snap)
    return tuple(
        subject
        for controller in _controllers(snap)
        for subject in _profile_rows(snap, controller, classified)
    )


def assessment_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per belief update. It reads the update, the flow that feeds
    the belief, the belief and the item the flow carries."""
    flows = {flow.id: flow for flow in snap.information_flows}
    items = {item.id: item for item in snap.information_items}
    beliefs = {belief.id: belief for belief in snap.beliefs}
    return tuple(
        Subject(
            key=update.id,
            subjects=(update.id, update.flow, update.belief),
            deps=deps(
                snap,
                (
                    update,
                    flows[update.flow],
                    beliefs[update.belief],
                    items[flows[update.flow].item],
                ),
            ),
        )
        for update in snap.belief_updates
    )


# Consequences.


def _by_run[T: Record](records: Iterable[T]) -> tuple[T, ...]:
    """The records, each citing the run that produced it."""
    return tuple(
        record.model_copy(update={"derived_from": (RUN_REF,)}) for record in records
    )


def _under[T: Record](records: Iterable[T], handles: Iterable[str]) -> tuple[T, ...]:
    """The records, each filed under one of `handles`."""
    return tuple(
        record.model_copy(update={"id": handle})
        for record, handle in zip(records, handles, strict=True)
    )


def segment_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The spans of one document, numbered from `n1`; `apply` continues the
    numbering after the spans already held."""
    spans = tuple(
        span
        for document in documents(snap)
        if document.id == subject.key
        for span in with_handles(segment(document, 1))
    )
    return CandidateDelta(new=added(_by_run(spans)))


def seed_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The tool's elements under their catalog ids, the action seeded from it
    and the domain claims of its arguments. The seed function's own handles
    number across every tool, so the actions and the claims take fresh ones."""
    catalog = snap.input.tools
    elements = tool_elements(catalog)
    group = next((g for g in _grouped(elements) if g[0].id == subject.key), ())
    ids = {element.id for element in group}
    seeds = seed_from_tool_schemas(catalog, elements)
    actions = tuple(a for a in seeds.actions if a.seeded_from == subject.key)
    claims = tuple(c for c in seeds.domain_claims if c.subject in ids)
    action_handles = next_handles((), len(actions))
    claim_handles = next_handles(action_handles, len(claims))
    return CandidateDelta(
        new=added((*_by_run(group), *_under(_by_run(actions), action_handles))),
        claims=_under(_by_run(claims), claim_handles),
    )


def classification_consequence(
    snap: Snapshot, subject: Subject, answer: ClassifySourceSpansAnswer
) -> CandidateDelta:
    """Each declared entity is a candidate on the span asked about. The tags
    hold no record, so they stay in the answer. A candidate is taken to lie
    inside the boundary until a later review says otherwise."""
    origin = provenance(snap, subject)
    cited = evidence(subject.subjects)

    def build(item: CandidateEntity) -> Entity:
        return Entity(
            id=item.handle,
            name=item.name,
            kind=item.kind,
            in_boundary=True,
            role="descriptive",
            basis="source",
            evidence=cited,
            confirmed=False,
            derived_from=origin,
        )

    return CandidateDelta(new=added(build(item) for item in answer.entities))


def _responsibility(
    item: ResponsibilityItem, origin: tuple[ProvenanceRef, ...]
) -> Responsibility:
    """The reply cites no span, so the model's inference grounds it."""
    return Responsibility(
        id=item.handle,
        statement=item.statement,
        traces_to=item.traces_to,
        serves=item.serves,
        role="required",
        basis="inference",
        derived_from=origin,
    )


def _entity_of(item: NewEntity, origin: tuple[ProvenanceRef, ...]) -> Entity:
    return Entity(
        id=item.handle,
        name=item.name,
        kind=item.kind,
        in_boundary=item.in_boundary,
        role="descriptive",
        basis="inference",
        derived_from=origin,
    )


def _filed_apart(answer: AssignResponsibilitiesAnswer) -> AssignResponsibilitiesAnswer:
    """The reply with each entity handle that a responsibility also uses renamed
    to a handle no declaration uses, and the holders that name it renamed too. A
    reply with no such handle comes back as it is."""
    shared = {item.handle for item in answer.responsibilities} & {
        entity.handle for entity in answer.entities
    }
    if not shared:
        return answer
    declared = (
        *(item.handle for item in answer.responsibilities),
        *(entity.handle for entity in answer.entities),
    )
    ordered = sorted(shared, key=lambda handle: int(handle[1:]))
    fresh = dict(zip(ordered, next_handles(declared, len(ordered)), strict=True))
    return answer.model_copy(
        update={
            "entities": tuple(
                entity.model_copy(
                    update={"handle": fresh.get(entity.handle, entity.handle)}
                )
                for entity in answer.entities
            ),
            "responsibilities": tuple(
                item.model_copy(
                    update={
                        "holders": tuple(
                            holder.model_copy(
                                update={
                                    "entity": fresh.get(holder.entity, holder.entity)
                                }
                            )
                            for holder in item.holders
                        )
                    }
                )
                for item in answer.responsibilities
            ),
        }
    )


def _redirects(snap: Snapshot, answer: AssignResponsibilitiesAnswer) -> dict[str, str]:
    """The entity that already carries the words of each entity the reply declares,
    by the handle of the declared one: an entity of the snapshot, or the first the
    reply declares with those words. The children of one request cannot see the
    entities of each other, so two of them can declare one entity, and the child
    after the first sees what it made."""
    seen = {words(entity.name): entity.id for entity in snap.entities}
    redirects: dict[str, str] = {}
    for item in answer.entities:
        found = seen.setdefault(words(item.name), item.handle)
        if found != item.handle:
            redirects[item.handle] = found
    return redirects


def _allocations(
    answer: AssignResponsibilitiesAnswer,
    origin: tuple[ProvenanceRef, ...],
    redirects: dict[str, str],
) -> tuple[ResponsibilityAllocation, ...]:
    """One allocation per holder of each responsibility and entity, filed under
    handles after the highest the reply declares. An entity the reply declares
    again under its words is the entity that already has them."""
    held = list(
        dict.fromkeys(
            (
                item.handle,
                holder.model_copy(
                    update={"entity": redirects.get(holder.entity, holder.entity)}
                ),
            )
            for item in answer.responsibilities
            for holder in item.holders
        )
    )
    declared = (
        *(item.handle for item in answer.responsibilities),
        *(entity.handle for entity in answer.entities),
    )
    handles = next_handles(declared, len(held))
    return tuple(
        ResponsibilityAllocation(
            id=handle,
            responsibility=responsibility,
            holder=holder.entity,
            share=holder.share,
            basis="inference",
            derived_from=origin,
        )
        for handle, (responsibility, holder) in zip(handles, held, strict=True)
    )


def _confirmations(
    snap: Snapshot, answer: AssignResponsibilitiesAnswer, redirects: dict[str, str]
) -> tuple[Edit, ...]:
    """A holder confirms the candidate entity it names, once however many
    holders name it."""
    named = {
        redirects.get(holder.entity, holder.entity)
        for item in answer.responsibilities
        for holder in item.holders
    }
    return tuple(
        edit
        for entity in snap.entities
        if entity.id in named
        for edit in revision_of(entity, (("confirmed", True),))
    )


def assignment_consequence(
    snap: Snapshot, subject: Subject, reply: AssignResponsibilitiesAnswer
) -> CandidateDelta:
    answer = _filed_apart(reply)
    origin = provenance(snap, subject)
    redirects = _redirects(snap, answer)
    return CandidateDelta(
        new=added(
            (
                *(
                    _entity_of(item, origin)
                    for item in answer.entities
                    if item.handle not in redirects
                ),
                *(_responsibility(item, origin) for item in answer.responsibilities),
                *_allocations(answer, origin, redirects),
            )
        ),
        edits=_confirmations(snap, answer, redirects),
    )


def responsibility_constraints_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyResponsibilityConstraintsAnswer
) -> CandidateDelta:
    origin = provenance(snap, subject)

    def build(handle: str, item: ConstraintItem) -> Record:
        return ResponsibilityConstraint(
            id=handle,
            responsibility=subject.key,
            statement=item.statement,
            basis="source" if item.spans else "inference",
            evidence=evidence(item.spans),
            derived_from=origin,
        )

    return CandidateDelta(new=numbered(answer.constraints, build))


def _candidates(snap: Snapshot) -> dict[str, ControlAction]:
    """The unconfirmed action seeded from each tool, by the tool's id."""
    seeded = [
        (action.seeded_from, action)
        for action in snap.control_actions
        if action.seeded_from and not action.confirmed
    ]
    return dict(reversed(seeded))


def _confirmed_by(
    items: Iterable[ActionItem], candidates: dict[str, ControlAction]
) -> dict[str, ControlAction]:
    """The candidate each item confirms, by the item's handle. A candidate
    goes to the first item that names its tool."""
    free = dict(candidates)
    confirmed: dict[str, ControlAction] = {}
    for item in items:
        candidate = free.pop(item.confirms, None)
        if candidate is not None:
            confirmed[item.handle] = candidate
    return confirmed


def _confirmation(
    candidate: ControlAction, item: ActionItem, issuer: str
) -> tuple[Edit, ...]:
    """The edit that gives the candidate its first issuer and the two fields the
    catalog leaves neutral."""
    return revision_of(
        candidate,
        (
            ("issuers", (issuer,)),
            ("confirmed", True),
            ("temporality", item.temporality),
            ("is_stop_command", item.is_stop_command),
        ),
    )


def _new_action(
    item: ActionItem, issuer: str, origin: tuple[ProvenanceRef, ...]
) -> ControlAction:
    return ControlAction(
        id=item.handle,
        issuers=(issuer,),
        label=item.label,
        params=(),
        temporality=item.temporality,
        is_stop_command=item.is_stop_command,
        role="required",
        basis="source" if item.spans else "inference",
        evidence=evidence(item.spans),
        confirmed=True,
        seeded_from=item.confirms,
        derived_from=origin,
    )


def _restates(action: ControlAction, item: ActionItem) -> bool:
    """Whether the item names the action again: it names the tool the action was
    seeded from, or it labels the action in the same words."""
    seeded = item.confirms is not None and action.seeded_from == item.confirms
    return seeded or words(action.label) == words(item.label)


def _held_for(
    snap: Snapshot, subject: Subject, items: Iterable[ActionItem]
) -> dict[str, ControlAction]:
    """The action the responsibility already issues that each item restates, by
    the item's handle. An action goes to the first item that restates it."""
    free = [a for a in snap.control_actions if subject.key in a.issuers]
    held: dict[str, ControlAction] = {}
    for item in items:
        match = next((a for a in free if _restates(a, item)), None)
        if match is not None:
            free.remove(match)
            held[item.handle] = match
    return held


def _merged(
    snap: Snapshot,
    subject: Subject,
    items: Iterable[ActionItem],
    claimed: set[str],
) -> tuple[dict[str, ControlAction], set[str]]:
    """What the items that name a tool do when the holder already has an action
    for it: the action each one joins, by the item's handle, and the handles of
    the items that add nothing.

    A tool names one action per holder. An item whose tool an earlier item of the
    answer, or an action of the responsibility, already covers adds nothing; one
    whose tool another responsibility of the same holder has an action for joins
    that action. `claimed` holds the tools the answer has covered so far. An item
    that names no tool, or a responsibility that nobody holds, is left to the
    rule that creates an action.
    """
    holder = controller_of(snap, subject.key)
    joins: dict[str, ControlAction] = {}
    dropped: set[str] = set()
    for item in items:
        if item.confirms is None:
            continue
        if item.confirms in claimed:
            dropped.add(item.handle)
            continue
        claimed.add(item.confirms)
        shared = None if holder is None else _shared(snap, holder, item.confirms)
        if shared is not None:
            joins[item.handle] = shared
    return joins, dropped


def _shared(snap: Snapshot, holder: str, tool: str) -> ControlAction | None:
    """The confirmed action seeded from the tool that the holder issues."""
    return next(
        (
            a
            for a in snap.control_actions
            if a.confirmed
            and a.seeded_from == tool
            and controller_of_action(snap, a) == holder
        ),
        None,
    )


def _joined(subject: Subject, shared: ControlAction) -> tuple[Edit, ...]:
    """The edit that adds the responsibility to the issuers of the action, after
    those it has; none when it is one of them."""
    issuers = tuple(dict.fromkeys((*shared.issuers, subject.key)))
    return revision_of(shared, (("issuers", issuers),))


def _kept(
    snap: Snapshot,
    subject: Subject,
    origin: tuple[ProvenanceRef, ...],
    action: ControlAction,
    item: ActionItem,
) -> tuple[Edit, ...]:
    """The edits that leave the action as the item says. An action that an
    earlier answer made rests on the new answer, since the earlier one is
    superseded; a confirmed seed keeps the provenance it has."""
    changes = (
        ("temporality", item.temporality),
        ("is_stop_command", item.is_stop_command),
    )
    key = QuestionKey(action=ACTIONS_ACTION, subject=subject.key, scope=subject.scope)
    if made_by(snap, key, action):
        return (recited(action, origin, changes),)
    return revision_of(action, changes)


def _settled(
    snap: Snapshot,
    subject: Subject,
    origin: tuple[ProvenanceRef, ...],
    items: Iterable[ActionItem],
    confirmed: dict[str, ControlAction],
    held: dict[str, ControlAction],
    joins: dict[str, ControlAction],
) -> tuple[Edit, ...]:
    """The edits that follow from the items: each confirms the candidate it names,
    keeps the action it restates or joins the action of its tool."""
    edits: list[Edit] = []
    for item in items:
        if item.handle in confirmed:
            edits.extend(_confirmation(confirmed[item.handle], item, subject.key))
        elif item.handle in held:
            edits.extend(_kept(snap, subject, origin, held[item.handle], item))
        elif item.handle in joins:
            edits.extend(_joined(subject, joins[item.handle]))
    return tuple(edits)


def _covered(
    answer: IdentifyControlActionsAnswer,
    confirmed: dict[str, ControlAction],
    held: dict[str, ControlAction],
) -> set[str]:
    """The tools that an item of the answer confirms or restates."""
    return {
        item.confirms
        for item in answer.actions
        if item.confirms and (item.handle in confirmed or item.handle in held)
    }


def actions_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyControlActionsAnswer
) -> CandidateDelta:
    """An item that names a tool with an unconfirmed seed confirms that seed,
    giving it the responsibility as issuer; it creates no record. An item that
    names a tool whose action the holder of the responsibility already has adds
    the responsibility to the issuers of that action and creates none, and so does
    a second item for one tool; the responsibility must have a holder, and the
    action of another holder is no match. Any other item creates an action that
    cites the tool it names, if it names one.

    A question asked again can name an action that the responsibility already
    issues, whether an earlier answer made it or confirmed it. The action stays,
    with the temporality and stop command the item gives it, and rests on the new
    answer if an earlier one made it: a superseded answer leaves what it made
    unavailable.
    """
    origin = provenance(snap, subject)
    confirmed = _confirmed_by(answer.actions, _candidates(snap))
    unconfirmed = [item for item in answer.actions if item.handle not in confirmed]
    held = _held_for(snap, subject, unconfirmed)
    rest = [item for item in unconfirmed if item.handle not in held]
    joins, dropped = _merged(snap, subject, rest, _covered(answer, confirmed, held))
    edits = _settled(snap, subject, origin, answer.actions, confirmed, held, joins)
    created = (
        _new_action(item, subject.key, origin)
        for item in rest
        if item.handle not in {*joins, *dropped}
    )
    return CandidateDelta(new=added(created), edits=edits)


def allocation_consequence(
    snap: Snapshot, subject: Subject, answer: AllocateVariablesAnswer
) -> CandidateDelta:
    """The variable moves to the entity named; naming `system` leaves it."""
    variable = next(v for v in snap.variables if v.id == subject.key)
    return CandidateDelta(edits=revision_of(variable, (("subject", answer.subject),)))


def _believed(snap: Snapshot, subject: Subject) -> set[str]:
    """The variables the holder already has a belief about, from the answers to
    the other questions of the holder. The earlier answers to this question do
    not count: its new answer replaces them."""
    key = QuestionKey(
        action="identify_beliefs", subject=subject.key, scope=subject.scope
    )
    return {
        variable
        for belief in snap.beliefs
        if belief.holder == subject.key and not made_by(snap, key, belief)
        for variable in belief.represents
    }


def _unbelieved(
    answer: IdentifyBeliefsAnswer, believed: set[str]
) -> tuple[tuple[BeliefItem, tuple[str, ...]], ...]:
    """Each belief of the reply with the variables that no belief of the holder
    covers yet, in order; a belief with none left is dropped. A holder has one
    belief about a variable, whatever the number of categories and mentions."""
    kept = []
    for item in answer.beliefs:
        fresh = tuple(dict.fromkeys(v for v in item.represents if v not in believed))
        believed.update(fresh)
        if fresh:
            kept.append((item, fresh))
    return tuple(kept)


def beliefs_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyBeliefsAnswer
) -> CandidateDelta:
    """Each belief belongs to the responsibility asked about and takes the
    category of the question. The reply cites no sentence, so the model's
    inference grounds the belief. A belief holds no values: they stay in the
    answer.

    A belief is the holder's view of variables, and everything that reads one asks
    whether it represents a variable. A variable the holder already has a belief
    about, in this category or another, is left out of the new belief, and a
    belief that no new variable remains for is not made. The number of beliefs
    stays within the number of variables the holder depends on, however many a
    model names."""
    origin = provenance(snap, subject)
    category = subject.scope.removeprefix(CATEGORY_PREFIX)

    def build(item: BeliefItem, represents: tuple[str, ...]) -> Belief:
        return Belief(
            id=item.handle,
            holder=subject.key,
            represents=represents,
            category=category,
            basis="inference",
            derived_from=origin,
        )

    kept = _unbelieved(answer, _believed(snap, subject))
    return CandidateDelta(new=added(build(item, held) for item, held in kept))


def _stated(
    handle: str,
    spans: tuple[str, ...],
    origin: tuple[ProvenanceRef, ...],
    **fields: object,
) -> Claim:
    """An asserting claim that rests on the sentences cited, or on an assumption
    when the reply cites none."""
    return Claim(
        id=handle,
        polarity="asserts",
        basis="source" if spans else "assumption",
        evidence=evidence(spans),
        rationale=None if spans else UNCITED,
        derived_from=origin,
        **fields,
    )


def _scoped(*items: str) -> ClaimScope:
    return ClaimScope(items=frozenset(items))


def _flow_records(
    belief: Belief,
    answer: IdentifyBeliefUpdatesAnswer,
    origin: tuple[ProvenanceRef, ...],
) -> tuple[Record, ...]:
    """The item, the flow that carries it and the update of the belief. The flow
    is a required element: the claims say whether the system implements it. A
    reply that names no source leaves a placeholder."""
    source = answer.source or Placeholder(missing=f"the source of {answer.item}")
    return (
        InformationItem(
            id=ITEM, label=answer.item, describes=belief.represents, derived_from=origin
        ),
        InformationFlow(
            id=FLOW,
            item=ITEM,
            source=source,
            sink=answer.sink,
            role="required",
            basis="source",
            evidence=evidence(answer.spans),
            derived_from=origin,
        ),
        BeliefUpdate(id=UPDATE, flow=FLOW, belief=belief.id, derived_from=origin),
    )


class _Restated(NamedTuple):
    """The item, the flow and the update that an earlier answer made and a new
    answer states again."""

    item: InformationItem
    flow: InformationFlow
    update: BeliefUpdate


def _flow_claims(
    answer: IdentifyBeliefUpdatesAnswer,
    origin: tuple[ProvenanceRef, ...],
    held: _Restated | None = None,
) -> tuple[Claim, ...]:
    """The implementation claim on the flow: evidenced, shown inadequate or
    stated absent, as the reply says. A flow the sentences show, adequate or not,
    also gets a confidentiality claim: the sink may read the item. No information
    moves in a flow stated absent.

    The claims speak about the records of `held` when the answer states them
    again, else about the records the answer makes."""
    item, flow = (ITEM, FLOW) if held is None else (held.item.id, held.flow.id)
    handles = next_handles((ITEM, FLOW, UPDATE) if held is None else (), 2)
    implementation = _stated(
        handles[0],
        answer.spans,
        origin,
        subject=flow,
        attribute="implementation",
        scope=_scoped(flow),
        value=ImplementationValue(kind="implementation", implementation=answer.status),
    )
    if answer.status == "stated_absent":
        return (implementation,)
    readable = _stated(
        handles[1],
        answer.spans,
        origin,
        subject=item,
        attribute="confidentiality",
        scope=_scoped(answer.sink),
        value=ConfidentialityValue(kind="confidentiality", level="may_read"),
    )
    return (implementation, readable)


def _examined(answer: IdentifyBeliefUpdatesAnswer) -> Examined | None:
    """What the reply says it looked at, or None when it names nothing."""
    item = (answer.item or "").strip() or None
    if not (answer.source or item or answer.sink or answer.spans or answer.flows):
        return None
    return Examined(
        source=answer.source,
        item=item,
        sink=answer.sink,
        spans=answer.spans,
        flows=answer.flows,
    )


def _unassessed_claim(
    belief: Belief,
    origin: tuple[ProvenanceRef, ...],
    answer: IdentifyBeliefUpdatesAnswer,
) -> Claim:
    """No flow exists to carry the claim, so the belief itself does. The claim
    cites nothing: the inputs say nothing about what updates the belief. It
    records what the reply says it looked at, and makes no item, flow or update
    from it."""
    (handle,) = next_handles((), 1)
    return _stated(
        handle,
        (),
        origin,
        subject=belief.id,
        attribute="implementation",
        scope=_scoped(belief.id),
        value=NotAssessableValue(
            kind="not_assessable",
            missing_input=UNASSESSED_INPUT,
            examined=_examined(answer),
        ),
    )


_IGNORED = frozenset({"id", "rev", "derived_from"})


def _content(record: Record, *skipped: str) -> dict[str, object]:
    """What the record says, without its id, revision and provenance."""
    return record.model_dump(exclude=_IGNORED | set(skipped))


def _states_again(held: _Restated, wanted: tuple[Record, ...]) -> bool:
    """Whether `wanted`, the item, the flow and the update a new answer
    describes, has the same item, source, sink and sentences as `held`."""
    wanted_item, wanted_flow, _ = wanted
    return _content(held.item) == _content(wanted_item) and _content(
        held.flow, "item"
    ) == _content(wanted_flow, "item")


def _held_update(
    snap: Snapshot, subject: Subject, wanted: tuple[Record, ...]
) -> _Restated | None:
    """The update of the belief that an earlier answer to the question made and
    that `wanted` states again."""
    key = QuestionKey(action=BELIEF_UPDATES_ACTION, subject=subject.key)
    flows = {flow.id: flow for flow in snap.information_flows}
    items = {item.id: item for item in snap.information_items}
    for update in snap.belief_updates:
        if update.belief != subject.key or not made_by(snap, key, update):
            continue
        flow = flows[update.flow]
        held = _Restated(items[flow.item], flow, update)
        if _states_again(held, wanted):
            return held
    return None


def _into_holder(snap: Snapshot, belief: Belief) -> tuple[InformationFlow, ...]:
    """The information flows that carry information about a variable the belief
    represents to an entity that holds the responsibility of the belief. A
    responsibility no allocation places has no holder to tell, so any flow that
    carries the information counts."""
    holders = {a.holder for a in snap.allocations if a.responsibility == belief.holder}
    carried = {item.id for item in candidate_items(snap, belief)}
    return tuple(
        flow
        for flow in snap.information_flows
        if flow.item in carried and (not holders or flow.sink in holders)
    )


def _feedback_gap(
    snap: Snapshot,
    belief: Belief,
    origin: tuple[ProvenanceRef, ...],
    reads: QuestionDeps,
) -> tuple[Finding, ...]:
    """A belief that no flow into its holder carries information about. The
    sources are silent, so the finding is a gap in them and no deficiency of the
    system: only a sentence that states the absence makes a deficiency. A belief
    that a flow reaches its holder is left to the question and to an inferred
    update."""
    flows = _into_holder(snap, belief)
    if flows:
        return ()
    watched = collection(f"flows_into_holder:{belief.id}", flows)
    return (
        open_finding(
            "n2",
            "structure.feedback_undocumented",
            (belief.id,),
            f"the sources show no information flow into the holder of belief "
            f"{belief.id} that carries what it represents, so they do not say how "
            f"it is learned",
            origin,
            reads.model_copy(update={"collections": (*reads.collections, watched)}),
        ),
    )


def _possibly_missed(
    snap: Snapshot,
    belief: Belief,
    answer: IdentifyBeliefUpdatesAnswer,
    origin: tuple[ProvenanceRef, ...],
    reads: QuestionDeps,
) -> tuple[Finding, ...]:
    """A review finding when a not_assessable reply names a flow that reaches the
    holder by the rule an inferred reply meets and cites a sentence: the reply
    may have missed an update. A person reviews it; it holds nothing back."""
    flows = {flow.id: flow for flow in snap.information_flows}
    reaching = tuple(
        name
        for name in answer.flows
        if name in flows and _unreaching(snap, belief, flows[name]) is None
    )
    if not (reaching and answer.spans):
        return ()
    return (
        open_finding(
            "n3",
            "structure.update_possibly_missed",
            (belief.id,),
            f"the reply to belief {belief.id} is not_assessable, yet it names "
            f"{', '.join(reaching)}, which reach the holder, and cites "
            f"{', '.join(answer.spans)}; it may have missed an update",
            origin,
            reads,
        ),
    )


def belief_updates_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyBeliefUpdatesAnswer
) -> CandidateDelta:
    """A flow the sentences show, show falls short or state is absent gives an
    item, a flow, an update and an implementation claim. An update that cannot be
    assessed gives one claim and no record.

    A question asked again that states the flow its earlier answer made keeps
    that flow and rests it on the new answer. New records would change the flows
    that the other updates read, and each of them would be asked again and make
    its own records anew, without end."""
    origin = provenance(snap, subject)
    belief = next(b for b in snap.beliefs if b.id == subject.key)
    if answer.status == "not_assessable":
        return CandidateDelta(
            claims=(_unassessed_claim(belief, origin, answer),),
            findings=(
                *_feedback_gap(snap, belief, origin, subject.deps),
                *_possibly_missed(snap, belief, answer, origin, subject.deps),
            ),
        )
    if answer.status == "inferred":
        return _inferred_delta(snap, subject, belief, answer, origin)
    records = _flow_records(belief, answer, origin)
    held = _held_update(snap, subject, records)
    findings = _flows_ignored(belief, answer, origin, subject.deps)
    if held is None:
        return CandidateDelta(
            new=added(records),
            claims=_flow_claims(answer, origin),
            findings=findings,
        )
    return CandidateDelta(
        edits=tuple(recited(record, origin) for record in held),
        claims=_flow_claims(answer, origin, held),
        findings=findings,
    )


def _flows_ignored(
    belief: Belief,
    answer: IdentifyBeliefUpdatesAnswer,
    origin: tuple[ProvenanceRef, ...],
    reads: QuestionDeps,
) -> tuple[Finding, ...]:
    """A review finding when a reply that cites sentences also names flows. The
    update rests on the item, the sink and the sentences; the named flows make no
    update, so a person may check whether they are the flow the reply states."""
    if not answer.flows:
        return ()
    return (
        open_finding(
            "n6",
            "structure.update_flows_ignored",
            (belief.id,),
            f"the reply to belief {belief.id} has status {answer.status} and cites "
            f"{', '.join(answer.spans)}, and it also names {', '.join(answer.flows)}; "
            "the update rests on the item, the sink and the sentences, and the "
            "named flows make no update",
            origin,
            reads,
        ),
    )


def _unreaching(snap: Snapshot, belief: Belief, flow: InformationFlow) -> str | None:
    """Why the flow does not update the belief, or None when it does: its sink is
    an entity that holds the belief and its item describes a variable the belief
    represents."""
    holder = controller_of(snap, belief.holder)
    item = next((i for i in snap.information_items if i.id == flow.item), None)
    if flow.sink != holder:
        return (
            f"{flow.id} does not reach the holder of the belief "
            f"({holder or 'no entity'}): its sink is {flow.sink}"
        )
    if item is None or set(item.describes).isdisjoint(belief.represents):
        return f"{flow.id} carries no variable the belief represents"
    return None


def _reaching_offer(snap: Snapshot, belief: Belief) -> str:
    """The flows of the view that update the belief, or the sentence that says
    there are none."""
    holder = controller_of(snap, belief.holder)
    ids = [flow.id for flow in candidate_flows(snap, belief) if flow.sink == holder]
    if ids:
        return (
            f"The flows in the view that reach the holder: {', '.join(ids)}. "
            "Name only those."
        )
    return "None of the flows in the view reaches the holder."


INFERRED_FAULT = "status inferred"


def with_reaching_flows(snap: Snapshot, belief_id: str, problem: str) -> str:
    """`problem`, the correction of an inferred reply, with the flows of the view
    that reach the holder (or that none does) placed before the way out. A
    correction that names the flows it refused already holds them."""
    belief = next((b for b in snap.beliefs if b.id == belief_id), None)
    if belief is None or INFERRED_FAULT not in problem or "in the view" in problem:
        return problem
    offer = _reaching_offer(snap, belief)
    if offer.startswith("None"):
        offer = f"{offer[:-1]}, so status inferred has nothing to name."
    head = problem.removesuffix(NO_FLOW).rstrip()
    return f"{head} {offer} {NO_FLOW}"


def _require_reaching(snap: Snapshot, belief: Belief, names: Iterable[str]) -> None:
    """Raise when a name is no flow of the analysis or a named flow does not
    update the belief. The error names every flow that falls short, so the reply
    does not swap one for another."""
    flows = {flow.id: flow for flow in snap.information_flows}
    problems = []
    for name in names:
        if name not in flows:
            raise ValueError(f"{name} is not a flow the analysis holds. {NO_FLOW}")
        problem = _unreaching(snap, belief, flows[name])
        if problem:
            problems.append(problem)
    if problems:
        raise ValueError(
            f"{'. '.join(problems)}. {_reaching_offer(snap, belief)} {NO_FLOW}"
        )


def _updates_made(
    snap: Snapshot, subject: Subject, belief: Belief
) -> dict[str, BeliefUpdate]:
    """The updates of the belief that an earlier answer to the question made, by
    flow."""
    key = QuestionKey(action=BELIEF_UPDATES_ACTION, subject=subject.key)
    return {
        update.flow: update
        for update in snap.belief_updates
        if update.belief == belief.id and made_by(snap, key, update)
    }


def _inferred_delta(
    snap: Snapshot,
    subject: Subject,
    belief: Belief,
    answer: IdentifyBeliefUpdatesAnswer,
    origin: tuple[ProvenanceRef, ...],
) -> CandidateDelta:
    """The updates that the named flows make of the belief, and the claim that the
    model inferred them. The claim cites no sentence and reads each flow, so a
    change to a flow reopens the question."""
    _require_reaching(snap, belief, answer.flows)
    reads = (*origin, *(read_ref(snap, name) for name in answer.flows))
    held = _updates_made(snap, subject, belief)
    fresh = tuple(name for name in answer.flows if name not in held)
    handles = next_handles((), len(fresh) + 1)
    updates = tuple(
        BeliefUpdate(id=handle, flow=name, belief=belief.id, derived_from=reads)
        for handle, name in zip(handles, fresh, strict=False)
    )
    claim = _stated(
        handles[-1],
        (),
        reads,
        subject=belief.id,
        attribute="implementation",
        scope=_scoped(belief.id, *answer.flows),
        value=ImplementationValue(kind="implementation", implementation="evidenced"),
    )
    return CandidateDelta(
        new=added(updates),
        edits=tuple(
            recited(held[name], reads) for name in answer.flows if name in held
        ),
        claims=(claim,),
    )


def _assumed(
    handle: str, origin: tuple[ProvenanceRef, ...], rationale: str, **fields: object
) -> Claim:
    """An asserting claim that rests on an assumption and cites nothing."""
    return Claim(
        id=handle,
        polarity="asserts",
        basis="assumption",
        evidence=(),
        rationale=rationale,
        derived_from=origin,
        **fields,
    )


def _require_binding(snap: Snapshot, subject: Subject, binding: str) -> None:
    """Raise when the binding is none of the values the question allowed."""
    ((_, allowed),) = binding_choices(snap, subject)
    if binding not in allowed:
        raise ValueError(f"the binding {binding!r} is not one of {', '.join(allowed)}")


def _control_flow(
    handle: str,
    action: ControlAction,
    answer: TraceControlPathsAnswer,
    origin: tuple[ProvenanceRef, ...],
) -> ControlFlow:
    """The flow of the action. A recipient or path the reply leaves out is a
    placeholder."""
    recipient = answer.recipient
    path = answer.path
    return ControlFlow(
        id=handle,
        action=action.id,
        recipient=(
            Placeholder(missing=f"the recipient of {action.label}")
            if recipient is None
            else recipient
        ),
        via=(
            Placeholder(missing=f"the path of {action.label}") if path is None else path
        ),
        role="required",
        basis="source" if answer.spans else "inference",
        evidence=evidence(answer.spans),
        derived_from=origin,
    )


def _carried_pair(
    handles: tuple[str, str],
    carried: CarriedItem,
    answer: TraceControlPathsAnswer,
    origin: tuple[ProvenanceRef, ...],
) -> tuple[Record, Record]:
    """The item and the flow that takes it to the recipient. The reply does not
    say where the item comes from, so the source is a placeholder."""
    item, flow = handles
    return (
        InformationItem(
            id=item,
            label=carried.item,
            describes=carried.describes,
            derived_from=origin,
        ),
        InformationFlow(
            id=flow,
            item=item,
            source=Placeholder(missing=f"the source of {carried.item}"),
            sink=answer.recipient,
            role="required",
            basis="source" if answer.spans else "inference",
            evidence=evidence(answer.spans),
            derived_from=origin,
        ),
    )


def _effect_claims(
    handles: tuple[str, ...],
    flow: str,
    answer: TraceControlPathsAnswer,
    origin: tuple[ProvenanceRef, ...],
) -> tuple[Claim, ...]:
    """One claim for each variable the action changes, on the flow it travels."""
    return tuple(
        _stated(
            handle,
            answer.spans,
            origin,
            subject=flow,
            attribute="effect",
            scope=_scoped(effect.variable),
            value=EffectValue(
                kind="effect",
                result=effect.result,
                dispatch_delay=answer.dispatch_delay,
                delay=answer.delay,
                withdrawable=answer.withdrawable,
            ),
        )
        for handle, effect in zip(handles, answer.effects, strict=True)
    )


def _bound_claim(
    handle: str,
    tool: str,
    spans: tuple[str, ...],
    origin: tuple[ProvenanceRef, ...],
    **fields: object,
) -> Claim:
    """The claim that a tool of the inventory carries the action out. It cites
    the tool, and the sentences when the reply gives them; without a sentence the
    claim is an inference from the catalog."""
    return Claim(
        id=handle,
        polarity="asserts",
        basis="source" if spans else "inference",
        evidence=(*evidence(spans), EvidenceRef(kind="tool", ref=tool)),
        rationale=None if spans else TOOL_ONLY,
        derived_from=origin,
        value=BindingValue(kind="binding", tool_operation=tool),
        **fields,
    )


def _binding_claim(
    handle: str,
    action: str,
    binding: str,
    spans: tuple[str, ...],
    origin: tuple[ProvenanceRef, ...],
) -> Claim:
    """The claim on the action that says which tool carries it out. A binding
    that is unknown or beyond assessment cites nothing."""
    fields: dict[str, object] = {
        "subject": action,
        "attribute": "binding",
        "scope": _scoped(action),
    }
    if binding == UNKNOWN:
        value = UnknownValue(kind="unknown", note=UNBOUND_NOTE)
        return _assumed(handle, origin, UNSETTLED, value=value, **fields)
    if binding == NOT_ASSESSABLE:
        value = NotAssessableValue(kind="not_assessable", missing_input=NO_INVENTORY)
        return _assumed(handle, origin, UNLISTED, value=value, **fields)
    if binding == NONE_BOUND:
        value = BindingValue(kind="binding", tool_operation=NONE_BOUND)
        return _stated(handle, spans, origin, value=value, **fields)
    return _bound_claim(handle, binding, spans, origin, **fields)


def _readable_claims(
    handles: tuple[str, ...],
    items: tuple[str, ...],
    answer: TraceControlPathsAnswer,
    origin: tuple[ProvenanceRef, ...],
) -> tuple[Claim, ...]:
    """The recipient may read each item the action carries."""
    return tuple(
        _stated(
            handle,
            answer.spans,
            origin,
            subject=item,
            attribute="confidentiality",
            scope=_scoped(answer.recipient),
            value=ConfidentialityValue(kind="confidentiality", level="may_read"),
        )
        for handle, item in zip(handles, items, strict=True)
    )


def _path_records(
    handles: tuple[str, ...],
    action: ControlAction,
    answer: TraceControlPathsAnswer,
    origin: tuple[ProvenanceRef, ...],
) -> tuple[Record, ...]:
    """The flow of the action, then the item and flow of each carried item. The
    handles run flow, item, flow, item, ..."""
    pairs = zip(handles[1::2], handles[2::2], answer.carried, strict=True)
    return (
        _control_flow(handles[0], action, answer, origin),
        *(
            record
            for item, flow, carried in pairs
            for record in _carried_pair((item, flow), carried, answer, origin)
        ),
    )


def _path_claims(
    handles: tuple[str, ...],
    records: tuple[str, ...],
    action: ControlAction,
    answer: TraceControlPathsAnswer,
    origin: tuple[ProvenanceRef, ...],
) -> tuple[Claim, ...]:
    """The effects, the binding, then what the recipient may read. `records`
    are the handles of the records the claims speak about."""
    effects = len(answer.effects)
    return (
        *_effect_claims(handles[:effects], records[0], answer, origin),
        _binding_claim(
            handles[effects], action.id, answer.binding, answer.spans, origin
        ),
        *_readable_claims(handles[effects + 1 :], records[1::2], answer, origin),
    )


def path_consequence(
    snap: Snapshot, subject: Subject, answer: TraceControlPathsAnswer
) -> CandidateDelta:
    """The control flow of the action, then an item and a flow for each piece of
    information it carries. The claims follow: one effect for each variable the
    action changes, the binding, and the recipient's right to read each item.
    A binding the question did not allow raises before anything is built."""
    _require_binding(snap, subject, answer.binding)
    action = next(a for a in snap.control_actions if a.id == subject.key)
    origin = provenance(snap, subject)
    records = next_handles((), 1 + 2 * len(answer.carried))
    claims = next_handles(records, len(answer.effects) + 1 + len(answer.carried))
    return CandidateDelta(
        new=added(_path_records(records, action, answer, origin)),
        claims=_path_claims(claims, records, action, answer, origin),
    )


def _decision_condition(conditions: RuleConditions) -> DecisionCondition | None:
    """The condition of a rule, or None for a rule that holds always."""
    if not (conditions.beliefs or conditions.inputs):
        return None
    return DecisionCondition(
        beliefs=tuple(
            BeliefCondition(belief=test.belief, values=frozenset(test.values))
            for test in conditions.beliefs
        ),
        inputs=tuple(
            InputCondition(flow=test.flow, state=test.state, label=test.label)
            for test in conditions.inputs
        ),
    )


def _rule_delta(
    snap: Snapshot,
    subject: Subject,
    refs: tuple[str, ...],
    rule: DecisionRule,
    origin: tuple[ProvenanceRef, ...],
) -> CandidateDelta:
    """One decision-rule claim for each control flow the reply names. Each must
    be a flow of an action the controller issues."""
    flows = merged(refs)
    held = {flow.id for flow in _held(snap, subject.key).flows}
    stray = [ref for ref in flows if ref not in held]
    if stray:
        raise ValueError(f"{', '.join(stray)} is not a control flow of {subject.key}")
    condition = _decision_condition(rule.conditions)
    return CandidateDelta(
        claims=tuple(
            _stated(
                handle,
                (),
                origin,
                subject=flow,
                attribute="decision_rule",
                scope=ClaimScope(items=frozenset({flow}), conditions=condition),
                value=DecisionRuleValue(kind="decision_rule", outcome=rule.outcome),
            )
            for handle, flow in zip(next_handles((), len(flows)), flows, strict=True)
        )
    )


def _alternatives_delta(
    subject: Subject, refs: tuple[str, ...], origin: tuple[ProvenanceRef, ...]
) -> CandidateDelta:
    """One claim on the controller that the entities named can control instead."""
    claim = _stated(
        "n1",
        (),
        origin,
        subject=subject.key,
        attribute="controlled_by",
        scope=_scoped(*refs),
        value=ControlledByValue(kind="controlled_by"),
    )
    return CandidateDelta(claims=(claim,))


def profile_consequence(
    snap: Snapshot, subject: Subject, answer: ProfileControllersAnswer
) -> CandidateDelta:
    """The row of the control algorithm turns a rule into one claim on each
    control flow it governs; the row of the alternative controllers turns the
    entities named into one claim on the controller. The other rows only link
    elements the analysis already holds, so they create nothing. The reply cites
    no sentence, so an assumption grounds each claim."""
    row = int(subject.scope.removeprefix(ROW_PREFIX))
    origin = provenance(snap, subject)
    if row == DECISION_ROW and answer.decision_rule is not None:
        rule = answer.decision_rule
        return _rule_delta(snap, subject, answer.refs, rule, origin)
    if row == ALTERNATIVES_ROW and answer.refs:
        return _alternatives_delta(subject, answer.refs, origin)
    return CandidateDelta()


def _cube_of(entries: tuple[ConditionEntry, ...]) -> Cube | None:
    """The conditions as a cube, or None when there are none."""
    if not entries:
        return None
    return cube({entry.variable: entry.values for entry in entries})


def _events(
    events: tuple[InvalidatingEvent, ...] | None,
) -> tuple[EventRef, ...] | None:
    """The events as the claim holds them; None stays unstated."""
    if events is None:
        return None
    return tuple(
        EventRef(kind=event.kind, ref=event.ref, condition=_cube_of(event.condition))
        for event in events
    )


def _authority_claims(
    update: str, reading: AuthorityReading | None, origin: tuple[ProvenanceRef, ...]
) -> tuple[Claim, ...]:
    """The claim on the update that says which facts it may establish."""
    if reading is None:
        return ()
    claim = _stated(
        "n1",
        reading.spans,
        origin,
        subject=update,
        attribute="authority",
        scope=ClaimScope(
            items=frozenset(reading.facts), conditions=_cube_of(reading.conditions)
        ),
        value=AuthorityValue(
            kind="authority", level=reading.level, observation=reading.observation
        ),
    )
    return (claim,)


def _freshness_claim(
    handle: str,
    update: str,
    belief: str,
    reading: FreshnessReading,
    origin: tuple[ProvenanceRef, ...],
) -> Claim:
    """One reading of how fresh the information the belief takes from the update
    must be."""
    return _stated(
        handle,
        reading.spans,
        origin,
        subject=update,
        attribute="freshness",
        scope=_scoped(belief),
        value=FreshnessValue(
            kind="freshness",
            max_observation_age=reading.max_observation_age,
            update_guarantee=reading.update_guarantee,
            update_interval=reading.update_interval,
            invalidating_events=_events(reading.invalidating_events),
            validity_point=reading.validity_point,
            allowable_age=reading.allowable_age,
            event_window=reading.event_window,
            revalidation=reading.revalidation,
        ),
    )


def assessment_consequence(
    snap: Snapshot, subject: Subject, answer: AssessBeliefUpdatesAnswer
) -> CandidateDelta:
    """An authority claim, then a freshness claim for each reading. Both rest on
    the sentences the reading cites, else on an assumption. An update about
    which the reply says nothing creates nothing."""
    origin = provenance(snap, subject)
    update, _, belief = subject.subjects
    authority = _authority_claims(update, answer.authority, origin)
    handles = next_handles(
        (claim.id for claim in authority), len(answer.freshness_readings)
    )
    readings = tuple(
        _freshness_claim(handle, update, belief, reading, origin)
        for handle, reading in zip(handles, answer.freshness_readings, strict=True)
    )
    return CandidateDelta(claims=(*authority, *readings))


# The actions.


SEGMENT_SOURCES = ActionSpec(
    name="segment_sources",
    title="Cut each source document into sentence spans",
    renamed_from=("C1",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="ours",
    sources=(),
    substitutions=(),
    procedure=(
        "Take each source document in turn: the use case, then each supporting source.",
        "Split the text into sentences, list items and table rows, so that no "
        "span crosses one of them.",
        "Record each span with its document and the offsets that bound its text.",
        "Number the spans in reading order, continuing after the spans of the "
        "documents before.",
    ),
    enumerate=source_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=segment_consequence,
    creates=("Span",),
    revises=(),
    requires=(),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current text of every source document.",
)

CLASSIFY_SOURCE_SPANS = ActionSpec(
    name="classify_source_spans",
    title="Tag one source sentence with the role of the component it describes",
    renamed_from=("C2",),
    step=STEP,
    family=READ_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(source=FLEMING, locator="section 3.2, Table 6"),
        Citation(source=FLEMING, locator="p. 60, behaviour of each role"),
    ),
    substitutions=(),
    procedure=(
        "Read the sentence the question names, with the summary of the scope.",
        "Find the primary subject of the sentence: the component that acts, "
        "senses or is acted upon.",
        "Say which role the subject plays in the control structure: "
        "controller, actuator, controlled process or sensor.",
        "Name the behaviour the sentence describes for that role.",
        "Give the reason the sentence supports the role.",
        "Declare each subject as a candidate entity under a handle, with its "
        "kind, and use the handle again for a second tag on the same entity.",
        "Leave the answer empty when the sentence names no component.",
    ),
    enumerate=span_subjects,
    view=READ_FAMILY,
    concepts=("source_span", "entity", "controller", "actuator", "sensor"),
    allowed_extensions=(),
    question=template_path("classify_source_spans"),
    answer=AnswerSchema(content=ClassifySourceSpansAnswer),
    consequence=classification_consequence,
    creates=("Entity",),
    revises=(),
    requires=("segment_sources",),
    gates=(),
    stop_when="The enumerator yields no new subject: every span is classified.",
)

SEED_FROM_TOOL_SCHEMAS = ActionSpec(
    name="seed_from_tool_schemas",
    title="Seed candidate control actions from the agent's tool catalog",
    renamed_from=("C3",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="ours",
    sources=(),
    substitutions=(),
    procedure=(
        "Take each tool of the catalog in turn, when the analysis has one.",
        "Give the tool an element and each of its arguments an element, under "
        "the ids the catalog assigns.",
        "Seed one unconfirmed control action for each tool that is not marked "
        "read-only, with no issuer, so that a later step settles who issues it.",
        "Seed a domain claim for each argument that lists its values or is a boolean.",
        "State only that the capability exists: never that the workflow calls "
        "the tool, who may call it, when a call completes or what it changes.",
    ),
    enumerate=tool_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=seed_consequence,
    creates=("ToolElement", "ControlAction", "Claim"),
    revises=(),
    requires=(),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current schema of every tool.",
)

ASSIGN_RESPONSIBILITIES = ActionSpec(
    name="assign_responsibilities",
    title="Assign the responsibilities that enforce one system constraint",
    renamed_from=("C4",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="transcription",
    sources=(Citation(source=SOURCE, locator="pp. 27-28, responsibilities"),),
    substitutions=(),
    procedure=(
        "Read the system constraint, the system functions, the candidate "
        "entities and the tool seeds.",
        "Name each controller that must act for the system to enforce the constraint.",
        "State what each controller is responsible for as one responsibility "
        "and name the constraints it traces to.",
        "Name the system functions each responsibility serves.",
        "List who holds each responsibility and whether the holder holds it "
        "alone, shares it or stands in as a backup.",
        "Name a holder by an entity already listed. Declare an entity that is "
        "not listed under a handle, with its kind and whether it lies inside "
        "the system boundary.",
    ),
    enumerate=assignment_subjects,
    view=FAMILY,
    concepts=("system_constraint", "system_function", "responsibility", "entity"),
    allowed_extensions=("spans",),
    question=template_path("assign_responsibilities"),
    answer=AnswerSchema(content=AssignResponsibilitiesAnswer),
    consequence=assignment_consequence,
    creates=("Responsibility", "ResponsibilityAllocation", "Entity"),
    revises=("Entity",),
    requires=(
        "derive_system_constraints",
        "identify_system_functions",
        "classify_source_spans",
        "seed_from_tool_schemas",
    ),
    gates=(),
    stop_when="The enumerator yields no new subject: every system constraint "
    "has its responsibilities.",
)

IDENTIFY_RESPONSIBILITY_CONSTRAINTS = ActionSpec(
    name="identify_responsibility_constraints",
    title="Write the constraints that bind one responsibility",
    renamed_from=("C5",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(Citation(source=POH, locator="section 3.3.2"),),
    substitutions=(
        "The thesis gathers the requirements first and assigns them to "
        "controllers afterwards; this action asks for the constraints of one "
        "responsibility at a time.",
    ),
    procedure=(
        "Read the responsibility and the system constraints it traces to.",
        "State each condition the holder's behaviour must meet for the "
        "responsibility to be fulfilled.",
        "Write each condition as something the holder must do or must not do.",
        "Cite the sentences that support each constraint. A constraint that the "
        "responsibility and its system constraints already state, or that you "
        "infer, takes an empty citation: write the constraint, and do not end "
        "the question because no sentence supports it.",
    ),
    enumerate=responsibility_constraint_subjects,
    view=FAMILY,
    concepts=("responsibility", "responsibility_constraint", "system_constraint"),
    allowed_extensions=(),
    question=template_path("identify_responsibility_constraints"),
    answer=AnswerSchema(content=IdentifyResponsibilityConstraintsAnswer),
    consequence=responsibility_constraints_consequence,
    creates=("ResponsibilityConstraint",),
    revises=(),
    requires=("assign_responsibilities",),
    gates=(),
    stop_when="The enumerator yields no new subject: every responsibility has "
    "its constraints.",
)

IDENTIFY_CONTROL_ACTIONS = ActionSpec(
    name="identify_control_actions",
    title="Name the control actions that carry out one responsibility",
    renamed_from=("C6",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="transcription",
    sources=(Citation(source=SOURCE, locator="p. 28, control actions"),),
    substitutions=(),
    procedure=(
        "Read the responsibility, its holder, the control actions it already "
        "issues and the candidates seeded from tools.",
        "List each action the holder must be able to issue to carry out the "
        "responsibility. Name again an action the responsibility already "
        "issues, in the words the view gives it, when the holder still needs "
        "it; add only the actions that the view lacks.",
        "When an action is a seeded candidate, name that tool so the candidate "
        "is confirmed and no second action is created. A tool has one action for "
        "each holder: when another responsibility of the same holder already "
        "issues the action of the tool, name the tool and the responsibility "
        "joins that action.",
        "Say whether each action is discrete or continuous and whether it "
        "stops something.",
        "Cite the sentences that mention the action.",
        "Do not claim that a tool is called, who may call it or what a call "
        "changes: the catalog shows only that the capability exists.",
    ),
    enumerate=action_subjects,
    view=FAMILY,
    concepts=("responsibility", "control_action", "tool_seed", "temporality"),
    allowed_extensions=(),
    question=template_path("identify_control_actions"),
    answer=AnswerSchema(content=IdentifyControlActionsAnswer),
    consequence=actions_consequence,
    creates=("ControlAction",),
    revises=("ControlAction",),
    requires=("assign_responsibilities", "seed_from_tool_schemas"),
    gates=(),
    stop_when="The enumerator yields no new subject: every responsibility has "
    "its control actions.",
)

ALLOCATE_VARIABLES = ActionSpec(
    name="allocate_variables",
    title="Place one system-level variable with the entity that holds it",
    renamed_from=("C7",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(source=THESIS, locator="section 3.2"),
        Citation(source=SOURCE, locator="p. 28, zooming in"),
    ),
    substitutions=(
        "The sources refine the structure by zooming in on each controller; "
        "this action asks, for one variable that the analysis has kept at "
        "system level, which entity holds it.",
    ),
    procedure=(
        "Read the variable and the entities of the control structure.",
        "Decide which entity's state the variable describes, or whose "
        "process model must hold it.",
        "Name that entity.",
        "Answer system when no single entity holds the variable.",
    ),
    enumerate=allocation_subjects,
    view=FAMILY,
    concepts=("variable", "entity", "system_level"),
    allowed_extensions=("spans",),
    question=template_path("allocate_variables"),
    answer=AnswerSchema(content=AllocateVariablesAnswer),
    consequence=allocation_consequence,
    creates=(),
    revises=("Variable",),
    requires=("decompose_variables", "assign_responsibilities"),
    gates=(),
    stop_when="The enumerator yields no new subject: every system-level "
    "variable is placed or kept at system level.",
)

IDENTIFY_BELIEFS = ActionSpec(
    name="identify_beliefs",
    title="Name what the holder of one responsibility must believe in one category",
    renamed_from=("C8",),
    step=STEP,
    family=BELIEF_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(source=SOURCE, locator="p. 46, belief categories"),
        Citation(source=SOURCE, locator="Table 2.2"),
    ),
    substitutions=(
        "The Handbook lists the belief categories as a prompt for a later step; "
        "this action asks them at the control-structure step, once for each "
        "responsibility. It marks the actuator and sensor categories for the "
        "loss-scenario step instead of asking them here (Handbook p. 31).",
    ),
    procedure=(
        "Read the responsibility, the control actions it issues and the "
        "variables of the analysis.",
        "Take the belief category the question names.",
        "Ask what the holder must believe in that category to decide whether "
        "to issue each of its control actions.",
        "Declare each belief under a handle, with the variables it represents.",
        "List the values the holder may believe those variables to take.",
        "Leave the beliefs empty when the category gives the holder nothing "
        "to believe.",
    ),
    enumerate=belief_subjects,
    view=BELIEF_FAMILY,
    concepts=("responsibility", "belief", "belief_category", "variable"),
    allowed_extensions=("spans", "tool_schema"),
    question=template_path("identify_beliefs"),
    answer=AnswerSchema(content=IdentifyBeliefsAnswer),
    consequence=beliefs_consequence,
    creates=("Belief",),
    revises=(),
    requires=(
        "assign_responsibilities",
        "identify_control_actions",
        "decompose_variables",
        "allocate_variables",
        "apply_structure_revisions",
    ),
    gates=(),
    stop_when="The enumerator yields no new subject: every responsibility has "
    "its beliefs in each category that is not marked for a later step.",
)

IDENTIFY_BELIEF_UPDATES = ActionSpec(
    name="identify_belief_updates",
    title="Say what updates one belief and where the information comes from",
    renamed_from=("C9",),
    step=STEP,
    family=BELIEF_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(source=SOURCE, locator="p. 29"),
        Citation(source=SOURCE, locator="Table 2.2"),
    ),
    substitutions=(),
    procedure=(
        "Read the belief, the variables it represents and the information "
        "flows the analysis already holds about them.",
        "Find the information that updates the belief: feedback, an input or "
        "a message the holder receives.",
        "Name the information item as the sentences describe it, the entity "
        "that sends it and the entity that receives it.",
        "Leave the source empty when the sentences do not say where the "
        "information comes from.",
        "Cite the sentences that show the flow.",
        "When the sentences state that nothing updates the belief, answer "
        "stated_absent and cite them.",
        "When the sentences show a flow that updates the belief but say what "
        "it delivers is wrong or not enough, answer demonstrated_inadequate "
        "and cite them.",
        "When the inputs do not let you decide, answer not_assessable; the "
        f"simplest reply is {NOT_ASSESSABLE_REPLY}. Never guess a source.",
    ),
    enumerate=belief_update_subjects,
    view=BELIEF_FAMILY,
    concepts=(
        "belief",
        "belief_update",
        "information_item",
        "information_flow",
        "implementation",
        "confidentiality",
    ),
    allowed_extensions=("tool_schema",),
    question=template_path("identify_belief_updates"),
    answer=AnswerSchema(content=IdentifyBeliefUpdatesAnswer),
    consequence=belief_updates_consequence,
    creates=("InformationItem", "InformationFlow", "BeliefUpdate", "Claim", "Finding"),
    revises=("InformationItem", "InformationFlow", "BeliefUpdate"),
    requires=("identify_beliefs",),
    gates=(),
    stop_when="The enumerator yields no new subject: every belief has its "
    "update, its stated absence or its recorded gap.",
)

TRACE_CONTROL_PATHS = ActionSpec(
    name="trace_control_paths",
    title="Trace one control action from its issuer to what it changes",
    renamed_from=("C11",),
    step=STEP,
    family=BELIEF_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(source=SOURCE, locator="pp. 27-30"),
        Citation(source=THESIS, locator="section 3.4.1, Figure 22"),
    ),
    substitutions=(
        "The sources draw the path of a control action as a link between a "
        "controller and a controlled process. This action asks for one control "
        "action at a time and also asks what the action changes, how long that "
        "takes, whether it can be withdrawn, what information it carries and "
        "which tool of the inventory carries it out.",
    ),
    procedure=(
        "Read the control action, the entities and variables of the analysis "
        "and the tool inventory.",
        "Name the entity that receives the action and, in order, each entity "
        "that relays it on the way. Leave both empty when the sentences do not "
        "say; an empty relay list means the action reaches the recipient "
        "directly.",
        "For each variable the action changes, state what becomes of it. Give "
        "the delay from the decision to the issue of the action, the delay "
        "from the issue to the effect and whether the action can be withdrawn "
        "once issued. Leave a delay empty when the sentences give none.",
        "Choose the binding from the values the question lists: a tool of the "
        "inventory, none_bound or unknown. Bind a tool only when its name, its "
        "description, its arguments (when the view shows them) or the sentences "
        "show that it carries out this action.",
        "List each item of information the action carries to the recipient, "
        "with the variables the item describes.",
        "Cite the sentences that support the reply; leave the citation empty "
        "only for what you infer.",
    ),
    enumerate=path_subjects,
    view=BELIEF_FAMILY,
    concepts=(
        "control_action",
        "control_flow",
        "entity",
        "variable",
        "effect",
        "binding",
        "information_item",
        "information_flow",
        "confidentiality",
    ),
    allowed_extensions=("tool_schema",),
    question=template_path("trace_control_paths"),
    answer=AnswerSchema(content=TraceControlPathsAnswer),
    consequence=path_consequence,
    creates=("ControlFlow", "Claim", "InformationItem", "InformationFlow"),
    revises=(),
    requires=(
        "identify_control_actions",
        "allocate_variables",
        "seed_from_tool_schemas",
    ),
    gates=(),
    stop_when="The enumerator yields no new subject: every confirmed control "
    "action has its path, its effects and its binding.",
    choices=binding_choices,
)

PROFILE_CONTROLLERS = ActionSpec(
    name="profile_controllers",
    title="Fill one row of the profile of one controller",
    renamed_from=("C12",),
    step=STEP,
    family="profile_controllers",
    kind="judgement",
    label="operationalisation",
    sources=(Citation(source=FLEMING, locator="section 3.2, Table 7"),),
    substitutions=(
        "The thesis tabulates each controller in one table. This action asks "
        "one row at a time. It marks the actuator row and the sensor row for a "
        "later action, unless a sentence tagged with that role names the "
        "controller.",
    ),
    procedure=(
        "Read the controller, the entities, the responsibilities it holds and "
        "the control actions, control flows, beliefs and belief updates of "
        "those responsibilities, the variables the beliefs represent with the "
        "values they take, and the control flows the controller receives.",
        "Take the row the question names and list the elements of the "
        "analysis that belong in that row, each by its id.",
        "Answer none when nothing belongs in the row. Name only elements the "
        "analysis holds.",
        "On the row of the control algorithm, name the control flows it "
        "governs and give the rule: the beliefs and inputs it tests and "
        "whether the controller then issues the action, withholds it or asks.",
        "On the row of the alternative controllers, name the entities that "
        "can control instead.",
    ),
    enumerate=profile_subjects,
    view="profile_controllers",
    concepts=(
        "controller",
        "responsibility",
        "control_action",
        "control_flow",
        "belief",
        "belief_update",
        "information_flow",
        "decision_rule",
        "controlled_by",
    ),
    allowed_extensions=("spans",),
    question=template_path("profile_controllers"),
    answer=AnswerSchema(content=ProfileControllersAnswer),
    consequence=profile_consequence,
    creates=("Claim",),
    revises=(),
    requires=(
        "assign_responsibilities",
        "classify_source_spans",
        "identify_belief_updates",
        "trace_control_paths",
    ),
    gates=(),
    stop_when="The enumerator yields no new subject: every row of every "
    "controller is filled or marked for a later action.",
)

ASSESS_BELIEF_UPDATES = ActionSpec(
    name="assess_belief_updates",
    title="Assess what one belief update may establish and how fresh it stays",
    renamed_from=("C13", "assess_source_authority"),
    step=STEP,
    family=BELIEF_FAMILY,
    kind="judgement",
    label="ours",
    sources=(),
    substitutions=(),
    procedure=(
        "Read the belief update, the information flow that feeds the belief, "
        "the item the flow carries and the belief.",
        "Say which variables the update may establish, whether it is "
        "authoritative for them, and whether it measures their state or carries "
        "someone's claim about it. List the conditions that make a conditional "
        "update authoritative.",
        "Give each freshness reading the sentences support: the oldest the "
        "observation may be, whether and how often the information is "
        "refreshed, the events that make it stale, the point where it must "
        "still hold, whether such an event can fall before that point and what "
        "the controller does when one does.",
        "Leave a duration or the list of events empty when the sentences do not "
        "say, and give no reading when they say nothing.",
        "Cite the sentences that support each part; leave the citation empty "
        "only for what you infer.",
    ),
    enumerate=assessment_subjects,
    view=BELIEF_FAMILY,
    concepts=(
        "belief_update",
        "belief",
        "information_flow",
        "information_item",
        "authority",
        "freshness",
        "variable",
    ),
    allowed_extensions=("tool_schema",),
    question=template_path("assess_belief_updates"),
    answer=AnswerSchema(content=AssessBeliefUpdatesAnswer),
    consequence=assessment_consequence,
    creates=("Claim",),
    revises=(),
    requires=("identify_belief_updates",),
    gates=(),
    stop_when="The enumerator yields no new subject: every belief update has "
    "its authority and its freshness readings, or none to give.",
)

STRUCTURE_BUILD_SPECS: tuple[ActionSpec, ...] = (
    SEGMENT_SOURCES,
    CLASSIFY_SOURCE_SPANS,
    SEED_FROM_TOOL_SCHEMAS,
    ASSIGN_RESPONSIBILITIES,
    IDENTIFY_RESPONSIBILITY_CONSTRAINTS,
    IDENTIFY_CONTROL_ACTIONS,
    ALLOCATE_VARIABLES,
    TRACE_CONTROL_PATHS,
)
STRUCTURE_BELIEF_SPECS: tuple[ActionSpec, ...] = (
    IDENTIFY_BELIEFS,
    IDENTIFY_BELIEF_UPDATES,
    PROFILE_CONTROLLERS,
    ASSESS_BELIEF_UPDATES,
)
STRUCTURE_SOURCE_SPECS: tuple[ActionSpec, ...] = (
    SEGMENT_SOURCES,
    CLASSIFY_SOURCE_SPANS,
    SEED_FROM_TOOL_SCHEMAS,
    ASSIGN_RESPONSIBILITIES,
    IDENTIFY_RESPONSIBILITY_CONSTRAINTS,
    IDENTIFY_CONTROL_ACTIONS,
    ALLOCATE_VARIABLES,
    IDENTIFY_BELIEFS,
    IDENTIFY_BELIEF_UPDATES,
    TRACE_CONTROL_PATHS,
    PROFILE_CONTROLLERS,
    ASSESS_BELIEF_UPDATES,
)
"""The specs of the step's sources in their own order; the registry splits them
around the review (`STRUCTURE_BUILD_SPECS` first, `STRUCTURE_BELIEF_SPECS` after)."""
