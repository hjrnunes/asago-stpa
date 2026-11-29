"""Per-request aliases for the ids a model sees and cites.

A request shows the model short aliases instead of canonical ids: `R1` for a
risk, `S1` for a span, `T1` for a tool and `T1.a2` for an argument of that tool.
An existing element keeps its canonical id as its alias. The alias table maps
each alias back to its target, and a reply may cite only the aliases of the
namespace its field declares.

Each namespace numbers its ids in the order of their digits, so `SP-2` comes
before `SP-10` and the aliases follow the order of the text and the catalog.
"""

import hashlib
import re
from collections.abc import Iterable, Mapping
from itertools import islice
from typing import Literal

from asago_stpa.ids import id_prefix
from asago_stpa.model.base import Frozen, SortedSet
from asago_stpa.model.snapshot import Snapshot, find

Namespace = Literal["risk", "span", "tool", "tool_arg", "element", "handle"]

# A label names a target for the harness. A long text is cut to a short one.
_LABEL_LIMIT = 60
_LABEL_FIELDS = ("name", "label", "statement")
_HANDLE = re.compile(r"n[1-9][0-9]*")
_NUMBERS = re.compile(r"([0-9]+)")


class AliasError(ValueError):
    """An alias that names nothing, or names a target of another namespace.

    `expected` is the namespace the reference field declares. `actual` is the
    namespace the alias belongs to, or None when the table holds no such alias.
    """

    def __init__(self, alias: str, expected: str, actual: str | None) -> None:
        super().__init__(alias, expected, actual)
        self.alias = alias
        self.expected = expected
        self.actual = actual

    def __str__(self) -> str:
        if self.actual is None:
            return (
                f"{self.alias!r} is not an alias of this request; "
                f"expected a {self.expected} alias"
            )
        return (
            f"{self.alias!r} is a {self.actual} alias; expected a {self.expected} alias"
        )


class ViewRefs(Frozen):
    """The ids a request shows, by namespace."""

    elements: SortedSet = frozenset()
    risks: SortedSet = frozenset()
    spans: SortedSet = frozenset()
    tools: SortedSet = frozenset()
    tool_args: SortedSet = frozenset()


class AliasEntry(Frozen):
    """One alias and the id it stands for.

    `label` is a short name of the target. It is harness metadata and never
    reaches a prompt.
    """

    alias: str
    namespace: Namespace
    target: str
    label: str


class AliasTable(Frozen):
    """The aliases of one request, each mapped to its target."""

    entries: tuple[AliasEntry, ...]

    def enum(self, namespace: str) -> tuple[str, ...]:
        """The aliases of `namespace`, in table order."""
        return tuple(e.alias for e in self.entries if e.namespace == namespace)

    def examples(
        self, namespace: str, prefixes: Iterable[str] = (), limit: int = 3
    ) -> tuple[str, ...]:
        """The first `limit` aliases of `namespace` whose id starts with one of
        `prefixes`, or any when there are none."""
        # Only an element is its own id, so only its alias shows a prefix.
        wanted = tuple(prefixes) if namespace == "element" else ()
        held = (
            alias
            for alias in self.enum(namespace)
            if not wanted or id_prefix(alias) in wanted
        )
        return tuple(islice(held, limit))

    def resolve(self, alias: str, namespace: str) -> str:
        """The id behind `alias`, which must belong to `namespace`.

        Raises `AliasError` when the table holds no such alias or when the alias
        belongs to another namespace.
        """
        held = tuple(e for e in self.entries if e.alias == alias)
        for entry in held:
            if entry.namespace == namespace:
                return entry.target
        raise AliasError(alias, namespace, held[0].namespace if held else None)


def build_alias_table(snap: Snapshot, refs: ViewRefs) -> AliasTable:
    """The aliases of every id in `refs`, in a fixed order.

    The table lists risks, spans, tools, tool arguments and elements, each in the
    order of the digits of its ids. An argument is numbered among the arguments of
    its tool that the view shows. A risk or span the snapshot does not hold still
    gets an alias, with an empty label.

    Raises `ValueError` when an argument of `refs` has no tool in `refs.tools`:
    the alias of an argument carries the number of its tool's alias.
    """
    risk_names = {risk.risk_id: risk.name for risk in snap.input.risks}
    span_texts = {span.id: span.text for span in snap.spans}
    tool_names = {e.id: e.name for e in snap.tool_elements}
    return AliasTable(
        entries=(
            *_entries("risk", "R", refs.risks, risk_names),
            *_entries("span", "S", refs.spans, span_texts),
            *_entries("tool", "T", refs.tools, tool_names),
            *_argument_entries(snap, refs),
            *_element_entries(snap, refs.elements),
        )
    )


def is_handle(text: str) -> bool:
    """Whether `text` is a local handle for a new element: `n1`, `n2`, ..."""
    return _HANDLE.fullmatch(text) is not None


def table_digest(t: AliasTable) -> str:
    """The sha256 of the JSON of `t`, labels included."""
    return hashlib.sha256(t.model_dump_json().encode()).hexdigest()


def _order(text: str) -> tuple[tuple[str | int, ...], str]:
    """A sort key that reads each run of digits as a number.

    `SP-2` sorts before `SP-10`. The text breaks a tie, so `x-01` sorts before
    `x-1`.
    """
    parts = _NUMBERS.split(text)
    return tuple(int(p) if n % 2 else p for n, p in enumerate(parts)), text


def _entry(namespace: Namespace, alias: str, target: str, label: str) -> AliasEntry:
    return AliasEntry(
        alias=alias, namespace=namespace, target=target, label=label[:_LABEL_LIMIT]
    )


def _entries(
    namespace: Namespace, prefix: str, ids: Iterable[str], labels: Mapping[str, str]
) -> tuple[AliasEntry, ...]:
    """`<prefix>1`, `<prefix>2`, ... for `ids`, in the order of their digits."""
    ordered = sorted(ids, key=_order)
    return tuple(
        _entry(namespace, f"{prefix}{number}", target, labels.get(target, ""))
        for number, target in enumerate(ordered, 1)
    )


def _element_entries(snap: Snapshot, ids: Iterable[str]) -> tuple[AliasEntry, ...]:
    """Each element is its own alias."""
    return tuple(
        _entry("element", item, item, _record_label(snap, item))
        for item in sorted(ids, key=_order)
    )


def _record_label(snap: Snapshot, item_id: str) -> str:
    """The name, label or statement of the record, else an empty text."""
    record = find(snap, item_id)
    held = (getattr(record, field, None) for field in _LABEL_FIELDS)
    return next((text for text in held if text), "")


def _argument_entries(snap: Snapshot, refs: ViewRefs) -> tuple[AliasEntry, ...]:
    """`T<i>.a<j>` for each argument: `i` is the alias number of its tool."""
    tools = sorted(refs.tools, key=_order)
    home = _homes(snap, tools)
    _require_homes(refs.tool_args, home)
    labels = {e.id: f"{e.tool}.{e.name}" for e in snap.tool_elements}
    found: list[AliasEntry] = []
    for index, tool in enumerate(tools, 1):
        owned = {arg for arg in refs.tool_args if home[arg] == tool}
        found += _entries("tool_arg", f"T{index}.a", owned, labels)
    return tuple(found)


def _homes(snap: Snapshot, tools: Iterable[str]) -> dict[str, str]:
    """Each argument of the snapshot mapped to the tool of `tools` that owns it.

    An argument names its tool by name.
    """
    first = _first_by_name(snap, tools)
    return {
        e.id: first[e.tool]
        for e in snap.tool_elements
        if e.kind == "tool_arg" and e.tool in first
    }


def _first_by_name(snap: Snapshot, tools: Iterable[str]) -> dict[str, str]:
    """The first of `tools` that bears each tool name.

    When two tools of the view share a name, the first of them owns the
    arguments, so that no argument gets two aliases.
    """
    name_of = {e.id: e.name for e in snap.tool_elements if e.kind == "tool"}
    first: dict[str, str] = {}
    for tool in tools:
        if tool in name_of:
            first.setdefault(name_of[tool], tool)
    return first


def _require_homes(args: Iterable[str], home: Mapping[str, str]) -> None:
    lost = sorted(set(args) - home.keys(), key=_order)
    if lost:
        raise ValueError(
            "tool arguments without their tool in the view: " + ", ".join(lost)
        )
