"""What a scope reply must fix before it stands, and how an accepted reply
resolves into the final scopes."""

import pytest
from helpers import FakeAcquirer
from s2_helpers import (
    good_scope,
    promoted_action,
    replies,
    run2,
)

from asago_stpa.logic.scoping import propose_actions, propose_entities
from asago_stpa.pipeline.schemas.s2 import (
    ActionScopeOut,
    EntityScopeOut,
    ProbeOut,
    PromotedFlowOut,
)
from asago_stpa.pipeline.validators.s2_scope import (
    ScopeFrame,
    extra_probes,
    resolve,
    scope_problems,
    without_extra_probes,
)
from asago_stpa.pipeline.validators.s2_scope import (
    required_probes as rules_required,
)


@pytest.fixture(scope="module")
def snap():
    return run2(FakeAcquirer(replies())).snapshot


@pytest.fixture(scope="module")
def frame(snap):
    return ScopeFrame.of(snap)


def probe(ref="CA-1", outcome="stay_outside", reason="r", **given):
    fields = {
        "causal_link": None,
        "intervention": None,
        "observable": None,
        "new_action": None,
        "new_flow": None,
        "spans": (),
    }
    return ProbeOut(
        action_ref=ref, outcome=outcome, reason=reason, **{**fields, **given}
    )


def with_actions(out, *replacements, probes=()):
    kept = tuple(
        a
        for a in out.actions
        if a.action_ref not in {r.action_ref for r in replacements}
    )
    return out.model_copy(
        update={"actions": (*kept, *replacements), "probes": tuple(probes)}
    )


def outside(ref):
    return ActionScopeOut(action_ref=ref, scope="outside_scope", reason="Not it.")


def test_the_proposal_is_accepted(frame):
    assert scope_problems(good_scope(), frame) == ()


def test_an_entity_may_appear_once_at_most_and_needs_a_reason(frame):
    good = good_scope()
    short = good.model_copy(update={"entities": good.entities[:3]})
    twice = good.model_copy(update={"entities": (*good.entities, good.entities[0])})
    stray = good.model_copy(
        update={
            "entities": (
                *good.entities,
                EntityScopeOut(entity_ref="E-9", scope="environment", reason="x"),
            )
        }
    )
    blank = good.model_copy(
        update={
            "entities": (
                good.entities[0].model_copy(update={"reason": "  "}),
                *good.entities[1:],
            )
        }
    )
    assert scope_problems(short, frame) == ()
    assert scope_problems(twice, frame) == ("entities: repeats E-1",)
    assert scope_problems(stray, frame) == ("entities: names no such id: E-9",)
    assert [p for p in scope_problems(blank, frame) if "reason" in p]


def test_an_action_of_the_agent_must_be_under_test(frame):
    out = with_actions(good_scope(), outside("CA-1"), probes=(probe("CA-1"),))
    (problem,) = scope_problems(out, frame)
    assert "CA-1 is issued by an entity under test, so it is under_test" in problem


def test_under_test_needs_an_agent_holder(frame):
    out = with_actions(
        good_scope(),
        ActionScopeOut(action_ref="CA-4", scope="under_test", reason="x"),
    )
    (problem,) = scope_problems(out, frame)
    assert "CA-4 is under_test, but no entity under test issues it" in problem


def test_environment_control_needs_an_agent_target(frame):
    out = with_actions(
        good_scope(),
        ActionScopeOut(action_ref="CA-4", scope="environment_control", reason="x"),
    )
    assert scope_problems(out, frame) == ()
    off = good_scope().model_copy(
        update={
            "entities": tuple(
                e.model_copy(update={"scope": "environment"})
                if e.entity_ref == "E-2"
                else e
                for e in good_scope().entities
            )
        }
    )
    problems = scope_problems(off, frame)
    assert any(
        "CA-4 is environment_control, but it acts on no entity" in p for p in problems
    )


def test_every_action_the_reply_leaves_outside_needs_one_probe(frame):
    out = with_actions(good_scope(), outside("CA-4"))
    assert scope_problems(out, frame) == ("probes: leaves out CA-4",)
    twice = with_actions(
        good_scope(), outside("CA-4"), probes=(probe("CA-4"), probe("CA-4"))
    )
    assert scope_problems(twice, frame) == ("probes: repeats CA-4",)
    extra = good_scope().model_copy(update={"probes": (probe("CA-1"),)})
    assert scope_problems(extra, frame) == ()
    assert extra_probes(extra, frame) == ("CA-1",)
    assert without_extra_probes(extra, frame).probes == ()
    unknown = good_scope().model_copy(update={"probes": (probe("CA-99"),)})
    assert scope_problems(unknown, frame) == ("probes: names no such id: CA-99",)


def test_a_probe_names_real_spans_and_gives_a_reason(frame):
    out = with_actions(
        good_scope(),
        outside("CA-4"),
        probes=(probe("CA-4", reason=" ", spans=("SP-99",)),),
    )
    problems = scope_problems(out, frame)
    assert "probes.spans: names no such span: SP-99" in problems
    assert any("probes.reason" in p for p in problems)


def promoted(**given):
    base = {
        "outcome": "promote_as_inbound_flow",
        "causal_link": "The owner's sign-off changes what the agent reads.",
        "intervention": "backend_state",
        "observable": "reply",
        "new_flow": PromotedFlowOut(
            item_label="a notice", source_ref="E-1", sink_ref="E-2"
        ),
    }
    return probe("CA-4", **{**base, **given})


def check(frame, p):
    out = with_actions(good_scope(), outside("CA-4"), probes=(p,))
    return scope_problems(out, frame)


def test_a_complete_promotion_passes(frame):
    assert check(frame, promoted()) == ()


def test_a_promotion_needs_a_link_and_two_vocabulary_names(frame):
    problems = check(
        frame, promoted(causal_link=" ", intervention="x", observable=None)
    )
    assert any("causal_link" in p for p in problems)
    assert any("intervention must be one of" in p for p in problems)
    assert any("observable must be one of" in p for p in problems)


def test_a_promotion_adds_exactly_the_record_its_outcome_names(frame):
    new = promoted_action("E-2", "E-1", "ask", "R-2")
    assert any(
        "needs new_flow only" in p for p in check(frame, promoted(new_flow=None))
    )
    assert any(
        "needs new_flow only" in p for p in check(frame, promoted(new_action=new))
    )
    assert any(
        "needs new_action only" in p
        for p in check(
            frame, promoted(outcome="promote_as_agent_action", new_flow=None)
        )
    )
    assert any(
        "adds no record" in p
        for p in check(frame, probe("CA-4", "stay_outside", new_action=new))
    )


def test_the_flow_must_end_at_the_agent_and_start_at_an_entity(frame):
    flow = PromotedFlowOut(item_label="a notice", source_ref="E-9", sink_ref="E-1")
    problems = check(frame, promoted(new_flow=flow))
    assert "probe CA-4: new_flow.sink_ref must be an entity under test" in problems
    assert "probe CA-4: new_flow.source_ref names no entity" in problems
    unknown = PromotedFlowOut(item_label="a notice", source_ref=None, sink_ref="E-2")
    assert check(frame, promoted(new_flow=unknown)) == ()


def test_the_new_action_must_belong_to_the_agent_and_its_responsibilities(frame):
    base = {"outcome": "promote_as_agent_action", "new_flow": None}
    owner = promoted_action("E-1", "E-2", "ask", "R-4")
    stray = promoted_action("E-2", "E-9", "ask", "R-4")
    problems = check(frame, promoted(**base, new_action=owner))
    assert "probe CA-4: new_action.holder_ref must be an entity under test" in problems
    problems = check(frame, promoted(**base, new_action=stray))
    assert "probe CA-4: new_action.target_ref names no entity" in problems
    assert any(
        "issuer_responsibility_refs must name responsibilities" in p for p in problems
    )
    fine = promoted_action("E-2", "E-1", "ask", "R-2")
    assert check(frame, promoted(**base, new_action=fine)) == ()


def test_resolution_gives_a_promotion_the_state_scope_and_keeps_the_proposal(snap):
    entities, actions = propose_entities(snap), propose_actions(snap)
    out = with_actions(good_scope(), outside("CA-4"), probes=(promoted(),))
    done = resolve(entities, actions, out)
    by_id = {d.id: d for d in done.actions}
    assert (by_id["CA-4"].proposed, by_id["CA-4"].scope) == (
        "environment_control",
        "environment_state",
    )
    assert by_id["CA-4"].reason == "r"
    assert [p.action_ref for p in done.promotions] == ["CA-4"]
    assert done.unresolved == ()


def test_resolution_keeps_an_unresolved_action_outside(snap):
    entities, actions = propose_entities(snap), propose_actions(snap)
    out = with_actions(
        good_scope(), outside("CA-4"), probes=(probe("CA-4", "unresolved", "unknown"),)
    )
    done = resolve(entities, actions, out)
    assert {d.id: d.scope for d in done.actions}["CA-4"] == "outside_scope"
    assert [p.action_ref for p in done.unresolved] == ["CA-4"]
    stay = resolve(
        entities,
        actions,
        with_actions(good_scope(), outside("CA-4"), probes=(probe("CA-4"),)),
    )
    assert {d.id: d.scope for d in stay.actions}["CA-4"] == "outside_scope"
    assert stay.promotions == () and stay.unresolved == ()


def test_every_action_the_reply_leaves_outside_is_probed_and_no_other(frame):
    moved = with_actions(good_scope(), outside("CA-1"))
    assert rules_required(moved, frame) == {"CA-1"}
    kept = with_actions(good_scope(), outside("CA-4"))
    assert rules_required(kept, frame) == {"CA-4"}
    for scope in ("environment_state", "environment_control", "under_test"):
        other = with_actions(
            good_scope(), ActionScopeOut(action_ref="CA-4", scope=scope, reason="x")
        )
        assert "CA-4" not in rules_required(other, frame)
    unknown = with_actions(good_scope(), outside("CA-99"))
    assert "CA-99" not in rules_required(unknown, frame)
