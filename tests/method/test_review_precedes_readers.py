"""The review of the control structure comes before anything that reads the
structure: a late review reopened beliefs and made the assessments of the
structure stale (live run 12)."""

import pytest

from asago_stpa.method.registry import ACTION_SPECS, by_name

REVIEW = "review_control_structure"
REVISIONS = "apply_structure_revisions"
READERS = (
    "identify_beliefs",
    "identify_belief_updates",
    "profile_controllers",
    "assess_belief_updates",
    "assess_loop_conditions",
    "assess_constraint_enforcement",
    "enumerate_coordination_subjects",
    "assess_coordination",
)
BUILDERS = (
    "assign_responsibilities",
    "identify_responsibility_constraints",
    "identify_control_actions",
    "allocate_variables",
    "trace_control_paths",
)


def needs(name: str) -> set[str]:
    """Every action that `name` requires, directly or through others."""
    found: set[str] = set()
    pending = list(by_name(name).requires)
    while pending:
        current = pending.pop()
        if current not in found:
            found.add(current)
            pending.extend(by_name(current).requires)
    return found


@pytest.mark.parametrize("name", READERS)
def test_a_reader_of_the_structure_requires_the_applied_review(name):
    assert {REVIEW, REVISIONS} <= needs(name)


def test_the_review_requires_the_builders_and_no_reader():
    assert set(BUILDERS) <= needs(REVIEW)
    assert needs(REVIEW).isdisjoint(READERS)


@pytest.mark.parametrize("name", READERS)
def test_a_reader_stands_after_the_review_in_method_order(name):
    order = [s.name for s in ACTION_SPECS]
    assert order.index(name) > order.index(REVISIONS) > order.index(REVIEW)
