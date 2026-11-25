"""The `binding` choices of a path question, as the reply schema shows them.

The choices hook names tools by canonical id. A reply names a tool by alias, so the
schema of a request enumerates the aliases, never the ids.
"""

import pytest
from method_helpers import binding_choices, binding_property

# What each inventory lets a path question answer for the binding of an action.
# The first case needs tool elements and `CA-1`, which `pay_snapshot_tools` lacks.
CASES = (
    ("pay_snapshot_tool_actions", {"T1", "T2", "T3", "none_bound", "unknown"}),
    ("pay_snapshot_empty_catalog", {"none_bound", "unknown"}),
    ("pay_snapshot_partial_catalog", {"T1", "unknown"}),
    ("pay_snapshot_no_catalog", {"not_assessable"}),
)


@pytest.mark.parametrize(("fixture", "allowed"), CASES)
def test_binding_choices_follow_the_inventory(request, fixture, allowed):
    snap = request.getfixturevalue(fixture)
    choices = binding_choices(snap, "CA-1")
    assert set(choices) == allowed
    assert len(choices) == len(allowed)


@pytest.mark.parametrize(("fixture", "allowed"), CASES)
def test_the_binding_property_is_the_enum_plus_null(request, fixture, allowed):
    snap = request.getfixturevalue(fixture)
    prop = binding_property(snap, "CA-1")
    assert set(prop) == {"enum"}
    assert prop["enum"][-1] is None
    assert set(prop["enum"][:-1]) == allowed


def test_a_complete_catalog_offers_each_tool_alias_before_the_two_words(
    pay_snapshot_tool_actions,
):
    assert binding_choices(pay_snapshot_tool_actions, "CA-1") == (
        "T1",
        "T2",
        "T3",
        "none_bound",
        "unknown",
    )


def test_the_enum_holds_aliases_and_no_canonical_tool_id(pay_snapshot_tool_actions):
    choices = binding_choices(pay_snapshot_tool_actions, "CA-1")
    assert not [c for c in choices if c.startswith("TL-")]


def test_a_partial_catalog_cannot_show_that_no_tool_is_bound(
    pay_snapshot_partial_catalog,
):
    assert "none_bound" not in binding_choices(pay_snapshot_partial_catalog, "CA-1")
