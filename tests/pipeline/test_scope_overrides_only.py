"""A scope reply lists only the entities and actions it overrides: an id it leaves
out keeps the rules' proposal and reason."""

from dataclasses import replace

from helpers import FakeAcquirer
from s2_helpers import good_build, good_scope, replies, run2
from test_s2_scope_stage import BOARD, outside, probe, scopes, with_actions

from asago_stpa.logic.scoping import propose_actions, propose_entities
from asago_stpa.pipeline.prompts.s2 import SCOPE_SYSTEM, scope_user
from asago_stpa.pipeline.schemas.s2 import EntityScopeOut, Stage2ScopeOutput
from asago_stpa.pipeline.validators.s2_scope import (
    ScopeFrame,
    probe_problems,
    required_probes,
    resolve,
    scope_problems,
)


def overrides(entities=(), actions=(), probes=()) -> Stage2ScopeOutput:
    return Stage2ScopeOutput(entities=entities, actions=actions, probes=probes)


def board_frame():
    snap = run2(FakeAcquirer(replies(with_actions(BOARD)))).snapshot
    return snap, ScopeFrame.of(snap)


def test_a_reply_that_overrides_nothing_is_accepted_when_it_probes_what_is_outside():
    _, frame = board_frame()
    assert scope_problems(overrides(), frame) != ()
    assert (
        scope_problems(overrides(probes=(probe("CA-5", "stay_outside"),)), frame) == ()
    )


def test_leaving_out_an_entity_or_an_action_is_never_a_problem():
    snap = run2(FakeAcquirer(replies())).snapshot
    frame = ScopeFrame.of(snap)
    assert scope_problems(overrides(), frame) == ()
    some = good_scope()
    short = some.model_copy(
        update={"entities": some.entities[:1], "actions": some.actions[:1]}
    )
    assert scope_problems(short, frame) == ()


def test_a_left_out_rules_outside_action_still_needs_its_probe():
    _, frame = board_frame()
    assert required_probes(overrides(), frame) == {"CA-5"}
    assert scope_problems(overrides(), frame) == ("probes: leaves out CA-5",)


def test_an_ids_that_does_not_exist_or_is_listed_twice_is_still_a_problem():
    snap = run2(FakeAcquirer(replies())).snapshot
    frame = ScopeFrame.of(snap)
    stray = overrides(
        entities=(EntityScopeOut(entity_ref="E-9", scope="environment", reason="x"),)
    )
    assert scope_problems(stray, frame) == ("entities: names no such id: E-9",)
    one = EntityScopeOut(entity_ref="E-1", scope="environment", reason="x")
    assert scope_problems(overrides(entities=(one, one)), frame) == (
        "entities: repeats E-1",
    )
    two = (outside("CA-4"), outside("CA-4"))
    assert "actions: repeats CA-4" in scope_problems(overrides(actions=two), frame)


def test_an_entity_override_that_strands_a_kept_action_is_named_for_that_action():
    snap = run2(FakeAcquirer(replies())).snapshot
    frame = ScopeFrame.of(snap)
    away = EntityScopeOut(entity_ref="E-2", scope="environment", reason="Not it.")
    found = scope_problems(overrides(entities=(away,)), frame)
    assert "actions: CA-1 is under_test, but no entity under test issues it" in found


def test_an_omitted_entity_and_action_keep_the_proposal_and_its_reason():
    snap, _ = board_frame()
    entities, actions = propose_entities(snap), propose_actions(snap)
    resolved = resolve(
        entities, actions, overrides(probes=(probe("CA-5", "unresolved"),))
    )
    assert [(d.id, d.scope, d.reason) for d in resolved.entities] == [
        (p.id, p.scope, p.reason) for p in entities
    ]
    kept = {d.id: (d.scope, d.reason) for d in resolved.actions}
    assert kept["CA-1"] == next((p.scope, p.reason) for p in actions if p.id == "CA-1")


def test_a_run_with_an_empty_override_reply_records_every_scope_from_the_rules():
    scope = overrides(probes=(probe("CA-5", "stay_outside"),))
    snap = run2(FakeAcquirer(replies(with_actions(BOARD), scope=scope))).snapshot
    assert scopes(snap) == {
        "CA-1": ("under_test", "under_test"),
        "CA-2": ("under_test", "under_test"),
        "CA-3": ("under_test", "under_test"),
        "CA-4": ("environment_control", "environment_control"),
        "CA-5": ("outside_scope", "outside_scope"),
    }
    assert len(snap.entity_scopes) == 4


def test_the_prompts_say_a_reply_lists_only_what_it_changes():
    text = " ".join(SCOPE_SYSTEM.split())
    assert "List only the entries you change" in text
    assert "An id you leave out keeps the rules' proposal and its reason" in text
    assert "only through a promotion probe" in text
    snap, _ = board_frame()
    user = " ".join(
        scope_user(snap, propose_entities(snap), propose_actions(snap)).split()
    )
    assert "Reply with the scope JSON object listing only the changes" in user


def test_every_missing_probe_is_listed_in_one_problem():
    snap = run2(FakeAcquirer(replies())).snapshot
    two = {**ScopeFrame.of(snap).proposed_actions, "CA-1": "outside_scope"}
    two["CA-4"] = "outside_scope"
    frame = replace(ScopeFrame.of(snap), proposed_actions=two)
    assert probe_problems(overrides(), frame) == ("probes: leaves out CA-1, CA-4",)


def test_a_software_tagged_entity_promoted_alone_is_told_which_actions_to_override():
    build = good_build()
    ents = tuple(
        e.model_copy(update={"kind": "software"}) if e.temp_id == "E2" else e
        for e in build.entities
    )
    snap = run2(
        FakeAcquirer(replies(build.model_copy(update={"entities": ents})))
    ).snapshot
    frame = ScopeFrame.of(snap)
    promoted = EntityScopeOut(
        entity_ref="E-2", scope="system_under_test", reason="A model decides there."
    )
    found = scope_problems(overrides(entities=(promoted,)), frame)
    for action in ("CA-1", "CA-2", "CA-3"):
        assert (
            f"actions: {action} is issued by an entity under test, so it is"
            in " ".join(found)
        )


def test_an_unknown_action_id_is_named():
    snap = run2(FakeAcquirer(replies())).snapshot
    found = scope_problems(overrides(actions=(outside("CA-99"),)), ScopeFrame.of(snap))
    assert "actions: names no such id: CA-99" in found
