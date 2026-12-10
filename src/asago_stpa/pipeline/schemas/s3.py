"""Stage 3 replies: process models per controller and the coordination check."""

from typing import Any, Literal

from pydantic import ConfigDict

from asago_stpa.model.base import Duration, Frozen
from asago_stpa.model.structure import BeliefCategory
from asago_stpa.pipeline.schemas.common import EvidenceStatus, RefStr, Spans, TempId

# The most variables one controller may carry.
MAX_VARIABLES = 12


class VariableOut(Frozen):
    temp_id: TempId
    name: str
    domain_values: tuple[str, ...]
    spans: Spans


class BeliefOut(Frozen):
    temp_id: TempId
    variable_ref: RefStr
    responsibility_refs: tuple[RefStr, ...]
    category: BeliefCategory
    spans: Spans


class FreshnessClaimOut(Frozen):
    """One statement of how fresh a belief's information is. A model emits one
    per span that says so, so two spans that disagree yield two claims. The
    fields a span does not state stay null or `unknown`."""

    statement: str
    update_guarantee: Literal["on_change", "polled", "periodic_copy", "none", "unknown"]
    update_interval: Duration | None
    max_observation_age: Duration | None
    spans: Spans


class BeliefUpdateOut(Frozen):
    temp_id: TempId
    belief_ref: RefStr
    flow_ref: RefStr | None
    evidence_status: EvidenceStatus
    mechanism: str
    freshness_claims: tuple[FreshnessClaimOut, ...]
    spans: Spans


class LoopAssessmentOut(Frozen):
    belief_ref: RefStr
    status: Literal["adequate", "missing", "delayed", "unreliable", "unstated"]
    spans: Spans


class ProfileRowOut(Frozen):
    text: str
    evidence_status: EvidenceStatus
    spans: Spans


class ControllerProfileOut(Frozen):
    algorithm: ProfileRowOut
    process_model: ProfileRowOut
    inputs: ProfileRowOut
    outputs: ProfileRowOut


class StateOut(Frozen):
    """The values one variable takes, as a condition or an effect."""

    variable_ref: RefStr
    values: tuple[str, ...]


class DomainConstraintOut(Frozen):
    """A combination of states of two or more variables that cannot occur."""

    forbids: tuple[StateOut, ...]
    reason: str
    spans: Spans


class ValueOrderOut(Frozen):
    """The values of one variable from weakest to strongest on a named scale."""

    variable_ref: RefStr
    ordered_values: tuple[str, ...]
    scale: str
    spans: Spans


class ActionTransitionOut(Frozen):
    """What one control action requires, produces and precedes."""

    action_ref: RefStr
    requires_state: tuple[StateOut, ...]
    produces: tuple[StateOut, ...]
    precedes: tuple[RefStr, ...]
    terminal: bool
    deadline_after: tuple[RefStr, ...]
    spans: Spans


_STRUCTURE_FIELDS = ("domain_constraints", "value_orders", "action_transitions")


def _require_structure(schema: dict[str, Any]) -> None:
    """Send the structure fields to the model as required, while a reply that
    leaves them out still reads as one with none."""
    schema["required"] = sorted({*schema["required"], *_STRUCTURE_FIELDS})


class Stage3ProcessModelOutput(Frozen):
    """`stage3_process_model|<entity_id>|`"""

    model_config = ConfigDict(json_schema_extra=_require_structure)

    variables: tuple[VariableOut, ...]
    beliefs: tuple[BeliefOut, ...]
    belief_updates: tuple[BeliefUpdateOut, ...]
    loop_assessments: tuple[LoopAssessmentOut, ...]
    controller_profile: ControllerProfileOut
    domain_constraints: tuple[DomainConstraintOut, ...] = ()
    value_orders: tuple[ValueOrderOut, ...] = ()
    action_transitions: tuple[ActionTransitionOut, ...] = ()


class CoordinationAssessmentOut(Frozen):
    subject_kind: Literal[
        "shared_responsibility",
        "shared_process_model",
        "multi_process",
    ]
    subject_refs: tuple[RefStr, ...]
    answer: Literal["consistent", "inconsistent", "not_assessable"]
    reason: str
    spans: Spans


class Stage3CoordinationOutput(Frozen):
    """`stage3_coordination|doc-use-case|`"""

    assessments: tuple[CoordinationAssessmentOut, ...]
