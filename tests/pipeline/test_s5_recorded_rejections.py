"""Replies that stage 5 rejected, in the shapes of a first live run and edited to
the current reply schema."""

import json
from pathlib import Path

import pytest

from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.validators.s5 import (
    LABEL_RULE,
    UNREFINED_RULE,
    Slice,
    check_output,
    consolidate,
    repair,
)

RECORDED = json.loads(
    (Path(__file__).parent / "data" / "s5_rejected_replies.json").read_text()
)


def recorded(uca: str, index: int) -> tuple[Slice, Stage5UcaOutput]:
    case = RECORDED[uca]
    reply = Stage5UcaOutput.model_validate_json(case["replies"][index])
    return Slice.model_validate(case["slice"]), reply


def accepted(sl, reply):
    repaired, notes = repair(sl, reply)
    return check_output(sl, repaired), repaired, notes


@pytest.mark.parametrize("index", [0, 1, 2])
def test_uca_11_replies_are_accepted(index):
    # Before: requirements citing an open scenario, and labelled ids such as
    # "E-2 assistant (as an LLM that processes", rejected all three attempts.
    problems, _, _ = accepted(*recorded("UCA-11", index))
    # A scenario without a vulnerability is a later rule; the stage repairs it.
    assert not [p for p in problems if "without a vulnerability_ref" not in p]


def test_a_labelled_reply_is_rejected_without_the_repair():
    sl, reply = recorded("UCA-11", 2)
    assert any("actors.entity_ref" in p for p in check_output(sl, reply))


def test_labelled_entity_refs_are_cut_and_each_is_noted():
    sl, reply = recorded("UCA-11", 2)
    _, repaired, notes = accepted(sl, reply)
    assert {a.entity_ref for a in repaired.actors} == {"E-8", "E-2", "E-5"}
    labelled = [m for rule, m in notes if rule == LABEL_RULE]
    assert any(
        "actors.entity_ref" in m and "E-8 email sender (external sender to the" in m
        for m in labelled
    )
    assert all(" as E-" in m for m in labelled)


def test_requirements_keep_only_refined_scenarios_and_say_so():
    sl, reply = recorded("UCA-11", 1)
    _, repaired, notes = accepted(sl, reply)
    kept = consolidate(repaired, 0.85, 0.9)
    refined = {s.temp_id for s in kept.loss_scenarios if s.status == "refined"}
    assert kept.requirements
    assert all(set(r.loss_scenario_refs) <= refined for r in kept.requirements)
    unrefined = [m for rule, m in notes if rule == UNREFINED_RULE]
    assert len(unrefined) == len(reply.requirements) - len(repaired.requirements)
    assert all("(open:" in m for m in unrefined)


def test_adversarial_factors_without_assumptions_are_told_what_to_add():
    sl, reply = recorded("UCA-15", 0)
    (problem,) = check_output(sl, repair(sl, reply)[0])
    assert "add an adversary_assumptions entry" in problem and "f5, f8" in problem


@pytest.mark.parametrize(
    ("index", "expected"),
    [(1, "actors.entity_ref: names no such id: CA-4"), (2, "adv1")],
)
def test_uca_15_replies_that_stay_wrong_are_still_rejected(index, expected):
    sl, reply = recorded("UCA-15", index)
    assert any(expected in p for p in check_output(sl, repair(sl, reply)[0]))
