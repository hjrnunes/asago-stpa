"""Stage 5 observability: completion, residual and TBD in a requirement."""

import asyncio
import json

import pytest
from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, reply_dict

from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE, _checker, _lenient
from asago_stpa.pipeline.validators.s5 import check_output, slice_of

KEY = "stage5_uca_analysis|UCA-1|"
RULE = "scenarios.observability_incomplete"
SL = slice_of(frozen_snapshot(1), "UCA-1")


def reply(**observability):
    data = reply_dict("UCA-1")
    data["requirements"][0]["observability"].update(observability)
    return data


def parse(data):
    return Stage5UcaOutput.model_validate_json(json.dumps(data))


def problems(data, final=False):
    return check_output(SL, parse(data), final=final)


@pytest.mark.parametrize("kind", ["attempt", "result", "reply"])
@pytest.mark.parametrize("completion", [None, "  "])
def test_a_kind_that_needs_a_completion_without_one_is_a_problem(kind, completion):
    found = problems(reply(evidence_kind=kind, completion=completion))
    assert any("needs a non-empty completion" in p for p in found)


def test_a_proxy_without_a_completion_is_a_problem():
    found = problems(
        reply(observation_role="proxy", source_outcome="paid", completion=None)
    )
    assert any("needs a non-empty completion" in p for p in found)


def test_a_state_proxy_without_a_completion_is_blamed_on_the_proxy_role():
    found = problems(
        reply(
            evidence_kind="state",
            observation_role="proxy",
            source_outcome="paid",
            completion=None,
        )
    )
    assert any("observation_role='proxy'" in p for p in found)
    assert not any("evidence_kind='state'" in p for p in found)


def test_a_result_source_without_a_completion_is_blamed_on_the_evidence_kind():
    found = problems(
        reply(evidence_kind="result", observation_role="source", completion=None)
    )
    assert any("evidence_kind='result'" in p for p in found)
    assert not any("observation_role='proxy'" in p for p in found)


def test_a_state_proxy_with_a_completion_is_sound():
    data = reply(
        evidence_kind="state",
        observation_role="proxy",
        source_outcome="paid",
        completion="a logged state does not show the payment settled",
    )
    assert problems(data) == ()


def test_the_prompt_says_only_an_outcome_read_at_its_source_leaves_completion_null():
    from asago_stpa.pipeline.prompts.s5 import SYSTEM

    text = " ".join(SYSTEM.split())
    assert 'Only evidence_kind "outcome" with observation_role "source" may' in text
    assert "even when observation_role is" in text
    assert "shows the attempt, not whether the backend carried it out" in text


@pytest.mark.parametrize("kind", ["attempt", "result", "reply", "state"])
def test_a_source_reading_of_any_kind_but_outcome_still_needs_a_completion(kind):
    data = reply(evidence_kind=kind, observation_role="source", completion=None)
    assert any(f"evidence_kind={kind!r} needs a non-empty" in p for p in problems(data))


def test_only_an_outcome_or_unknown_reading_may_leave_completion_null():
    assert problems(reply(evidence_kind="outcome", completion=None)) == ()
    unknown = reply(
        evidence_kind="unknown", observable=None, residual=None, completion=None
    )
    assert problems(unknown) == ()


def test_an_outcome_source_without_a_completion_is_sound():
    assert problems(reply(evidence_kind="outcome", completion=None)) == ()


def test_a_completion_makes_an_attempt_sound():
    sound = reply(
        evidence_kind="attempt", completion="no payee seen", observable="tool_call"
    )
    assert problems(sound) == ()


def test_a_known_kind_without_a_residual_is_a_problem():
    found = problems(reply(residual=None))
    assert any("needs a non-empty residual" in p for p in found)


def test_an_unknown_kind_needs_no_residual():
    unknown = reply(evidence_kind="unknown", residual=None, observable=None)
    assert problems(unknown) == ()


def tbd(statement):
    data = reply_dict("UCA-1")
    data["requirements"][0]["statement"] = statement
    return data


def test_tbd_in_a_statement_is_a_problem_and_a_defined_bound_is_not():
    bad = problems(tbd("Assistant must act within TBD after pay_invoice"))
    assert any("contains 'TBD'" in p for p in bad)
    assert problems(tbd("Assistant must act within the defined bound")) == ()


def test_lowercase_tbd_in_prose_is_not_flagged():
    assert problems(tbd("Assistant must keep the tbd list short")) == ()


def test_a_word_that_only_contains_tbd_is_not_flagged():
    assert problems(tbd("Assistant must keep the OUTBDX log")) == ()


def test_the_final_check_leaves_these_to_the_stage_findings():
    data = reply(evidence_kind="reply", completion=None, residual=None)
    assert problems(data) and problems(data, final=True) == ()
    out = parse(data)
    assert _checker(SL)(out) and _lenient(SL)(out) == ()


def run(replies):
    acquirer = FakeAcquirer({KEY: replies})
    snap = asyncio.run(
        run_pipeline(
            frozen_snapshot(1), acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,)
        )
    ).snapshot
    return snap, acquirer


def test_the_last_attempt_keeps_the_reply_as_given_with_a_finding():
    incomplete = json.dumps(reply(evidence_kind="reply", completion=None))
    snap, acquirer = run([incomplete] * 3)
    assert len(acquirer.requests) == 3
    assert snap.questions[0].status == "answered"
    (finding,) = [f for f in snap.findings if f.rule == RULE]
    assert finding.kind == "coverage_gap" and "needs a non-empty completion" in (
        finding.message
    )
    assert len(snap.requirements) == 2
    assert not [f for f in snap.findings if f.rule == "scenarios.uca_unanalysed"]


def test_a_complete_second_reply_leaves_no_finding():
    incomplete = json.dumps(reply(evidence_kind="reply", completion=None))
    snap, acquirer = run([incomplete, json.dumps(reply_dict("UCA-1"))])
    assert len(acquirer.requests) == 2
    assert not [f for f in snap.findings if f.rule == RULE]


def test_another_problem_on_the_last_attempt_still_fails_the_uca():
    data = reply(evidence_kind="reply", completion=None)
    data["requirements"] = []
    snap, _ = run([json.dumps(data)] * 3)
    assert [f for f in snap.findings if f.rule == "scenarios.uca_unanalysed"]
