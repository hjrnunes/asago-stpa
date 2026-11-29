"""Records of the control-structure step: entities, responsibilities, actions,
flows, beliefs and the assessments that review them."""

from typing import Literal

from asago_stpa.model.base import (
    Basis,
    BeliefId,
    CAId,
    ConstraintId,
    ElementRef,
    EntityId,
    Frozen,
    FunctionId,
    InfoFlowId,
    InfoItemId,
    Placeholder,
    Record,
    RespId,
    Role,
    SortedSet,
    ToolArgId,
    ToolId,
    VarId,
)
from asago_stpa.model.purpose import Evidence, Grounded

# What a controller can believe: the STPA Handbook's process-model categories,
# plus the actuator and sensor categories.
BeliefCategory = Literal[
    "current_states_and_modes",
    "previous_states",
    "capabilities",
    "dynamic_behaviour",
    "previous_actions",
    "predictions",
    "other_processes",
    "other_controllers",
    "actuators",
    "sensors",
]


class Entity(Grounded):
    name: str
    kind: Literal[
        "human",
        "llm_agent",
        "software",
        "external_service",
        "data_store",
        "organization",
    ]
    in_boundary: bool
    role: Role
    basis: Basis
    evidence: Evidence = ()
    # False marks a candidate that a later step has yet to confirm.
    confirmed: bool = True


class Responsibility(Grounded):
    """What a controller must do. Who holds it is a separate allocation."""

    statement: str
    traces_to: tuple[ConstraintId, ...]
    serves: tuple[FunctionId, ...]
    role: Role
    basis: Basis
    evidence: Evidence = ()


class ResponsibilityAllocation(Grounded):
    responsibility: RespId
    holder: EntityId
    share: Literal["sole", "shared", "backup"]
    basis: Basis
    evidence: Evidence = ()


class ResponsibilityConstraint(Grounded):
    responsibility: RespId
    statement: str
    basis: Basis
    evidence: Evidence = ()


class Variable(Grounded):
    subject: EntityId | Literal["system"]
    name: str
    computed_from_variables: tuple[VarId, ...]
    temporal_scope: str | None = None
    basis: Basis
    evidence: Evidence = ()


class Belief(Grounded):
    holder: RespId
    represents: tuple[VarId, ...]
    category: BeliefCategory
    basis: Basis
    evidence: Evidence = ()


class Param(Frozen):
    name: str
    tool_arg: ToolArgId | None


class ControlAction(Grounded):
    # Empty until a later step resolves which responsibilities issue the action;
    # first-seen order. The responsibilities that name the same tool for one
    # holder share one action, so every issuer of an action has the same holder.
    issuers: tuple[RespId, ...]
    label: str
    params: tuple[Param, ...]
    temporality: Literal["discrete", "continuous"]
    is_stop_command: bool
    role: Role
    basis: Basis
    evidence: Evidence = ()
    # False marks a candidate, such as one seeded from a tool.
    confirmed: bool = True
    seeded_from: ToolId | None = None


class ControlFlow(Grounded):
    action: CAId
    recipient: ElementRef | Placeholder
    via: tuple[EntityId, ...] | Placeholder
    role: Role
    basis: Basis
    evidence: Evidence = ()


class InformationItem(Record):
    label: str
    describes: tuple[VarId, ...]


class InformationFlow(Grounded):
    item: InfoItemId
    source: ElementRef | Placeholder
    sink: ElementRef
    role: Role
    basis: Basis
    evidence: Evidence = ()


class BeliefUpdate(Record):
    flow: InfoFlowId
    belief: BeliefId


class BeliefCondition(Frozen):
    belief: BeliefId
    values: SortedSet


class InputCondition(Frozen):
    flow: InfoFlowId
    state: Literal["received", "not_received", "contains"]
    label: str | None


class DecisionCondition(Frozen):
    beliefs: tuple[BeliefCondition, ...]
    inputs: tuple[InputCondition, ...]


class LoopConditionAssessment(Record):
    variable: VarId
    condition: Literal["goal", "action", "model", "observability"]
    satisfied_by: tuple[ElementRef, ...]
    status: Literal["satisfied", "not_satisfied", "not_assessable"]
    evidence: Evidence = ()


class ConstraintActionAssessment(Record):
    constraint: ConstraintId
    actions: tuple[CAId, ...]
    status: Literal["enforced", "no_action", "not_assessable"]
    reason: str
    evidence: Evidence = ()


class CoordinationAssessment(Record):
    subject_kind: Literal[
        "action_function_vulnerability",
        "shared_responsibility",
        "shared_process_model",
        "multi_process",
    ]
    subjects: tuple[ElementRef, ...]
    answer: Literal["consistent", "inconsistent", "not_assessable"]
    reason: str
    evidence: Evidence = ()


class ContextSelection(Record):
    action: CAId
    variables: tuple[VarId, ...]
