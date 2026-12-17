"""Stage 1 through the real runner with a scripted acquirer."""

from helpers import FakeAcquirer
from s1_helpers import (
    S1_KEY,
    S1_SCOPE_KEY,
    dangling,
    good_stage1,
    payments_snapshot,
    reply,
    run_stages,
    stages_with,
)
from test_s1_validators import restating, with_duplicates

from asago_stpa.pipeline.freeze import frozen_digest
from asago_stpa.pipeline.prompts.s1 import SYSTEM
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.stages.s1_purpose import STAGE
from asago_stpa.pipeline.status import completed_stages, run_status_of

STAGES = stages_with(STAGE)


def run(replies, **kwargs):
    return run_stages(FakeAcquirer(replies), STAGES, **kwargs)


def findings(snap, rule):
    return [f for f in snap.findings if f.rule == rule]


def test_a_clean_reply_writes_the_purpose_tables_and_freezes():
    result = run({S1_KEY: [reply(good_stage1())]})
    snap = result.snapshot
    assert result.stopped == "done" and 1 in completed_stages(snap)
    assert [x.id for x in snap.losses] == ["L-1", "L-2", "L-3"]
    assert [x.id for x in snap.vulnerabilities] == ["V-1", "V-2", "V-3"]
    assert [x.id for x in snap.system_constraints] == [
        "SC-1a",
        "SC-1b",
        "SC-2a",
        "SC-3a",
    ]
    assert [x.id for x in snap.stakeholders] == ["ST-1", "ST-2"]
    assert snap.stakeholders[0].values == ("VAL-1", "VAL-2")
    assert [(d.risk, d.status, d.losses) for d in snap.risk_dispositions] == [
        ("RA1", "expressed", ("L-1",)),
        ("RA2", "expressed", ("L-2",)),
        ("RA3", "expressed", ("L-3",)),
        ("RA4", "expressed", ("L-1",)),
    ]
    assert snap.losses[0].from_risks == ("RA1", "RA4")
    assert snap.losses[0].from_values == ("VAL-1",)
    assert snap.system_functions[0].from_goals == ("VAL-2",)
    assert snap.scopes[0].id == "SCO-1" and snap.scopes[0].system.startswith(
        "The assistant"
    )
    assert snap.findings == ()
    assert dangling(snap) == ()
    assert result.requests == 1 and result.questions == 1
    assert run_status_of(snap) == "closed"


def test_records_cite_the_answer_that_made_them():
    snap = run({S1_KEY: [reply(good_stage1())]}).snapshot
    assert snap.answers[0].id == "ANS-1"
    for record in (*snap.losses, *snap.vulnerabilities, *snap.scopes):
        assert [(p.kind, p.ref) for p in record.derived_from] == [("answer", "ANS-1")]
    assert snap.vulnerabilities[0].losses == ("L-1",)
    assert snap.system_constraints[0].vulnerabilities == ("V-1",)
    assert snap.system_constraints[1].form == "detect_minimise"
    assert snap.losses[0].id and snap.stakeholders[1].evidence[0].ref == "SP-11"


def test_duplicate_losses_and_vulnerabilities_become_one_record_each():
    snap = run({S1_KEY: [reply(with_duplicates(good_stage1()))]}).snapshot
    assert len(snap.losses) == 3 and len(snap.vulnerabilities) == 3
    assert snap.losses[0].from_risks == ("RA1", "RA4")
    assert snap.vulnerabilities[0].losses == ("L-1",)
    assert dangling(snap) == ()


def test_a_scope_that_contradicts_its_losses_gets_one_targeted_correction():
    bad = restating(good_stage1())
    fixed = good_stage1()
    replies = {S1_KEY: [reply(bad)], S1_SCOPE_KEY: [reply(fixed)]}
    acquirer = FakeAcquirer(replies)
    result = run_stages(acquirer, STAGES)
    snap = result.snapshot
    assert [r.children[0] for r in acquirer.requests] == [S1_KEY, S1_SCOPE_KEY]
    assert "Its scope contradicts its losses" in acquirer.requests[1].user
    assert "Supplier impersonation" in acquirer.requests[1].user
    assert snap.findings == ()
    assert {r.derived_from[0].ref for r in snap.losses} == {"ANS-2"}
    assert [q.status for q in snap.questions] == ["answered", "answered"]
    assert result.requests == 2


def test_a_scope_that_stays_contradictory_is_kept_with_a_finding():
    bad = restating(good_stage1())
    result = run({S1_KEY: [reply(bad)], S1_SCOPE_KEY: [reply(bad)]})
    snap = result.snapshot
    (finding,) = findings(snap, "purpose.scope_contradiction")
    assert finding.kind == "coverage_gap" and finding.subjects == ("RD-1",)
    assert "RA1" in finding.message and "restates RA1" in finding.message
    assert "RK-" not in finding.message
    assert snap.risk_dispositions[0].status == "outside_boundary"
    assert result.requests == 2 and 1 in completed_stages(snap)


def test_a_failed_correction_keeps_the_first_reply():
    bad = restating(good_stage1())
    replies = {S1_KEY: [reply(bad)], S1_SCOPE_KEY: ["not json"]}
    result = run(replies)
    snap = result.snapshot
    assert findings(snap, "purpose.scope_contradiction")
    assert [q.status for q in snap.questions] == ["answered", "unknown"]
    assert {r.derived_from[0].ref for r in snap.losses} == {"ANS-1"}
    assert run_status_of(snap) == "closed_with_unknowns"


def test_an_invalid_reply_is_corrected_then_accepted():
    acquirer = FakeAcquirer({S1_KEY: ["{}", reply(good_stage1())]})
    result = run_stages(acquirer, STAGES)
    assert result.requests == 2 and len(result.snapshot.losses) == 3
    assert "rejected for these problems" in acquirer.requests[1].user


def test_goal_refs_to_ids_no_record_defines_are_corrected_with_the_defined_ids():
    # A recorded reply wrote kind "value" only, then cited G1, G2.
    out = good_stage1()
    funcs = tuple(
        f.model_copy(update={"goal_refs": ("G1", "G2")}) for f in out.system_functions
    )
    bad = out.model_copy(update={"system_functions": funcs})
    acquirer = FakeAcquirer({S1_KEY: [reply(bad), reply(good_stage1())]})
    result = run_stages(acquirer, STAGES)
    asked = acquirer.requests[1].user
    assert result.requests == 2 and 1 in completed_stages(result.snapshot)
    assert "system_functions.goal_refs names G1, G2" in asked
    assert "defined: VAL1, VAL2" in asked


def test_the_prompt_says_goals_are_values_records():
    assert "no separate goals list" in SYSTEM
    assert "goal_refs lists the temp_ids" in SYSTEM


def test_an_empty_step_one_blocks_the_run_after_the_retries():
    empty = good_stage1().model_copy(
        update={"losses": (), "vulnerabilities": (), "system_constraints": ()}
    )
    empty = empty.model_copy(
        update={
            "risk_dispositions": tuple(
                d.model_copy(update={"loss_refs": ()}) for d in empty.risk_dispositions
            )
        }
    )
    result = run({S1_KEY: [reply(empty)]})
    assert result.stopped == "blocked" and result.stage == 1
    assert result.requests == 3
    assert run_status_of(result.snapshot) == "incomplete"
    assert result.snapshot.losses == ()
    reason = result.snapshot.questions[-1].reason
    assert reason is not None and "invalid_after_corrections" in reason


def test_a_spent_request_cap_stops_the_run_without_blocking():
    result = run({S1_KEY: ["{}"]}, requests=1)
    assert result.stopped == "budget" and result.snapshot.budget_exhausted


def test_the_cap_cuts_and_reports_and_a_risk_without_losses_is_unresolved():
    result = run({S1_KEY: [reply(good_stage1())]}, limits=Limits(max_losses=2))
    snap = result.snapshot
    (finding,) = findings(snap, "purpose.cardinality_capped")
    assert (
        finding.kind == "coverage_gap"
        and "losses: 1 beyond the cap of 2" in finding.message
    )
    third = next(d for d in snap.risk_dispositions if d.risk == "RA3")
    assert third.status == "unresolved" and third.losses == ()
    assert dangling(snap) == ()


def test_the_output_does_not_depend_on_the_run():
    first = run({S1_KEY: [reply(good_stage1())]}).snapshot
    second = run({S1_KEY: [reply(good_stage1())]}).snapshot
    assert first.model_dump_json() == second.model_dump_json()
    assert frozen_digest(first, 1) == frozen_digest(second, 1)


def test_the_input_snapshot_is_not_changed():
    snap = payments_snapshot()
    run({S1_KEY: [reply(good_stage1())]}, snap=snap)
    assert snap.losses == () and snap.questions == ()
