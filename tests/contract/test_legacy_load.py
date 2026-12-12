"""A document written before the confidentiality additions still loads."""

import copy
import json
from pathlib import Path

from asago_stpa.contract import check_schema, parse_bundle, validate_bundle
from asago_stpa.model.bundle import AnalysisBundle

FIXTURES = Path(__file__).parent.parent / "fixtures" / "analysis"


def legacy(name: str) -> dict:
    """The fixture as an older run wrote it: without the two additive fields."""
    data = copy.deepcopy(json.loads((FIXTURES / name).read_text()))
    del data["snapshot"]["item_classifications"]
    del data["handoff"]["protected_surfaces"]
    return data


def test_a_document_without_the_additive_fields_passes_the_schema():
    for name in ("payments-complete.json", "empty-complete.json"):
        assert check_schema(legacy(name)) == ()


def test_a_legacy_document_loads_with_empty_classification_and_surfaces():
    bundle = parse_bundle(legacy("payments-complete.json"))
    assert isinstance(bundle, AnalysisBundle)
    assert bundle.snapshot.item_classifications == ()
    assert bundle.handoff.protected_surfaces == ()


def test_a_legacy_document_is_a_valid_bundle():
    assert validate_bundle(legacy("payments-complete.json")) == ()
