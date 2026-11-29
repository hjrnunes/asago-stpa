"""A non-answer that carries the answer's fields is told to choose a kind.

Live run 14 (GLM): four stakeholder value questions, ST-1 to ST-4, came back as
kind unknown with the list of values and a note. The correction said only that
unknown.values is an extra input, so both corrections got the same reply and the
questions ended unknown as invalid. The fixture holds the four children.
"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from asago_stpa.core import _problem
from asago_stpa.method.define_purpose import (
    IdentifyStakeholdersAnswer,
    IdentifyStakeholderValuesAnswer,
)
from asago_stpa.method.replies import AnswerSchema
from asago_stpa.method.structure_sources import (
    IdentifyBeliefsAnswer,
    IdentifyBeliefUpdatesAnswer,
)

FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "run14_stakeholder_values_unknown_with_values.json"
)


UNKNOWN_SHAPE = (
    "A reply of kind unknown has only these fields: kind, note. If the sources "
    "settle the answer, give kind answer with it."
)


MISSING_CONTEXT_SHAPE = (
    "A reply of kind missing_context has only these fields: kind, needs (a kind "
    "of context that the request offers) and missing_input (what the view "
    'lacks), for example {"kind": "missing_context", "needs": "<a kind the '
    'request lists>", "missing_input": "<what the view lacks>"}. Fields of '
    "the answer, such as regions, belong only in a reply of kind answer. If "
    "you cannot name both, answer the question or give not_assessable with "
    'missing_input, for example {"kind": "not_assessable", "missing_input": '
    '"<what the view lacks>"}.'
)


def real_children() -> list[dict]:
    return list(json.loads(FIXTURE.read_text())["children"].values())


@pytest.mark.parametrize("child", real_children())
def test_the_correction_names_the_kind_that_holds_the_values(child):
    schema = AnswerSchema(content=IdentifyStakeholderValuesAnswer)
    with pytest.raises(ValidationError) as caught:
        schema.validate(child)
    assert _problem(caught.value) == (
        "unknown.values: you chose kind unknown, which has no field values. "
        "If values is your answer, give kind answer with it; "
        "otherwise leave values out. " + UNKNOWN_SHAPE
    )


def test_the_correction_for_a_span_id_key_of_local_run_2():
    """Inkling-2-Mini wrote {"name": "The bookkeeper", "S11": []} three times."""
    schema = AnswerSchema(content=IdentifyStakeholdersAnswer)
    reply = {
        "kind": "answer",
        "stakeholders": [
            {"name": "The owner", "spans": ["S1"]},
            {"name": "The bookkeeper", "S11": []},
        ],
    }
    with pytest.raises(ValidationError) as caught:
        schema.validate(reply)
    assert _problem(caught.value) == (
        "answer.stakeholders.1.spans: Field required; "
        "answer.stakeholders.1.S11: S11 is a span id, not a field; "
        'write spans: ["S11"] '
        "in the item and leave the key S11 out"
    )


def test_the_correction_for_a_bare_string_in_the_stakeholders_of_local_run_2():
    """Inkling-2-Mini wrote one object, then the string "spans" as item 1."""
    schema = AnswerSchema(content=IdentifyStakeholdersAnswer)
    reply = {
        "kind": "answer",
        "stakeholders": [{"name": "The owner", "spans": ["S1"]}, "spans"],
    }
    with pytest.raises(ValidationError) as caught:
        schema.validate(reply)
    text = _problem(caught.value)
    assert text.startswith('answer.stakeholders.1 is the string "spans", not an item.')
    assert "write each value inside an item" in text


FIXTURE_15 = (
    Path(__file__).parent
    / "fixtures"
    / "run15_belief_updates_missing_context_stray.json"
)


def test_the_correction_restates_the_shape_of_missing_context_for_deepseek():
    """Run 15 (DeepSeek): missing_context beside the answer's fields, no needs."""
    schema = AnswerSchema(content=IdentifyBeliefUpdatesAnswer)
    child = json.loads(FIXTURE_15.read_text())["line161"]["c1"]
    with pytest.raises(ValidationError) as caught:
        schema.validate(child)
    text = _problem(caught.value)
    assert "missing_context.status: you chose kind missing_context" in text
    assert "give kind answer with it" in text
    assert "missing_context.needs: Field required" in text
    assert text.endswith(MISSING_CONTEXT_SHAPE)
    assert text.count("A reply of kind") == 1


def test_the_second_deepseek_reply_names_the_fields_it_may_not_have():
    schema = AnswerSchema(content=IdentifyBeliefUpdatesAnswer)
    child = json.loads(FIXTURE_15.read_text())["line162"]["c1"]
    with pytest.raises(ValidationError) as caught:
        schema.validate(child)
    text = _problem(caught.value)
    assert "missing_context.status: you chose kind missing_context" in text
    assert "needs: Field required" not in text
    assert text.endswith(MISSING_CONTEXT_SHAPE)


FIXTURE_17 = (
    Path(__file__).parent
    / "fixtures"
    / "run17_beliefs_unknown_and_missing_context.json"
)


def test_the_ask_of_run_17_without_needs_shows_the_reply_with_its_own_input():
    """DeepSeek wrote missing_context with beliefs [] and missing_input spans."""
    schema = AnswerSchema(content=IdentifyBeliefsAnswer)
    child = json.loads(FIXTURE_17.read_text())["line90"]
    with pytest.raises(ValidationError) as caught:
        schema.validate(child)
    text = _problem(caught.value)
    assert "missing_context.needs: Field required" in text
    assert text.endswith(MISSING_CONTEXT_SHAPE)


def test_unknown_with_an_empty_beliefs_list_is_corrected_with_the_shape():
    schema = AnswerSchema(content=IdentifyBeliefsAnswer)
    child = json.loads(FIXTURE_17.read_text())["line89"]
    with pytest.raises(ValidationError) as caught:
        schema.validate(child)
    text = _problem(caught.value)
    assert text.startswith("unknown.beliefs: you chose kind unknown")
    assert text.endswith(UNKNOWN_SHAPE)
