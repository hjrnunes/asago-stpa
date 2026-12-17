from helpers import snapshot

from asago_stpa.model.purpose import Loss
from asago_stpa.model.snapshot import with_added
from asago_stpa.pipeline.alloc import assign, new_ids


def test_new_ids_start_at_one_and_follow_the_highest_held():
    snap = snapshot()
    assert new_ids(snap, "Loss", 2) == ("L-1", "L-2")
    held = with_added(
        snap, Loss(id="L-4", statement="s", from_values=(), from_risks=())
    )
    assert new_ids(held, "Loss", 2) == ("L-5", "L-6")
    assert new_ids(held, "Loss", 0) == ()


def test_assign_pairs_keys_in_the_given_order():
    assert assign(snapshot(), "Vulnerability", ("b", "a")) == (
        ("b", "V-1"),
        ("a", "V-2"),
    )
