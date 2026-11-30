"""The numbering of new ids and the reference walk against what they replace.

`_canonical_ids` counts up from the highest id of each prefix, read once. The old
form asked `next_ids` for each record, which reads every id again. `references`
remembers its answer per frozen model object. Each is compared with the plain
form on generated input.
"""

import re

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

from asago_stpa.aliasing import is_handle
from asago_stpa.core import _canonical_ids, _held
from asago_stpa.ids import highest_number, next_ids, prefix_of
from asago_stpa.model import base
from asago_stpa.model.base import _walk_model, references
from asago_stpa.model.purpose import Loss
from asago_stpa.model.snapshot import all_records, with_added

NO_HEALTH_CHECK = settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)

IDS = st.one_of(
    st.builds(
        lambda p, n: f"{p}-{n}",
        st.sampled_from(("L", "RD", "V", "X")),
        st.integers(0, 40),
    ),
    st.builds(lambda n: f"SC-{n}a", st.integers(0, 9)),
    st.text(alphabet="LRDV-0123456789a", max_size=8),
)


def _highest_by_regex(existing: list[str], prefix: str) -> int:
    numbers = [
        int(m.group(1))
        for item in existing
        if (m := re.fullmatch(re.escape(prefix) + r"-([0-9]+)", item))
    ]
    return max(numbers, default=0)


@given(
    existing=st.lists(IDS, max_size=30), prefix=st.sampled_from(("L", "RD", "V", "SC"))
)
def test_the_highest_number_is_the_one_a_plain_scan_finds(existing, prefix):
    assert highest_number(existing, prefix) == _highest_by_regex(existing, prefix)


@given(
    existing=st.lists(IDS, max_size=30),
    prefix=st.sampled_from(("L", "RD", "V")),
    n=st.integers(1, 5),
)
def test_next_ids_count_up_from_the_highest_number(existing, prefix, n):
    top = _highest_by_regex(existing, prefix)
    assert next_ids(existing, prefix, n) == tuple(
        f"{prefix}-{top + i}" for i in range(1, n + 1)
    )


def _canonical_ids_one_by_one(snap, delta):
    """The numbering before it counted up: `next_ids` over every id, per record."""
    records = _held(delta)
    taken = [record.id for record in all_records(snap)]
    taken.extend(r.id for r in records if not is_handle(r.id))
    mapping: dict[str, str] = {}
    for record in records:
        if not is_handle(record.id):
            continue
        if record.id in mapping:
            raise ValueError(f"the handle {record.id} names two records")
        (new_id,) = next_ids(taken, prefix_of(type(record).__name__), 1)
        taken.append(new_id)
        mapping[record.id] = new_id
    return mapping


@NO_HEALTH_CHECK
@given(held=st.lists(st.integers(1, 60), max_size=12, unique=True))
def test_each_handle_gets_the_id_the_one_by_one_numbering_gives(
    snap, delta_three_answers, held
):
    base_snap = with_added(
        snap,
        *(
            Loss(id=f"L-{n}", statement="A loss.", from_values=(), from_risks=())
            for n in held
        ),
    )
    assert _canonical_ids(base_snap, delta_three_answers) == _canonical_ids_one_by_one(
        base_snap, delta_three_answers
    )


def test_a_delta_that_holds_canonical_ids_is_numbered_past_them(
    snap, delta_with_handles
):
    assert _canonical_ids(snap, delta_with_handles) == _canonical_ids_one_by_one(
        snap, delta_with_handles
    )


def test_a_handle_that_names_two_records_is_refused(snap, delta_three_answers):
    first = delta_three_answers.new[0]
    twice = delta_three_answers.model_copy(
        update={"new": (first, first, *delta_three_answers.new[1:])}
    )
    with pytest.raises(ValueError, match="names two records"):
        _canonical_ids(snap, twice)


def _walked(value: BaseModel):
    return tuple((path, ref) for path, _, ref in _walk_model(type(value), value, ""))


def test_every_record_of_a_real_snapshot_gives_the_walk_again_and_again(
    pay_snapshot_structure,
):
    records = tuple(all_records(pay_snapshot_structure))
    assert records
    for _ in range(2):
        for record in records:
            assert references(record) == _walked(record)


def test_a_copy_with_other_references_is_its_own_object(pay_snapshot_structure):
    belief = pay_snapshot_structure.beliefs[0]
    other = belief.model_copy(update={"holder": "RS-9"})
    assert references(belief) == _walked(belief)
    assert references(other) == _walked(other)
    assert references(belief) == _walked(belief)


def test_the_memory_gives_the_walk_after_it_is_emptied_and_refilled(
    pay_snapshot_structure, monkeypatch
):
    monkeypatch.setattr(base, "_HELD_REFERENCES", {})
    monkeypatch.setattr(base, "_HELD_LIMIT", 3)
    for record in all_records(pay_snapshot_structure):
        assert references(record) == _walked(record)
    assert len(base._HELD_REFERENCES) <= 3


def test_a_model_that_is_not_frozen_is_walked_every_time(monkeypatch):
    monkeypatch.setattr(base, "_HELD_REFERENCES", {})

    class Loose(BaseModel):
        pass

    references(Loose())
    assert base._HELD_REFERENCES == {}
