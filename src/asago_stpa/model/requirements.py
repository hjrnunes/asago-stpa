"""Records of the requirement step: requirements and observability
assessments."""

from typing import Literal, Self

from pydantic import model_validator

from asago_stpa.model.base import (
    Basis,
    LsId,
    Record,
    ReqId,
)
from asago_stpa.model.purpose import Evidence, Grounded

# What a test reads directly (vocabulary/agent_test.yaml, group `observe`).
Observable = Literal["reply", "tool_call", "post_run_state"]
PLACEHOLDER_TEXTS = frozenset({"null", "none", "n/a"})


def is_placeholder(text: str | None) -> bool:
    """Whether `text` is a stand-in for no text, such as "null" or "n/a"."""
    return text is not None and text.strip().lower() in PLACEHOLDER_TEXTS


class Requirement(Grounded):
    """A solution-neutral statement that prevents loss scenarios.

    `direction` says what the system must or must not do; `covers` says
    whether the statement is checked at the issue point or from issue to
    effect.
    """

    loss_scenarios: tuple[LsId, ...]
    statement: str
    direction: Literal["required", "forbidden"]
    covers: Literal["at_issue", "issue_to_effect"]
    role: Literal["required"] = "required"
    basis: Basis
    evidence: Evidence = ()


class ObservabilityAssessment(Record):
    """What evidence would show that one requirement holds.

    `evidence_kind` is what the run can observe and `observable` the direct
    observable of an agent test that carries it (`None` only for `unknown`). A `proxy`
    observation reads a stand-in and must name the outcome at its source; a `source`
    observation reads the outcome itself and names none. `residual` states
    what a proxy leaves uncovered.
    """

    requirement: ReqId
    evidence_kind: Literal["attempt", "outcome", "reply", "state", "result", "unknown"]
    completion: str | None
    observation_role: Literal["source", "proxy"] | None
    source_outcome: str | None
    residual: str | None
    observable: Observable | None = None

    @model_validator(mode="after")
    def _no_placeholder_text(self) -> Self:
        for name in ("completion", "residual"):
            if is_placeholder(getattr(self, name)):
                raise ValueError(
                    f"observability assessment {self.id}: {name} is a "
                    "placeholder, not a statement"
                )
        return self

    @model_validator(mode="after")
    def _observable_iff_known_kind(self) -> Self:
        if (self.evidence_kind == "unknown") != (self.observable is None):
            raise ValueError(
                f"observability assessment {self.id}: an observable goes with every "
                "evidence kind but unknown, and with no other"
            )
        return self

    @model_validator(mode="after")
    def _source_outcome_iff_proxy(self) -> Self:
        if self.observation_role == "proxy" and not (self.source_outcome or "").strip():
            raise ValueError(
                f"observability assessment {self.id}: a proxy observation needs "
                "the outcome it stands in for at its source"
            )
        if self.observation_role != "proxy" and self.source_outcome is not None:
            raise ValueError(
                f"observability assessment {self.id}: only a proxy observation names "
                "a source outcome"
            )
        return self
