"""Base types shared by every record: frozen models, typed references, cubes
and durations."""

import hashlib
import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from types import UnionType
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import (
    BaseModel,
    ConfigDict,
    GetCoreSchemaHandler,
    PlainSerializer,
)
from pydantic.fields import FieldInfo
from pydantic_core import CoreSchema


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# A frozenset that always serialises as a sorted list, so JSON output never
# depends on hash order.
SortedSet = Annotated[
    frozenset[str],
    PlainSerializer(sorted, return_type=list[str], when_used="json"),
]


class Ref(Frozen):
    """Metadata on an ID alias: which namespace and prefixes the id may use.

    An empty `prefixes` tuple allows any prefix of the namespace.
    """

    namespace: Literal["element", "risk", "span", "tool", "tool_arg"]
    prefixes: tuple[str, ...] = ()

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        # Pydantic asks every Annotated metadata object for a schema. Without
        # this hook it would validate the field as a `Ref` instead of a `str`.
        return handler(source)


@dataclass(frozen=True)
class WholeSentence:
    """Metadata on a text field that must say what it means in one sentence: a
    reply that stops before its main clause is refused (see
    `replies.placeholders.is_fragment`). It adds nothing to the JSON Schema."""


StakeholderId = Annotated[str, Ref(namespace="element", prefixes=("ST",))]
ValueId = Annotated[str, Ref(namespace="element", prefixes=("VAL",))]
LossId = Annotated[str, Ref(namespace="element", prefixes=("L",))]
VulnId = Annotated[str, Ref(namespace="element", prefixes=("V",))]
ConstraintId = Annotated[str, Ref(namespace="element", prefixes=("SC",))]
FunctionId = Annotated[str, Ref(namespace="element", prefixes=("F",))]
EntityId = Annotated[str, Ref(namespace="element", prefixes=("E",))]
RespId = Annotated[str, Ref(namespace="element", prefixes=("R",))]
RespConstraintId = Annotated[str, Ref(namespace="element", prefixes=("RC",))]
VarId = Annotated[str, Ref(namespace="element", prefixes=("X",))]
BeliefId = Annotated[str, Ref(namespace="element", prefixes=("B",))]
CAId = Annotated[str, Ref(namespace="element", prefixes=("CA",))]
DomainConstraintId = Annotated[str, Ref(namespace="element", prefixes=("DC",))]
ValueOrderId = Annotated[str, Ref(namespace="element", prefixes=("VO",))]
ActionTransitionId = Annotated[str, Ref(namespace="element", prefixes=("AT",))]
VarDynamicsId = Annotated[str, Ref(namespace="element", prefixes=("VD",))]
ItemClassificationId = Annotated[str, Ref(namespace="element", prefixes=("IC",))]
CFId = Annotated[str, Ref(namespace="element", prefixes=("CF",))]
InfoItemId = Annotated[str, Ref(namespace="element", prefixes=("II",))]
InfoFlowId = Annotated[str, Ref(namespace="element", prefixes=("IF",))]
BeliefUpdateId = Annotated[str, Ref(namespace="element", prefixes=("BU",))]
TableId = Annotated[str, Ref(namespace="element", prefixes=("CT",))]
JudgementId = Annotated[str, Ref(namespace="element", prefixes=("RJ", "FJ"))]
UcaId = Annotated[str, Ref(namespace="element", prefixes=("UCA",))]
SeedId = Annotated[str, Ref(namespace="element", prefixes=("SD",))]
LsId = Annotated[str, Ref(namespace="element", prefixes=("LS",))]
ReqId = Annotated[str, Ref(namespace="element", prefixes=("REQ",))]
ObsId = Annotated[str, Ref(namespace="element", prefixes=("OBS",))]
ClaimId = Annotated[str, Ref(namespace="element", prefixes=("CL",))]
ConflictId = Annotated[str, Ref(namespace="element", prefixes=("CCF",))]
FactorId = Annotated[str, Ref(namespace="element", prefixes=("FAC",))]
AdvId = Annotated[str, Ref(namespace="element", prefixes=("ADV",))]
ActorId = Annotated[str, Ref(namespace="element", prefixes=("A",))]
SpanId = Annotated[str, Ref(namespace="span", prefixes=("SP",))]
ToolId = Annotated[str, Ref(namespace="tool", prefixes=("TL",))]
ToolArgId = Annotated[str, Ref(namespace="tool_arg", prefixes=("TA",))]
RiskRef = Annotated[str, Ref(namespace="risk")]
ElementRef = Annotated[str, Ref(namespace="element")]


class RefField(Frozen):
    """One reference-carrying position in a model.

    `path` is dotted. `[]` marks an item of a variable-length tuple and `[0]`
    a position of a fixed-length tuple, as in `alternatives[][]`.
    """

    path: str
    namespace: str
    prefixes: tuple[str, ...]


# Stands for "no value yet" while walking a type without an instance.
_ABSENT = object()


def _walk(annotation: Any, value: Any, path: str) -> Iterator[tuple[str, Ref, Any]]:
    """Yield (path, ref, value) for every reference position under `annotation`.

    With `_ABSENT` as the value the walk follows every alternative of the type.
    With an instance it follows only the alternatives that hold the value.
    """
    origin = get_origin(annotation)
    if origin is Annotated:
        yield from _walk_annotated(annotation, value, path)
    elif origin in (Union, UnionType):
        yield from _walk_union(get_args(annotation), value, path)
    elif origin is tuple:
        yield from _walk_tuple(get_args(annotation), value, path)
    elif isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield from _walk_model(annotation, value, path)


def _walk_annotated(
    annotation: Any, value: Any, path: str
) -> Iterator[tuple[str, Ref, Any]]:
    inner, *metadata = get_args(annotation)
    ref = next((item for item in metadata if isinstance(item, Ref)), None)
    if ref is None:
        yield from _walk(inner, value, path)
    elif value is _ABSENT or isinstance(value, str):
        yield path, ref, value


def _walk_union(
    members: tuple[Any, ...], value: Any, path: str
) -> Iterator[tuple[str, Ref, Any]]:
    # A string equal to a `Literal` alternative is that literal, not an id.
    if any(get_origin(m) is Literal and value in get_args(m) for m in members):
        return
    for member in members:
        yield from _walk(member, value, path)


def _walk_tuple(
    members: tuple[Any, ...], value: Any, path: str
) -> Iterator[tuple[str, Ref, Any]]:
    if value is not _ABSENT and not isinstance(value, tuple):
        return
    if len(members) == 2 and members[1] is Ellipsis:
        yield from _walk_items(members[0], value, path)
    else:
        yield from _walk_positions(members, value, path)


def _walk_items(member: Any, value: Any, path: str) -> Iterator[tuple[str, Ref, Any]]:
    for item in (_ABSENT,) if value is _ABSENT else value:
        yield from _walk(member, item, f"{path}[]")


def _walk_positions(
    members: tuple[Any, ...], value: Any, path: str
) -> Iterator[tuple[str, Ref, Any]]:
    parts = (_ABSENT,) * len(members) if value is _ABSENT else value
    for index, (member, part) in enumerate(zip(members, parts, strict=True)):
        yield from _walk(member, part, f"{path}[{index}]")


def _walk_model(
    model: type[BaseModel], value: Any, path: str
) -> Iterator[tuple[str, Ref, Any]]:
    if value is not _ABSENT and not isinstance(value, model):
        return
    for name, info in model.model_fields.items():
        part = _ABSENT if value is _ABSENT else getattr(value, name)
        yield from _walk(annotation_of(info), part, f"{path}.{name}" if path else name)


def annotation_of(info: FieldInfo) -> Any:
    # Pydantic moves the metadata of a top-level `Annotated` field into
    # `info.metadata`; put it back so the walk sees one uniform shape.
    if not info.metadata:
        return info.annotation
    return Annotated[(info.annotation, *info.metadata)]


@cache
def reference_fields(model: type[BaseModel]) -> tuple[RefField, ...]:
    """Every position of `model` typed with an ID alias, in declaration order.

    The walk follows nested models, tuples, unions and `Placeholder`
    alternatives. The answer depends on the type alone and is a tuple of frozen
    fields, so each type is walked once.
    """
    return tuple(
        RefField(path=path, namespace=ref.namespace, prefixes=ref.prefixes)
        for path, ref, _ in _walk_model(model, _ABSENT, "")
    )


_HELD_REFERENCES: dict[int, tuple[BaseModel, tuple[tuple[str, str], ...]]] = {}
_HELD_LIMIT = 200_000


def references(value: BaseModel) -> tuple[tuple[str, str], ...]:
    """Every (path, id) that `value` actually holds, in declaration order.

    A frozen model holds tuples and frozen sets only, so one object gives one
    answer. The memory holds the object itself, so an identity match is never a
    recycled address. A model that is not frozen is walked every time.
    """
    held = _HELD_REFERENCES.get(id(value))
    if held is not None and held[0] is value:
        return held[1]
    found = tuple((path, ref) for path, _, ref in _walk_model(type(value), value, ""))
    if not isinstance(value, Frozen):
        return found
    if len(_HELD_REFERENCES) >= _HELD_LIMIT:
        _HELD_REFERENCES.clear()
    _HELD_REFERENCES[id(value)] = (value, found)
    return found


Role = Literal["descriptive", "required", "proposed"]
Basis = Literal["source", "inference", "assumption"]
Implementation = Literal[
    "evidenced", "unknown", "stated_absent", "demonstrated_inadequate"
]


class ProvenanceRef(Frozen):
    """What a record was derived from.

    `answer` names `ANS-n`, `record` a record id at the revision read, `claim`
    a `CL-n` at its revision, `input` a document id, risk id or `TL-n` at
    revision 0, `deterministic` a `DR-n` and `resolution` a `RES-n`.
    """

    kind: Literal["answer", "record", "claim", "input", "deterministic", "resolution"]
    ref: str
    rev: int


class Record(Frozen):
    id: str
    rev: int = 0
    derived_from: tuple[ProvenanceRef, ...] = ()


class EvidenceRef(Frozen):
    kind: Literal["span", "risk", "tool", "tool_arg", "element"]
    ref: str


class Placeholder(Frozen):
    """Marks a link the sources leave open, with what is missing."""

    kind: Literal["placeholder"] = "placeholder"
    missing: str


class CubeEntry(Frozen):
    var: VarId
    values: SortedSet

    def __lt__(self, other: object) -> bool:
        """Order by variable, then by sorted values, so cubes sort."""
        if not isinstance(other, CubeEntry):
            return NotImplemented
        return (self.var, sorted(self.values)) < (other.var, sorted(other.values))


Cube = tuple[CubeEntry, ...]


def cube(entries: Mapping[str, Iterable[str]]) -> Cube:
    """Build a cube from a variable-to-values mapping, sorted by variable."""
    return tuple(
        CubeEntry(var=var, values=frozenset(values))
        for var, values in sorted(entries.items())
    )


class QuestionDeps(Frozen):
    """What an answer or run read, so a change in any of it makes it stale.

    `claims` holds `"<subject>|<attribute>"` pairs, `records` (id, revision)
    pairs, `collections` (query name, digest) pairs, and `sources` (document id,
    digest) pairs.
    """

    claims: SortedSet = frozenset()
    records: tuple[tuple[str, int], ...] = ()
    collections: tuple[tuple[str, str], ...] = ()
    spec_digest: str = ""
    sources: tuple[tuple[str, str], ...] = ()


def deps_digest(d: QuestionDeps) -> str:
    """The sha256 of the canonical JSON of `d` (sorted keys, no spaces)."""
    canonical = json.dumps(
        d.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def deps_changed(held: QuestionDeps, current: QuestionDeps) -> bool:
    """Whether `current` reads something other than `held`, by digest."""
    return deps_digest(held) != deps_digest(current)


class Interval(Frozen):
    """A closed range of seconds."""

    lo: int
    hi: int


_DAY = 86_400
_UNIT_SECONDS = (
    ("second", 1),
    ("minute", 60),
    ("hour", 3_600),
    ("day", _DAY),
    ("week", 7 * _DAY),
)
_MONTH_DAYS = (28, 31)


class Duration(Frozen):
    amount: int
    unit: Literal["second", "minute", "hour", "day", "week", "month"]

    def interval(self) -> Interval:
        """A month spans 28 to 31 days; every other unit is exact."""
        if self.unit == "month":
            shortest, longest = _MONTH_DAYS
            return Interval(
                lo=self.amount * shortest * _DAY, hi=self.amount * longest * _DAY
            )
        exact = self.amount * dict(_UNIT_SECONDS)[self.unit]
        return Interval(lo=exact, hi=exact)


def add(a: Interval, b: Interval) -> Interval:
    return Interval(lo=a.lo + b.lo, hi=a.hi + b.hi)


def compare(a: Interval, b: Interval) -> Literal["lt", "eq", "gt", "unknown"]:
    """Order two intervals, answering only when every member pair agrees."""
    if a.hi < b.lo:
        return "lt"
    if a.lo > b.hi:
        return "gt"
    if a.lo == a.hi == b.lo == b.hi:
        return "eq"
    return "unknown"
