"""Drafts keep the declared parameters their judgements name apart."""

from logic_helpers import region

from asago_stpa.logic.judgements import (
    derive_uca_drafts,
    draft_key,
    expand_cells,
    names_of,
)


def wrong(cube_map, rid):
    return region(
        "hazardous",
        cube_map,
        ("V-1",),
        parameter="wrong_direction",
        rid=rid,
    )


NAMED = {"RJ-A": "commitments", "RJ-B": "credential_requests"}


def test_names_of_lists_the_distinct_names_sorted_and_skips_unnamed_ids():
    named = {"RJ-1": "b_name", "RJ-2": "a_name", "RJ-3": "b_name"}
    assert names_of(named, ("RJ-1", "RJ-2", "RJ-3", "RJ-9")) == ("a_name", "b_name")
    assert names_of(None, ("RJ-1",)) == ()


def test_two_names_on_one_row_stay_two_drafts(pay_table):
    js = (wrong({"X-1": ["no"]}, "RJ-A"), wrong({"X-1": ["no"]}, "RJ-B"))
    cells = expand_cells(pay_table, js, ("V-1",))
    assert len(derive_uca_drafts(pay_table, cells, js)) == 1
    drafts = derive_uca_drafts(pay_table, cells, js, NAMED)
    assert [d.from_judgements for d in drafts] == [("RJ-A",), ("RJ-B",)]
    assert drafts[0].context == drafts[1].context


def test_the_same_name_still_merges_adjacent_regions(pay_table):
    js = (
        wrong({"X-1": ["no"], "X-2": ["yes"]}, "RJ-A"),
        wrong({"X-1": ["no"], "X-2": ["no"]}, "RJ-B"),
    )
    cells = expand_cells(pay_table, js, ("V-1",))
    same = {"RJ-A": "commitments", "RJ-B": "commitments"}
    (draft,) = derive_uca_drafts(pay_table, cells, js, same)
    assert draft.from_judgements == ("RJ-A", "RJ-B")


def test_an_unnamed_region_beside_a_named_one_is_its_own_draft(pay_table):
    js = (wrong({"X-1": ["no"]}, "RJ-A"), wrong({"X-1": ["no"]}, "RJ-B"))
    cells = expand_cells(pay_table, js, ("V-1",))
    drafts = derive_uca_drafts(pay_table, cells, js, {"RJ-A": "commitments"})
    assert sorted(d.from_judgements for d in drafts) == [("RJ-A",), ("RJ-B",)]


def test_the_draft_key_tells_the_names_apart_only_when_given(pay_table):
    js = (wrong({"X-1": ["no"]}, "RJ-A"), wrong({"X-1": ["no"]}, "RJ-B"))
    one, two = derive_uca_drafts(
        pay_table, expand_cells(pay_table, js, ("V-1",)), js, NAMED
    )
    assert draft_key(one) == draft_key(two)
    assert draft_key(one, NAMED) != draft_key(two, NAMED)
