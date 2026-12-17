"""Tests for exhaustive and covering context tables."""

import itertools
import os
import subprocess
import sys

import pytest
from hypothesis import given
from hypothesis import strategies as st

from asago_stpa.invariants import InvariantError
from asago_stpa.logic import context_table
from asago_stpa.logic.context_table import (
    ROW_BUDGET,
    ROW_SEPARATOR,
    all_pairs,
    best_value,
    build_table,
    covering_row,
    covering_rows,
    exhaustive_rows,
    pairs_in_row,
)
from asago_stpa.logic.cubes import product_size

FIVE_BY_FOUR = tuple((f"X-{i}", ("a", "b", "c", "d")) for i in range(1, 6))  # 1024 rows
THREE_BINARY = tuple((f"X-{i}", ("a", "b")) for i in range(1, 4))


def binary(count):
    return tuple((f"X-{i}", ("yes", "no")) for i in range(1, count + 1))


def four_valued(count):
    return tuple((f"X-{i}", ("a", "b", "c", "d")) for i in range(1, count + 1))


def pairs_shown_by(rows):
    """Every value pair that some row shows, found without the code under test."""
    return {
        ((i, row[i]), (j, row[j]))
        for row in rows
        for i in range(len(row))
        for j in range(i + 1, len(row))
    }


def assert_pairwise_cover(rows, columns):
    for i, j in itertools.combinations(range(len(columns)), 2):
        shown = {(row[i], row[j]) for row in rows}
        assert shown == set(itertools.product(columns[i][1], columns[j][1]))


def test_exhaustive_within_budget():
    t = build_table(
        "CT-1",
        "CA-1",
        (("X-1", ("yes", "no")), ("X-2", ("yes", "no")), ("X-3", ("yes", "no"))),
    ).table
    assert t.coverage == "exhaustive" and len(t.rows) == 8


def test_144_rows_fit_the_256_budget():
    cols = (
        ("a", ("1", "2")),
        ("b", ("1", "2", "3")),
        ("c", ("1", "2")),
        ("d", ("1", "2")),
        ("e", ("1", "2")),
        ("f", ("1", "2", "3")),
    )
    t = build_table("CT-1", "CA-1", cols).table
    assert len(t.rows) == 144 and t.coverage == "exhaustive"


def test_covering_table_covers_all_pairs():
    cols = tuple((f"v{i}", ("a", "b", "c", "d")) for i in range(5))  # 1024 rows
    b = build_table("CT-1", "CA-1", cols)
    assert (
        b.table.coverage == "covering"
        and len(b.table.rows) <= 256
        and b.uncovered_pairs == 0
    )
    for i, j in itertools.combinations(range(5), 2):
        assert len({(r[i], r[j]) for r in b.table.rows}) == 16


def test_covering_never_enumerates_the_product(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("product")

    monkeypatch.setattr(itertools, "product", refuse)
    cols = tuple((f"v{i}", ("a", "b", "c", "d")) for i in range(12))  # 16.7M rows
    b = build_table("CT-1", "CA-1", cols)
    assert b.uncovered_pairs == 0 and len(b.table.rows) <= 256


def test_covering_budget_hit_is_reported():
    rows, uncovered = covering_rows(FIVE_BY_FOUR, budget=2)
    assert len(rows) == 2 and uncovered > 0


def test_covering_stops_when_every_pair_is_covered():
    rows, uncovered = covering_rows(FIVE_BY_FOUR)
    assert uncovered == 0 and 16 <= len(rows) < ROW_BUDGET


def test_the_row_budget_is_256():
    assert ROW_BUDGET == 256


def test_a_table_at_the_budget_is_exhaustive():
    b = build_table("CT-1", "CA-1", binary(8))
    assert b.table.coverage == "exhaustive"
    assert len(b.table.rows) == 256
    assert b.uncovered_pairs == 0


def test_a_table_over_the_budget_is_covering_even_when_every_pair_is_covered():
    columns = binary(9)  # 512 rows
    b = build_table("CT-1", "CA-1", columns)
    assert b.table.coverage == "covering"
    assert 0 < len(b.table.rows) <= ROW_BUDGET
    assert b.uncovered_pairs == 0
    assert_pairwise_cover(b.table.rows, columns)


def test_exhaustive_rows_follow_the_product_order():
    columns = (("X-1", ("yes", "no")), ("X-2", ("yes", "no", "maybe")))
    t = build_table("CT-1", "CA-1", columns).table
    assert t.rows == tuple(itertools.product(("yes", "no"), ("yes", "no", "maybe")))
    assert t.rows[0] == ("yes", "yes")
    assert t.rows[-1] == ("no", "maybe")


def test_exhaustive_rows_keep_the_domain_order():
    columns = (("X-1", ("b", "a")), ("X-2", ("y", "x")))
    assert exhaustive_rows(columns) == (
        ("b", "y"),
        ("b", "x"),
        ("a", "y"),
        ("a", "x"),
    )


def test_no_columns_give_one_empty_row():
    assert exhaustive_rows(()) == ((),)
    t = build_table("CT-1", "CA-1", ()).table
    assert t.rows == ((),) and t.coverage == "exhaustive"


def test_an_empty_domain_gives_an_exhaustive_table_with_no_rows():
    t = build_table("CT-1", "CA-1", (("X-1", ("a", "b")), ("X-2", ()))).table
    assert t.rows == () and t.coverage == "exhaustive"


@pytest.mark.parametrize("columns", [binary(3), FIVE_BY_FOUR])
def test_a_table_records_its_inputs(columns):
    t = build_table("CT-7", "CA-3", columns, omitted=("X-9",)).table
    assert t.id == "CT-7"
    assert t.action == "CA-3"
    assert t.columns == columns
    assert t.omitted == ("X-9",)


def test_a_table_omits_nothing_by_default():
    assert build_table("CT-1", "CA-1", binary(2)).table.omitted == ()


def test_build_table_reports_the_pairs_the_budget_leaves():
    twenty = tuple(str(n) for n in range(20))
    b = build_table("CT-1", "CA-1", (("X-1", twenty), ("X-2", twenty)))  # 400 rows
    assert b.table.coverage == "covering"
    assert len(b.table.rows) == ROW_BUDGET
    assert b.uncovered_pairs == 400 - ROW_BUDGET


@pytest.mark.parametrize("columns", [binary(3), four_valued(5), four_valued(12)])
def test_two_builds_are_byte_identical(columns):
    first = build_table("CT-1", "CA-1", columns)
    second = build_table("CT-1", "CA-1", columns)
    assert first.model_dump_json() == second.model_dump_json()


SEEDED_BUILD = """
from asago_stpa.logic.context_table import build_table

columns = tuple((f"X-{i}", ("a", "b", "c", "d")) for i in range(1, 8))
print(build_table("CT-1", "CA-1", columns).model_dump_json())
"""


def build_under_hash_seed(seed):
    env = {
        **os.environ,
        "PYTHONHASHSEED": seed,
        "PYTHONPATH": os.pathsep.join(sys.path),
    }
    done = subprocess.run(
        [sys.executable, "-c", SEEDED_BUILD],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def test_the_row_separator_is_a_pipe():
    assert ROW_SEPARATOR == "|"


def test_a_value_with_a_pipe_is_rejected_naming_the_column_and_the_value():
    columns = (("X-1", ("yes", "no")), ("X-2", ("c", "a|b")))
    with pytest.raises(ValueError) as caught:
        build_table("CT-1", "CA-1", columns)
    assert str(caught.value) == "column X-2 has the value 'a|b', which contains '|'"


def test_the_first_offending_value_is_the_one_named():
    columns = (("X-1", ("p|q", "r")), ("X-2", ("s|t", "u")))
    with pytest.raises(ValueError, match="column X-1 has the value 'p\\|q'"):
        build_table("CT-1", "CA-1", columns)


def test_a_covering_table_rejects_a_pipe_too():
    columns = (("X-1", ("a", "b|c")),) + binary(9)
    assert product_size(columns) > ROW_BUDGET
    with pytest.raises(ValueError, match="column X-1"):
        build_table("CT-1", "CA-1", columns)


def test_values_without_a_pipe_are_accepted():
    columns = (("X-1", ("a b", "c-d")), ("X-2", ("",)))
    assert build_table("CT-1", "CA-1", columns).table.rows == (
        ("a b", ""),
        ("c-d", ""),
    )


def test_a_covering_build_does_not_depend_on_the_hash_seed():
    first = build_under_hash_seed("1")
    assert first.startswith("{")
    assert first == build_under_hash_seed("2")


def test_all_pairs_lists_every_value_pair_of_every_two_columns():
    columns = (("X-1", ("x", "y")), ("X-2", ("p",)), ("X-3", ("m", "n")))
    assert all_pairs(columns) == {
        ((0, "x"), (1, "p")),
        ((0, "y"), (1, "p")),
        ((0, "x"), (2, "m")),
        ((0, "x"), (2, "n")),
        ((0, "y"), (2, "m")),
        ((0, "y"), (2, "n")),
        ((1, "p"), (2, "m")),
        ((1, "p"), (2, "n")),
    }


def test_all_pairs_counts_sixteen_pairs_per_pair_of_four_valued_columns():
    assert len(all_pairs(FIVE_BY_FOUR)) == 10 * 16


def test_a_single_column_has_no_pairs():
    assert all_pairs((("X-1", ("a", "b")),)) == frozenset()


def test_pairs_in_row_covers_the_fixed_positions_only():
    assert pairs_in_row(("a", None, "c")) == {((0, "a"), (2, "c"))}
    assert pairs_in_row((None, "b", None)) == frozenset()
    assert pairs_in_row((None, None)) == frozenset()


def test_pairs_in_row_pairs_each_two_positions_once_in_index_order():
    assert pairs_in_row(("a", "b", "c")) == {
        ((0, "a"), (1, "b")),
        ((0, "a"), (2, "c")),
        ((1, "b"), (2, "c")),
    }


def test_best_value_takes_the_value_covering_the_most_pairs():
    uncovered = frozenset({((0, "a"), (1, "b")), ((1, "b"), (2, "b"))})
    assert best_value(1, ("a", None, "b"), THREE_BINARY, uncovered) == "b"


def test_best_value_weighs_the_pairs_not_the_first_hit():
    uncovered = frozenset(
        {((0, "a"), (1, "a")), ((0, "a"), (1, "b")), ((1, "b"), (2, "b"))}
    )
    assert best_value(1, ("a", None, "b"), THREE_BINARY, uncovered) == "b"


def test_best_value_pairs_a_fixed_later_position_in_index_order():
    uncovered = frozenset({((0, "b"), (1, "a")), ((0, "b"), (2, "b"))})
    assert best_value(0, (None, "a", "b"), THREE_BINARY, uncovered) == "b"


def test_best_value_pairs_fixed_positions_on_both_sides():
    uncovered = frozenset({((0, "b"), (1, "b")), ((1, "b"), (2, "a"))})
    assert best_value(1, ("b", None, "a"), THREE_BINARY, uncovered) == "b"


def test_best_value_counts_only_pairs_still_uncovered():
    uncovered = frozenset({((0, "a"), (1, "a"))})
    assert best_value(1, ("a", None, "b"), THREE_BINARY, uncovered) == "a"


def test_best_value_ignores_open_positions():
    uncovered = frozenset({((0, "a"), (1, "b")), ((1, "b"), (2, "b"))})
    assert best_value(1, (None, None, None), THREE_BINARY, uncovered) == "a"


def test_best_value_breaks_ties_in_domain_order():
    columns = (("X-1", ("a", "b")), ("X-2", ("b", "a")))
    assert best_value(1, ("a", None), columns, frozenset()) == "b"
    both = frozenset({((0, "a"), (1, "a")), ((0, "a"), (1, "b"))})
    assert best_value(1, ("a", None), columns, both) == "b"


def test_covering_row_fixes_the_seed_pair_and_fills_the_rest_greedily():
    seed = ((1, "c"), (3, "d"))
    row = covering_row(seed, FIVE_BY_FOUR, all_pairs(FIVE_BY_FOUR))
    assert row == ("a", "c", "a", "d", "a")


def test_covering_row_follows_the_pairs_still_uncovered():
    uncovered = all_pairs(FIVE_BY_FOUR) - pairs_in_row(("a", "a", "a", "a", "a"))
    seed = ((0, "a"), (1, "b"))
    row = covering_row(seed, FIVE_BY_FOUR, uncovered)
    assert row == ("a", "b", "b", "b", "b")


def test_the_first_rows_follow_the_first_uncovered_pairs():
    rows, _ = covering_rows(FIVE_BY_FOUR)
    assert rows[:4] == (
        ("a", "a", "a", "a", "a"),
        ("a", "b", "b", "b", "b"),
        ("a", "c", "c", "c", "c"),
        ("a", "d", "d", "d", "d"),
    )


def test_two_columns_are_covered_by_their_product_in_pair_order():
    columns = (("X-1", ("a", "b")), ("X-2", ("a", "b")))
    assert covering_rows(columns) == (
        (("a", "a"), ("a", "b"), ("b", "a"), ("b", "b")),
        0,
    )


def test_a_one_value_column_adds_no_rows_of_its_own():
    columns = (("X-1", ("x",)), ("X-2", ("p", "q")))
    assert covering_rows(columns) == ((("x", "p"), ("x", "q")), 0)


@pytest.mark.parametrize(("budget", "left"), [(0, 160), (1, 150), (2, 140)])
def test_the_budget_caps_the_rows_and_reports_the_pairs_left(budget, left):
    rows, uncovered = covering_rows(FIVE_BY_FOUR, budget=budget)
    assert len(rows) == budget
    assert uncovered == left


@pytest.mark.parametrize("budget", [0, 1, 5, 12])
def test_the_uncovered_count_is_what_the_rows_leave(budget):
    rows, uncovered = covering_rows(FIVE_BY_FOUR, budget=budget)
    assert uncovered == len(all_pairs(FIVE_BY_FOUR)) - len(pairs_shown_by(rows))


@given(st.lists(st.integers(min_value=1, max_value=4), min_size=2, max_size=6))
def test_covering_rows_show_every_pair_once_the_budget_allows(sizes):
    columns = tuple((f"X-{n}", tuple("abcd"[:size])) for n, size in enumerate(sizes, 1))
    rows, uncovered = covering_rows(columns)
    assert uncovered == 0
    assert pairs_shown_by(rows) == all_pairs(columns)
    assert len(set(rows)) == len(rows)
    for row in rows:
        assert all(v in domain for v, (_, domain) in zip(row, columns, strict=True))


def test_a_row_that_covers_no_new_pair_is_reported(monkeypatch):
    monkeypatch.setattr(context_table, "covering_row", lambda *args: ())
    with pytest.raises(InvariantError) as caught:
        covering_rows(FIVE_BY_FOUR)
    assert str(caught.value) == "covering row made no progress"
