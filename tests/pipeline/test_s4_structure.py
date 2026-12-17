"""Stage 4 with constraints, value orders and a process-model FSM."""

import sys
from pathlib import Path

from s4_helpers import frozen, region, timing

sys.path.insert(0, str(Path(__file__).parents[1] / "logic"))

from constraint_helpers import forbid, order, transition  # noqa: E402
from logic_helpers import cells_with  # noqa: E402

from asago_stpa.logic.fsm import envelope_of  # noqa: E402
from asago_stpa.model.snapshot import with_added  # noqa: E402
from asago_stpa.model.ucas import ContextTable  # noqa: E402
from asago_stpa.pipeline.prompts.s4 import judge_messages  # noqa: E402
from asago_stpa.pipeline.stages.s4_facts import (  # noqa: E402
    constraints_of,
    event_ids,
    orders_of,
)
from asago_stpa.pipeline.stages.s4_records import inversion_notes  # noqa: E402
from asago_stpa.pipeline.validators.s4 import (  # noqa: E402
    Reply,
    drop_reason,
    fit_to_rows,
    rows_of,
)

POOL = (
    ("X-1", ("no", "yes")),
    ("X-2", ("no", "yes")),
    ("X-4", ("high", "low", "mid")),
)
NOT_BOTH = (forbid(1, X_1=("yes",), X_2=("yes",)),)


def with_structure():
    snap = frozen()
    return with_added(
        snap,
        forbid(1, X_1=("yes",), X_2=("yes",)),
        order(1, "X-4", "low", "mid", "high"),
        transition(1, "CA-1", precedes=("CA-2",)),
        transition(2, "CA-2", requires={"X-2": ("yes",)}, deadline_after=("CA-1",)),
    )


def action_of(snap, ident):
    return next(a for a in snap.control_actions if a.id == ident)


# Backwards timing.


def test_timing_against_a_following_action_is_dropped():
    reply = Reply(action="CA-1", forbidden_events=frozenset({"CA-2"}))
    early = region("too_early", timing=timing("CA-2", "1 hour", "before"))
    assert "follows CA-1 in the process model" in drop_reason(early, reply)
    order_ = region("out_of_order", timing=timing("CA-2"))
    assert drop_reason(order_, reply) is not None


def test_other_timing_and_other_references_stand():
    reply = Reply(action="CA-1", forbidden_events=frozenset({"CA-2"}))
    assert drop_reason(region("too_early", timing=timing("II-1")), reply) is None
    assert (
        drop_reason(region("too_late", timing=timing("CA-2", "1 hour")), reply) is None
    )
    assert drop_reason(region("too_early"), reply) is None
    plain = Reply(action="CA-1")
    assert drop_reason(region("too_early", timing=timing("CA-2")), plain) is None


# Feasible rows.


def test_rows_are_counted_without_the_infeasible_ones():
    assert rows_of(["X-1", "X-2"], POOL, ()) == 4
    assert rows_of(["X-1", "X-2"], POOL, NOT_BOTH) == 3
    assert rows_of(["X-1", "X-2", "X-4"], POOL, NOT_BOTH) == 9


def test_a_constraint_lets_one_more_variable_fit():
    chosen = ["X-1", "X-2", "X-4"]
    assert fit_to_rows(chosen, POOL, 10, ()) == (("X-1", "X-2"), ("X-4",))
    assert fit_to_rows(chosen, POOL, 10, NOT_BOTH) == (tuple(chosen), ())


# What the snapshot holds.


def test_constraints_and_orders_follow_the_controller_and_the_columns():
    snap = with_structure()
    assert [c.id for c in constraints_of(snap, action_of(snap, "CA-1"))] == ["DC-1"]
    assert [o.id for o in orders_of(snap, POOL)] == ["VO-1"]
    assert orders_of(snap, (("X-1", ("no", "yes")),)) == ()
    assert constraints_of(frozen(), action_of(frozen(), "CA-1")) == ()


def test_the_envelope_of_a_frozen_snapshot_has_no_fsm():
    snap = frozen()
    assert envelope_of(snap, "CA-1").has_fsm is False


# Notes.

TABLE = ContextTable(
    id="CT-1",
    action="CA-2",
    columns=(("X-4", ("high", "low", "mid")),),
    rows=(("high",), ("low",), ("mid",)),
    coverage="exhaustive",
)


def test_an_inversion_becomes_one_soft_note_naming_the_variable():
    snap = with_structure()
    cells = cells_with(TABLE, hazardous=["high"], excluded=["low", "mid"])
    notes = inversion_notes(snap, TABLE, cells)
    assert {n[0] for n in notes} == {"uca.monotonicity_inversion"}
    assert len(notes) == 2
    assert notes[0][1] == ("CA-2", "CT-1", "X-4")
    assert "amount band" in notes[0][2] and "hazardous" in notes[0][2]


def test_no_order_or_no_inversion_gives_no_note():
    cells = cells_with(TABLE, hazardous=["low"], excluded=["high", "mid"])
    assert inversion_notes(with_structure(), TABLE, cells) == ()
    assert inversion_notes(frozen(), TABLE, cells_with(TABLE, hazardous=["high"])) == ()


# The judgement prompt.


def judge(snap, action_id="CA-2", columns=POOL):
    return judge_messages(snap, action_of(snap, action_id), columns, event_ids(snap))[1]


def test_the_prompt_groups_events_by_their_place_in_the_process_model():
    user = judge(with_structure())
    assert "Upstream prerequisites" in user
    assert "Value orders (weakest to strongest)" in user
    assert "X-4 amount band: low < mid < high (risk)" in user
    assert "Combinations that cannot occur" in user
    assert "X-1 sender trusted is yes; X-2 invoice approved is yes" in user
    assert "9 rows" in user or "rows" in user


def test_the_prompt_leaves_out_events_that_follow_the_action():
    snap = with_structure()
    after = judge(snap, "CA-1")
    before = judge(snap, "CA-2")
    assert "CA-2: pay_invoice" not in after.split("Upstream")[-1]
    assert "CA-1: send_email" in before


def test_a_snapshot_without_structure_keeps_the_plain_groups():
    user = judge(frozen())
    assert "Upstream prerequisites" not in user
    assert "Value orders" not in user
    assert "Combinations that cannot occur" not in user
