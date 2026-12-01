"""Fixtures of the export tests."""

import pytest
from contract.builders import payments_complete

from asago_stpa.model.bundle import AnalysisBundle


@pytest.fixture
def any_bundle() -> AnalysisBundle:
    """A valid finished bundle."""
    return payments_complete()
