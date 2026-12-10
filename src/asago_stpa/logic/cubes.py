"""Cube algebra: membership, intersection, subsumption and product size.

A cube lists some variables and the values each may take. A variable the cube
does not list may take any value.
"""

import math

from asago_stpa.model.base import Cube

# A row is named by joining its values with this.
ROW_SEPARATOR = "|"


def contains(c: Cube, columns: tuple[str, ...], row: tuple[str, ...]) -> bool:
    """Whether `row`, which holds one value per column, lies in the cube.

    A cube that lists a variable with no column contains no row, because the row
    says nothing about that variable. A row that does not match `columns` in
    length raises `ValueError`.
    """
    value_of = dict(zip(columns, row, strict=True))
    return all(
        entry.var in value_of and value_of[entry.var] in entry.values for entry in c
    )


def intersects(a: Cube, b: Cube) -> bool:
    """Whether some assignment of values lies in both cubes.

    The cubes intersect when every variable they list keeps at least one value
    after the value sets of both cubes are intersected. A cube that lists a
    variable with no values holds no assignment, so it intersects nothing.
    """
    shared: dict[str, frozenset[str]] = {}
    for entry in (*a, *b):
        known = shared.get(entry.var)
        shared[entry.var] = entry.values if known is None else known & entry.values
    return all(shared.values())


def subsumes(wider: Cube, narrower: Cube) -> bool:
    """Whether every assignment in `narrower` lies in `wider`.

    Each variable `wider` lists must be listed by `narrower` with values that all
    lie in the values `wider` allows. A cube that lists nothing holds every
    assignment, so it subsumes any cube.
    """
    held = {entry.var: entry.values for entry in narrower}
    return all(entry.var in held and held[entry.var] <= entry.values for entry in wider)


def product_size(columns: tuple[tuple[str, tuple[str, ...]], ...]) -> int:
    """The number of rows in the full product of the column domains."""
    return math.prod(len(domain) for _, domain in columns)
