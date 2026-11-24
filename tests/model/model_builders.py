"""Builders shared by the model tests."""

from asago_stpa.model.base import EvidenceRef
from asago_stpa.model.claims import AuthorityValue, Claim, ClaimScope
from asago_stpa.model.scenarios import ScenarioSeed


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


def make_seed(**overrides) -> ScenarioSeed:
    """A valid class-1 seed of a provided UCA; `overrides` replace any field."""
    fields = {
        "id": "SD-1",
        "derived_from_uca": "UCA-1",
        "uca_type": "provided",
        "scenario_class": 1,
        "uca_occurs": True,
        "skeleton": "the controller provides the action on stale information",
        "timing": None,
        "duration": None,
        "flows": ("IF-2",),
        "path": ("E-5", "E-4"),
    }
    return ScenarioSeed(**(fields | overrides))
