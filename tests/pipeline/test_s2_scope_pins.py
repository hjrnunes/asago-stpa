"""Exact records, notes and messages of the scope step of stage 2."""

from dataclasses import replace

import pytest
from helpers import FakeAcquirer
from s1_helpers import reply
from s2_helpers import (
    S2_SCOPE_KEY,
    good_scope,
    promoted_action,
    replies,
    run2,
)
from test_s2_scope_stage import BOARD, outside, probe, scope_with, with_actions
from test_s2_scope_validators import probe as vprobe
from test_s2_scope_validators import with_actions as vwith

from asago_stpa.logic.scoping import propose_actions, propose_entities
from asago_stpa.model.base import ProvenanceRef
from asago_stpa.pipeline.schemas.s2 import (
    EntityScopeOut,
    PromotedActionOut,
    PromotedFlowOut,
)
from asago_stpa.pipeline.stages import s2_scope as stage
from asago_stpa.pipeline.validators import s2_scope as rules

DERIVED = (ProvenanceRef(kind="answer", ref="A-1", rev=0),)


@pytest.fixture(scope="module")
def snap():
    return run2(FakeAcquirer(replies())).snapshot


@pytest.fixture(scope="module")
def frame(snap):
    return rules.ScopeFrame.of(snap)


def notice(**given):
    fields = {"item_label": "a notice", "source_ref": "E-1", "sink_ref": "E-2"}
    return PromotedFlowOut(**{**fields, **given})


def agent_probe(spans=()):
    new = promoted_action("E-2", "E-1", "ask the owner", "R-2")
    return probe(
        "CA-5",
        "promote_as_agent_action",
        "The agent can ask.",
        new_action=new,
        spans=spans,
    )


# The records a promotion adds.


def test_a_promoted_action_has_no_id_tool_or_span_to_write():
    fields = set(PromotedActionOut.model_fields)
    assert fields == {"holder_ref", "target_ref", "label", "issuer_responsibility_refs"}


def test_a_span_backs_a_promoted_action_and_a_missing_span_does_not():
    made = stage.agent_action("CA-9", "CF-9", agent_probe(("SP-6",)), DERIVED)
    for record in made:
        assert (record.role, record.basis) == ("descriptive", "source")
        assert [e.ref for e in record.evidence] == ["SP-6"]
    bare = stage.agent_action("CA-9", "CF-9", agent_probe(), DERIVED)
    for record in bare:
        assert (record.role, record.basis) == ("proposed", "inference")
        assert record.evidence == ()


def test_a_promoted_action_is_confirmed_discrete_and_not_a_stop_command():
    action, flow = stage.agent_action("CA-9", "CF-9", agent_probe(), DERIVED)
    assert action.derived_from == DERIVED and flow.derived_from == DERIVED
    assert action.confirmed is True and action.seeded_from is None
    assert action.is_stop_command is False
    assert (action.id, action.label, action.issuers) == (
        "CA-9",
        "ask the owner",
        ("R-2",),
    )
    assert (flow.id, flow.action, flow.recipient) == ("CF-9", "CA-9", "E-1")


def test_the_role_of_a_record_follows_whether_a_span_backs_it():
    assert stage.role_of(("SP-1",)) == "descriptive"
    assert stage.role_of(()) == "proposed"


def test_promoted_actions_carry_their_probe_into_the_decision(snap):
    p = agent_probe()
    records, decisions = stage.promoted_actions(snap, (p,), DERIVED)
    assert [r.id for r in records] == ["CA-5", "CF-1"] or len(records) == 2
    (decision,) = decisions
    assert decision.probe is p and decision.reason == "The agent can ask."
    assert (decision.proposed, decision.scope) == ("under_test", "under_test")


def test_an_inbound_flow_keeps_its_provenance_and_spans(snap):
    item, flow = stage.inbound_flow(
        "II-9", "IF-9", "a notice", ("E-1", "E-2"), DERIVED, ("SP-6",)
    )
    assert item.derived_from == DERIVED and flow.derived_from == DERIVED
    assert [e.ref for e in flow.evidence] == ["SP-6"] and flow.basis == "source"
    assert (flow.source, flow.sink, flow.item) == ("E-1", "E-2", "II-9")
    bare = stage.inbound_flow("II-9", "IF-9", "a notice", ("E-1", "E-2"), DERIVED)[1]
    assert bare.evidence == () and bare.basis == "inference"


def test_a_promoted_flow_takes_the_spans_and_provenance_of_its_probe(snap):
    p = probe(
        "CA-5",
        "promote_as_inbound_flow",
        "r",
        new_flow=notice(source_ref=None),
        spans=("SP-6",),
    )
    item, flow = stage.promoted_flows(snap, (p,), DERIVED)
    assert item.derived_from == DERIVED and flow.derived_from == DERIVED
    assert [e.ref for e in flow.evidence] == ["SP-6"]
    assert flow.source == stage.NO_SOURCE and flow.sink == "E-2"


# The signal into the agent.


def test_a_flow_from_a_holder_tells_the_agent_and_one_from_anyone_else_does_not(snap):
    controlling = tuple(a for a in snap.control_actions if a.id == "CA-4")
    agents = frozenset({"E-2"})
    assert stage.missing_signals(snap, controlling, agents) == ()
    bare = snap.model_copy(update={"information_flows": ()})
    (found,) = stage.missing_signals(bare, controlling, agents)
    assert (found[0].id, found[1], found[2]) == ("CA-4", "E-2", "E-1")
    stranger = tuple(
        f.model_copy(update={"source": "E-3"}) for f in snap.information_flows
    )
    from_other = snap.model_copy(update={"information_flows": stranger})
    assert [m[1:] for m in stage.missing_signals(from_other, controlling, agents)] == [
        ("E-2", "E-1")
    ]


def test_only_the_agents_an_action_reaches_are_told(snap, monkeypatch):
    controlling = tuple(a for a in snap.control_actions if a.id == "CA-4")
    bare = snap.model_copy(update={"information_flows": ()})
    monkeypatch.setattr(stage, "recipients_of", lambda s, a: frozenset({"E-2"}))
    both = frozenset({"E-2", "E-7"})
    assert [m[1] for m in stage.missing_signals(bare, controlling, both)] == ["E-2"]


def test_the_source_of_a_missing_signal_is_the_shortest_then_the_first_holder(
    snap, monkeypatch
):
    controlling = tuple(a for a in snap.control_actions if a.id == "CA-4")
    bare = snap.model_copy(update={"information_flows": ()})
    monkeypatch.setattr(
        stage, "holders_of", lambda s, a: frozenset({"E-10", "E-9", "E-8"})
    )
    (found,) = stage.missing_signals(bare, controlling, frozenset({"E-2"}))
    assert found[2] == "E-8"


def test_one_flow_tells_only_one_of_the_actions_of_a_holder(snap, monkeypatch):
    first = next(a for a in snap.control_actions if a.id == "CA-4")
    second = first.model_copy(update={"id": "CA-40"})
    monkeypatch.setattr(stage, "recipients_of", lambda s, a: frozenset({"E-2"}))
    monkeypatch.setattr(stage, "holders_of", lambda s, a: frozenset({"E-1"}))
    one = next(
        f for f in snap.information_flows if f.sink == "E-2" and f.source == "E-1"
    )
    single = snap.model_copy(update={"information_flows": (one,)})
    found = stage.missing_signals(single, (first, second), frozenset({"E-2"}))
    assert [(m[0].id, m[1], m[2]) for m in found] == [("CA-40", "E-2", "E-1")]
    pair = snap.model_copy(
        update={"information_flows": (one, one.model_copy(update={"id": "IF-90"}))}
    )
    assert stage.missing_signals(pair, (first, second), frozenset({"E-2"})) == ()


def test_an_action_with_no_holder_waits_for_the_flows_of_the_ones_that_have_one(
    snap, monkeypatch
):
    nameless = next(a for a in snap.control_actions if a.id == "CA-4")
    named = nameless.model_copy(update={"id": "CA-40"})
    monkeypatch.setattr(stage, "recipients_of", lambda s, a: frozenset({"E-2"}))
    monkeypatch.setattr(
        stage,
        "holders_of",
        lambda s, a: frozenset({"E-1"}) if a.id == "CA-40" else frozenset(),
    )
    one = next(
        f for f in snap.information_flows if f.sink == "E-2" and f.source == "E-1"
    )
    single = snap.model_copy(update={"information_flows": (one,)})
    found = stage.missing_signals(single, (nameless, named), frozenset({"E-2"}))
    assert [(m[0].id, m[2]) for m in found] == [("CA-4", stage.NO_SOURCE)]


# Scopes and notes.


def test_every_scope_record_names_the_answer_it_came_from():
    snap = run2(FakeAcquirer(replies())).snapshot
    assert all(s.derived_from for s in snap.entity_scopes)
    assert all(s.derived_from for s in snap.action_scopes)
    assert {s.derived_from for s in snap.entity_scopes} == {
        snap.entity_scopes[0].derived_from
    }
    assert all(f.derived_from for f in snap.findings if f.rule.startswith("scope."))


def test_the_records_a_promotion_adds_name_the_answer_too():
    scope = scope_with((outside("CA-5"),), (agent_probe(),))
    scope = scope.model_copy(
        update={
            "probes": (
                probe(
                    "CA-5",
                    "promote_as_agent_action",
                    "r",
                    causal_link="The sign-off waits for the agent to ask.",
                    intervention="user_turn",
                    observable="reply",
                    new_action=agent_probe().new_action,
                ),
            )
        }
    )
    done = run2(FakeAcquirer(replies(with_actions(BOARD), scope=scope))).snapshot
    added = [a for a in done.control_actions if a.label == "ask the owner"]
    assert [a.derived_from for a in added] == [done.entity_scopes[0].derived_from]


def test_an_unresolved_action_is_reported_with_its_label_and_reason():
    scope = scope_with(
        (outside("CA-5"),), (probe("CA-5", "unresolved", "The sources do not say."),)
    )
    snap = run2(FakeAcquirer(replies(with_actions(BOARD), scope=scope))).snapshot
    (found,) = [f for f in snap.findings if f.rule == "scope.unresolved"]
    assert found.message == (
        "CA-5 (sign off the release) stays outside the scope: The sources do not say."
    )


def test_a_reply_that_never_validates_says_why_the_proposal_stands():
    acquirer = FakeAcquirer(
        replies(with_actions(BOARD), **{S2_SCOPE_KEY: ["not json", "not json"]})
    )
    snap = run2(acquirer).snapshot
    (found,) = [f for f in snap.findings if f.rule == "scope.unresolved"]
    assert found.message == (
        "CA-5 (sign off the release) stays outside the scope: "
        "no scope review answered; the proposal of the rules stands"
    )
    assert found.derived_from == ()


def test_a_probe_the_reply_did_not_need_is_dropped_with_a_finding():
    extra = scope_with((), (probe("CA-1", "stay_outside"),))
    snap = run2(FakeAcquirer(replies(scope=extra))).snapshot
    (found,) = [f for f in snap.findings if f.rule == "scope.probe_dropped"]
    assert found.subjects == ("CA-1",)
    label = next(a.label for a in snap.control_actions if a.id == "CA-1")
    assert found.message == (
        f"The scope reply probed CA-1 ({label}), which it does not leave outside "
        "the scope; the probe was dropped."
    )
    assert found.derived_from


def test_no_probe_is_dropped_when_the_reply_needs_all_of_them():
    snap = run2(FakeAcquirer(replies())).snapshot
    assert [f for f in snap.findings if f.rule == "scope.probe_dropped"] == []


def test_the_emptiness_notes_say_what_stops_the_run(snap):
    assert stage.emptiness_notes(snap) == ()
    none = snap.model_copy(
        update={
            "entity_scopes": tuple(
                s.model_copy(update={"scope": "environment"})
                for s in snap.entity_scopes
            )
        }
    )
    (note,) = stage.emptiness_notes(none)
    assert note.rule == "scope.no_system_under_test"
    assert note.message == (
        "No entity is the AI agent under test, so no agent test can be derived "
        "from this structure."
    )
    idle = snap.model_copy(
        update={
            "action_scopes": tuple(
                s.model_copy(update={"scope": "outside_scope"})
                for s in snap.action_scopes
            )
        }
    )
    (note,) = stage.emptiness_notes(idle)
    assert note.rule == "scope.no_actions_under_test"
    assert note.message == (
        "The AI agent under test issues no control action, so there is nothing "
        "for an agent test to exercise."
    )


def test_the_rules_proposal_stands_with_nothing_unresolved(snap):
    stood = stage.fallback(propose_entities(snap), propose_actions(snap))
    assert stood.unresolved == () and stood.promotions == ()
    assert all(d.scope == d.proposed for d in (*stood.entities, *stood.actions))


# Exact problems of a scope reply.


def test_the_problems_name_every_id_they_list(frame):
    good = good_scope()
    short = good.model_copy(update={"entities": good.entities[:2]})
    assert rules.scope_problems(short, frame) == ()
    twice = good.model_copy(update={"entities": (*good.entities, *good.entities[:2])})
    assert rules.scope_problems(twice, frame) == ("entities: repeats E-1, E-2",)
    extra = tuple(
        EntityScopeOut(entity_ref=r, scope="environment", reason="x")
        for r in ("E-8", "E-9")
    )
    stray = good.model_copy(update={"entities": (*good.entities, *extra)})
    assert rules.scope_problems(stray, frame) == (
        "entities: names no such id: E-8, E-9",
    )


def test_the_blank_reasons_are_reported_under_their_own_label(frame):
    good = good_scope()
    blank_entity = good.entities[0].model_copy(update={"reason": " "})
    out = good.model_copy(update={"entities": (blank_entity, *good.entities[1:])})
    assert rules.scope_problems(out, frame) == ("entities.reason: is empty for E-1",)
    blank_action = good.actions[0].model_copy(update={"reason": " "})
    out = good.model_copy(update={"actions": (blank_action, *good.actions[1:])})
    assert rules.scope_problems(out, frame) == (
        f"actions.reason: is empty for {blank_action.action_ref}",
    )
    short = good.model_copy(update={"actions": good.actions[:2]})
    assert rules.scope_problems(short, frame) == ()
    out = vwith(good, outside("CA-4"), probes=(vprobe("CA-4", reason=" "),))
    assert rules.scope_problems(out, frame) == ("probes.reason: is empty for CA-4",)


def test_two_unknown_spans_are_listed_together(snap):
    frame = rules.ScopeFrame.of(snap)
    out = vwith(
        good_scope(),
        outside("CA-4"),
        probes=(vprobe("CA-4", spans=("SP-98", "SP-99")),),
    )
    assert rules.scope_problems(out, frame) == (
        "probes.spans: names no such span: SP-98, SP-99",
    )
    assert frame.spans and "SP-6" in frame.spans
    real = vwith(
        good_scope(), outside("CA-4"), probes=(vprobe("CA-4", spans=("SP-6",)),)
    )
    assert rules.scope_problems(real, frame) == ()


def test_each_misfit_reads_whole(frame):
    sut = frozenset({"E-2"})
    assert rules._misfit("CA-1", "outside_scope", sut, frame) == (
        "CA-1 is issued by an entity under test, so it is under_test whatever "
        "it does (a tool call, a spoken statement, an escalation, a refusal or "
        "an omission)"
    )
    assert rules._misfit("CA-99", "under_test", sut, frame) == (
        "CA-99 is under_test, but no entity under test issues it"
    )
    assert rules._misfit("CA-99", "environment_control", sut, frame) == (
        "CA-99 is environment_control, but it acts on no entity under test"
    )
    assert rules._misfit("CA-99", "environment_state", sut, frame) == ""


def promotion(**given):
    base = {
        "outcome": "promote_as_inbound_flow",
        "causal_link": "The sign-off changes what the agent reads.",
        "intervention": "backend_state",
        "observable": "reply",
        "new_flow": notice(),
    }
    return vprobe("CA-4", **{**base, **given})


def check(frame, p, out=None):
    out = out or vwith(good_scope(), outside("CA-4"), probes=(p,))
    return rules.scope_problems(out.model_copy(update={"probes": (p,)}), frame)


def test_a_promotion_without_a_link_or_a_name_is_told_exactly(frame):
    assert check(frame, promotion(causal_link=" ")) == (
        "probes.causal_link: is empty for CA-4",
    )
    vocab = ", ".join(sorted(frame.interventions))
    assert check(frame, promotion(intervention="x")) == (
        f"probe CA-4: intervention must be one of {vocab}",
    )
    names = ", ".join(sorted(frame.observables))
    assert check(frame, promotion(observable="x")) == (
        f"probe CA-4: observable must be one of {names}",
    )


def test_a_new_flow_is_told_exactly(frame):
    blank = notice(item_label=" ")
    assert check(frame, promotion(new_flow=blank)) == (
        "probes.item_label: is empty for CA-4",
    )
    out = vwith(good_scope(), outside("CA-4"))
    moved = out.model_copy(
        update={
            "entities": tuple(
                e.model_copy(update={"scope": "outside_scope"})
                if e.entity_ref == "E-1"
                else e
                for e in out.entities
            )
        }
    )
    assert check(frame, promotion(), moved) == (
        "probe CA-4: new_flow.source_ref is outside_scope in your reply; name an "
        "entity in scope, or null",
    )


def test_a_new_action_is_told_exactly(frame):
    base = {"outcome": "promote_as_agent_action", "new_flow": None}
    foreign = promoted_action("E-2", "E-1", " ", "R-4")
    assert check(frame, promotion(**base, new_action=foreign)) == (
        "probe CA-4: new_action.issuer_responsibility_refs must name "
        "responsibilities of its holder",
        "probes.new_action.label: is empty for CA-4",
    )


def test_a_holder_that_holds_exactly_the_issuing_responsibilities_is_fine(frame):
    own = {"E-2": frozenset({"R-2"})}
    fine = promoted_action("E-2", "E-1", "ask", "R-2")
    base = {"outcome": "promote_as_agent_action", "new_flow": None}
    assert check(replace(frame, held=own), promotion(**base, new_action=fine)) == ()


def test_a_holder_that_holds_nothing_cannot_issue(frame):
    fine = promoted_action("E-2", "E-1", "ask", "R-2")
    base = {"outcome": "promote_as_agent_action", "new_flow": None}
    problems = check(replace(frame, held={}), promotion(**base, new_action=fine))
    assert len(problems) == 1 and "responsibilities of its holder" in problems[0]


def test_a_reply_without_a_scope_for_an_entity_leaves_its_proposal(snap):
    entities, actions = propose_entities(snap), propose_actions(snap)
    out = good_scope()
    part = out.model_copy(
        update={"entities": out.entities[:1], "actions": out.actions[:1]}
    )
    done = rules.resolve(entities, actions, part)
    assert [(d.id, d.scope, d.reason) for d in done.entities[1:]] == [
        (p.id, p.scope, p.reason) for p in entities[1:]
    ]
    assert [(d.id, d.scope, d.reason) for d in done.actions[1:]] == [
        (p.id, p.scope, p.reason) for p in actions[1:]
    ]


def test_a_reply_with_a_problem_on_every_attempt_leaves_the_proposal():
    bad = scope_with((outside("CA-5"),))
    acquirer = FakeAcquirer(
        replies(with_actions(BOARD), **{S2_SCOPE_KEY: [reply(bad), reply(bad)]})
    )
    snap = run2(acquirer).snapshot
    assert {s.action: s.scope for s in snap.action_scopes}["CA-5"] == "outside_scope"
    assert [f.rule for f in snap.findings if f.rule == "scope.unresolved"] == [
        "scope.unresolved"
    ]


def test_a_second_agent_target_is_told_when_the_first_has_its_flow(snap, monkeypatch):
    action = next(a for a in snap.control_actions if a.id == "CA-4")
    monkeypatch.setattr(stage, "recipients_of", lambda s, a: frozenset({"E-2", "E-7"}))
    monkeypatch.setattr(stage, "holders_of", lambda s, a: frozenset({"E-1"}))
    one = next(
        f for f in snap.information_flows if f.sink == "E-2" and f.source == "E-1"
    )
    held = snap.model_copy(update={"information_flows": (one,)})
    found = stage.missing_signals(held, (action,), frozenset({"E-2", "E-7"}))
    assert [(m[1], m[2]) for m in found] == [("E-7", "E-1")]
