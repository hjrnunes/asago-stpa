"""Which tables can name a superseded record: the prefixes their references allow."""

from logic_helpers import snap_with, variable

from asago_stpa.logic import current
from asago_stpa.logic.current import (
    _can_name,
    _named_prefixes,
    _standing_that_can_name,
)
from asago_stpa.model.base import reference_fields
from asago_stpa.model.snapshot import TABLES

ANY = "*"


def test_a_table_names_the_prefixes_of_its_element_references():
    expected = {
        name: frozenset(
            prefix
            for field in reference_fields(model)
            if field.namespace == "element"
            for prefix in (field.prefixes or (ANY,))
        )
        for name, model in TABLES
    }
    assert {name: _named_prefixes(model) for name, model in TABLES} == expected
    assert any(ANY in named for named in expected.values())
    assert any(named and ANY not in named for named in expected.values())
    assert any(not named for named in expected.values())


def test_a_table_is_named_by_the_prefixes_it_shares_with_the_held_ids(monkeypatch):
    monkeypatch.setattr(current, "_NAMEABLE", {"t": frozenset({"CL", "V"})})
    assert _can_name("t", frozenset({"CL"}))
    assert _can_name("t", frozenset({"ZZ", "V"}))
    assert not _can_name("t", frozenset({"ZZ"}))
    assert not _can_name("t", frozenset({"ZZ", "YY"}))
    assert _can_name("t", frozenset({ANY}))


def test_a_table_that_names_any_prefix_can_name_every_id(monkeypatch):
    monkeypatch.setattr(current, "_NAMEABLE", {"t": frozenset({ANY})})
    assert _can_name("t", frozenset({"ZZ"}))


def test_only_the_tables_that_can_name_a_held_id_stand_in_the_walk(
    monkeypatch, payments_input
):
    first, second = variable("X-1", "system"), variable("X-2", "system")
    snap = snap_with(payments_input, first, second)
    held = {"X-1": first}
    none = {name: frozenset({"ZZ"}) for name, _ in TABLES}
    monkeypatch.setattr(current, "_NAMEABLE", none)
    assert list(_standing_that_can_name(snap, held)) == []
    some = {**none, "variables": frozenset({"X"})}
    monkeypatch.setattr(current, "_NAMEABLE", some)
    assert [r.id for r in _standing_that_can_name(snap, held)] == ["X-2"]
