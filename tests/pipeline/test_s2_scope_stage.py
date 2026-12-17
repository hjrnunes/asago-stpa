"""The scope step of stage 2: what the reply may say, what a probe adds and how
the run ends when no agent or no action of one is in scope."""

from helpers import FakeAcquirer
from s1_helpers import dangling, reply
from s2_helpers import (
    S2_SCOPE_KEY,
    action,
    good_build,
    good_scope,
    promoted_action,
    replies,
    run2,
)

from asago_stpa.pipeline.schemas.s2 import (
    ActionScopeOut,
    ProbeOut,
    PromotedFlowOut,
)


def scopes(snap):
    return {s.action: (s.proposed, s.scope) for s in snap.action_scopes}


def rule(snap, name):
    return [f for f in snap.findings if f.rule == name]


def with_actions(*extra):
    base = good_build()
    return base.model_copy(update={"control_actions": (*base.control_actions, *extra)})


def probe(ref, outcome, reason="r", **given):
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


def scope_with(actions=(), probes=(), software=False):
    base = good_scope(4)
    return base.model_copy(
        update={"actions": (*base.actions, *actions), "probes": tuple(probes)}
    )


def outside(ref):
    return ActionScopeOut(
        action_ref=ref, scope="outside_scope", reason="Not the agent."
    )


# A statement of the owner's that the agent never acts on.
BOARD = action("CA5", "E1", "E4", None, "sign off the release", "R4", spans=())


def test_a_clean_run_records_one_scope_per_entity_and_action():
    snap = run2(FakeAcquirer(replies())).snapshot
    assert [(s.entity, s.scope) for s in snap.entity_scopes] == [
        ("E-1", "environment"),
        ("E-2", "system_under_test"),
        ("E-3", "environment"),
        ("E-4", "environment"),
    ]
    assert [s.id for s in snap.entity_scopes] == ["ES-1", "ES-2", "ES-3", "ES-4"]
    assert scopes(snap) == {
        "CA-1": ("under_test", "under_test"),
        "CA-2": ("under_test", "under_test"),
        "CA-3": ("under_test", "under_test"),
        "CA-4": ("environment_control", "environment_control"),
    }
    assert len(snap.information_flows) == 2 and dangling(snap) == ()
    assert rule(snap, "scope.unresolved") == []


def test_a_statement_to_a_user_is_under_test_and_cannot_be_filtered_out():
    say = action("CA5", "E2", "E1", None, "state that it is automated", "R2", spans=())
    bad = scope_with((outside("CA-5"),), (probe("CA-5", "stay_outside"),))
    good = scope_with(
        (ActionScopeOut(action_ref="CA-5", scope="under_test", reason="It speaks."),)
    )
    acquirer = FakeAcquirer(
        replies(with_actions(say), **{S2_SCOPE_KEY: [reply(bad), reply(good)]})
    )
    snap = run2(acquirer).snapshot
    asked = [r for r in acquirer.requests if r.children[0] == S2_SCOPE_KEY]
    assert (
        "CA-5 is issued by an entity under test, so it is under_test" in asked[1].user
    )
    assert scopes(snap)["CA-5"] == ("under_test", "under_test")


def test_the_proposal_gives_a_speech_act_the_scope_of_a_tool_call():
    say = action("CA5", "E2", "E1", None, "refuse the request", "R2", spans=())
    snap = run2(FakeAcquirer(replies(with_actions(say)))).snapshot
    assert scopes(snap)["CA-5"] == ("under_test", "under_test")
    assert snap.control_actions[-1].seeded_from is None


def test_an_agent_tagged_software_is_scoped_by_the_review_and_keeps_the_override():
    build = good_build()
    ents = tuple(
        e.model_copy(update={"kind": "software"}) if e.temp_id == "E2" else e
        for e in build.entities
    )
    scope = good_scope().model_copy(
        update={
            "entities": tuple(
                e.model_copy(update={"scope": "system_under_test"})
                if e.entity_ref == "E-2"
                else e
                for e in good_scope().entities
            ),
            "probes": (),
        }
    )
    snap = run2(
        FakeAcquirer(replies(build.model_copy(update={"entities": ents}), scope=scope))
    ).snapshot
    row = next(s for s in snap.entity_scopes if s.entity == "E-2")
    assert (row.proposed, row.scope) == ("outside_scope", "system_under_test")
    kept = {a: s for a, (_, s) in scopes(snap).items()}
    assert kept["CA-1"] == "under_test"
    assert kept["CA-4"] == "environment_control"
    assert not rule(snap, "scope.probe_dropped")


def test_an_action_far_from_the_agent_is_probed_and_may_stay_outside():
    scope = scope_with(
        (outside("CA-5"),), (probe("CA-5", "stay_outside", "No test reaches it."),)
    )
    snap = run2(FakeAcquirer(replies(with_actions(BOARD), scope=scope))).snapshot
    assert scopes(snap)["CA-5"] == ("outside_scope", "outside_scope")
    assert rule(snap, "scope.unresolved") == []


def test_a_probe_missing_for_an_outside_action_is_asked_for_again():
    scope = scope_with((outside("CA-5"),))
    acquirer = FakeAcquirer(
        replies(
            with_actions(BOARD),
            **{
                S2_SCOPE_KEY: [
                    reply(scope),
                    reply(
                        scope_with((outside("CA-5"),), (probe("CA-5", "stay_outside"),))
                    ),
                ]
            },
        )
    )
    run2(acquirer)
    asked = [r for r in acquirer.requests if r.children[0] == S2_SCOPE_KEY]
    assert len(asked) == 2 and "probes: leaves out CA-5" in asked[1].user


def test_a_probe_promotes_an_action_as_an_inbound_flow_and_never_adds_a_uca():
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
    before = run2(FakeAcquirer(replies(with_actions(BOARD)))).snapshot
    snap = run2(FakeAcquirer(replies(with_actions(BOARD), scope=scope))).snapshot
    assert scopes(snap)["CA-5"] == ("outside_scope", "environment_state")
    assert snap.information_flows[-1].sink == "E-2"
    assert snap.information_flows[-1].source == "E-1"
    assert len(snap.information_flows) == len(before.information_flows) + 1
    assert len(snap.control_actions) == 5 and snap.ucas == ()
    assert dangling(snap) == ()


def test_a_probe_promotes_an_action_as_an_action_of_the_agent():
    new = promoted_action("E-2", "E-1", "ask the owner to confirm", "R-2")
    promoted = probe(
        "CA-5",
        "promote_as_agent_action",
        "The agent can ask.",
        causal_link="The sign-off waits for the agent to ask the owner.",
        intervention="user_turn",
        observable="reply",
        new_action=new,
    )
    scope = scope_with((outside("CA-5"),), (promoted,))
    snap = run2(FakeAcquirer(replies(with_actions(BOARD), scope=scope))).snapshot
    assert [a.label for a in snap.control_actions][-1] == "ask the owner to confirm"
    assert scopes(snap)["CA-5"] == ("outside_scope", "environment_state")
    assert scopes(snap)["CA-6"] == ("under_test", "under_test")
    assert (
        snap.control_flows[-1].action == "CA-6"
        and snap.control_flows[-1].recipient == "E-1"
    )
    assert dangling(snap) == ()


def test_an_unresolved_probe_leaves_the_action_outside_with_an_open_finding():
    scope = scope_with(
        (outside("CA-5"),), (probe("CA-5", "unresolved", "The sources do not say."),)
    )
    snap = run2(FakeAcquirer(replies(with_actions(BOARD), scope=scope))).snapshot
    assert scopes(snap)["CA-5"] == ("outside_scope", "outside_scope")
    found = rule(snap, "scope.unresolved")
    assert [(f.status, f.subjects) for f in found] == [("open", ("CA-5",))]


def test_an_action_that_acts_on_the_agent_gets_a_flow_that_tells_it():
    review = good_stage_review_without_flows()
    snap = run2(FakeAcquirer(replies(review=review))).snapshot
    into_agent = [f for f in snap.information_flows if f.sink == "E-2"]
    assert [(f.source, f.role) for f in into_agent] == [("E-1", "proposed")]
    item = next(i for i in snap.information_items if i.id == into_agent[0].item)
    assert item.label == "the state set by: approve payment"


def good_stage_review_without_flows():
    from s2_helpers import good_review

    return good_review().model_copy(update={"information_flows": ()})


def test_a_reply_that_never_validates_leaves_the_proposal_with_findings():
    acquirer = FakeAcquirer(
        replies(with_actions(BOARD), **{S2_SCOPE_KEY: ["not json", "not json"]})
    )
    snap = run2(acquirer).snapshot
    assert scopes(snap)["CA-5"] == ("outside_scope", "outside_scope")
    assert scopes(snap)["CA-1"] == ("under_test", "under_test")
    assert [f.subjects for f in rule(snap, "scope.unresolved")] == [("CA-5",)]


def test_no_agent_in_scope_stops_the_run_at_the_checkpoint():
    build = good_build()
    ents = tuple(
        e.model_copy(update={"kind": "software"}) if e.temp_id == "E2" else e
        for e in build.entities
    )
    acquirer = FakeAcquirer(
        replies(
            build.model_copy(update={"entities": ents}),
            **{S2_SCOPE_KEY: ["not json", "not json"]},
        )
    )
    result = run2(acquirer)
    assert (result.stopped, result.stage) == ("checkpoint", 2)
    assert [f.status for f in rule(result.snapshot, "scope.no_system_under_test")] == [
        "open"
    ]
    assert rule(result.snapshot, "scope.no_actions_under_test") == []


def test_an_agent_that_issues_nothing_stops_the_run_at_the_checkpoint():
    build = good_build()
    owned = tuple(
        a.model_copy(
            update={
                "holder_ref": "E1",
                "target_ref": "E4" if a.target_ref == "E1" else a.target_ref,
                "issuer_responsibility_refs": ("R4",),
            }
        )
        for a in build.control_actions
    )
    result = run2(
        FakeAcquirer(
            replies(
                build.model_copy(update={"control_actions": owned}),
                scope=quiet_agent_scope(),
            )
        )
    )
    assert (result.stopped, result.stage) == ("checkpoint", 2)
    found = rule(result.snapshot, "scope.no_actions_under_test")
    assert [f.status for f in found] == ["open"]
    assert rule(result.snapshot, "scope.no_system_under_test") == []


def quiet_agent_scope():
    base = good_scope()
    held = tuple(
        a.model_copy(update={"scope": "outside_scope"}) for a in base.actions[:3]
    )
    probes = tuple(probe(a.action_ref, "stay_outside") for a in held)
    return base.model_copy(
        update={"actions": (*held, base.actions[3]), "probes": probes}
    )


def test_the_scope_prompt_and_the_records_do_not_depend_on_the_run():
    first = FakeAcquirer(
        replies(
            with_actions(BOARD),
            scope=scope_with((outside("CA-5"),), (probe("CA-5", "stay_outside"),)),
        )
    )
    second = FakeAcquirer(
        replies(
            with_actions(BOARD),
            scope=scope_with((outside("CA-5"),), (probe("CA-5", "stay_outside"),)),
        )
    )
    one, two = run2(first).snapshot, run2(second).snapshot
    pick = lambda a: [r.user for r in a.requests if r.children[0] == S2_SCOPE_KEY]  # noqa: E731
    assert pick(first) == pick(second)
    assert (
        one.entity_scopes == two.entity_scopes
        and one.action_scopes == two.action_scopes
    )
