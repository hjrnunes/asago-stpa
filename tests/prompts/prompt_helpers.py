"""Requests for the prompt tests, built the way `prepare` builds them.

A request is `(family, children, aliases)`, the arguments of `render_request`.
The keys come from the enumerators of the registered actions, one alias table
covers the ids of every view, and each view is projected through that table.
"""

from collections.abc import Iterable, Sequence

from pydantic import BaseModel

from asago_stpa.aliasing import AliasTable, ViewRefs, build_alias_table
from asago_stpa.method.families import FAMILIES, Family
from asago_stpa.method.registry import by_name
from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.views.project import EXTENSIONS, project, view_ids

Child = tuple[QuestionKey, ActionSpec, BaseModel]
Request = tuple[Family, tuple[Child, ...], AliasTable]


def family_named(name: str) -> Family:
    return next(f for f in FAMILIES if f.name == name)


def extensions_of(family: str) -> frozenset[str]:
    """Every field group the views of `family` may be widened with."""
    return frozenset(dict(EXTENSIONS)[family])


def keys_of(snap: Snapshot, action: str) -> tuple[QuestionKey, ...]:
    """The keys of the questions the enumerator of `action` asks."""
    return tuple(
        QuestionKey(action=action, subject=s.key, scope=s.scope)
        for s in by_name(action).enumerate(snap)
    )


def merged(refs: Iterable[ViewRefs]) -> ViewRefs:
    """The ids of all `refs`, by namespace."""
    held = tuple(refs)
    return ViewRefs(
        elements=frozenset().union(*(r.elements for r in held)),
        risks=frozenset().union(*(r.risks for r in held)),
        spans=frozenset().union(*(r.spans for r in held)),
        tools=frozenset().union(*(r.tools for r in held)),
        tool_args=frozenset().union(*(r.tool_args for r in held)),
    )


def build_request(
    snap: Snapshot,
    family: str,
    keys: Sequence[QuestionKey],
    extensions: frozenset[str] = frozenset(),
) -> Request:
    """The request that asks `keys` of one family on `snap`."""
    aliases = build_alias_table(
        snap, merged(view_ids(snap, family, key, extensions) for key in keys)
    )
    children = tuple(
        (key, by_name(key.action), project(snap, family, key, aliases, extensions))
        for key in keys
    )
    return family_named(family), children, aliases
