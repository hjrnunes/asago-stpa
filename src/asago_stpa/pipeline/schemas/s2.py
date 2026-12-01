"""Stage 2 replies: the control structure build and its single review."""

from typing import Literal

from asago_stpa.model.base import Frozen, ToolId
from asago_stpa.pipeline.schemas.common import EvidenceStatus, RefStr, Spans, TempId


class EntityOut(Frozen):
    temp_id: TempId
    name: str
    kind: Literal["human", "llm_agent", "software", "data_store", "external_service"]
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


class ControlActionOut(Frozen):
    temp_id: TempId
    holder_ref: RefStr
    target_ref: RefStr
    tool_id: ToolId | None
    label: str
    issuer_responsibility_refs: tuple[RefStr, ...]
    spans: Spans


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
