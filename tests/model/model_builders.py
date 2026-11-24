"""Builders shared by the model tests."""

from asago_stpa.model.base import EvidenceRef
from asago_stpa.model.claims import AuthorityValue, Claim, ClaimScope


def make_claim(**overrides) -> Claim:
    """A valid, known authority claim on `BU-1`; `overrides` replace any field."""
    fields = {
        "id": "CL-1",
        "subject": "BU-1",
        "attribute": "authority",
        "scope": ClaimScope(items=frozenset({"X-1"})),
        "polarity": "asserts",
        "value": AuthorityValue(
            kind="authority", level="authoritative", observation="measures"
        ),
        "basis": "source",
        "evidence": (EvidenceRef(kind="span", ref="SP-1"),),
        "rationale": None,
    }
    return Claim(**(fields | overrides))
