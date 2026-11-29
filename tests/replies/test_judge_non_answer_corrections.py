"""Corrections for a judge question whose context table lacks the variable it needs.

Live run 29 (DeepSeek, reasoning off): CT-21 had no columns and left out X-37 and
X-40, and CT-22 had the one column X-17 and left out X-37. The model answered with
regions on X-37, then wrote kind missing_context with those regions. The
corrections did not say that the reply to such a table is a non-answer, so six
questions ended unknown. Each reply stays rejected; only the text changes.
"""

import pytest
from pydantic import ValidationError

from asago_stpa.aliasing import AliasEntry, AliasTable
from asago_stpa.core import _problem
from asago_stpa.method.identify_ucas import _check_context
from asago_stpa.method.registry import by_name
from asago_stpa.model.ucas import ContextTable
from asago_stpa.replies.compile import resolve_child, restore_branch

REGION = {
    "verdict": "unresolved",
    "context": [{"var": "X-37", "values": ["read"]}],
    "vulnerabilities": [],
    "scope_assumptions": [],
    "rationale": "The reading decides the hazard.",
}
EMPTY = ContextTable(
    id="CT-21",
    action="CA-21",
    columns=(),
    rows=(),
    coverage="exhaustive",
    omitted=("X-37", "X-40"),
)
ONE = EMPTY.model_copy(
    update={
        "id": "CT-22",
        "columns": (("X-17", ("not read and not handled", "read and handled")),),
        "omitted": ("X-37",),
    }
)


ALIASES = AliasTable(
    entries=(AliasEntry(alias="X-37", namespace="element", target="X-37", label=""),)
)


def answer_of(table: ContextTable):
    answer = by_name("judge_providing").answer
    child = {"kind": "answer", "regions": [REGION]}
    return resolve_child(answer, restore_branch(child, answer), ALIASES)


@pytest.mark.parametrize("table", [EMPTY, ONE], ids=["no-columns", "one-column"])
def test_a_region_on_a_variable_without_a_column_is_still_rejected(table):
    (region,) = answer_of(table).regions
    with pytest.raises(ValueError, match=f"X-37 is not a column of {table.id}"):
        _check_context(table, region.context)


def test_the_correction_for_an_empty_table_names_the_non_answer():
    (region,) = answer_of(EMPTY).regions
    with pytest.raises(ValueError) as caught:
        _check_context(EMPTY, region.context)
    assert str(caught.value) == (
        "X-37 is not a column of CT-21; CT-21 has no columns; X-37 was left out "
        "because no source states its domain. A region with context [] covers "
        "every context, so you may judge the action in general with one. The "
        "other choice is to reply with kind not_assessable and name X-37 in "
        "missing_input"
    )


def test_the_correction_for_a_table_with_a_column_lists_it():
    (region,) = answer_of(ONE).regions
    with pytest.raises(ValueError) as caught:
        _check_context(ONE, region.context)
    assert str(caught.value) == (
        "X-37 is not a column of CT-22; the columns are X-17 (not read and not "
        "handled, read and handled); X-37 was left out because no source states "
        "its domain. Leave X-37 out of the context of the region; a region with "
        "context [] covers every row. The other choice is to reply with kind "
        "not_assessable and name X-37 in missing_input"
    )


def test_missing_context_with_regions_is_still_rejected_with_an_example():
    answer = by_name("judge_providing").answer
    child = {"kind": "missing_context", "regions": [REGION]}
    with pytest.raises(ValidationError) as caught:
        answer.validate(child)
    text = _problem(caught.value)
    assert text.startswith(
        "missing_context.needs: Field required (write one of the kinds of context "
        "that the request lists); missing_context.regions: you chose kind "
        "missing_context, which has no field regions."
    )
    assert '{"kind": "missing_context", "needs": "<a kind the request lists>"' in text
    assert (
        '{"kind": "not_assessable", "missing_input": "<what the view lacks>"}' in text
    )
    assert "belong only in a reply of kind answer" in text
