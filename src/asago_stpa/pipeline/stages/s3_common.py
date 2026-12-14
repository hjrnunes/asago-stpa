"""What the stage 3 writers share: evidence, findings and the answer a record
came from."""

from asago_stpa.model.base import EvidenceRef, ProvenanceRef
from asago_stpa.model.findings import RULES, SEVERITIES, Finding
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.pipeline.alloc import new_ids

STRUCTURE_RULE = "structure.review_note"
VAR_DYNAMICS_RULE = "structure.var_dynamics_dropped"
ITEM_CLASSIFICATION_RULE = "structure.item_classification_dropped"
CONSTRAINTS_REDUCED_RULE = "structure.domain_constraints_reduced"
DYNAMICS_ITEM_RULE = "structure.dynamics_item_dropped"


def evidence_of(spans: tuple[str, ...]) -> tuple[EvidenceRef, ...]:
    return tuple(EvidenceRef(kind="span", ref=s) for s in spans)


def basis_of(spans: tuple[str, ...]) -> str:
    return "source" if spans else "inference"


def finding_of(
    finding_id: str,
    rule: str,
    subjects: tuple[str, ...],
    message: str,
    origin: tuple[ProvenanceRef, ...],
) -> Finding:
    kind = next(r.kind for r in RULES if r.name == rule)
    return Finding(
        id=finding_id,
        rule=rule,
        kind=kind,
        severity=dict(SEVERITIES)[kind],
        subjects=subjects,
        status="open",
        message=message,
        derived_from=origin,
    )


def with_findings(
    snap: Snapshot,
    rule: str,
    gaps: list[tuple[tuple[str, ...], str]],
    origin: tuple[ProvenanceRef, ...],
) -> Snapshot:
    """The snapshot with one open finding of `rule` for each (subjects, message)."""
    ids = new_ids(snap, "Finding", len(gaps))
    found = (
        finding_of(i, rule, subjects, message, origin)
        for i, (subjects, message) in zip(ids, gaps, strict=True)
    )
    return with_added(snap, *found)


def answer_ref(snap: Snapshot, key: QuestionKey) -> tuple[ProvenanceRef, ...]:
    answer = next(a for a in snap.answers if a.question == key)
    return (ProvenanceRef(kind="answer", ref=answer.id, rev=0),)
