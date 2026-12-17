"""Tests for domain constraints and value-order inversions."""

import pytest
from constraint_helpers import forbid, order
from logic_helpers import cells_with

from asago_stpa.logic import constraints
from asago_stpa.logic.constraints import (
    completable,
    feasible_row_count,
    feasible_rows,
    impossible_pairs,
    infeasible_rows,
    is_feasible,
    monotonicity_inversions,
    satisfiability_problems,
)
from asago_stpa.model.ucas import ContextTable

COLUMNS = (
    ("X-1", ("no", "yes")),
    ("X-2", ("no", "yes")),
    ("X-3", ("hi", "lo", "mid")),
)
NOT_BOTH = (forbid(1, X_1=("yes",), X_2=("yes",)),)


def test_a_row_inside_a_forbidden_cube_is_infeasible():
    assert not is_feasible(("yes", "yes", "hi"), COLUMNS, NOT_BOTH)
    assert is_feasible(("yes", "no", "hi"), COLUMNS, NOT_BOTH)
    assert is_feasible(("yes", "yes", "hi"), COLUMNS, ())


def test_feasible_rows_keep_product_order_and_count_agrees():
    rows = feasible_rows(COLUMNS, NOT_BOTH)
    assert len(rows) == 9
    assert rows[0] == ("no", "no", "hi")
    assert ("yes", "yes", "lo") not in rows
    assert feasible_row_count(COLUMNS, NOT_BOTH) == 9
    assert feasible_row_count(COLUMNS, ()) == 12


def test_infeasible_rows_are_the_complement():
    assert infeasible_rows(COLUMNS, NOT_BOTH) == {
        ("yes", "yes", v) for v in ("hi", "lo", "mid")
    }
    assert infeasible_rows(COLUMNS, ()) == frozenset()


def test_a_constraint_over_a_missing_column_never_applies():
    other = (forbid(2, X_1=("yes",), X_9=("a",)),)
    assert feasible_row_count(COLUMNS, other) == 12


def test_a_product_too_large_to_enumerate_prunes_nothing(monkeypatch):
    monkeypatch.setattr(constraints, "ENUM_BUDGET", 5)
    assert feasible_row_count(COLUMNS, NOT_BOTH) == 12
    assert infeasible_rows(COLUMNS, NOT_BOTH) == frozenset()


def test_completable_tries_only_the_listed_free_columns():
    assert completable({"X-1": "yes"}, COLUMNS, NOT_BOTH)
    assert not completable({"X-1": "yes", "X-2": "yes"}, COLUMNS, NOT_BOTH)
    assert completable({}, COLUMNS, ())
    assert completable({"X-3": "hi"}, COLUMNS, NOT_BOTH)


def test_completable_is_true_when_the_free_columns_are_too_large(monkeypatch):
    monkeypatch.setattr(constraints, "ENUM_BUDGET", 1)
    assert completable({"X-1": "yes"}, COLUMNS, NOT_BOTH) is True


def test_impossible_pairs_name_the_unshown_value_pairs():
    assert impossible_pairs(COLUMNS, NOT_BOTH) == {((0, "yes"), (1, "yes"))}
    assert impossible_pairs(COLUMNS, ()) == frozenset()


DOMAINS = {"X-1": ("no", "yes"), "X-2": ("no", "yes"), "X-3": ("hi", "lo")}


def test_a_sound_set_has_no_problems():
    assert satisfiability_problems(DOMAINS, NOT_BOTH) == ()
    assert satisfiability_problems(DOMAINS, ()) == ()


def test_a_constraint_over_one_variable_is_rejected():
    (p,) = satisfiability_problems(DOMAINS, (forbid(1, X_1=("yes",)),))
    assert "DC-1" in p and "at least two" in p


def test_an_unknown_variable_or_value_is_rejected():
    (a,) = satisfiability_problems(DOMAINS, (forbid(1, X_1=("yes",), X_7=("a",)),))
    assert "X-7 is not a variable" in a
    (b,) = satisfiability_problems(DOMAINS, (forbid(1, X_1=("yes",), X_2=("maybe",)),))
    assert "X-2 lists values outside" in b
    (c,) = satisfiability_problems(DOMAINS, (forbid(1, X_1=("yes",), X_2=()),))
    assert "X-2 lists values outside" in c


def test_a_set_that_forbids_every_row_is_rejected():
    every = (
        forbid(1, X_1=("no",), X_2=("no", "yes")),
        forbid(2, X_1=("yes",), X_2=("no", "yes")),
    )
    (p,) = satisfiability_problems(DOMAINS, every)
    assert "forbid every combination" in p


def test_a_dead_value_is_rejected():
    dead = (forbid(1, X_1=("yes",), X_2=("no", "yes")),)
    (p,) = satisfiability_problems(DOMAINS, dead)
    assert "X-1 = 'yes'" in p


# Inversions.

TABLE = ContextTable(
    id="CT-1",
    action="CA-1",
    columns=(("X-1", ("low", "mid", "high")), ("X-2", ("no", "yes"))),
    rows=tuple((a, b) for a in ("low", "mid", "high") for b in ("no", "yes")),
    coverage="exhaustive",
)
ORDER = (order(1, "X-1", "low", "mid", "high"),)


def test_a_weaker_state_excluded_beside_a_stronger_hazardous_is_inverted():
    cells = cells_with(
        TABLE,
        hazardous=["high|no", "mid|yes"],
        excluded=["low|no", "mid|no", "low|yes", "high|yes"],
    )
    found = monotonicity_inversions(TABLE, cells, ORDER)
    assert [(i.weaker, i.stronger, i.rows) for i in found] == [
        ("low", "high", 1),
        ("low", "mid", 1),
        ("mid", "high", 1),
    ]
    assert found[0].variable == "X-1" and found[0].vulnerability == "V-1"


def test_a_monotone_table_has_no_inversion():
    cells = cells_with(
        TABLE,
        hazardous=["low|no", "mid|no", "low|yes", "mid|yes"],
        excluded=["high|no", "high|yes"],
    )
    assert monotonicity_inversions(TABLE, cells, ORDER) == ()


def test_only_provided_cells_of_ordered_columns_count():
    cells = cells_with(
        TABLE, hazardous=["high|no"], excluded=["low|no"], type="not_provided"
    )
    assert monotonicity_inversions(TABLE, cells, ORDER) == ()
    plain = cells_with(TABLE, hazardous=["high|no"], excluded=["low|no"])
    assert monotonicity_inversions(TABLE, plain, (order(1, "X-9", "a", "b"),)) == ()
    assert monotonicity_inversions(TABLE, plain, ()) == ()


def test_values_outside_the_domain_are_skipped():
    cells = cells_with(TABLE, hazardous=["high|no"], excluded=["low|no"])
    skipped = (order(1, "X-1", "low", "zzz", "high"),)
    (only,) = monotonicity_inversions(TABLE, cells, skipped)
    assert (only.weaker, only.stronger) == ("low", "high")


@pytest.mark.parametrize("verdict", ["unresolved", "unassessed"])
def test_an_undecided_weaker_row_is_not_an_inversion(verdict):
    cells = cells_with(TABLE, hazardous=["high|no"], **{verdict: ["low|no"]})
    assert monotonicity_inversions(TABLE, cells, ORDER) == ()
