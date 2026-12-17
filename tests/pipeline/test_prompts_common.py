from helpers import snapshot

from asago_stpa.model.inputs import (
    RiskInput,
    ToolCatalog,
    ToolElement,
    ToolSpec,
)
from asago_stpa.pipeline.prompts.common import render_risks, render_spans, render_tools


def test_spans_render_one_line_each_with_the_document():
    lines = render_spans(snapshot()).splitlines()
    assert lines == ["SP-1 (doc-use-case): One.", "SP-2 (doc-use-case): Two."]


def _risk(risk_id: str) -> RiskInput:
    return RiskInput(
        risk_id=risk_id,
        name="Spoofing",
        description="A sender pretends.",
        evidence=(),
        extra_json="{}",
        raw_json="{}",
    )


def test_risks_render_id_name_and_description():
    snap = snapshot()
    held = snap.model_copy(
        update={"input": snap.input.model_copy(update={"risks": (_risk("RA1"),)})}
    )
    assert render_risks(held) == "RK-1: Spoofing. A sender pretends."


def _catalog(*tools: ToolSpec) -> ToolCatalog:
    return ToolCatalog(
        tools=tools,
        completeness="complete",
        source_format="mcp",
        raw_digest="d",
    )


def _tool(name: str) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=f"does {name}",
        input_schema_json="{}",
        output_schema_json=None,
        annotations_json="{}",
        params=(),
    )


def test_tools_render_with_their_ids_or_a_note():
    snap = snapshot()
    assert render_tools(snap) == "No tool catalog was given."
    empty = snap.model_copy(
        update={"input": snap.input.model_copy(update={"tools": _catalog()})}
    )
    assert render_tools(empty) == "The tool catalog is empty."
    full = snap.model_copy(
        update={
            "input": snap.input.model_copy(update={"tools": _catalog(_tool("pay"))}),
            "tool_elements": (
                ToolElement(
                    id="TL-1", kind="tool", tool="pay", name="pay", pointer=None
                ),
            ),
        }
    )
    assert render_tools(full) == "TL-1 pay: does pay"
