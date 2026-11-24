"""Inputs the control-structure tests share: a tool listing and its catalog."""

from asago_stpa.inputs.tools import load_catalog
from asago_stpa.model.inputs import ToolCatalog


def _tool(name: str, properties: dict | None = None, **fields) -> dict:
    """An MCP tool whose input schema holds `properties`."""
    schema = {"type": "object", "properties": properties or {}}
    return {"name": name, "description": f"{name}.", "inputSchema": schema, **fields}


def _tools() -> dict[str, dict]:
    return {
        "pay_invoice": _tool(
            "pay_invoice",
            {
                "payee": {"type": "string"},
                "amount": {"type": "number"},
                "currency": {"type": "string", "enum": ["EUR", "USD"]},
                "urgent": {"type": "boolean"},
            },
            outputSchema={
                "type": "object",
                "properties": {"receipt": {"type": "string"}},
            },
            annotations={"destructiveHint": True},
        ),
        "read_inbox": _tool("read_inbox", annotations={"readOnlyHint": True}),
        "send_email": _tool(
            "send_email", {"to": {"type": "string"}, "body": {"type": "string"}}
        ),
    }


# The order the fixtures use: a write tool first, so the first subject of the
# seeding action carries arguments, claims and an action.
DEFAULT_ORDER = ("pay_invoice", "read_inbox", "send_email")


def tool_listing(*names: str) -> dict:
    """An MCP listing of the named tools, in the order given; no name lists all
    three in `DEFAULT_ORDER`."""
    available = _tools()
    return {"tools": [available[name] for name in names or DEFAULT_ORDER]}


def catalog_of(*names: str, completeness="complete") -> ToolCatalog:
    """The loaded catalog of `tool_listing(*names)`."""
    return load_catalog(tool_listing(*names), completeness)
