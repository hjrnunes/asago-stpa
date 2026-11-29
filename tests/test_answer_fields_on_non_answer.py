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

FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "run14_stakeholder_values_unknown_with_values.json"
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
        "otherwise leave values out."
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
        "in the item and leave the key S11 out."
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
