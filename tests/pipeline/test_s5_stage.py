"""Stage 5 end to end: the stage through the real runner with a fake acquirer."""

import asyncio
import json

import pytest
from helpers import FakeAcquirer, budgets
from s5_helpers import (
    frozen_snapshot,
    replies_for,
    reply_dict,
    reply_json,
    requirement,
    scenario,
    seeds_of,
)

from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE
from asago_stpa.pipeline.status import completed_stages, run_status_of

KEY = "stage5_uca_analysis|{}|"


def run(acquirer, snap=None):
    return asyncio.run(
        run_pipeline(
            snap or frozen_snapshot(),
            acquirer,
            budgets(),
            DEFAULT_LIMITS,
            None,
            (STAGE,),
        )
    )


def test_every_uca_gets_one_call_and_its_records():
    acquirer = FakeAcquirer(replies_for(frozen_snapshot()))
    result = run(acquirer)
    snap = result.snapshot
    assert result.stopped == "done" and completed_stages(snap) == frozenset({5})
    assert len(acquirer.requests) == 3
    asked = [q for q in snap.questions if q.key.action == "stage5_uca_analysis"]
    assert [q.status for q in asked] == ["answered"] * 3
    assert len(snap.causal_factors) == 12
    assert len(snap.loss_scenarios) == 6
    assert len(snap.requirements) == 6 and len(snap.observability) == 6
    assert len(snap.context_knowledge) == 3
    assert run_status_of(snap) == "closed"


def test_ids_follow_the_uca_order():
    snap = run(FakeAcquirer(replies_for(frozen_snapshot()))).snapshot
    by_seed = {f.seed: f.id for f in snap.causal_factors}
    assert by_seed["SD-1"] == "FAC-1"
    assert by_seed["SD-5"] == "FAC-5"
    assert by_seed["SD-9"] == "FAC-9"
    first = snap.loss_scenarios[0]
    assert first.id == "LS-1" and set(first.seeds) == {"SD-1", "SD-2"}


def test_each_record_cites_its_answer_and_its_uca():
    snap = run(FakeAcquirer(replies_for(frozen_snapshot()))).snapshot
    factor = snap.causal_factors[0]
    refs = {(r.kind, r.ref) for r in factor.derived_from}
    assert ("answer", "ANS-1") in refs and ("record", "UCA-1") in refs


def test_an_adversarial_factor_names_a_hypothetical_assumption():
    snap = run(FakeAcquirer(replies_for(frozen_snapshot()))).snapshot
    adversarial = [f for f in snap.causal_factors if f.origin == "adversarial"]
    assert len(adversarial) == 3
    assumption = snap.adversary_assumptions[0]
    assert adversarial[0].adversary == assumption.id
    assert assumption.hypothetical == assumption.uses
    assert assumption.supported_by == ()
    assert assumption.uses.verbs == frozenset({"inject", "impersonate"})


def test_the_actor_and_the_assumption_are_shared_across_ucas():
    snap = run(FakeAcquirer(replies_for(frozen_snapshot()))).snapshot
    assert len(snap.actors) == 1 and len(snap.adversary_assumptions) == 1
    assert {f.adversary for f in snap.causal_factors if f.adversary} == {"ADV-1"}


def test_the_context_knowledge_reads_the_chain_from_the_snapshot():
    snap = run(FakeAcquirer(replies_for(frozen_snapshot()))).snapshot
    first = snap.context_knowledge[0]
    assert (first.uca, first.variable) == ("UCA-1", "X-1")
    assert first.beliefs == ("B-1",) and first.flows == ("IF-1",)
    second = snap.context_knowledge[1]
    assert second.variable == "X-2" and second.beliefs == ()


def test_the_requirement_embeds_its_observability():
    reply = reply_dict("UCA-1")
    reply["requirements"][0]["observability"] = {
        "evidence_kind": "attempt",
        "observable": "tool_call",
        "observation_role": "proxy",
        "completion": "Whether the payment settled.",
        "source_outcome": "The payment process settled the transfer.",
        "residual": "Settlement is not seen.",
    }
    replies = replies_for(frozen_snapshot(1))
    replies[KEY.format("UCA-1")] = [json.dumps(reply)]
    snap = run(FakeAcquirer(replies), frozen_snapshot(1)).snapshot
    proxy = next(o for o in snap.observability if o.observation_role == "proxy")
    requirement = next(r for r in snap.requirements if r.id == proxy.requirement)
    assert "pays only" in requirement.statement
    assert proxy.source_outcome.startswith("The payment")
    assert {o.requirement for o in snap.observability} == {"REQ-1", "REQ-2"}


def test_a_correction_repairs_a_reply_that_names_no_such_locus():
    bad = reply_dict("UCA-1")
    bad["causal_factors"][0]["locus_ref"] = "E-99"
    replies = replies_for(frozen_snapshot(1))
    replies[KEY.format("UCA-1")] = [json.dumps(bad), reply_json("UCA-1")]
    acquirer = FakeAcquirer(replies)
    snap = run(acquirer, frozen_snapshot(1)).snapshot
    assert len(acquirer.requests) == 2
    assert (
        "E-99" in acquirer.requests[1].user and "rejected" in acquirer.requests[1].user
    )
    assert snap.questions[0].status == "answered" and snap.questions[0].attempts == 1


def test_a_uca_that_stays_invalid_is_unknown_and_the_others_go_on():
    replies = replies_for(frozen_snapshot())
    broken = reply_dict("UCA-2")
    broken["requirements"] = []
    replies[KEY.format("UCA-2")] = [json.dumps(broken)]
    acquirer = FakeAcquirer(replies)
    snap = run(acquirer).snapshot
    statuses = {q.key.subject: q.status for q in snap.questions}
    assert statuses == {"UCA-1": "answered", "UCA-2": "unknown", "UCA-3": "answered"}
    assert len(acquirer.requests) == 5
    (finding,) = snap.findings
    assert finding.rule == "scenarios.uca_unanalysed" and finding.subjects == ("UCA-2",)
    assert finding.kind == "coverage_gap" and finding.status == "open"
    assert {f.seed for f in snap.causal_factors}.isdisjoint(seeds_of("UCA-2").values())
    assert len(snap.requirements) == 4
    assert run_status_of(snap) == "closed_with_unknowns"


def test_the_bytes_do_not_depend_on_the_completion_order():
    snap = frozen_snapshot()
    keys = [KEY.format(u) for u in ("UCA-1", "UCA-2", "UCA-3")]
    forward = FakeAcquirer(
        replies_for(snap), dict(zip(keys, (0.0, 0.03, 0.06), strict=True))
    )
    backward = FakeAcquirer(
        replies_for(snap), dict(zip(keys, (0.06, 0.03, 0.0), strict=True))
    )
    one = run(forward).snapshot.model_dump_json()
    two = run(backward).snapshot.model_dump_json()
    assert one == two


def test_the_calls_run_together():
    snap = frozen_snapshot()
    keys = [KEY.format(u) for u in ("UCA-1", "UCA-2", "UCA-3")]
    acquirer = FakeAcquirer(replies_for(snap), dict.fromkeys(keys, 0.02))
    run(acquirer)
    assert acquirer.peak == 3


def test_the_prompt_holds_only_the_slice_of_its_uca():
    acquirer = FakeAcquirer(replies_for(frozen_snapshot()))
    run(acquirer)
    first = next(r for r in acquirer.requests if r.children[0] == KEY.format("UCA-1"))
    assert "controller_decision (the UCA occurs)" in first.user
    assert "SD-" not in first.user and "SD-" not in acquirer.requests[0].system
    assert "UCA-2" not in first.user and "B-1" in first.user and "IF-1" in first.user
    for word in ("prompt injection", "spoofed", "replay"):
        assert word in first.system


def test_no_uca_means_no_call_and_a_closed_stage():
    acquirer = FakeAcquirer({})
    result = run(acquirer, frozen_snapshot(0))
    assert acquirer.requests == [] and result.stopped == "done"
    assert result.snapshot.questions == ()


def test_the_eligibility_run_lists_what_the_handoff_offers():
    snap = run(FakeAcquirer(replies_for(frozen_snapshot()))).snapshot
    run_record = next(
        r for r in snap.deterministic_runs if r.action == "stage5_eligibility"
    )
    assert run_record.outcome == "produced"
    assert set(run_record.outputs) == {
        x.id for x in (*snap.loss_scenarios, *snap.requirements)
    }


@pytest.mark.parametrize("count", [1, 5])
def test_the_request_count_is_one_per_uca(count):
    snap = frozen_snapshot(count)
    acquirer = FakeAcquirer(replies_for(snap))
    result = run(acquirer, snap)
    assert result.requests == count + len(acquirer.risk_requests)


def findings_of(snap, rule):
    return [f for f in snap.findings if f.rule == rule]


def test_a_labelled_ref_is_read_as_its_id_and_recorded():
    reply = reply_dict("UCA-1")
    reply["causal_factors"][0]["locus_ref"] = "B-1 belief about X-1 (the controller)"
    replies = {KEY.format("UCA-1"): [json.dumps(reply)]}
    acquirer = FakeAcquirer(replies)
    snap = run(acquirer, frozen_snapshot(1)).snapshot
    assert len(acquirer.requests) == 1 and snap.questions[0].attempts == 0
    assert {f.locus for f in snap.causal_factors} == {"B-1", "IF-1", "CF-1", "E-3"}
    (finding,) = findings_of(snap, "reply.ref_label_stripped")
    assert finding.subjects == ("UCA-1",) and finding.kind == "review"
    assert "causal_factors.locus_ref" in finding.message
    assert "B-1 belief about X-1 (the controller)" in finding.message


def test_a_label_that_does_not_start_with_a_known_id_is_still_corrected():
    reply = reply_dict("UCA-1")
    reply["causal_factors"][0]["locus_ref"] = "E-99 mail system"
    replies = replies_for(frozen_snapshot(1))
    replies[KEY.format("UCA-1")] = [json.dumps(reply), reply_json("UCA-1")]
    acquirer = FakeAcquirer(replies)
    snap = run(acquirer, frozen_snapshot(1)).snapshot
    assert (
        len(acquirer.requests) == 2 and "E-99 mail system" in acquirer.requests[1].user
    )
    assert findings_of(snap, "reply.ref_label_stripped") == []


def test_a_requirement_for_an_open_scenario_is_dropped_with_a_finding():
    reply = reply_dict("UCA-1")
    reply["loss_scenarios"].append(
        scenario("s3", ["SD-1"], ["f1"], status="open", reason="not yet")
    )
    reply["requirements"].append(
        requirement("r3", ["s3"], "Hold payment until the approval is checked.")
    )
    reply["requirements"][0]["loss_scenario_refs"] = ["s1", "s3"]
    replies = {KEY.format("UCA-1"): [json.dumps(reply)]}
    snap = run(FakeAcquirer(replies), frozen_snapshot(1)).snapshot
    assert len(snap.requirements) == 2
    dropped, trimmed = sorted(
        findings_of(snap, "scenarios.requirement_unrefined"), key=lambda f: f.message
    )
    assert dropped.kind == "coverage_gap" and dropped.subjects == ("UCA-1",)
    assert "Hold payment until the approval is checked." in dropped.message
    assert (
        "s3 (open: not yet)" in dropped.message and "it is not kept" in dropped.message
    )
    assert "left out" in trimmed.message or "left out" in dropped.message


def test_a_run_without_repairs_writes_no_repair_findings():
    snap = run(FakeAcquirer(replies_for(frozen_snapshot()))).snapshot
    assert findings_of(snap, "reply.ref_label_stripped") == []
    assert findings_of(snap, "scenarios.requirement_unrefined") == []
