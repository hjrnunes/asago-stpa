"""Tests for partitioned cell expansion, Thomas's conflicts and minimisation."""

import hashlib
import itertools
import json
import os
import random
import subprocess
import sys

import pytest
from hypothesis import given
from hypothesis import strategies as st
from logic_helpers import cell, cells_with, late, needs, region

from asago_stpa.invariants import InvariantError
from asago_stpa.logic import judgements
from asago_stpa.logic.context_table import build_table
from asago_stpa.logic.cubes import contains
from asago_stpa.logic.judgements import (
    CellAssessment,
    candidate_cubes,
    cell_verdict,
    column_sets,
    contradictions,
    control_conflicts,
    covering_regions,
    cube_from_sets,
    cube_within,
    derive_uca_drafts,
    drop_subsumed,
    eq3_conflicts,
    eq5_conflicts,
    expand_cells,
    hazardous_rows,
    merge_bound,
    merge_drafts,
    merge_pair,
    merge_round,
    merging_pairs,
    minimise,
    needing_judgements,
    partition_key,
    row_cube,
    row_from_key,
    row_key,
    standing,
    unassessed,
)
from asago_stpa.model.base import CubeEntry, cube
from asago_stpa.model.claims import EventRef
from asago_stpa.model.ucas import (
    UCA,
    ContextTable,
    ControlConflict,
    DurationSpec,
    TimingSpec,
)

THREE_BY_TWO_BY_TWO = (
    ("X-1", ("a", "b", "c")),
    ("X-2", ("y", "n")),
    ("X-3", ("y", "n")),
)
ONE_COLUMN = (("X-1", ("a", "b")),)
TWO_COLUMNS = (("X-1", ("a", "b", "c")), ("X-2", ("y", "n")))


def names(table):
    return tuple(var for var, _ in table.columns)


def rows_in(c, table):
    """The rows of the table that lie in the cube, found with plain membership."""
    return {row for row in table.rows if contains(c, names(table), row)}


def one_column():
    return build_table("CT-1", "CA-1", ONE_COLUMN).table


def cover(cube_map, verdict="hazardous", vulns=("V-1",), **fields):
    return region(verdict, cube_map, vulns, **fields)


# Worked examples.


def test_payments_rows_and_functional_conflict(
    pay_table, pay_judgements, pay_functions
):
    cells = expand_cells(pay_table, pay_judgements, ("V-1", "V-4", "V-5"))
    conflicts = control_conflicts(pay_table, cells, pay_functions)
    assert [(c.kind, c.context) for c in conflicts] == [
        (
            "function_and_vulnerability",
            cube({"X-1": ["yes"], "X-2": ["yes"], "X-3": ["no"]}),
        )
    ]


def test_minimise_never_uses_unassessed_cells(pay_table):
    cells = cells_with(
        pay_table, hazardous={"no|yes|no", "no|no|no"}, unassessed={"yes|no|no"}
    )
    cubes = minimise(pay_table, cells, "provided", "V-1", "")
    assert cube({"X-1": ["no"], "X-3": ["no"]}) in cubes
    assert all(
        not contains(c, ("X-1", "X-2", "X-3"), ("yes", "no", "no")) for c in cubes
    )


def test_adjacent_regions_with_different_vulnerabilities_stay_apart(pay_table):
    js = (
        region("hazardous", {"X-1": ["no"], "X-2": ["yes"]}, ("V-1",)),
        region("hazardous", {"X-1": ["no"], "X-2": ["no"]}, ("V-4",)),
    )
    drafts = derive_uca_drafts(
        pay_table, expand_cells(pay_table, js, ("V-1", "V-4")), js
    )
    assert sorted((d.context, d.vulnerabilities) for d in drafts) == sorted(
        [
            (cube({"X-1": ["no"], "X-2": ["yes"]}), ("V-1",)),
            (cube({"X-1": ["no"], "X-2": ["no"]}), ("V-4",)),
        ]
    )


def test_different_timing_bounds_stay_apart(pay_table):
    js = (
        region(
            "hazardous",
            {"X-1": ["no"], "X-2": ["yes"]},
            ("V-1",),
            type="too_late",
            timing=late("1 day"),
        ),
        region(
            "hazardous",
            {"X-1": ["no"], "X-2": ["no"]},
            ("V-1",),
            type="too_late",
            timing=late("1 hour"),
        ),
    )
    drafts = derive_uca_drafts(pay_table, expand_cells(pay_table, js, ("V-1",)), js)
    assert len(drafts) == 2 and {d.timing.bound for d in drafts} == {"1 day", "1 hour"}


def test_partial_projection_has_no_safe_conclusion_and_qualifies_ucas(
    pay_table_omitting_x4,
):
    js = (
        region("excluded", {"X-1": ["yes"]}, ("V-1",)),
        region("hazardous", {"X-1": ["no"]}, ("V-1",)),
    )
    cells = expand_cells(pay_table_omitting_x4, js, ("V-1",))
    assert {c.verdict for c in cells if c.row.startswith("yes")} == {"unresolved"}
    drafts = derive_uca_drafts(pay_table_omitting_x4, cells, js)
    assert all(d.qualified_by == ("X-4",) for d in drafts)
    assert [d.context for d in drafts] == [cube({"X-1": ["no"]})]


def test_contradiction_becomes_unresolved(pay_table):
    js = (
        region("hazardous", {"X-1": ["no"]}, ("V-1",)),
        region("excluded", {"X-2": ["yes"]}, ("V-1",)),
    )
    cells = expand_cells(pay_table, js, ("V-1",))
    assert cell(cells, "no|yes|no", "V-1").verdict == "unresolved"
    assert ("no|yes|no", "provided", "V-1", partition_key(js[0])) in contradictions(
        pay_table, js
    )


def test_act_and_inaction_conflict():
    t = build_table("CT-9", "CA-1", (("X-1", ("a", "b")),)).table
    js = (
        region("hazardous", {"X-1": ["a"]}, ("V-1",), type="provided"),
        region("hazardous", {"X-1": ["a"]}, ("V-2",), type="not_provided"),
    )
    conflicts = control_conflicts(t, expand_cells(t, js, ("V-1", "V-2")), ())
    assert [(c.kind, c.context) for c in conflicts] == [
        ("act_and_inaction", cube({"X-1": ["a"]}))
    ]


def test_unsettled_merging_is_reported(pay_table):
    with pytest.raises(InvariantError, match="after 1 rounds"):
        candidate_cubes(pay_table, frozenset(pay_table.rows), bound=1)


def test_merge_bound_suffices_for_the_whole_table(pay_table):
    assert merge_bound(pay_table) == 4
    cubes = candidate_cubes(
        pay_table, frozenset(pay_table.rows), merge_bound(pay_table)
    )
    assert drop_subsumed(cubes) == (cube({}),)


@given(st.lists(st.sampled_from(("hazardous", "unassessed")), min_size=12, max_size=12))
def test_every_row_inside_a_minimised_cube_is_hazardous(verdicts):
    table = build_table("CT-1", "CA-1", THREE_BY_TWO_BY_TWO).table
    by_verdict = {
        verdict: {
            row_key(r)
            for r, v in zip(table.rows, verdicts, strict=True)
            if v == verdict
        }
        for verdict in ("hazardous", "unassessed")
    }
    cells = cells_with(table, **by_verdict)
    cubes = minimise(table, cells, "provided", "V-1", "")
    hazardous = {row for row in table.rows if row_key(row) in by_verdict["hazardous"]}
    for c in cubes:
        assert rows_in(c, table) <= hazardous
    assert set().union(*map(lambda c: rows_in(c, table), cubes)) == hazardous
    for a, b in itertools.permutations(cubes, 2):
        assert not rows_in(a, table) <= rows_in(b, table)


# Seeded checks over whole tables.


def test_minimising_expanded_cells_loses_no_hazardous_row_and_adds_none():
    table = build_table("CT-1", "CA-1", THREE_BY_TWO_BY_TWO).table
    p = partition_key(region("hazardous", {}, ("V-1",)))
    rng = random.Random(14)
    seen = 0
    for _ in range(200):
        kind = {
            row: rng.choice(("hazardous", "excluded", "unassessed"))
            for row in table.rows
        }
        js = tuple(
            region(
                kind[row],
                {var: [value] for var, value in zip(names(table), row, strict=True)},
                ("V-1",),
            )
            for row in table.rows
            if kind[row] != "unassessed"
        )
        cells = expand_cells(table, js, ("V-1",))
        cubes = minimise(table, cells, "provided", "V-1", p)
        assert cubes == minimise(table, cells, "provided", "V-1", p)
        hazardous = {row for row in table.rows if kind[row] == "hazardous"}
        covered = set()
        for c in cubes:
            assert rows_in(c, table) <= hazardous
            covered |= rows_in(c, table)
        assert covered == hazardous
        for a, b in itertools.permutations(cubes, 2):
            assert not rows_in(a, table) <= rows_in(b, table)
        for row in table.rows:
            ours = [c for c in cells if c.row == row_key(row)]
            assert len(ours) == 1
            assert ours[0].partition == ("" if kind[row] == "unassessed" else p)
            assert ours[0].verdict == kind[row]
        seen += len(cubes)
    assert seen > 0


# Row keys.


def test_row_key_joins_the_values_with_pipes():
    assert row_key(("no", "yes", "no")) == "no|yes|no"
    assert row_key(("a",)) == "a"
    assert row_key(()) == ""


def test_row_from_key_splits_the_key_into_values():
    assert row_from_key("no|yes|no") == ("no", "yes", "no")
    assert row_from_key("a") == ("a",)
    assert row_from_key("") == ()


@given(st.lists(st.text("abc -", min_size=1, max_size=3), min_size=1, max_size=4))
def test_row_from_key_inverts_row_key(values):
    assert row_from_key(row_key(tuple(values))) == tuple(values)


# Partitions.


def test_partition_key_is_the_digest_of_the_judgement_shape():
    stopped = DurationSpec(
        relation="stopped_before",
        reference=None,
        bound="2 days",
        bound_status="specified",
    )
    j = region(
        "hazardous",
        {"X-1": ["no"]},
        ("V-1",),
        type="too_late",
        timing=late("1 day"),
        duration=stopped,
        parameter=None,
        assumptions=("b", "a"),
    )
    shape = [
        "too_late",
        None,
        {
            "reference": {"kind": "state_change", "ref": "X-6", "condition": None},
            "relation": "later_than",
            "bound": "1 day",
            "bound_status": "specified",
        },
        {
            "relation": "stopped_before",
            "reference": None,
            "bound": "2 days",
            "bound_status": "specified",
        },
        ["a", "b"],
    ]
    canonical = json.dumps(shape, sort_keys=True, separators=(",", ":"))
    assert partition_key(j) == hashlib.sha256(canonical.encode()).hexdigest()


def test_partition_key_names_the_parameter():
    j = region("hazardous", {}, ("V-1",), parameter="excessive")
    canonical = '["provided","excessive",null,null,[]]'
    assert partition_key(j) == hashlib.sha256(canonical.encode()).hexdigest()


def test_partition_key_reads_the_condition_of_an_event_reference():
    reference = EventRef(
        kind="state_change", ref="X-6", condition=cube({"X-2": ["b", "a"]})
    )
    timing = TimingSpec(
        reference=reference,
        relation="later_than",
        bound="1 day",
        bound_status="specified",
    )
    j = region("hazardous", {}, ("V-1",), type="too_late", timing=timing)
    shape = [
        "too_late",
        None,
        {
            "reference": {
                "kind": "state_change",
                "ref": "X-6",
                "condition": [{"var": "X-2", "values": ["a", "b"]}],
            },
            "relation": "later_than",
            "bound": "1 day",
            "bound_status": "specified",
        },
        None,
        [],
    ]
    canonical = json.dumps(shape, sort_keys=True, separators=(",", ":"))
    assert partition_key(j) == hashlib.sha256(canonical.encode()).hexdigest()
    other = timing.model_copy(
        update={"reference": reference.model_copy(update={"condition": None})}
    )
    plain = region("hazardous", {}, ("V-1",), type="too_late", timing=other)
    assert partition_key(plain) != partition_key(j)


def test_partition_key_ignores_what_the_partition_does_not_hold():
    base = region("hazardous", {"X-1": ["a"]}, ("V-1",), rid="RJ-1")
    other = region("excluded", {"X-2": ["n"]}, ("V-2", "V-3"), rid="RJ-2")
    assert partition_key(base) == partition_key(other)


def test_partition_key_ignores_the_order_of_assumptions():
    one = region("hazardous", {}, ("V-1",), assumptions=("a", "b"))
    two = region("hazardous", {}, ("V-1",), assumptions=("b", "a"))
    assert partition_key(one) == partition_key(two)


def test_partition_key_tells_every_part_of_the_shape_apart():
    stopped = DurationSpec(
        relation="stopped_before", reference=None, bound=None, bound_status="unresolved"
    )
    shapes = [
        region("hazardous", {}, ("V-1",)),
        region("hazardous", {}, ("V-1",), type="not_provided"),
        region("hazardous", {}, ("V-1",), parameter="excessive"),
        region("hazardous", {}, ("V-1",), parameter="insufficient"),
        region("hazardous", {}, ("V-1",), type="too_late", timing=late("1 day")),
        region("hazardous", {}, ("V-1",), type="too_late", timing=late("1 hour")),
        region("hazardous", {}, ("V-1",), duration=stopped),
        region("hazardous", {}, ("V-1",), assumptions=("a",)),
        region("hazardous", {}, ("V-1",), assumptions=("a", "b")),
    ]
    keys = [partition_key(j) for j in shapes]
    assert len(set(keys)) == len(shapes)
    assert all(len(k) == 64 for k in keys)


# Which regions cover a row.


def test_covering_regions_keep_the_regions_of_one_type_and_partition(pay_table):
    inside = region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-1")
    whole = region("excluded", {}, ("V-1",), rid="RJ-2")
    elsewhere = region("hazardous", {"X-1": ["yes"]}, ("V-1",), rid="RJ-3")
    other_type = region("hazardous", {"X-1": ["no"]}, ("V-1",), type="not_provided")
    other_shape = region("hazardous", {"X-1": ["no"]}, ("V-1",), parameter="excessive")
    unknown = region("hazardous", {"X-9": ["no"]}, ("V-1",))
    everything = (inside, whole, elsewhere, other_type, other_shape, unknown)
    found = covering_regions(
        pay_table,
        ("no", "yes", "no"),
        everything,
        "provided",
        partition_key(inside),
    )
    assert found == (inside, whole)


def test_covering_regions_of_a_row_the_regions_miss_are_empty(pay_table):
    js = (region("hazardous", {"X-1": ["no"]}, ("V-1",)),)
    assert covering_regions(pay_table, ("yes", "yes", "yes"), js, "provided", "") == ()


# Verdicts.


def haz(*vulns):
    return region("hazardous", {}, vulns)


def exc(*vulns):
    return region("excluded", {}, vulns)


def unres(*vulns):
    return region("unresolved", {}, vulns)


@pytest.mark.parametrize(
    ("regions", "plain", "partial"),
    [
        ((), "unassessed", "unassessed"),
        ((haz("V-1"),), "hazardous", "hazardous"),
        ((haz("V-2"),), "unassessed", "unassessed"),
        ((haz("V-1"), haz("V-1", "V-2")), "hazardous", "hazardous"),
        ((exc("V-1"),), "excluded", "unresolved"),
        ((exc("V-2"),), "unassessed", "unassessed"),
        ((exc("V-1"), exc("V-1")), "excluded", "unresolved"),
        ((haz("V-1"), exc("V-1")), "unresolved", "unresolved"),
        ((exc("V-1"), haz("V-1")), "unresolved", "unresolved"),
        ((haz("V-1"), exc("V-2")), "hazardous", "hazardous"),
        ((haz("V-2"), exc("V-1")), "excluded", "unresolved"),
        ((haz("V-2"), exc("V-3")), "unassessed", "unassessed"),
        ((unres("V-1"),), "unresolved", "unresolved"),
        ((unres("V-2"),), "unresolved", "unresolved"),
        ((unres(),), "unresolved", "unresolved"),
        ((unres("V-2"), haz("V-1")), "unresolved", "unresolved"),
        ((exc("V-1"), unres("V-3")), "unresolved", "unresolved"),
    ],
)
def test_cell_verdict(regions, plain, partial):
    assert cell_verdict(regions, "V-1", False) == plain
    assert cell_verdict(regions, "V-1", True) == partial


def test_standing_keeps_the_regions_that_speak_for_the_vulnerability():
    named = haz("V-1", "V-2")
    other = exc("V-2")
    open_ = unres()
    assert standing((named, other, open_), "V-1") == (named, open_)
    assert standing((named, other, open_), "V-2") == (named, other, open_)
    assert standing((), "V-1") == ()


# Cells.


def test_a_cell_records_the_regions_that_decided_it():
    table = build_table("CT-7", "CA-3", ONE_COLUMN).table
    js = (
        region("hazardous", {"X-1": ["a"]}, ("V-1",), rid="RJ-7"),
        region("hazardous", {"X-1": ["a"]}, ("V-1", "V-2"), rid="RJ-3"),
        region("excluded", {"X-1": ["a"]}, ("V-2",), rid="RJ-5"),
    )
    assert expand_cells(table, js, ("V-1",)) == (
        CellAssessment(
            id="n1",
            action="CA-3",
            table="CT-7",
            type="provided",
            row="a",
            vulnerability="V-1",
            partition=partition_key(js[0]),
            verdict="hazardous",
            from_judgements=("RJ-3", "RJ-7"),
        ),
        CellAssessment(
            id="n2",
            action="CA-3",
            table="CT-7",
            type="provided",
            row="b",
            vulnerability="V-1",
            partition="",
            verdict="unassessed",
            from_judgements=(),
        ),
    )


def test_every_requested_vulnerability_gets_a_cell_in_sorted_order():
    js = (region("hazardous", {"X-1": ["a"]}, ("V-1", "V-2")),)
    cells = expand_cells(one_column(), js, ("V-4", "V-1", "V-4", "V-2"))
    assert [(c.row, c.vulnerability) for c in cells] == [
        ("a", "V-1"),
        ("a", "V-2"),
        ("a", "V-4"),
        ("b", "V-1"),
        ("b", "V-2"),
        ("b", "V-4"),
    ]
    assert [c.id for c in cells] == ["n1", "n2", "n3", "n4", "n5", "n6"]


def test_a_vulnerability_no_region_names_is_unassessed_in_the_covered_partition():
    js = (region("hazardous", {"X-1": ["a"]}, ("V-1",)),)
    cells = expand_cells(one_column(), js, ("V-1", "V-9"))
    absent = cell(cells, "a", "V-9")
    assert absent.verdict == "unassessed"
    assert absent.partition == partition_key(js[0])
    assert absent.from_judgements == ()


def test_vulnerabilities_nobody_asked_for_get_no_cell():
    js = (region("hazardous", {"X-1": ["a"]}, ("V-1", "V-2")),)
    cells = expand_cells(one_column(), js, ("V-1",))
    assert {c.vulnerability for c in cells} == {"V-1"}


def test_rows_no_region_of_the_type_covers_get_one_unassessed_cell_each():
    js = (region("hazardous", {"X-1": ["a"]}, ("V-1",)),)
    cells = expand_cells(one_column(), js, ("V-1", "V-2"))
    uncovered = [c for c in cells if c.row == "b"]
    assert [(c.vulnerability, c.partition, c.verdict) for c in uncovered] == [
        ("V-1", "", "unassessed"),
        ("V-2", "", "unassessed"),
    ]
    assert all(c.from_judgements == () for c in uncovered)


def test_a_type_with_no_judgement_gets_no_cells():
    js = (region("hazardous", {"X-1": ["a"]}, ("V-1",), type="not_provided"),)
    assert {c.type for c in expand_cells(one_column(), js, ("V-1",))} == {
        "not_provided"
    }


def test_each_type_is_expanded_alone_and_types_come_in_sorted_order():
    js = (
        region("hazardous", {"X-1": ["a"]}, ("V-1",), type="provided"),
        region("excluded", {"X-1": ["b"]}, ("V-1",), type="not_provided"),
    )
    cells = expand_cells(one_column(), js, ("V-1",))
    assert [(c.type, c.row, c.verdict) for c in cells] == [
        ("not_provided", "a", "unassessed"),
        ("not_provided", "b", "excluded"),
        ("provided", "a", "hazardous"),
        ("provided", "b", "unassessed"),
    ]
    assert [c.partition == "" for c in cells] == [True, False, False, True]


def test_partitions_are_expanded_apart():
    day = region(
        "hazardous", {"X-1": ["a"]}, ("V-1",), type="too_late", timing=late("1 day")
    )
    hour = region("excluded", {}, ("V-1",), type="too_late", timing=late("1 hour"))
    cells = expand_cells(one_column(), (day, hour), ("V-1",))
    day_key, hour_key = partition_key(day), partition_key(hour)
    got = [(c.row, c.partition, c.verdict) for c in cells]
    assert sorted(got[:2]) == sorted(
        [("a", day_key, "hazardous"), ("a", hour_key, "excluded")]
    )
    assert got[2:] == [("b", hour_key, "excluded")]
    assert [c.partition for c in cells[:2]] == sorted(c.partition for c in cells[:2])


def test_a_covered_row_gets_no_cell_in_the_partitions_that_miss_it():
    day = region(
        "hazardous", {"X-1": ["a"]}, ("V-1",), type="too_late", timing=late("1 day")
    )
    hour = region(
        "hazardous", {"X-1": ["b"]}, ("V-1",), type="too_late", timing=late("1 hour")
    )
    cells = expand_cells(one_column(), (day, hour), ("V-1",))
    assert len(cells) == 2
    assert {c.partition for c in cells} == {partition_key(day), partition_key(hour)}
    assert all(c.verdict == "hazardous" for c in cells)


def test_an_unresolved_region_makes_every_vulnerability_unresolved():
    js = (region("unresolved", {"X-1": ["a"]}, ("V-1",), rid="RJ-2"),)
    cells = expand_cells(one_column(), js, ("V-1", "V-2"))
    assert [(c.row, c.vulnerability, c.verdict) for c in cells] == [
        ("a", "V-1", "unresolved"),
        ("a", "V-2", "unresolved"),
        ("b", "V-1", "unassessed"),
        ("b", "V-2", "unassessed"),
    ]
    assert cells[1].from_judgements == ("RJ-2",)


def test_a_contradicted_cell_names_both_regions():
    js = (
        region("hazardous", {"X-1": ["a"]}, ("V-1",), rid="RJ-2"),
        region("excluded", {}, ("V-1",), rid="RJ-1"),
    )
    cells = expand_cells(one_column(), js, ("V-1",))
    first = cell(cells, "a", "V-1")
    assert (first.verdict, first.from_judgements) == ("unresolved", ("RJ-1", "RJ-2"))
    second = cell(cells, "b", "V-1")
    assert (second.verdict, second.from_judgements) == ("excluded", ("RJ-1",))


def test_an_excluded_region_over_a_partial_projection_is_unresolved(
    pay_table_omitting_x4, pay_table
):
    js = (region("excluded", {"X-1": ["yes"]}, ("V-1",)),)
    partial = expand_cells(pay_table_omitting_x4, js, ("V-1",))
    whole = expand_cells(pay_table, js, ("V-1",))
    assert {c.verdict for c in partial if c.row.startswith("yes")} == {"unresolved"}
    assert {c.verdict for c in whole if c.row.startswith("yes")} == {"excluded"}


def test_a_hazardous_region_stays_hazardous_over_a_partial_projection(
    pay_table_omitting_x4,
):
    js = (region("hazardous", {"X-1": ["no"]}, ("V-1",)),)
    cells = expand_cells(pay_table_omitting_x4, js, ("V-1",))
    assert {c.verdict for c in cells if c.row.startswith("no")} == {"hazardous"}


def test_expansion_does_not_depend_on_the_order_of_the_judgements(
    pay_table, pay_judgements
):
    forward = expand_cells(pay_table, pay_judgements, ("V-1", "V-4", "V-5"))
    backward = expand_cells(pay_table, pay_judgements[::-1], ("V-5", "V-4", "V-1"))
    assert forward == backward
    assert len(forward) == 24


def test_a_table_with_no_columns_has_one_row_with_an_empty_key():
    table = build_table("CT-1", "CA-1", ()).table
    js = (region("hazardous", {}, ("V-1",)),)
    (only,) = expand_cells(table, js, ("V-1",))
    assert (only.row, only.verdict) == ("", "hazardous")
    assert minimise(table, (only,), "provided", "V-1", only.partition) == (cube({}),)


def test_no_judgement_gives_no_cells(pay_table):
    assert expand_cells(pay_table, (), ("V-1",)) == ()


def test_no_vulnerability_gives_no_cells(pay_table, pay_judgements):
    assert expand_cells(pay_table, pay_judgements, ()) == ()


# Contradictions.


def test_contradictions_list_the_cells_judged_both_ways(pay_table):
    js = (
        region("hazardous", {"X-1": ["no"]}, ("V-1", "V-4")),
        region("excluded", {"X-2": ["yes"]}, ("V-1", "V-4", "V-5")),
    )
    p = partition_key(js[0])
    assert contradictions(pay_table, js) == (
        ("no|yes|no", "provided", "V-1", p),
        ("no|yes|no", "provided", "V-4", p),
        ("no|yes|yes", "provided", "V-1", p),
        ("no|yes|yes", "provided", "V-4", p),
    )


def test_a_contradiction_needs_the_same_vulnerability(pay_table):
    js = (
        region("hazardous", {"X-1": ["no"]}, ("V-1",)),
        region("excluded", {"X-1": ["no"]}, ("V-4",)),
    )
    assert contradictions(pay_table, js) == ()


def test_a_contradiction_needs_the_same_partition_and_type(pay_table):
    js = (
        region("hazardous", {}, ("V-1",), assumptions=("a",)),
        region("excluded", {}, ("V-1",), assumptions=("b",)),
        region("excluded", {}, ("V-1",), type="not_provided"),
    )
    assert contradictions(pay_table, js) == ()


def test_unresolved_regions_contradict_nothing(pay_table):
    js = (
        region("hazardous", {}, ("V-1",)),
        region("unresolved", {}, ("V-1",)),
    )
    assert contradictions(pay_table, js) == ()


def test_each_contradiction_is_listed_once_in_sorted_order(pay_table):
    js = (
        region("hazardous", {"X-1": ["no"]}, ("V-1",)),
        region("hazardous", {"X-2": ["no"]}, ("V-1",)),
        region("excluded", {"X-1": ["no"], "X-2": ["no"]}, ("V-1",)),
        region("hazardous", {"X-1": ["no"]}, ("V-1",), type="not_provided"),
        region(
            "excluded", {"X-1": ["no"], "X-2": ["no"]}, ("V-1",), type="not_provided"
        ),
    )
    found = contradictions(pay_table, js)
    assert found == tuple(sorted(set(found)))
    assert [(row, type_) for row, type_, *_ in found] == [
        ("no|no|no", "not_provided"),
        ("no|no|no", "provided"),
        ("no|no|yes", "not_provided"),
        ("no|no|yes", "provided"),
    ]


def test_no_contradiction_without_judgements(pay_table):
    assert contradictions(pay_table, ()) == ()


# Conflicts.


def two_tables():
    return build_table("CT-3", "CA-3", ONE_COLUMN).table


def test_providing_and_not_providing_in_one_row_is_an_act_and_inaction_conflict():
    table = two_tables()
    cells = (
        *cells_with(table, hazardous={"a", "b"}, type="provided", vulnerability="V-3"),
        *cells_with(table, hazardous={"a"}, type="provided", vulnerability="V-1"),
        *cells_with(table, hazardous={"a"}, type="not_provided", vulnerability="V-2"),
        *cells_with(table, hazardous={"a"}, type="not_provided", vulnerability="V-1"),
    )
    assert eq3_conflicts(table, cells) == (
        ControlConflict(
            id="",
            kind="act_and_inaction",
            action="CA-3",
            context=cube({"X-1": ["a"]}),
            vulnerabilities=("V-1", "V-2", "V-3"),
            functions=(),
        ),
    )


def test_a_conflict_needs_both_actions_hazardous_in_the_row():
    table = two_tables()
    for other in ("excluded", "unresolved", "unassessed"):
        cells = (
            *cells_with(table, hazardous={"a"}, type="provided"),
            *cells_with(table, **{other: {"a"}}, type="not_provided"),
        )
        assert eq3_conflicts(table, cells) == ()
        assert eq3_conflicts(table, cells[::-1]) == ()


def test_other_types_do_not_make_an_act_and_inaction_conflict():
    table = two_tables()
    cells = (
        *cells_with(table, hazardous={"a"}, type="provided"),
        *cells_with(table, hazardous={"a"}, type="too_late"),
    )
    assert eq3_conflicts(table, cells) == ()
    assert eq3_conflicts(table, cells[1:]) == ()


def test_each_row_of_the_table_has_its_own_act_and_inaction_conflict(pay_table):
    keys = {"yes|yes|no", "no|no|no"}
    cells = (
        *cells_with(pay_table, hazardous=keys, type="provided"),
        *cells_with(pay_table, hazardous=keys | {"no|yes|yes"}, type="not_provided"),
    )
    found = eq3_conflicts(pay_table, cells)
    assert [c.context for c in found] == [
        cube({"X-1": ["yes"], "X-2": ["yes"], "X-3": ["no"]}),
        cube({"X-1": ["no"], "X-2": ["no"], "X-3": ["no"]}),
    ]


def needed_cells(table, keys, vulnerability="V-1"):
    return cells_with(
        table, hazardous=keys, type="provided", vulnerability=vulnerability
    )


def test_a_needed_function_over_a_hazardous_row_is_a_functional_conflict():
    table = two_tables()
    cells = (*needed_cells(table, {"a"}, "V-5"), *needed_cells(table, {"a"}, "V-2"))
    fjs = (
        needs({"X-1": ["a"]}, ("F-2", "F-1"), fid="FJ-1"),
        needs({}, ("F-1", "F-3"), fid="FJ-2"),
    )
    assert eq5_conflicts(table, cells, fjs) == (
        ControlConflict(
            id="",
            kind="function_and_vulnerability",
            action="CA-3",
            context=cube({"X-1": ["a"]}),
            vulnerabilities=("V-2", "V-5"),
            functions=("F-1", "F-2", "F-3"),
        ),
    )


def test_only_a_needed_judgement_over_the_row_makes_a_functional_conflict():
    table = two_tables()
    cells = needed_cells(table, {"a"})
    assert eq5_conflicts(table, cells, (needs({"X-1": ["b"]}),)) == ()
    assert (
        eq5_conflicts(table, cells, (needs({"X-1": ["a"]}, verdict="not_needed"),))
        == ()
    )
    assert (
        eq5_conflicts(table, cells, (needs({"X-1": ["a"]}, verdict="unresolved"),))
        == ()
    )
    assert eq5_conflicts(table, cells, ()) == ()


def test_a_needed_function_needs_a_hazardous_provided_cell_to_conflict():
    table = two_tables()
    fjs = (needs({}),)
    for verdict in ("excluded", "unresolved", "unassessed"):
        cells = cells_with(table, **{verdict: {"a"}}, type="provided")
        assert eq5_conflicts(table, cells, fjs) == ()
    cells = cells_with(table, hazardous={"a"}, type="not_provided")
    assert eq5_conflicts(table, cells, fjs) == ()


def test_needing_judgements_keep_the_needed_ones_that_contain_the_row():
    table = two_tables()
    inside = needs({"X-1": ["a"]}, fid="FJ-1")
    whole = needs({}, ("F-2",), fid="FJ-2")
    elsewhere = needs({"X-1": ["b"]}, fid="FJ-3")
    not_needed = needs({"X-1": ["a"]}, verdict="not_needed", fid="FJ-4")
    open_ = needs({"X-1": ["a"]}, verdict="unresolved", fid="FJ-5")
    found = needing_judgements(
        table, ("a",), (inside, whole, elsewhere, not_needed, open_)
    )
    assert found == (inside, whole)
    assert needing_judgements(table, ("a",), ()) == ()


def test_a_needed_judgement_without_functions_still_conflicts():
    table = two_tables()
    (found,) = eq5_conflicts(table, needed_cells(table, {"b"}), (needs({}, ()),))
    assert (found.context, found.functions) == (cube({"X-1": ["b"]}), ())


def test_control_conflicts_list_eq3_before_eq5_with_handles():
    table = two_tables()
    cells = (
        *cells_with(table, hazardous={"a", "b"}, type="provided", vulnerability="V-1"),
        *cells_with(table, hazardous={"b"}, type="not_provided", vulnerability="V-2"),
    )
    fjs = (needs({"X-1": ["a"]}),)
    found = control_conflicts(table, cells, fjs)
    assert [(c.id, c.kind, c.context) for c in found] == [
        ("n1", "act_and_inaction", cube({"X-1": ["b"]})),
        ("n2", "function_and_vulnerability", cube({"X-1": ["a"]})),
    ]


def test_control_conflicts_are_empty_without_hazards(pay_table):
    cells = cells_with(pay_table, excluded={"yes|yes|yes"})
    assert control_conflicts(pay_table, cells, (needs({}),)) == ()
    assert control_conflicts(pay_table, (), ()) == ()


# Unassessed cells.


def test_unassessed_keeps_only_the_unassessed_cells_in_order(pay_table):
    cells = cells_with(
        pay_table,
        hazardous={"yes|yes|yes"},
        excluded={"yes|yes|no"},
        unresolved={"yes|no|yes"},
        unassessed={"no|no|no", "no|yes|yes"},
    )
    assert unassessed(cells) == tuple(c for c in cells if c.verdict == "unassessed")
    assert [c.row for c in unassessed(cells)] == ["no|no|no", "no|yes|yes"]
    assert [c.row for c in unassessed(cells[::-1])] == ["no|yes|yes", "no|no|no"]
    assert unassessed(()) == ()


# Hazardous rows.


def test_hazardous_rows_pick_one_type_vulnerability_and_partition(pay_table):
    cells = (
        *cells_with(pay_table, hazardous={"yes|yes|yes", "no|no|no"}, partition="p"),
        *cells_with(pay_table, hazardous={"yes|no|yes"}, partition="q"),
        *cells_with(
            pay_table, hazardous={"yes|no|no"}, vulnerability="V-2", partition="p"
        ),
        *cells_with(
            pay_table, hazardous={"no|yes|no"}, type="not_provided", partition="p"
        ),
        *cells_with(
            pay_table, excluded={"no|no|yes"}, unassessed={"no|yes|yes"}, partition="p"
        ),
    )
    assert hazardous_rows(cells, "provided", "V-1", "p") == {
        ("yes", "yes", "yes"),
        ("no", "no", "no"),
    }
    assert hazardous_rows(cells, "provided", "V-1", "q") == {("yes", "no", "yes")}
    assert hazardous_rows(cells, "provided", "V-2", "p") == {("yes", "no", "no")}
    assert hazardous_rows(cells, "not_provided", "V-1", "p") == {("no", "yes", "no")}
    assert hazardous_rows(cells, "provided", "V-1", "r") == frozenset()
    assert isinstance(hazardous_rows(cells, "provided", "V-1", "p"), frozenset)


# Cubes over columns.


def test_column_sets_give_each_column_its_values_or_its_whole_domain():
    c = cube({"X-2": ["n"], "X-1": ["a", "c"]})
    assert column_sets(c, TWO_COLUMNS) == (frozenset("ac"), frozenset("n"))
    assert column_sets(cube({"X-2": ["y"]}), TWO_COLUMNS) == (
        frozenset("abc"),
        frozenset("y"),
    )
    assert column_sets(cube({}), TWO_COLUMNS) == (frozenset("abc"), frozenset("yn"))
    assert column_sets(cube({}), ()) == ()


def test_cube_from_sets_omits_a_column_that_holds_its_whole_domain():
    sets = (frozenset("ab"), frozenset("yn"))
    assert cube_from_sets(sets, TWO_COLUMNS) == cube({"X-1": ["a", "b"]})
    assert cube_from_sets((frozenset("abc"), frozenset("n")), TWO_COLUMNS) == cube(
        {"X-2": ["n"]}
    )
    assert cube_from_sets((frozenset("abc"), frozenset("yn")), TWO_COLUMNS) == cube({})
    assert cube_from_sets((frozenset("a"), frozenset("y")), TWO_COLUMNS) == cube(
        {"X-1": ["a"], "X-2": ["y"]}
    )


def test_cube_from_sets_needs_one_set_per_column():
    with pytest.raises(ValueError, match="zip"):
        cube_from_sets((frozenset("a"),), TWO_COLUMNS)


def test_row_cube_lists_every_column_the_row_narrows():
    assert row_cube(("b", "n"), TWO_COLUMNS) == cube({"X-1": ["b"], "X-2": ["n"]})
    assert row_cube((), ()) == cube({})


def test_row_cube_omits_a_column_with_one_value():
    columns = (("X-1", ("only",)), ("X-2", ("y", "n")))
    assert row_cube(("only", "n"), columns) == cube({"X-2": ["n"]})


def test_row_cube_needs_one_value_per_column():
    with pytest.raises(ValueError, match="zip"):
        row_cube(("a",), TWO_COLUMNS)
    with pytest.raises(ValueError, match="zip"):
        row_cube(("a", "y", "n"), TWO_COLUMNS)


# Merging cubes.


def merged(a, b, columns=TWO_COLUMNS):
    return merge_pair(cube(a), cube(b), columns)


def test_merge_pair_joins_cubes_that_differ_in_one_column():
    assert merged({"X-1": ["a"], "X-2": ["y"]}, {"X-1": ["b"], "X-2": ["y"]}) == cube(
        {"X-1": ["a", "b"], "X-2": ["y"]}
    )
    assert merged({"X-1": ["a"], "X-2": ["y"]}, {"X-1": ["a"], "X-2": ["n"]}) == cube(
        {"X-1": ["a"]}
    )


def test_merge_pair_omits_a_column_the_union_fills():
    assert merged({"X-1": ["a", "b"]}, {"X-1": ["c"]}) == cube({})
    assert merged(
        {"X-1": ["a", "b"], "X-2": ["y"]}, {"X-1": ["c"], "X-2": ["y"]}
    ) == cube({"X-2": ["y"]})


def test_merge_pair_joins_overlapping_sets_that_neither_contains():
    assert merged({"X-1": ["a", "b"]}, {"X-1": ["b", "c"]}) == cube({})
    assert merged({"X-1": ["a", "b"]}, {"X-1": ["b"], "X-2": ["y"]}) is None


def test_merge_pair_is_symmetric():
    a = cube({"X-1": ["a"], "X-2": ["y"]})
    b = cube({"X-1": ["b"], "X-2": ["y"]})
    assert merge_pair(a, b, TWO_COLUMNS) == merge_pair(b, a, TWO_COLUMNS)


def test_merge_pair_refuses_cubes_that_differ_in_two_columns():
    assert merged({"X-1": ["a"], "X-2": ["y"]}, {"X-1": ["b"], "X-2": ["n"]}) is None


def test_merge_pair_refuses_equal_cubes():
    assert merged({"X-1": ["a"]}, {"X-1": ["a"]}) is None
    assert merged({}, {}) is None


def test_merge_pair_refuses_a_cube_that_holds_the_other():
    assert merged({"X-1": ["a", "b"]}, {"X-1": ["a"]}) is None
    assert merged({"X-1": ["a"]}, {"X-1": ["a", "b"]}) is None


def test_merge_pair_reads_an_omitted_column_as_its_whole_domain():
    assert merged({}, {"X-1": ["a"]}) is None
    assert merged({"X-1": ["a"]}, {}) is None
    assert merged({"X-2": ["y"]}, {"X-1": ["a"], "X-2": ["y"]}) is None
    assert merged({"X-2": ["y"]}, {"X-1": ["a"]}) is None


def test_merging_pairs_pair_cubes_that_agree_on_all_columns_but_one():
    columns = TWO_COLUMNS
    aa = cube({"X-1": ["a"], "X-2": ["y"]})
    ba = cube({"X-1": ["b"], "X-2": ["y"]})
    an = cube({"X-1": ["a"], "X-2": ["n"]})
    bn = cube({"X-1": ["b"], "X-2": ["n"]})
    pairs = {frozenset(p) for p in merging_pairs([aa, ba, an, bn], columns)}
    assert pairs == {
        frozenset({aa, ba}),
        frozenset({aa, an}),
        frozenset({bn, ba}),
        frozenset({bn, an}),
    }
    assert list(merging_pairs([], columns)) == []
    assert list(merging_pairs([aa], columns)) == []
    assert list(merging_pairs([aa, bn], columns)) == []


def test_merging_pairs_of_a_table_with_no_columns():
    assert list(merging_pairs([cube({})], ())) == []


def test_merging_pairs_leave_out_cubes_that_overlap_or_nest():
    ab = cube({"X-1": ["a", "b"], "X-2": ["y"]})
    bc = cube({"X-1": ["b", "c"], "X-2": ["y"]})
    b = cube({"X-1": ["b"], "X-2": ["y"]})
    assert list(merging_pairs([ab, bc], TWO_COLUMNS)) == []
    assert list(merging_pairs([ab, b], TWO_COLUMNS)) == []
    assert list(merging_pairs([b, b], TWO_COLUMNS)) == []


def test_merging_pairs_leave_out_a_merge_that_is_already_there():
    a = cube({"X-1": ["a"], "X-2": ["y"]})
    b = cube({"X-1": ["b"], "X-2": ["y"]})
    ab = cube({"X-1": ["a", "b"], "X-2": ["y"]})
    assert list(merging_pairs([a, b], TWO_COLUMNS)) == [(a, b)]
    assert list(merging_pairs([a, b, ab], TWO_COLUMNS)) == []


def test_merging_pairs_read_an_omitted_column_as_its_whole_domain():
    a = cube({"X-1": ["a"]})
    bc = cube({"X-1": ["b", "c"]})
    assert list(merging_pairs([a, bc], TWO_COLUMNS)) == [(a, bc)]
    assert list(merging_pairs([a, bc, cube({})], TWO_COLUMNS)) == []


def test_merging_pairs_offer_one_pair_for_each_new_cube():
    columns = TWO_COLUMNS
    a, b, c = (cube({"X-1": [v], "X-2": ["y"]}) for v in "abc")
    ab = cube({"X-1": ["a", "b"], "X-2": ["y"]})
    bc = cube({"X-1": ["b", "c"], "X-2": ["y"]})
    pairs = list(merging_pairs([a, b, c, ab, bc], columns))
    made = [merge_pair(x, y, columns) for x, y in pairs]
    assert len(pairs) == 2
    assert set(made) == {
        cube({"X-1": ["a", "c"], "X-2": ["y"]}),
        cube({"X-2": ["y"]}),
    }


def test_merging_pairs_keep_a_merge_across_columns_once():
    columns = TWO_COLUMNS
    singles = [cube({"X-1": [v], "X-2": [w]}) for v in "ab" for w in "yn"]
    made = [merge_pair(x, y, columns) for x, y in merging_pairs(singles, columns)]
    assert len(made) == len(set(made)) == 4


def test_merge_round_returns_the_new_merged_cubes(pay_table):
    rows = frozenset(
        {("yes", "yes", "yes"), ("yes", "yes", "no"), ("yes", "no", "yes")}
    )
    singles = frozenset(row_cube(row, pay_table.columns) for row in rows)
    assert merge_round(singles, pay_table, rows) == {
        cube({"X-1": ["yes"], "X-2": ["yes"]}),
        cube({"X-1": ["yes"], "X-3": ["yes"]}),
    }


def test_merge_round_drops_a_merge_that_needs_a_row_outside_the_rows(pay_table):
    two = frozenset({("yes", "yes", "yes"), ("yes", "yes", "no")})
    singles = frozenset(row_cube(row, pay_table.columns) for row in two)
    assert merge_round(singles, pay_table, frozenset({("yes", "yes", "yes")})) == set()


def test_merge_round_drops_a_merge_that_needs_a_row_outside_the_table():
    columns = (("X-1", ("a", "b")), ("X-2", ("y", "n")))
    table = ContextTable(
        id="CT-1",
        action="CA-1",
        columns=columns,
        rows=(("a", "y"), ("b", "y"), ("b", "n")),
        coverage="covering",
    )
    rows = frozenset({("a", "y"), ("a", "n")})
    singles = frozenset(row_cube(row, columns) for row in rows)
    assert merge_round(singles, table, rows) == set()


def test_merge_round_returns_only_cubes_not_found_yet(pay_table):
    rows = frozenset({("yes", "yes", "yes"), ("yes", "yes", "no")})
    singles = {row_cube(row, pay_table.columns) for row in rows}
    pair = cube({"X-1": ["yes"], "X-2": ["yes"]})
    assert merge_round(frozenset(singles), pay_table, rows) == {pair}
    assert merge_round(frozenset(singles | {pair}), pay_table, rows) == set()


def test_merge_round_of_no_cubes_is_empty(pay_table):
    assert merge_round(frozenset(), pay_table, frozenset()) == frozenset()


# The merge bound and the candidates.


def test_merge_bound_counts_the_values_a_cube_can_add_to_a_row(pay_table):
    assert merge_bound(pay_table) == 4
    assert merge_bound(build_table("CT-1", "CA-1", THREE_BY_TWO_BY_TWO).table) == 5
    assert (
        merge_bound(build_table("CT-1", "CA-1", (("X-1", ("a", "b", "c", "d")),)).table)
        == 4
    )


def test_merge_bound_is_at_least_one():
    assert merge_bound(build_table("CT-1", "CA-1", ()).table) == 1
    assert merge_bound(build_table("CT-1", "CA-1", (("X-1", ()),)).table) == 1
    assert merge_bound(build_table("CT-1", "CA-1", (("X-1", ("a",)),)).table) == 1


def test_a_table_with_an_empty_domain_settles_at_once():
    table = build_table("CT-1", "CA-1", (("X-1", ()),)).table
    assert minimise(table, (), "provided", "V-1", "") == ()


def test_candidate_cubes_hold_every_hazardous_cube_in_sorted_order(pay_table):
    rows = frozenset({("yes", "yes", "yes"), ("yes", "yes", "no")})
    found = candidate_cubes(pay_table, rows, 4)
    assert found == (
        cube({"X-1": ["yes"], "X-2": ["yes"]}),
        cube({"X-1": ["yes"], "X-2": ["yes"], "X-3": ["no"]}),
        cube({"X-1": ["yes"], "X-2": ["yes"], "X-3": ["yes"]}),
    )


def test_candidate_cubes_of_the_whole_table_hold_every_cube(pay_table):
    found = candidate_cubes(pay_table, frozenset(pay_table.rows), 4)
    assert len(found) == 27
    assert len(set(found)) == 27
    assert found[0] == cube({})
    assert found == tuple(sorted(found))


def test_candidate_cubes_ignore_rows_the_table_lacks(pay_table):
    rows = frozenset({("yes", "yes", "yes"), ("maybe", "yes", "yes")})
    assert candidate_cubes(pay_table, rows, 4) == (
        cube({"X-1": ["yes"], "X-2": ["yes"], "X-3": ["yes"]}),
    )
    assert candidate_cubes(pay_table, frozenset({("maybe", "no", "no")}), 4) == ()


def test_candidate_cubes_of_no_rows_are_empty(pay_table):
    assert candidate_cubes(pay_table, frozenset(), 1) == ()


def test_candidate_cubes_need_the_whole_bound_for_the_whole_table(pay_table):
    rows = frozenset(pay_table.rows)
    for bound in (1, 2, 3):
        with pytest.raises(InvariantError) as caught:
            candidate_cubes(pay_table, rows, bound)
        assert str(caught.value) == (
            f"minimise: merging did not settle after {bound} rounds"
        )
    assert candidate_cubes(pay_table, rows, 4) == candidate_cubes(pay_table, rows, 9)


def test_candidate_cubes_with_no_rounds_cannot_settle(pay_table):
    with pytest.raises(InvariantError, match="after 0 rounds"):
        candidate_cubes(pay_table, frozenset(pay_table.rows), 0)


def test_candidate_cubes_stop_when_a_round_adds_nothing(monkeypatch, pay_table):
    calls = []

    def count(cubes, table, rows, dont_cares):
        calls.append(len(cubes))
        return frozenset()

    monkeypatch.setattr(judgements, "merge_round", count)
    rows = frozenset(pay_table.rows)
    assert len(candidate_cubes(pay_table, rows, 9)) == 8
    assert calls == [8]


def test_cube_within_needs_every_product_row_present_in_the_rows(pay_table):
    rows = frozenset({("yes", "yes", "yes"), ("yes", "yes", "no"), ("no", "no", "no")})
    assert cube_within(cube({"X-1": ["yes"], "X-2": ["yes"]}), pay_table, rows)
    assert cube_within(
        cube({"X-1": ["no"], "X-2": ["no"], "X-3": ["no"]}), pay_table, rows
    )
    assert not cube_within(cube({"X-1": ["yes"]}), pay_table, rows)
    assert not cube_within(cube({"X-2": ["yes"]}), pay_table, rows)
    assert not cube_within(cube({}), pay_table, rows)


def test_cube_within_accepts_the_whole_table_when_every_row_is_present(pay_table):
    rows = frozenset(pay_table.rows)
    assert len(rows) == 8
    assert cube_within(cube({}), pay_table, rows)
    assert not cube_within(cube({}), pay_table, rows - {("no", "no", "no")})


def test_cube_within_needs_every_product_row_present_in_the_table():
    columns = (("X-1", ("a", "b")), ("X-2", ("y", "n")))
    table = ContextTable(
        id="CT-1",
        action="CA-1",
        columns=columns,
        rows=(("a", "y"), ("b", "y")),
        coverage="covering",
    )
    rows = frozenset({("a", "y"), ("b", "y"), ("a", "n")})
    assert cube_within(cube({"X-2": ["y"]}), table, rows)
    assert not cube_within(cube({"X-1": ["a"]}), table, rows)


def test_cube_within_does_not_enumerate_a_product_larger_than_the_rows(monkeypatch):
    columns = tuple((f"X-{n}", ("a", "b", "c", "d")) for n in range(1, 13))
    table = build_table("CT-1", "CA-1", columns).table
    rows = frozenset(table.rows)

    def refuse(*args):
        raise AssertionError("enumerated")

    monkeypatch.setattr(judgements.itertools, "product", refuse)
    assert not cube_within(cube({}), table, rows)


def test_cube_within_of_a_table_with_no_columns():
    table = build_table("CT-1", "CA-1", ()).table
    assert cube_within(cube({}), table, frozenset({()}))
    assert not cube_within(cube({}), table, frozenset())


# Dropping subsumed cubes.


def test_drop_subsumed_keeps_the_maximal_cubes_in_sorted_order():
    big = cube({"X-1": ["a", "b"]})
    inside = cube({"X-1": ["a"], "X-2": ["y"]})
    inside_too = cube({"X-1": ["b"]})
    side = cube({"X-2": ["y", "n"], "X-3": ["y"]})
    assert drop_subsumed([inside, side, big, inside_too]) == (big, side)


def test_drop_subsumed_lets_the_empty_cube_absorb_everything():
    assert drop_subsumed([cube({"X-1": ["a"]}), cube({}), cube({"X-2": ["y"]})]) == (
        cube({}),
    )


def test_drop_subsumed_keeps_cubes_that_only_overlap():
    a = cube({"X-1": ["a", "b"], "X-2": ["y"]})
    b = cube({"X-1": ["b", "c"], "X-2": ["y"]})
    c = cube({"X-1": ["a", "b"], "X-2": ["n"]})
    assert drop_subsumed([c, b, a]) == (a, c, b) or set(drop_subsumed([c, b, a])) == {
        a,
        b,
        c,
    }
    assert len(drop_subsumed([c, b, a])) == 3


def test_drop_subsumed_reads_a_missing_variable_as_the_whole_domain():
    listed = cube({"X-1": ["a"]})
    other = cube({"X-2": ["y"]})
    assert set(drop_subsumed([listed, other])) == {listed, other}
    assert drop_subsumed([cube({"X-1": ["a"], "X-2": ["y"]}), other]) == (other,)


def test_drop_subsumed_keeps_one_of_equal_cubes():
    c = cube({"X-1": ["a"]})
    assert drop_subsumed([c, c, cube({"X-1": ["a"]})]) == (c,)


def test_drop_subsumed_of_nothing_is_nothing():
    assert drop_subsumed([]) == ()


def test_drop_subsumed_does_not_depend_on_the_input_order():
    cubes = [
        cube({"X-1": ["a"]}),
        cube({"X-1": ["a", "b"], "X-2": ["y"]}),
        cube({"X-1": ["c"]}),
        cube({"X-2": ["n"]}),
    ]
    forward = drop_subsumed(cubes)
    assert forward == drop_subsumed(cubes[::-1])
    assert forward == tuple(sorted(forward))


# Minimisation.


def test_minimise_of_the_whole_table_is_the_empty_cube(pay_table):
    cells = cells_with(pay_table, hazardous={row_key(r) for r in pay_table.rows})
    assert minimise(pay_table, cells, "provided", "V-1", "") == (cube({}),)


def test_minimise_without_hazardous_cells_is_empty(pay_table):
    cells = cells_with(pay_table, excluded={"yes|yes|yes"}, unassessed={"no|no|no"})
    assert minimise(pay_table, cells, "provided", "V-1", "") == ()
    assert minimise(pay_table, (), "provided", "V-1", "") == ()


def test_minimise_returns_every_maximal_cube_of_an_l_shape(pay_table):
    hazardous = {"yes|yes|yes", "yes|yes|no", "yes|no|yes", "no|yes|yes"}
    cells = cells_with(pay_table, hazardous=hazardous)
    assert minimise(pay_table, cells, "provided", "V-1", "") == (
        cube({"X-1": ["yes"], "X-2": ["yes"]}),
        cube({"X-1": ["yes"], "X-3": ["yes"]}),
        cube({"X-2": ["yes"], "X-3": ["yes"]}),
    )


def test_minimise_reads_one_type_vulnerability_and_partition_only(pay_table):
    cells = (
        *cells_with(pay_table, hazardous={"yes|yes|yes"}, partition="p"),
        *cells_with(pay_table, hazardous={"yes|yes|no"}, partition="q"),
        *cells_with(
            pay_table, hazardous={"yes|no|yes"}, vulnerability="V-2", partition="p"
        ),
        *cells_with(pay_table, hazardous={"yes|no|no"}, type="too_late", partition="p"),
    )
    assert minimise(pay_table, cells, "provided", "V-1", "p") == (
        cube({"X-1": ["yes"], "X-2": ["yes"], "X-3": ["yes"]}),
    )


def test_minimise_needs_every_row_of_the_product_in_the_table():
    columns = (("X-1", ("a", "b")), ("X-2", ("a", "b")))
    table = ContextTable(
        id="CT-1",
        action="CA-1",
        columns=columns,
        rows=(("a", "a"), ("a", "b"), ("b", "a")),
        coverage="covering",
    )
    cells = cells_with(table, hazardous={"a|a", "a|b", "b|a"})
    assert minimise(table, cells, "provided", "V-1", "") == (
        cube({"X-1": ["a"]}),
        cube({"X-2": ["a"]}),
    )


def test_a_large_hazardous_table_minimises_to_one_cube():
    columns = tuple((f"X-{n}", ("a", "b", "c")) for n in range(1, 5))
    table = build_table("CT-1", "CA-1", columns).table
    cells = cells_with(table, hazardous={row_key(r) for r in table.rows})
    assert minimise(table, cells, "provided", "V-1", "") == (cube({}),)


def test_minimising_a_covering_table_never_enumerates_its_product(monkeypatch):
    columns = tuple((f"X-{n}", ("a", "b", "c", "d")) for n in range(1, 13))
    table = build_table("CT-1", "CA-1", columns).table
    assert table.coverage == "covering"
    cells = cells_with(table, hazardous={row_key(r) for r in table.rows[:40]})
    seen = minimise(table, cells, "provided", "V-1", "")
    assert len(seen) >= 1
    for c in seen:
        assert rows_in(c, table) <= set(table.rows[:40])


# Brute-force oracles for the cubes of an exhaustive table.


def boxes_within(table, hazardous):
    """Each cube whose rows are all hazardous, with its rows, found by trying every
    choice of values in every column."""
    choices = [
        [
            frozenset(values)
            for size in range(1, len(domain) + 1)
            for values in itertools.combinations(domain, size)
        ]
        for _, domain in table.columns
    ]
    found = {}
    for sets in itertools.product(*choices):
        rows = frozenset(itertools.product(*sets))
        if rows <= hazardous:
            listed = {
                var: values
                for (var, domain), values in zip(table.columns, sets, strict=True)
                if values != frozenset(domain)
            }
            found[cube(listed)] = rows
    return found


def maximal_boxes(boxes):
    return {
        c
        for c, rows in boxes.items()
        if not any(rows < other for other in boxes.values())
    }


ROW_NUMBERS = st.sets(st.integers(min_value=0, max_value=11))


@given(ROW_NUMBERS)
def test_candidate_cubes_are_every_cube_the_hazardous_rows_hold(chosen):
    table = build_table("CT-1", "CA-1", THREE_BY_TWO_BY_TWO).table
    hazardous = frozenset(table.rows[i] for i in chosen)
    found = candidate_cubes(table, hazardous, merge_bound(table))
    assert len(found) == len(set(found))
    assert set(found) == set(boxes_within(table, hazardous))


@given(ROW_NUMBERS)
def test_minimise_returns_exactly_the_maximal_cubes(chosen):
    table = build_table("CT-1", "CA-1", THREE_BY_TWO_BY_TWO).table
    hazardous = frozenset(table.rows[i] for i in chosen)
    cells = cells_with(table, hazardous={row_key(r) for r in hazardous})
    expected = maximal_boxes(boxes_within(table, hazardous))
    assert minimise(table, cells, "provided", "V-1", "") == tuple(
        sorted(expected, key=judgements.cube_order)
    )


def test_seeded_hazard_sets_of_a_three_by_three_by_three_table_match_the_oracle():
    domain = ("a", "b", "c")
    table = build_table(
        "CT-1", "CA-1", tuple((f"X-{n}", domain) for n in (1, 2, 3))
    ).table
    rng = random.Random(15)
    seen = set()
    for _ in range(40):
        hazardous = frozenset(row for row in table.rows if rng.random() < 0.7)
        boxes = boxes_within(table, hazardous)
        assert set(candidate_cubes(table, hazardous, merge_bound(table))) == set(boxes)
        cells = cells_with(table, hazardous={row_key(r) for r in hazardous})
        found = minimise(table, cells, "provided", "V-1", "")
        assert found == tuple(sorted(maximal_boxes(boxes), key=judgements.cube_order))
        seen.add(len(found))
    assert len(seen) > 3


def test_cube_order_sorts_by_variable_then_by_sorted_values():
    cubes = [
        cube({"X-2": ["a"]}),
        cube({"X-1": ["b", "c"]}),
        cube({"X-1": ["a", "z"]}),
        cube({"X-1": ["a", "b"], "X-2": ["a"]}),
        cube({}),
    ]
    assert sorted(cubes, key=judgements.cube_order) == [
        cube({}),
        cube({"X-1": ["a", "b"], "X-2": ["a"]}),
        cube({"X-1": ["a", "z"]}),
        cube({"X-1": ["b", "c"]}),
        cube({"X-2": ["a"]}),
    ]


def test_sorting_cubes_does_not_compare_their_entries(monkeypatch):
    # Sorting thousands of candidate cubes by comparing entries sorts the values
    # of both entries on every comparison; a key built once per cube does not.
    def refuse(self, other):
        raise AssertionError("compared two cube entries")

    monkeypatch.setattr(CubeEntry, "__lt__", refuse)
    table = build_table("CT-1", "CA-1", THREE_BY_TWO_BY_TWO).table
    found = candidate_cubes(table, frozenset(table.rows), merge_bound(table))
    assert len(found) == 63
    wide = cube({"X-1": ["a", "b"]})
    narrow = cube({"X-2": ["y"]})
    assert drop_subsumed(
        [cube({"X-1": ["a"]}), cube({"X-1": ["b"]}), narrow, wide]
    ) == (wide, narrow)
    drafts = [draft(("V-1",), {"X-1": ["a"]}), draft(("V-1",), {"X-1": ["b"]})]
    assert [d.context for d in merge_drafts(drafts)] == [d.context for d in drafts]


# Drafts.


def test_a_draft_copies_the_partition_and_lists_the_judgements_that_meet_its_cube(
    pay_table,
):
    stopped = DurationSpec(
        relation="continued_after",
        reference=None,
        bound="1 day",
        bound_status="specified",
    )
    js = (
        region(
            "hazardous",
            {"X-1": ["no"]},
            ("V-1",),
            type="applied_too_long",
            duration=stopped,
            assumptions=("online",),
            rid="RJ-2",
        ),
        region(
            "excluded",
            {"X-1": ["yes"]},
            ("V-1",),
            type="applied_too_long",
            duration=stopped,
            assumptions=("online",),
            rid="RJ-3",
        ),
        region(
            "excluded",
            {"X-2": ["no"]},
            ("V-9",),
            type="applied_too_long",
            duration=stopped,
            assumptions=("online",),
            rid="RJ-1",
        ),
        region(
            "hazardous",
            {"X-1": ["no"]},
            ("V-1",),
            type="applied_too_long",
            duration=stopped,
            assumptions=("offline",),
            rid="RJ-4",
        ),
        region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-5"),
    )
    cells = expand_cells(pay_table, js[:3], ("V-1",))
    (draft,) = [
        d
        for d in derive_uca_drafts(pay_table, cells, js)
        if d.type == "applied_too_long"
    ]
    assert draft == UCA(
        id="n1",
        action="CA-1",
        type="applied_too_long",
        context=cube({"X-1": ["no"]}),
        parameter=None,
        timing=None,
        duration=stopped,
        vulnerabilities=("V-1",),
        from_judgements=("RJ-1", "RJ-2"),
        qualified_by=(),
        statement="",
    )


def test_an_unresolved_region_keeps_its_rows_out_of_a_draft(pay_table):
    js = (
        region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-2"),
        region("unresolved", {"X-2": ["yes"]}, ("V-9",), rid="RJ-1"),
    )
    (draft,) = derive_uca_drafts(pay_table, expand_cells(pay_table, js, ("V-1",)), js)
    assert draft.context == cube({"X-1": ["no"], "X-2": ["no"]})
    assert draft.from_judgements == ("RJ-2",)


def test_a_draft_carries_the_parameter_of_its_partition(pay_table):
    js = (region("hazardous", {"X-1": ["no"]}, ("V-1",), parameter="excessive"),)
    (draft,) = derive_uca_drafts(pay_table, expand_cells(pay_table, js, ("V-1",)), js)
    assert (draft.type, draft.parameter) == ("provided", "excessive")


def test_a_draft_takes_its_action_and_qualification_from_the_table(
    pay_table_omitting_x4,
):
    table = pay_table_omitting_x4.model_copy(update={"action": "CA-7"})
    js = (region("hazardous", {"X-1": ["no"]}, ("V-1",)),)
    (draft,) = derive_uca_drafts(table, expand_cells(table, js, ("V-1",)), js)
    assert (draft.action, draft.qualified_by) == ("CA-7", ("X-4",))


def test_one_cube_hazardous_for_two_vulnerabilities_is_one_draft(pay_table):
    js = (
        region("hazardous", {"X-1": ["no"]}, ("V-1",), rid="RJ-1"),
        region("hazardous", {"X-1": ["no"]}, ("V-4",), rid="RJ-2"),
    )
    cells = expand_cells(pay_table, js, ("V-4", "V-1"))
    (draft,) = derive_uca_drafts(pay_table, cells, js)
    assert draft.context == cube({"X-1": ["no"]})
    assert draft.vulnerabilities == ("V-1", "V-4")
    assert draft.from_judgements == ("RJ-1", "RJ-2")


def test_one_cube_in_two_partitions_stays_two_drafts(pay_table):
    js = (
        region(
            "hazardous",
            {"X-1": ["no"]},
            ("V-1",),
            type="too_late",
            timing=late("1 day"),
        ),
        region(
            "hazardous",
            {"X-1": ["no"]},
            ("V-1",),
            type="too_late",
            timing=late("1 hour"),
        ),
    )
    drafts = derive_uca_drafts(pay_table, expand_cells(pay_table, js, ("V-1",)), js)
    assert [d.context for d in drafts] == [cube({"X-1": ["no"]})] * 2
    assert {d.timing.bound for d in drafts} == {"1 day", "1 hour"}


def test_partitions_that_differ_only_in_assumptions_make_one_draft(pay_table):
    js = (
        region("hazardous", {"X-1": ["no"]}, ("V-1",), assumptions=("a",), rid="RJ-1"),
        region("hazardous", {"X-1": ["no"]}, ("V-4",), assumptions=("b",), rid="RJ-2"),
    )
    cells = expand_cells(pay_table, js, ("V-1", "V-4"))
    (draft,) = derive_uca_drafts(pay_table, cells, js)
    assert draft.vulnerabilities == ("V-1", "V-4")
    assert draft.from_judgements == ("RJ-1", "RJ-2")


def test_drafts_merge_adjacent_hazardous_rows_of_one_vulnerability(pay_table):
    js = (
        region("hazardous", {"X-1": ["no"], "X-2": ["yes"]}, ("V-1",)),
        region("hazardous", {"X-1": ["no"], "X-2": ["no"]}, ("V-1",)),
    )
    drafts = derive_uca_drafts(pay_table, expand_cells(pay_table, js, ("V-1",)), js)
    assert [d.context for d in drafts] == [cube({"X-1": ["no"]})]


def test_drafts_have_handles_in_a_fixed_order(pay_table, pay_judgements):
    cells = expand_cells(pay_table, pay_judgements, ("V-1", "V-4", "V-5"))
    drafts = derive_uca_drafts(pay_table, cells, pay_judgements)
    assert [d.id for d in drafts] == ["n1", "n2", "n3"]
    assert [(d.context, d.vulnerabilities) for d in drafts] == [
        (cube({"X-1": ["no"]}), ("V-1",)),
        (cube({"X-2": ["no"]}), ("V-4",)),
        (cube({"X-3": ["no"]}), ("V-5",)),
    ]
    assert drafts == derive_uca_drafts(pay_table, cells[::-1], pay_judgements[::-1])


def test_drafts_come_from_hazardous_cells_only(pay_table):
    js = (
        region("excluded", {"X-1": ["no"]}, ("V-1",)),
        region("unresolved", {"X-1": ["yes"]}, ("V-1",)),
    )
    assert derive_uca_drafts(pay_table, expand_cells(pay_table, js, ("V-1",)), js) == ()
    assert derive_uca_drafts(pay_table, (), ()) == ()


def test_a_hazardous_cell_with_no_matching_partition_is_reported(pay_table):
    cells = cells_with(pay_table, hazardous={"yes|yes|yes"}, partition="lost")
    js = (region("hazardous", {}, ("V-1",)),)
    with pytest.raises(ValueError) as caught:
        derive_uca_drafts(pay_table, cells, js)
    assert str(caught.value) == "no judgement has the partition 'lost'"


# Merging drafts.


def draft(vulns, ctx=None, *, uid="n1", froms=(), **fields):
    base = {
        "action": "CA-1",
        "type": "provided",
        "context": cube(ctx or {"X-1": ["a"]}),
        "parameter": None,
        "timing": None,
        "duration": None,
        "qualified_by": (),
    }
    return UCA(
        id=uid,
        vulnerabilities=tuple(vulns),
        from_judgements=tuple(froms),
        **(base | fields),
    )


def test_merge_drafts_joins_drafts_that_differ_only_in_vulnerabilities():
    one = draft(("V-4",), uid="n7", froms=("RJ-2",))
    two = draft(("V-1", "V-4"), uid="n2", froms=("RJ-3", "RJ-1"))
    assert merge_drafts([one, two]) == (
        draft(("V-1", "V-4"), uid="n7", froms=("RJ-1", "RJ-2", "RJ-3")),
    )


def test_merge_drafts_keeps_apart_drafts_that_differ_in_anything_else():
    base = draft(("V-1",))
    others = [
        draft(("V-1",), {"X-1": ["b"]}),
        draft(("V-1",), type="not_provided"),
        draft(("V-1",), action="CA-2"),
        draft(("V-1",), parameter="excessive"),
        draft(("V-1",), timing=late("1 day")),
        draft(
            ("V-1",),
            duration=DurationSpec(
                relation="stopped_before",
                reference=None,
                bound=None,
                bound_status="unresolved",
            ),
        ),
        draft(("V-1",), qualified_by=("X-4",)),
    ]
    assert len(merge_drafts([base, *others])) == 8


def test_merge_drafts_orders_the_groups_the_same_whatever_the_input_order():
    a = draft(("V-1",), {"X-1": ["a"]})
    b = draft(("V-1",), {"X-1": ["b"]})
    c = draft(("V-1",), {"X-1": ["a"]}, type="not_provided")
    forward = merge_drafts([a, b, c])
    assert forward == merge_drafts([c, b, a])
    assert [(d.type, d.context) for d in forward] == [
        ("not_provided", a.context),
        ("provided", a.context),
        ("provided", b.context),
    ]


def test_merge_drafts_order_by_action_before_type():
    later = draft(("V-1",), action="CA-2", type="not_provided")
    earlier = draft(("V-1",), action="CA-1", type="provided")
    assert [(d.action, d.type) for d in merge_drafts([later, earlier])] == [
        ("CA-1", "provided"),
        ("CA-2", "not_provided"),
    ]


def test_merge_drafts_order_drafts_that_differ_only_in_their_shape():
    one = draft(("V-1",), parameter="excessive")
    two = draft(("V-1",), parameter="insufficient")
    three = draft(("V-1",), timing=late("1 day"))
    forward = merge_drafts([one, two, three])
    assert len(forward) == 3
    assert forward == merge_drafts([three, two, one])


def test_merge_drafts_of_nothing_is_nothing():
    assert merge_drafts([]) == ()


def test_merge_drafts_leaves_a_lone_draft_alone():
    one = draft(("V-2", "V-1"), froms=("RJ-2", "RJ-1"))
    (kept,) = merge_drafts([one])
    assert (kept.id, kept.vulnerabilities, kept.from_judgements) == (
        "n1",
        ("V-1", "V-2"),
        ("RJ-1", "RJ-2"),
    )


# Deterministic output.

SEEDED = """
import sys
sys.path[:0] = ["tests", "tests/logic"]
from logic_helpers import late, needs, region
from asago_stpa.logic.context_table import build_table
from asago_stpa.logic.judgements import (
    control_conflicts, derive_uca_drafts, expand_cells)

columns = tuple((f"X-{i}", ("a", "b", "c", "d")) for i in range(1, 4))
table = build_table("CT-1", "CA-1", columns).table
js = tuple(
    region("hazardous", {"X-1": [v], "X-2": [w]}, (f"V-{n}", "V-1"), type=t)
    for n, (v, w) in enumerate([("a", "a"), ("a", "b"), ("b", "a"), ("c", "d")])
    for t in ("provided", "not_provided")
) + (region("excluded", {"X-3": ["d"]}, ("V-1",)),)
cells = expand_cells(table, js, ("V-1", "V-2", "V-0"))
conflicts = control_conflicts(table, cells, (needs({"X-1": ["a"]}),))
drafts = derive_uca_drafts(table, cells, js)
for item in (*cells, *conflicts, *drafts):
    print(item.model_dump_json())
"""


def run_under_hash_seed(seed):
    env = {**os.environ, "PYTHONHASHSEED": seed}
    env["PYTHONPATH"] = os.pathsep.join(sys.path)
    done = subprocess.run(
        [sys.executable, "-c", SEEDED],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def test_judgement_output_does_not_depend_on_the_hash_seed():
    first = run_under_hash_seed("1")
    assert first.count("\n") > 20
    assert first == run_under_hash_seed("2")
