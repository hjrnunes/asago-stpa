"""Find the texts of an answer that hold no words or stop before they say it.

A model that copies the `...` of the reply format into a free-text field writes a
placeholder, not a statement. `is_placeholder` decides, and `placeholder_fields`
lists the free-text fields of a validated answer that hold one. A free-text field
is a position typed as plain `str`: a reference field (an `Ref` annotation), a
`Literal` or an enum is no free text, and the envelope of the reply is outside the
content model, so none of them is read.
"""

import re
from collections.abc import Iterator
from types import UnionType
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel

from asago_stpa.model.base import Ref, WholeSentence, annotation_of

# A literal angle placeholder, such as `<text>` or `<the condition>`.
_ANGLE = re.compile(r"\s*<[^<>]{0,40}>\s*")


def is_placeholder(text: str) -> bool:
    """Whether `text` is a placeholder: a non-empty string with no letter and no
    digit, or a short literal `<...>` placeholder. The empty string is not.
    Letters and digits of every script count as real text."""
    if not text:
        return False
    return not any(char.isalnum() for char in text) or bool(_ANGLE.fullmatch(text))


# A mark that ends a text before it says what it means.
_OPEN_MARKS = ",;:("
_IF_WORD = re.compile(r"if\b", re.IGNORECASE)
# The words a clause after the comma of an "if" needs to be a main clause.
_MAIN_CLAUSE_WORDS = 3


def is_fragment(text: str) -> bool:
    """Whether `text` stops before its main clause: it ends in an open mark
    (comma, semicolon, colon or opening parenthesis), or it starts with the word
    "if" and fewer than three words follow its first comma. The empty string is
    not a fragment, and a text that starts with "if" and has no comma is not one
    either."""
    body = text.strip()
    if not body:
        return False
    if body[-1] in _OPEN_MARKS:
        return True
    head, comma, rest = body.partition(",")
    return bool(
        comma and _IF_WORD.match(head) and len(rest.split()) < _MAIN_CLAUSE_WORDS
    )


def placeholder_fields(content: BaseModel) -> tuple[tuple[str, str], ...]:
    """The (path, text) of every free-text field of `content` that holds a
    placeholder, in declaration order. A path starts with `answer` and counts the
    indexes of lists, as a validation error does."""
    return tuple(
        (path, text)
        for path, text, _ in _texts(type(content), content, "answer")
        if is_placeholder(text)
    )


def fragment_fields(content: BaseModel) -> tuple[tuple[str, str], ...]:
    """The (path, text) of every field marked `WholeSentence` that holds a
    fragment and no placeholder, in declaration order."""
    return tuple(
        (path, text)
        for path, text, whole in _texts(type(content), content, "answer")
        if whole and is_fragment(text) and not is_placeholder(text)
    )


# The two ways out that a placeholder correction offers.
WAY_OUT_STATUS = (
    "write the text, or keep kind answer and write not_assessable in status"
)
WAY_OUT_KINDS = (
    "write the text, or reply with one of the non-answer kinds that the request lists"
)


def non_answer_way_out(content: type[BaseModel]) -> str:
    """The sentence that tells a reply how to decline: an action whose answer has
    a `status` with the value `not_assessable` declines inside kind answer, any
    other action with a non-answer kind."""
    info = content.model_fields.get("status")
    if info is not None and "not_assessable" in _literals(annotation_of(info)):
        return WAY_OUT_STATUS
    return WAY_OUT_KINDS


def _literals(annotation: Any) -> tuple[Any, ...]:
    """The values of every `Literal` that `annotation` holds, through
    `Annotated` and unions."""
    origin = get_origin(annotation)
    if origin is Literal:
        return get_args(annotation)
    if origin is Annotated:
        return _literals(get_args(annotation)[0])
    if origin in (Union, UnionType):
        return tuple(v for member in get_args(annotation) for v in _literals(member))
    return ()


def _texts(annotation: Any, value: Any, path: str) -> Iterator[tuple[str, str, bool]]:
    origin = get_origin(annotation)
    if origin is Annotated:
        yield from _texts_annotated(annotation, value, path)
    elif origin in (Union, UnionType):
        for member in get_args(annotation):
            yield from _texts(member, value, path)
    elif origin is tuple:
        yield from _texts_tuple(get_args(annotation), value, path)
    elif annotation is str:
        if isinstance(value, str):
            yield path, value, False
    elif isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield from _texts_model(annotation, value, path)


def _texts_annotated(
    annotation: Any, value: Any, path: str
) -> Iterator[tuple[str, str, bool]]:
    inner, *metadata = get_args(annotation)
    if any(isinstance(item, Ref) for item in metadata):
        return
    if inner is str and isinstance(value, str):
        yield path, value, any(isinstance(item, WholeSentence) for item in metadata)
    else:
        yield from _texts(inner, value, path)


def _texts_tuple(
    members: tuple[Any, ...], value: Any, path: str
) -> Iterator[tuple[str, str, bool]]:
    if not isinstance(value, tuple):
        return
    fixed = not (len(members) == 2 and members[1] is Ellipsis)
    for index, item in enumerate(value):
        member = members[index] if fixed else members[0]
        yield from _texts(member, item, f"{path}.{index}")


def _texts_model(
    model: type[BaseModel], value: Any, path: str
) -> Iterator[tuple[str, str, bool]]:
    if not isinstance(value, model):
        return
    for name, info in model.model_fields.items():
        yield from _texts(annotation_of(info), getattr(value, name), f"{path}.{name}")
