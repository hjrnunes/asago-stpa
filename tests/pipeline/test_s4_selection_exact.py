"""Stage 4 context selection: reading, notes and the calls, in exact words."""

import asyncio

import pytest
from helpers import FakeAcquirer, budgets
from s4_helpers import replies, run_stage

from asago_stpa.pipeline.calls import Call, CallResult
from asago_stpa.pipeline.dag import make_context
from asago_stpa.pipeline.schemas.s4 import Stage4ContextSelection
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages import s4_records as records
from asago_stpa.pipeline.stages import s4_ucas as stage
from asago_stpa.pipeline.validators import s4 as rules
from asago_stpa.pipeline.validators.s4 import Reading, SelectFacts

SELECT_1 = "stage4_select_context|CA-1|"
DOMAINS = (("X-1", ("no", "yes")), ("X-2", ("no", "yes")), ("X-3", ("no", "yes")))
FACTS = SelectFacts(action="CA-1", candidates=DOMAINS, max_vars=2, max_rows=64)


def snap_of_run():
    return run_stage(FakeAcquirer(replies())).snapshot


def chosen(refs, action="CA-1") -> Stage4ContextSelection:
    return Stage4ContextSelection(
        action_ref=action, variable_refs=tuple(refs), rationale="r"
    )


def test_every_thing_a_selection_set_aside_is_noted_in_exact_words():
    reading = Reading(
        refs=("X-1", "X-2"),
        stripped=(("X-1 approval", "X-1"),),
        dropped=("X-9", "X-8"),
        cut=("X-3", "X-4"),
        fallback=True,
    )
    notes = records.selection_notes("CA-1", reading, None)
    assert notes == (
        (
            "reply.ref_label_stripped",
            ("CA-1",),
            "CA-1 selection: read 'X-1 approval' as X-1",
        ),
        (
            "uca.gate_rejected",
            ("CA-1",),
            "CA-1 selection: X-9, X-8 left out (not a candidate variable, or "
            "chosen more than once)",
        ),
        (
            "uca.gate_rejected",
            ("CA-1",),
            "CA-1 selection: X-3, X-4 cut, as only the first 2 chosen variables "
            "are used",
        ),
        (
            "uca.gate_rejected",
            ("CA-1",),
            "CA-1 selection gave no usable variable (the reply named no candidate "
            "variable); the first candidates that fit the row limit are used: "
            "X-1, X-2",
        ),
    )
    said = records.selection_notes("CA-1", reading, "the reply was cut off")
    assert "(the reply was cut off)" in said[-1][2]
    assert records.selection_notes("CA-1", Reading(refs=("X-1",)), "x") == ()


def test_a_label_is_read_as_its_id_only_when_the_id_is_a_candidate():
    known = dict(DOMAINS)
    assert rules._bare("X-1 approval", known) == "X-1"
    assert rules._bare("X-1 a long label", known) == "X-1"
    assert rules._bare("X-9 approval", known) == "X-9 approval"
    assert rules._bare("X-1", known) == "X-1"
    assert rules._bare("X-9", known) == "X-9"


def test_the_refs_read_and_the_refs_chosen_must_pair_one_to_one():
    with pytest.raises(ValueError):
        rules._stripped(("a", "b"), ("a",))
    assert rules._stripped(("X-1 a", "X-2"), ("X-1", "X-2")) == (("X-1 a", "X-1"),)


def test_the_last_attempt_refuses_only_a_reply_for_another_action():
    assert rules.check_selection_last(chosen(["X-9"]), FACTS) == ()
    assert rules.check_selection_last(chosen(["X-1"], "CA-2"), FACTS) == (
        "action_ref must be CA-1, not CA-2",
    )


def run_select(replied):
    snap = snap_of_run()
    action = snap.control_actions[0]
    ctx = make_context(
        snap, FakeAcquirer({SELECT_1: replied}), budgets(), DEFAULT_LIMITS, None
    )
    pool = stage.candidates(snap, action)
    return asyncio.run(stage.select_context(snap, action, pool, ctx))


def test_a_selection_with_a_stray_ref_is_corrected_before_the_last_attempt():
    wrong = reply_of(["X-9"])
    right = reply_of(["X-1"])
    result = run_select([wrong, right])
    assert result.attempts == 2
    assert result.output.variable_refs == ("X-1",)


def reply_of(refs) -> str:
    return chosen(refs).model_dump_json()


def test_the_columns_note_why_a_reply_gave_no_variable():
    snap = snap_of_run()
    action = snap.control_actions[0]
    pool = stage.candidates(snap, action)
    call = Call(
        stage._key(stage.SELECT_FAMILY, action), "s", "u", Stage4ContextSelection
    )
    cut = CallResult(call, None, "the reply was cut off", 3, None, "")
    facts = stage.select_facts(
        action,
        pool,
        make_context(snap, FakeAcquirer({}), budgets(), DEFAULT_LIMITS, None),
    )
    _, _, notes = stage.columns_of(pool, cut, facts)
    assert "(the reply was cut off)" in notes[0][2]


def test_an_action_whose_selection_fails_keeps_its_action_and_its_selection():
    snap = snap_of_run()
    action = snap.control_actions[0]
    ctx = make_context(snap, FakeAcquirer({}), budgets(0), DEFAULT_LIMITS, None)
    analysis = asyncio.run(stage.analyse(snap, action, ctx))
    assert analysis.action == action
    assert analysis.select is not None and not analysis.select.answered
    assert analysis.judge is None
