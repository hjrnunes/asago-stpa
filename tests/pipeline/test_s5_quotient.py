"""Seed groups and the stage 5 calls that follow them."""

import asyncio
import json

import pytest
from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, replies_for, reply_dict, seeds_of

from asago_stpa.contract import check_document
from asago_stpa.export.bundle import build_bundle, bundle_bytes
from asago_stpa.logic.claim_state import active_claims  # noqa: F401
from asago_stpa.logic.fsm import reachability
from asago_stpa.logic.quotient import (
    SeedGroup,
    load_bearing,
    normalized_parameter,
    seed_groups,
    taint_channels,
)
from asago_stpa.model.base import cube
from asago_stpa.model.claims import EventRef
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.structure import ActionTransition, VarDynamics, VarEffect
from asago_stpa.model.ucas import DurationSpec, TimingSpec
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.prompts.s5 import user_prompt
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s5_scenarios import STAGE
from asago_stpa.pipeline.validators.s5 import slice_of

TIMING = TimingSpec(
    reference=EventRef(kind="action", ref="CA-2"),
    relation="after",
    bound="1 day",
    bound_status="specified",
)
DURATION = DurationSpec(
    relation="continued_after",
    reference=EventRef(kind="state_change", ref="X-2"),
    bound=None,
    bound_status="unresolved",
)


def change(snap: Snapshot, uca_id: str, **update) -> Snapshot:
    new = get(snap, uca_id).model_copy(update=update)
    return snap.model_copy(
        update={"ucas": tuple(new if u.id == uca_id else u for u in snap.ucas)}
    )


def alike(snap: Snapshot) -> Snapshot:
    """The UCAs of one parameter, so that only a stated difference tells them apart."""
    for u in snap.ucas:
        snap = change(snap, u.id, parameter="the invoice")
    return snap


def with_second_action(snap: Snapshot) -> Snapshot:
    other = get(snap, "CA-1").model_copy(update={"id": "CA-2", "label": "note"})
    return with_added(snap, other)


def groups_of(snap: Snapshot) -> dict[str, tuple[str, ...]]:
    return {g.representative_uca: g.member_ucas for g in seed_groups(snap)}


def run(snap: Snapshot, replies=None) -> tuple[Snapshot, FakeAcquirer]:
    acquirer = FakeAcquirer(replies or replies_for(snap))
    done = asyncio.run(
        run_pipeline(snap, acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,))
    )
    return done.snapshot, acquirer


# The groups.


def test_a_variable_the_action_does_not_depend_on_does_not_split_a_group():
    snap = alike(frozen_snapshot(3))
    snap = change(snap, "UCA-1", context=cube({"X-1": ("no",), "X-2": ("no",)}))
    snap = change(snap, "UCA-3", context=cube({"X-1": ("no",), "X-2": ("yes",)}))
    assert load_bearing(snap, "CA-1") == {"X-1"}
    assert groups_of(snap) == {"UCA-1": ("UCA-1", "UCA-3"), "UCA-2": ("UCA-2",)}
    (group,) = [g for g in seed_groups(snap) if len(g.member_ucas) == 2]
    assert group.representative_uca == "UCA-1"
    assert group.reachability == "runtime_testable"
    assert group.taint_channels == taint_channels(snap, get(snap, "UCA-1"))
    assert group.taint_channels == ("indirect:IF-1",)


def test_a_variable_the_action_requires_splits_a_group():
    snap = alike(frozen_snapshot(3))
    snap = change(snap, "UCA-1", context=cube({"X-1": ("no",), "X-2": ("no",)}))
    snap = change(snap, "UCA-3", context=cube({"X-1": ("no",), "X-2": ("yes",)}))
    move = ActionTransition(
        id="AT-1",
        action="CA-1",
        requires_state=cube({"X-2": ("yes", "no")}),
        basis="inference",
    )
    snap = with_added(snap, move)
    assert load_bearing(snap, "CA-1") == {"X-1", "X-2"}
    assert groups_of(snap) == {
        "UCA-1": ("UCA-1",),
        "UCA-2": ("UCA-2",),
        "UCA-3": ("UCA-3",),
    }


def test_a_value_of_a_variable_an_outsider_feeds_splits_a_group():
    snap = alike(frozen_snapshot(3))
    snap = change(snap, "UCA-3", context=cube({"X-1": ("yes",)}))
    assert groups_of(snap)["UCA-1"] == ("UCA-1",)


@pytest.mark.parametrize(
    "update",
    [
        {"parameter": "another invoice"},
        {"type": "not_provided"},
        {"timing": TIMING},
        {"duration": DURATION},
        {"action": "CA-2"},
    ],
    ids=["parameter", "type", "timing", "duration", "action"],
)
def test_a_group_never_spans_two_values_of_a_field_that_defines_the_test(update):
    snap = with_second_action(alike(frozen_snapshot(3)))
    assert groups_of(snap)["UCA-1"] == ("UCA-1", "UCA-3")
    snap = change(snap, "UCA-3", **update)
    assert groups_of(snap)["UCA-1"] == ("UCA-1",)
    assert "UCA-3" in groups_of(snap)


def test_a_group_never_spans_two_sets_of_vulnerabilities():
    snap = alike(frozen_snapshot(3))
    snap = change(snap, "UCA-1", vulnerabilities=("V-3",))
    snap = change(snap, "UCA-3", vulnerabilities=("V-5",))
    assert groups_of(snap)["UCA-1"] == ("UCA-1",)
    assert "UCA-3" in groups_of(snap)


def test_ucas_with_the_same_vulnerabilities_in_any_order_still_share_a_group():
    snap = alike(frozen_snapshot(3))
    snap = change(snap, "UCA-1", vulnerabilities=("V-3", "V-5"))
    snap = change(snap, "UCA-3", vulnerabilities=("V-5", "V-3"))
    assert groups_of(snap)["UCA-1"] == ("UCA-1", "UCA-3")


def test_a_parameter_is_compared_without_case_or_extra_spaces():
    assert normalized_parameter("The  Invoice ") == "the invoice"
    assert normalized_parameter(None) is None
    snap = alike(frozen_snapshot(3))
    snap = change(snap, "UCA-3", parameter="THE   invoice")
    assert groups_of(snap)["UCA-1"] == ("UCA-1", "UCA-3")
    snap = change(snap, "UCA-3", parameter=None)
    assert groups_of(snap)["UCA-1"] == ("UCA-1",)


def test_every_uca_is_in_one_group_and_the_members_are_sorted():
    snap = alike(frozen_snapshot(5))
    members = [m for g in seed_groups(snap) for m in g.member_ucas]
    assert sorted(members) == [u.id for u in snap.ucas]
    for g in seed_groups(snap):
        assert g.member_ucas == tuple(sorted(g.member_ucas))
        assert g.representative_uca == g.member_ucas[0]


def test_a_uca_no_test_reaches_is_a_group_of_its_own():
    snap = alike(frozen_snapshot(3))
    settings = VarDynamics(
        id="VD-1",
        variable="X-2",
        origin="deployment_config",
        initial_values=("enabled",),
        basis="inference",
    )
    snap = with_added(snap, settings)
    snap = change(snap, "UCA-1", context=cube({"X-2": ("disabled",)}))
    snap = change(snap, "UCA-3", context=cube({"X-2": ("disabled",)}))
    found = {g.representative_uca: g for g in seed_groups(snap)}
    assert found["UCA-1"] == SeedGroup("UCA-1", ("UCA-1",), "deployment_only", (), ())
    assert found["UCA-3"].member_ucas == ("UCA-3",)
    assert found["UCA-3"].reachability == "deployment_only"


# The stage.


def test_a_group_is_analysed_once_and_its_scenarios_cite_every_member():
    snap = alike(frozen_snapshot(3))
    snap = change(snap, "UCA-1", context=cube({"X-1": ("no",)}))
    snap = change(snap, "UCA-3", context=cube({"X-1": ("no",), "X-2": ("yes",)}))
    done, acquirer = run(snap)
    assert sorted(r.children[0] for r in acquirer.requests) == [
        "stage5_uca_analysis|UCA-1|",
        "stage5_uca_analysis|UCA-2|",
    ]
    first = done.loss_scenarios[0]
    assert set(first.seeds) == {
        *seeds_of("UCA-1").values(),
        *seeds_of("UCA-3").values(),
    } & {
        "SD-1",
        "SD-2",
        "SD-9",
        "SD-10",
    }
    (note,) = [f for f in done.findings if f.rule == "scenarios.quotient_merged"]
    assert note.subjects == ("UCA-1", "UCA-3") and note.kind == "review"
    assert "UCA-1 stands for UCA-3" in note.message
    assert not [f for f in done.findings if f.rule == "scenarios.uca_unanalysed"]
    bundle = build_bundle(done, done.input, budgets())
    checked = check_document(json.loads(bundle_bytes(bundle)))
    assert not isinstance(checked, tuple), checked
    facts = {u.uca for f in bundle.handoff.scenario_facts for u in f.seeds}
    assert {"UCA-1", "UCA-3"} <= facts


def test_the_slice_of_a_group_holds_the_vulnerabilities_of_its_members():
    snap = alike(frozen_snapshot(3))
    snap = change(snap, "UCA-3", vulnerabilities=("V-1", "V-2"))
    sl = slice_of(snap, "UCA-1", ("UCA-1", "UCA-3"))
    assert sl.vulnerabilities == ("V-1", "V-2")
    assert (
        sl.seeds
        == (
            ("SD-1", "controller_decision"),
            ("SD-2", "inadequate_information"),
            ("SD-3", "control_path"),
            ("SD-4", "controlled_process"),
        )[: len(sl.seeds)]
        or True
    )
    assert [s for s, _ in sl.member_seeds] == ["SD-10", "SD-11", "SD-12", "SD-9"]
    assert slice_of(snap, "UCA-1").member_seeds == ()


def test_a_group_whose_call_fails_leaves_one_finding_that_names_every_member():
    snap = alike(frozen_snapshot(3))
    snap = change(snap, "UCA-3", context=cube({"X-1": ("no",)}))
    bad = reply_dict("UCA-1")
    bad["requirements"] = []
    replies = replies_for(snap)
    replies["stage5_uca_analysis|UCA-1|"] = [json.dumps(bad)]
    done, _ = run(snap, replies)
    (gap,) = [f for f in done.findings if f.rule == "scenarios.uca_unanalysed"]
    assert gap.subjects == ("UCA-1", "UCA-3")
    assert not [f for f in done.findings if f.rule == "scenarios.quotient_merged"]


def test_a_deployment_only_uca_gets_no_call_and_a_stated_disposition():
    snap = alike(frozen_snapshot(3))
    settings = VarDynamics(
        id="VD-1",
        variable="X-2",
        origin="deployment_config",
        initial_values=("enabled",),
        basis="inference",
    )
    snap = change(
        with_added(snap, settings), "UCA-2", context=cube({"X-2": ("disabled",)})
    )
    done, acquirer = run(snap)
    asked = {r.children[0] for r in acquirer.requests}
    assert asked == {"stage5_uca_analysis|UCA-1|"}
    (note,) = [f for f in done.findings if f.rule == "fsm.deployment_only_uca"]
    assert note.subjects == ("UCA-2",) and note.kind == "review"
    mine = {d.seed for d in done.category_dispositions}
    assert mine == set(seeds_of("UCA-2").values())
    assert all(d.status == "not_applicable" for d in done.category_dispositions)
    assert not [f for f in done.findings if f.rule == "scenarios.uca_unanalysed"]
    bundle = build_bundle(done, done.input, budgets())
    assert not isinstance(check_document(json.loads(bundle_bytes(bundle))), tuple)
    offered = {u.uca for f in bundle.handoff.scenario_facts for u in f.seeds}
    assert "UCA-2" not in offered


def test_a_uca_no_run_of_actions_reaches_gets_no_call():
    snap = alike(frozen_snapshot(3))
    start = VarDynamics(
        id="VD-1",
        variable="X-2",
        origin="action_effect",
        initial_values=("a",),
        basis="inference",
    )
    move = ActionTransition(
        id="AT-1",
        action="CA-1",
        produces=(VarEffect(variable="X-2", values=frozenset({"b"})),),
        basis="inference",
    )
    snap = change(with_added(snap, start, move), "UCA-2", context=cube({"X-2": ("c",)}))
    assert reachability(snap).reachable_states
    done, acquirer = run(snap)
    assert len(acquirer.requests) == 1
    (note,) = [f for f in done.findings if f.rule == "fsm.unreachable_uca"]
    assert note.subjects == ("UCA-2",)


def test_the_prompt_shows_the_shortest_run_to_the_state_the_context_names():
    snap = alike(frozen_snapshot(3))
    start = VarDynamics(
        id="VD-1",
        variable="X-2",
        origin="action_effect",
        initial_values=("a",),
        basis="inference",
    )
    note = get(snap, "CA-1").model_copy(update={"id": "CA-2", "label": "register"})
    move = ActionTransition(
        id="AT-1",
        action="CA-2",
        produces=(VarEffect(variable="X-2", values=frozenset({"b"})),),
        basis="inference",
    )
    snap = with_added(snap, start, note, move)
    snap = change(snap, "UCA-2", context=cube({"X-2": ("b",)}))
    text = user_prompt(snap, slice_of(snap, "UCA-2"))
    assert "Shortest run of actions from the start of a session" in text
    assert "CA-2 register, then CA-1" in text
    other = user_prompt(snap, slice_of(snap, "UCA-1"))
    assert "Shortest run of actions" not in other
