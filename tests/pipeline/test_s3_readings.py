"""Which readings of one belief clash: a different path may differ in how it updates."""

from asago_stpa.pipeline.schemas.s3 import BeliefUpdateOut, FreshnessClaimOut
from asago_stpa.pipeline.stages.s3_process_models import (
    clashing_beliefs,
    readings_differ,
)


def reading(temp_id, flow, guarantee, belief="b1", interval=None):
    update = BeliefUpdateOut(
        temp_id=temp_id,
        belief_ref=belief,
        flow_ref=flow,
        evidence_status="evidenced",
        mechanism="The record is looked up.",
        freshness_claims=(),
        spans=("SP-1",),
    )
    claim = FreshnessClaimOut(
        statement="How the record arrives.",
        update_guarantee=guarantee,
        update_interval=interval,
        max_observation_age=None,
        spans=("SP-1",),
    )
    return update, claim


def test_updates_on_different_flows_may_differ_in_how_they_update():
    polled = reading("u1", "IF-1", "polled")
    pushed = reading("u2", "IF-2", "on_change")
    assert not readings_differ(polled, pushed)
    assert clashing_beliefs([polled, pushed]) == set()


def test_two_sentences_on_one_flow_clash_when_they_disagree():
    none = reading("u1", "IF-1", "none")
    pushed = reading("u1", "IF-1", "on_change")
    assert readings_differ(none, pushed)
    assert clashing_beliefs([none, pushed]) == {"b1"}


def test_two_updates_on_one_flow_clash_when_they_disagree():
    assert readings_differ(
        reading("u1", "IF-1", "none"), reading("u2", "IF-1", "polled")
    )


def test_a_reading_with_no_flow_still_clashes_with_a_flow_reading():
    assert readings_differ(reading("u1", None, "none"), reading("u2", "IF-1", "polled"))
    assert readings_differ(reading("u1", None, "none"), reading("u2", None, "polled"))


def test_updates_on_different_flows_still_clash_on_another_field():
    nightly = {"amount": 1, "unit": "day"}
    monthly = {"amount": 1, "unit": "month"}
    from asago_stpa.pipeline.schemas.s3 import FreshnessClaimOut as Claim

    first = reading("u1", "IF-1", "periodic_copy")
    second = reading("u2", "IF-2", "periodic_copy")
    first = (
        first[0],
        Claim.model_validate({**first[1].model_dump(), "update_interval": nightly}),
    )
    second = (
        second[0],
        Claim.model_validate({**second[1].model_dump(), "update_interval": monthly}),
    )
    assert readings_differ(first, second)
    assert clashing_beliefs([first, second]) == {"b1"}


def test_readings_of_different_beliefs_never_clash():
    a = reading("u1", "IF-1", "none", belief="b1")
    b = reading("u2", "IF-1", "polled", belief="b2")
    assert clashing_beliefs([a, b]) == set()
