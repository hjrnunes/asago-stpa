"""The control-structure actions that read the sources and name what the
controllers hold: source spans, candidate entities, tool seeds,
responsibilities, their constraints, control actions, the allocation of
variables, beliefs and the updates of those beliefs.

Each action is one `ActionSpec`, built as in the define_purpose module: its
data, an enumerator that yields the questions it asks and a consequence that
turns a reply into a delta. A consequence numbers the records it creates `n1`,
`n2`, ... and cites the answer or run that produced them under the reserved ref
`n0`; `apply` allocates the canonical ids and swaps them in. The two
deterministic actions keep the ids `TL-n` and `TA-n` that the tool catalog
gives its elements.
"""

import re
from collections.abc import Iterable
from typing import Literal, Self, get_args

from pydantic import Field, model_validator

from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.inputs.spans import segment
from asago_stpa.inputs.tools import seed_from_tool_schemas, tool_elements
from asago_stpa.logic.judgements import with_handles
from asago_stpa.method.common import (
    RUN_REF,
    added,
    collection,
    deps,
    documents,
    evidence,
    next_handles,
    numbered,
    per_record,
    provenance,
    revision_of,
    template_path,
)
from asago_stpa.method.replies import AnswerSchema, Handle, HandleOr
from asago_stpa.method.spec import ActionSpec, Citation, Subject
from asago_stpa.model.base import (
    ConstraintId,
    ElementRef,
    EntityId,
    Frozen,
    FunctionId,
    Placeholder,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SpanId,
    ToolId,
    VarId,
)
from asago_stpa.model.claims import (
    Claim,
    ClaimScope,
    ConfidentialityValue,
    ImplementationValue,
    NotAssessableValue,
)
from asago_stpa.model.inputs import ToolElement
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import (
    Belief,
    BeliefCategory,
    BeliefUpdate,
    ControlAction,
    Entity,
    InformationFlow,
    InformationItem,
    Responsibility,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
)

SOURCE = "STPA Handbook"
THESIS = "Thomas thesis"
FLEMING = "Fleming thesis"
POH = "Poh thesis"
STEP = "model_control_structure"
READ_FAMILY = "read_sources"
FAMILY = "assign_responsibilities"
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
    """Raise when two of `handles` are the same."""
    declared = list(handles)
    if len(set(declared)) != len(declared):
        raise ValueError(f"{what} is declared twice")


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
        if not {tag.entity for tag in self.tags} <= set(declared):
            raise ValueError("a tag names an entity the reply does not declare")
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

    One handle space covers the responsibilities and the new entities.
    """

    kind: Literal["answer"]
    responsibilities: tuple[ResponsibilityItem, ...]
    entities: tuple[NewEntity, ...]

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        handles = (
            *(item.handle for item in self.responsibilities),
            *(entity.handle for entity in self.entities),
        )
        _require_distinct(handles, "a handle")
        declared = {entity.handle for entity in self.entities}
        named = {
            holder.entity
            for item in self.responsibilities
            for holder in item.holders
            if _HANDLE.fullmatch(holder.entity)
        }
        if not named <= declared:
            raise ValueError("a holder names an entity the reply does not declare")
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
    """What updates one belief: a flow the sentences show, a flow they state is
    absent, or nothing the inputs let anyone assess.

    A reply that names a flow gives its item and sink and cites the sentences. It
    leaves `source` empty when they do not say where the information comes from.
    """

    kind: Literal["answer"]
    status: Literal["evidenced", "stated_absent", "not_assessable"]
    source: ElementRef | None = None
    item: str | None = None
    sink: ElementRef | None = None
    spans: tuple[SpanId, ...] = ()

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        if self.status == "not_assessable":
            problem = _unassessed_problem(self)
        else:
            problem = _flow_problem(self)
        if problem:
            raise ValueError(problem)
        return self


def _flow_problem(answer: IdentifyBeliefUpdatesAnswer) -> str | None:
    """What a reply that names a flow leaves out, or None."""
    if not (answer.item or "").strip():
        return f"a {answer.status} reply names the information item"
    if answer.sink is None:
        return f"a {answer.status} reply names the sink"
    if not answer.spans:
        return f"a {answer.status} reply cites the sentences that say so"
    return None


def _unassessed_problem(answer: IdentifyBeliefUpdatesAnswer) -> str | None:
    """A reply that cannot assess the update names no flow."""
    if answer.source or answer.item or answer.sink or answer.spans:
        return "a not_assessable reply names no source, item, sink or sentence"
    return None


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
    """One subject per system constraint. It reads the functions, the entities
    and the tool elements, so a new one reopens it."""
    return _asked(
        snap,
        snap.system_constraints,
        collection("system_functions", snap.system_functions),
        collection("entities", snap.entities),
        collection("tool_elements", snap.tool_elements),
    )


def responsibility_constraint_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per responsibility."""
    return per_record(snap, snap.responsibilities)


def action_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per responsibility. It reads the actions held, so a new or
    confirmed action reopens it."""
    return _asked(
        snap,
        snap.responsibilities,
        collection("control_actions", snap.control_actions),
    )


def allocation_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per variable that stands at system level; it reads the
    entities, so a new one reopens it."""
    return _asked(
        snap,
        (variable for variable in snap.variables if variable.subject == "system"),
        collection("entities", snap.entities),
    )


def _held_actions(snap: Snapshot, responsibility: Responsibility) -> tuple[str, str]:
    """The control actions the responsibility issues, as one collection read."""
    issued = (a for a in snap.control_actions if a.issuer == responsibility.id)
    return collection("control_actions", issued)


def _belief_questions(
    snap: Snapshot, responsibility: Responsibility, variables: tuple[str, str]
) -> tuple[Subject, ...]:
    """One subject per belief category for the responsibility. Every category
    reads what the responsibility reads."""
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
    the variables, so a new action or variable reopens it."""
    variables = collection("variables", snap.variables)
    return tuple(
        subject
        for responsibility in snap.responsibilities
        for subject in _belief_questions(snap, responsibility, variables)
    )


def _candidate_flows(snap: Snapshot, belief: Belief) -> tuple[InformationFlow, ...]:
    """The flows held that carry information about a variable the belief
    represents."""
    carried = {
        item.id
        for item in snap.information_items
        if not set(item.describes).isdisjoint(belief.represents)
    }
    return tuple(flow for flow in snap.information_flows if flow.item in carried)


def belief_update_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per belief. It reads the candidate flows, so a new flow about
    the variables the belief represents reopens it."""
    return tuple(
        Subject(
            key=belief.id,
            subjects=(belief.id,),
            deps=deps(
                snap,
                (belief,),
                (collection("information_flows", _candidate_flows(snap, belief)),),
            ),
        )
        for belief in snap.beliefs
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


def _allocations(
    answer: AssignResponsibilitiesAnswer, origin: tuple[ProvenanceRef, ...]
) -> tuple[ResponsibilityAllocation, ...]:
    """One allocation per holder, filed under handles after the highest the
    reply declares."""
    held = [
        (item.handle, holder)
        for item in answer.responsibilities
        for holder in item.holders
    ]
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
    snap: Snapshot, answer: AssignResponsibilitiesAnswer
) -> tuple[Edit, ...]:
    """A holder confirms the candidate entity it names, once however many
    holders name it."""
    named = {
        holder.entity for item in answer.responsibilities for holder in item.holders
    }
    return tuple(
        edit
        for entity in snap.entities
        if entity.id in named
        for edit in revision_of(entity, (("confirmed", True),))
    )


def assignment_consequence(
    snap: Snapshot, subject: Subject, answer: AssignResponsibilitiesAnswer
) -> CandidateDelta:
    origin = provenance(snap, subject)
    return CandidateDelta(
        new=added(
            (
                *(_entity_of(item, origin) for item in answer.entities),
                *(_responsibility(item, origin) for item in answer.responsibilities),
                *_allocations(answer, origin),
            )
        ),
        edits=_confirmations(snap, answer),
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
    """The edit that gives the candidate its issuer and the two fields the
    catalog leaves neutral."""
    return revision_of(
        candidate,
        (
            ("issuer", issuer),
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
        issuer=issuer,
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


def actions_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyControlActionsAnswer
) -> CandidateDelta:
    """An item that names a tool with an unconfirmed seed confirms that seed,
    giving it the responsibility as issuer; it creates no record. Any other item
    creates an action that cites the tool it names, if it names one."""
    origin = provenance(snap, subject)
    confirmed = _confirmed_by(answer.actions, _candidates(snap))
    edits = tuple(
        edit
        for item in answer.actions
        if item.handle in confirmed
        for edit in _confirmation(confirmed[item.handle], item, subject.key)
    )
    created = (
        _new_action(item, subject.key, origin)
        for item in answer.actions
        if item.handle not in confirmed
    )
    return CandidateDelta(new=added(created), edits=edits)


def allocation_consequence(
    snap: Snapshot, subject: Subject, answer: AllocateVariablesAnswer
) -> CandidateDelta:
    """The variable moves to the entity named; naming `system` leaves it."""
    variable = next(v for v in snap.variables if v.id == subject.key)
    return CandidateDelta(edits=revision_of(variable, (("subject", answer.subject),)))


def beliefs_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyBeliefsAnswer
) -> CandidateDelta:
    """Each belief belongs to the responsibility asked about and takes the
    category of the question. The reply cites no sentence, so the model's
    inference grounds the belief. A belief holds no values: they stay in the
    answer."""
    origin = provenance(snap, subject)
    category = subject.scope.removeprefix(CATEGORY_PREFIX)

    def build(item: BeliefItem) -> Belief:
        return Belief(
            id=item.handle,
            holder=subject.key,
            represents=item.represents,
            category=category,
            basis="inference",
            derived_from=origin,
        )

    return CandidateDelta(new=added(build(item) for item in answer.beliefs))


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


def _flow_claims(
    answer: IdentifyBeliefUpdatesAnswer, origin: tuple[ProvenanceRef, ...]
) -> tuple[Claim, ...]:
    """The implementation claim on the flow: evidenced or stated absent, as the
    reply says. A flow the sentences show also gets a confidentiality claim: the
    sink may read the item. No information moves in a flow stated absent."""
    handles = next_handles((ITEM, FLOW, UPDATE), 2)
    implementation = _stated(
        handles[0],
        answer.spans,
        origin,
        subject=FLOW,
        attribute="implementation",
        scope=_scoped(FLOW),
        value=ImplementationValue(kind="implementation", implementation=answer.status),
    )
    if answer.status != "evidenced":
        return (implementation,)
    readable = _stated(
        handles[1],
        answer.spans,
        origin,
        subject=ITEM,
        attribute="confidentiality",
        scope=_scoped(answer.sink),
        value=ConfidentialityValue(kind="confidentiality", level="may_read"),
    )
    return (implementation, readable)


def _unassessed_claim(belief: Belief, origin: tuple[ProvenanceRef, ...]) -> Claim:
    """No flow exists to carry the claim, so the belief itself does. The claim
    cites nothing: the inputs say nothing about what updates the belief."""
    (handle,) = next_handles((), 1)
    return _stated(
        handle,
        (),
        origin,
        subject=belief.id,
        attribute="implementation",
        scope=_scoped(belief.id),
        value=NotAssessableValue(kind="not_assessable", missing_input=UNASSESSED_INPUT),
    )


def belief_updates_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyBeliefUpdatesAnswer
) -> CandidateDelta:
    """A flow the sentences show, or state is absent, gives an item, a flow, an
    update and an implementation claim. An update that cannot be assessed gives
    one claim and no record."""
    origin = provenance(snap, subject)
    belief = next(b for b in snap.beliefs if b.id == subject.key)
    if answer.status == "not_assessable":
        return CandidateDelta(claims=(_unassessed_claim(belief, origin),))
    return CandidateDelta(
        new=added(_flow_records(belief, answer, origin)),
        claims=_flow_claims(answer, origin),
    )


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
        "Cite the sentences that support each constraint; leave the citation "
        "empty only for a constraint you infer.",
    ),
    enumerate=responsibility_constraint_subjects,
    view=FAMILY,
    concepts=("responsibility", "responsibility_constraint", "system_constraint"),
    allowed_extensions=("spans",),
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
        "Read the responsibility and the control actions the analysis already "
        "holds, among them the candidates seeded from tools.",
        "List each action the holder must be able to issue to carry out the "
        "responsibility.",
        "When an action is a seeded candidate, name that tool so the candidate "
        "is confirmed and no second action is created.",
        "Say whether each action is discrete or continuous and whether it "
        "stops something.",
        "Cite the sentences that mention the action.",
        "Do not claim that a tool is called, who may call it or what a call "
        "changes: the catalog shows only that the capability exists.",
    ),
    enumerate=action_subjects,
    view=FAMILY,
    concepts=("responsibility", "control_action", "tool_seed", "temporality"),
    allowed_extensions=("spans",),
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
        "When the inputs do not let you decide, answer not_assessable and name "
        "nothing: never guess a source.",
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
    allowed_extensions=("spans", "tool_schema"),
    question=template_path("identify_belief_updates"),
    answer=AnswerSchema(content=IdentifyBeliefUpdatesAnswer),
    consequence=belief_updates_consequence,
    creates=("InformationItem", "InformationFlow", "BeliefUpdate", "Claim"),
    revises=(),
    requires=("identify_beliefs",),
    gates=(),
    stop_when="The enumerator yields no new subject: every belief has its "
    "update, its stated absence or its recorded gap.",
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
)
