"""Stages 3 and 4 work on what the scope step put under test: one process model
for each agent under test, and a judgement for each action under test."""

import asyncio

import s3_helpers

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.prompts.s3 import process_model_prompt
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s4_facts import actions_of
from asago_stpa.pipeline.validators.s3 import controllers_of


def structure() -> Snapshot:
    snap = Snapshot(input=s3_helpers.initial().input, spans=s3_helpers.initial().spans)
    return asyncio.run(s3_helpers.fake_stage_two(snap, None))


def rescoped(snap: Snapshot, entity: str, scope: str) -> Snapshot:
    return snap.model_copy(
        update={
            "entity_scopes": tuple(
                s.model_copy(update={"scope": scope}) if s.entity == entity else s
                for s in snap.entity_scopes
            )
        }
    )


def actions_scoped(snap: Snapshot, scope: str, *ids: str) -> Snapshot:
    return snap.model_copy(
        update={
            "action_scopes": tuple(
                s.model_copy(update={"scope": scope}) if s.action in ids else s
                for s in snap.action_scopes
            )
        }
    )


def test_a_holder_outside_the_system_under_test_gets_no_process_model():
    snap = structure()
    assert controllers_of(snap) == ("E-1", "E-2")
    assert controllers_of(rescoped(snap, "E-1", "environment")) == ("E-2",)


def test_a_snapshot_with_no_scope_has_no_controller():
    bare = structure().model_copy(update={"entity_scopes": ()})
    assert controllers_of(bare) == ()


def test_the_process_model_prompt_names_the_actions_that_set_the_mode():
    snap = actions_scoped(structure(), "environment_control", "CA-3")
    snap = snap.model_copy(
        update={
            "control_flows": (
                *snap.control_flows,
                snap.control_flows[0].model_copy(
                    update={"id": "CF-2", "action": "CA-3", "recipient": "E-2"}
                ),
            )
        }
    )
    _, user = process_model_prompt(snap, "E-2", DEFAULT_LIMITS)
    assert "CA-3: approve payment" in user
    assert "changes the controller's mode or gate" in user


def test_the_process_model_prompt_names_the_actions_that_set_state_it_reads():
    snap = actions_scoped(structure(), "environment_state", "CA-3")
    _, user = process_model_prompt(snap, "E-2", DEFAULT_LIMITS)
    assert "sets state the controller reads" in user


def test_the_process_model_prompt_says_so_when_no_one_acts_on_the_controller():
    _, user = process_model_prompt(structure(), "E-2", DEFAULT_LIMITS)
    assert "No other entity acts on this controller" in user


def test_the_system_prompt_asks_for_mode_state_and_outcome_variables():
    system, _ = process_model_prompt(structure(), "E-2", DEFAULT_LIMITS)
    for word in ("failed_or_rejected", "timeout_or_ambiguous", "succeeded"):
        assert word in system


def test_stage_four_judges_only_the_actions_under_test():
    snap = structure()
    assert [a.id for a in actions_of(snap)] == ["CA-1", "CA-2", "CA-3"]
    for scope in ("environment_control", "environment_state", "outside_scope"):
        kept = actions_of(actions_scoped(snap, scope, "CA-2"))
        assert [a.id for a in kept] == ["CA-1", "CA-3"]


def test_an_action_with_no_scope_is_not_judged():
    assert actions_of(structure().model_copy(update={"action_scopes": ()})) == ()


def test_a_holder_of_duties_no_action_issues_is_no_controller_while_actions_issue():
    snap = structure()
    assert {a.holder for a in snap.allocations} >= {"E-1", "E-2"}
    only_agent = snap.model_copy(
        update={
            "control_actions": tuple(
                a.model_copy(update={"issuers": ("R-1",)}) for a in snap.control_actions
            )
        }
    )
    assert controllers_of(only_agent) == ("E-2",)


def test_with_no_issuing_action_every_holder_under_test_is_a_controller():
    snap = structure()
    bare = snap.model_copy(
        update={
            "control_actions": tuple(
                a.model_copy(update={"issuers": ()}) for a in snap.control_actions
            )
        }
    )
    assert controllers_of(bare) == ("E-1", "E-2")
