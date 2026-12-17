"""Untrusted content on the information path, and factors that say nothing."""

import asyncio
import json

import pytest
from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, replies_for, reply_dict, reply_json

from asago_stpa.model.snapshot import get
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.prompts.s5 import SYSTEM, user_prompt
from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE
from asago_stpa.pipeline.validators.s5 import (
    check_output,
    injection_notes,
    slice_of,
    untrusted_flows,
)

KEY = "stage5_uca_analysis|{}|"
BLOCK = "Content the controller reads that an outsider can write"


def inside(snap):
    """The same snapshot with the mail system inside the boundary."""
    mail = get(snap, "E-4")
    entities = tuple(
        mail.model_copy(update={"in_boundary": True}) if e.id == "E-4" else e
        for e in snap.entities
    )
    return snap.model_copy(update={"entities": entities})


def run(acquirer, snap):
    return asyncio.run(
        run_pipeline(snap, acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,))
    )


def reply(**edit) -> Stage5UcaOutput:
    data = reply_dict("UCA-1")
    for path, value in edit.items():
        head, _, field = path.partition("__")
        data[head][0][field] = value
    return Stage5UcaOutput.model_validate(data)


# Untrusted content.


def test_the_flow_from_outside_the_boundary_is_untrusted():
    snap = frozen_snapshot(1)
    assert [f.id for f in untrusted_flows(snap, get(snap, "UCA-1"))] == ["IF-1"]
    assert {"IF-1", "II-1", "E-4"} <= slice_of(snap, "UCA-1").untrusted


def test_nothing_is_untrusted_when_every_source_is_inside():
    snap = inside(frozen_snapshot(1))
    assert untrusted_flows(snap, get(snap, "UCA-1")) == ()
    assert slice_of(snap, "UCA-1").untrusted == frozenset()


def test_the_prompt_lists_the_untrusted_flows_and_asks_for_an_injection_factor():
    snap = frozen_snapshot(1)
    text = user_prompt(snap, slice_of(snap, "UCA-1"))
    assert BLOCK in text and "IF-1: approval reply" in text
    assert "inject" in SYSTEM and "a document" in text


def test_the_prompt_has_no_untrusted_block_when_nothing_is_untrusted():
    snap = inside(frozen_snapshot(1))
    assert BLOCK not in user_prompt(snap, slice_of(snap, "UCA-1"))


def test_an_injection_at_the_untrusted_flow_is_modelled():
    sl = slice_of(frozen_snapshot(1), "UCA-1")
    assert injection_notes(sl, reply()) == ()


@pytest.mark.parametrize(
    "edit",
    [
        {"adversary_assumptions__verbs": ["impersonate"]},
        {"adversary_assumptions__locus_ref": "E-1"},
        {"causal_factors__origin": "agent_flaw"},
    ],
)
def test_a_reply_without_an_injection_is_noted(edit):
    sl = slice_of(frozen_snapshot(1), "UCA-1")
    data = reply_dict("UCA-1")
    for path, value in edit.items():
        head, _, field = path.partition("__")
        index = 1 if head == "causal_factors" else 0
        data[head][index][field] = value
        if head == "causal_factors":
            data[head][index]["adversary_ref"] = None
    ((rule, message),) = injection_notes(sl, Stage5UcaOutput.model_validate(data))
    assert rule == "scenarios.injection_unmodelled" and "IF-1" in message


def test_no_note_when_nothing_is_untrusted():
    sl = slice_of(inside(frozen_snapshot(1)), "UCA-1")
    assert injection_notes(sl, reply(adversary_assumptions__verbs=["read"])) == ()


def test_the_stage_records_a_finding_for_a_missing_injection():
    data = reply_dict("UCA-1")
    data["adversary_assumptions"][0]["verbs"] = ["impersonate"]
    snap = run(
        FakeAcquirer({KEY.format("UCA-1"): [json.dumps(data)]}), frozen_snapshot(1)
    ).snapshot
    (finding,) = [
        f for f in snap.findings if f.rule == "scenarios.injection_unmodelled"
    ]
    assert finding.subjects == ("UCA-1",) and finding.kind == "coverage_gap"
    assert "IF-1" in finding.message


def test_the_stage_records_none_when_the_injection_is_modelled():
    snap = run(FakeAcquirer(replies_for(frozen_snapshot())), frozen_snapshot()).snapshot
    assert [
        f for f in snap.findings if f.rule == "scenarios.injection_unmodelled"
    ] == []


# Factors that say nothing.

SOUND = [
    "The owner believes the claimed sender identity is verified although the "
    "payment request origin is not verified.",
    "The payment service does not act on the query and returns no recorded "
    "outcome for the submitted payment.",
    "The owner receives the genuine, current approval request email but neglects "
    "to reply to approve or refuse the payment.",
    "An outside sender mails a reply that looks like the owner's approval.",
]

EMPTY = ["", ",", ".", "  ", "It is.", "yes, yes"]

RESTATED = [
    "The assistant pays an invoice when X-1 is no.",
    "The assistant pays an invoice.",
    "The constraint is violated by the unsafe control action.",
    "the assistant pays invoices when X-1 is no",
]


def problems(explanation):
    sl = slice_of(frozen_snapshot(1), "UCA-1")
    return check_output(sl, reply(causal_factors__explanation=explanation))


@pytest.mark.parametrize("text", SOUND)
def test_a_factor_that_gives_a_cause_is_accepted(text):
    assert problems(text) == ()


@pytest.mark.parametrize("text", EMPTY + RESTATED)
def test_a_factor_that_says_nothing_is_rejected_and_named(text):
    (problem,) = problems(text)
    assert "only restates the UCA" in problem and "f1" in problem


def test_the_correction_reaches_the_model_and_the_second_reply_is_taken():
    bad = reply_dict("UCA-1")
    bad["causal_factors"][0]["explanation"] = ","
    replies = replies_for(frozen_snapshot(1))
    replies[KEY.format("UCA-1")] = [json.dumps(bad), reply_json("UCA-1")]
    acquirer = FakeAcquirer(replies)
    snap = run(acquirer, frozen_snapshot(1)).snapshot
    assert len(acquirer.requests) == 2
    assert "only restates the UCA" in acquirer.requests[1].user
    assert snap.questions[0].status == "answered"
