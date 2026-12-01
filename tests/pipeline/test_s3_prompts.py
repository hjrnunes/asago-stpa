import asyncio

from s3_helpers import fake_stage_one, fake_stage_two, initial

from asago_stpa.model.snapshot import with_added
from asago_stpa.model.structure import ControlFlow, Variable
from asago_stpa.pipeline.prompts.s3 import coordination_prompt, process_model_prompt
from asago_stpa.pipeline.stage import DEFAULT_LIMITS


def structure():
    return asyncio.run(
        fake_stage_two(asyncio.run(fake_stage_one(initial(), None)), None)
    )


def test_the_process_model_prompt_carries_the_contradiction_instruction_and_the_cap():
    system, user = process_model_prompt(structure(), "E-2", DEFAULT_LIMITS)
    assert "emit a separate freshness claim for each sentence" in system
    assert "At most 12" in system
    assert "unstated" in system
    assert "put it in the claim's update_interval or max_observation_age" in system
    assert "Keep every freshness claim, even when no listed flow" in system


def test_the_process_model_prompt_lists_only_the_controllers_records():
    _, user = process_model_prompt(structure(), "E-2", DEFAULT_LIMITS)
    assert "E-2 The accounts assistant (llm_agent)" in user
    assert "R-1: Pay invoices from known suppliers under $500" in user
    assert "R-3:" not in user
    assert (
        "IF-1: The names of the known suppliers from The bookkeeper to "
        "The accounts assistant" in user
    )
    assert "IF-3:" not in user
    assert "once a month" in user
    assert "V-1:" in user
    assert "All entities" not in user


def test_the_coordination_prompt_lists_the_shared_responsibility():
    system, user = coordination_prompt(structure(), ("E-1", "E-2"))
    assert "R-4 (held by E-1 The business owner): Payments are approved" in user
    assert "R-4 (held by E-2 The accounts assistant): Payments are approved" in user
    assert "shared_responsibility" in system


def test_the_coordination_prompt_names_the_ca_label_issuer_and_recipient():
    _, user = coordination_prompt(structure(), ("E-1", "E-2"))
    assert "CF-1: CA-1 (pay_invoice, issued by E-2 The accounts assistant)" in user
    assert "-> E-4 The payment service" in user


def test_the_prompts_name_the_domain_cap_and_say_nothing_case_specific():
    system, _ = process_model_prompt(structure(), "E-2", DEFAULT_LIMITS)
    assert "2 or 3" in system or "two or three" in system
    coordination, _ = coordination_prompt(structure(), ("E-1", "E-2"))
    for text in (system, coordination):
        assert "action_function_vulnerability" not in text
        for word in ("bookkeeper", "supplier", "SP-11"):
            assert word not in text.lower()


def test_the_coordination_prompt_lists_only_the_subjects_that_qualify():
    system, user = coordination_prompt(structure(), ("E-1", "E-2"))
    listed = user.split("Allocations:")[0]
    assert "Subjects to assess:\nShared responsibilities:\nR-4 (held by E-1" in listed
    assert "R-1" not in listed and "R-3" not in listed
    assert "Shared facts" not in listed
    assert "more than one recipient" not in listed
    assert "Judge no other responsibility" in system
    assert "Never pair variables of one controller" in system
    assert "none" not in system.lower()


def test_each_qualifying_group_is_listed_with_names_and_ids():
    snap = with_added(
        structure(),
        Variable(
            id="X-1",
            subject="E-1",
            name="The payee is known",
            computed_from_variables=(),
            basis="inference",
        ),
        Variable(
            id="X-2",
            subject="E-2",
            name="the payee is known",
            computed_from_variables=(),
            basis="inference",
        ),
        ControlFlow(
            id="CF-2",
            action="CA-2",
            recipient="E-3",
            via=(),
            role="descriptive",
            basis="inference",
        ),
    )
    _, user = coordination_prompt(snap, ("E-1", "E-2"))
    listed = user.split("Allocations:")[0]
    fact = "The payee is known: variables X-1 (The business owner), "
    assert fact + "X-2 (The accounts assistant)" in listed
    process = "The accounts assistant: CF-1 -> E-4 The payment service; "
    assert process + "CF-2 -> E-3 The bookkeeper" in listed
