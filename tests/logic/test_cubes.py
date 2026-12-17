"""Tests for cube membership, intersection and product size."""

from itertools import product
from math import prod

import pytest
from hypothesis import given
from hypothesis import strategies as st

from asago_stpa.logic.cubes import contains, intersects, product_size
from asago_stpa.model.base import cube

COLUMNS = ("a", "b")

NAMES = ("a", "b", "c")
VALUES = ("1", "2", "3")
ROWS = tuple(product(VALUES, repeat=len(NAMES)))

# Value sets may be empty, so the properties cover cubes that hold no row.
cubes = st.dictionaries(
    st.sampled_from(NAMES), st.frozensets(st.sampled_from(VALUES))
).map(cube)


def test_product_size_multiplies_the_domain_sizes():
    columns = (("a", ("1", "2")), ("b", ("1", "2", "3")))
    assert product_size(columns) == 6


def test_product_size_multiplies_rather_than_adds():
    columns = (("a", ("1", "2")), ("b", ("1", "2", "3")), ("c", ("1", "2", "3", "4")))
    assert product_size(columns) == 24


def test_product_size_of_one_column_is_its_domain_size():
    assert product_size((("a", ("1", "2", "3", "4")),)) == 4


def test_product_size_of_no_columns_is_one():
    assert product_size(()) == 1


def test_product_size_with_an_empty_domain_is_zero():
    assert product_size((("a", ("1", "2")), ("b", ()))) == 0


@given(
    st.lists(
        st.tuples(
            st.text("xyz", min_size=1, max_size=2),
            st.lists(st.sampled_from("abcd"), max_size=4).map(tuple),
        ),
        max_size=4,
    ).map(tuple)
)
def test_product_size_counts_the_rows_of_the_product(columns):
    domains = [domain for _, domain in columns]
    assert product_size(columns) == len(tuple(product(*domains)))


def test_contains_matches_the_listed_values():
    c = cube({"a": ["1"]})
    assert contains(c, COLUMNS, ("1", "3")) is True
    assert contains(c, COLUMNS, ("2", "3")) is False


def test_the_empty_cube_contains_every_row():
    assert contains(cube({}), COLUMNS, ("1", "3")) is True
    assert contains(cube({}), (), ()) is True


def test_contains_accepts_any_value_the_cube_lists():
    c = cube({"a": ["1", "2"]})
    assert contains(c, COLUMNS, ("2", "x")) is True
    assert contains(c, COLUMNS, ("3", "x")) is False


def test_contains_needs_every_entry_to_hold():
    c = cube({"a": ["1"], "b": ["3"]})
    assert contains(c, COLUMNS, ("1", "3")) is True
    assert contains(c, COLUMNS, ("1", "2")) is False
    assert contains(c, COLUMNS, ("2", "3")) is False


def test_contains_reads_each_variable_from_its_own_column():
    c = cube({"b": ["3"]})
    assert contains(c, COLUMNS, ("1", "3")) is True
    assert contains(c, COLUMNS, ("3", "1")) is False


def test_a_cube_naming_a_variable_the_row_lacks_contains_no_row():
    assert contains(cube({"z": ["1"]}), COLUMNS, ("1", "1")) is False


def test_a_cube_with_no_values_for_a_variable_contains_no_row():
    assert contains(cube({"a": []}), COLUMNS, ("1", "3")) is False


def test_contains_rejects_a_row_that_does_not_match_the_columns():
    with pytest.raises(ValueError):
        contains(cube({"a": ["1"]}), COLUMNS, ("1",))
    with pytest.raises(ValueError):
        contains(cube({"a": ["1"]}), COLUMNS, ("1", "2", "3"))


@given(cubes)
def test_a_cube_contains_the_product_of_its_value_sets(c):
    sizes = {entry.var: len(entry.values) for entry in c}
    expected = prod(sizes.get(name, len(VALUES)) for name in NAMES)
    assert sum(contains(c, NAMES, row) for row in ROWS) == expected


def test_cubes_over_disjoint_values_do_not_intersect():
    assert intersects(cube({"a": ["1"]}), cube({"a": ["2"]})) is False


def test_cubes_over_different_variables_intersect():
    assert intersects(cube({"a": ["1"]}), cube({"b": ["2"]})) is True


def test_cubes_sharing_a_value_intersect():
    assert intersects(cube({"a": ["1", "2"]}), cube({"a": ["2", "3"]})) is True


def test_one_disjoint_variable_keeps_the_cubes_apart():
    a = cube({"a": ["1"], "b": ["1"]})
    b = cube({"a": ["1"], "b": ["2"]})
    assert intersects(a, b) is False
    assert intersects(b, a) is False


def test_the_empty_cube_intersects_every_cube_that_holds_a_row():
    assert intersects(cube({}), cube({"a": ["1"]})) is True
    assert intersects(cube({"a": ["1"]}), cube({})) is True
    assert intersects(cube({}), cube({})) is True


def test_a_cube_with_no_values_for_a_variable_intersects_nothing():
    empty = cube({"a": []})
    assert intersects(empty, cube({"b": ["1"]})) is False
    assert intersects(cube({"b": ["1"]}), empty) is False
    assert intersects(empty, cube({})) is False
    assert intersects(empty, empty) is False


@given(cubes, cubes)
def test_cubes_intersect_when_one_row_lies_in_both(a, b):
    in_both = any(contains(a, NAMES, row) and contains(b, NAMES, row) for row in ROWS)
    assert intersects(a, b) is in_both


def test_a_cube_subsumes_a_narrower_one():
    from asago_stpa.logic.cubes import subsumes

    wide = cube({"a": ["1", "2"]})
    narrow = cube({"a": ["1"], "b": ["x"]})
    assert subsumes(wide, narrow)
    assert not subsumes(narrow, wide)


def test_the_empty_cube_holds_every_assignment_and_subsumes_each_cube():
    from asago_stpa.logic.cubes import subsumes

    assert subsumes((), ())
    assert subsumes((), cube({"a": ["1"]}))
    assert not subsumes(cube({"a": ["1"]}), ())


def test_equal_cubes_subsume_each_other_and_others_do_not():
    from asago_stpa.logic.cubes import subsumes

    one = cube({"a": ["1", "2"]})
    assert subsumes(one, cube({"a": ["2", "1"]}))
    assert not subsumes(cube({"a": ["1", "2"]}), cube({"a": ["2", "3"]}))
    assert not subsumes(cube({"a": ["1"]}), cube({"a": ["2"]}))
    assert not subsumes(cube({"a": ["1"]}), cube({"b": ["1"]}))
