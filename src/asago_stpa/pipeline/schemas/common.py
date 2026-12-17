"""Types and helpers shared by the stage schemas."""

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints

from asago_stpa.model.base import SpanId

# The id a model gives a record it creates in one reply. Code replaces it with a
# canonical id (`L-1`, `E-2`) once the reply passes its validators.
TempId = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$"
    ),
]

# A reference to another record. It names a temp id of the same reply or the
# canonical id of a record a frozen stage already holds.
RefStr = Annotated[str, StringConstraints(min_length=1, max_length=40)]
# A risk id comes from the input and has no length bound.
RiskRefStr = Annotated[str, StringConstraints(min_length=1)]

Spans = tuple[SpanId, ...]

# A context variable offers at most this many values; Stage 3 asks for no more.
MAX_VALUES = 3

# The field-level evidence gap that replaces the v1 non-answer envelope.
EvidenceStatus = Literal["evidenced", "inferred", "stated_absent", "unstated"]


def output_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON Schema a stage call sends as its reply format."""
    return model.model_json_schema()


_ANNOTATIONS = ("title", "default", "description", "examples")


def wire_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The reply format a request sends: `output_schema` with every `$ref`
    inlined, the annotation keywords dropped, and any length bound that sits
    beside a `pattern` removed. A grammar-constrained decoder rejects a
    pattern beside a length, and some gateways reject `$defs` references."""
    raw = output_schema(model)
    defs = raw.pop("$defs", {})
    return _wire(raw, defs)


def _wire(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, list):
        return [_wire(item, defs) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return _wire(defs[node["$ref"].rsplit("/", 1)[1]], defs)
    return _wire_object(node, defs)


def _wire_object(node: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    drop = _ANNOTATIONS
    if "pattern" in node:
        drop = (*drop, "minLength", "maxLength")
    return {
        key: _wire_properties(value, defs)
        if key == "properties"
        else _wire(value, defs)
        for key, value in node.items()
        if key not in drop
    }


def _wire_properties(props: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    """The field names of an object are not keywords, so none is dropped."""
    return {name: _wire(schema, defs) for name, schema in props.items()}


def schema_digest(model: type[BaseModel]) -> str:
    """The sha256 of the canonical JSON of `output_schema(model)`."""
    text = json.dumps(output_schema(model), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()
