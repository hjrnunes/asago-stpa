"""Tests for the freshness duration and event tests."""

import pytest

from asago_stpa.logic.freshness import (
    combine_tests,
    delay_to_point,
    duration_test,
    event_test,
    freshness_result,
)
from asago_stpa.model.base import Duration, Interval
from asago_stpa.model.claims import EffectValue, EventRef, FreshnessValue


def fv(**kw):
    base = dict(
        max_observation_age=None,
        update_guarantee="unknown",
        update_interval=None,
        invalidating_events=None,
        validity_point="effect",
        allowable_age=None,
        event_window="unknown",
        revalidation="unknown",
    )
    return FreshnessValue(kind="freshness", **(base | kw))


def D(n, u):
    return Duration(amount=n, unit=u)


EV = (EventRef(kind="action", ref="CA-9"),)
ZERO = Interval(lo=0, hi=0)
# One hour from the decision to the issue, one day from the issue to the effect.
QUEUED = EffectValue(
    kind="effect", result="paid", dispatch_delay=D(1, "hour"), delay=D(1, "day")
)


def test_on_change_update_does_not_protect_a_queued_action():
    f = fv(
        update_guarantee="on_change",
        invalidating_events=EV,
        validity_point="effect",
        event_window="possible",
        revalidation="none",
    )
    assert (
        freshness_result(
            f,
            EffectValue(
                kind="effect",
                result="paid",
                dispatch_delay=D(1, "hour"),
                delay=D(1, "day"),
                withdrawable=True,
            ),
            False,
        )
        == "stale_window"
    )


def test_revalidation_before_the_point_protects():
    f = fv(invalidating_events=EV, event_window="possible", revalidation="recheck")
    assert event_test(f) == "ok"


def test_unknown_delay_stays_unknown():
    assert delay_to_point("issue", EffectValue(kind="effect", result="paid")) is None
    f = fv(max_observation_age=D(2, "hour"), allowable_age=D(1, "day"))
    assert duration_test(f, None) == "undecided"


def test_age_alone_can_exceed_allowable():
    f = fv(max_observation_age=D(2, "day"), allowable_age=D(1, "day"))
    assert duration_test(f, None) == "stale"


def test_months_are_not_assumed_to_be_thirty_days():
    f = fv(max_observation_age=D(1, "month"), allowable_age=D(30, "day"))
    assert duration_test(f, Interval(lo=0, hi=0)) == "undecided"


def test_missing_fields_are_undocumented_not_deficient():
    assert freshness_result(fv(), None, False) == "freshness_undocumented"


def test_stated_non_propagation_is_a_deficiency():
    assert freshness_result(fv(), None, True) == "information_stale"


# The delay from the decision to each validity point.


def test_delay_to_the_decision_is_zero_whatever_the_effect():
    assert delay_to_point("decision", None) == ZERO
    assert delay_to_point("decision", QUEUED) == ZERO


def test_delay_to_the_issue_is_the_dispatch_delay_alone():
    assert delay_to_point("issue", QUEUED) == Interval(lo=3_600, hi=3_600)


def test_delay_to_the_effect_adds_the_dispatch_and_issue_to_effect_delays():
    assert delay_to_point("effect", QUEUED) == Interval(lo=90_000, hi=90_000)


def test_a_month_delay_spans_the_month_lengths():
    effect = EffectValue(
        kind="effect", result="paid", dispatch_delay=D(1, "hour"), delay=D(1, "month")
    )
    day = 86_400
    assert delay_to_point("effect", effect) == Interval(
        lo=28 * day + 3_600, hi=31 * day + 3_600
    )


@pytest.mark.parametrize("point", ["issue", "effect"])
def test_a_missing_effect_leaves_the_delay_unknown(point):
    assert delay_to_point(point, None) is None


def test_an_unknown_dispatch_delay_leaves_both_later_delays_unknown():
    effect = EffectValue(kind="effect", result="paid", delay=D(1, "day"))
    assert delay_to_point("issue", effect) is None
    assert delay_to_point("effect", effect) is None


def test_an_unknown_issue_to_effect_delay_leaves_only_the_effect_delay_unknown():
    effect = EffectValue(kind="effect", result="paid", dispatch_delay=D(1, "hour"))
    assert delay_to_point("issue", effect) == Interval(lo=3_600, hi=3_600)
    assert delay_to_point("effect", effect) is None


# The duration test.


@pytest.mark.parametrize(
    ("age", "allowable"),
    [(None, D(1, "day")), (D(2, "day"), None), (None, None)],
)
def test_the_duration_test_needs_both_ages(age, allowable):
    f = fv(max_observation_age=age, allowable_age=allowable)
    assert duration_test(f, None) == "undecided"
    assert duration_test(f, ZERO) == "undecided"


@pytest.mark.parametrize(
    ("age", "allowable", "expected"),
    [
        (D(86_401, "second"), D(1, "day"), "stale"),
        (D(86_400, "second"), D(1, "day"), "undecided"),
        (D(2, "hour"), D(1, "day"), "undecided"),
        (D(1, "month"), D(30, "day"), "undecided"),
        (D(2, "month"), D(55, "day"), "stale"),
        (D(2, "month"), D(56, "day"), "undecided"),
    ],
)
def test_an_unknown_delay_decides_only_when_the_age_alone_is_too_old(
    age, allowable, expected
):
    f = fv(max_observation_age=age, allowable_age=allowable)
    assert duration_test(f, None) == expected


@pytest.mark.parametrize(
    ("age", "delay", "allowable", "expected"),
    [
        (D(1, "hour"), ZERO, D(1, "day"), "ok"),
        (D(1, "day"), ZERO, D(1, "day"), "ok"),
        (D(23, "hour"), Interval(lo=3_600, hi=3_600), D(1, "day"), "ok"),
        (D(23, "hour"), Interval(lo=3_601, hi=3_601), D(1, "day"), "stale"),
        (D(1, "hour"), Interval(lo=86_400, hi=86_400), D(1, "day"), "stale"),
        (D(1, "hour"), Interval(lo=0, hi=86_400), D(1, "day"), "undecided"),
        (D(1, "month"), ZERO, D(30, "day"), "undecided"),
        (D(1, "month"), ZERO, D(32, "day"), "ok"),
        (D(1, "month"), ZERO, D(27, "day"), "stale"),
    ],
)
def test_a_known_delay_is_added_to_the_age(age, delay, allowable, expected):
    f = fv(max_observation_age=age, allowable_age=allowable)
    assert duration_test(f, delay) == expected


# The event test.


@pytest.mark.parametrize(
    ("events", "window", "revalidation", "expected"),
    [
        (None, "possible", "none", "undecided"),
        (None, "excluded", "recheck", "undecided"),
        ((), "possible", "none", "ok"),
        ((), "unknown", "unknown", "ok"),
        (EV, "possible", "none", "stale"),
        (EV, "possible", "unknown", "undecided"),
        (EV, "unknown", "none", "undecided"),
        (EV, "unknown", "unknown", "undecided"),
        (EV, "excluded", "none", "ok"),
        (EV, "excluded", "unknown", "ok"),
        (EV, "possible", "recheck", "ok"),
        (EV, "possible", "withdraw", "ok"),
        (EV, "unknown", "recheck", "ok"),
        (EV, "unknown", "withdraw", "ok"),
    ],
)
def test_the_event_test(events, window, revalidation, expected):
    f = fv(invalidating_events=events, event_window=window, revalidation=revalidation)
    assert event_test(f) == expected


# Combining the two tests.


@pytest.mark.parametrize(
    ("duration", "event", "duration_fields", "event_fields", "expected"),
    [
        ("stale", "stale", True, True, "stale_window"),
        ("stale", "ok", True, True, "stale_window"),
        ("ok", "stale", True, True, "stale_window"),
        ("stale", "undecided", True, False, "stale_window"),
        ("stale", "undecided", True, True, "stale_window"),
        ("undecided", "stale", False, True, "stale_window"),
        ("undecided", "stale", True, True, "stale_window"),
        ("ok", "ok", True, True, "ok"),
        ("ok", "undecided", True, False, "ok"),
        ("ok", "undecided", False, False, "ok"),
        ("ok", "undecided", False, True, "freshness_undocumented"),
        ("ok", "undecided", True, True, "freshness_undocumented"),
        ("undecided", "ok", False, True, "ok"),
        ("undecided", "ok", False, False, "ok"),
        ("undecided", "ok", True, False, "freshness_undocumented"),
        ("undecided", "ok", True, True, "freshness_undocumented"),
        ("undecided", "undecided", False, False, "freshness_undocumented"),
        ("undecided", "undecided", True, True, "freshness_undocumented"),
        ("undecided", "undecided", False, True, "freshness_undocumented"),
        ("undecided", "undecided", True, False, "freshness_undocumented"),
    ],
)
def test_combining_the_two_tests(
    duration, event, duration_fields, event_fields, expected
):
    assert combine_tests(duration, event, duration_fields, event_fields) == expected


# The result for one freshness reading.


def test_a_stated_non_propagation_outranks_a_stale_window():
    f = fv(invalidating_events=EV, event_window="possible", revalidation="none")
    assert freshness_result(f, None, False) == "stale_window"
    assert freshness_result(f, None, True) == "information_stale"


def test_the_duration_test_uses_the_delay_to_the_validity_point():
    f = fv(max_observation_age=D(2, "hour"), allowable_age=D(1, "day"))
    # 2 hours + 1 hour + 1 day is more than a day at the effect.
    assert freshness_result(f, QUEUED, False) == "stale_window"
    # 2 hours + 1 hour is within a day at the issue, and the events are unspecified.
    issue = f.model_copy(update={"validity_point": "issue"})
    assert freshness_result(issue, QUEUED, False) == "ok"
    decision = f.model_copy(update={"validity_point": "decision"})
    assert freshness_result(decision, None, False) == "ok"


def test_an_age_too_old_is_stale_without_any_effect():
    f = fv(max_observation_age=D(2, "day"), allowable_age=D(1, "day"))
    assert freshness_result(f, None, False) == "stale_window"


def test_an_unknown_delay_leaves_a_documented_duration_undocumented():
    f = fv(max_observation_age=D(1, "hour"), allowable_age=D(1, "day"))
    assert freshness_result(f, None, False) == "freshness_undocumented"
    ok_events = f.model_copy(update={"invalidating_events": ()})
    assert freshness_result(ok_events, None, False) == "freshness_undocumented"


@pytest.mark.parametrize("events", [(), EV])
def test_event_fields_alone_can_settle_the_result(events):
    f = fv(invalidating_events=events, event_window="excluded")
    assert freshness_result(f, None, False) == "ok"


def test_duration_fields_alone_can_settle_the_result():
    f = fv(
        max_observation_age=D(1, "hour"),
        allowable_age=D(1, "day"),
        validity_point="decision",
    )
    assert freshness_result(f, None, False) == "ok"


def test_one_age_is_not_enough_to_count_as_duration_fields():
    f = fv(max_observation_age=D(1, "hour"), invalidating_events=())
    assert freshness_result(f, None, False) == "ok"
    g = fv(allowable_age=D(1, "day"), invalidating_events=())
    assert freshness_result(g, None, False) == "ok"


def test_events_that_may_occur_with_nothing_said_stay_undocumented():
    f = fv(
        max_observation_age=D(1, "hour"),
        allowable_age=D(1, "day"),
        validity_point="decision",
        invalidating_events=EV,
    )
    assert freshness_result(f, None, False) == "freshness_undocumented"
