"""A null in a field that the answer needs gets a correction that says what to write.

The wire schema lets every content field and the explanation fields be null,
because a non-answer sets the content fields to null. The answer model rejects a
null in a list or a text it needs. The fixtures are replies of a live run that
wrote such a null.
"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from asago_stpa.aliasing import AliasEntry, AliasTable
from asago_stpa.core import _problem
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.replies.compile import resolve_child, restore_branch
from asago_stpa.replies.schema import admits_null, model_schema, wire_schema

FIXTURES = Path(__file__).parent.parent / "fixtures"
JUDGEMENT = tuple(spec for spec in ACTION_SPECS if spec.kind == "judgement")
LIST_TYPES = ("tuple_type", "list_type", "set_type", "frozen_set_type")


def spans() -> AliasTable:
    return AliasTable(
        entries=tuple(
            AliasEntry(alias=f"S{n}", namespace="span", target=f"SP-{n}", label="")
            for n in range(1, 15)
        )
    )


def child_of(fixture: str, child: str = "c1") -> dict:
    return json.loads((FIXTURES / fixture).read_text())["children"][child]


def failure(action: str, child: dict) -> ValidationError:
    answer = by_name(action).answer
    with pytest.raises(ValidationError) as caught:
        resolve_child(answer, restore_branch(child, answer), spans())
    return caught.value


def test_a_null_list_of_a_live_reply_gets_a_correction_that_says_to_write_a_list():
    error = failure(
        "identify_vulnerability_variables",
        child_of("run9_identify_variables_existing_null.json"),
    )
    problem = _problem(error)
    assert "existing" in problem
    assert "write a list" in problem and "[]" in problem
    assert "Input should be a valid tuple" not in problem


def test_a_null_missing_input_of_a_live_reply_records_that_none_was_given():
    answer = by_name("assess_constraint_enforcement").answer
    child = child_of("run9_enforcement_missing_input_null.json")
    content = resolve_child(answer, restore_branch(child, answer), spans())
    assert content.kind == child["kind"] == "not_assessable"
    assert content.missing_input == "not given"


@pytest.mark.parametrize(
    ("action", "child"),
    [
        (
            "trace_control_paths",
            {"kind": "missing_context", "needs": "tool_schema", "missing_input": None},
        ),
        (
            "identify_beliefs",
            {"kind": "missing_context", "beliefs": [], "needs": "tool_schema"},
        ),
    ],
)
@pytest.mark.parametrize("blank", [None, "", " "])
def test_an_ask_of_a_live_reply_without_missing_input_records_that_none_was_given(
    action, child, blank
):
    answer = by_name(action).answer
    payload = {**child, "missing_input": blank}
    content = resolve_child(answer, restore_branch(payload, answer), spans())
    assert content.kind == "missing_context"
    assert (content.needs, content.missing_input) == ("tool_schema", "not given")


def test_a_single_value_in_a_list_field_gets_the_one_item_list_correction():
    error = failure(
        "identify_vulnerability_variables",
        {"kind": "answer", "existing": "V-1", "variables": []},
    )
    problem = _problem(error)
    assert 'such as ["V-1"]' in problem
    assert "Input should be a valid tuple" not in problem


def test_the_wire_schema_lets_the_list_be_null_that_the_model_rejects():
    spec = by_name("identify_vulnerability_variables")
    child = wire_schema(spec.answer, spans(), ())
    assert admits_null(child["properties"]["existing"])
    assert "existing" in child["required"]
    assert "existing" in model_schema(spec.answer.content)["required"]
    assert not admits_null(model_schema(spec.answer.content)["properties"]["existing"])


def null_list_errors(spec):
    content = spec.answer.content
    payload = {name: None for name in content.model_fields} | {"kind": "answer"}
    try:
        spec.answer.validate(payload)
    except ValidationError as error:
        return [item for item in error.errors() if item["type"] in LIST_TYPES]
    return []


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda spec: spec.name)
def test_every_null_list_of_every_answer_gets_the_hint(spec):
    problems = [item for item in null_list_errors(spec) if item["input"] is None]
    if not problems:
        return
    error = ValidationError.from_exception_data(
        spec.name,
        [
            {"type": item["type"], "loc": item["loc"], "input": None}
            for item in problems
        ],
    )
    text = _problem(error)
    for item in problems:
        assert f"{item['loc'][-1]}: write a list" in text
