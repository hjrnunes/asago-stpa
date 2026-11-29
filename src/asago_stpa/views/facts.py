"""What a view holds, in a sentence a model can check against its prompt."""

from asago_stpa.aliasing import AliasTable, ViewRefs

# The namespace of each kind of thing a view shows, with its singular and plural
# noun, in the order a reader meets them.
_KINDS = (
    ("span", "spans", "source sentence", "source sentences"),
    ("risk", "risks", "risk card", "risk cards"),
    ("tool", "tools", "tool", "tools"),
    ("element", "elements", "earlier record", "earlier records"),
)


def _phrase(namespace: str, shown: list[str], one: str, many: str) -> str:
    """The count of what the view shows in one namespace. Records have no short
    alias, so they are counted; the others name the first and the last alias."""
    if namespace == "element":
        return f"{len(shown)} {one if len(shown) == 1 else many}"
    if len(shown) == 1:
        return f"the {one} {shown[0]}"
    return f"the {many} {shown[0]} to {shown[-1]}"


def _joined(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def view_facts(refs: ViewRefs, aliases: AliasTable) -> str | None:
    """What the view of `refs` holds, by the aliases a request shows, or None
    when it holds nothing. For example: "the source sentences S1 to S14 and the
    risk cards R1 to R4"."""
    parts = []
    for namespace, field, one, many in _KINDS:
        held = getattr(refs, field)
        shown = [
            entry.alias
            for entry in aliases.entries
            if entry.namespace == namespace and entry.target in held
        ]
        if shown:
            parts.append(_phrase(namespace, shown, one, many))
    return _joined(parts) if parts else None
