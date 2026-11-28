"""Requests for the prompt tests, built the way `prepare` builds them.

A request is `(family, children, aliases)`, the arguments of `render_request`.
The keys come from the enumerators of the registered actions, one alias table
covers the ids of every view, and each view is projected through that table.

`assert_matches_golden` compares a rendered prompt with its golden file. The file
is written only when the environment sets `UPDATE_GOLDEN=1`.
"""

import difflib
import os
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

from pydantic import BaseModel

from asago_stpa.aliasing import AliasTable, ViewRefs, build_alias_table
from asago_stpa.method.families import FAMILIES, Family
from asago_stpa.method.registry import by_name
from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.base import Placeholder
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.scenarios import ScenarioSeed
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.views.project import EXTENSIONS, project, view_ids

Child = tuple[QuestionKey, ActionSpec, BaseModel]
Request = tuple[Family, tuple[Child, ...], AliasTable]

REPO = Path(__file__).resolve().parents[2]
UPDATE_GOLDEN = "UPDATE_GOLDEN"
INFORMATION_FAMILY = "explain_information_causes"
MISLEADING = "explain_misleading_information"
OPEN_FLOW = "flow=none"


def assert_matches_golden(path: str | Path, rendered: str) -> None:
    """Fail unless the golden file at `path` holds `rendered` byte for byte.

    A relative `path` starts at the repository root. The file is written, and
    the call passes, only when the environment sets `UPDATE_GOLDEN=1`; every
    other run compares and writes nothing.
    """
    target = REPO / path
    if os.environ.get(UPDATE_GOLDEN) == "1":
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(rendered.encode("utf-8"))
        return
    if not target.is_file():
        raise AssertionError(f"{path} does not exist; run with {UPDATE_GOLDEN}=1")
    held = target.read_bytes().decode("utf-8")
    if held != rendered:
        diff = difflib.unified_diff(
            held.splitlines(keepends=True),
            rendered.splitlines(keepends=True),
            "golden",
            "rendered",
            n=2,
        )
        shown = "".join(diff)[:3000]
        raise AssertionError(
            f"{path} differs from the rendered prompt; run with "
            f"{UPDATE_GOLDEN}=1 to update it:\n{shown}"
        )


def with_open_flows(snap: Snapshot) -> Snapshot:
    """`snap` with a second class 2 seed of `UCA-1` whose flows the sources leave
    open, so one request can show a seed that lists its flows next to one that
    states what is missing."""
    seed = ScenarioSeed(
        id="SD-5",
        derived_from_uca="UCA-1",
        uca_type="provided",
        scenario_class=2,
        uca_occurs=True,
        skeleton="The controller reads a status that no flow of the structure carries.",
        timing=None,
        duration=None,
        flows=Placeholder(missing="the flows that report the status to the assistant"),
        path=Placeholder(missing="the path the action took"),
    )
    return with_added(snap, seed)


# The action of a family that also answers the questions the structure steps mark.
MARKED_ACTION = {
    INFORMATION_FAMILY: "check_information_causes",
    "explain_path_and_process_causes": "explain_control_path",
}


def extra_keys(snap: Snapshot, family: str) -> tuple[QuestionKey, ...]:
    """The questions a request of `family` asks besides the first of each action:
    the one that shows the gap of a seed whose flows the sources leave open, and
    the first question that a structure step marked for the family."""
    gaps = (
        tuple(k for k in keys_of(snap, MISLEADING) if k.scope == OPEN_FLOW)
        if family == INFORMATION_FAMILY
        else ()
    )
    marked = keys_of(snap, MARKED_ACTION[family]) if family in MARKED_ACTION else ()
    scheduled = tuple(k for k in marked if k.scope.startswith("scheduled="))
    return (*gaps, *scheduled[:1])


def family_named(name: str) -> Family:
    return next(f for f in FAMILIES if f.name == name)


def extensions_of(family: str) -> frozenset[str]:
    """Every field group the views of `family` may be widened with."""
    return frozenset(dict(EXTENSIONS)[family])


def view_fields(view: BaseModel) -> Iterator[tuple[str, object]]:
    """The fields of a view that hold a value, as (name, value) pairs. A field
    the fixture leaves None is skipped: no template has to show it."""
    return ((name, value) for name, value in view if value is not None)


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
