"""Portable reply schemas.

A request asks its children in one reply. The reply schema holds one flat object
per child. The object has a `kind`, the fields of the action's content model and
four fields that carry the non-answers. The content fields are required and
nullable, so a model fills the fields of the branch `kind` names and sets the
other content fields to null. The four non-answer fields are optional: a model
leaves out those its branch does not own. A required key that no branch needs
leaves a grammar-constrained decoder with no legal end of the object until the
model writes all of them.

Each reference field is an `enum` of the aliases of its namespace, so a model
can cite only what the request shows. The schema uses the subset of JSON Schema
that grammar-constrained decoders accept: no union of objects, none of the
keywords in `XGRAMMAR_REJECTED`, and no `pattern` beside a length.

A content field that shares its name with a non-answer field (`reason`, `note`,
`missing_input` or `needs`) keeps its own schema in that slot and stays
required.
"""

import re
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from pydantic import BaseModel

from asago_stpa.aliasing import AliasTable
from asago_stpa.method.replies import AnswerSchema
from asago_stpa.method.spec import ActionSpec

SCHEMA_URI = "https://json-schema.org/draft/2020-12/schema"

# Keywords that a grammar-constrained decoder rejects.
XGRAMMAR_REJECTED = (
    "uniqueItems",
    "contains",
    "minContains",
    "maxContains",
    "format",
    "multipleOf",
    "minProperties",
    "maxProperties",
    "propertyNames",
    "patternProperties",
)

_KINDS = ("answer", "not_applicable", "unknown", "not_assessable")
_NON_ANSWER_FIELDS = ("reason", "note", "missing_input", "needs")

# Keywords that describe a schema without constraining a reply, and keywords
# that a decoder rejects but that cost no meaning: a `set` is a list without
# duplicates, and a date is text that validation parses.
_DROPPED = ("title", "default", "description", "examples", "uniqueItems", "format")

# The keywords whose values hold subschemas: a map of them, a list of them, or
# one. The names under `properties` are not keywords and are never read as such.
_MAPS = ("properties", "$defs", "dependentSchemas")
_LISTS = ("anyOf", "oneOf", "allOf", "prefixItems")
_SINGLES = ("items", "additionalProperties", "not", "if", "then", "else", "contains")

_STEP = re.compile(r"\[\d+\]|\[\]|[^.\[\]]+")
_FIXED = re.compile(r"\[\d+\]")


def wire_schema(
    answer: AnswerSchema,
    aliases: AliasTable,
    extensions: tuple[str, ...],
    restrictions: tuple[tuple[str, tuple[str, ...]], ...] = (),
    not_applicable: bool = True,
) -> dict[str, Any]:
    """The flat reply object of one child.

    `extensions` are the kinds of extra context the child may ask for: when there
    are any, `kind` also allows `missing_context` and `needs` names them.
    `kind` allows `not_applicable` only when `not_applicable` is true.
    `restrictions` pair a content field with the values it may take. The field
    becomes an enum of those values plus null.

    `required` lists `kind` and the content fields. A non-answer field that no
    content field shares a name with is optional.

    Raises `ValueError` when the content model has no portable flat schema.
    """
    name = answer.content.__name__
    fields = _restrict(_content_fields(answer, aliases), restrictions, name)
    content = {
        "kind": _kind(extensions, not_applicable),
        **{field: schema for field, schema in fields.items() if field != "kind"},
    }
    envelope = {
        field: schema
        for field, schema in _non_answer_fields(extensions).items()
        if field not in content
    }
    child = {
        "type": "object",
        "properties": {**content, **envelope},
        "required": list(content),
        "additionalProperties": False,
    }
    problems = portable_problems(child)
    if problems:
        raise ValueError(f"{name} has no portable reply schema: {', '.join(problems)}")
    return child


def reply_schema(
    children: Sequence[tuple[str, ActionSpec]],
    aliases: AliasTable,
    extensions: tuple[tuple[str, tuple[str, ...]], ...],
    restrictions: tuple[tuple[str, tuple[tuple[str, tuple[str, ...]], ...]], ...] = (),
) -> dict[str, Any]:
    """The reply schema of a request: one flat object per child key.

    `extensions` and `restrictions` are keyed by child key. A child without an
    entry has none. The function reads no snapshot, so the caller computes the
    restrictions.

    Raises `ValueError` for a deterministic action, which has no reply.
    """
    wider, narrower = dict(extensions), dict(restrictions)
    props = {
        key: wire_schema(
            _answer_of(spec),
            aliases,
            wider.get(key, ()),
            narrower.get(key, ()),
            spec.not_applicable,
        )
        for key, spec in children
    }
    return {
        "$schema": SCHEMA_URI,
        "type": "object",
        "properties": {
            "children": {
                "type": "object",
                "properties": props,
                "required": list(props),
                "additionalProperties": False,
            }
        },
        "required": ["children"],
        "additionalProperties": False,
    }


def portable_problems(schema: dict[str, Any]) -> tuple[str, ...]:
    """The JSON pointers at which `schema` is not portable.

    A pointer names a union of two or more objects (`anyOf` or `oneOf`), a
    keyword of `XGRAMMAR_REJECTED`, or a `pattern` beside `minLength` or
    `maxLength`. A node reports its own problems before those of its children.
    """
    return tuple(_problems(schema, schema, ()))


def model_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON Schema of `model` with every reference inlined and cleaned.

    The result drops annotation keywords, the keywords a decoder rejects but
    that cost no meaning, and a length that sits beside a `pattern`.

    Raises `ValueError` when the model refers to itself.
    """
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})
    return _transform(_inline(raw, defs, ()), _clean)


def path_steps(path: str) -> tuple[str, ...]:
    """The steps of a reference path: field names and `[]` for a list item.

    Raises `ValueError` for a fixed position such as `pair[0]`, which a reply
    cannot cite.
    """
    steps = tuple(_STEP.findall(path))
    if any(_FIXED.fullmatch(step) for step in steps):
        raise ValueError(f"{path} is a fixed position, which a reply cannot cite")
    return steps


def admits_null(schema: dict[str, Any]) -> bool:
    """Whether `schema` accepts null."""
    branches = schema.get("anyOf", [schema])
    return any(b.get("type") == "null" or None in b.get("enum", ()) for b in branches)


def _answer_of(spec: ActionSpec) -> AnswerSchema:
    if spec.answer is None:
        raise ValueError(f"{spec.name} is deterministic and has no reply schema")
    return spec.answer


def _kind(extensions: tuple[str, ...], not_applicable: bool) -> dict[str, Any]:
    kinds = (
        _KINDS if not_applicable else tuple(k for k in _KINDS if k != "not_applicable")
    )
    if extensions:
        kinds = (*kinds, "missing_context")
    return {"type": "string", "enum": list(kinds)}


def _non_answer_fields(extensions: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    text = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    return {
        "reason": dict(text),
        "note": dict(text),
        "missing_input": dict(text),
        "needs": {"enum": [*extensions, None]},
    }


def _restrict(
    fields: dict[str, dict[str, Any]],
    restrictions: tuple[tuple[str, tuple[str, ...]], ...],
    model_name: str,
) -> dict[str, dict[str, Any]]:
    narrowed = dict(fields)
    for name, allowed in restrictions:
        if name == "kind" or name not in fields:
            raise ValueError(
                f"{name} is not a field of {model_name} that a restriction can narrow"
            )
        narrowed[name] = {"enum": [*allowed, None]}
    return narrowed


def _content_fields(
    answer: AnswerSchema, aliases: AliasTable
) -> dict[str, dict[str, Any]]:
    """The content model's fields as wire fields: aliases in, every field nullable."""
    schema = model_schema(answer.content)
    for path, namespace in _reference_paths(answer).items():
        leaf = _alias_leaf(aliases.enum(namespace))
        schema = _patch(schema, path_steps(path), leaf)
    strict = _transform(schema, _strict)
    return {
        name: field if name == "kind" else _nullable(field)
        for name, field in strict["properties"].items()
    }


def _reference_paths(answer: AnswerSchema) -> dict[str, str]:
    """The namespace of each reference path of the content model."""
    spaces: dict[str, list[str]] = {}
    for ref in answer.references():
        held = spaces.setdefault(ref.path, [])
        if ref.namespace not in held:
            held.append(ref.namespace)
    for path, held in spaces.items():
        if len(held) > 1:
            raise ValueError(
                f"{path} holds ids of two namespaces: {', '.join(sorted(held))}"
            )
    return {path: held[0] for path, held in spaces.items()}


def _patch(
    node: dict[str, Any],
    steps: tuple[str, ...],
    leaf: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """`node` with `leaf` applied to the schema that `steps` reach."""
    if not steps:
        return leaf(node)
    head, rest = steps[0], steps[1:]
    if "anyOf" in node:
        branches = [
            _patch(b, steps, leaf) if _holds(b, head) else b for b in node["anyOf"]
        ]
        return {**node, "anyOf": branches}
    if head == "[]":
        return {**node, "items": _patch(node["items"], rest, leaf)}
    props = node["properties"]
    return {**node, "properties": {**props, head: _patch(props[head], rest, leaf)}}


def _holds(branch: dict[str, Any], head: str) -> bool:
    if head == "[]":
        return "items" in branch
    return head in branch.get("properties", {})


def _alias_leaf(aliases: Sequence[str]) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """A rewrite that turns the id branch of a reference field into an alias enum.

    A handle branch and a null branch stay. When the namespace holds no alias the
    id branch goes, and a field with no branch left allows only null.
    """

    def rewrite(node: dict[str, Any]) -> dict[str, Any]:
        branches = node.get("anyOf", [node])
        rest = [b for b in branches if b.get("type") != "null" and not _is_id(b)]
        held = [{"enum": list(aliases)}] if aliases else []
        return _union([*held, *rest], admits_null(node))

    return rewrite


def _is_id(branch: dict[str, Any]) -> bool:
    """Whether `branch` is a plain string, which is how an id reads."""
    return branch.get("type") == "string" and not {"pattern", "const", "enum"} & set(
        branch
    )


def _union(branches: list[dict[str, Any]], nullable: bool) -> dict[str, Any]:
    if not branches:
        return {"enum": [None]}
    union = branches[0] if len(branches) == 1 else {"anyOf": branches}
    return _nullable(union) if nullable else union


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    """`schema` or null, kept as flat as the schema allows."""
    if admits_null(schema):
        return schema
    if set(schema) == {"enum"}:
        return {"enum": [*schema["enum"], None]}
    if set(schema) == {"anyOf"}:
        return {"anyOf": [*schema["anyOf"], {"type": "null"}]}
    return {"anyOf": [schema, {"type": "null"}]}


def _strict(node: dict[str, Any]) -> dict[str, Any]:
    """An object that lists every property as required and allows no other.

    A property that the model leaves out becomes nullable.
    """
    props = node.get("properties")
    if props is None:
        return node
    required = node.get("required", ())
    return {
        **node,
        "properties": {
            name: schema if name in required else _nullable(schema)
            for name, schema in props.items()
        },
        "required": list(props),
        "additionalProperties": False,
    }


def _clean(node: dict[str, Any]) -> dict[str, Any]:
    drop = {*_DROPPED, "minLength", "maxLength"} if "pattern" in node else _DROPPED
    return {key: value for key, value in node.items() if key not in drop}


def _inline(
    node: dict[str, Any], defs: dict[str, Any], trail: tuple[str, ...]
) -> dict[str, Any]:
    """`node` with each `$ref` replaced by the definition it names."""

    def expand(sub: dict[str, Any]) -> dict[str, Any]:
        if "$ref" not in sub:
            return sub
        name = sub["$ref"].rsplit("/", 1)[-1]
        if name in trail:
            raise ValueError(f"{name} refers to itself, so it has no flat reply schema")
        body = _inline(defs[name], defs, (*trail, name))
        return {**body, **{k: v for k, v in sub.items() if k != "$ref"}}

    return _transform(node, expand)


def _transform(node: Any, fn: Callable[[dict[str, Any]], dict[str, Any]]) -> Any:
    """`fn` applied to every schema node under `node`, children first."""
    if not isinstance(node, dict):
        return node
    rebuilt = {
        key: _map_subschemas(key, value, lambda sub: _transform(sub, fn))
        for key, value in node.items()
    }
    return fn(rebuilt)


def _map_subschemas(key: str, value: Any, fn: Callable[[Any], Any]) -> Any:
    """`value` with `fn` applied to each subschema that keyword `key` holds."""
    shape = _shape(key, value)
    if shape == "map":
        return {name: fn(sub) for name, sub in value.items()}
    if shape == "list":
        return [fn(sub) for sub in value]
    return fn(value) if shape == "one" else value


def _children(node: dict[str, Any]) -> Iterator[tuple[tuple[str, ...], Any]]:
    """The subschemas of `node` with their pointer tokens, in key order."""
    for key, value in node.items():
        yield from _subschemas(key, value)


def _subschemas(key: str, value: Any) -> Iterator[tuple[tuple[str, ...], Any]]:
    shape = _shape(key, value)
    if shape == "map":
        yield from (((key, name), sub) for name, sub in value.items())
    elif shape == "list":
        yield from (((key, str(i)), sub) for i, sub in enumerate(value))
    elif shape == "one":
        yield (key,), value


def _shape(key: str, value: Any) -> str | None:
    """How keyword `key` holds subschemas in `value`: map, list, one or None."""
    if key in _MAPS:
        return "map" if isinstance(value, dict) else None
    if key in _LISTS:
        return "list" if isinstance(value, list) else None
    return "one" if key in _SINGLES else None


def _problems(node: Any, root: dict[str, Any], path: tuple[str, ...]) -> Iterator[str]:
    if not isinstance(node, dict):
        return
    for key in node:
        if _is_problem(node, key, root):
            yield _pointer((*path, key))
    for tokens, sub in _children(node):
        yield from _problems(sub, root, (*path, *tokens))


def _is_problem(node: dict[str, Any], key: str, root: dict[str, Any]) -> bool:
    if key in XGRAMMAR_REJECTED:
        return True
    if key in ("anyOf", "oneOf"):
        branches = node[key]
        return isinstance(branches, list) and _object_count(branches, root) >= 2
    return key == "pattern" and bool({"minLength", "maxLength"} & set(node))


def _object_count(branches: list[Any], root: dict[str, Any]) -> int:
    return sum(_is_object(_resolve(branch, root)) for branch in branches)


def _resolve(branch: Any, root: dict[str, Any]) -> Any:
    """The definition a local `$ref` names, else `branch` itself."""
    if not isinstance(branch, dict) or "$ref" not in branch:
        return branch
    prefix = "#/$defs/"
    ref = branch["$ref"]
    if not ref.startswith(prefix):
        return {}
    return root.get("$defs", {}).get(ref[len(prefix) :], {})


def _is_object(branch: Any) -> bool:
    if not isinstance(branch, dict):
        return False
    kinds = branch.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds]
    return "object" in kinds or "properties" in branch


def _pointer(tokens: tuple[str, ...]) -> str:
    return "".join("/" + t.replace("~", "~0").replace("/", "~1") for t in tokens)
