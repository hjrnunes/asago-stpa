"""A view shows no table that only later steps make.

The probe reads every judgement action's view on the final snapshot of each
recorded case, then again on the snapshot as the action found it: without the
tables of the record kinds that only later actions create. A table field that is
empty there and full here would read "none" to the model for a table that the
method has not made yet. The input tables (`Span`, `ToolElement`) are given at
the start, so they are never later.
"""

from functools import cache

from depgraph import view_growth as vg

from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.model.snapshot import TABLES, Snapshot
from asago_stpa.views import project

INPUT_KINDS = frozenset({"Span", "ToolElement"})
ORDER = [spec.name for spec in ACTION_SPECS]

# (action, field) of a section that a procedure reads although only a later step
# makes its table: there is none, so a name here is a conflict to settle.
READ_BEFORE_MADE: frozenset[tuple[str, str]] = frozenset()


def later_tables(action: str) -> tuple[str, ...]:
    """The tables whose record kinds only actions after `action` create."""
    here = ORDER.index(action)
    made: dict[str, list[int]] = {}
    for index, spec in enumerate(ACTION_SPECS):
        for kind in spec.creates:
            made.setdefault(kind, []).append(index)
    return tuple(
        name
        for name, record in TABLES
        if record.__name__ not in INPUT_KINDS
        and made.get(record.__name__)
        and min(made[record.__name__]) > here
    )


@cache
def probes() -> tuple[tuple[str, str, str, object], ...]:
    """(action, case, family, key) for each judgement action: its first child on
    the recorded cases, else the first child of an action of its family."""
    first = {}
    for sample in vg.samples():
        first.setdefault(sample.action, sample)
    found = []
    for spec in ACTION_SPECS:
        if spec.kind != "judgement":
            continue
        sample = first.get(spec.name) or next(
            s for s in first.values() if s.family == spec.family
        )
        key = sample.key.model_copy(update={"action": spec.name})
        found.append((spec.name, sample.case, spec.family, key))
    return tuple(found)


def no_sooner_than_made() -> list[tuple[str, str]]:
    """The (action, field) pairs where a table field is empty when the action
    runs and holds records at the end."""
    snaps: dict[str, Snapshot] = dict(vg.snapshots())
    found = []
    for action, case, family, key in probes():
        full = snaps[case]
        early = full.model_copy(update={name: () for name in later_tables(action)})
        for extensions in (frozenset(), vg.all_extensions(family)):
            a = vg.view_of(full, family, key, extensions)
            b = vg.view_of(early, family, key, extensions)
            for field in type(a).model_fields:
                then, now = getattr(b, field), getattr(a, field)
                if isinstance(then, tuple) and not then and now:
                    found.append((action, field))
    return sorted(set(found))


def test_every_judgement_action_has_a_probe() -> None:
    names = {name for name, *_ in probes()}
    assert names == {s.name for s in ACTION_SPECS if s.kind == "judgement"}
    assert len(names) == 45


def test_no_view_shows_a_table_that_only_later_steps_make() -> None:
    found = set(no_sooner_than_made()) - READ_BEFORE_MADE
    assert sorted(found) == []


def test_the_probe_finds_the_sections_that_the_view_leaves_out(monkeypatch) -> None:
    left_out = {(a, f) for a, _, fields in project.NOT_YET_MADE for f in fields}
    monkeypatch.setattr(project, "NOT_YET_MADE", ())
    assert set(no_sooner_than_made()) == left_out
