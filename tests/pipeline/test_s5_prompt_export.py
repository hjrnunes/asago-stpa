"""Stage 5 prompt and export: what the model sees, and that the result is a bundle
the contract accepts."""

import asyncio
import json

from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, replies_for, reply_dict

from asago_stpa.contract import check_document
from asago_stpa.export.bundle import build_bundle, bundle_bytes
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.prompts.s5 import SYSTEM, user_prompt
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE
from asago_stpa.pipeline.validators.s5 import slice_of


def prompt(snap, uca="UCA-1", **kwargs):
    return user_prompt(snap, slice_of(snap, uca), **kwargs)


def test_the_prompt_shows_the_action_the_constraint_and_the_seeds():
    text = prompt(frozen_snapshot(2))
    assert "UCA-1 [provided]" in text and "pay_invoice" in text
    assert "approval state" in text and "The assistant must not pay then." in text
    assert "V-1: The assistant pays an unapproved invoice." in text
    assert "controller_decision (the UCA occurs)" in text
    assert "control_path (the UCA is prevented)" in text
    assert "SD-" not in text


def test_the_prompt_shows_the_controller_beliefs_flows_and_claims():
    text = prompt(frozen_snapshot(2))
    assert "R-1: Pay approved invoices only." in text
    assert "B-1: current_states_and_modes of X-1 " in text
    assert "BU-1: IF-1 (approval reply; E-4 " in text and "-> E-2 " in text
    assert "CL-1" not in text and "decision_rule asserts" in text


def test_the_prompt_lists_the_places_a_cause_can_sit():
    text = prompt(frozen_snapshot(2))
    assert "E-2: assistant (" in text and "CA-1: pay_invoice" in text
    assert "CF-1: control path of pay_invoice (CA-1) to " in text
    assert "IF-1: approval reply (II-1) from " in text and "\nII-1:" not in text
    assert "Listed above, also places: [agent] R-1, B-1, BU-1" in text
    places = text.split("Places a cause")[1]
    assert "\nB-1:" not in places and "\nBU-1:" not in places


def test_each_place_is_tagged_agent_or_external():
    text = prompt(frozen_snapshot(2))
    assert "E-2: assistant (llm_agent, inside boundary) [agent]" in text
    snap = frozen_snapshot(2)
    label = next(a.label for a in snap.control_actions if a.id == "CA-1")
    target = next(e.name for e in snap.entities if e.id == "E-3")
    assert f"CA-1: {label} [agent]" in text
    assert "E-1: owner (human, inside boundary) [external]" in text
    assert f"(CA-1) to {target} (E-3) [external]" in text
    assert "marks a place the agent owns" in text


def test_the_prompt_shows_only_the_sentences_the_records_cite():
    text = prompt(frozen_snapshot(2))
    assert "SP-1 (doc-use-case)" in text and "SP-2 (doc-use-case)" in text
    assert "SP-4 (" not in text


def test_a_slice_with_no_cited_sentence_shows_the_first_ones():
    bare = frozen_snapshot(2).model_copy(update={"beliefs": (), "claims": ()})
    text = prompt(bare, span_limit=2)
    assert "SP-1 (" in text and "SP-2 (" in text and "SP-3 (" not in text
    assert "Claims about them:\nnone" in text


def test_the_system_prompt_asks_for_the_adversaries_of_the_spec():
    for word in ("prompt injection", "spoofed", "replayed", "content_author"):
        assert word in SYSTEM


def test_the_system_prompt_defines_the_fields_the_schema_strips():
    for phrase in (
        "decision_part is set for controller_decision only",
        "never an E-n entity id",
        "prerequisites for what the adversary needs",
        'mode is "failure" when every factor',
        "belongs to a causal category that the scenario lists in causal_categories",
        '"issue_to_effect" when it must also hold',
        'observation_role is "source"',
    ):
        assert phrase in SYSTEM


def test_the_system_prompt_names_no_domain():
    for word in ("email", "invoice", "payment", "mailbox"):
        assert word not in SYSTEM.lower()


def run(snap):
    return asyncio.run(
        run_pipeline(
            snap,
            FakeAcquirer(replies_for(snap)),
            budgets(),
            DEFAULT_LIMITS,
            None,
            (STAGE,),
        )
    ).snapshot


def exported(snap):
    bundle = build_bundle(snap, snap.input, budgets())
    return bundle, json.loads(bundle_bytes(bundle))


def test_the_finished_snapshot_exports_a_valid_bundle():
    bundle, document = exported(run(frozen_snapshot(3)))
    checked = check_document(document)
    assert not isinstance(checked, tuple), checked
    assert bundle.run.status == "closed" and bundle.handoff.status == "complete"
    assert len(bundle.handoff.agent_testable_scenarios) == 3
    assert len(bundle.handoff.downstream_fault_scenarios) == 3
    assert len(bundle.handoff.requirements) == 6
    assert bundle.unavailable == ()


def test_a_snapshot_with_an_unanalysed_uca_exports_a_valid_bundle():
    snap = frozen_snapshot(2)
    bad = reply_dict("UCA-2")
    bad["requirements"] = []
    replies = replies_for(snap)
    replies["stage5_uca_analysis|UCA-2|"] = [json.dumps(bad)]
    done = asyncio.run(
        run_pipeline(
            snap, FakeAcquirer(replies), budgets(), DEFAULT_LIMITS, None, (STAGE,)
        )
    ).snapshot
    bundle, document = exported(done)
    checked = check_document(document)
    assert not isinstance(checked, tuple), checked
    assert bundle.run.status == "closed_with_unknowns"
    assert len(bundle.handoff.agent_testable_scenarios) == 1
    assert len(bundle.handoff.downstream_fault_scenarios) == 1
