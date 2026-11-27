"""Decode a reply, restore the branch of each child and resolve its aliases.

A model answers in the flat wire format of `replies.schema`: it fills the fields
of one branch and sets every other field to null. A blank string in a field of
another branch counts as null. `decode` reads the text,
`restore_branch` turns a flat child back into the shape of its model and
`resolve_child` replaces each alias with the id it stands for.
"""

import json
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel

from asago_stpa.aliasing import AliasTable, is_handle
from asago_stpa.method.replies import (
    AnswerSchema,
    MissingContext,
    NotApplicable,
    NotAssessable,
    Unknown,
)
from asago_stpa.model.base import Frozen
from asago_stpa.replies.schema import admits_null, model_schema, path_steps

_NON_ANSWERS: dict[str, type[BaseModel]] = {
    "not_applicable": NotApplicable,
    "unknown": Unknown,
    "not_assessable": NotAssessable,
    "missing_context": MissingContext,
}


class DecodeFailure(Frozen):
    """A reply that is no JSON object with a `children` object."""

    request_id: str
    problems: tuple[str, ...]


class RestrictionError(ValueError):
    """A value outside the set the harness allows for a field."""

    def __init__(self, field: str, value: Any, allowed: tuple[str, ...]) -> None:
        super().__init__(field, value, allowed)
        self.field = field
        self.value = value
        self.allowed = allowed

    def __str__(self) -> str:
        return (
            f"{self.field} is {self.value!r}; expected one of {', '.join(self.allowed)}"
        )


def decode(
    raw: str, children: tuple[str, ...], request_id: str = ""
) -> dict[str, Any] | DecodeFailure:
    """The reply object in `raw`, or the failure that says why there is none.

    The reply must be a JSON object that holds a `children` object. `children`
    are the reply keys the request expects, which the failure names.
    """
    try:
        reply = json.loads(raw)
    except json.JSONDecodeError as error:
        problem = f"{error.msg} at line {error.lineno}, column {error.colno}"
        return DecodeFailure(request_id=request_id, problems=(problem,))
    except RecursionError:
        problem = "the reply is nested too deeply"
        return DecodeFailure(request_id=request_id, problems=(problem,))
    problem = _shape_problem(reply, children)
    if problem is not None:
        return DecodeFailure(request_id=request_id, problems=(problem,))
    return reply


def restore_branch(payload: dict[str, Any], answer: AnswerSchema) -> dict[str, Any]:
    """The child `payload` with the nulls of the other branches removed.

    The `kind` of the child selects the branch. A null stays when the branch
    needs the field or accepts null there. A null of any other field goes, so the
    default of the field applies. When `kind` selects a branch, a blank string
    (empty or only whitespace) in a top-level field that the branch lacks goes
    as well, as a model fills the unused fields with blanks as often as with
    nulls. Any other value that is not null stays, so validation rejects a field
    of another branch.
    """
    model = _branch_model(payload.get("kind"), answer)
    if model is None:
        return _restore_object(payload, {})
    schema = model_schema(model)
    return _restore_object(_without_blank_strangers(payload, schema), schema)


def resolve_child(
    answer: AnswerSchema,
    payload: dict[str, Any],
    aliases: AliasTable,
    restrictions: tuple[tuple[str, tuple[str, ...]], ...] = (),
) -> BaseModel:
    """The typed content of one child, with every alias resolved.

    Resolution touches exactly the fields of `answer.references()`, so free text
    that looks like an alias stays as it is. A handle (`n1`) in an element field
    names a new element and stays. `restrictions` pair a field with the values it
    may take, checked before resolution.

    Raises `RestrictionError` for a value outside its set, `AliasError` for an
    alias that names nothing or belongs to another namespace, and a pydantic
    `ValidationError` when the payload does not fit the model.
    """
    _check_restrictions(payload, restrictions)
    resolved = payload
    for ref in answer.references():
        resolve = _resolver(aliases, ref.namespace)
        resolved = _resolve_at(resolved, path_steps(ref.path), resolve)
    return answer.validate(resolved)


def _shape_problem(reply: Any, children: Sequence[str]) -> str | None:
    if not isinstance(reply, dict):
        return "the reply is not a JSON object"
    if not isinstance(reply.get("children"), dict):
        keys = ", ".join(children)
        return f"the reply needs a 'children' object with the keys {keys}"
    return None


def _branch_model(kind: Any, answer: AnswerSchema) -> type[BaseModel] | None:
    if kind == "answer":
        return answer.content
    return _NON_ANSWERS.get(kind) if isinstance(kind, str) else None


def _is_blank(value: Any) -> bool:
    return isinstance(value, str) and not value.strip()


def _without_blank_strangers(
    payload: dict[str, Any], schema: dict[str, Any]
) -> dict[str, Any]:
    """`payload` without the blank strings of the fields the schema lacks."""
    props = schema["properties"]
    return {k: v for k, v in payload.items() if k in props or not _is_blank(v)}


def _restore_object(value: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    props = schema.get("properties", {})
    required = schema.get("required", ())
    return {
        key: _restore(item, props.get(key, {}))
        for key, item in value.items()
        if not _is_unset(key, item, props, required)
    }


def _is_unset(
    key: str, item: Any, props: dict[str, Any], required: Sequence[str]
) -> bool:
    """Whether `item` is a null that stands for a field the model left out."""
    if item is not None:
        return False
    return key not in props or (key not in required and not admits_null(props[key]))


def _restore(value: Any, schema: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return _restore_object(value, _holding(schema, "properties"))
    if isinstance(value, list):
        items = _holding(schema, "items").get("items", {})
        return [_restore(item, items) for item in value]
    return value


def _holding(schema: dict[str, Any], key: str) -> dict[str, Any]:
    """The schema or the `anyOf` branch of it that carries `key`."""
    branches = [schema, *schema.get("anyOf", ())]
    return next((branch for branch in branches if key in branch), {})


def _check_restrictions(
    payload: dict[str, Any], restrictions: tuple[tuple[str, tuple[str, ...]], ...]
) -> None:
    for field, allowed in restrictions:
        value = payload.get(field)
        if value is not None and value not in allowed:
            raise RestrictionError(field, value, allowed)


def _resolver(aliases: AliasTable, namespace: str) -> Callable[[str], str]:
    def resolve(alias: str) -> str:
        if namespace == "element" and is_handle(alias):
            return alias
        return aliases.resolve(alias, namespace)

    return resolve


def _resolve_at(
    value: Any, steps: tuple[str, ...], resolve: Callable[[str], str]
) -> Any:
    """`value` with `resolve` applied to the text that `steps` reach.

    A value that does not have the shape the steps expect stays as it is, so
    validation reports it.
    """
    if not steps:
        return resolve(value) if isinstance(value, str) else value
    head, rest = steps[0], steps[1:]
    if head == "[]":
        return _resolve_items(value, rest, resolve)
    if isinstance(value, dict) and head in value:
        return {**value, head: _resolve_at(value[head], rest, resolve)}
    return value


def _resolve_items(
    value: Any, steps: tuple[str, ...], resolve: Callable[[str], str]
) -> Any:
    if not isinstance(value, list):
        return value
    return [_resolve_at(item, steps, resolve) for item in value]
