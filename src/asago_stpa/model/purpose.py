"""Records of the purpose step: scope, stakeholders, losses, vulnerabilities
and constraints."""

from typing import Literal, Self

from pydantic import model_validator

from asago_stpa.model.base import (
    Basis,
    EvidenceRef,
    LossId,
    Record,
    RiskRef,
    StakeholderId,
    ValueId,
    VarId,
    VulnId,
)

Evidence = tuple[EvidenceRef, ...]


class Grounded(Record):
    """A record that states its basis and evidence.

    A subclass declares `basis` and `evidence`. A claim from the sources must
    cite at least one piece of evidence.
    """

    @model_validator(mode="after")
    def _source_basis_cites_evidence(self) -> Self:
        if self.basis == "source" and not self.evidence:
            raise ValueError(
                f"{type(self).__name__} with basis 'source' needs evidence"
            )
        return self


class Scope(Record):
    purpose: str
    properties: tuple[str, ...]
    system: str
    inside: tuple[str, ...]
    environment: tuple[str, ...]
    exclusions: tuple[str, ...]
    evidence: Evidence = ()


class Stakeholder(Grounded):
    name: str
    values: tuple[ValueId, ...]
    basis: Basis
    evidence: Evidence = ()


class Value(Record):
    stakeholder: StakeholderId
    statement: str
    kind: Literal["value", "goal"]


class Loss(Record):
    statement: str
    from_values: tuple[ValueId, ...]
    from_risks: tuple[RiskRef, ...]


class RiskDisposition(Record):
    """What became of one input risk: which losses express it, or why none."""

    risk: RiskRef
    status: Literal["expressed", "outside_boundary", "not_applicable", "unresolved"]
    losses: tuple[LossId, ...]
    reason: str | None
    evidence: Evidence = ()


class Vulnerability(Record):
    system: str
    condition: str
    losses: tuple[LossId, ...]
    about: tuple[VarId, ...]
    # The vulnerability this one refines, if any.
    parent: VulnId | None


class SystemConstraint(Record):
    vulnerabilities: tuple[VulnId, ...]
    form: Literal["prevent", "detect_minimise"]
    statement: str


class SystemFunction(Record):
    statement: str
    from_goals: tuple[ValueId, ...]
