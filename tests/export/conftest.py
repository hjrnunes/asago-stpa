"""Fixtures of the export tests."""

import asyncio

import pytest
from contract.builders import payments_complete
from runner_helpers import payments_run_input

from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.ledger import Budgets
from asago_stpa.runner import RunResult, run
from asago_stpa.testing.scripted import ScriptedAcquirer


@pytest.fixture(scope="session")
def unscripted_result() -> RunResult:
    """A whole run over the payments input with an empty script, so every child
    ends unknown. The value is frozen, so one run serves every test."""
    return asyncio.run(run(payments_run_input(), ScriptedAcquirer(()), Budgets()))


@pytest.fixture
def any_bundle() -> AnalysisBundle:
    """A valid finished bundle."""
    return payments_complete()
