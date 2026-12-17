"""Freshness tests: is information still good where the controller relies on it?

Every duration is an interval, so an inexact duration never becomes a guess: a
month spans 28 to 31 days. A test that the inputs cannot settle answers
`undecided`, never `ok`.
"""

from typing import Literal

from asago_stpa.model.base import Interval, add, compare
from asago_stpa.model.claims import EffectValue, FreshnessValue

Point = Literal["decision", "issue", "effect"]
TestResult = Literal["stale", "ok", "undecided"]
Combined = Literal["stale_window", "freshness_undocumented", "ok"]
FreshnessResult = Literal[
    "information_stale", "stale_window", "freshness_undocumented", "ok"
]

ZERO = Interval(lo=0, hi=0)


def delay_to_point(point: Point, effect: EffectValue | None) -> Interval | None:
    """The time from the decision to `point`, or None when it is unknown.

    The decision itself is zero time away. The issue follows the dispatch delay
    and the effect follows the issue by the effect delay.
    """
    if point == "decision":
        return ZERO
    if effect is None or effect.dispatch_delay is None:
        return None
    dispatch = effect.dispatch_delay.interval()
    if point == "issue":
        return dispatch
    if effect.delay is None:
        return None
    return add(dispatch, effect.delay.interval())


def duration_test(f: FreshnessValue, delay: Interval | None) -> TestResult:
    """Whether the reading is too old at the validity point.

    The reading is as old as its maximum observation age plus the delay to the
    point. Without a delay, only the age can show that the reading is stale,
    because a later point can only be older.
    """
    if f.max_observation_age is None or f.allowable_age is None:
        return "undecided"
    age = f.max_observation_age.interval()
    allowable = f.allowable_age.interval()
    if delay is None:
        return "stale" if compare(age, allowable) == "gt" else "undecided"
    order = compare(add(age, delay), allowable)
    if order == "gt":
        return "stale"
    return "ok" if order in ("lt", "eq") else "undecided"


def event_test(f: FreshnessValue) -> TestResult:
    """Whether an event can invalidate the reading before the validity point.

    The test is stale when such an event can occur in the window and nothing
    revalidates the reading. It is ok when no event exists, none can occur in
    the window, or the controller or path checks again.
    """
    events = f.invalidating_events
    if events is None:
        return "undecided"
    if not events:
        return "ok"
    if f.event_window == "possible" and f.revalidation == "none":
        return "stale"
    if f.event_window == "excluded" or f.revalidation in ("recheck", "withdraw"):
        return "ok"
    return "undecided"


def combine_tests(
    duration: TestResult,
    event: TestResult,
    duration_fields: bool,
    event_fields: bool,
) -> Combined:
    """The result of the two tests together.

    One stale test makes the window stale. Otherwise one test may stand alone
    when the other cannot run because the inputs leave out its fields; if it
    could run and still did not decide, the freshness is undocumented.
    """
    if "stale" in (duration, event):
        return "stale_window"
    if "ok" not in (duration, event):
        return "freshness_undocumented"
    duration_settled = duration == "ok" or not duration_fields
    event_settled = event == "ok" or not event_fields
    return "ok" if duration_settled and event_settled else "freshness_undocumented"


def freshness_result(
    f: FreshnessValue, effect: EffectValue | None, stated_not_propagated: bool
) -> FreshnessResult:
    """The outcome for one freshness reading.

    A source that states an invalidating event is not propagated settles the
    outcome. Otherwise the duration test and the event test decide.
    """
    if stated_not_propagated:
        return "information_stale"
    return combine_tests(
        duration_test(f, delay_to_point(f.validity_point, effect)),
        event_test(f),
        f.max_observation_age is not None and f.allowable_age is not None,
        f.invalidating_events is not None,
    )
