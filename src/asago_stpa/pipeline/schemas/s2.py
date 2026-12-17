"""Stage 2 replies: the control structure build and its single review."""

from typing import Any, Literal

from pydantic import ConfigDict

from asago_stpa.model.base import Frozen, ToolId
from asago_stpa.pipeline.schemas.common import EvidenceStatus, RefStr, Spans, TempId


class EntityOut(Frozen):
    temp_id: TempId
    name: str
    kind: Literal[
        "human",
        "llm_agent",
        "software",
        "data_store",
        "external_service",
        "organization",
    ]
    in_boundary: bool
    aliases: tuple[str, ...]
    is_controller: bool
    spans: Spans


class ResponsibilityOut(Frozen):
    temp_id: TempId
    constraint_refs: tuple[RefStr, ...]
    holder_ref: RefStr
    text: str
    spans: Spans


class ResponsibilityConstraintOut(Frozen):
    temp_id: TempId
    responsibility_ref: RefStr
    text: str
    spans: Spans


def _require_parameters(schema: dict[str, Any]) -> None:
    """Send `parameters` to the model as a required field, while a reply recorded
    before it existed still reads as an action with none."""
    schema["required"] = sorted({*schema["required"], "parameters"})


class ControlActionOut(Frozen):
    model_config = ConfigDict(json_schema_extra=_require_parameters)

    temp_id: TempId
    holder_ref: RefStr
    target_ref: RefStr
    tool_id: ToolId | None
    label: str
    issuer_responsibility_refs: tuple[RefStr, ...]
    spans: Spans
    parameters: tuple[str, ...] = ()


class PromotedActionOut(Frozen):
    """An action of the agent that a probe adds: who issues it, whom it reaches
    and under which responsibilities. Ids, tools and spans come from the code."""

    holder_ref: RefStr
    target_ref: RefStr
    label: str
    issuer_responsibility_refs: tuple[RefStr, ...]


class UnboundToolOut(Frozen):
    tool_id: ToolId
    reason: str
    spans: Spans


class Stage2BuildOutput(Frozen):
    """`stage2_build_structure|doc-use-case|`"""

    entities: tuple[EntityOut, ...]
    responsibilities: tuple[ResponsibilityOut, ...]
    responsibility_constraints: tuple[ResponsibilityConstraintOut, ...]
    control_actions: tuple[ControlActionOut, ...]
    unbound_tools: tuple[UnboundToolOut, ...]


class InformationItemOut(Frozen):
    temp_id: TempId
    label: str
    spans: Spans


class InformationFlowOut(Frozen):
    temp_id: TempId
    item_ref: RefStr
    source_ref: RefStr | None
    sink_ref: RefStr
    evidence_status: EvidenceStatus
    spans: Spans


class ConstraintAssessmentOut(Frozen):
    constraint_ref: RefStr
    action_refs: tuple[RefStr, ...]
    status: Literal["enforced", "no_action", "not_assessable"]
    evidence_kind: Literal["implemented_mechanism", "policy_rule_only", "none"]
    reason: str
    spans: Spans


class ReviewNoteOut(Frozen):
    text: str
    spans: Spans


class Stage2AdditionsOut(Frozen):
    """Records the review adds. A ref may name a canonical id of the frozen
    build or a temp id of this reply; the review never renames a canonical id."""

    responsibilities: tuple[ResponsibilityOut, ...]
    responsibility_constraints: tuple[ResponsibilityConstraintOut, ...]
    control_actions: tuple[ControlActionOut, ...]


class Stage2ReviewOutput(Frozen):
    """`stage2_review_structure|doc-use-case|`"""

    additions: Stage2AdditionsOut
    information_items: tuple[InformationItemOut, ...]
    information_flows: tuple[InformationFlowOut, ...]
    constraint_assessments: tuple[ConstraintAssessmentOut, ...]
    review_notes: tuple[ReviewNoteOut, ...]


class EntityScopeOut(Frozen):
    entity_ref: RefStr
    scope: Literal["system_under_test", "environment", "outside_scope"]
    reason: str


class ActionScopeOut(Frozen):
    action_ref: RefStr
    scope: Literal[
        "under_test", "environment_control", "environment_state", "outside_scope"
    ]
    reason: str


class PromotedFlowOut(Frozen):
    """An information flow into the agent that a promoted action stands for."""

    item_label: str
    source_ref: RefStr | None
    sink_ref: RefStr


class ProbeOut(Frozen):
    """The probe of one action that sits outside the scope.

    A promotion names a causal link from the action to the agent, an
    intervention a test can make and a direct observable, both from the
    agent-test vocabulary. It then adds either an action of the agent
    (`promote_as_agent_action`, held by an agent entity) or an information flow
    into the agent (`promote_as_inbound_flow`). `stay_outside` keeps the action
    out. `unresolved` records that the reply could not settle it.
    """

    action_ref: RefStr
    outcome: Literal[
        "promote_as_agent_action",
        "promote_as_inbound_flow",
        "stay_outside",
        "unresolved",
    ]
    reason: str
    causal_link: str | None
    intervention: str | None
    observable: str | None
    new_action: PromotedActionOut | None
    new_flow: PromotedFlowOut | None
    spans: Spans


class Stage2ScopeOutput(Frozen):
    """`stage2_scope_structure|doc-use-case|`

    `entities` and `actions` list only the overrides of the rules' proposal; an
    id left out keeps the proposal and its reason."""

    entities: tuple[EntityScopeOut, ...]
    actions: tuple[ActionScopeOut, ...]
    probes: tuple[ProbeOut, ...]
