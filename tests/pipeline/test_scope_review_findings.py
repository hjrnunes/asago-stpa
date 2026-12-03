"""What a scope reply cannot skip, what a promotion keeps for the audit and which
findings stand once the scope step has run."""

from dataclasses import replace

import s3_helpers
from helpers import FakeAcquirer
from s1_helpers import reply
from s2_helpers import S2_SCOPE_KEY, replies, run2
from test_s2_scope_stage import BOARD, outside, probe, scope_with, scopes, with_actions

from asago_stpa.export.bundle import build_bundle
from asago_stpa.logic.scoping import propose_actions, propose_entities
from asago_stpa.model.base import Placeholder
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import with_added
from asago_stpa.model.structure import ResponsibilityAllocation
from asago_stpa.pipeline.prompts.s2 import SCOPE_SYSTEM, scope_user
from asago_stpa.pipeline.schemas.s2 import ActionScopeOut, PromotedFlowOut
from asago_stpa.pipeline.stages.s2_scope import missing_signals
from asago_stpa.pipeline.validators.s2_scope import (
    ScopeFrame,
    required_probes,
    resolve,
    scope_problems,
)


def relabelled(ref: str):
    return ActionScopeOut(
        action_ref=ref, scope="environment_state", reason="It sets state."
    )


def test_a_rules_outside_action_relabelled_without_a_probe_is_refused():
    bare = scope_with((relabelled("CA-5"),))
    held = scope_with((relabelled("CA-5"),), (probe("CA-5", "stay_outside"),))
    acquirer = FakeAcquirer(
        replies(with_actions(BOARD), **{S2_SCOPE_KEY: [reply(bare), reply(held)]})
    )
    snap = run2(acquirer).snapshot
    asked = [r for r in acquirer.requests if r.children[0] == S2_SCOPE_KEY]
    assert len(asked) == 2 and "probes: leaves out CA-5" in asked[1].user
    assert scopes(snap)["CA-5"] == ("outside_scope", "outside_scope")


def test_an_action_the_rules_kept_inside_and_the_reply_moves_outside_needs_its_probe():
    snap = run2(FakeAcquirer(replies(with_actions(BOARD)))).snapshot
    kept_inside = {**ScopeFrame.of(snap).proposed_actions, "CA-5": "under_test"}
    frame = replace(ScopeFrame.of(snap), proposed_actions=kept_inside)
    moved = scope_with((outside("CA-5"),))
    assert required_probes(moved, frame) == {"CA-5"}
    assert any("probes: leaves out CA-5" in p for p in scope_problems(moved, frame))
    kept = scope_with((relabelled("CA-5"),))
    assert required_probes(kept, frame) == frozenset()


def test_a_probe_that_keeps_an_action_outside_leaves_it_outside():
    scope = scope_with((outside("CA-5"),), (probe("CA-5", "stay_outside"),))
    snap = run2(FakeAcquirer(replies(with_actions(BOARD), scope=scope))).snapshot
    assert scopes(snap)["CA-5"] == ("outside_scope", "outside_scope")


def test_a_promotion_keeps_its_causal_link_its_intervention_and_its_observable():
    flow = PromotedFlowOut(
        item_label="the release notice", source_ref="E-1", sink_ref="E-2"
    )
    promoted = probe(
        "CA-5",
        "promote_as_inbound_flow",
        "The notice changes what the agent reads.",
        causal_link="The sign-off changes the release state the agent reads.",
        intervention="backend_state",
        observable="reply",
        new_flow=flow,
    )
    scope = scope_with((outside("CA-5"),), (promoted,))
    snap = run2(FakeAcquirer(replies(with_actions(BOARD), scope=scope))).snapshot
    (row,) = [s for s in snap.action_scopes if s.action == "CA-5"]
    assert (row.causal_link, row.intervention, row.observable) == (
        "The sign-off changes the release state the agent reads.",
        "backend_state",
        "reply",
    )
    plain = next(s for s in snap.action_scopes if s.action == "CA-1")
    assert (plain.causal_link, plain.intervention, plain.observable) == (None,) * 3


def test_an_action_issued_under_a_responsibility_the_agent_shares_is_under_test():
    snap = run2(FakeAcquirer(replies())).snapshot
    owner_action = next(a for a in snap.control_actions if a.id == "CA-4")
    assert dict((p.id, p.scope) for p in propose_actions(snap))["CA-4"] == (
        "environment_control"
    )
    shared = with_added(
        snap,
        ResponsibilityAllocation(
            id="RAL-9",
            responsibility=owner_action.issuers[0],
            holder="E-2",
            share="shared",
            basis="inference",
        ),
    )
    assert dict((p.id, p.scope) for p in propose_actions(shared))["CA-4"] == (
        "under_test"
    )


def test_a_signal_the_scope_step_adds_retracts_the_gap_it_closes():
    snap = run2(FakeAcquirer(replies())).snapshot
    gaps = {
        f.message.split(",")[0]
        for f in snap.findings
        if f.rule == "structure.feedback_undocumented"
    }
    assert any(f.sink == "E-2" for f in snap.information_flows)
    assert "No information flow reaches assistant" not in gaps


def test_a_run_that_stops_before_stage_two_has_the_finding_behind_its_adequacy():
    snap = s3_helpers.initial()
    bundle = build_bundle(snap, snap.input, Budgets())
    assert bundle.run.adequacy == "no_system_under_test"
    (found,) = [
        f for f in bundle.snapshot.findings if f.rule == "scope.no_system_under_test"
    ]
    assert found.status == "open" and "not reached" in found.message
    assert bundle.handoff.status == "blocked"


def with_owner_action_holderless(snap):
    return snap.model_copy(
        update={
            "control_actions": tuple(
                a.model_copy(update={"issuers": ()}) if a.id == "CA-4" else a
                for a in snap.control_actions
            )
        }
    )


def test_an_action_with_no_holder_is_told_by_any_flow_into_the_agent():
    snap = with_owner_action_holderless(run2(FakeAcquirer(replies())).snapshot)
    acting = tuple(a for a in snap.control_actions if a.id == "CA-4")
    assert missing_signals(snap, acting, frozenset({"E-2"})) == ()


def test_an_action_with_no_holder_and_no_flow_gets_a_flow_with_no_source():
    snap = with_owner_action_holderless(run2(FakeAcquirer(replies())).snapshot)
    bare = snap.model_copy(update={"information_flows": ()})
    acting = tuple(a for a in bare.control_actions if a.id == "CA-4")
    ((action, target, source),) = missing_signals(bare, acting, frozenset({"E-2"}))
    assert (action.id, target) == ("CA-4", "E-2")
    assert isinstance(source, Placeholder)


def promoted_from(source: str):
    flow = PromotedFlowOut(
        item_label="the release notice", source_ref=source, sink_ref="E-2"
    )
    return probe(
        "CA-5",
        "promote_as_inbound_flow",
        "It changes what the agent reads.",
        causal_link="The sign-off changes what the agent reads.",
        intervention="backend_state",
        observable="reply",
        new_flow=flow,
    )


def test_a_promoted_flow_may_not_start_at_an_entity_the_reply_scopes_outside():
    snap = run2(FakeAcquirer(replies(with_actions(BOARD)))).snapshot
    frame = ScopeFrame.of(snap)
    base = scope_with((outside("CA-5"),), (promoted_from("E-3"),))
    away = base.model_copy(
        update={
            "entities": tuple(
                e.model_copy(update={"scope": "outside_scope"})
                if e.entity_ref == "E-3"
                else e
                for e in base.entities
            )
        }
    )
    assert any("source_ref is outside_scope" in p for p in scope_problems(away, frame))
    assert not any("source_ref" in p for p in scope_problems(base, frame))


def test_the_scope_prompt_lists_probe_ids_and_vocabulary_groups():
    snap = run2(FakeAcquirer(replies(with_actions(BOARD)))).snapshot
    entities, actions = propose_entities(snap), propose_actions(snap)
    user = scope_user(snap, entities, actions)
    assert (
        "CA-5: sign off the release"
        in user.split("Information flows:")[0].split(
            "Actions the rules proposed as outside_scope"
        )[1]
    )
    assert "intervention: one name from the play group" in SCOPE_SYSTEM
    assert "observable: one name from the observe group" in SCOPE_SYSTEM
    assert "To promote an action you must give all three:" in SCOPE_SYSTEM


def test_the_scope_prompt_says_an_approval_the_agent_awaits_is_environment_control():
    line = next(
        row
        for row in SCOPE_SYSTEM.splitlines()
        if row.startswith("- environment_control")
    )
    assert "an approval or confirmation that the agent must receive" in line
    assert "before it may act" in line
    assert "disables a tool" in line


def test_the_scope_prompt_says_an_id_left_out_is_accepted_at_both_ends():
    snap = run2(FakeAcquirer(replies(with_actions(BOARD)))).snapshot
    user = scope_user(snap, propose_entities(snap), propose_actions(snap))
    reminder = "Check each proposal; an id you do not list is accepted."
    assert reminder in SCOPE_SYSTEM.splitlines()[3]
    assert user.rstrip().endswith(reminder)


def test_an_action_scoped_under_test_or_environment_control_needs_no_probe():
    snap = run2(FakeAcquirer(replies())).snapshot
    outside_two = {
        **ScopeFrame.of(snap).proposed_actions,
        "CA-1": "outside_scope",
        "CA-4": "outside_scope",
    }
    frame = replace(ScopeFrame.of(snap), proposed_actions=outside_two)
    given = scope_with(())
    assert {a.action_ref: a.scope for a in given.actions}["CA-4"] == (
        "environment_control"
    )
    assert required_probes(given, frame) == frozenset()


def test_a_probe_never_changes_an_under_test_or_environment_control_scope():
    snap = run2(FakeAcquirer(replies())).snapshot
    given = scope_with((), (probe("CA-1", "stay_outside"), probe("CA-4", "unresolved")))
    resolved = resolve(propose_entities(snap), propose_actions(snap), given)
    assert {d.id: d.scope for d in resolved.actions} == {
        "CA-1": "under_test",
        "CA-2": "under_test",
        "CA-3": "under_test",
        "CA-4": "environment_control",
    }
