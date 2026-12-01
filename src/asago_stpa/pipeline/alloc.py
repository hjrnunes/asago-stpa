"""Deterministic id allocation.

A stage collects every reply of its calls, sorts the replies by their canonical
subject key, and only then allocates ids, so no id depends on the order in which
concurrent calls finished.
"""

from collections.abc import Sequence

from asago_stpa.ids import next_ids, prefix_of
from asago_stpa.model.snapshot import Snapshot, all_records


def new_ids(snap: Snapshot, record_type: str, count: int) -> tuple[str, ...]:
    """The next `count` ids of `record_type` (a class name such as `Loss`),
    numbered after the highest id the snapshot holds for its prefix."""
    return next_ids((r.id for r in all_records(snap)), prefix_of(record_type), count)


def assign(
    snap: Snapshot, record_type: str, keys: Sequence[str]
) -> tuple[tuple[str, str], ...]:
    """(key, id) pairs: each key, in the given order, with a new id of
    `record_type`. Pass keys already sorted into canonical order."""
    return tuple(zip(keys, new_ids(snap, record_type, len(keys)), strict=True))
