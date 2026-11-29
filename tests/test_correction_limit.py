"""The corrections a question may have: its first chain, and the chain of its
fresh ask, which the ledger marks with attempts one past the bound."""

import pytest
from core_helpers import asked

from asago_stpa.core import Round, correction_limit, identical_failure, invalid_outcome


@pytest.mark.parametrize(
    ("attempts", "bound", "limit"),
    [
        (0, 0, 0),
        (0, 1, 1),
        (1, 1, 1),
        (2, 1, 3),
        (0, 2, 2),
        (2, 2, 2),
        (3, 2, 5),
        (4, 2, 5),
        (5, 2, 5),
        (4, 3, 7),
        (3, 3, 3),
    ],
)
def test_the_limit_is_the_bound_in_the_first_chain_and_twice_the_bound_plus_one_after(
    attempts, bound, limit
):
    assert correction_limit(attempts, bound) == limit


@pytest.mark.parametrize(
    ("attempts", "ends"),
    [(0, False), (1, False), (2, True), (3, False), (4, False), (5, True), (6, True)],
)
def test_a_failing_child_ends_unknown_at_the_limit_of_its_chain(
    three_children, attempts, ends
):
    snap, prepared = three_children
    key = prepared.children[0]
    rnd = Round(prepared=prepared, max_corrections=2, repeated=False)
    update = invalid_outcome(asked(snap, prepared, attempts=attempts), rnd, key, "bad")
    assert update.failed
    if ends:
        assert update.update.status == "unknown"
        assert update.update.reason == "invalid_after_corrections: bad"
        assert update.update.correction is None
    else:
        assert (update.update.status, update.update.correction) == ("open", "bad")


@pytest.mark.parametrize("attempts", [0, 3, 4, 5])
def test_a_repeated_reply_ends_the_fresh_chain_at_once_too(three_children, attempts):
    snap, prepared = three_children
    key = prepared.children[0]
    rnd = Round(prepared=prepared, max_corrections=2, repeated=True)
    outcome = invalid_outcome(asked(snap, prepared, attempts=attempts), rnd, key, "bad")
    assert outcome == identical_failure(key)
