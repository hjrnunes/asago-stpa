"""Decode a reply, restore the branch of each child and resolve its aliases.

A model answers in the flat wire format of `replies.schema`: it fills the fields
of one branch, sets the other content fields to null and leaves out the
non-answer fields its branch does not own. A model also fills the fields of the
other branches with blanks, text, empty lists and echoes of the kind, and it
may put the explanation of a non-answer in another non-answer field. So `kind`
wins: once it selects a branch, the fields that branch does not own stop
counting, and a lone explanation moves to the field the branch owns (see
`restore_branch`). `decode` reads the text, `restore_branch` turns
a flat child back into the shape of its model and `resolve_child` replaces each
alias with the id it stands for. A literal that the content model allows in a
reference field, such as `system`, is no alias and stays as it is.
"""

import json
import re
from collections.abc import Callable, Collection, Iterator, Sequence
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel

from asago_stpa.acquire.protocol import TransportInfo
from asago_stpa.aliasing import AliasError, AliasTable, is_handle
from asago_stpa.idwords import kind_of, takes
from asago_stpa.method.replies import (
    AnswerSchema,
    MissingContext,
    NotApplicable,
    NotAssessable,
    Unknown,
)
from asago_stpa.model.base import Frozen, RefField
from asago_stpa.replies.placeholders import (
    fragment_fields,
    non_answer_way_out,
    placeholder_fields,
)
from asago_stpa.replies.schema import admits_null, model_schema, path_steps

# The wire fields that carry the non-answers, beside the content fields.
_ENVELOPE = ("reason", "note", "missing_input", "needs")
# The non-answers whose `needs` can turn them into a request for context.
_READ_AS_REQUEST = ("unknown", "not_assessable")
# The text field that each non-answer owns.
_EXPLANATION_OF = {
    "not_applicable": "reason",
    "unknown": "note",
    "not_assessable": "missing_input",
}
# What a bare `unknown` or `not_assessable` records as its explanation.
NOT_GIVEN = "not given"
# The non-answers that a model may end with no explanation at all.
_STATED_WITHOUT_TEXT = ("unknown", "not_assessable")
# The text field that each kind with an explanation owns, a request for context
# beside the three non-answers.
_OWNED_TEXT = {**_EXPLANATION_OF, "missing_context": "missing_input"}
_NON_ANSWERS: dict[str, type[BaseModel]] = {
    "not_applicable": NotApplicable,
    "unknown": Unknown,
    "not_assessable": NotAssessable,
    "missing_context": MissingContext,
}


# Why a reply that is not valid JSON ended where it did: the output limit cut it
# off, or the limit was used up before the first character of the reply.
Cause = Literal["cut_off", "empty_on_limit"]


class DecodeFailure(Frozen):
    """A reply that is no JSON object with a `children` object."""

    request_id: str
    problems: tuple[str, ...]
    cause: Cause | None = None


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


# A reply that ends in this many whitespace characters is a runaway: the decoder
# kept writing blanks until the token cap. A valid reply never ends so, however
# it is indented.
RUNAWAY_WHITESPACE = 256

# The problem of a runaway reply that finished no child. The parser's message
# names a line number of blanks, which tells a model nothing.
RUNAWAY_PROBLEM = (
    "the reply ended in blank characters (spaces and line breaks) before it "
    "finished a child. Write the JSON object at once, with no more than one "
    "space or line break between its parts"
)

# What the correction says for each cause. The parser's message names a column
# number, which tells a model nothing about a reply that stopped short.
CAUSE_PROBLEMS: dict[Cause, str] = {
    "cut_off": (
        "the reply was cut off before the JSON was finished. Answer in fewer "
        "words, and keep each statement short, so the whole object fits"
    ),
    "empty_on_limit": (
        "the reply was empty: the output limit was used up before the JSON "
        "began. Spend less of the output on reasoning and start the JSON sooner"
    ),
}

_ROOT = re.compile(r'\s*\{\s*"children"\s*:\s*\{')
_SEPARATOR = re.compile(r"\s*(,)?\s*")
_COLON = re.compile(r"\s*:\s*")


def _is_runaway(raw: str) -> bool:
    tail = raw[-RUNAWAY_WHITESPACE:]
    return len(tail) == RUNAWAY_WHITESPACE and not tail.strip()


def _finished_children(raw: str) -> dict[str, Any] | None:
    """The children of a runaway reply that the model wrote in full, or None.

    A model that runs away stops writing JSON at some point and then writes
    blanks. Each child up to that point is a complete value, so it keeps its
    answer; the child that was under way is dropped, never closed, so no
    guessed text reaches validation. The dropped children are missing from the
    reply, and each reopens its question.
    """
    root = _ROOT.match(raw)
    if root is None:
        return None
    scan = json.JSONDecoder().raw_decode
    children: dict[str, Any] = {}
    pos = root.end()
    try:
        while True:
            pos = _SEPARATOR.match(raw, pos).end()  # type: ignore[union-attr]
            if raw.startswith("}", pos):
                break
            name, pos = scan(raw, pos)
            if not isinstance(name, str):
                break
            pos = _COLON.match(raw, pos).end()  # type: ignore[union-attr]
            value, pos = scan(raw, pos)
            children[name] = value
    except (json.JSONDecodeError, AttributeError):
        pass
    return children or None


def decode_cause(
    raw: str, error: json.JSONDecodeError, detail: TransportInfo | None
) -> Cause | None:
    """Why the reply stopped short, or None when the text shows no cut.

    A reply cut at the output limit reports `length`. A reply that reports
    nothing, as a replayed one does, is cut when its error lies at the end of
    the text or inside a string that never closes.
    """
    info = detail or TransportInfo()
    if info.finish_reason == "length":
        reasoned = (info.reasoning_tokens or 0) > 0
        return "cut_off" if raw.strip() or not reasoned else "empty_on_limit"
    if not raw.strip():
        return None
    at_end = error.pos >= len(raw.rstrip())
    if error.msg.startswith("Unterminated string") or at_end:
        return "cut_off"
    return None


def decode(
    raw: str,
    children: tuple[str, ...],
    request_id: str = "",
    detail: TransportInfo | None = None,
) -> dict[str, Any] | DecodeFailure:
    """The reply object in `raw`, or the failure that says why there is none.

    The reply must be a JSON object that holds a `children` object. `children`
    are the reply keys the request expects, which the failure names. A reply that
    is not valid JSON and ends in a whitespace runaway (`RUNAWAY_WHITESPACE`)
    keeps the children written in full before it; with none, the failure says so
    (`RUNAWAY_PROBLEM`). `detail` is what the transport reported; with it the
    failure names the cause of a reply that stopped short (`decode_cause`).
    """
    try:
        reply = json.loads(raw)
    except json.JSONDecodeError as error:
        if _is_runaway(raw):
            finished = _finished_children(raw)
            if finished is not None:
                return {"children": finished}
            return DecodeFailure(request_id=request_id, problems=(RUNAWAY_PROBLEM,))
        problem = f"{error.msg} at line {error.lineno}, column {error.colno}"
        cause = decode_cause(raw, error, detail)
        return DecodeFailure(request_id=request_id, problems=(problem,), cause=cause)
    except RecursionError:
        problem = "the reply is nested too deeply"
        return DecodeFailure(request_id=request_id, problems=(problem,))
    problem = _shape_problem(reply, children)
    if problem is not None:
        return DecodeFailure(request_id=request_id, problems=(problem,))
    return reply


def restore_branch(payload: dict[str, Any], answer: AnswerSchema) -> dict[str, Any]:
    """The child `payload` with the fields of the other branches removed.

    The `kind` of the child selects the branch, and `kind` wins over the fields
    of the other branches. A null stays when the branch needs the field or
    accepts null there. A null of any other field goes, so the default of the
    field applies. When `kind` selects a branch:

    - Each of `reason`, `note`, `missing_input` and `needs` that the branch does
      not own goes, whatever its value. A content field of the same name stays.
    - Under `not_applicable`, `unknown`, `not_assessable` and `missing_context`
      (which owns `missing_input` and `needs`), when the field the branch owns
      (`reason`, `note` or `missing_input`) is absent, null or blank and exactly
      one of the other two of these three holds text, that text becomes the owned
      field. Text is a string with a non-blank character. `needs` never moves.
      With two sources, or with text already in the owned field, nothing moves.
    - A `missing_context` whose `missing_input` is still absent, null or blank
      records "not given" there. An `unknown` or `not_assessable` does so when
      its owned field is absent or null.
    - A blank string (empty or only whitespace) in any other top-level field that
      the branch lacks goes.
    - Under a non-answer `kind`, any other top-level field that the branch lacks
      also goes when it is empty (`[]`, `{}`, `false`) or repeats the kind. A
      field with content stays, so validation rejects it.
    - Under `answer`, an unknown field with any other value stays, so validation
      rejects it.

    A null item of a list goes when the item type does not accept null. A list
    that is then too short fails validation.
    """
    kind = payload.get("kind")
    model = _branch_model(kind, answer)
    if model is None:
        return _restore_object(payload, {})
    schema = model_schema(model)
    promoted = _not_given(_promote_explanation(payload, kind), kind)
    return _restore_object(_without_strangers(promoted, schema, kind), schema)


def names_context(payload: dict[str, Any]) -> bool:
    """Whether the child is a non-answer that names a kind of context in `needs`.

    Only `not_assessable` and `unknown` qualify: they are the kinds a model
    picks when it means to ask for context. A `not_applicable` child says the
    question does not fit, and `missing_context` already asks.
    """
    needs = payload.get("needs")
    return (
        payload.get("kind") in _READ_AS_REQUEST
        and isinstance(needs, str)
        and bool(needs.strip())
    )


def as_context_request(
    payload: dict[str, Any], offered: Collection[str], widened: Collection[str]
) -> dict[str, Any]:
    """The child `payload`, read as `missing_context` when it asks for context.

    A `not_assessable` or `unknown` child whose `needs` names a kind in `offered`
    that the view was not yet widened with (`widened`) asks for that kind: the
    intent wins over the `kind`, as in `restore_branch`. Every other child comes
    back as it is, so a `needs` that is blank, not offered or already shown
    leaves a plain non-answer.
    """
    if not names_context(payload):
        return payload
    needs = payload["needs"]
    if needs not in offered or needs in widened:
        return payload
    return {**payload, "kind": "missing_context", "missing_input": _lacking(payload)}


def _lacking(payload: dict[str, Any]) -> str:
    """What the non-answer says the view lacks: its first text among
    `missing_input`, `note` and `reason`, else the kind it needs."""
    texts = (payload.get(name) for name in ("missing_input", "note", "reason"))
    return next(
        (t for t in texts if isinstance(t, str) and t.strip()), payload["needs"]
    )


def resolve_child(
    answer: AnswerSchema,
    payload: dict[str, Any],
    aliases: AliasTable,
    restrictions: tuple[tuple[str, tuple[str, ...]], ...] = (),
) -> BaseModel:
    """The typed content of one child, with every alias resolved.

    Resolution touches exactly the fields of `answer.references()`, so free text
    that looks like an alias stays as it is. A handle (`n1`) in an element field
    names a new element and stays. A literal that the content model allows in a
    reference field (`system` in `subject: EntityId | Literal["system"]`) stays.
    `restrictions` pair a field with the values it may take, checked before
    resolution.

    Raises `RestrictionError` for a value outside its set, `AliasError` for an
    alias that names nothing or belongs to another namespace, a pydantic
    `ValidationError` when the payload does not fit the model, and
    `PlaceholderError` when an answer holds a free text with no letter and no
    digit (see `replies.placeholders`).
    """
    _check_restrictions(payload, restrictions)
    references = answer.references()
    resolved = payload
    if references:
        schema = model_schema(answer.content)
        rules = tuple(
            _Rule(ref, path_steps(ref.path), _literals_at(schema, path_steps(ref.path)))
            for ref in _merged(references)
        )
        _refuse_bad_aliases(payload, aliases, rules)
        for rule in rules:
            resolve = _resolver(aliases, rule.ref.namespace, rule.literals)
            resolved = _resolve_at(resolved, rule.steps, resolve)
    return _refuse_placeholders(answer, answer.validate(resolved))


class PlaceholderError(ValueError):
    """Free-text fields of an answer that hold a placeholder, such as `...`.

    `found` pairs the path of each such field with its text. `fragments` pairs
    the path of each sentence field that stops before its main clause with its
    text. `way_out` is the sentence that says how the reply may decline instead."""

    def __init__(
        self,
        found: tuple[tuple[str, str], ...],
        way_out: str,
        fragments: tuple[tuple[str, str], ...] = (),
    ) -> None:
        super().__init__(found, way_out, fragments)
        self.found = found
        self.way_out = way_out
        self.fragments = fragments

    def __str__(self) -> str:
        held = (*self.found, *self.fragments)
        return "; ".join(f"{path}: holds {text!r}" for path, text in held)


def _refuse_placeholders(answer: AnswerSchema, content: BaseModel) -> BaseModel:
    """`content`, or a `PlaceholderError` when it is an answer with a free-text
    field that has no words. The envelope of a non-answer is never read."""
    if isinstance(content, answer.content):
        found, fragments = placeholder_fields(content), fragment_fields(content)
        if found or fragments:
            way_out = non_answer_way_out(answer.content)
            raise PlaceholderError(found, way_out, fragments)
    return content


class ReplyAliasError(AliasError):
    """The bad aliases of one child. The attributes of `AliasError` describe the
    first one; the text names every reference field that holds a bad alias."""

    def __init__(
        self, alias: str, expected: str, actual: str | None, text: str
    ) -> None:
        super().__init__(alias, expected, actual)
        self.args = (alias, expected, actual, text)
        self.text = text

    def __str__(self) -> str:
        return self.text


class _Rule(NamedTuple):
    ref: RefField
    steps: tuple[str, ...]
    literals: frozenset[str]


def _merged(references: Sequence[RefField]) -> tuple[RefField, ...]:
    """One rule for each path and namespace. Rules that share both take the
    prefixes of each, and a rule with no prefixes takes any."""
    held: dict[tuple[str, str], tuple[str, ...]] = {}
    for ref in references:
        key = (ref.path, ref.namespace)
        if key not in held:
            held[key] = ref.prefixes
        elif held[key] and ref.prefixes:
            held[key] = tuple(dict.fromkeys((*held[key], *ref.prefixes)))
        else:
            held[key] = ()
    return tuple(
        RefField(path=p, namespace=n, prefixes=x) for (p, n), x in held.items()
    )


def _strings_at(
    value: Any, steps: tuple[str, ...], path: str
) -> Iterator[tuple[str, str]]:
    """The (reply path, text) pairs that `steps` reach. The path counts the
    indexes of lists, as a validation error does, except the index of the list
    that holds the texts, so that a field has one path."""
    if not steps:
        if isinstance(value, str):
            yield path, value
        return
    head, rest = steps[0], steps[1:]
    if head == "[]" and isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings_at(item, rest, f"{path}.{index}" if rest else path)
    elif isinstance(value, dict) and head in value:
        yield from _strings_at(value[head], rest, f"{path}.{head}")


def _bad_in(
    payload: Any, aliases: AliasTable, rule: _Rule
) -> list[tuple[str, AliasError]]:
    resolve = _resolver(aliases, rule.ref.namespace, rule.literals)
    bad: list[tuple[str, AliasError]] = []
    for path, text in _strings_at(payload, rule.steps, "answer"):
        try:
            resolve(text)
        except AliasError as error:
            bad.append((path, error))
    return bad


def _field_problem(
    aliases: AliasTable, ref: RefField, bad: list[tuple[str, AliasError]]
) -> str:
    """What one reference field holds that it must not, and what it takes."""
    path, first = bad[0]
    more = f", and {len(bad) - 1} more" if len(bad) > 1 else ""
    examples = aliases.examples(ref.namespace, ref.prefixes)
    return (
        f"{path} holds {first.alias!r}, which is "
        f"{kind_of(first.alias, first.actual)}{more}; "
        f"it takes {takes(ref.namespace, ref.prefixes, examples)}"
        f"{'' if examples else _none_held(ref)}"
    )


def _none_held(ref: RefField) -> str:
    """The sentence end for a field whose view holds no id to write there."""
    return ", and this request holds none" + (
        "; write [] there" if ref.path.endswith("[]") else ""
    )


def _refuse_bad_aliases(
    payload: Any, aliases: AliasTable, rules: tuple[_Rule, ...]
) -> None:
    found = [(rule.ref, _bad_in(payload, aliases, rule)) for rule in rules]
    found = [(ref, bad) for ref, bad in found if bad]
    if found:
        first = found[0][1][0][1]
        text = "; ".join(_field_problem(aliases, ref, bad) for ref, bad in found)
        raise ReplyAliasError(first.alias, first.expected, first.actual, text)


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


def _promote_explanation(payload: dict[str, Any], kind: str) -> dict[str, Any]:
    """`payload` with a lone explanation moved to the field `kind` owns.

    The explanation is the text of the one field among `reason`, `note` and
    `missing_input` that the branch does not own. The field that the branch owns
    must be absent, null or blank.
    """
    owned = _OWNED_TEXT.get(kind)
    if owned is None or not _lacks_text(payload.get(owned)):
        return payload
    sources = _texts_beside(payload, owned)
    return {**payload, owned: sources[0]} if len(sources) == 1 else payload


def _not_given(payload: dict[str, Any], kind: str) -> dict[str, Any]:
    """`payload` with `NOT_GIVEN` in the field that `kind` owns when an `unknown`
    or a `not_assessable` leaves it absent or null and no other field has text
    to move there. The status is the model's own; only its explanation is
    missing. A blank string stays as it is. A `missing_context` gets it for
    `missing_input` when that is absent, null or blank: its `needs` is the
    request, and the engine can widen the view without the explanation.
    """
    if kind == "missing_context":
        return (
            {**payload, "missing_input": NOT_GIVEN}
            if _lacks_text(payload.get("missing_input"))
            else payload
        )
    owned = _EXPLANATION_OF.get(kind)
    if kind not in _STATED_WITHOUT_TEXT or payload.get(owned) is not None:
        return payload
    return {**payload, owned: NOT_GIVEN}


def _lacks_text(value: Any) -> bool:
    return value is None or _is_blank(value)


def _texts_beside(payload: dict[str, Any], owned: str) -> list[str]:
    """The non-blank strings of the explanation fields other than `owned`."""
    others = (payload.get(key) for key in _EXPLANATION_OF.values() if key != owned)
    return [value for value in others if isinstance(value, str) and value.strip()]


def _is_idle(value: Any, kind: str) -> bool:
    """Whether a field that a non-answer lacks says nothing: it is empty or it
    repeats the kind."""
    empty = value is False or (isinstance(value, list | dict) and not value)
    return empty or value == kind


def _is_stray(key: str, value: Any, props: dict[str, Any], kind: str) -> bool:
    """Whether the top-level field is one that the selected branch lacks and that
    `kind` overrules."""
    if key in props:
        return False
    if key in _ENVELOPE or _is_blank(value):
        return True
    return kind != "answer" and _is_idle(value, kind)


def _without_strangers(
    payload: dict[str, Any], schema: dict[str, Any], kind: str
) -> dict[str, Any]:
    """`payload` without the fields of other branches that `kind` overrules."""
    props = schema["properties"]
    return {k: v for k, v in payload.items() if not _is_stray(k, v, props, kind)}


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
        return [_restore(item, items) for item in _without_nulls(value, items)]
    return value


def _without_nulls(values: list[Any], items: dict[str, Any]) -> list[Any]:
    """`values` without its nulls when the item schema is known and refuses null."""
    if not items or admits_null(items):
        return values
    return [value for value in values if value is not None]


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


def _resolver(
    aliases: AliasTable, namespace: str, literals: frozenset[str] = frozenset()
) -> Callable[[str], str]:
    def resolve(alias: str) -> str:
        if alias in literals or (namespace == "element" and is_handle(alias)):
            return alias
        return aliases.resolve(alias, namespace)

    return resolve


def _schema_at(schema: dict[str, Any], steps: tuple[str, ...]) -> dict[str, Any]:
    """The schema that `steps` reach, or an empty schema when they reach none."""
    if not steps:
        return schema
    head, rest = steps[0], steps[1:]
    if head == "[]":
        return _schema_at(_holding(schema, "items").get("items", {}), rest)
    props = _holding(schema, "properties").get("properties", {})
    return _schema_at(props.get(head, {}), rest)


def _branch_literals(branch: dict[str, Any]) -> frozenset[str]:
    values = [branch.get("const"), *branch.get("enum", ())]
    return frozenset(value for value in values if isinstance(value, str))


def _literals_at(schema: dict[str, Any], steps: tuple[str, ...]) -> frozenset[str]:
    """The texts that the content model allows at `steps` beside an id: the
    `const` or `enum` strings of the branches of the field."""
    reached = _schema_at(schema, steps)
    return frozenset().union(
        *(_branch_literals(branch) for branch in [reached, *reached.get("anyOf", ())])
    )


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
