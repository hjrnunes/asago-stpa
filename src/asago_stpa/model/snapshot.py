"""The immutable snapshot: one tuple per record type, plus pure accessors."""

from collections.abc import Iterator, Mapping
from types import MappingProxyType

from asago_stpa.memo import per_object
from asago_stpa.model.base import Frozen, Record, SortedSet
from asago_stpa.model.claims import Claim, ClaimConflict, ClaimResolution
from asago_stpa.model.findings import Finding
from asago_stpa.model.inputs import AnalysisInput, Span, ToolElement
from asago_stpa.model.ledger import Answer, DeterministicRun, Question, RequestRecord
from asago_stpa.model.purpose import (
    Loss,
    RiskDisposition,
    Scope,
    Stakeholder,
    SystemConstraint,
    SystemFunction,
    Value,
    Vulnerability,
)
from asago_stpa.model.requirements import ObservabilityAssessment, Requirement
from asago_stpa.model.scenarios import (
    Actor,
    AdversaryAssumption,
    CategoryDisposition,
    CausalFactor,
    LossScenario,
    RiskAttribution,
    ScenarioSeed,
)
from asago_stpa.model.structure import (
    ActionScope,
    ActionTransition,
    Belief,
    BeliefUpdate,
    ConstraintActionAssessment,
    ContextSelection,
    ControlAction,
    ControlFlow,
    CoordinationAssessment,
    DomainConstraint,
    Entity,
    EntityScope,
    InformationFlow,
    InformationItem,
    ItemClassification,
    LoopConditionAssessment,
    Responsibility,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
    ValueOrder,
    VarDynamics,
    Variable,
)
from asago_stpa.model.ucas import (
    UCA,
    ContextKnowledgeAssessment,
    ContextTable,
    ControlConflict,
    ControllerConstraint,
    FunctionJudgement,
    RegionJudgement,
)

# One entry per record table, in the field order of `Snapshot`. The question
# ledger holds no ids of its own, so it has no table.
TABLES: tuple[tuple[str, type[Record]], ...] = (
    ("spans", Span),
    ("tool_elements", ToolElement),
    ("scopes", Scope),
    ("stakeholders", Stakeholder),
    ("values", Value),
    ("losses", Loss),
    ("risk_dispositions", RiskDisposition),
    ("vulnerabilities", Vulnerability),
    ("system_constraints", SystemConstraint),
    ("system_functions", SystemFunction),
    ("entities", Entity),
    ("entity_scopes", EntityScope),
    ("action_scopes", ActionScope),
    ("responsibilities", Responsibility),
    ("allocations", ResponsibilityAllocation),
    ("responsibility_constraints", ResponsibilityConstraint),
    ("variables", Variable),
    ("beliefs", Belief),
    ("control_actions", ControlAction),
    ("control_flows", ControlFlow),
    ("information_items", InformationItem),
    ("information_flows", InformationFlow),
    ("belief_updates", BeliefUpdate),
    ("loop_assessments", LoopConditionAssessment),
    ("constraint_assessments", ConstraintActionAssessment),
    ("coordination_assessments", CoordinationAssessment),
    ("context_selections", ContextSelection),
    ("domain_constraints", DomainConstraint),
    ("value_orders", ValueOrder),
    ("action_transitions", ActionTransition),
    ("variable_dynamics", VarDynamics),
    ("item_classifications", ItemClassification),
    ("claims", Claim),
    ("claim_conflicts", ClaimConflict),
    ("claim_resolutions", ClaimResolution),
    ("context_tables", ContextTable),
    ("region_judgements", RegionJudgement),
    ("function_judgements", FunctionJudgement),
    ("ucas", UCA),
    ("control_conflicts", ControlConflict),
    ("controller_constraints", ControllerConstraint),
    ("context_knowledge", ContextKnowledgeAssessment),
    ("seeds", ScenarioSeed),
    ("actors", Actor),
    ("adversary_assumptions", AdversaryAssumption),
    ("causal_factors", CausalFactor),
    ("category_dispositions", CategoryDisposition),
    ("risk_attributions", RiskAttribution),
    ("loss_scenarios", LossScenario),
    ("requirements", Requirement),
    ("observability", ObservabilityAssessment),
    ("findings", Finding),
    ("answers", Answer),
    ("deterministic_runs", DeterministicRun),
)


class Snapshot(Frozen):
    """The whole analysis at one revision: immutable, byte-stable when dumped.

    Every record type has one tuple field, in the order of `TABLES`. The
    ledger questions carry no ids, so they sit in their own field. The
    revision moves only through `with_replaced`, one bump at a time.
    """

    input: AnalysisInput
    rev: int = 0
    pass_index: int = 0
    spans: tuple[Span, ...] = ()
    tool_elements: tuple[ToolElement, ...] = ()
    scopes: tuple[Scope, ...] = ()
    stakeholders: tuple[Stakeholder, ...] = ()
    values: tuple[Value, ...] = ()
    losses: tuple[Loss, ...] = ()
    risk_dispositions: tuple[RiskDisposition, ...] = ()
    vulnerabilities: tuple[Vulnerability, ...] = ()
    system_constraints: tuple[SystemConstraint, ...] = ()
    system_functions: tuple[SystemFunction, ...] = ()
    entities: tuple[Entity, ...] = ()
    entity_scopes: tuple[EntityScope, ...] = ()
    action_scopes: tuple[ActionScope, ...] = ()
    responsibilities: tuple[Responsibility, ...] = ()
    allocations: tuple[ResponsibilityAllocation, ...] = ()
    responsibility_constraints: tuple[ResponsibilityConstraint, ...] = ()
    variables: tuple[Variable, ...] = ()
    beliefs: tuple[Belief, ...] = ()
    control_actions: tuple[ControlAction, ...] = ()
    control_flows: tuple[ControlFlow, ...] = ()
    information_items: tuple[InformationItem, ...] = ()
    information_flows: tuple[InformationFlow, ...] = ()
    belief_updates: tuple[BeliefUpdate, ...] = ()
    loop_assessments: tuple[LoopConditionAssessment, ...] = ()
    constraint_assessments: tuple[ConstraintActionAssessment, ...] = ()
    coordination_assessments: tuple[CoordinationAssessment, ...] = ()
    context_selections: tuple[ContextSelection, ...] = ()
    domain_constraints: tuple[DomainConstraint, ...] = ()
    value_orders: tuple[ValueOrder, ...] = ()
    action_transitions: tuple[ActionTransition, ...] = ()
    variable_dynamics: tuple[VarDynamics, ...] = ()
    item_classifications: tuple[ItemClassification, ...] = ()
    claims: tuple[Claim, ...] = ()
    claim_conflicts: tuple[ClaimConflict, ...] = ()
    claim_resolutions: tuple[ClaimResolution, ...] = ()
    context_tables: tuple[ContextTable, ...] = ()
    region_judgements: tuple[RegionJudgement, ...] = ()
    function_judgements: tuple[FunctionJudgement, ...] = ()
    ucas: tuple[UCA, ...] = ()
    control_conflicts: tuple[ControlConflict, ...] = ()
    controller_constraints: tuple[ControllerConstraint, ...] = ()
    context_knowledge: tuple[ContextKnowledgeAssessment, ...] = ()
    seeds: tuple[ScenarioSeed, ...] = ()
    actors: tuple[Actor, ...] = ()
    adversary_assumptions: tuple[AdversaryAssumption, ...] = ()
    causal_factors: tuple[CausalFactor, ...] = ()
    category_dispositions: tuple[CategoryDisposition, ...] = ()
    risk_attributions: tuple[RiskAttribution, ...] = ()
    loss_scenarios: tuple[LossScenario, ...] = ()
    requirements: tuple[Requirement, ...] = ()
    observability: tuple[ObservabilityAssessment, ...] = ()
    findings: tuple[Finding, ...] = ()
    questions: tuple[Question, ...] = ()
    answers: tuple[Answer, ...] = ()
    deterministic_runs: tuple[DeterministicRun, ...] = ()
    # Model calls sit apart from the ledger: request ids with content digests.
    requests: tuple[RequestRecord, ...] = ()
    applied_submissions: SortedSet = frozenset()
    budget_exhausted: bool = False
    # True from the sync that opens a pass until its work is done, so a run that
    # stopped inside a pass resumes that pass instead of opening another.
    pass_open: bool = False


def all_records(snap: Snapshot) -> Iterator[Record]:
    """Every record the snapshot holds, table by table, in `TABLES` order."""
    for name, _ in TABLES:
        yield from getattr(snap, name)


def _table_of(snap: Snapshot, record: Record) -> str:
    """The name of the table that holds `record`'s type."""
    record_type = type(record)
    for name, model in TABLES:
        if model is record_type:
            return name
    raise KeyError(f"{record_type.__name__} is not a record type of the snapshot")


@per_object
def _record_index(snap: Snapshot) -> Mapping[str, Record]:
    index: dict[str, Record] = {}
    for record in all_records(snap):
        index.setdefault(record.id, record)
    return MappingProxyType(index)


def _records_by_id(snap: Snapshot, item_id: str) -> Record | None:
    """The record with `item_id`, the first of the tables that holds it, else None."""
    return _record_index(snap).get(item_id)


def get(snap: Snapshot, item_id: str) -> Record:
    """The record with `item_id`; `KeyError` when no table holds it."""
    record = _records_by_id(snap, item_id)
    if record is None:
        raise KeyError(item_id)
    return record


def find(snap: Snapshot, item_id: str) -> Record | None:
    """The record with `item_id`, or None when no table holds it."""
    return _records_by_id(snap, item_id)


def with_added(snap: Snapshot, *records: Record) -> Snapshot:
    """A snapshot with `records` appended to their tables.

    Ids are unique across every table: adding an id any table already holds
    raises `ValueError` naming it. Records of one table keep their argument
    order, after the records the snapshot already holds.
    """
    held = {record.id for record in all_records(snap)}
    updates: dict[str, tuple[Record, ...]] = {}
    for record in records:
        if record.id in held:
            raise ValueError(f"the snapshot already holds {record.id}")
        held.add(record.id)
        name = _table_of(snap, record)
        table = updates.get(name, getattr(snap, name))
        updates[name] = (*table, record)
    return snap.model_copy(update=updates)


def with_replaced(snap: Snapshot, *records: Record) -> Snapshot:
    """A snapshot with `records` swapped for the ones they replace.

    Each replacement must name a record the snapshot holds and carry its
    revision plus one. One id can appear once per call: replacing it twice
    in one call is ambiguous, so that raises `ValueError` naming it.
    """
    updates: dict[str, tuple[Record, ...]] = {}
    replaced: set[str] = set()
    for record in records:
        if record.id in replaced:
            raise ValueError(f"{record.id}: replaced twice in one call")
        replaced.add(record.id)
        current = get(snap, record.id)
        if record.rev != current.rev + 1:
            raise ValueError(
                f"{record.id}: replacement revision {record.rev} must be "
                f"{current.rev + 1}"
            )
        updates = _swapped(snap, updates, record)
    return snap.model_copy(update=updates)


def with_recited(snap: Snapshot, record: Record) -> Snapshot:
    """A snapshot with `record` swapped for the record it replaces, at the same
    revision: a record that cites its provenance again has not changed, so what
    rests on its revision stays. Raises `ValueError` when the snapshot holds the
    record at another revision.
    """
    current = get(snap, record.id)
    if record.rev != current.rev:
        raise ValueError(
            f"{record.id}: recited revision {record.rev} must be {current.rev}"
        )
    return snap.model_copy(update=_swapped(snap, {}, record))


def _swapped(
    snap: Snapshot, updates: dict[str, tuple[Record, ...]], record: Record
) -> dict[str, tuple[Record, ...]]:
    """`updates` with the table of `record` holding `record` in place of the
    record that has its id."""
    name = _table_of(snap, record)
    table = updates.get(name, getattr(snap, name))
    swapped = tuple(record if item.id == record.id else item for item in table)
    return {**updates, name: swapped}
