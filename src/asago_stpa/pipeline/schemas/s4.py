"""Stage 4 replies: context variable selection and the action judgement."""

from typing import Literal

from asago_stpa.model.base import Frozen
from asago_stpa.model.ucas import UcaType
from asago_stpa.pipeline.schemas.common import RefStr, Spans

# Context table limits.
MAX_CONTEXT_VARS = 5
MAX_TABLE_ROWS = 64


class Stage4ContextSelection(Frozen):
    """`stage4_select_context|<ca_id>|`"""

    action_ref: RefStr
    variable_refs: tuple[RefStr, ...]
    rationale: str


class ContextConditionOut(Frozen):
    variable_ref: RefStr
    values: tuple[str, ...]


class TimingOut(Frozen):
    """`reference_ref` is None when the sources name no reference event."""

    reference_ref: RefStr | None
    relation: Literal["before", "after", "within", "later_than", "out_of_order_with"]
    bound: str | None
    bound_status: Literal["specified", "unresolved"]


class DurationOut(Frozen):
    reference_ref: RefStr | None
    relation: Literal["stopped_before", "continued_after"]
    bound: str | None
    bound_status: Literal["specified", "unresolved"]


class RegionOut(Frozen):
    """One region of the context table judged for one UCA type."""

    uca_type: UcaType
    context: tuple[ContextConditionOut, ...]
    parameter: Literal["excessive", "insufficient", "wrong_direction"] | None
    parameter_name: str | None
    timing: TimingOut | None
    duration: DurationOut | None
    verdict: Literal["hazardous", "excluded", "unresolved"]
    vulnerability_refs: tuple[RefStr, ...]
    unconditional: bool
    unconditional_reason: str | None
    rationale: str
    spans: Spans


class FunctionNeedOut(Frozen):
    context: tuple[ContextConditionOut, ...]
    function_refs: tuple[RefStr, ...]
    verdict: Literal["needed", "not_needed", "unresolved"]
    rationale: str


class Stage4ActionJudgement(Frozen):
    """`stage4_judge_action|<ca_id>|`: all seven UCA types in one reply."""

    action_ref: RefStr
    regions: tuple[RegionOut, ...]
    function_needs: tuple[FunctionNeedOut, ...]
