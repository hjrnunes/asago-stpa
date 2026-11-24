"""Lossless tool catalogs and capability seeds.

A catalog comes from an MCP tool listing (`{"tools": [...]}`) or an OpenAPI 3
document. The loader keeps each tool's input schema, output schema and
annotations as canonical JSON of the originals, and projects the input schema
into flat `ToolParam`s. A `$ref` is followed for that projection only; the
stored schema keeps the reference.

Seeding turns a catalog into candidate control actions and domain claims. A
catalog tool is evidence that a capability exists. Seeding never states that
the workflow calls the tool, who may call it, when it completes or what a call
changes, and it never reads the output schema.
"""

import hashlib
import json
from collections.abc import Iterable, Iterator
from itertools import accumulate
from typing import Literal, NamedTuple
from urllib.parse import unquote

from asago_stpa.invariants import InvariantError
from asago_stpa.logic.judgements import UNNUMBERED, canonical, with_handles
from asago_stpa.model.base import EvidenceRef, Frozen
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue
from asago_stpa.model.inputs import ToolCatalog, ToolElement, ToolParam, ToolSpec
from asago_stpa.model.structure import ControlAction, Param

# Tool schemas nest a few levels. A schema that nests deeper, or a chain of
# `$ref`s that long, is a reference loop.
MAX_SCHEMA_DEPTH = 16
MAX_REF_HOPS = 16

_SHAPE = "a tool catalog must be an MCP object with a tools list or an OpenAPI 3 object"
_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
# The keywords a param does not list in `constraints_json`: its type and enum
# have their own fields, and the rest describe children or hold definitions.
_STRUCTURE = frozenset(
    ("type", "enum", "properties", "items", "required", "$defs", "definitions")
)


class SeedResult(Frozen):
    """The candidates seeded from a catalog, with handles for ids."""

    actions: tuple[ControlAction, ...]
    domain_claims: tuple[Claim, ...]


class _Raw(NamedTuple):
    """A tool as read, before its schema is projected.

    `root` is the document that a local `$ref` of the tool's schemas resolves
    against: the input schema of an MCP tool, the whole OpenAPI document.
    """

    name: str
    description: str
    input_schema: dict
    output_schema: dict | None
    annotations: dict
    root: object


class _Site(NamedTuple):
    """Where a schema walk stands: the `$ref` root and the tool for messages."""

    root: object
    where: str


# A set of properties and the names the schema requires of them.
_Part = tuple[dict, list]


def load_catalog(
    data: object, completeness: Literal["complete", "partial"]
) -> ToolCatalog:
    """Load an MCP or OpenAPI 3 tool catalog, keeping the originals as JSON.

    MCP tools keep `inputSchema`, `outputSchema` and `annotations` as canonical
    JSON. An OpenAPI operation becomes one tool named by its `operationId`,
    described by its `summary` or `description`, whose input schema joins its
    parameters and its JSON request body and whose output schema is the lowest
    2xx response with a JSON schema. `params` projects the input schema.

    Raises `ValueError` for a document of neither layout, a malformed tool, a
    `$ref` that names nothing or leaves the document, or two arguments with one
    name. Raises `InvariantError` when a schema nests deeper than
    `MAX_SCHEMA_DEPTH` or a `$ref` chain passes `MAX_REF_HOPS`.
    """
    layout, raws = _read(data)
    return ToolCatalog(
        tools=tuple(_spec(raw) for raw in raws),
        completeness=completeness,
        source_format=layout,
        raw_digest=hashlib.sha256(canonical(data).encode("utf-8")).hexdigest(),
    )


def _read(data: object) -> tuple[Literal["mcp", "openapi"], tuple[_Raw, ...]]:
    if isinstance(data, dict) and "tools" in data:
        return "mcp", _mcp_tools(data["tools"])
    if isinstance(data, dict) and "openapi" in data:
        return "openapi", _openapi_tools(data)
    raise ValueError(_SHAPE)


def _spec(raw: _Raw) -> ToolSpec:
    output = raw.output_schema
    return ToolSpec(
        name=raw.name,
        description=raw.description,
        input_schema_json=canonical(raw.input_schema),
        output_schema_json=None if output is None else canonical(output),
        annotations_json=canonical(raw.annotations),
        params=_flatten(raw),
    )


# MCP.


def _mcp_tools(tools: object) -> tuple[_Raw, ...]:
    if not isinstance(tools, list):
        raise ValueError("tools must be a list")
    return tuple(_mcp_tool(position, raw) for position, raw in enumerate(tools, 1))


def _mcp_tool(position: int, raw: object) -> _Raw:
    if not isinstance(raw, dict):
        raise ValueError(f"tool {position} is not an object")
    name = raw.get("name")
    if not isinstance(name, str) or not name:
        raise ValueError(f"tool {position} has no name")
    schema = _object_field(name, raw, "inputSchema") or {}
    return _Raw(
        name=name,
        description=_text(raw.get("description")),
        input_schema=schema,
        output_schema=_object_field(name, raw, "outputSchema"),
        annotations=_object_field(name, raw, "annotations") or {},
        root=schema,
    )


def _object_field(name: str, raw: dict, key: str) -> dict | None:
    """The object at `key`, None when absent or null."""
    value = raw.get(key)
    if value is not None and not isinstance(value, dict):
        raise ValueError(f"tool {name}: {key} is not an object")
    return value


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


# OpenAPI 3.


def _openapi_tools(doc: dict) -> tuple[_Raw, ...]:
    version = doc.get("openapi")
    if not (isinstance(version, str) and version.startswith("3.")):
        raise ValueError("only OpenAPI 3 documents are read")
    paths = {} if doc.get("paths") is None else doc["paths"]
    if not isinstance(paths, dict):
        raise ValueError("paths must be an object")
    return tuple(_operations(doc, paths))


def _operations(doc: dict, paths: dict) -> Iterator[_Raw]:
    """The operations in document order; other keys of a path item are skipped."""
    for path, item in paths.items():
        if isinstance(item, dict):
            for method, op in item.items():
                if method in _METHODS and isinstance(op, dict):
                    yield _operation(doc, path, method, item, op)


def _operation(doc: dict, path: str, method: str, item: dict, op: dict) -> _Raw:
    ident = op.get("operationId")
    name = ident if isinstance(ident, str) and ident else f"{method} {path}"
    parts = [_parameter_part(p) for p in _parameters(doc, item, op, name)]
    parts.append(_body_part(_body_schema(doc, op, name), doc, name))
    return _Raw(
        name=name,
        description=_describe(op),
        input_schema=_merged(parts, name),
        output_schema=_output_schema(doc, op, name),
        annotations={},
        root=doc,
    )


def _describe(op: dict) -> str:
    """The summary, else the description, else nothing."""
    texts = (op.get("summary"), op.get("description"))
    return next((t for t in texts if isinstance(t, str) and t), "")


def _listed(node: dict) -> tuple[dict, ...]:
    listed = node.get("parameters")
    if not isinstance(listed, list):
        return ()
    return tuple(p for p in listed if isinstance(p, dict))


def _parameters(doc: dict, item: dict, op: dict, where: str) -> tuple[dict, ...]:
    """The parameters of the path item and the operation; the operation's own
    replaces a path-level one with the same name and location."""
    found: dict[tuple[object, str], dict] = {}
    for raw in (*_listed(item), *_listed(op)):
        param = _deref(raw, doc, where)
        if not isinstance(param.get("name"), str):
            raise ValueError(f"tool {where}: a parameter has no name")
        found[(param.get("in"), param["name"])] = param
    return tuple(found.values())


def _parameter_part(param: dict) -> _Part:
    schema = param.get("schema")
    name = param["name"]
    required = [name] if param.get("required") is True else []
    return {name: schema if isinstance(schema, dict) else {}}, required


def _body_schema(doc: dict, op: dict, where: str) -> dict | None:
    body = op.get("requestBody")
    if not isinstance(body, dict):
        return None
    return _json_schema(_deref(body, doc, where))


def _body_part(schema: dict | None, doc: dict, where: str) -> _Part:
    """The request body's properties; any other body is the argument `body`."""
    if schema is None:
        return {}, []
    node = _deref(schema, doc, where)
    properties = node.get("properties")
    if not isinstance(properties, dict):
        return {"body": schema}, []
    return dict(properties), [n for n in _required_list(node) if isinstance(n, str)]


def _required_list(node: dict) -> list:
    required = node.get("required")
    return required if isinstance(required, list) else []


def _merged(parts: Iterable[_Part], where: str) -> dict:
    """One object schema from the parts; an argument may appear only once."""
    properties: dict = {}
    required: list = []
    for found, names in parts:
        for key in found:
            if key in properties:
                raise ValueError(f"tool {where}: the argument {key!r} is defined twice")
        properties.update(found)
        required.extend(names)
    schema: dict = {"type": "object", "properties": properties}
    if required:
        schema["required"] = list(dict.fromkeys(required))
    return schema


def _output_schema(doc: dict, op: dict, where: str) -> dict | None:
    """The schema of the lowest 2xx response that has a JSON schema."""
    responses = op.get("responses")
    if not isinstance(responses, dict):
        return None
    for code in sorted((c for c in responses if str(c).startswith("2")), key=str):
        schema = _response_schema(doc, responses[code], where)
        if schema is not None:
            return schema
    return None


def _response_schema(doc: dict, response: object, where: str) -> dict | None:
    if not isinstance(response, dict):
        return None
    return _json_schema(_deref(response, doc, where))


def _json_schema(holder: dict) -> dict | None:
    """The schema of the first JSON media type of a request body or response,
    `application/json` before the `+json` types."""
    content = holder.get("content")
    if not isinstance(content, dict):
        return None
    for media in _json_media(content):
        entry = content[media]
        schema = entry.get("schema") if isinstance(entry, dict) else None
        if isinstance(schema, dict):
            return schema
    return None


def _media_type(media: str) -> str:
    return media.split(";")[0].strip().lower()


def _json_media(content: dict) -> list[str]:
    kinds = [
        media
        for media in content
        if _media_type(media) == "application/json"
        or _media_type(media).endswith("+json")
    ]
    return sorted(kinds, key=lambda media: _media_type(media) != "application/json")


# References.


def _deref(node: dict, root: object, where: str) -> dict:
    """`node` with its `$ref` chain followed.

    Keywords beside a `$ref` override the target's. The first `$ref` stays in
    the result as a keyword, so the projection shows where a node came from.
    """
    first = node.get("$ref")
    current = node
    for _ in range(MAX_REF_HOPS + 1):
        ref = current.get("$ref")
        if not isinstance(ref, str):
            return current if first is None else {**current, "$ref": first}
        beside = {key: value for key, value in current.items() if key != "$ref"}
        current = {**_target(root, ref, where), **beside}
    raise InvariantError(
        f"tool {where}: more than {MAX_REF_HOPS} chained $ref hops; "
        "the references form a loop"
    )


def _target(root: object, ref: str, where: str) -> dict:
    """The schema a local `$ref` names in `root`."""
    if ref != "#" and not ref.startswith("#/"):
        raise ValueError(
            f"tool {where}: cannot follow $ref {ref!r}; only local references are read"
        )
    node = root
    for token in _tokens(ref):
        node = node.get(token) if isinstance(node, dict) else None
    if not isinstance(node, dict):
        raise ValueError(f"tool {where}: $ref {ref!r} names no schema")
    return node


def _tokens(ref: str) -> tuple[str, ...]:
    """The unescaped path of a `#/...` JSON pointer."""
    if ref == "#":
        return ()
    return tuple(
        unquote(token).replace("~1", "/").replace("~0", "~")
        for token in ref[2:].split("/")
    )


# Flattening.


def _flatten(raw: _Raw) -> tuple[ToolParam, ...]:
    """A param for every typed node below the root of the input schema."""
    site = _Site(raw.root, raw.name)
    top = _deref(raw.input_schema, raw.root, raw.name)
    return tuple(_below(top, "", "", site, 0))


def _below(
    node: dict, pointer: str, name: str, site: _Site, depth: int
) -> list[ToolParam]:
    """The params under `node`: its properties, then its array items.

    A pointer names the node as reached from the root, through any `$ref`.
    """
    required = frozenset(n for n in _required_list(node) if isinstance(n, str))
    properties = node.get("properties")
    found: list[ToolParam] = []
    for key, child in properties.items() if isinstance(properties, dict) else ():
        where = f"{pointer}/properties/{_escape(key)}"
        found += _visit(
            child, where, _join(name, key), key in required, site, depth + 1
        )
    return found + _visit(
        node.get("items"), f"{pointer}/items", f"{name}[]", False, site, depth + 1
    )


def _visit(
    child: object, pointer: str, name: str, required: bool, site: _Site, depth: int
) -> list[ToolParam]:
    if not isinstance(child, dict):
        return []
    if depth > MAX_SCHEMA_DEPTH:
        raise InvariantError(
            f"tool {site.where}: the schema nests past the depth bound of "
            f"{MAX_SCHEMA_DEPTH}; a $ref may loop"
        )
    node = _deref(child, site.root, site.where)
    own = [_param(node, pointer, name, required)] if _is_typed(node) else []
    return own + _below(node, pointer, name, site, depth)


def _join(name: str, key: str) -> str:
    return f"{name}.{key}" if name else key


def _escape(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _is_typed(node: dict) -> bool:
    return "type" in node or "enum" in node


def _param(node: dict, pointer: str, name: str, required: bool) -> ToolParam:
    other = {key: value for key, value in node.items() if key not in _STRUCTURE}
    return ToolParam(
        pointer=pointer,
        name=name,
        json_type=_type_name(node.get("type")),
        enum_json=canonical(node["enum"]) if "enum" in node else None,
        required=required,
        constraints_json=canonical(other),
    )


def _type_name(kind: object) -> str | None:
    """The type keyword; a list of types stays as its JSON."""
    if kind is None or isinstance(kind, str):
        return kind
    return canonical(kind)


# Elements.


def tool_elements(catalog: ToolCatalog | None) -> tuple[ToolElement, ...]:
    """`TL-n` for each tool and `TA-n` for each param, in catalog order.

    Each tool is followed by its params. `TA` numbers run across all tools.
    """
    if catalog is None:
        return ()
    before = list(accumulate((len(tool.params) for tool in catalog.tools), initial=0))
    return tuple(
        element
        for index, tool in enumerate(catalog.tools)
        for element in _elements_of(index + 1, tool, before[index])
    )


def _elements_of(number: int, tool: ToolSpec, before: int) -> tuple[ToolElement, ...]:
    """The tool element and its param elements; `before` counts earlier params."""
    head = ToolElement(
        id=f"TL-{number}", kind="tool", tool=tool.name, name=tool.name, pointer=None
    )
    args = tuple(
        ToolElement(
            id=f"TA-{before + offset}",
            kind="tool_arg",
            tool=tool.name,
            name=param.name,
            pointer=param.pointer,
        )
        for offset, param in enumerate(tool.params, 1)
    )
    return (head, *args)


# Seeds.


class _Bound(NamedTuple):
    """A catalog tool with the ids of its element and its params' elements."""

    tool: ToolSpec
    tool_id: str
    arg_ids: tuple[str, ...]


def seed_from_tool_schemas(
    catalog: ToolCatalog | None, elements: tuple[ToolElement, ...]
) -> SeedResult:
    """Seed candidates from the catalog; `elements` give the ids to cite.

    Each tool whose annotations do not set `readOnlyHint` to true gives one
    unconfirmed control action labelled with its name and bound to its params.
    Each enum or boolean param gives one exhaustive domain claim. Nothing else
    is stated: not invocation, authorisation, completion or effect.

    Raises `ValueError` when `elements` do not match the catalog.
    """
    if catalog is None:
        return SeedResult(actions=(), domain_claims=())
    bound = _bind(catalog, elements)
    return SeedResult(
        actions=with_handles(_action(b) for b in bound if not _read_only(b.tool)),
        domain_claims=with_handles(c for b in bound for c in _domain_claims(b)),
    )


def _bind(catalog: ToolCatalog, elements: tuple[ToolElement, ...]) -> list[_Bound]:
    """Pair each tool and param with its element, which must match in order."""
    tool_els = [e for e in elements if e.kind == "tool"]
    arg_els = [e for e in elements if e.kind == "tool_arg"]
    _check_counts(catalog, len(tool_els), len(arg_els))
    bound, start = [], 0
    for tool, head in zip(catalog.tools, tool_els, strict=True):
        args = arg_els[start : start + len(tool.params)]
        start += len(tool.params)
        _check_elements(tool, head, args)
        bound.append(_Bound(tool, head.id, tuple(a.id for a in args)))
    return bound


def _check_counts(catalog: ToolCatalog, tools: int, args: int) -> None:
    wanted = (len(catalog.tools), sum(len(tool.params) for tool in catalog.tools))
    if (tools, args) != wanted:
        raise ValueError(
            "the tool elements do not match the catalog: expected "
            f"{wanted[0]} tools and {wanted[1]} arguments, got {tools} and {args}"
        )


def _check_elements(tool: ToolSpec, head: ToolElement, args: list[ToolElement]) -> None:
    wanted = [(tool.name, p.name, p.pointer) for p in tool.params]
    found = [(a.tool, a.name, a.pointer) for a in args]
    if head.name != tool.name or found != wanted:
        raise ValueError(f"the tool elements do not match the tool {tool.name}")


def _read_only(tool: ToolSpec) -> bool:
    notes = json.loads(tool.annotations_json)
    return isinstance(notes, dict) and notes.get("readOnlyHint") is True


def _action(bound: _Bound) -> ControlAction:
    """A candidate action; the fields the catalog cannot know take the neutral
    value, and `confirmed=False` leaves them for a later step to settle."""
    return ControlAction(
        id=UNNUMBERED,
        issuer=None,
        label=bound.tool.name,
        params=tuple(
            Param(name=param.name, tool_arg=arg_id)
            for param, arg_id in zip(bound.tool.params, bound.arg_ids, strict=True)
        ),
        temporality="discrete",
        is_stop_command=False,
        role="descriptive",
        basis="source",
        evidence=(EvidenceRef(kind="tool", ref=bound.tool_id),),
        confirmed=False,
        seeded_from=bound.tool_id,
    )


def _domain_claims(bound: _Bound) -> Iterator[Claim]:
    for param, arg_id in zip(bound.tool.params, bound.arg_ids, strict=True):
        items = _domain_items(param)
        if items:
            yield _domain_claim(arg_id, items)


def _domain_items(param: ToolParam) -> frozenset[str]:
    """The values an enum lists, or `true` and `false` for a boolean."""
    if param.enum_json is None:
        return (
            frozenset(("true", "false"))
            if param.json_type == "boolean"
            else frozenset()
        )
    values = json.loads(param.enum_json)
    if not isinstance(values, list):
        return frozenset()
    return frozenset(v if isinstance(v, str) else canonical(v) for v in values)


def _domain_claim(arg_id: str, items: frozenset[str]) -> Claim:
    return Claim(
        id=UNNUMBERED,
        subject=arg_id,
        attribute="domain",
        scope=ClaimScope(items=items, exhaustive=True),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="source",
        evidence=(EvidenceRef(kind="tool_arg", ref=arg_id),),
        rationale=None,
    )
