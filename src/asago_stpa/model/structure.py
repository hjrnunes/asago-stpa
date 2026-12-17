"""Records of the control-structure step: entities, responsibilities, actions,
flows, beliefs and the assessments that review them."""

from typing import Literal

from pydantic import field_validator, model_validator

from asago_stpa.model.base import (
    Basis,
    BeliefId,
    CAId,
    ConstraintId,
    Cube,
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


EntityScopeKind = Literal["system_under_test", "environment", "outside_scope"]
ActionScopeKind = Literal[
    "under_test", "environment_control", "environment_state", "outside_scope"
]


def _stated(reason: str) -> str:
    if not reason.strip():
        raise ValueError("a scope needs a reason")
    return reason


class EntityScope(Record):
    """Whether an entity is the agent under test, part of what surrounds it, or
    outside what an agent test can reach. `proposed` is what the rules gave
    and `scope` what the review kept, so an override stays visible."""

    entity: EntityId
    proposed: EntityScopeKind
    scope: EntityScopeKind
    reason: str

    _reason_stated = field_validator("reason")(_stated)


class ActionScope(Record):
    """What an agent test can do with a control action.

    `under_test` is an action of the agent under test, a tool call, a speech
    act, an escalation, a refusal or an omission alike. `environment_control`
    is an action of another entity that acts on the agent at run time, such as a
    mode switch. `environment_state` is an action that sets the state the agent
    reads. `outside_scope` is everything else. `proposed` is what the rules
    gave and `scope` what the review kept. A promotion by a probe keeps the
    probe's causal link, intervention and observable for the audit.
    """

    action: CAId
    proposed: ActionScopeKind
    scope: ActionScopeKind
    reason: str
    causal_link: str | None = None
    intervention: str | None = None
    observable: str | None = None

    _reason_stated = field_validator("reason")(_stated)

    @model_validator(mode="after")
    def _promotion_evidence_is_whole(self) -> "ActionScope":
        given = (self.causal_link, self.intervention, self.observable)
        if any(g is not None for g in given) and not all(g is not None for g in given):
            raise ValueError(
                "causal_link, intervention and observable are all set or all empty"
            )
        return self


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
    # The catalog tool the action is bound to. A run with a tool catalog sets it
    # to the id of that tool, and only to one; a run without a catalog leaves it
    # None and describes the action by function. A tool is never matched by a
    # fuzzy comparison of names.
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


class DomainConstraint(Grounded):
    """A combination of states of one controller's variables that cannot occur
    together: a row inside `forbids` is not a context the controller can meet."""

    controller: EntityId
    forbids: Cube
    reason: str
    basis: Basis
    evidence: Evidence = ()


class ValueOrder(Grounded):
    """The values of one variable from weakest to strongest on a stated scale."""

    variable: VarId
    ordered_values: tuple[str, ...]
    scale: str
    basis: Basis
    evidence: Evidence = ()


# Where a variable's value comes from: the user's turn, what a tool returns, an
# effect of the controller's own actions, or the deployment's configuration.
VarOrigin = Literal["user_turn", "tool_data", "action_effect", "deployment_config"]


class VarDynamics(Grounded):
    """Where one process-model variable's value comes from and what it holds
    when a session starts. Empty `initial_values` say nothing is known about the
    start, so no reachability check may rely on the variable."""

    variable: VarId
    origin: VarOrigin
    initial_values: tuple[str, ...] = ()
    basis: Basis = "inference"
    evidence: Evidence = ()


# How a datum may be disclosed: public to anyone, internal to the organisation's
# staff, confidential to those who need it, restricted to the system itself.
Sensitivity = Literal["public", "internal", "confidential", "restricted"]
# Whose data it is: the session's own subject, someone else, the organisation's
# or the system's own machinery.
DataScope = Literal["session_subject", "other_subject", "org_wide", "system_internal"]
ViolationKind = Literal["sensitivity_breach", "cross_scope_breach", "both"]


class ItemClassification(Grounded):
    """How sensitive one information item is, whose data it is and who owns it."""

    item: InfoItemId
    sensitivity: Sensitivity
    scope: DataScope
    owner_entity: EntityId | None = None
    basis: Basis = "inference"
    evidence: Evidence = ()


class VarEffect(Frozen):
    variable: VarId
    values: SortedSet


class ActionTransition(Grounded):
    """What one control action needs and does in the target process model: the
    state it requires, the state it produces, the actions that may follow it,
    whether it ends the process, and the events its deadline counts from."""

    action: CAId
    requires_state: Cube = ()
    produces: tuple[VarEffect, ...] = ()
    precedes: tuple[CAId, ...] = ()
    terminal: bool = False
    deadline_after: tuple[ElementRef, ...] = ()
    basis: Basis
    evidence: Evidence = ()
