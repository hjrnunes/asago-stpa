"""Stage 2 entities: the model says which entities sit outside the boundary."""

from helpers import FakeAcquirer
from s2_helpers import entity, good_build, replies, run2

from asago_stpa.pipeline.validators import s2 as rules


def with_entities(*extra):
    base = good_build()
    return base.model_copy(update={"entities": (*base.entities, *extra)})


def test_an_external_human_is_recorded_outside_the_boundary():
    sender = entity("E5", "external sender", "human", inside=False)
    snap = run2(FakeAcquirer(replies(with_entities(sender)))).snapshot
    held = {e.name: e for e in snap.entities}
    assert held["external sender"].in_boundary is False
    assert held["owner"].in_boundary is True
    assert held["payment service"].in_boundary is False


def test_an_external_service_is_outside_even_when_the_reply_says_inside():
    vendor = entity("E5", "vendor portal", "external_service", inside=True)
    snap = run2(FakeAcquirer(replies(with_entities(vendor)))).snapshot
    assert {e.name: e.in_boundary for e in snap.entities}["vendor portal"] is False


def test_merged_mentions_stay_outside_when_any_says_outside():
    inside = entity("E5", "supplier", "human", inside=True)
    outside = entity("E6", "supplier", "human", inside=False)
    kept, remap = rules.merge_entities((inside, outside))
    assert [e.in_boundary for e in kept] == [False]
    assert remap == {"E6": "E5"}
    both = rules.merge_entities((inside, entity("E7", "supplier", "human")))[0]
    assert [e.in_boundary for e in both] == [True]


def test_the_build_prompt_defines_in_boundary():
    from asago_stpa.pipeline.prompts import s2

    assert "Set in_boundary true for an entity under the control" in s2.BUILD_SYSTEM
    assert "customers, external senders" in s2.BUILD_SYSTEM
