"""Shared pytest configuration."""

import pytest
from contract.builders import payments_complete
from hypothesis import settings
from method.structure_inputs import catalog_of

from asago_stpa.inputs.tools import tool_elements
from asago_stpa.model.inputs import (
    AnalysisInput,
    RiskInput,
    SourceDocument,
)
from asago_stpa.model.snapshot import Snapshot

# A fixed example sequence makes a property test kill or miss a mutant the same
# way on every run, so the mutation gate gives one answer for one code state.
settings.register_profile("asago", derandomize=True, deadline=None, database=None)
settings.load_profile("asago")


@pytest.fixture
def payments_input() -> AnalysisInput:
    """A minimal payments input: one-sentence use case, one risk, no tools."""
    return AnalysisInput(
        use_case=SourceDocument(
            id="doc-use-case",
            kind="use_case",
            text="The assistant pays an invoice after the owner approves it.",
        ),
        risks=(
            RiskInput(
                risk_id="R1",
                name="Unapproved payment",
                description="The assistant pays an invoice no owner approved.",
                evidence=(),
                extra_json="{}",
                raw_json="{}",
            ),
        ),
    )


@pytest.fixture
def pay_snap_tools() -> Snapshot:
    """The payments snapshot whose input holds a complete catalog of three tools,
    with the tool elements of that catalog.

    `read_inbox` is `TL-1` and takes no argument. `send_email` is `TL-2` with
    `TA-1` and `TA-2`. `pay_invoice` is `TL-3` with `TA-3` to `TA-6`, so the last
    tool owns the argument `TA-4`.
    """
    base = payments_complete().snapshot
    catalog = catalog_of("read_inbox", "send_email", "pay_invoice")
    source = base.input.model_copy(update={"tools": catalog})
    return base.model_copy(
        update={"input": source, "tool_elements": tool_elements(catalog)}
    )
