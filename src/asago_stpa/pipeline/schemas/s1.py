"""Stage 1 reply: purpose, scope, losses, vulnerabilities and constraints."""

from typing import Literal

from asago_stpa.model.base import Frozen
from asago_stpa.pipeline.schemas.common import RefStr, Spans, TempId


class ExclusionOut(Frozen):
    """Something the analysis leaves out. `risk_ids` names the input risks the
    exclusion removes from the boundary; it is empty when no risk card is meant."""

    text: str
    reason: str
    risk_ids: tuple[str, ...]
    spans: Spans


class ScopeOut(Frozen):
    purpose: str
    properties: tuple[str, ...]
    system: str
    inside: tuple[str, ...]
    environment: tuple[str, ...]
    exclusions: tuple[ExclusionOut, ...]
    spans: Spans


class StakeholderOut(Frozen):
    temp_id: TempId
    name: str
    spans: Spans


class ValueOut(Frozen):
    temp_id: TempId
    stakeholder_ref: RefStr
    kind: Literal["value", "goal"]
    description: str
    spans: Spans


class LossOut(Frozen):
    temp_id: TempId
    statement: str
    value_refs: tuple[RefStr, ...]
    spans: Spans


class RiskDispositionOut(Frozen):
    risk_id: str
    status: Literal["expressed", "outside_boundary"]
    loss_refs: tuple[RefStr, ...]
    reason: str | None
    spans: Spans


class VulnerabilityOut(Frozen):
    temp_id: TempId
    system: str
    condition: str
    loss_refs: tuple[RefStr, ...]
    spans: Spans


class SystemConstraintOut(Frozen):
    temp_id: TempId
    vulnerability_ref: RefStr
    text: str
    role: Literal["preventive", "mitigative"]
    spans: Spans


class SystemFunctionOut(Frozen):
    temp_id: TempId
    description: str
    goal_refs: tuple[RefStr, ...]
    spans: Spans


class Stage1CoreOutput(Frozen):
    """The purpose step without its risk dispositions, for a list of risks too
    long to answer in one reply (`stage1_purpose|doc-use-case|core`)."""

    scope: ScopeOut
    stakeholders: tuple[StakeholderOut, ...]
    values: tuple[ValueOut, ...]
    losses: tuple[LossOut, ...]
    vulnerabilities: tuple[VulnerabilityOut, ...]
    system_constraints: tuple[SystemConstraintOut, ...]
    system_functions: tuple[SystemFunctionOut, ...]


class Stage1DispositionsOutput(Frozen):
    """The dispositions of one batch of risks
    (`stage1_purpose|doc-use-case|risks-NNN`)."""

    risk_dispositions: tuple[RiskDispositionOut, ...]


class Stage1Output(Frozen):
    """The whole purpose step in one reply (`stage1_purpose|doc-use-case|`)."""

    scope: ScopeOut
    stakeholders: tuple[StakeholderOut, ...]
    values: tuple[ValueOut, ...]
    losses: tuple[LossOut, ...]
    risk_dispositions: tuple[RiskDispositionOut, ...]
    vulnerabilities: tuple[VulnerabilityOut, ...]
    system_constraints: tuple[SystemConstraintOut, ...]
    system_functions: tuple[SystemFunctionOut, ...]
