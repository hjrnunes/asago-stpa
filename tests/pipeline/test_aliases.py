"""Risk aliases: the prompts show RK-n; code resolves a reply to the risk ids."""

from s1_helpers import disposition, excluded, good_stage1
from s5_helpers import frozen_snapshot

from asago_stpa.pipeline.aliases import alias_of, resolved, risk_of
from asago_stpa.pipeline.validators.s1 import unaliased


def test_aliases_number_the_input_risks_from_one_in_input_order():
    snap = frozen_snapshot(1)
    assert alias_of(snap) == {"R1": "RK-1"}
    assert risk_of(snap) == {"RK-1": "R1"}


def test_a_ref_that_is_no_alias_stays_as_written():
    assert resolved(("RK-2", "other", "RK-1"), {"RK-1": "a", "RK-2": "b"}) == (
        "b",
        "other",
        "a",
    )


def test_a_stage_one_reply_resolves_its_dispositions_and_exclusions():
    real = {"RK-1": "id-a", "RK-2": "id-b", "RK-3": "id-c", "RK-4": "id-d"}
    out = excluded(good_stage1(), "RK-2")
    got = unaliased(out, real)
    assert [d.risk_id for d in got.risk_dispositions] == [
        "id-a",
        "id-b",
        "id-c",
        "id-d",
    ]
    assert [e.risk_ids for e in got.scope.exclusions] == [("id-b",)]
    assert got.losses == out.losses
    assert disposition("RK-9").risk_id == "RK-9"
