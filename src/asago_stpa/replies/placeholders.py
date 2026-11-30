"""Find the texts of an answer that hold no words.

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
from typing import Annotated, Any, Union, get_args, get_origin

from pydantic import BaseModel

from asago_stpa.model.base import Ref, annotation_of

# A literal angle placeholder, such as `<text>` or `<the condition>`.
_ANGLE = re.compile(r"\s*<[^<>]{0,40}>\s*")


def is_placeholder(text: str) -> bool:
    """Whether `text` is a placeholder: a non-empty string with no letter and no
    digit, or a short literal `<...>` placeholder. The empty string is not.
    Letters and digits of every script count as real text."""
    if not text:
        return False
    return not any(char.isalnum() for char in text) or bool(_ANGLE.fullmatch(text))


def placeholder_fields(content: BaseModel) -> tuple[tuple[str, str], ...]:
    """The (path, text) of every free-text field of `content` that holds a
    placeholder, in declaration order. A path starts with `answer` and counts the
    indexes of lists, as a validation error does."""
    return tuple(
        (path, text)
        for path, text in _texts(type(content), content, "answer")
        if is_placeholder(text)
    )


def _texts(annotation: Any, value: Any, path: str) -> Iterator[tuple[str, str]]:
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
            yield path, value
    elif isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield from _texts_model(annotation, value, path)


def _texts_annotated(
    annotation: Any, value: Any, path: str
) -> Iterator[tuple[str, str]]:
    inner, *metadata = get_args(annotation)
    if not any(isinstance(item, Ref) for item in metadata):
        yield from _texts(inner, value, path)


def _texts_tuple(
    members: tuple[Any, ...], value: Any, path: str
) -> Iterator[tuple[str, str]]:
    if not isinstance(value, tuple):
        return
    fixed = not (len(members) == 2 and members[1] is Ellipsis)
    for index, item in enumerate(value):
        member = members[index] if fixed else members[0]
        yield from _texts(member, item, f"{path}.{index}")


def _texts_model(
    model: type[BaseModel], value: Any, path: str
) -> Iterator[tuple[str, str]]:
    if not isinstance(value, model):
        return
    for name, info in model.model_fields.items():
        yield from _texts(annotation_of(info), getattr(value, name), f"{path}.{name}")
