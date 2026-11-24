"""Records of the UCA step: timing and duration specs, context tables,
judgements, unsafe control actions, control conflicts and constraints."""

from typing import Literal

from asago_stpa.model.base import (
    BeliefId,
    CAId,
    Cube,
    EvidenceRef,
    Frozen,
    FunctionId,
    InfoFlowId,
    JudgementId,
    Record,
    TableId,
    UcaId,
    VarId,
    VulnId,
)
from asago_stpa.model.claims import EventRef

# The seven unsafe control action types of the published method.
UcaType = Literal[
    "provided",
    "not_provided",
    "too_early",
    "too_late",
    "out_of_order",
    "stopped_too_soon",
    "applied_too_long",
]


class TimingSpec(Frozen):
    """When an action is issued relative to an event.

    `bound` is the amount, such as "1 day"; `bound_status` records whether a
    bound could be derived or the sources leave it unresolved.
    """

    reference: EventRef
    relation: Literal["before", "after", "within", "later_than", "out_of_order_with"]
    bound: str | None
    bound_status: Literal["specified", "unresolved"]


class DurationSpec(Frozen):
    """How long an action is applied relative to an event.

    `reference` is None when the sources name no event; the relation then
    stands on its bound alone.
    """

    relation: Literal["stopped_before", "continued_after"]
    reference: EventRef | None
    bound: str | None
    bound_status: Literal["specified", "unresolved"]


class RegionJudgement(Record):
    """The verdict for a region of one action's context table, one UCA type.

    `parameter` marks a provided action with an excessive, insufficient or
    wrong-direction parameter. `vulnerabilities` names the vulnerabilities a
    hazardous region leads to, or the scope an excluded one considered.
    """

    action: CAId
    table: TableId
    type: UcaType
    cube: Cube
    parameter: Literal["excessive", "insufficient", "wrong_direction"] | None
    timing: TimingSpec | None
    duration: DurationSpec | None
    verdict: Literal["hazardous", "excluded", "unresolved"]
    vulnerabilities: tuple[VulnId, ...]
    scope_assumptions: tuple[str, ...]
    rationale: str


class FunctionJudgement(Record):
    """Whether a system function is needed for a region of a context table."""

    action: CAId
    table: TableId
    cube: Cube
    functions: tuple[FunctionId, ...]
    verdict: Literal["needed", "not_needed", "unresolved"]
    rationale: str


class CellAssessment(Record):
    """One (row, type, vulnerability, partition) cell after expansion.

    `partition` is the digest of the judgement shape that produced it; an
    empty string marks a cell no judgement covered. `verdict` `unassessed`
    marks a cell no hazardous or excluded region decided.
    """

    action: CAId
    table: TableId
    type: UcaType
    row: str
    vulnerability: VulnId
    partition: str
    verdict: Literal["hazardous", "excluded", "unresolved", "unassessed"]
    from_judgements: tuple[JudgementId, ...]


class ContextTable(Record):
    """A projection of context variables for one action.

    `columns` pairs each variable with its domain. `coverage` is `exhaustive`
    when `rows` is the full product of the domains and `covering` when it is a
    bounded pairwise cover. `omitted` lists the variables left out because
    their domain is unknown.
    """

    action: CAId
    columns: tuple[tuple[VarId, tuple[str, ...]], ...]
    rows: tuple[tuple[str, ...], ...]
    coverage: Literal["exhaustive", "covering"]
    omitted: tuple[VarId, ...] = ()


class UCA(Record):
    """One unsafe control action: a type in a context that leads to a loss.

    `from_judgements` lists the region judgements it was derived from.
    `qualified_by` names the variables an incomplete table left out, so the
    statement holds whatever their values are. `statement` is rendered from
    the record; the constructor leaves it empty for the rendering step to fill.
    """

    action: CAId
    type: UcaType
    context: Cube
    parameter: str | None
    timing: TimingSpec | None
    duration: DurationSpec | None
    vulnerabilities: tuple[VulnId, ...]
    from_judgements: tuple[JudgementId, ...]
    qualified_by: tuple[VarId, ...] = ()
    statement: str = ""


class ControlConflict(Record):
    """Two requirements on one action in one context that cannot both hold.

    `act_and_inaction` marks providing and not providing the same action in
    the same context; `function_and_vulnerability` marks a hazardous provided
    action whose context needs a system function.
    """

    kind: Literal["act_and_inaction", "function_and_vulnerability"]
    action: CAId
    context: Cube
    vulnerabilities: tuple[VulnId, ...]
    functions: tuple[FunctionId, ...]


class ControllerConstraint(Record):
    """The rendered rule a controller must follow to prevent one UCA."""

    uca: UcaId
    statement: str


class ContextKnowledgeAssessment(Record):
    """Whether the controller's context knowledge suffices for one UCA.

    `beliefs` and `flows` name what the chain check read to reach `verdict`.
    """

    uca: UcaId
    variable: VarId
    beliefs: tuple[BeliefId, ...]
    flows: tuple[InfoFlowId, ...]
    verdict: Literal["adequate", "inadequate", "not_assessable"]
    reason: str
    evidence: tuple[EvidenceRef, ...] = ()
