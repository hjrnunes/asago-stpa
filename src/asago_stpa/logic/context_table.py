"""Context tables: every row of the product when it fits the row budget, and a
bounded pairwise cover when it does not.

A covering table shows every pair of values of every two columns in some row.
The cover grows one row at a time and never enumerates the product, so its cost
depends on the row budget and not on the size of the product. When the budget
ends the build before every pair is covered, the build reports the pairs left.
Every column holds at least one value.
"""

import itertools
from collections.abc import Sequence

from asago_stpa.invariants import InvariantError
from asago_stpa.logic.constraints import (
    completable,
    feasible_row_count,
    feasible_rows,
    impossible_pairs,
)
from asago_stpa.logic.cubes import ROW_SEPARATOR, product_size
from asago_stpa.model.base import Frozen
from asago_stpa.model.structure import DomainConstraint
from asago_stpa.model.ucas import ContextTable

ROW_BUDGET = 256

Domains = tuple[tuple[str, tuple[str, ...]], ...]
# Two (column position, value) halves, in position order.
Pair = tuple[tuple[int, str], tuple[int, str]]


class TableBuild(Frozen):
    """A built table and the number of value pairs a covering table leaves out."""

    table: ContextTable
    uncovered_pairs: int


def build_table(
    table_id: str,
    action: str,
    columns: Domains,
    omitted: tuple[str, ...] = (),
    constraints: Sequence[DomainConstraint] = (),
) -> TableBuild:
    """Build the table of `columns` for one action.

    The table is exhaustive, in `itertools.product` order, when the feasible rows
    fit the row budget. Otherwise it is a covering table, and `uncovered_pairs`
    counts the pairs the budget left out. The domain `constraints` take
    infeasible rows out of an exhaustive table and impossible pairs out of a
    covering one; `pruned_rows` counts what they took out. A value that holds the
    row separator raises `ValueError`, because a row is named by joining its
    values.
    """
    reject_separator(columns)
    exhaustive = feasible_row_count(columns, constraints) <= ROW_BUDGET
    if exhaustive:
        rows, uncovered = feasible_rows(columns, constraints), 0
        pruned = product_size(columns) - len(rows)
    else:
        rows, uncovered = covering_rows(columns, constraints=constraints)
        pruned = len(impossible_pairs(columns, constraints))
    table = ContextTable(
        id=table_id,
        action=action,
        columns=columns,
        rows=rows,
        coverage="exhaustive" if exhaustive else "covering",
        omitted=omitted,
        pruned_rows=pruned,
    )
    return TableBuild(table=table, uncovered_pairs=uncovered)


def reject_separator(columns: Domains) -> None:
    """Raise `ValueError` naming the first value that holds the row separator."""
    for var, domain in columns:
        for value in domain:
            if ROW_SEPARATOR in value:
                raise ValueError(
                    f"column {var} has the value {value!r}, "
                    f"which contains {ROW_SEPARATOR!r}"
                )


def exhaustive_rows(columns: Domains) -> tuple[tuple[str, ...], ...]:
    """Every row of the product, each domain in its given order."""
    return tuple(itertools.product(*(domain for _, domain in columns)))


def all_pairs(columns: Domains) -> frozenset[Pair]:
    """Every pair of values of every two columns."""
    return frozenset(
        ((i, a), (j, b))
        for i, j in itertools.combinations(range(len(columns)), 2)
        for a in columns[i][1]
        for b in columns[j][1]
    )


def pairs_in_row(row: Sequence[str | None]) -> frozenset[Pair]:
    """The pairs a row shows. A `None` position is still open and shows none."""
    fixed = [
        (position, value) for position, value in enumerate(row) if value is not None
    ]
    return frozenset(itertools.combinations(fixed, 2))


def _gain(
    position: int,
    value: str,
    partial: Sequence[str | None],
    uncovered: frozenset[Pair],
) -> int:
    """How many uncovered pairs `value` at `position` forms with the fixed ones."""
    return sum(
        tuple(sorted(((position, value), (other_position, other)))) in uncovered
        for other_position, other in enumerate(partial)
        if other is not None
    )


def _allowed(
    position: int,
    partial: Sequence[str | None],
    columns: Domains,
    constraints: Sequence[DomainConstraint],
) -> tuple[str, ...]:
    """The values at `position` after which some feasible row still holds the
    fixed values of `partial`. All the values when none does."""
    var, domain = columns[position]
    fixed = {c[0]: v for c, v in zip(columns, partial, strict=True) if v is not None}
    kept = tuple(
        value
        for value in domain
        if completable({**fixed, var: value}, columns, constraints)
    )
    return kept or domain


def best_value(
    position: int,
    partial: Sequence[str | None],
    columns: Domains,
    uncovered: frozenset[Pair],
    constraints: Sequence[DomainConstraint] = (),
) -> str:
    """The value at `position` that forms the most uncovered pairs with `partial`.

    `partial` holds the fixed values of the row so far and `None` elsewhere. A
    value that no feasible row can complete is not offered. The first such value
    in domain order wins a tie.
    """
    return max(
        _allowed(position, partial, columns, constraints),
        key=lambda value: _gain(position, value, partial, uncovered),
    )


def covering_row(
    seed: Pair,
    columns: Domains,
    uncovered: frozenset[Pair],
    constraints: Sequence[DomainConstraint] = (),
) -> tuple[str, ...]:
    """A row that shows `seed`, with the other columns filled left to right."""
    row: list[str | None] = [None] * len(columns)
    for position, value in seed:
        row[position] = value
    for position in range(len(columns)):
        if row[position] is None:
            row[position] = best_value(position, row, columns, uncovered, constraints)
    return tuple(row)


def covering_rows(
    columns: Domains,
    budget: int = ROW_BUDGET,
    constraints: Sequence[DomainConstraint] = (),
) -> tuple[tuple[tuple[str, ...], ...], int]:
    """Rows that show every pair of values of every two columns, and what is left.

    Each row starts from the smallest pair still uncovered, so each row covers at
    least one new pair. The build stops when no pair is left or `budget` rows
    exist. It returns the rows and the number of pairs still uncovered, which is
    positive only when the budget ended the build. A pair that no feasible row
    shows is left out of the pairs to cover.
    """
    uncovered = all_pairs(columns) - impossible_pairs(columns, constraints)
    rows: list[tuple[str, ...]] = []
    for _ in range(budget):
        if not uncovered:
            break
        row = covering_row(min(uncovered), columns, uncovered, constraints)
        covered = pairs_in_row(row) & uncovered
        if not covered:
            raise InvariantError("covering row made no progress")
        rows.append(row)
        uncovered -= covered
    return tuple(rows), len(uncovered)
