"""The memory of reads per snapshot object.

`standings`, `history_answers` and the id index of a snapshot remember their
value for the last few snapshot objects. Each is compared with the function it
wraps (`__wrapped__`) on generated snapshots, read in an order that fills and
empties the memory, and the tests show why a remembered value cannot go stale:
a snapshot cannot change, and a copy is another object.
"""

import re
from enum import Enum
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from asago_stpa.logic.claim_state import _standing_of, active_claims, standings
from asago_stpa.logic.current import history_answers
from asago_stpa.memo import KEPT, per_object
from asago_stpa.model.base import Frozen
from asago_stpa.model.snapshot import (
    Snapshot,
    _record_index,
    _records_by_id,
    all_records,
)

NO_HEALTH_CHECK = settings(
    max_examples=150,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


class Probe:
    """An object that tells how often a function read it."""


def test_a_function_reads_an_object_once_while_the_memory_holds_it():
    calls = []

    @per_object
    def read(obj: Probe) -> int:
        calls.append(obj)
        return len(calls)

    first = Probe()
    assert (read(first), read(first), read(first)) == (1, 1, 1)
    assert calls == [first]


def test_an_equal_copy_is_another_object_and_is_read_again():
    @per_object
    def read(obj: list[int]) -> int:
        return sum(obj)

    one, same = [1, 2], [1, 2]
    assert read(one) == read(same) == 3
    assert read.__wrapped__(one) == 3


def test_the_memory_keeps_the_last_few_objects_and_lets_the_oldest_go():
    calls = []

    @per_object
    def read(obj: Probe) -> int:
        calls.append(obj)
        return len(calls)

    objects = [Probe() for _ in range(KEPT + 1)]
    for obj in objects:
        read(obj)
    assert len(calls) == KEPT + 1
    read(objects[-1])
    assert len(calls) == KEPT + 1
    read(objects[0])
    assert len(calls) == KEPT + 2


def test_the_memory_holds_the_object_so_its_address_is_never_reused():
    @per_object
    def read(obj: Probe) -> int:
        return id(obj)

    probe = Probe()
    address = read(probe)
    del probe
    others = [Probe() for _ in range(KEPT - 1)]
    for other in others:
        assert read(other) != address


def _immutable(value: object, path: str = "snapshot") -> list[str]:
    """The places under `value` that could change: anything but a scalar, a tuple
    or frozen set of immutable things, or a frozen model of immutable fields."""
    if value is None or isinstance(value, str | int | float | bool | Enum):
        return []
    if isinstance(value, tuple | frozenset):
        return [bad for item in value for bad in _immutable(item, path)]
    if isinstance(value, BaseModel):
        if not isinstance(value, Frozen):
            return [f"{path}: {type(value).__name__} is not frozen"]
        return [
            bad
            for name in type(value).model_fields
            for bad in _immutable(getattr(value, name), f"{path}.{name}")
        ]
    return [f"{path}: {type(value).__name__}"]


def test_a_snapshot_holds_nothing_that_can_change(
    complete_snapshot, snap_two_attributes_conflicted
):
    for snap in (complete_snapshot, snap_two_attributes_conflicted):
        assert _immutable(snap) == []


def test_an_attribute_of_a_snapshot_cannot_be_set(complete_snapshot):
    with pytest.raises(ValidationError):
        complete_snapshot.claims = ()  # type: ignore[misc]
    with pytest.raises(ValidationError):
        complete_snapshot.rev = 99  # type: ignore[misc]


def test_no_code_writes_around_the_frozen_snapshot():
    """Only `object.__setattr__` or a write into `__dict__` could change a frozen
    model, and neither is in the package."""
    root = Path(__file__).resolve().parents[2] / "src" / "asago_stpa"
    pattern = re.compile(
        r"object\.__setattr__|__dict__\[|__dict__\.update|\.__dict__ *="
    )
    found = [
        f"{path.relative_to(root)}:{n}"
        for path in root.rglob("*.py")
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if pattern.search(line)
    ]
    assert found == []


def test_a_changed_copy_is_read_afresh_and_the_original_keeps_its_value(
    snap_two_attributes_conflicted,
):
    snap = snap_two_attributes_conflicted
    before = standings(snap)
    smaller = snap.model_copy(update={"claims": snap.claims[:1]})
    assert smaller is not snap
    assert standings(smaller) == standings.__wrapped__(smaller)
    assert len(standings(smaller)) == 1
    assert standings(snap) == before == standings.__wrapped__(snap)


def _old_active_claims(snap, subject, attribute):
    standing = dict(standings.__wrapped__(snap))
    return tuple(
        c
        for c in snap.claims
        if c.subject == subject
        and c.attribute == attribute
        and standing[c.id] == "active"
    )


def _old_records_by_id(snap, item_id):
    for record in all_records(snap):
        if record.id == item_id:
            return record
    return None


def _variants(snap: Snapshot, picks) -> list[Snapshot]:
    """Snapshots that keep some of the claims, answers and resolutions of `snap`."""
    return [
        snap.model_copy(
            update={
                "claims": tuple(c for i, c in enumerate(snap.claims) if i in keep_c),
                "answers": tuple(a for i, a in enumerate(snap.answers) if i in keep_a),
                "claim_resolutions": tuple(
                    r for i, r in enumerate(snap.claim_resolutions) if i in keep_r
                ),
            }
        )
        for keep_c, keep_a, keep_r in picks
    ]


@NO_HEALTH_CHECK
@given(
    data=st.data(),
    picks=st.lists(
        st.tuples(
            st.sets(st.integers(0, 40)),
            st.sets(st.integers(0, 40)),
            st.sets(st.integers(0, 10)),
        ),
        min_size=1,
        max_size=7,
    ),
)
def test_remembered_reads_equal_the_plain_functions_in_any_order(
    snap_answered_twice, data, picks
):
    snaps = _variants(snap_answered_twice, picks)
    for _ in range(3 * len(snaps)):
        snap = data.draw(st.sampled_from(snaps))
        assert standings(snap) == standings.__wrapped__(snap)
        assert history_answers(snap) == history_answers.__wrapped__(snap)
        assert dict(_standing_of(snap)) == dict(standings.__wrapped__(snap))
        for claim in snap.claims:
            assert active_claims(snap, claim.subject, claim.attribute) == (
                _old_active_claims(snap, claim.subject, claim.attribute)
            )
        for record in all_records(snap):
            assert _records_by_id(snap, record.id) == _old_records_by_id(
                snap, record.id
            )
        assert _records_by_id(snap, "NOPE-1") is None


def test_the_id_index_gives_the_first_record_of_an_id_held_twice(
    snap_two_attributes_conflicted,
):
    snap = snap_two_attributes_conflicted
    twin = snap.claims[0].model_copy(update={"rev": 7})
    doubled = snap.model_copy(
        update={"claims": (snap.claims[0], twin, *snap.claims[1:])}
    )
    assert _records_by_id(doubled, twin.id) is doubled.claims[0]
    assert _records_by_id(doubled, twin.id) == _old_records_by_id(doubled, twin.id)
    assert len(_record_index(doubled)) == len(_record_index.__wrapped__(doubled))
