"""Two checks of the export contract that live in the typed model: a refined
scenario names a vulnerability, and no observability text is a placeholder.
Each test tampers a published-style bundle and expects the export check to
report it under its own message."""

import pytest

from asago_stpa.contract import validate_bundle
from contract.builders import payments_complete


def document() -> dict:
    return payments_complete().model_dump(mode="json")


def details(data: dict) -> list[str]:
    return [i.detail for i in validate_bundle(data)]


def test_the_untampered_bundle_has_no_issue():
    assert validate_bundle(document()) == ()


def test_a_refined_scenario_without_a_vulnerability_fails_the_export():
    data = document()
    scenarios = data["snapshot"]["loss_scenarios"]
    refined = next(s for s in scenarios if s["status"] == "refined")
    refined["vulnerabilities"] = []
    assert details(data) == [
        f"Value error, loss scenario {refined['id']}: a refined scenario names "
        "a vulnerability"
    ]


def test_an_open_scenario_without_a_vulnerability_passes_the_export():
    data = document()
    scenarios = data["snapshot"]["loss_scenarios"]
    open_one = next(s for s in scenarios if s["status"] == "refined")
    open_one.update(status="open", vulnerabilities=[], reason="not yet whole")
    assert not any("refined scenario" in d for d in details(data))


@pytest.mark.parametrize("name", ["completion", "residual"])
@pytest.mark.parametrize("text", ["null", "None", "n/a"])
def test_a_placeholder_in_observability_text_fails_the_export(name, text):
    data = document()
    row = data["snapshot"]["observability"][0]
    row[name] = text
    assert details(data) == [
        f"Value error, observability assessment {row['id']}: {name} is a "
        "placeholder, not a statement"
    ]


@pytest.mark.parametrize("name", ["completion", "residual"])
def test_a_real_statement_or_an_absent_one_passes_the_export(name):
    data = document()
    row = data["snapshot"]["observability"][0]
    row[name] = "the call returned success; the store was not read back"
    assert validate_bundle(data) == ()
    row[name] = None
    assert not any("placeholder" in d for d in details(data))
