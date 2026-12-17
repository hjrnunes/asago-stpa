"""Domain constraints: combinations of states that cannot occur together.

A constraint forbids a cube over the variables of one controller. A row of a
context table that lies inside a forbidden cube is infeasible, and the table
leaves it out. A constraint over a variable the table has no column for never
applies to that table. Every enumeration is bounded by `ENUM_BUDGET`; a product
that is larger is not enumerated, and the answer is the safe one (nothing is
pruned, nothing is judged dead).
"""

import itertools
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from asago_stpa.logic.cubes import ROW_SEPARATOR, contains, product_size, subsumes
from asago_stpa.model.base import Cube, Frozen
from asago_stpa.model.structure import DomainConstraint, ValueOrder
from asago_stpa.model.ucas import ContextTable

if TYPE_CHECKING:
    from asago_stpa.logic.judgements import CellAssessment

Row = tuple[str, ...]
Domains = tuple[tuple[str, tuple[str, ...]], ...]

ENUM_BUDGET = 4096
MIN_FORBIDDEN_VARIABLES = 2


def _names(columns: Domains) -> tuple[str, ...]:
    return tuple(var for var, _ in columns)


def is_feasible(
    row: Row, columns: Domains, constraints: Sequence[DomainConstraint]
) -> bool:
    """Whether no constraint forbids the row."""
    names = _names(columns)
    return not any(contains(c.forbids, names, row) for c in constraints)


def _product(columns: Domains) -> Sequence[Row]:
    return tuple(itertools.product(*(domain for _, domain in columns)))


def fits(columns: Domains) -> bool:
    """Whether the product of the columns may be enumerated."""
    return product_size(columns) <= ENUM_BUDGET


def feasible_rows(
    columns: Domains, constraints: Sequence[DomainConstraint]
) -> tuple[Row, ...]:
    """Every feasible row of the product, in `itertools.product` order."""
    return tuple(r for r in _product(columns) if is_feasible(r, columns, constraints))


def feasible_row_count(
    columns: Domains, constraints: Sequence[DomainConstraint]
) -> int:
    """The number of feasible rows. A product too large to enumerate is counted
    whole, as if nothing were forbidden."""
    if not constraints or not fits(columns):
        return product_size(columns)
    return len(feasible_rows(columns, constraints))


def infeasible_rows(
    columns: Domains, constraints: Sequence[DomainConstraint]
) -> frozenset[Row]:
    """Every infeasible row of the product; none when the product is too large
    to enumerate."""
    if not constraints or not fits(columns):
        return frozenset()
    return frozenset(
        r for r in _product(columns) if not is_feasible(r, columns, constraints)
    )


def _involved(columns: Domains, constraints: Sequence[DomainConstraint]) -> Domains:
    """The columns that some constraint lists, in column order."""
    listed = {e.var for c in constraints for e in c.forbids}
    return tuple((var, domain) for var, domain in columns if var in listed)


def completable(
    fixed: Mapping[str, str], columns: Domains, constraints: Sequence[DomainConstraint]
) -> bool:
    """Whether some feasible row has the fixed values. A column no constraint
    lists is free, so only the listed columns that are not fixed are tried. A
    product too large to enumerate counts as completable."""
    if not constraints:
        return True
    free = tuple(
        (var, domain)
        for var, domain in _involved(columns, constraints)
        if var not in fixed
    )
    if not fits(free):
        return True
    base = {var: fixed.get(var, domain[0]) for var, domain in columns}
    return any(
        is_feasible(
            tuple({**base, **dict(zip(_names(free), combo, strict=True))}.values()),
            columns,
            constraints,
        )
        for combo in _product(free)
    )


def impossible_pairs(
    columns: Domains, constraints: Sequence[DomainConstraint]
) -> frozenset[tuple[tuple[int, str], tuple[int, str]]]:
    """The pairs of values of two columns that no feasible row shows."""
    if not constraints:
        return frozenset()
    return frozenset(
        ((i, a), (j, b))
        for i, j in itertools.combinations(range(len(columns)), 2)
        for a in columns[i][1]
        for b in columns[j][1]
        if not completable({columns[i][0]: a, columns[j][0]: b}, columns, constraints)
    )


# Satisfiability of what a model proposes.


def _entry_problems(
    label: str, forbids: Cube, domains: Mapping[str, tuple[str, ...]]
) -> tuple[str, ...]:
    found: list[str] = []
    for entry in forbids:
        domain = domains.get(entry.var)
        if domain is None:
            found.append(f"{label}: {entry.var} is not a variable of the controller")
        elif not entry.values or not entry.values <= set(domain):
            found.append(
                f"{label}: {entry.var} lists values outside its domain "
                f"({', '.join(domain)})"
            )
    return tuple(found)


def _shape_problems(
    label: str, forbids: Cube, domains: Mapping[str, tuple[str, ...]]
) -> tuple[str, ...]:
    if len({e.var for e in forbids}) < MIN_FORBIDDEN_VARIABLES:
        return (
            f"{label}: a constraint forbids a combination of at least two "
            "variables; narrow the domain of one variable instead",
        )
    return _entry_problems(label, forbids, domains)


def _dead_values(
    columns: Domains, constraints: Sequence[DomainConstraint]
) -> tuple[tuple[str, str], ...]:
    """The (variable, value) pairs that no feasible row shows."""
    return tuple(
        (var, value)
        for var, domain in _involved(columns, constraints)
        for value in domain
        if not completable({var: value}, columns, constraints)
    )


def satisfiability_problems(
    domains: Mapping[str, tuple[str, ...]], constraints: Sequence[DomainConstraint]
) -> tuple[str, ...]:
    """What is wrong with a constraint set over the given variable domains: a
    constraint over fewer than two variables, an unknown variable or value, a
    set that forbids every row, or one that leaves a domain value no row."""
    shape = tuple(
        p for c in constraints for p in _shape_problems(c.id, c.forbids, domains)
    )
    if shape or not constraints:
        return shape
    columns = tuple((var, domain) for var, domain in domains.items())
    if feasible_row_count(_involved(columns, constraints), constraints) == 0:
        return ("the constraints together forbid every combination of states",)
    return tuple(
        f"no feasible combination has {var} = {value!r}; the constraints leave "
        "that value impossible, so drop it from the domain or relax them"
        for var, value in _dead_values(columns, constraints)
    )


# Redundant constraints.

MAX_DOMAIN_CONSTRAINTS = 16


def _simplicity(cubes: Sequence[Cube], position: int) -> tuple[int, int, int]:
    cube_ = cubes[position]
    return (len(cube_), -sum(len(e.values) for e in cube_), position)


def minimal_positions(cubes: Sequence[Cube]) -> tuple[int, ...]:
    """The positions of the cubes that no other cube subsumes, an identical one
    kept once, fewest variables first, then most values, then earliest."""
    kept: list[int] = []
    for i in sorted(range(len(cubes)), key=lambda p: _simplicity(cubes, p)):
        if not any(subsumes(cubes[j], cubes[i]) for j in kept):
            kept.append(i)
    return tuple(kept)


# Value dominance.


class Inversion(Frozen):
    """A weaker state judged safe beside a stronger state judged hazardous, for
    one variable and vulnerability, with every other column equal. `rows` counts
    the pairs of rows."""

    variable: str
    weaker: str
    stronger: str
    vulnerability: str
    rows: int


def _provided_verdicts(
    cells: Sequence["CellAssessment"],
) -> dict[tuple[str, str], dict[Row, str]]:
    """For each (partition, vulnerability) of the provided cells, the verdict of
    each row."""
    found: dict[tuple[str, str], dict[Row, str]] = {}
    for c in cells:
        if c.type == "provided":
            held = found.setdefault((c.partition, c.vulnerability), {})
            held[tuple(c.row.split(ROW_SEPARATOR))] = c.verdict
    return found


def _swapped(row: Row, position: int, value: str) -> Row:
    return (*row[:position], value, *row[position + 1 :])


def _inverted(
    held: Mapping[Row, str], row: Row, position: int, pair: tuple[str, str]
) -> bool:
    weaker, stronger = pair
    return (
        held[row] == "excluded"
        and row[position] == weaker
        and held.get(_swapped(row, position, stronger)) == "hazardous"
    )


def _row_pairs(
    order: ValueOrder, domain: tuple[str, ...]
) -> tuple[tuple[str, str], ...]:
    """The (weaker, stronger) pairs of the order's values that the domain holds."""
    held = tuple(v for v in order.ordered_values if v in domain)
    return tuple(itertools.combinations(held, 2))


def _order_inversions(
    order: ValueOrder, position: int, domain: tuple[str, ...], held: Mapping[Row, str]
) -> tuple[tuple[str, str], ...]:
    return tuple(
        pair
        for row in held
        for pair in _row_pairs(order, domain)
        if _inverted(held, row, position, pair)
    )


def monotonicity_inversions(
    table: ContextTable,
    cells: Sequence["CellAssessment"],
    value_orders: Sequence[ValueOrder],
) -> tuple[Inversion, ...]:
    """The inversions of the ordered variables of the table: a row excluded at a
    weaker state whose twin at a stronger state is hazardous, for the provided
    type. It reads the cells and changes none."""
    columns = dict(table.columns)
    names = _names(table.columns)
    counts: Counter[tuple[str, str, str, str]] = Counter()
    for order in value_orders:
        if order.variable not in columns:
            continue
        position = names.index(order.variable)
        for (_, vulnerability), held in _provided_verdicts(cells).items():
            for weaker, stronger in _order_inversions(
                order, position, columns[order.variable], held
            ):
                counts[(order.variable, weaker, stronger, vulnerability)] += 1
    return tuple(
        Inversion(variable=v, weaker=w, stronger=s, vulnerability=x, rows=n)
        for (v, w, s, x), n in sorted(counts.items())
    )
