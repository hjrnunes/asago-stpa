"""The run adequacy: a run that leaves nothing an agent test can use is
published as blocked, never as a finished empty handoff."""

import json

from contract.builders import empty_complete, payments_complete
from helpers import FakeAcquirer
from s2_helpers import good_build, good_scope, replies, run2

from asago_stpa.contract import check_document, validate_bundle
from asago_stpa.export.bundle import build_bundle, bundle_bytes
from asago_stpa.model.ledger import Budgets
from asago_stpa.pipeline.schemas.s2 import ActionScopeOut, ProbeOut

NONE = {
    "causal_link": None,
    "intervention": None,
    "observable": None,
    "new_action": None,
    "new_flow": None,
    "spans": (),
}


def exported(snap):
    bundle = build_bundle(snap, snap.input, Budgets())
    return bundle, json.loads(bundle_bytes(bundle))


def tagged_software(build):
    entities = tuple(
        e.model_copy(update={"kind": "software"}) if e.temp_id == "E2" else e
        for e in build.entities
    )
    return build.model_copy(update={"entities": entities})


def idle_agent():
    """A build where the owner holds every action, and a scope that agrees."""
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
    base = good_scope()
    left = tuple(
        ActionScopeOut(action_ref=a.action_ref, scope="outside_scope", reason="r")
        for a in base.actions[:3]
    )
    probes = tuple(
        ProbeOut(action_ref=a.action_ref, outcome="stay_outside", reason="r", **NONE)
        for a in left
    )
    scope = base.model_copy(
        update={"actions": (*left, base.actions[3]), "probes": probes}
    )
    return build.model_copy(update={"control_actions": owned}), scope


def test_a_run_with_no_agent_under_test_is_published_blocked():
    build = tagged_software(good_build())
    result = run2(FakeAcquirer(replies(build, **{_SCOPE: ["no", "no"]})))
    bundle, document = exported(result.snapshot)
    assert result.stopped == "checkpoint"
    assert bundle.run.adequacy == "no_system_under_test"
    assert bundle.handoff.status == "blocked"
    assert not isinstance(check_document(document), tuple)


def test_a_run_whose_agent_issues_nothing_is_published_blocked():
    build, scope = idle_agent()
    result = run2(FakeAcquirer(replies(build, scope=scope)))
    bundle, document = exported(result.snapshot)
    assert result.stopped == "checkpoint"
    assert bundle.run.adequacy == "no_actions_under_test"
    assert bundle.handoff.status == "blocked"
    assert not isinstance(check_document(document), tuple)


def test_a_run_that_offers_no_scenario_is_published_blocked():
    bundle = empty_complete()
    assert bundle.run.status == "closed"
    assert (bundle.run.adequacy, bundle.handoff.status) == ("no_scenarios", "blocked")
    assert validate_bundle(json.loads(bundle_bytes(bundle))) == ()


def test_a_run_stopped_before_any_scenario_offers_none():
    result = run2(FakeAcquirer(replies()))
    assert exported(result.snapshot)[0].run.adequacy == "no_scenarios"


def test_a_run_with_an_agent_its_actions_and_scenarios_is_adequate():
    bundle = payments_complete()
    assert (bundle.run.adequacy, bundle.handoff.status) == ("adequate", "complete")


def test_a_stated_adequacy_must_be_the_one_the_snapshot_gives():
    document = json.loads(bundle_bytes(empty_complete()))
    document["run"]["adequacy"] = "adequate"
    (issue,) = validate_bundle(document)
    assert issue.code == "run.adequacy_mismatch" and issue.path == "/run/adequacy"


def test_an_inadequate_run_cannot_claim_a_handoff():
    document = json.loads(bundle_bytes(empty_complete()))
    document["handoff"]["status"] = "complete"
    (issue,) = validate_bundle(document)
    assert issue.code == "handoff.mismatch"


_SCOPE = "stage2_scope_structure|doc-use-case|"
