"""Answer models and builders the reply tests share.

The models are small on purpose: each one has the shape a test needs, such as a
risk reference, a handle, a nested list or a field the wire format also uses.
"""

import json
from datetime import date
from typing import Any, Literal

from pydantic import Field

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest
from asago_stpa.method.replies import AnswerSchema, Handle, HandleOr
from asago_stpa.model.base import (
    CAId,
    EntityId,
    Frozen,
    LossId,
    RiskRef,
    SortedSet,
    SpanId,
    StakeholderId,
    ToolArgId,
    ToolId,
    ValueId,
    VarId,
)
from asago_stpa.model.ledger import QuestionKey

# The wire fields that exist beside the content model's own fields.
BOOKKEEPING = ("reason", "note", "missing_input", "needs")


class CitesRisk(Frozen):
    """An answer that names a risk and spans, and holds free text."""

    kind: Literal["answer"]
    risk: RiskRef
    summary: str
    spans: tuple[SpanId, ...] = ()


class Step(Frozen):
    action: CAId
    tool: ToolId | None = None
    args: tuple[ToolArgId, ...] = ()
    label: str | None = None


class Plan(Frozen):
    """Nested lists, optional references, handles and lists of lists."""

    kind: Literal["answer"]
    steps: tuple[Step, ...]
    losses: tuple[HandleOr[LossId], ...] = ()
    owner: HandleOr[EntityId] | None = None
    grid: tuple[tuple[VarId, ...], ...] = ()
    text: str = ""


class Binding(Frozen):
    """An answer with a plain string that a restriction narrows."""

    kind: Literal["answer"]
    binding: str
    summary: str = ""
    spans: tuple[SpanId, ...] = ()


class Reasoned(Frozen):
    """An answer whose own field is named like a wire field."""

    kind: Literal["answer"]
    reason: str = Field(min_length=1)
    score: int


class Shaped(Frozen):
    """Fields that carry keywords an endpoint may reject."""

    kind: Literal["answer"]
    code: str = Field(min_length=2, pattern=r"^[a-z]+$")
    limited: str = Field(max_length=9, pattern=r"^[0-9]+$")
    tags: SortedSet = frozenset()
    day: date | None = None
    title: str = ""
    format: str = ""


class Plain(Frozen):
    kind: Literal["answer"]
    score: int


class Left(Frozen):
    left: str


class Right(Frozen):
    right: str


class Either(Frozen):
    """A union of two models, which no portable schema can hold."""

    kind: Literal["answer"]
    choice: Left | Right


class Node(Frozen):
    name: str
    children: tuple["Node", ...] = ()


class Tree(Frozen):
    kind: Literal["answer"]
    root: Node


class Pair(Frozen):
    """A fixed-length tuple of references."""

    kind: Literal["answer"]
    pair: tuple[SpanId, SpanId]


class Both(Frozen):
    """One field that may hold ids of two namespaces."""

    kind: Literal["answer"]
    where: SpanId | ToolId


class Kin(Frozen):
    """One field that may hold ids of two prefixes of the same namespace."""

    kind: Literal["answer"]
    who: StakeholderId | ValueId


class Named(Frozen):
    kind: Literal["answer"]
    handle: Handle


class Inner(Frozen):
    risk: RiskRef | None = None
    spans: tuple[SpanId, ...] = ()


class Row(Frozen):
    tool: ToolId
    cells: tuple[tuple[SpanId, ...], ...] = ()
    inner: Inner | None = None


class Deep(Frozen):
    """References at the end of nested lists and nested models."""

    kind: Literal["answer"]
    top: SpanId | None = None
    rows: tuple[Row, ...] = ()


class Place(Frozen):
    subject: EntityId | Literal["system"]


class Anyone(Frozen):
    """References that also allow literals: one, a list, a nested one and a list
    of nested ones, plus a reference that allows none."""

    kind: Literal["answer"]
    subject: EntityId | Literal["system"]
    peers: tuple[EntityId | Literal["all", "none"], ...] = ()
    where: Place | None = None
    places: tuple[Place, ...] = ()
    backup: EntityId | None = None


class Mark(Frozen):
    spans: tuple[SpanId, ...] = ()


class Marked(Frozen):
    """Lists whose items refuse null, admit null or say nothing about it."""

    kind: Literal["answer"]
    names: tuple[str, ...] = Field(min_length=1)
    marks: tuple[str | None, ...] = ()
    loose: tuple[Any, ...] = ()
    rows: tuple[Mark, ...] = ()


def answer_of(model: type[Frozen]) -> AnswerSchema:
    return AnswerSchema(content=model)


def step(**fields: Any) -> dict[str, Any]:
    """A complete `Step` object of a reply: every property present."""
    return {"action": "CA-1", "tool": None, "args": [], "label": None, **fields}


def flat(answer: AnswerSchema, **fields: Any) -> dict[str, Any]:
    """A flat wire child: every property null except `fields`."""
    names = (*answer.content.model_fields, *BOOKKEEPING)
    unknown = set(fields) - set(names)
    if unknown:
        raise KeyError(f"not a property of the wire child: {sorted(unknown)}")
    return {name: fields.get(name) for name in names}


def lean(answer: AnswerSchema, **fields: Any) -> dict[str, Any]:
    """A wire child as a model writes it under the optional envelope: every
    content field present and null except `fields`, and only the envelope fields
    that `fields` names."""
    full = flat(answer, **fields)
    return {
        name: value
        for name, value in full.items()
        if name in answer.content.model_fields or name in fields
    }


def rendered(**fields: Any) -> RenderedRequest:
    """A request over two children, with `fields` replacing the defaults."""
    keys = (
        QuestionKey(action="act", subject="k1"),
        QuestionKey(action="act", subject="k2"),
    )
    values: dict[str, Any] = {
        "request_id": "req-1",
        "family": "fam-alpha",
        "children": tuple(key.text() for key in keys),
        "child_info": tuple(
            ChildInfo(child=f"c{n}", key=key, subject_labels=(f"label {n}",))
            for n, key in enumerate(keys, 1)
        ),
        "alias_labels": (("R1", "Unapproved payment"),),
        "system": "system text",
        "user": "user text",
        "reply_schema": {"type": "object"},
        "prompt_hash": "p" * 8,
        "schema_hash": "s" * 8,
        "alias_hash": "a" * 8,
        "base_rev": 3,
        "attempt": 0,
    }
    return RenderedRequest(**{**values, **fields})


def reply_text(**children: dict[str, Any]) -> str:
    """The text of a reply that holds `children`, keyed `c1`, `c2`, ..."""
    return json.dumps({"children": children})
