"""A view must not grow with a whole table unless the allowlist says why.

`tests/depgraph/view_growth.py` probes every view on the recorded cases. These
tests fail on a field that lists a whole table, and on an allowlist entry that
no field needs. The synthetic tests show that the probe tells a field scoped to
the subject from one that is not, and that its threshold works on both sides.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from depgraph import view_growth as vg
from depgraph.view_growth import (
    DANGLING,
    FACTOR,
    Ceiling,
    Entry,
    FieldSize,
    Growth,
    RequestSize,
    Row,
    Worst,
)

from asago_stpa.core import WorkItem
from asago_stpa.method.families import FAMILIES
from asago_stpa.model.base import Frozen
from asago_stpa.model.snapshot import Snapshot


def _base() -> Snapshot:
    return dict(vg.snapshots())["payments-tools"]


# The real registry.


def test_every_family_has_a_sample() -> None:
    assert {s.family for s in vg.samples()} == {f.name for f in FAMILIES}


def test_every_judgement_action_with_children_has_a_sample() -> None:
    asked = {
        c.action for name, snap in vg.snapshots() for c in vg.candidates(name, snap)
    }
    assert {s.action for s in vg.samples()} == asked


def test_no_view_raises_on_an_inflated_snapshot() -> None:
    assert vg.audit().failures == ()


def test_no_unlisted_unfiltered_growth() -> None:
    found = vg.unlisted(vg.audit().rows, vg.load_allowlist())
    assert [(r.label, r.field, r.table, round(r.ratio, 2)) for r in found] == []


def test_no_stale_allowlist_entry() -> None:
    found = vg.stale(vg.audit().rows, vg.load_allowlist())
    assert [(e.family, e.field, e.table) for e in found] == []


def test_allowlist_entries_are_well_formed() -> None:
    assert vg.entry_problems(vg.load_allowlist()) == ()


def test_the_probe_tells_a_whole_table_from_a_scoped_list() -> None:
    rows = {(r.label, r.field, r.table): r for r in vg.audit().rows}
    whole = rows[("assign_responsibilities", "entities", "entities")]
    scoped = rows[("profile_controllers", "beliefs", "beliefs")]
    assert whole.unfiltered and not scoped.unfiltered


def test_baseline_requests_stay_within_their_ceilings() -> None:
    problems = vg.request_problems(vg.worst_requests(), vg.load_ceilings())
    assert problems == ()


def test_worst_request_with_inflated_tables(capsys: pytest.CaptureFixture[str]) -> None:
    """Report only: the worst request of each family with the inflated tables
    tripled together, for `pytest -s`."""
    tables = vg.inflated_tables(vg.load_allowlist())
    with capsys.disabled():
        print(f"\ninflated tables x{FACTOR}: {', '.join(tables)}")
        for w in vg.worst_requests():
            after = vg.tripled(w, tables).size
            now = "failed" if after is None else after.user
            print(f"{w.size.family}: {w.size.user} -> {now}")


# The probe on synthetic views.


class _Lists(Frozen):
    everything: tuple[str, ...]
    scoped: tuple[str, ...]
    counts: tuple[int, ...]


def _lists(subject: str) -> Callable[[Snapshot], _Lists]:
    def render(snap: Snapshot) -> _Lists:
        held = snap.allocations
        return _Lists(
            everything=tuple(a.id for a in held),
            scoped=tuple(a.id for a in held if a.holder == subject),
            counts=tuple(1 for _ in held),
        )

    return render


def _probe_lists(table: str = "allocations") -> dict[str, Row]:
    snap = _base()
    render = _lists(snap.allocations[0].holder)
    return {r.field: r for r in vg.probe(snap, (("v", render),), (table,)).rows}


def test_a_list_of_the_whole_table_is_unfiltered() -> None:
    assert _probe_lists()["everything"].unfiltered


def test_a_list_scoped_to_the_subject_is_filtered() -> None:
    found = _probe_lists()["scoped"]
    assert not found.unfiltered and found.ratio > 2


def test_a_count_of_the_whole_table_is_unfiltered_without_a_clone_id() -> None:
    found = _probe_lists()["counts"]
    assert found.unfiltered and found.growth.clones == 0


def test_the_ratio_follows_the_clone_count() -> None:
    assert 2.9 < _probe_lists()["counts"].ratio < 3.0


def test_a_table_the_view_ignores_gives_no_row() -> None:
    assert _probe_lists("stakeholders") == {}


class _Entry(Frozen):
    note: str
    ids: tuple[str, ...]


class _Nested(Frozen):
    entry: _Entry


def test_a_list_below_a_diluted_field_gets_its_own_row() -> None:
    snap = _base()

    def render(held: Snapshot) -> _Nested:
        ids = tuple(a.id for a in held.allocations)
        return _Nested(entry=_Entry(note="n" * 3000, ids=ids))

    found = {
        r.field: r for r in vg.probe(snap, (("v", render),), ("allocations",)).rows
    }
    assert set(found) == {"entry", "entry.ids"}
    assert found["entry.ids"].ratio > 1.25 > found["entry"].ratio


def test_a_view_that_raises_is_reported() -> None:
    snap = _base()
    held = len(snap.allocations)

    def render(grown: Snapshot) -> _Lists:
        if len(grown.allocations) > held:
            raise ValueError("too many")
        return _lists("")(grown)

    found = vg.probe(snap, (("v", render),), ("allocations", "stakeholders"))
    assert [(f.label, f.table, f.variant, f.error) for f in found.failures] == [
        ("v", "allocations", "clones", "ValueError: too many")
    ]


# Measuring and inflating.


class _Leaf(Frozen):
    tags: tuple[str, ...]


class _Wide(Frozen):
    leaves: tuple[_Leaf, ...]
    head: _Leaf
    name: str


def test_measure_names_nested_lists_and_adds_them_up() -> None:
    view = _Wide(
        leaves=(_Leaf(tags=("a", "b")), _Leaf(tags=("c",))),
        head=_Leaf(tags=("d",)),
        name="x",
    )
    found = vg.sizes(view)
    assert list(found) == ["leaves", "leaves[].tags", "head", "head.tags", "name"]
    assert found["leaves[].tags"].items == 3
    assert found["leaves[].tags"].chars == len('["a","b"]') + len('["c"]')
    assert found["leaves"].items == 2 and found["name"].items is None


def test_measure_counts_the_clone_ids_a_field_shows() -> None:
    view = _Wide(leaves=(_Leaf(tags=("a~x1",)),), head=_Leaf(tags=()), name="x~x2")
    found = vg.sizes(view)
    assert (found["leaves"].clones, found["head"].clones, found["name"].clones) == (
        1,
        0,
        1,
    )


def test_inflate_multiplies_a_table_and_numbers_the_clones() -> None:
    snap = _base()
    held = snap.allocations
    grown = vg.inflate(snap, "allocations").allocations
    assert len(grown) == FACTOR * len(held) and grown[: len(held)] == held
    assert {a.id for a in grown[len(held) :]} == {
        f"{a.id}~x{n}" for n in range(1, FACTOR) for a in held
    }
    assert grown[len(held)].holder == held[0].holder


def test_inflate_leaves_other_tables_alone() -> None:
    snap = _base()
    assert vg.inflate(snap, "allocations").entities == snap.entities


def test_inflate_clones_the_risk_cards_of_the_input() -> None:
    snap = _base()
    risks = vg.inflate(snap, "input_risks").input.risks
    assert len(risks) == FACTOR * len(snap.input.risks)
    assert risks[len(snap.input.risks)].risk_id.endswith("~x1")


def _strings(value: object) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        return set().union(*(_strings(v) for v in value.values()))
    if isinstance(value, (list, tuple, set, frozenset)):
        return set().union(*(_strings(v) for v in value))
    return set()


def test_a_dangling_clone_names_no_record() -> None:
    snap = _base()
    held = snap.allocations
    clone = vg.inflate(snap, "allocations", dangling=True).allocations[len(held)]
    ids = vg._ids(snap)
    assert clone.id == f"{held[0].id}~x1"
    assert (clone.holder, clone.responsibility) == (DANGLING, DANGLING)
    assert _strings(clone.model_dump()) & ids == set()


def test_a_dangling_clone_leaves_the_originals_alone() -> None:
    snap = _base()
    held = snap.allocations
    assert (
        vg.inflate(snap, "allocations", dangling=True).allocations[: len(held)] == held
    )


# The threshold.


def _field(chars: int) -> dict[str, FieldSize]:
    return {"f": FieldSize(path="f", chars=chars, items=None)}


@pytest.mark.parametrize(("chars", "scales"), [(124, False), (125, False), (126, True)])
def test_a_field_scales_above_a_quarter_longer(chars: int, scales: bool) -> None:
    found = vg.growths(_field(100), _field(chars))["f"]
    assert vg.grew(found) is scales


def test_the_threshold_function_is_strict() -> None:
    assert not vg.exceeds(1.25) and vg.exceeds(1.2501) and not vg.exceeds(1.0)


def test_a_clone_in_a_field_scales_without_a_longer_field() -> None:
    assert vg.grew(Growth(ratio=1.0, clones=1))
    assert not vg.grew(Growth(ratio=1.0, clones=0))


def test_growths_count_a_field_the_baseline_lacks_from_one_character() -> None:
    found = vg.growths({}, _field(7))["f"]
    assert found.ratio == 7


# The allowlist and the rows.


def _row(
    field: str = "items", unfiltered: bool = True, label: str = "fam-alpha"
) -> Row:
    kept = Growth(ratio=3.0, clones=2) if unfiltered else Growth(ratio=1.0, clones=0)
    return Row(
        label=label,
        field=field,
        table="tbl",
        growth=Growth(ratio=3.0, clones=2),
        dangling=kept,
    )


def _entry(
    field: str = "items",
    reason: str = "Bounded by the input.",
    status: str = "benign",
    fix: str = "",
) -> Entry:
    return Entry(
        family="fam-alpha",
        field=field,
        table="tbl",
        reason=reason,
        status=status,
        fix=fix,
    )


def test_an_unlisted_unfiltered_row_is_reported() -> None:
    assert vg.unlisted([_row()], []) == (_row(),)


def test_a_listed_or_filtered_row_is_not_reported() -> None:
    rows = [_row(), _row("other", unfiltered=False)]
    assert vg.unlisted(rows, [_entry()]) == ()


def test_an_entry_that_matches_no_unfiltered_row_is_stale() -> None:
    entries = [_entry("items"), _entry("other"), _entry("gone")]
    rows = [_row("items"), _row("other", unfiltered=False)]
    assert vg.stale(rows, entries) == (entries[1], entries[2])


def test_a_dangling_failure_leaves_the_row_filtered() -> None:
    row = _row().model_copy(update={"dangling": None})
    assert not row.unfiltered


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        (_entry(reason="  "), "blank reason"),
        (_entry(status="maybe"), "neither benign nor hazard"),
        (_entry(status="hazard"), "a hazard names a fix"),
    ],
)
def test_a_malformed_entry_is_reported(entry: Entry, problem: str) -> None:
    (found,) = vg.entry_problems([entry])
    assert problem in found


def test_a_repeated_entry_is_reported() -> None:
    assert vg.entry_problems([_entry(), _entry()]) == (
        "fam-alpha/items/tbl: listed twice",
    )


def test_a_complete_entry_has_no_problem() -> None:
    hazard = _entry(status="hazard", fix="List it once per request.")
    assert vg.entry_problems([_entry(), hazard.model_copy(update={"field": "b"})]) == ()


def test_the_allowlist_file_has_both_statuses() -> None:
    assert {e.status for e in vg.load_allowlist()} == {"benign", "hazard"}


def test_the_inflated_tables_include_the_hazard_entries() -> None:
    hazard = Entry(
        family="fam-alpha",
        field="a",
        table="ucas",
        reason="r",
        status="hazard",
        fix="x",
    )
    benign = hazard.model_copy(update={"table": "seeds", "status": "benign"})
    named = vg.inflated_tables([hazard, benign])
    assert "ucas" in named and "claims" in named and "seeds" not in named


def test_merge_keeps_the_largest_growth_of_a_field() -> None:
    small = _row().model_copy(update={"growth": Growth(ratio=1.5, clones=1)})
    (merged,) = vg.merge([small, _row()])
    assert merged.growth == Growth(ratio=3.0, clones=2)


def test_merge_keeps_a_dangling_growth_when_one_row_has_none() -> None:
    lost = _row().model_copy(update={"dangling": None})
    (merged,) = vg.merge([lost, _row()])
    assert merged.unfiltered


def test_collapse_drops_a_list_that_its_field_explains() -> None:
    assert vg.collapse([_row("a"), _row("a[].links"), _row("a.b")]) == (_row("a"),)


def test_collapse_keeps_an_unfiltered_list_below_a_filtered_field() -> None:
    rows = [_row("a", unfiltered=False), _row("a.links")]
    assert vg.collapse(rows) == tuple(rows)


def test_collapse_keeps_lists_of_another_label_or_field() -> None:
    rows = [_row("a"), _row("a.links", label="fam-beta"), _row("ab")]
    assert vg.collapse(rows) == tuple(rows)


# The request ceilings.


def _worst(user: int, family: str = "fam-alpha") -> Worst:
    item = WorkItem(kind="judgement", action=None, family=family, children=())
    size = RequestSize(family=family, case="case-a", children=1, user=user, system=10)
    return Worst(item=item, size=size)


def _ceiling(chars: int, reason: str = "Known.", family: str = "fam-alpha") -> Ceiling:
    return Ceiling(family=family, chars=chars, reason=reason)


def test_a_request_under_the_target_needs_no_ceiling() -> None:
    assert vg.request_problems([_worst(vg.TARGET_CHARS)], []) == ()


def test_a_request_over_the_target_needs_a_ceiling() -> None:
    (found,) = vg.request_problems([_worst(vg.TARGET_CHARS + 1)], [])
    assert "no ceiling" in found


def test_a_request_within_its_ceiling_passes() -> None:
    worst = [_worst(vg.TARGET_CHARS + 1)]
    assert vg.request_problems(worst, [_ceiling(vg.TARGET_CHARS + 1)]) == ()


def test_a_request_over_its_ceiling_fails() -> None:
    over, ceiling = vg.TARGET_CHARS + 101, vg.TARGET_CHARS + 100
    (found,) = vg.request_problems([_worst(over)], [_ceiling(ceiling)])
    assert f"exceed the ceiling {ceiling}" in found


def test_a_ceiling_the_request_no_longer_needs_is_stale() -> None:
    (found,) = vg.request_problems(
        [_worst(vg.TARGET_CHARS)], [_ceiling(vg.TARGET_CHARS)]
    )
    assert "stale" in found


def test_a_ceiling_without_a_reason_fails() -> None:
    found = vg.request_problems([_worst(vg.TARGET_CHARS + 1)], [_ceiling(10**6, "")])
    assert found == ("fam-alpha: blank reason",)


def test_a_ceiling_for_a_family_without_children_fails() -> None:
    found = vg.request_problems([], [_ceiling(10**6, family="fam-beta")])
    assert found == ("fam-beta: names no family with children",)


def test_the_allowlist_file_lists_only_known_families() -> None:
    known = {f.name for f in FAMILIES}
    assert {e.family for e in vg.load_allowlist()} <= known
    assert {c.family for c in vg.load_ceilings()} <= known


def test_the_allowlist_path_is_beside_the_test() -> None:
    assert vg.ALLOWLIST == Path(__file__).parent / "view_growth_allowlist.toml"
