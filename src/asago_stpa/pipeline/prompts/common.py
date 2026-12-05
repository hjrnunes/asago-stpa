"""Input blocks every stage prompt shares: the spans, the risks and the tools."""

from collections.abc import Collection

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.aliases import alias_of


def render_spans(snap: Snapshot) -> str:
    """One line per span, `SP-n (document): text`, in span order."""
    return "\n".join(f"{s.id} ({s.document}): {s.text}" for s in snap.spans)


def render_risks(snap: Snapshot, only: Collection[str] | None = None) -> str:
    """One line per risk card: its alias (`RK-n`), name and description. `only`
    keeps the cards whose alias it holds."""
    alias = alias_of(snap)
    return "\n".join(
        f"{alias[r.risk_id]}: {r.name}. {r.description}"
        for r in snap.input.risks
        if only is None or alias[r.risk_id] in only
    )


def render_risk_names(snap: Snapshot) -> str:
    """One line per risk card: its alias (`RK-n`) and name."""
    alias = alias_of(snap)
    return "\n".join(f"{alias[r.risk_id]}: {r.name}" for r in snap.input.risks)


def render_tools(snap: Snapshot) -> str:
    """One line per catalog tool with its id, or a note that none is declared."""
    catalog = snap.input.tools
    if catalog is None:
        return "No tool catalog was given."
    ids = {e.tool: e.id for e in snap.tool_elements if e.kind == "tool"}
    lines = (f"{ids.get(t.name, '?')} {t.name}: {t.description}" for t in catalog.tools)
    return "\n".join(lines) or "The tool catalog is empty."
