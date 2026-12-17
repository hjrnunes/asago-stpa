"""The published fixtures are partial examples, and the README says so."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = sorted((ROOT / "tests" / "fixtures" / "analysis").glob("payments-*.json"))

SENTENCE = (
    "The fixtures in `tests/fixtures/analysis/` are partial examples of the "
    "`analysis.json` contract: they hold risk cards but no risk dispositions "
    "and no responsibility allocations, so the method's own checks would report "
    "findings that the fixtures do not record."
)


def test_the_readme_says_the_published_fixtures_are_partial_examples():
    readme = " ".join((ROOT / "README.md").read_text().split())
    assert SENTENCE in readme


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.stem)
def test_a_published_fixture_holds_risks_and_no_dispositions_or_allocations(
    path: Path,
):
    snapshot = json.loads(path.read_text())["snapshot"]
    assert snapshot["input"]["risks"]
    assert snapshot["risk_dispositions"] == []
    assert snapshot["allocations"] == []


def test_the_fixtures_are_found():
    assert [path.stem for path in FIXTURES] == [
        "payments-blocked",
        "payments-complete",
        "payments-partial",
    ]
