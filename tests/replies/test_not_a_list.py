"""A list field that got one value gets a correction that says to write a list.

The engine does not wrap the value: the reply stays rejected, and only the text
of the correction changes.
"""

import json

import pytest
from pydantic import ValidationError

from asago_stpa.aliasing import AliasTable
from asago_stpa.core import _problem
from asago_stpa.method.registry import by_name
from asago_stpa.replies.compile import resolve_child, restore_branch

HOLDER = {"entity": "E-2", "share": "sole"}


def responsibilities(holders) -> dict:
    return {
        "kind": "answer",
        "entities": [],
        "responsibilities": [
            {
                "handle": "n1",
                "statement": "Compare the payee with the known suppliers.",
                "traces_to": [],
                "serves": [],
                "holders": holders,
            }
        ],
    }


def failure(action: str, child: dict) -> ValidationError:
    answer = by_name(action).answer
    with pytest.raises(ValidationError) as caught:
        resolve_child(answer, restore_branch(child, answer), AliasTable(entries=()))
    return caught.value


def error_of(kind: str, value) -> ValidationError:
    return ValidationError.from_exception_data(
        "answer",
        [{"type": kind, "loc": ("answer", "spans"), "input": value}],
    )


def test_holders_written_as_an_object_get_a_correction_with_a_one_item_list():
    error = failure("assign_responsibilities", responsibilities(HOLDER))
    text = _problem(error)
    assert text.startswith("answer.responsibilities.0.holders: ")
    assert "an object" in text and "list of objects" in text
    assert 'such as [{"entity": ..., "share": ...}]' in text
    assert "Input should be a valid tuple" not in text


def test_the_engine_still_rejects_the_object_and_keeps_the_other_errors():
    error = failure("assign_responsibilities", responsibilities(HOLDER))
    assert [(i["type"], i["loc"]) for i in error.errors()] == [
        ("tuple_type", ("answer", "responsibilities", 0, "holders"))
    ]


def test_holders_written_as_a_list_are_not_a_list_error():
    answer = by_name("assign_responsibilities").answer
    child = responsibilities([HOLDER])
    with pytest.raises((ValidationError, ValueError)) as caught:
        resolve_child(answer, restore_branch(child, answer), AliasTable(entries=()))
    assert "this field takes a list" not in str(caught.value)


@pytest.mark.parametrize("kind", ["tuple_type", "list_type"])
@pytest.mark.parametrize(
    ("value", "shown", "example"),
    [
        ("S1", 'the string "S1"', '["S1"]'),
        (3, "the value 3", "[3]"),
        (True, "the value True", "[true]"),
    ],
)
def test_a_single_value_in_a_list_field_is_named_and_shown_inside_a_list(
    kind, value, shown, example
):
    assert _problem(error_of(kind, value)) == (
        f"answer.spans: the reply has {shown}, but this field takes a list; when "
        f"there is one item, write a one-item list, such as {example}"
    )


def test_an_object_in_a_list_field_is_named_by_its_keys():
    assert _problem(error_of("list_type", {"a": 1, "b": 2})) == (
        "answer.spans: the reply has an object, but this field takes a list of "
        "objects; when there is one item, write a one-item list with the object "
        'inside it, such as [{"a": ..., "b": ...}]'
    )


def test_a_null_list_keeps_the_text_for_null():
    assert _problem(error_of("tuple_type", None)) == (
        "answer.spans: write a list, with [] when it has no items; null is not allowed"
    )


def test_a_wrong_type_of_another_kind_keeps_the_message_of_the_model():
    error = ValidationError.from_exception_data(
        "answer",
        [{"type": "string_type", "loc": ("answer", "name"), "input": 3}],
    )
    assert _problem(error) == "answer.name: Input should be a valid string"


def test_a_long_string_is_cut_in_the_text_and_in_the_example():
    text = _problem(error_of("tuple_type", "x" * 500))
    cut = "x" * 40 + "..."
    assert f'the string "{cut}"' in text
    assert text.endswith(f'such as ["{cut}"]')
    assert "x" * 41 not in text


def test_the_example_is_valid_json():
    text = _problem(error_of("tuple_type", "x"))
    assert json.loads(text.rsplit("such as ", 1)[1]) == ["x"]
