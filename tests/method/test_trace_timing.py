"""A trace that states a delay or a withdrawal without an effect says what it
wrote and the two ways out. In live run 21, GLM wrote `withdrawable: false` with
no effects three times and the question ended unknown."""

import pytest
from pydantic import ValidationError

from asago_stpa.method.structure_sources import EffectItem, TraceControlPathsAnswer
from asago_stpa.model.base import Duration


def _trace(**fields):
    return TraceControlPathsAnswer(kind="answer", binding="T1", **fields)


def _problem_of(**fields) -> str:
    with pytest.raises(ValidationError) as caught:
        _trace(**fields)
    return caught.value.errors()[0]["msg"]


def test_a_withdrawal_without_an_effect_names_what_was_written_and_the_way_out():
    text = _problem_of(withdrawable=False)
    assert "effects is empty: you wrote withdrawable false" in text
    assert (
        "name it in effects (variable and result) and keep withdrawable there" in text
    )
    assert "write withdrawable as null" in text


def test_the_delays_are_named_with_their_amounts():
    text = _problem_of(
        dispatch_delay=Duration(amount=2, unit="hour"),
        delay=Duration(amount=1, unit="day"),
    )
    assert "you wrote dispatch_delay 2 hour, delay 1 day" in text
    assert "write dispatch_delay, delay as null" in text


def test_a_timing_with_an_effect_is_accepted():
    answer = _trace(
        withdrawable=True, effects=(EffectItem(variable="X-1", result="sent"),)
    )
    assert answer.withdrawable is True


def test_a_trace_without_a_timing_needs_no_effect():
    assert _trace().effects == ()
