"""`ConflictReach` and `refresh_blocks` against the walk from each question.

`blocking_conflicts` walks forward from one question over the edges it is
given. It is the oracle: `ConflictReach` reads the same edges backwards from
each open conflict, and the two must name the same conflicts.
"""

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from logic_helpers import key, question_row, with_questions
from pydantic import ValidationError

from asago_stpa.logic.availability import (
    ConflictReach,
    blocking_conflicts,
    dependency_edges,
)
from asago_stpa.logic.ledger_state import (
    UNBLOCKABLE_STATUSES,
    reblocked,
    refresh_blocks,
)
from asago_stpa.model.base import QuestionDeps, reference_fields

NODES = (
    "CL-1",
    "CL-2",
    "CL-3",
    "CL-4",
    "CCF-1",
    "CCF-2",
    "V-1",
    "N-1",
    "N-2",
    "N-3",
    "N-4",
    "N-5",
    "N-6",
)
PAIRS = ("BU-1|freshness", "CF-1|effect", "BU-1|effect", "X-1|domain")

# Chains, forks, joins, cycles and self loops all fall out of random pairs.
edge_sets = st.lists(
    st.tuples(st.sampled_from(NODES), st.sampled_from(NODES)),
    max_size=40,
    unique=True,
).map(tuple)

deps_sets = st.builds(
    lambda claims, records: QuestionDeps(
        claims=frozenset(claims), records=tuple((r, 0) for r in sorted(set(records)))
    ),
    st.lists(st.sampled_from(PAIRS), max_size=3),
    st.lists(st.sampled_from(NODES), max_size=3),
)

NO_HEALTH_CHECK = settings(
    max_examples=300,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


@NO_HEALTH_CHECK
@given(edges=edge_sets, deps=deps_sets)
def test_reading_back_from_the_conflicts_names_what_the_walk_names(
    snap_two_attributes_conflicted, edges, deps
):
    snap = with_questions(
        snap_two_attributes_conflicted, question_row(key("ask", "BU-1"), deps)
    )
    assert ConflictReach(snap, edges).blocking(deps) == blocking_conflicts(
        snap, key("ask", "BU-1"), edges
    )


def test_a_question_that_names_a_conflict_is_blocked_by_it(
    snap_two_attributes_conflicted,
):
    snap = snap_two_attributes_conflicted
    deps = QuestionDeps(records=(("CCF-2", 0),))
    assert ConflictReach(snap, ()).blocking(deps) == ("CCF-2",)


def test_a_chain_with_a_shared_ancestor_blocks_both_ends(
    snap_two_attributes_conflicted,
):
    edges = (("N-1", "N-2"), ("N-2", "CCF-1"), ("N-2", "N-3"), ("N-3", "CCF-2"))
    reach = ConflictReach(snap_two_attributes_conflicted, edges)
    assert reach.blocking(QuestionDeps(records=(("N-1", 0),))) == ("CCF-1", "CCF-2")
    assert reach.blocking(QuestionDeps(records=(("N-3", 0),))) == ("CCF-2",)
    assert reach.blocking(QuestionDeps(records=(("N-4", 0),))) == ()


def test_the_default_edges_are_the_dependency_edges(snap_two_attributes_conflicted):
    snap = snap_two_attributes_conflicted
    deps = QuestionDeps(claims=frozenset(PAIRS))
    assert ConflictReach(snap).blocking(deps) == ConflictReach(
        snap, dependency_edges(snap)
    ).blocking(deps)


@NO_HEALTH_CHECK
@given(
    rows=st.lists(
        st.tuples(
            deps_sets,
            st.sampled_from(
                (
                    "open",
                    "stale",
                    "blocked_conflict",
                    "scheduled",
                    "deferred",
                    "answered",
                )
            ),
        ),
        max_size=8,
    )
)
def test_refresh_blocks_gives_each_question_what_reblocked_gives(
    snap_two_attributes_conflicted, rows
):
    questions = tuple(
        question_row(key("ask", f"S-{n}"), deps, status=status)
        for n, (deps, status) in enumerate(rows)
    )
    snap = with_questions(snap_two_attributes_conflicted, *questions)
    edges = dependency_edges(snap)
    assert refresh_blocks(snap).questions == tuple(
        reblocked(snap, q, edges) for q in snap.questions
    )
    for before, after in zip(
        snap.questions, refresh_blocks(snap).questions, strict=True
    ):
        if before.status in UNBLOCKABLE_STATUSES:
            assert after == before


def test_reference_fields_are_computed_once_and_cannot_be_changed(
    snap_two_attributes_conflicted,
):
    model = type(snap_two_attributes_conflicted.claims[0])
    first = reference_fields(model)
    assert reference_fields(model) is first
    assert isinstance(first, tuple)
    with pytest.raises(ValidationError):
        first[0].path = "changed"  # type: ignore[misc]
    with pytest.raises(TypeError):
        first[0] = first[0]  # type: ignore[index]
