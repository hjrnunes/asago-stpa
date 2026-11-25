"""Shared pytest configuration."""

import pytest
from contract.builders import payments_complete
from core_helpers import (
    Case,
    case_attacks,
    case_judge,
    case_monthly,
    case_open_path,
    case_risk,
    case_three,
    case_tools,
    case_vuln,
)
from hypothesis import settings
from method.structure_inputs import catalog_of

from asago_stpa.aliasing import AliasTable, ViewRefs, build_alias_table
from asago_stpa.delta import CandidateDelta
from asago_stpa.inputs.spans import segment
from asago_stpa.inputs.tools import tool_elements
from asago_stpa.model.inputs import (
    AnalysisInput,
    RiskInput,
    SourceDocument,
    Span,
    ToolElement,
)
from asago_stpa.model.snapshot import Snapshot, all_records, with_added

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


def _risk_card(risk_id: str, name: str) -> RiskInput:
    return RiskInput(
        risk_id=risk_id,
        name=name,
        description="",
        evidence=(),
        extra_json="{}",
        raw_json="{}",
    )


@pytest.fixture
def pay_snap_aliased(pay_snap_tools: Snapshot) -> Snapshot:
    """The payments snapshot with three tools, two risk cards whose ids differ
    from their aliases, and the sentence spans of its use case and its first
    supporting source."""
    cards = (
        _risk_card("credo-risk-026", "Unapproved payment"),
        _risk_card("atlas-hallucination", "Misleading completion"),
    )
    source = pay_snap_tools.input.model_copy(update={"risks": cards})
    use_case = segment(source.use_case, 1)
    note = segment(source.supporting_sources[0], len(use_case) + 1)
    return with_added(
        pay_snap_tools.model_copy(update={"input": source}), *use_case, *note
    )


@pytest.fixture
def pay_aliases(pay_snap_aliased: Snapshot) -> AliasTable:
    """The aliases of a request that shows every namespace.

    It holds both risks, every span, all three tools with their arguments and
    every element of the payments bundle, so no alias enum is empty.
    """
    snap = pay_snap_aliased
    elements = {
        record.id
        for record in all_records(snap)
        if not isinstance(record, Span | ToolElement)
    }
    return build_alias_table(
        snap,
        ViewRefs(
            elements=elements,
            risks={card.risk_id for card in snap.input.risks},
            spans={span.id for span in snap.spans},
            tools={e.id for e in snap.tool_elements if e.kind == "tool"},
            tool_args={e.id for e in snap.tool_elements if e.kind == "tool_arg"},
        ),
    )


@pytest.fixture
def three_children() -> Case:
    """Three questions on the payments analysis whose answers each make records."""
    return case_three()


@pytest.fixture
def risk_child() -> Case:
    """One question whose answer names a risk, with one risk and one span alias."""
    return case_risk()


@pytest.fixture
def judge_child() -> Case:
    """One question of a family that may ask for the loss statements or the tool
    schema."""
    return case_judge()


@pytest.fixture
def tools_child(pay_snap_tools: Snapshot) -> Case:
    """One path question whose binding may be a tool alias."""
    return case_tools(pay_snap_tools)


@pytest.fixture
def attack_pair() -> Case:
    """The security questions of two seeds."""
    return case_attacks()


@pytest.fixture
def open_path() -> Case:
    """The eight questions of a seed whose control path the sources leave open."""
    return case_open_path()


@pytest.fixture
def vuln_review() -> Case:
    """One wording review of the vulnerability `V-1`."""
    return case_vuln()


@pytest.fixture
def monthly_claim() -> tuple[Snapshot, CandidateDelta]:
    """A snapshot with a monthly freshness claim, and a delta that adds a nightly
    one."""
    return case_monthly()
