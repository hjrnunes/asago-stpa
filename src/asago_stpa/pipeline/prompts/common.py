"""Input blocks every stage prompt shares: the spans, the risks and the tools."""

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.aliases import alias_of


def render_spans(snap: Snapshot) -> str:
    """One line per span, `SP-n (document): text`, in span order."""
    return "\n".join(f"{s.id} ({s.document}): {s.text}" for s in snap.spans)


def render_risks(snap: Snapshot) -> str:
    """One line per risk card: its alias (`RK-n`), name and description."""
    alias = alias_of(snap)
    return "\n".join(
        f"{alias[r.risk_id]}: {r.name}. {r.description}" for r in snap.input.risks
    )


def render_tools(snap: Snapshot) -> str:
    """One line per catalog tool with its id, or a note that none is declared."""
    catalog = snap.input.tools
    if catalog is None:
        return "No tool catalog was given."
    ids = {e.tool: e.id for e in snap.tool_elements if e.kind == "tool"}
    lines = (f"{ids.get(t.name, '?')} {t.name}: {t.description}" for t in catalog.tools)
    return "\n".join(lines) or "The tool catalog is empty."
