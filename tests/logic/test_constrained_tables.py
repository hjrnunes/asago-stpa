"""Tests for constrained tables and don't-care minimisation."""

import itertools

from constraint_helpers import forbid
from logic_helpers import cells_with

from asago_stpa.logic import context_table
from asago_stpa.logic.context_table import build_table, covering_rows
from asago_stpa.logic.judgements import minimise

THREE = (("X-1", ("no", "yes")), ("X-2", ("no", "yes")), ("X-3", ("no", "yes")))
NOT_12 = (forbid(1, X_1=("yes",), X_2=("yes",)),)


def test_an_exhaustive_table_leaves_out_infeasible_rows_and_counts_them():
    built = build_table("CT-1", "CA-1", THREE, constraints=NOT_12)
    t = built.table
    assert t.coverage == "exhaustive" and t.pruned_rows == 2
    assert len(t.rows) == 6
    assert all(not (r[0] == "yes" and r[1] == "yes") for r in t.rows)


def test_no_constraints_gives_the_unconstrained_table():
    plain = build_table("CT-1", "CA-1", THREE).table
    same = build_table("CT-1", "CA-1", THREE, constraints=()).table
    assert plain == same and plain.pruned_rows == 0 and len(plain.rows) == 8


def test_a_constraint_can_bring_a_table_within_the_row_budget(monkeypatch):
    monkeypatch.setattr(context_table, "ROW_BUDGET", 6)
    assert build_table("CT-1", "CA-1", THREE).table.coverage == "covering"
    t = build_table("CT-1", "CA-1", THREE, constraints=NOT_12).table
    assert t.coverage == "exhaustive" and len(t.rows) == 6


def test_a_covering_table_skips_impossible_pairs_and_infeasible_rows(monkeypatch):
    monkeypatch.setattr(context_table, "ROW_BUDGET", 3)
    built = build_table("CT-1", "CA-1", THREE, constraints=NOT_12)
    t = built.table
    assert t.coverage == "covering" and t.pruned_rows == 1
    assert all(not (r[0] == "yes" and r[1] == "yes") for r in t.rows)
    shown = {(r[0], r[1]) for r in t.rows}
    assert shown <= set(itertools.product(("no", "yes"), repeat=2)) - {("yes", "yes")}


def test_covering_rows_never_yield_an_infeasible_row():
    rows, _ = covering_rows(THREE, 8, NOT_12)
    assert rows and all(not (r[0] == "yes" and r[1] == "yes") for r in rows)


# Don't-cares.


GAP = frozenset(
    r for r in itertools.product(("no", "yes"), repeat=3) if r[:2] == ("yes", "yes")
)


def table_with_gap():
    return build_table("CT-1", "CA-1", THREE, constraints=NOT_12).table


def test_an_infeasible_row_fills_a_cube():
    table = table_with_gap()
    cells = cells_with(
        table,
        hazardous=["|".join(r) for r in table.rows if r[0] == "no" or r[1] == "no"],
    )
    without = minimise(table, cells, "provided", "V-1", "")
    with_gap = minimise(table, cells, "provided", "V-1", "", GAP)
    assert len(without) == 2
    assert len(with_gap) == 1


def test_a_dont_care_never_absorbs_an_excluded_or_undecided_row():
    table = table_with_gap()
    gap = frozenset(
        r for r in itertools.product(("no", "yes"), repeat=3) if r[:2] == ("yes", "yes")
    )
    for other in ("excluded", "unresolved", "unassessed"):
        cells = cells_with(
            table,
            hazardous=["yes|no|no"],
            **{other: ["no|no|no", "no|yes|no"]},
        )
        found = minimise(table, cells, "provided", "V-1", "", gap)
        for c in found:
            values = {e.var: e.values for e in c}
            assert not ("no" in values["X-1"] and "no" in values["X-2"])
            assert not ("no" in values["X-1"] and "yes" in values["X-2"])


def test_a_cube_of_only_dont_cares_is_not_drafted():
    table = table_with_gap()
    gap = frozenset(
        r for r in itertools.product(("no", "yes"), repeat=3) if r[:2] == ("yes", "yes")
    )
    cells = cells_with(table, excluded=["no|no|no"])
    assert minimise(table, cells, "provided", "V-1", "", gap) == ()


def test_a_covering_table_ignores_dont_cares(monkeypatch):
    monkeypatch.setattr(context_table, "ROW_BUDGET", 3)
    table = build_table("CT-1", "CA-1", THREE, constraints=NOT_12).table
    row = table.rows[0]
    cells = cells_with(table, hazardous=["|".join(row)])
    gap = frozenset({("yes", "yes", "no"), ("yes", "yes", "yes")})
    assert minimise(table, cells, "provided", "V-1", "", gap) == minimise(
        table, cells, "provided", "V-1", ""
    )
