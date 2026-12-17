import asyncio
import json

from helpers import FakeAcquirer, budgets
from s3_helpers import (
    COORDINATION,
    KEYS,
    assistant_reply,
    coordination_reply,
    fake_stage_one,
    fake_stage_two,
    initial,
    replies,
    run_stages,
    span_id,
)

from asago_stpa.model.snapshot import Snapshot, all_records, with_added
from asago_stpa.model.structure import ControlFlow, Variable
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.prompts.s3 import coordination_prompt
from asago_stpa.pipeline.schemas.s3 import Stage3CoordinationOutput
from asago_stpa.pipeline.stage import DEFAULT_LIMITS, StageSpec
from asago_stpa.pipeline.stages.s3_process_models import STAGE
from asago_stpa.pipeline.stages.s4_facts import left_out
from asago_stpa.pipeline.status import completed_stages, run_status_of
from asago_stpa.pipeline.validators.s3 import (
    controllers_by_ref,
    coordination_candidates,
    coordination_problems,
    needs_coordination,
)
from asago_stpa.pipeline.validators.s3 import (
    coordination_candidates as candidates,
)
from asago_stpa.resolve import ResolutionEntry, resolve


def stopped() -> Snapshot:
    return run_stages(FakeAcquirer(replies(initial()))).snapshot


def test_one_call_per_controller_and_one_coordination_call():
    acquirer = FakeAcquirer(replies(initial()))
    result = run_stages(acquirer)
    keys = sorted(r.children[0] for r in acquirer.requests)
    assert keys == sorted([KEYS["owner"], KEYS["assistant"], COORDINATION])
    asked = sorted(r.children[0] for r in acquirer.dynamics_requests)
    assert asked == ["stage3_process_dynamics|E-1|", "stage3_process_dynamics|E-2|"]
    assert (result.requests, result.questions) == (5, 5)


def test_the_planted_supplier_list_conflict_is_one_claim_conflict():
    result = run_stages(FakeAcquirer(replies(initial())))
    snap = result.snapshot
    assert (result.stopped, result.stage) == ("checkpoint", 3)
    assert completed_stages(snap) == frozenset({1, 2, 3})
    (conflict,) = snap.claim_conflicts
    assert (conflict.id, conflict.attribute, conflict.rule) == (
        "CCF-1",
        "freshness",
        "single_valued",
    )
    cited = {
        c.id: {e.ref for e in c.evidence}
        for c in snap.claims
        if c.id in {ref for ref, _ in conflict.claims}
    }
    monthly, nightly = span_id(snap, "once a month"), span_id(snap, "every night")
    assert sorted(map(tuple, map(sorted, cited.values()))) == sorted(
        [(monthly,), (nightly,)]
    )
    assert run_status_of(snap) == "incomplete"


def test_one_reading_of_the_cadence_is_no_conflict():
    snap = initial()
    body = json.loads(assistant_reply(snap).strip("`").removeprefix("json\n"))
    body["belief_updates"][0]["freshness_claims"].pop()
    answers = {**replies(snap), KEYS["assistant"]: [json.dumps(body)]}
    result = run_stages(FakeAcquirer(answers))
    assert result.snapshot.claim_conflicts == ()
    assert result.stopped == "done"
    assert run_status_of(result.snapshot) == "closed"


def test_records_are_linked_and_grounded():
    snap = stopped()
    names = {v.id: (v.subject, v.name) for v in snap.variables}
    assert names["X-1"] == ("E-1", "The invoice is genuine")
    assert names["X-2"] == ("E-2", "The payee is a known supplier")
    by_variable = {b.represents[0]: b.holder for b in snap.beliefs if b.holder == "R-1"}
    assert by_variable == {"X-2": "R-1", "X-3": "R-1"}
    assert {(u.flow, u.belief) for u in snap.belief_updates} == {
        ("IF-1", "B-2"),
        ("IF-1", "B-3"),
        ("IF-2", "B-5"),
    }
    assert [(a.variable, a.condition, a.status) for a in snap.loop_assessments] == [
        ("X-1", "observability", "not_satisfied"),
        ("X-2", "observability", "satisfied"),
        ("X-3", "observability", "not_assessable"),
        ("X-4", "observability", "not_satisfied"),
    ]
    assert snap.loop_assessments[1].satisfied_by == ("IF-1",)
    domains = {
        c.subject: set(c.scope.items) for c in snap.claims if c.attribute == "domain"
    }
    assert domains["X-2"] == {"known supplier", "not a known supplier"}


def test_the_claims_sit_on_the_update_of_the_first_belief_only():
    snap = stopped()
    fresh = [c for c in snap.claims if c.attribute == "freshness"]
    assert {(c.subject, tuple(c.scope.items)) for c in fresh} == {("BU-1", ("B-2",))}


def test_stage_three_never_fills_the_information_items():
    snap = stopped()
    assert all(item.describes == () for item in snap.information_items)


def test_undocumented_feedback_is_a_finding_and_no_question_dangles():
    snap = stopped()
    rules = {(f.rule, f.subjects) for f in snap.findings}
    assert ("structure.feedback_undocumented", ("B-1",)) in rules
    assert ("structure.feedback_undocumented", ("E-1",)) in rules
    assert {q.status for q in snap.questions} == {"answered"}


def test_an_inconsistent_coordination_answer_raises_a_finding():
    snap = initial()
    answers = {**replies(snap), COORDINATION: [coordination_reply("inconsistent")]}
    found = run_stages(FakeAcquirer(answers)).snapshot
    (assessment,) = found.coordination_assessments
    assert (assessment.subject_kind, assessment.subjects) == (
        "shared_responsibility",
        ("R-4",),
    )
    assert any(f.rule == "coordination.models_inconsistent" for f in found.findings)


def test_a_failed_controller_is_isolated():
    answers = {**replies(initial()), KEYS["owner"]: ["not json"]}
    result = run_stages(FakeAcquirer(answers))
    snap = result.snapshot
    unknown = [q for q in snap.questions if q.status == "unknown"]
    assert [q.key.subject for q in unknown] == ["E-1"]
    assert unknown[0].reason.startswith("invalid_after_corrections")
    assert {v.subject for v in snap.variables} == {"E-2"}
    gap = [f for f in snap.findings if f.subjects == ("E-1",)]
    assert gap and "was not obtained" in gap[0].message
    assert gap[0].rule == "structure.process_model_missing"
    assert result.stopped == "checkpoint"


def test_a_reply_over_the_variable_cap_gets_one_correction():
    snap = initial()
    body = json.loads(assistant_reply(snap).strip("`").removeprefix("json\n"))
    good = json.dumps(body)
    body["variables"] = [
        {"temp_id": f"w{n}", "name": f"Fact {n}", "domain_values": [], "spans": []}
        for n in range(13)
    ]
    answers = {**replies(snap), KEYS["assistant"]: [json.dumps(body), good]}
    acquirer = FakeAcquirer(answers)
    result = run_stages(acquirer)
    sent = [r for r in acquirer.requests if r.children[0] == KEYS["assistant"]]
    assert [r.attempt for r in sent] == [0, 1]
    assert "13 variables" in sent[1].user
    assert len(result.snapshot.claim_conflicts) == 1


def test_the_bytes_do_not_depend_on_the_completion_order():
    snap = initial()
    forward = FakeAcquirer(replies(snap), {KEYS["owner"]: 0.03})
    backward = FakeAcquirer(replies(snap), {KEYS["assistant"]: 0.03})
    a = run_stages(forward).snapshot.model_dump_json()
    b = run_stages(backward).snapshot.model_dump_json()
    assert a == b


def entry(snap: Snapshot, sha: str) -> ResolutionEntry:
    (conflict,) = snap.claim_conflicts
    kept = conflict.claims[0][0]
    return ResolutionEntry(
        conflict=conflict.id,
        bundle_sha256=sha,
        claims=conflict.claims,
        outcome="keep",
        keep=(kept,),
        reason="The monthly paste is the practice that stands today.",
    )


def test_resolve_clears_the_conflict_in_one_step_and_the_run_resumes_at_stage_four():
    first = FakeAcquirer(replies(initial()))
    snap = run_stages(first).snapshot
    resolved = resolve(snap, [entry(snap, "abc")], "reviewer", "abc")
    assert [c.id for c in resolved.claim_conflicts] == ["CCF-1"]
    ran = []

    async def fourth(snap, ctx):
        ran.append(len(snap.requests))
        return snap

    again = FakeAcquirer({})
    result = run_stages(
        again, resolved, StageSpec(number=4, name="stage4_ucas", run=fourth)
    )
    assert again.requests == []
    assert ran == [5]
    assert (result.stopped, result.snapshot.claim_conflicts) == (
        "done",
        resolved.claim_conflicts,
    )
    assert completed_stages(result.snapshot) == frozenset({1, 2, 3, 4, 5})
    assert run_status_of(result.snapshot) == "closed"


def test_an_unresolved_snapshot_stops_at_stage_three_and_asks_nothing():
    snap = stopped()
    again = FakeAcquirer({})
    result = run_stages(again, snap)
    assert (result.stopped, result.stage) == ("checkpoint", 3)
    assert again.requests == []


def test_a_failed_coordination_call_leaves_an_unknown_question_and_a_finding():
    answers = {**replies(initial()), COORDINATION: ["{}"]}
    snap = run_stages(FakeAcquirer(answers)).snapshot
    unknown = [q for q in snap.questions if q.status == "unknown"]
    assert [q.key.action for q in unknown] == ["stage3_coordination"]
    assert snap.coordination_assessments == ()
    assert any(
        "coordination check was not obtained" in f.message for f in snap.findings
    )


def test_a_coordination_reply_with_an_unknown_subject_is_corrected():
    bad = coordination_reply().replace("R-4", "R-99")
    answers = {**replies(initial()), COORDINATION: [bad, coordination_reply()]}
    acquirer = FakeAcquirer(answers)
    snap = run_stages(acquirer).snapshot
    sent = [r for r in acquirer.requests if r.children[0] == COORDINATION]
    assert [r.attempt for r in sent] == [0, 1]
    assert snap.coordination_assessments[0].subjects == ("R-4",)


def single_controller_reply() -> str:
    body = json.loads(coordination_reply())
    body["assessments"][0]["subject_refs"] = ["R-3"]
    return json.dumps(body)


def test_a_single_controller_assessment_is_corrected_then_dropped_with_a_finding():
    bad = single_controller_reply()
    answers = {**replies(initial()), COORDINATION: [bad, bad, bad]}
    acquirer = FakeAcquirer(answers)
    snap = run_stages(acquirer).snapshot
    sent = [r for r in acquirer.requests if r.children[0] == COORDINATION]
    assert [r.attempt for r in sent] == [0, 1, 2]
    assert snap.coordination_assessments == ()
    assert any(f.rule == "coordination.assessment_dropped" for f in snap.findings)
    assert not any(f.rule == "coordination.models_inconsistent" for f in snap.findings)


def test_a_multi_controller_assessment_is_kept_without_a_correction():
    acquirer = FakeAcquirer(replies(initial()))
    snap = run_stages(acquirer).snapshot
    sent = [r for r in acquirer.requests if r.children[0] == COORDINATION]
    assert len(sent) == 1
    assert len(snap.coordination_assessments) == 1
    assert not any(f.rule == "coordination.assessment_dropped" for f in snap.findings)


def test_the_coordination_question_names_the_controllers_it_compares():
    snap = stopped()
    (question,) = [q for q in snap.questions if q.key.text() == COORDINATION]
    assert question.subjects == ("E-1", "E-2")
    assert all(a.derived_from[0].rev == 0 for a in snap.variables[:1])


def test_a_single_controller_assessment_citing_a_span_ref_is_still_dropped():
    snap = initial()
    body = json.loads(coordination_reply())
    body["assessments"][0].update(
        subject_kind="shared_process_model",
        subject_refs=["R-3", snap.spans[0].id],
        answer="inconsistent",
    )
    bad = json.dumps(body)
    answers = {**replies(snap), COORDINATION: [bad, bad, bad]}
    found = run_stages(FakeAcquirer(answers)).snapshot
    assert found.coordination_assessments == ()
    assert any(f.rule == "coordination.assessment_dropped" for f in found.findings)
    assert not any(f.rule == "coordination.models_inconsistent" for f in found.findings)


def wide_reply(snap: Snapshot) -> str:
    body = json.loads(assistant_reply(snap).strip("`").removeprefix("json\n"))
    body["variables"][0]["domain_values"] = ["a", "b", "c", "d"]
    return json.dumps(body)


def has_wide_domain(snap: Snapshot) -> set[str]:
    return {
        c.subject
        for c in snap.claims
        if c.attribute == "domain" and len(c.scope.items) == 4
    }


def test_a_wide_variable_is_corrected_twice_then_kept_and_stage_four_records_it():
    snap = initial()
    wide = wide_reply(snap)
    acquirer = FakeAcquirer({**replies(snap), KEYS["assistant"]: [wide, wide, wide]})
    out = run_stages(acquirer).snapshot
    sent = [r for r in acquirer.requests if r.children[0] == KEYS["assistant"]]
    assert [r.attempt for r in sent] == [0, 1, 2]
    assert "give at most 3" in sent[1].user
    wide_ids = has_wide_domain(out)
    assert wide_ids
    notes = [
        why
        for a in out.control_actions
        for var, why in left_out(out, a)
        if var in wide_ids
    ]
    assert notes and all("4 values" in n for n in notes)


def test_a_wide_variable_corrected_on_the_first_retry_is_not_kept():
    snap = initial()
    answers = {
        **replies(snap),
        KEYS["assistant"]: [wide_reply(snap), assistant_reply(snap)],
    }
    acquirer = FakeAcquirer(answers)
    out = run_stages(acquirer).snapshot
    sent = [r for r in acquirer.requests if r.children[0] == KEYS["assistant"]]
    assert [r.attempt for r in sent] == [0, 1]
    assert not has_wide_domain(out)


def three_candidates() -> Snapshot:
    snap = stopped()
    return with_added(
        snap,
        Variable(
            id="X-90",
            subject="E-1",
            name=next(v.name for v in snap.variables if v.id == "X-2"),
            computed_from_variables=(),
            basis="inference",
        ),
        ControlFlow(
            id="CF-90",
            action="CA-2",
            recipient="E-3",
            via=(),
            role="descriptive",
            basis="inference",
        ),
    )


def test_every_id_the_coordination_prompt_asks_for_is_legal_in_subject_refs():
    snap = three_candidates()
    controllers = ("E-1", "E-2")
    _, user = coordination_prompt(snap, controllers)
    shown = user.split("Allocations:")[0]
    known = {r.id for r in all_records(snap)}
    spans = {s.id for s in snap.spans}
    holders = controllers_by_ref(snap, controllers)
    found = candidates(snap, controllers)
    (_, fact_ids, _) = found.facts[0]
    beliefs = [b.id for b in snap.beliefs if set(fact_ids) & set(b.represents)]
    asked = {
        "shared_responsibility": [found.responsibilities[0][0]],
        "shared_process_model": [*fact_ids, *beliefs],
        "multi_process": list(found.processes[0][1]),
    }
    for kind, refs in asked.items():
        assert refs and all(ref in shown for ref in refs), kind
        for given in (refs, [*refs, "SP-1"]):
            body = json.loads(coordination_reply())
            body["assessments"][0].update(subject_kind=kind, subject_refs=given)
            out = Stage3CoordinationOutput.model_validate(body)
            assert coordination_problems(out, known, spans, holders) == (), kind


def test_a_differently_named_pair_across_two_controllers_is_assessable():
    snap = stopped()
    controllers = ("E-1", "E-2")
    holders = controllers_by_ref(snap, controllers)
    known = {r.id for r in all_records(snap)}
    spans = {s.id for s in snap.spans}
    one = next(v.id for v in snap.variables if v.subject == "E-1")
    two = next(v.id for v in snap.variables if v.subject == "E-2")
    assert holders[one] == frozenset({"E-1"}) and holders[two] == frozenset({"E-2"})
    body = json.loads(coordination_reply())
    body["assessments"][0].update(
        subject_kind="shared_process_model", subject_refs=[one, two]
    )
    out = Stage3CoordinationOutput.model_validate(body)
    assert coordination_problems(out, known, spans, holders) == ()


def test_a_pair_of_one_controllers_variables_is_corrected():
    snap = stopped()
    controllers = ("E-1", "E-2")
    holders = controllers_by_ref(snap, controllers)
    known = {r.id for r in all_records(snap)}
    spans = {s.id for s in snap.spans}
    own = [v.id for v in snap.variables if v.subject == "E-2"][:2]
    assert len(own) == 2
    body = json.loads(coordination_reply())
    body["assessments"][0].update(subject_kind="shared_process_model", subject_refs=own)
    out = Stage3CoordinationOutput.model_validate(body)
    assert "fewer than two" in coordination_problems(out, known, spans, holders)[0]


def test_the_prompt_groups_each_controllers_variables_under_its_name():
    _, user = coordination_prompt(stopped(), ("E-1", "E-2"))
    block = user.split("Process models, by controller:\n")[1].split("Control flows:")[0]
    owner, assistant = block.split("\n\nE-2 ")
    assert owner.startswith("E-1 The business owner:\nX-1: The invoice is genuine")
    assert assistant.startswith("The accounts assistant:\nX-2: ")
    assert "Beliefs: B-" in assistant


def test_two_controllers_make_the_call_even_with_no_candidate():
    snap = stopped()
    solo = snap.model_copy(
        update={"allocations": tuple(a for a in snap.allocations if a.id != "AL-5")}
    )
    assert needs_coordination(("E-1", "E-2"))
    assert not needs_coordination(("E-2",))
    _, user = coordination_prompt(solo, ("E-1", "E-2"))
    assert "Subjects to assess" not in user
    assert "Process models, by controller:" in user


def test_an_empty_coordination_reply_passes_without_correction():
    snap = initial()
    answers = {**replies(snap), COORDINATION: [json.dumps({"assessments": []})]}
    acquirer = FakeAcquirer(answers)
    result = run_stages(acquirer)
    sent = [r for r in acquirer.requests if r.children[0] == COORDINATION]
    assert [r.attempt for r in sent] == [0]
    assert not any(
        f.rule == "coordination.models_inconsistent" for f in result.snapshot.findings
    )


def belief_of(snap: Snapshot, controller: str) -> str:
    held = {a.responsibility for a in snap.allocations if a.holder == controller}
    return next(b.id for b in snap.beliefs if b.holder in held)


def pair_problems(snap: Snapshot, refs: list[str]) -> tuple[str, ...]:
    controllers = ("E-1", "E-2")
    body = json.loads(coordination_reply())
    body["assessments"][0].update(
        subject_kind="shared_process_model", subject_refs=refs
    )
    out = Stage3CoordinationOutput.model_validate(body)
    return coordination_problems(
        out,
        {r.id for r in all_records(snap)},
        {s.id for s in snap.spans},
        controllers_by_ref(snap, controllers),
    )


def test_a_variable_of_one_controller_with_a_belief_of_the_other_is_a_pair():
    snap = stopped()
    own = next(v.id for v in snap.variables if v.subject == "E-1")
    assert pair_problems(snap, [own, belief_of(snap, "E-2")]) == ()


def test_a_variable_with_a_belief_of_its_own_controller_is_not_a_pair():
    snap = stopped()
    own = next(v.id for v in snap.variables if v.subject == "E-2")
    problems = pair_problems(snap, [own, belief_of(snap, "E-2")])
    assert "fewer than two" in problems[0]


def test_the_prompt_shows_each_variable_with_its_beliefs_and_their_responsibility():
    _, user = coordination_prompt(stopped(), ("E-1", "E-2"))
    assert "X-2: The payee is a known supplier. Beliefs: B-2 (under R-1)" in user
    assert "X-1: The invoice is genuine. Beliefs: B-1 (under R-3)" in user


def test_two_controllers_without_a_candidate_still_make_the_coordination_request():
    async def without_shared(snap, ctx):
        full = await fake_stage_two(snap, ctx)
        return full.model_copy(
            update={"allocations": tuple(a for a in full.allocations if a.id != "AL-5")}
        )

    specs = (
        StageSpec(number=1, name="stage1_purpose", run=fake_stage_one),
        StageSpec(number=2, name="stage2_structure", run=without_shared),
        STAGE,
    )
    acquirer = FakeAcquirer(replies(initial()))
    result = asyncio.run(
        run_pipeline(initial(), acquirer, budgets(), DEFAULT_LIMITS, None, specs)
    )
    assert (
        coordination_candidates(result.snapshot, ("E-1", "E-2")).responsibilities == ()
    )
    assert COORDINATION in {r.children[0] for r in acquirer.requests}


def unbacked_replies() -> dict[str, list[str]]:
    body = json.loads(assistant_reply(initial()).strip("`").removeprefix("json\n"))
    body["belief_updates"][1]["flow_ref"] = None
    body["belief_updates"][1]["evidence_status"] = "inferred"
    text = json.dumps(body)
    return {**replies(initial()), KEYS["assistant"]: [text, text, text]}


def test_a_process_model_with_an_unbacked_update_is_kept_with_a_finding():
    result = run_stages(FakeAcquirer(unbacked_replies()))
    snap = result.snapshot
    assert any(v.subject == "E-2" for v in snap.variables)
    (finding,) = [f for f in snap.findings if f.rule == "structure.update_unbacked"]
    assert finding.subjects[0].startswith("B-")
    assert "E-2" in finding.message
    assert finding.message.endswith(
        "so the update that tells it is recorded as unstated."
    )
    assert not any(
        f.rule == "structure.feedback_undocumented" and "was not obtained" in f.message
        for f in snap.findings
    )


UNTYPED = {"update_interval": None, "max_observation_age": None}


def self_conflict_replies(status: str = "inferred") -> dict[str, list[str]]:
    body = json.loads(assistant_reply(initial()).strip("`").removeprefix("json\n"))
    update = body["belief_updates"][0]
    update["evidence_status"] = status
    first, second = update["freshness_claims"]
    update["freshness_claims"] = [
        {**first, "update_guarantee": "on_change", **UNTYPED},
        {**second, "update_guarantee": "none", **UNTYPED},
    ]
    text = json.dumps(body)
    return {**replies(initial()), KEYS["assistant"]: [text, text, text]}


def test_a_self_contradicting_inferred_update_is_pruned_with_a_finding():
    result = run_stages(FakeAcquirer(self_conflict_replies()))
    snap = result.snapshot
    (finding,) = [
        f for f in snap.findings if f.rule == "structure.freshness_self_conflict_pruned"
    ]
    assert finding.subjects[0].startswith("B-") and "E-2" in finding.message
    assert not snap.claim_conflicts
    guarantees = [
        c.value.update_guarantee
        for c in snap.claims
        if c.attribute == "freshness" and c.basis == "inference"
    ]
    assert guarantees == ["on_change"]


def test_a_self_contradicting_evidenced_update_is_pruned_with_a_finding():
    snap = run_stages(FakeAcquirer(self_conflict_replies("evidenced"))).snapshot
    assert [f.rule for f in snap.findings].count(
        "structure.freshness_self_conflict_pruned"
    ) == 1
    assert not snap.claim_conflicts
    guarantees = [
        c.value.update_guarantee
        for c in snap.claims
        if c.attribute == "freshness" and c.basis == "source"
    ]
    assert guarantees == ["on_change"]
