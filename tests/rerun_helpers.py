"""Helpers for the tests that a check runs again once its findings go stale.

A check records the digest of what its subject read. A finding goes stale when a
change names something it read, and only a new run can report the cause again, so
the subject must read at least what its findings read. These helpers state that:
a change that stales a finding makes the check due, and its next run reports the
cause that is still there.
"""

from collections import Counter
from collections.abc import Callable

from ledger import ledger_helpers as h

from asago_stpa.core import apply, run_deterministic
from asago_stpa.ledger.generate import _unrun
from asago_stpa.logic.current import live_snapshot
from asago_stpa.method.registry import by_name
from asago_stpa.model.findings import Finding
from asago_stpa.model.snapshot import Snapshot


def checked(snap: Snapshot, name: str) -> Snapshot:
    """`snap` after the engine ran the deterministic action `name`."""
    return apply(snap, run_deterministic(snap, h.item(snap, name)))


def due(snap: Snapshot, name: str) -> tuple[str, ...]:
    """The keys of the subjects of `name` that no run covers on `snap`."""
    return tuple(subject.key for subject in _unrun(live_snapshot(snap), by_name(name)))


def open_findings(
    snap: Snapshot,
    rule: str,
    subjects: tuple[str, ...] | None = None,
    about: str = "",
) -> tuple[Finding, ...]:
    """The open findings of `rule`, about `subjects` when given and with `about`
    in the message."""
    return tuple(
        f
        for f in snap.findings
        if (f.rule, f.status) == (rule, "open")
        and subjects in (None, f.subjects)
        and about in f.message
    )


def statuses(snap: Snapshot) -> dict[str, str]:
    """The status of each finding, by id."""
    return {f.id: f.status for f in snap.findings}


def reruns(
    snap: Snapshot,
    name: str,
    change: Callable[[Snapshot], Snapshot],
    *,
    rule: str,
    subjects: tuple[str, ...] | None = None,
    about: str = "",
    keys: tuple[str, ...],
) -> tuple[tuple[Finding, ...], tuple[Finding, ...]]:
    """Assert what `change` does to the open findings of `rule` that the check
    `name` left on `snap`, and return them with the findings of the next run.

    Every one of the findings goes stale, the check is due for the subjects `keys`
    and no other, and the next run reports an open finding about each of the same
    subjects again. The check is due for nothing before the change and after the
    next run. `subjects` and `about` pick the findings by what they name and by a
    word of their message.
    """
    held = open_findings(snap, rule, subjects, about)
    assert held
    assert due(snap, name) == ()
    after = change(snap)
    assert {statuses(after)[f.id] for f in held} == {"stale"}
    assert due(after, name) == keys
    again = checked(after, name)
    old = {f.id for f in held}
    fresh = tuple(
        f for f in open_findings(again, rule, subjects, about) if f.id not in old
    )
    assert sorted(f.subjects for f in fresh) == sorted(f.subjects for f in held)
    assert due(again, name) == ()
    return held, fresh


def mended(
    snap: Snapshot,
    name: str,
    change: Callable[[Snapshot], Snapshot],
    *,
    rule: str,
    subjects: tuple[str, ...] | None = None,
    keys: tuple[str, ...],
    apart: tuple[str, ...],
) -> Snapshot:
    """Assert what `change` does when it removes the cause of the open findings of
    `rule` that the check `name` left on `snap`, and return the snapshot after the
    next run.

    Every one of the findings goes stale and the check is due for the subjects
    `keys` and no other. The next run reports no open finding of the rule, and the
    check is due for nothing after it. The findings `apart` read nothing the change
    names: they stay open throughout. `subjects` picks the findings by what they
    name.
    """
    held = open_findings(snap, rule, subjects)
    assert held
    assert apart
    assert due(snap, name) == ()
    after = change(snap)
    assert {statuses(after)[f.id] for f in held} == {"stale"}
    assert {statuses(after)[i] for i in apart} == {"open"}
    assert due(after, name) == keys
    again = checked(after, name)
    assert open_findings(again, rule, subjects) == ()
    assert {statuses(again)[i] for i in apart} == {"open"}
    assert due(again, name) == ()
    return again


def standing(snap: Snapshot) -> list[tuple[str, tuple[str, ...], str]]:
    """The rule, subjects and message of each open or accepted finding."""
    return [
        (f.rule, f.subjects, f.message)
        for f in snap.findings
        if f.status in ("open", "accepted")
    ]


def reported_once(
    snap: Snapshot,
    name: str,
    change: Callable[[Snapshot], Snapshot],
    *,
    rule: str,
    subjects: tuple[str, ...] | None = None,
    keys: tuple[str, ...],
) -> Snapshot:
    """Assert that `change` makes the check `name` due for the subjects `keys`
    without staling the open findings of `rule` that the check left on `snap`, that
    the next run leaves each of them as it was and holds no two findings of one
    rule, subjects and message, and return the snapshot after that run.

    `subjects` picks the findings by what they name.
    """
    held = open_findings(snap, rule, subjects)
    assert held
    assert due(snap, name) == ()
    after = change(snap)
    assert {statuses(after)[f.id] for f in held} == {"open"}
    assert due(after, name) == keys
    again = checked(after, name)
    assert open_findings(again, rule, subjects) == held
    twice = [s for s, n in Counter(standing(again)).items() if n > 1]
    assert not twice, f"reported twice: {twice}"
    assert due(again, name) == ()
    return again


def left_alone(
    snap: Snapshot, name: str, change: Callable[[Snapshot], Snapshot]
) -> Snapshot:
    """Assert that `change` leaves every finding of `snap` with its status and the
    check `name` covered, and return the snapshot after it."""
    assert due(snap, name) == ()
    before = statuses(snap)
    after = change(snap)
    assert {k: v for k, v in statuses(after).items() if k in before} == before
    assert due(after, name) == ()
    return after
