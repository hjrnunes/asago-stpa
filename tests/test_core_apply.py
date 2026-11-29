"""Tests for applying a candidate delta to a snapshot, step by step and whole."""

import json
import re

import pytest
from contract.builders import payments_complete
from core_helpers import (
    FIRST_RISK,
    SECOND_RISK,
    access_claim,
    asked,
    attack_reply,
    delta_of,
    flat_of,
    freshness_claim,
    gap_replies,
    reprepared,
    submission,
    submission_raw,
    three_replies,
    use_spec,
)
from ledger import ledger_helpers as h
from pydantic import BaseModel

from asago_stpa.core import (
    StaleBase,
    _cites_edits,
    _current_deps,
    _edit_refs,
    _sole,
    add_outputs,
    allocate_handles,
    already_applied,
    apply,
    bind_answers,
    change_of,
    check,
    compile_submission,
    failure_delta,
    finish,
    record_conflicts,
    run_deterministic,
    split_rejected,
)
from asago_stpa.delta import CandidateDelta, Edit, NewRecord, QuestionUpdate
from asago_stpa.ids import next_ids
from asago_stpa.ledger.generate import questions_for
from asago_stpa.logic.availability import ref_satisfied, unavailable_ids
from asago_stpa.logic.checks import (
    check_risk_loss_tracing,
    check_scenario_grounding,
    check_structure,
    check_variable_hierarchy,
)
from asago_stpa.logic.ledger_state import Change
from asago_stpa.method.define_purpose import vulnerability_read
from asago_stpa.method.registry import by_name
from asago_stpa.model.base import ProvenanceRef, QuestionDeps, references
from asago_stpa.model.claims import AccessValue, Claim, ClaimScope, DomainValue
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import Answer, DeterministicRun, Question, QuestionKey
from asago_stpa.model.purpose import Loss, RiskDisposition, Vulnerability
from asago_stpa.model.snapshot import (
    TABLES,
    Snapshot,
    all_records,
    find,
    get,
    with_added,
    with_replaced,
)
from asago_stpa.model.structure import ResponsibilityAllocation
from asago_stpa.replies.compile import DecodeFailure

HANDLE = re.compile(r"^n[0-9]+$")


def _provenance(value):
    """Every provenance reference that `value` holds, at any depth."""
    if isinstance(value, ProvenanceRef):
        return [value]
    if isinstance(value, tuple):
        return [ref for item in value for ref in _provenance(item)]
    if isinstance(value, BaseModel):
        return [
            ref
            for name in type(value).model_fields
            for ref in _provenance(getattr(value, name))
        ]
    return []


def _bare(payments_input):
    return Snapshot(input=payments_input)


def _loss(handle, statement="A loss."):
    return Loss(id=handle, statement=statement, from_values=(), from_risks=())


def _vulnerability(handle, losses):
    return Vulnerability(
        id=handle,
        system="The assistant",
        condition="The assistant pays without approval.",
        losses=losses,
        about=(),
        parent=None,
    )


def _answer(handle, key=None):
    key = key or QuestionKey(action="define_scope", subject="doc-use-case")
    return Answer(
        id=handle,
        question=key,
        request_id="req-x",
        content_digest="c",
        payload_json="{}",
        premises=QuestionDeps(),
    )


# apply.


def test_reapplying_same_submission_is_a_noop(snap, some_delta):
    once = apply(snap, some_delta)
    assert apply(once, some_delta) == once
    assert once.rev == snap.rev + 1
    again = apply(once, some_delta)
    assert again.model_dump_json() == once.model_dump_json()
    assert again is once
    key = f"{some_delta.request_id}|{some_delta.content_digest}"
    assert key in once.applied_submissions
    assert len(once.requests) == 1


def test_the_same_request_with_another_reply_is_applied(snap, some_delta):
    once = apply(snap, some_delta)
    other = some_delta.model_copy(
        update={"content_digest": "another", "base_rev": once.rev}
    )
    twice = apply(once, other)
    assert twice.rev == once.rev + 1
    assert len(twice.answers) == 2 * len(once.answers)
    assert len(twice.applied_submissions) == 2


def test_any_base_mismatch_is_rejected(snap, some_delta):
    with pytest.raises(StaleBase):
        apply(snap.model_copy(update={"rev": snap.rev + 1}), some_delta)
    once = apply(snap, some_delta)
    fresh = some_delta.model_copy(update={"request_id": "req-fresh"})
    with pytest.raises(StaleBase, match="revision 0.*revision 1"):
        apply(once, fresh)
    ahead = fresh.model_copy(update={"base_rev": 2})
    with pytest.raises(StaleBase, match="revision 2.*revision 1"):
        apply(once, ahead)
    with pytest.raises(StaleBase):
        apply(snap, ahead)
    assert issubclass(StaleBase, ValueError)


def test_a_delta_without_a_request_is_never_applied_twice(payments_input):
    snap = _bare(payments_input)
    delta = CandidateDelta(new=(NewRecord(handle="n1", record=_loss("n1")),))
    once = apply(snap, delta)
    twice = apply(once, delta.model_copy(update={"base_rev": once.rev}))
    assert [loss.id for loss in twice.losses] == ["L-1", "L-2"]
    assert once.applied_submissions == frozenset()
    assert twice.rev == 2


def test_a_loss_and_the_vulnerability_that_cites_it_get_canonical_ids(payments_input):
    snap = _bare(payments_input)
    delta = CandidateDelta(
        base_rev=snap.rev,
        new=(
            NewRecord(handle="n1", record=_loss("n1")),
            NewRecord(handle="n2", record=_vulnerability("n2", ("n1",))),
        ),
    )
    after = apply(snap, delta)
    assert after.losses[-1].id == "L-1"
    assert after.vulnerabilities[-1].id == "V-1"
    assert after.vulnerabilities[-1].losses == ("L-1",)


def test_handles_get_canonical_ids(snap, delta_with_handles):
    after = apply(snap, delta_with_handles)
    assert after.losses[-1].id == "L-1" and after.vulnerabilities[-1].losses == ("L-1",)
    assert [loss.id for loss in after.losses] == ["L-1"]
    assert [v.id for v in after.vulnerabilities] == ["V-1"]
    for record in all_records(after):
        assert not HANDLE.match(record.id)
        assert not [ref for _, ref in references(record) if HANDLE.match(ref)]


def test_answer_is_not_staled_by_its_own_revision(snap_vuln_review, delta_rewrite_vuln):
    after = apply(snap_vuln_review, delta_rewrite_vuln)
    q = question(after, "review_vulnerability_wording", "V-1")
    assert q.status == "answered"
    assert ref_satisfied(after, ProvenanceRef(kind="answer", ref=q.answer, rev=0))
    assert q.answer == "ANS-1"
    assert after.vulnerabilities[0].rev == 1
    assert after.vulnerabilities[0].condition.endswith("without approval.")
    assert q.deps.records == ()
    assert (
        dict(q.deps.collections)["vulnerabilities"]
        == (vulnerability_read(after.vulnerabilities[0])[1])
    )
    assert after.answers[0].premises == q.deps


def test_an_answer_that_edits_a_record_stays_available(
    snap_vuln_review, delta_rewrite_vuln
):
    after = apply(snap_vuln_review, delta_rewrite_vuln)
    (answer,) = after.answers
    (finding,) = after.findings
    assert [(p.ref, p.rev) for p in answer.derived_from] == [("V-1", 1)]
    assert not {answer.id, finding.id, "V-1"} & unavailable_ids(after)


def test_an_answer_that_edited_a_record_goes_stale_when_the_record_moves_on(
    snap_vuln_review, delta_rewrite_vuln
):
    after = apply(snap_vuln_review, delta_rewrite_vuln)
    (vulnerability,) = (v for v in after.vulnerabilities if v.id == "V-1")
    moved = with_replaced(
        after, vulnerability.model_copy(update={"rev": vulnerability.rev + 1})
    )
    assert {after.answers[0].id, after.findings[0].id} <= unavailable_ids(moved)


def test_an_answer_rests_on_the_revision_of_a_record_it_sets_a_field_of():
    cited = '[{"kind":"answer","ref":"n1","rev":0}]'
    edits = (
        Edit(id="V-1", rev=0, fields=(("condition", '"x"'),)),
        Edit(id="V-2", rev=3, fields=(("condition", '"x"'), ("derived_from", cited))),
    )
    assert [(p.kind, p.ref, p.rev) for p in _edit_refs(edits)] == [
        ("record", "V-1", 1),
        ("record", "V-2", 4),
    ]


def test_an_answer_does_not_rest_on_a_record_it_only_cites_again():
    cited = '[{"kind":"answer","ref":"n1","rev":0}]'
    edit = Edit(id="X-1", rev=1, fields=(("derived_from", cited),))
    assert _edit_refs((edit,)) == ()


def test_the_records_of_a_delta_cite_a_record_it_edits_at_the_revision_it_makes():
    read = ProvenanceRef(kind="record", ref="V-1", rev=0)
    other_revision = ProvenanceRef(kind="record", ref="V-1", rev=3)
    other_record = ProvenanceRef(kind="record", ref="V-2", rev=0)
    same_name = ProvenanceRef(kind="answer", ref="V-1", rev=0)
    cited = (read, other_revision, other_record, same_name)
    finding = Finding(
        id="n1",
        rule="structure.review_note",
        kind="review",
        severity="info",
        subjects=(),
        derived_from=cited,
        status="open",
        message="Look.",
    )
    delta = CandidateDelta(
        new=(
            NewRecord(
                handle="n2",
                record=Loss(
                    id="n2",
                    statement="s",
                    from_values=(),
                    from_risks=(),
                    derived_from=cited,
                ),
            ),
        ),
        claims=(
            freshness_claim("n3", "polled", "day").model_copy(
                update={"derived_from": cited}
            ),
        ),
        findings=(finding,),
        runs=(_run("n4", *cited),),
        edits=(Edit(id="V-1", rev=0, fields=(("condition", '"x"'),)),),
    )
    done = _cites_edits(delta)
    moved = (
        ProvenanceRef(kind="record", ref="V-1", rev=1),
        other_revision,
        other_record,
        same_name,
    )
    assert done.new[0].record.derived_from == moved
    assert done.new[0].handle == "n2"
    assert done.claims[0].derived_from == moved
    assert done.findings[0].derived_from == moved
    assert done.runs[0].derived_from == moved
    assert done.edits == delta.edits


def test_an_edit_that_only_cites_again_moves_no_citation_on():
    read = ProvenanceRef(kind="record", ref="V-1", rev=0)
    cited = '[{"kind":"answer","ref":"n1","rev":0}]'
    delta = CandidateDelta(
        claims=(
            freshness_claim("n1", "polled", "day").model_copy(
                update={"derived_from": (read,)}
            ),
        ),
        edits=(Edit(id="V-1", rev=0, fields=(("derived_from", cited),)),),
    )
    assert _cites_edits(delta) == delta


def test_a_delta_with_no_edit_keeps_what_its_records_cite():
    read = ProvenanceRef(kind="record", ref="V-1", rev=0)
    delta = CandidateDelta(
        claims=(
            freshness_claim("n1", "polled", "day").model_copy(
                update={"derived_from": (read,)}
            ),
        ),
    )
    assert _cites_edits(delta) == delta


def test_an_edit_moves_the_questions_that_read_the_record(
    snap_vuln_review, delta_rewrite_vuln
):
    reader = Question(
        key=QuestionKey(action="define_scope", subject="doc-use-case"),
        status="answered",
        deps=QuestionDeps(records=(("V-1", 0),)),
        subjects=(),
        template_hash="t",
    )
    snap = snap_vuln_review.model_copy(
        update={"questions": (*snap_vuln_review.questions, reader)}
    )
    after = apply(snap, delta_rewrite_vuln)
    held = {q.key: q for q in after.questions}
    assert held[reader.key].status == "stale"
    assert held[reader.key].answer is None


def test_conflict_detected_after_apply(snap_with_monthly_claim, delta_nightly_claim):
    after = apply(snap_with_monthly_claim, delta_nightly_claim)
    assert after.claim_conflicts and any(
        f.rule == "claims.conflicting" for f in after.findings
    )
    snap = snap_with_monthly_claim
    (conflict,) = after.claim_conflicts
    assert conflict.id == "CCF-1"
    assert conflict.claims == (("CL-1", 0), ("CL-2", 0))
    (finding,) = [f for f in after.findings if f.rule == "claims.conflicting"]
    assert finding.subjects == ("IF-1",)
    assert finding.status == "open" and finding.severity == "warning"
    assert finding.message == (
        "CCF-1: the claims CL-1, CL-2 on the freshness of IF-1 cannot all hold "
        "together."
    )
    assert finding.dependencies.claims == frozenset({"IF-1|freshness"})
    assert not snap.claim_conflicts


def test_a_delta_without_a_clash_records_no_conflict(snap, delta_three_answers):
    after = apply(snap, delta_three_answers)
    assert after.claim_conflicts == ()
    assert [f for f in after.findings if f.rule == "claims.conflicting"] == []


def test_a_question_that_reads_the_clash_is_blocked(
    snap_with_monthly_claim, delta_nightly_claim
):
    reader = Question(
        key=QuestionKey(action="define_scope", subject="doc-use-case"),
        status="answered",
        deps=QuestionDeps(records=(("IF-1", 0),)),
        subjects=(),
        template_hash="t",
    )
    snap = snap_with_monthly_claim.model_copy(update={"questions": (reader,)})
    after = apply(snap, delta_nightly_claim)
    (blocked,) = after.questions
    assert blocked.status == "blocked_conflict"
    assert blocked.blocked_by == ("CCF-1",)


# already_applied.


def test_already_applied_reads_the_request_and_the_reply(snap, delta_three_answers):
    snap, delta = snap, delta_three_answers
    assert not already_applied(snap, delta)
    held = snap.model_copy(
        update={"applied_submissions": frozenset({f"req-1|{delta.content_digest}"})}
    )
    assert already_applied(held, delta)
    assert not already_applied(held, delta.model_copy(update={"content_digest": "x"}))
    assert not already_applied(held, delta.model_copy(update={"request_id": "req-2"}))


def test_a_delta_that_names_no_request_is_not_applied(snap):
    held = snap.model_copy(update={"applied_submissions": frozenset({"|"})})
    assert not already_applied(held, CandidateDelta())


# allocate_handles.


def _handles_in(delta):
    """Every handle that a record of the delta holds as an id, a reference or a
    provenance reference."""
    found = []
    for record in (*(n.record for n in delta.new), *delta.answers, *delta.claims):
        found.append(record.id)
        found.extend(ref for _, ref in references(record))
        found.extend(ref.ref for ref in _provenance(record.derived_from))
    return [item for item in found if HANDLE.match(item)]


def test_allocate_handles_numbers_each_type_after_the_snapshot(
    snap, delta_three_answers
):
    done = allocate_handles(snap, delta_three_answers)
    assert [n.handle for n in done.new] == ["L-1", "RD-1", "L-2", "RD-2", "L-3"]
    assert [n.record.id for n in done.new] == [n.handle for n in done.new]
    assert [a.id for a in done.answers] == ["ANS-1", "ANS-2", "ANS-3"]
    assert [u.answer for u in done.question_updates] == ["ANS-1", "ANS-2", "ANS-3"]
    assert done.new[1].record.losses == ("L-1",)
    assert done.new[3].record.losses == ("L-2",)
    cited = [
        p.ref for n in done.new for p in n.record.derived_from if p.kind == "answer"
    ]
    assert cited == ["ANS-1", "ANS-1", "ANS-2", "ANS-2", "ANS-3"]
    assert _handles_in(done) == []
    assert not [h for h in _handles_in(delta_three_answers) if h == "n0"]


def test_allocate_handles_leaves_the_snapshot_and_the_request_alone(
    snap, delta_three_answers
):
    before = snap.model_dump_json()
    done = allocate_handles(snap, delta_three_answers)
    assert snap.model_dump_json() == before
    assert done.request == delta_three_answers.request
    assert done.change == delta_three_answers.change
    assert (done.request_id, done.base_rev) == ("req-1", 0)


def test_allocate_handles_follows_a_run_and_a_finding(payments_input):
    snap = _bare(payments_input)
    answer_ref = ProvenanceRef(kind="answer", ref="n0", rev=0)
    run_ref = ProvenanceRef(kind="deterministic", ref="n0", rev=0)
    delta = CandidateDelta(
        base_rev=0,
        answers=(_answer("n4"),),
        new=(
            NewRecord(
                handle="n1",
                record=_loss("n1").model_copy(update={"derived_from": (answer_ref,)}),
            ),
        ),
        findings=(
            Finding(
                id="n2",
                rule="structure.review_note",
                kind="review",
                severity="info",
                subjects=("n1",),
                derived_from=(run_ref,),
                status="open",
                message="Look at it.",
            ),
        ),
        runs=(
            DeterministicRun(
                id="n3",
                action="seed_scenarios",
                subject="SD-1",
                deps=QuestionDeps(),
                input_digest="d",
                outcome="produced",
                outputs=("n1",),
                findings=("n2",),
            ),
        ),
    )
    done = allocate_handles(snap, delta)
    (run,) = done.runs
    assert (run.id, run.outputs, run.findings) == ("DR-1", ("L-1",), ("FND-1",))
    (finding,) = done.findings
    assert finding.subjects == ("L-1",)
    assert finding.derived_from == (
        ProvenanceRef(kind="deterministic", ref="DR-1", rev=0),
    )
    cited = done.new[0].record.derived_from
    assert cited == (ProvenanceRef(kind="answer", ref="ANS-1", rev=0),)


def test_allocate_handles_follows_a_handle_into_a_claim_scope(payments_input):
    snap = _bare(payments_input)
    claim = freshness_claim("n2", "polled", "day").model_copy(
        update={"scope": ClaimScope(items=frozenset({"n1", "IF-1"}))}
    )
    delta = CandidateDelta(
        new=(NewRecord(handle="n1", record=_loss("n1")),), claims=(claim,)
    )
    done = allocate_handles(snap, delta)
    assert done.claims[0].id == "CL-1"
    assert done.claims[0].scope.items == frozenset({"L-1", "IF-1"})


@pytest.mark.parametrize("answers", [0, 2])
def test_a_pending_reference_needs_exactly_one_answer(payments_input, answers):
    cited = ProvenanceRef(kind="answer", ref="n0", rev=0)
    loss = _loss("n1").model_copy(update={"derived_from": (cited,)})
    held = tuple(_answer(f"n{n}") for n in range(2, 2 + answers))
    delta = CandidateDelta(new=(NewRecord(handle="n1", record=loss),), answers=held)
    with pytest.raises(ValueError, match="n0.*no answer"):
        allocate_handles(_bare(payments_input), delta)


def test_a_handle_that_names_two_records_is_refused(payments_input):
    delta = CandidateDelta(
        new=(
            NewRecord(handle="n1", record=_loss("n1")),
            NewRecord(handle="n1", record=_loss("n1", "Another loss.")),
        )
    )
    with pytest.raises(ValueError, match="n1 names two records"):
        allocate_handles(_bare(payments_input), delta)


def test_a_canonical_id_stays_and_new_ids_skip_it(payments_input):
    snap = _bare(payments_input)
    delta = CandidateDelta(
        new=(
            NewRecord(handle="n1", record=_loss("n1")),
            NewRecord(handle="L-5", record=_loss("L-5")),
            NewRecord(handle="n2", record=_loss("n2")),
        )
    )
    done = allocate_handles(snap, delta)
    assert [n.handle for n in done.new] == ["L-6", "L-5", "L-7"]


# change_of.


def test_change_of_names_the_new_records_and_their_tables(snap, delta_three_answers):
    done = allocate_handles(snap, delta_three_answers)
    change = change_of(snap, done)
    assert change.records == {"L-1", "RD-1", "L-2", "RD-2", "L-3"}
    assert change.collections == {"losses", "risk_dispositions"}
    assert change.claim_pairs == frozenset()
    assert change.sources == change.spec_digests == frozenset()


def test_change_of_names_the_edited_record_and_its_table(
    snap_vuln_review, delta_rewrite_vuln
):
    change = change_of(snap_vuln_review, delta_rewrite_vuln)
    assert change.records == {"V-1"}
    assert change.collections == {"vulnerabilities"}


def test_change_of_names_the_pair_of_a_new_claim(
    snap_with_monthly_claim, delta_nightly_claim
):
    done = allocate_handles(snap_with_monthly_claim, delta_nightly_claim)
    change = change_of(snap_with_monthly_claim, done)
    assert change.claim_pairs == {"IF-1|freshness"}
    assert change.collections == {"claims"}
    assert change.records == frozenset()


def test_change_of_names_the_pair_of_an_edited_claim():
    snap = with_added(payments_complete().snapshot, access_claim("CL-1", "A-1"))
    edit = Edit(id="CL-1", rev=0, fields=(("polarity", '"denies"'),))
    change = change_of(snap, CandidateDelta(edits=(edit,)))
    assert change.claim_pairs == {"IF-1|access"}
    assert change.records == {"CL-1"}
    assert change.collections == {"claims"}


def test_change_of_names_only_the_record_of_an_edit_that_cites_again(snap_vuln_review):
    edit = Edit(id="V-1", rev=0, fields=(("derived_from", "[]"),))
    change = change_of(snap_vuln_review, CandidateDelta(edits=(edit,)))
    assert change.records == {"V-1"}
    assert change.collections == frozenset()
    assert change.claim_pairs == frozenset()


def test_change_of_names_the_table_of_an_edit_that_changes_a_field_as_it_cites(
    snap_vuln_review,
):
    fields = (("condition", '"x"'), ("derived_from", "[]"))
    edit = Edit(id="V-1", rev=0, fields=fields)
    change = change_of(snap_vuln_review, CandidateDelta(edits=(edit,)))
    assert change.records == {"V-1"}
    assert change.collections == {"vulnerabilities"}


def test_change_of_names_only_the_record_of_a_claim_that_an_edit_cites_again():
    snap = with_added(payments_complete().snapshot, access_claim("CL-1", "A-1"))
    edit = Edit(id="CL-1", rev=0, fields=(("derived_from", "[]"),))
    change = change_of(snap, CandidateDelta(edits=(edit,)))
    assert change.records == {"CL-1"}
    assert change.claim_pairs == frozenset()
    assert change.collections == frozenset()


def test_change_of_keeps_the_table_of_an_edit_that_changes_beside_one_that_cites():
    snap = with_added(payments_complete().snapshot, access_claim("CL-1", "A-1"))
    cites = Edit(id="V-1", rev=0, fields=(("derived_from", "[]"),))
    changes = Edit(id="CL-1", rev=0, fields=(("polarity", '"denies"'),))
    change = change_of(snap, CandidateDelta(edits=(cites, changes)))
    assert change.records == {"V-1", "CL-1"}
    assert change.collections == {"claims"}
    assert change.claim_pairs == {"IF-1|access"}


def test_change_of_ignores_an_edit_of_a_record_the_snapshot_lacks():
    snap = payments_complete().snapshot
    edit = Edit(id="V-404", rev=0, fields=(("condition", '"x"'),))
    assert change_of(snap, CandidateDelta(edits=(edit,))) == Change()


def test_change_of_adds_what_the_delta_says_it_changes():
    snap = payments_complete().snapshot
    said = Change(
        records=frozenset({"X-9"}),
        claim_pairs=frozenset({"a|b"}),
        collections=frozenset({"tool_catalog"}),
        sources=frozenset({"doc-use-case"}),
        spec_digests=frozenset({"d"}),
    )
    delta = CandidateDelta(
        new=(NewRecord(handle="n1", record=_loss("n1")),), change=said
    )
    change = change_of(snap, delta)
    assert change.records == {"X-9", "n1"}
    assert change.collections == {"tool_catalog", "losses"}
    assert change.claim_pairs == {"a|b"}
    assert change.sources == {"doc-use-case"} and change.spec_digests == {"d"}


def test_change_of_adds_what_the_delta_retires_and_names_it_apart_from_the_records():
    snap = payments_complete().snapshot
    delta = CandidateDelta(change=Change(retired=frozenset({"UCA-9"})))
    change = change_of(snap, delta)
    assert change.retired == {"UCA-9"}
    assert change.records == frozenset()


# add_outputs.


def test_add_outputs_puts_each_record_in_its_table(snap, delta_three_answers):
    snap = snap
    before = snap.model_dump_json()
    done = allocate_handles(snap, delta_three_answers)
    after = add_outputs(snap, done)
    assert [x.id for x in after.losses[-3:]] == ["L-1", "L-2", "L-3"]
    assert [x.id for x in after.risk_dispositions] == ["RD-1", "RD-2"]
    assert [x.id for x in after.answers] == ["ANS-1", "ANS-2", "ANS-3"]
    assert after.requests == (delta_three_answers.request,)
    assert after.rev == snap.rev
    assert snap.model_dump_json() == before


def test_add_outputs_adds_claims_findings_and_runs(payments_input):
    snap = _bare(payments_input)
    finding = Finding(
        id="FND-1",
        rule="structure.review_note",
        kind="review",
        severity="info",
        subjects=(),
        status="open",
        message="Look.",
    )
    run = DeterministicRun(
        id="DR-1",
        action="seed_scenarios",
        subject="SD-1",
        deps=QuestionDeps(),
        input_digest="d",
        outcome="no_output",
        outputs=(),
        findings=(),
    )
    delta = CandidateDelta(
        claims=(freshness_claim("CL-1", "polled", "day"),),
        findings=(finding,),
        runs=(run,),
    )
    after = add_outputs(snap, delta)
    assert (after.claims[0].id, after.findings, after.deterministic_runs) == (
        "CL-1",
        (finding,),
        (run,),
    )
    assert after.requests == ()


def test_add_outputs_applies_an_edit_and_moves_its_revision(
    snap_vuln_review, delta_rewrite_vuln
):
    after = add_outputs(
        snap_vuln_review, allocate_handles(snap_vuln_review, delta_rewrite_vuln)
    )
    edited, other = after.vulnerabilities[0], after.vulnerabilities[1]
    assert (edited.id, edited.rev) == ("V-1", 1)
    assert edited.condition == "The assistant pays an invoice without approval."
    assert edited.system == snap_vuln_review.vulnerabilities[0].system
    assert other == snap_vuln_review.vulnerabilities[1]


def test_add_outputs_refuses_a_record_that_is_not_new(payments_input):
    old = _loss("n1").model_copy(update={"rev": 1})
    with pytest.raises(ValueError, match="n1 is new, so it starts at revision 0"):
        add_outputs(
            _bare(payments_input),
            CandidateDelta(new=(NewRecord(handle="n1", record=old),)),
        )


def test_add_outputs_refuses_an_id_the_snapshot_holds(payments_input):
    snap = with_added(_bare(payments_input), _loss("L-1"))
    delta = CandidateDelta(new=(NewRecord(handle="L-1", record=_loss("L-1")),))
    with pytest.raises(ValueError, match="already holds L-1"):
        add_outputs(snap, delta)


def test_add_outputs_refuses_an_edit_that_does_not_fit(snap_vuln_review):
    snap = snap_vuln_review
    missing = Edit(id="V-404", rev=0, fields=(("condition", '"x"'),))
    with pytest.raises(ValueError, match="V-404 is not a record"):
        add_outputs(snap, CandidateDelta(edits=(missing,)))
    stale = Edit(id="V-1", rev=3, fields=(("condition", '"x"'),))
    with pytest.raises(ValueError, match="V-1 is at revision 0, not 3"):
        add_outputs(snap, CandidateDelta(edits=(stale,)))
    wrong = Edit(id="V-1", rev=0, fields=(("losses", "7"),))
    with pytest.raises(ValueError):
        add_outputs(snap, CandidateDelta(edits=(wrong,)))


# bind_answers.


def _advanced(snap, delta):
    """The snapshot with the output of the delta, before its answers are bound."""
    done = allocate_handles(snap, delta)
    return add_outputs(snap, done), done


def test_bind_answers_sets_premises_and_dependencies(snap, delta_three_answers):
    added, done = _advanced(snap, delta_three_answers)
    bound = bind_answers(added, done)
    spec = by_name("relate_risks_to_losses")
    subjects = {s.key: s for s in spec.enumerate(added)}
    held = {q.key: q for q in bound.questions if q.answer}
    first = held[done.answers[0].question]
    assert (first.status, first.answer) == ("answered", "ANS-1")
    assert first.deps == subjects[FIRST_RISK].deps
    assert bound.answers[0].premises == first.deps
    assert bound.answers[1].premises == subjects[SECOND_RISK].deps
    assert bound.answers[2].premises == held[done.answers[2].question].deps
    assert bound.answers[2].premises != QuestionDeps()


def test_bind_answers_leaves_the_rest_of_the_snapshot_alone(snap, delta_three_answers):
    added, done = _advanced(snap, delta_three_answers)
    bound = bind_answers(added, done)
    for name, _ in TABLES:
        if name != "answers":
            assert getattr(bound, name) == getattr(added, name)
    assert (bound.rev, bound.requests) == (added.rev, added.requests)


def _with_question(snap, key, **fields):
    question = Question(
        key=key,
        status=fields.pop("status", "open"),
        deps=fields.pop("deps", QuestionDeps()),
        subjects=(),
        template_hash="t",
        **fields,
    )
    return snap.model_copy(update={"questions": (*snap.questions, question)})


def _question(snap, key):
    return next(q for q in snap.questions if q.key == key)


def question(snap, action, subject):
    """The question of `action` about `subject`."""
    return next(
        q for q in snap.questions if (q.key.action, q.key.subject) == (action, subject)
    )


KEY = QuestionKey(action="define_scope", subject="doc-use-case")


@pytest.mark.parametrize(
    ("status", "answer", "reason", "correction", "attempts"),
    [
        ("open", None, None, "Say more.", 3),
        ("open", None, "missing_context:tool_schema", None, 2),
        ("unknown", None, "identical_failure", None, 2),
        ("scheduled", None, None, None, 2),
    ],
)
def test_bind_answers_counts_a_correction_as_an_attempt(
    payments_input, status, answer, reason, correction, attempts
):
    snap = _with_question(
        _bare(payments_input), KEY, attempts=2, correction="Before.", answer="ANS-7"
    )
    update = QuestionUpdate(
        key=KEY, status=status, answer=answer, reason=reason, correction=correction
    )
    bound = bind_answers(snap, CandidateDelta(question_updates=(update,)))
    question = _question(bound, KEY)
    assert (question.status, question.answer, question.reason) == (
        status,
        answer,
        reason,
    )
    assert (question.correction, question.attempts) == (correction, attempts)


def test_bind_answers_binds_a_question_to_what_its_subject_reads_now():
    snap = payments_complete().snapshot
    subject = by_name("define_scope").enumerate(snap)[0]
    key = QuestionKey(action="define_scope", subject=subject.key, scope=subject.scope)
    held = _with_question(snap, key, correction="Before.", discharged_by="x|y|")
    update = QuestionUpdate(key=key, status="answered", discharged_by="a|b|")
    bound = bind_answers(held, CandidateDelta(question_updates=(update,)))
    question = _question(bound, key)
    assert question.deps == subject.deps
    assert question.status == "answered" and question.answer is None
    assert (question.discharged_by, question.correction) == ("a|b|", None)
    assert question.attempts == 0


def test_bind_answers_leaves_the_dependencies_of_an_open_question():
    snap = payments_complete().snapshot
    subject = by_name("define_scope").enumerate(snap)[0]
    key = QuestionKey(action="define_scope", subject=subject.key, scope=subject.scope)
    old = QuestionDeps(records=(("old", 3),))
    held = _with_question(snap, key, deps=old)
    update = QuestionUpdate(key=key, status="open", correction="Again.")
    bound = bind_answers(held, CandidateDelta(question_updates=(update,)))
    assert _question(bound, key).deps == old


def test_bind_answers_stales_a_settled_question_whose_subject_is_gone():
    snap = payments_complete().snapshot
    key = QuestionKey(action="define_scope", subject="doc-gone")
    held = _with_question(snap, key, deps=QuestionDeps(records=(("old", 3),)))
    answer = _answer("ANS-1", key)
    update = QuestionUpdate(key=key, status="answered", answer="ANS-1")
    delta = CandidateDelta(answers=(answer,), question_updates=(update,))
    bound = bind_answers(with_added(held, answer), delta)
    question = _question(bound, key)
    assert (question.status, question.answer) == ("stale", "ANS-1")
    assert question.deps == QuestionDeps(records=(("old", 3),))
    assert bound.answers[0].premises == QuestionDeps()


@pytest.mark.parametrize("attempts", [0, 1, 2, 3])
@pytest.mark.parametrize("status", ["answered", "not_applicable", "unknown"])
def test_bind_answers_gives_a_question_with_no_subject_its_corrections_again(
    attempts, status
):
    snap = payments_complete().snapshot
    key = QuestionKey(action="define_scope", subject="doc-gone")
    held = _with_question(
        snap, key, attempts=attempts, correction="Before.", reason="Old reason."
    )
    update = QuestionUpdate(key=key, status=status, reason="New reason.")
    bound = bind_answers(held, CandidateDelta(question_updates=(update,)))
    question = _question(bound, key)
    assert (question.status, question.attempts) == ("stale", 0)
    assert (question.correction, question.reason) == (None, "New reason.")


def test_bind_answers_leaves_the_attempts_of_a_stale_question_with_no_subject():
    snap = payments_complete().snapshot
    key = QuestionKey(action="define_scope", subject="doc-gone")
    held = _with_question(snap, key, status="stale", attempts=2)
    update = QuestionUpdate(key=key, status="answered")
    bound = bind_answers(held, CandidateDelta(question_updates=(update,)))
    question = _question(bound, key)
    assert (question.status, question.attempts) == ("stale", 2)


def test_bind_answers_keeps_the_attempts_of_a_settled_question_with_a_subject():
    snap = payments_complete().snapshot
    subject = by_name("define_scope").enumerate(snap)[0]
    key = QuestionKey(action="define_scope", subject=subject.key, scope=subject.scope)
    held = _with_question(snap, key, attempts=2)
    update = QuestionUpdate(key=key, status="unknown", reason="no")
    bound = bind_answers(held, CandidateDelta(question_updates=(update,)))
    question = _question(bound, key)
    assert (question.status, question.attempts) == ("unknown", 2)


def test_bind_answers_counts_a_correction_of_a_stale_question(payments_input):
    snap = _with_question(_bare(payments_input), KEY, status="stale", attempts=0)
    update = QuestionUpdate(key=KEY, status="open", correction="Again.")
    bound = bind_answers(snap, CandidateDelta(question_updates=(update,)))
    question = _question(bound, KEY)
    assert (question.status, question.attempts) == ("open", 1)


def test_bind_answers_refuses_a_question_the_ledger_lacks(payments_input):
    update = QuestionUpdate(key=KEY, status="open", correction="Again.")
    with pytest.raises(ValueError, match="no question define_scope\\|doc-use-case\\|"):
        bind_answers(_bare(payments_input), CandidateDelta(question_updates=(update,)))


def test_bind_answers_applies_the_updates_of_one_question_in_order(payments_input):
    snap = _with_question(_bare(payments_input), KEY, attempts=0)
    first = QuestionUpdate(key=KEY, status="open", correction="One.")
    second = QuestionUpdate(key=KEY, status="open", correction="Two.")
    bound = bind_answers(snap, CandidateDelta(question_updates=(first, second)))
    question = _question(bound, KEY)
    assert (question.correction, question.attempts) == ("Two.", 2)


# record_conflicts.


def _clashing(snap_with_monthly_claim):
    return with_added(snap_with_monthly_claim, freshness_claim("CL-2", "polled", "day"))


def test_record_conflicts_adds_the_conflict_and_a_finding(snap_with_monthly_claim):
    snap = _clashing(snap_with_monthly_claim)
    after = record_conflicts(snap)
    (conflict,) = after.claim_conflicts
    (finding,) = after.findings
    assert (conflict.id, finding.id) == ("CCF-1", "FND-1")
    assert finding.rule == "claims.conflicting" and finding.kind == "coverage_gap"
    assert conflict.id in finding.message
    assert snap.claim_conflicts == ()


def test_record_conflicts_records_a_clash_once(snap_with_monthly_claim):
    once = record_conflicts(_clashing(snap_with_monthly_claim))
    assert record_conflicts(once) == once


def test_record_conflicts_numbers_findings_after_the_ones_held(snap_with_monthly_claim):
    held = Finding(
        id="FND-4",
        rule="structure.review_note",
        kind="review",
        severity="info",
        subjects=(),
        status="open",
        message="Look.",
    )
    snap = with_added(_clashing(snap_with_monthly_claim), held)
    after = record_conflicts(snap)
    assert [f.id for f in after.findings] == ["FND-4", "FND-5"]


def test_record_conflicts_leaves_a_snapshot_without_a_clash(snap_with_monthly_claim):
    assert record_conflicts(snap_with_monthly_claim) == snap_with_monthly_claim


# finish.


def test_finish_moves_to_the_next_revision_and_marks_the_submission(
    snap, delta_three_answers
):
    snap = snap.model_copy(
        update={"rev": 4, "applied_submissions": frozenset({"old|x"})}
    )
    done = finish(snap, delta_three_answers)
    assert done.rev == 5
    digest = delta_three_answers.content_digest
    assert done.applied_submissions == {"old|x", f"req-1|{digest}"}
    assert done.questions == snap.questions and done.answers == snap.answers


def test_finish_marks_nothing_for_a_delta_without_a_request(snap):
    done = finish(snap, CandidateDelta())
    assert done.rev == snap.rev + 1
    assert done.applied_submissions == frozenset()


# The whole chain.


def test_no_handle_or_pending_reference_survives_apply(snap, delta_three_answers):
    after = apply(snap, delta_three_answers)
    for record in all_records(after):
        assert not HANDLE.match(record.id)
        assert not [ref for _, ref in references(record) if HANDLE.match(ref)]
        assert not [p for p in _provenance(record) if HANDLE.match(p.ref)]
    assert not [q for q in after.questions if q.answer and HANDLE.match(q.answer)]
    assert len(after.answers) == 3


def test_each_new_record_cites_the_answer_that_made_it(snap, delta_three_answers):
    after = apply(snap, delta_three_answers)
    for loss in after.losses[-3:]:
        (cited,) = (p for p in loss.derived_from if p.kind == "answer")
        assert ref_satisfied(after, cited)
    owners = [
        next(p.ref for p in x.derived_from if p.kind == "answer")
        for x in (*after.losses[-3:], *after.risk_dispositions)
    ]
    assert owners == ["ANS-1", "ANS-2", "ANS-3", "ANS-1", "ANS-2"]


def test_a_question_that_read_what_the_delta_adds_goes_stale(snap, delta_three_answers):
    reader = Question(
        key=KEY,
        status="answered",
        deps=QuestionDeps(collections=(("losses", "x"),)),
        subjects=(),
        template_hash="t",
        answer="ANS-9",
    )
    other = reader.model_copy(
        update={
            "key": QuestionKey(action="define_scope", subject="doc-other"),
            "deps": QuestionDeps(collections=(("values", "x"),)),
        }
    )
    snap = snap.model_copy(update={"questions": (*snap.questions, reader, other)})
    after = apply(snap, delta_three_answers)
    held = {q.key: q for q in after.questions}
    assert held[reader.key].status == "stale"
    assert held[other.key].status == "answered"


def test_an_edit_that_cites_again_moves_the_readers_of_the_record_only(
    snap_vuln_review,
):
    def reader(subject, deps):
        return Question(
            key=QuestionKey(action="define_scope", subject=subject),
            status="answered",
            deps=deps,
            subjects=(),
            template_hash="t",
        )

    of_table = reader(
        "doc-table", QuestionDeps(collections=(("vulnerabilities", "x"),))
    )
    of_record = reader("doc-record", QuestionDeps(records=(("V-1", 0),)))
    snap = snap_vuln_review.model_copy(
        update={"questions": (*snap_vuln_review.questions, of_table, of_record)}
    )
    edit = Edit(id="V-1", rev=0, fields=(("derived_from", "[]"),))
    after = apply(snap, CandidateDelta(base_rev=snap.rev, edits=(edit,)))
    held = {q.key: q.status for q in after.questions}
    assert held[of_table.key] == "answered"
    assert held[of_record.key] == "stale"


def test_a_question_that_read_a_claim_pair_goes_stale():
    reader = Question(
        key=KEY,
        status="answered",
        deps=QuestionDeps(claims=frozenset({"IF-1|freshness"})),
        subjects=(),
        template_hash="t",
    )
    snap = payments_complete().snapshot.model_copy(update={"questions": (reader,)})
    claim = freshness_claim("n1", "polled", "day")
    after = apply(snap, CandidateDelta(base_rev=snap.rev, claims=(claim,)))
    assert after.questions[0].status == "stale"
    assert after.claim_conflicts == ()


def test_a_finding_that_read_what_the_delta_adds_goes_stale(snap, delta_three_answers):
    finding = Finding(
        id="FND-1",
        rule="structure.review_note",
        kind="review",
        severity="info",
        subjects=(),
        dependencies=QuestionDeps(collections=(("losses", "x"),)),
        status="open",
        message="Look.",
    )
    snap = with_added(snap, finding)
    after = apply(snap, delta_three_answers)
    assert after.findings[0].status == "stale"
    assert after.findings[0].rev == 0


# Findings of the structure check go stale with what they read.

UNALLOCATED = "structure.responsibility_unallocated"
DANGLING = "structure.dangling_reference"


def _structure_run(snap):
    """`snap` after one run of `check_structure`."""
    return apply(snap, run_deterministic(snap, h.item(snap, "check_structure")))


def _status(snap, rule, subject):
    """The status of the one finding of `rule` about `subject`."""
    (found,) = (f for f in snap.findings if (f.rule, f.subjects) == (rule, (subject,)))
    return found.status


def _revised(snap, item_id, **update):
    item = get(snap, item_id)
    return with_replaced(snap, item.model_copy(update={"rev": item.rev + 1, **update}))


def _adding(snap, *records):
    """The delta that adds `records`, whose ids are their handles."""
    return CandidateDelta(
        base_rev=snap.rev,
        new=tuple(NewRecord(handle=r.id, record=r) for r in records),
    )


def _editing(snap, item_id, **fields):
    """The delta that sets `fields` of a record at the revision it holds."""
    edit = Edit(
        id=item_id,
        rev=get(snap, item_id).rev,
        fields=tuple((name, json.dumps(value)) for name, value in fields.items()),
    )
    return CandidateDelta(base_rev=snap.rev, edits=(edit,))


def _allocated_to_owner(handle, responsibility):
    return ResponsibilityAllocation(
        id=handle,
        responsibility=responsibility,
        holder="E-2",
        share="sole",
        basis="assumption",
    )


def _flow_into_missing_entity():
    """The payments snapshot whose flow `IF-1` ends at the next entity id, and
    that id."""
    snap = h.bundle()
    (missing,) = next_ids((e.id for e in snap.entities), "E", 1)
    return _revised(snap, "IF-1", sink=missing), missing


def _with_issuerless_action():
    snap = h.bundle()
    action = get(snap, "CA-1").model_copy(update={"id": "CA-2", "issuers": ()})
    return with_added(snap, action)


def _unrelated(finding_id):
    """An open finding that reads a table no structure delta here touches."""
    return Finding(
        id=finding_id,
        rule="structure.review_note",
        kind="review",
        severity="info",
        subjects=(),
        dependencies=QuestionDeps(collections=(("risk_dispositions", "x"),)),
        status="open",
        message="Look.",
    )


def test_an_allocation_made_later_stales_the_unallocated_finding():
    snap = with_added(_structure_run(h.bundle()), _unrelated("FND-9"))
    assert _status(snap, UNALLOCATED, "R-2") == "open"
    after = apply(snap, _adding(snap, _allocated_to_owner("n1", "R-2")))
    assert _status(after, UNALLOCATED, "R-2") == "stale"
    assert {f.id: f.status for f in after.findings}["FND-9"] == "open"
    assert [f.rev for f in after.findings] == [0] * len(after.findings)


def test_editing_an_unallocated_responsibility_stales_its_finding():
    snap = _structure_run(h.bundle())
    after = apply(snap, _editing(snap, "R-2", statement="Pay approved invoices."))
    assert _status(after, UNALLOCATED, "R-2") == "stale"


def test_a_delta_that_adds_no_allocation_leaves_the_unallocated_finding_open():
    snap = _structure_run(h.bundle())
    after = apply(snap, _adding(snap, _loss("n1")))
    assert _status(after, UNALLOCATED, "R-2") == "open"


def test_adding_the_missing_target_stales_the_dangling_finding():
    snap, missing = _flow_into_missing_entity()
    snap = _structure_run(snap)
    assert _status(snap, DANGLING, "IF-1") == "open"
    entity = get(snap, "E-2").model_copy(update={"id": "n1", "rev": 0})
    after = apply(snap, _adding(snap, entity))
    assert find(after, missing) is not None
    assert _status(after, DANGLING, "IF-1") == "stale"


def test_editing_the_holder_stales_the_dangling_finding():
    snap = _structure_run(_flow_into_missing_entity()[0])
    after = apply(snap, _editing(snap, "IF-1", sink="E-2"))
    assert _status(after, DANGLING, "IF-1") == "stale"


def test_a_delta_that_adds_no_entity_leaves_the_dangling_finding_open():
    snap = _structure_run(_flow_into_missing_entity()[0])
    after = apply(snap, _adding(snap, _loss("n1")))
    assert _status(after, DANGLING, "IF-1") == "open"


def test_editing_an_issuerless_action_stales_its_finding():
    snap = _structure_run(_with_issuerless_action())
    assert _status(snap, UNALLOCATED, "CA-2") == "open"
    after = apply(snap, _editing(snap, "CA-2", issuers=("R-1",)))
    assert _status(after, UNALLOCATED, "CA-2") == "stale"


def test_an_allocation_leaves_the_issuerless_action_finding_open():
    snap = _structure_run(_with_issuerless_action())
    after = apply(snap, _adding(snap, _allocated_to_owner("n1", "R-2")))
    assert _status(after, UNALLOCATED, "CA-2") == "open"
    assert _status(after, UNALLOCATED, "R-2") == "stale"


def test_the_findings_of_a_run_read_records_the_snapshot_held():
    snap, _ = _flow_into_missing_entity()
    snap = with_added(snap, get(_with_issuerless_action(), "CA-2"))
    after = _structure_run(snap)
    assert sorted((f.rule, f.subjects) for f in after.findings) == [
        (DANGLING, ("IF-1",)),
        (UNALLOCATED, ("CA-2",)),
        (UNALLOCATED, ("R-1",)),
        (UNALLOCATED, ("R-2",)),
    ]
    for finding in after.findings:
        assert finding.dependencies != QuestionDeps()
        for record_id, rev in finding.dependencies.records:
            assert not HANDLE.match(record_id)
            assert get(snap, record_id).rev == rev
        assert all(name in dict(TABLES) for name, _ in finding.dependencies.collections)


def test_check_reports_new_findings_that_read_nothing():
    snap = payments_complete().snapshot
    record = snap.responsibilities[0].model_copy(update={"id": "n1", "rev": 0})
    report = check(snap, _adding(snap, record))
    (finding,) = report.findings
    assert (finding.rule, finding.subjects) == (UNALLOCATED, ("n1",))
    assert finding.dependencies == QuestionDeps()


def test_check_reports_a_dangling_edit_that_reads_nothing(snap_vuln_review):
    report = check(
        snap_vuln_review, _editing(snap_vuln_review, "V-1", losses=["L-999"])
    )
    (finding,) = report.blocking
    assert (finding.rule, finding.subjects) == (DANGLING, ("V-1",))
    assert finding.dependencies == QuestionDeps()


# Findings of the tracing, hierarchy and grounding checks go stale with what they
# read.

TRACING = "check_risk_loss_tracing"
HIERARCHY = "check_variable_hierarchy"
GROUNDING = "check_scenario_grounding"
UNTRACED = "risks.untraced"
CAPPED = "structure.cap_reached"
UNGROUNDED = "scenarios.ungrounded"
CHECKS = {
    TRACING: check_risk_loss_tracing,
    HIERARCHY: check_variable_hierarchy,
    GROUNDING: check_scenario_grounding,
}
RISK_1 = "risk R1 has no settled disposition"
RISK_2 = "risk R2 has no settled disposition"
LOSS_2 = "loss L-2 traces to no value and no risk"


def _checked(snap, name):
    """`snap` after one run of the check `name`."""
    return apply(snap, run_deterministic(snap, h.item(snap, name)))


def _by_message(snap, rule):
    """The status of each finding of `rule`, by its message."""
    return {f.message: f.status for f in snap.findings if f.rule == rule}


def _by_subject(snap, rule):
    """The status of each finding of `rule`, by the one element it names."""
    return {f.subjects[0]: f.status for f in snap.findings if f.rule == rule}


def _disposition(handle, risk, status="expressed"):
    return RiskDisposition(
        id=handle, risk=risk, status=status, losses=(), reason="Checked."
    )


def _claim(handle, subject, attribute, value, *items):
    return Claim(
        id=handle,
        subject=subject,
        attribute=attribute,
        scope=ClaimScope(items=frozenset(items), exhaustive=attribute == "domain"),
        polarity="asserts",
        value=value,
        basis="assumption",
        evidence=(),
        rationale="Assumed for the test.",
    )


def _domain_claim(handle, variable, *values):
    return _claim(handle, variable, "domain", DomainValue(kind="domain"), *values)


def _access_to(handle, locus):
    return _claim(
        handle, locus, "access", AccessValue(kind="access", actor="A-1"), "A-1:inject"
    )


def _claiming(snap, *claims):
    return CandidateDelta(base_rev=snap.rev, claims=claims)


def _untraced():
    """The payments bundle with a loss that names no value and no risk, checked:
    the risks `R1` and `R2` and the loss `L-2` each have an open finding."""
    return _checked(with_added(h.bundle(), _loss("L-2")), TRACING)


def _capped():
    """`X-1` is decomposed through `X-2` into `X-3`, and `X-4` has one domain
    value; checked, each has an open finding."""
    snap = _revised(h.bundle(), "X-2", computed_from_variables=("X-3",))
    return _checked(with_added(snap, _domain_claim("CL-1", "X-4", "a")), HIERARCHY)


def _beliefless_factor(snap):
    """`snap` with the locus of `FAC-3` at the next belief id, and that id."""
    (missing,) = next_ids((b.id for b in snap.beliefs), "B", 1)
    return _revised(snap, "FAC-3", locus=missing), missing


def _ungrounded():
    """`FAC-1` uses what no claim or grant covers, and `FAC-3` sits on a belief
    the snapshot lacks; checked, each has an open finding. Returns the belief id."""
    snap, missing = _beliefless_factor(h.bundle())
    return _checked(snap, GROUNDING), missing


def test_a_disposition_made_later_stales_the_untraced_risk_findings():
    snap = _untraced()
    assert _by_message(snap, UNTRACED) == {
        RISK_1: "open",
        RISK_2: "open",
        LOSS_2: "open",
    }
    after = apply(snap, _adding(snap, _disposition("n1", "R2")))
    assert _by_message(after, UNTRACED) == {
        RISK_1: "stale",
        RISK_2: "stale",
        LOSS_2: "open",
    }


def test_editing_an_unresolved_disposition_stales_its_risk_finding():
    snap = _checked(
        with_added(h.bundle(), _disposition("RD-2", "R2", "unresolved"), _loss("L-2")),
        TRACING,
    )
    after = apply(snap, _editing(snap, "RD-2", status="expressed"))
    states = _by_message(after, UNTRACED)
    assert (states[RISK_2], states[LOSS_2]) == ("stale", "open")


def test_editing_a_sourceless_loss_stales_only_its_own_finding():
    snap = _untraced()
    after = apply(snap, _editing(snap, "L-2", from_risks=["R1"]))
    assert _by_message(after, UNTRACED) == {
        RISK_1: "open",
        RISK_2: "open",
        LOSS_2: "stale",
    }


def test_a_loss_added_later_leaves_the_untraced_findings_open():
    snap = _untraced()
    after = apply(snap, _adding(snap, _loss("n1")))
    assert set(_by_message(after, UNTRACED).values()) == {"open"}


def test_a_domain_claim_added_later_stales_the_domain_finding_of_its_variable():
    snap = _capped()
    assert _by_subject(snap, CAPPED) == {"X-1": "open", "X-4": "open"}
    after = apply(snap, _claiming(snap, _domain_claim("n1", "X-4", "b")))
    assert _by_subject(after, CAPPED) == {"X-1": "open", "X-4": "stale"}


def test_a_domain_claim_of_another_variable_leaves_the_hierarchy_findings_open():
    snap = _capped()
    after = apply(snap, _claiming(snap, _domain_claim("n1", "X-3", "b")))
    assert _by_subject(after, CAPPED) == {"X-1": "open", "X-4": "open"}


def test_editing_a_decomposition_stales_the_depth_finding():
    snap = _capped()
    after = apply(snap, _editing(snap, "X-2", computed_from_variables=[]))
    assert _by_subject(after, CAPPED) == {"X-1": "stale", "X-4": "open"}


def test_editing_the_part_a_chain_ends_at_leaves_the_depth_finding_open():
    snap = _capped()
    after = apply(snap, _editing(snap, "X-3", name="Renamed"))
    assert _by_subject(after, CAPPED) == {"X-1": "open", "X-4": "open"}


def test_an_access_claim_added_later_stales_the_finding_that_read_its_locus():
    snap, _ = _ungrounded()
    assert _by_subject(snap, UNGROUNDED) == {"FAC-1": "open", "FAC-3": "open"}
    after = apply(snap, _claiming(snap, _access_to("n1", "IF-2")))
    assert _by_subject(after, UNGROUNDED) == {"FAC-1": "stale", "FAC-3": "open"}


def test_an_access_claim_on_another_locus_leaves_the_grounding_findings_open():
    snap, _ = _ungrounded()
    after = apply(snap, _claiming(snap, _access_to("n1", "IF-1")))
    assert _by_subject(after, UNGROUNDED) == {"FAC-1": "open", "FAC-3": "open"}


def test_editing_the_assumption_stales_the_finding_of_its_factor():
    snap, _ = _ungrounded()
    after = apply(snap, _editing(snap, "ADV-1", prerequisites=["Reach the channel."]))
    assert _by_subject(after, UNGROUNDED) == {"FAC-1": "stale", "FAC-3": "open"}


def test_editing_a_factor_stales_its_own_finding_only():
    snap, _ = _ungrounded()
    after = apply(snap, _editing(snap, "FAC-1", explanation="Another cause."))
    assert _by_subject(after, UNGROUNDED) == {"FAC-1": "stale", "FAC-3": "open"}


def test_editing_another_factor_leaves_the_grounding_findings_open():
    snap, _ = _ungrounded()
    after = apply(snap, _editing(snap, "FAC-2", explanation="Another cause."))
    assert _by_subject(after, UNGROUNDED) == {"FAC-1": "open", "FAC-3": "open"}


def test_adding_the_missing_locus_stales_the_finding_that_lacked_it():
    snap, missing = _ungrounded()
    belief = get(snap, "B-1").model_copy(update={"id": "n1", "rev": 0})
    after = apply(snap, _adding(snap, belief))
    assert find(after, missing) is not None
    assert _by_subject(after, UNGROUNDED) == {"FAC-1": "open", "FAC-3": "stale"}


@pytest.mark.parametrize("name", [TRACING, HIERARCHY, GROUNDING])
def test_the_findings_of_a_check_run_keep_the_reads_of_the_snapshot_that_held_them(
    name,
):
    snap, _ = _beliefless_factor(
        _revised(h.bundle(), "X-2", computed_from_variables=("X-3",))
    )
    snap = with_added(snap, _loss("L-2"), _domain_claim("CL-1", "X-4", "a"))
    stored = _checked(snap, name).findings[len(snap.findings) :]
    assert stored
    assert [f.dependencies for f in stored] == [
        f.dependencies for f in CHECKS[name](snap)
    ]
    for finding in stored:
        reads = finding.dependencies
        assert reads != QuestionDeps()
        for record_id, rev in reads.records:
            assert not HANDLE.match(record_id)
            assert get(snap, record_id).rev == rev
        assert all(table in dict(TABLES) for table, _ in reads.collections)
        for pair in reads.claims:
            subject, _, attribute = pair.partition("|")
            assert find(snap, subject) is not None
            assert attribute in {"domain", "access"}


def test_a_delta_applies_without_changing_the_snapshot_it_meets(
    snap, delta_three_answers
):
    before = snap.model_dump_json()
    apply(snap, delta_three_answers)
    assert snap.model_dump_json() == before


def test_a_correction_costs_one_attempt(three_children):
    snap, prepared = three_children
    bad = flat_of(prepared.children[1], kind="answer")
    replies = {**three_replies(prepared), "c2": bad}
    after = apply(snap, delta_of(three_children, replies))
    held = {q.key: q for q in after.questions}
    second = held[prepared.children[1]]
    assert (second.status, second.attempts, second.answer) == ("open", 1, None)
    assert second.correction
    assert held[prepared.children[0]].attempts == 0
    assert after.requests[0].outcome == "partial"
    assert len(after.answers) == 2


def test_the_corrections_end_in_unknown(one_child):
    snap, prepared = one_child
    key = prepared.children[0]
    for number, expected in enumerate(("open", "open", "unknown")):
        bad = flat_of(key, kind="answer", status=f"bogus-{number}")
        delta = compile_submission(snap, prepared, submission(prepared, c1=bad))
        snap = apply(snap, delta)
        question = _question(snap, key)
        assert question.status == expected
        prepared = reprepared(snap, prepared)
    assert question.attempts == 2
    assert question.reason.startswith("invalid_after_corrections: ")
    assert question.correction is None


def _invalid(snap, prepared, number):
    """`snap` after the one child of `prepared` got an invalid reply, which
    differs for each `number`, so that no reply repeats another."""
    bad = flat_of(prepared.children[0], kind="answer", status=f"bogus-{number}")
    delta = compile_submission(snap, prepared, submission(prepared, c1=bad))
    return apply(snap, delta)


def _read_losses_before(snap):
    """`snap` where each question read the losses at another digest than they hold
    now. A change that names the losses touches a question by the digest it read,
    not by the name alone."""
    older = tuple(
        q.model_copy(
            update={
                "deps": q.deps.model_copy(
                    update={
                        "collections": tuple(
                            (name, "older" if name == "losses" else digest)
                            for name, digest in q.deps.collections
                        )
                    }
                )
            }
        )
        for q in snap.questions
    )
    return snap.model_copy(update={"questions": older})


def _stale_after_spending_its_corrections(snap, prepared, attempts):
    """`snap` where the question of `prepared` had `attempts` corrections, ended
    unknown, and a change to the losses it reads then made it stale."""
    spent = _read_losses_before(
        asked(
            snap,
            prepared,
            status="unknown",
            reason="invalid_after_corrections: no",
            attempts=attempts,
        )
    )
    change = Change(collections=frozenset({"losses"}))
    return apply(spent, CandidateDelta(base_rev=spent.rev, change=change))


@pytest.mark.parametrize("attempts", [0, 1, 2, 3])
def test_a_question_that_went_stale_through_a_delta_has_its_corrections_again(
    one_child, attempts
):
    snap, prepared = one_child
    after = _stale_after_spending_its_corrections(snap, prepared, attempts)
    question = _question(after, prepared.children[0])
    assert (question.status, question.attempts) == ("stale", 0)
    assert question.reason == "invalid_after_corrections: no"


def test_a_stale_question_is_corrected_twice_before_it_ends_unknown(one_child):
    snap, prepared = one_child
    key = prepared.children[0]
    snap = _stale_after_spending_its_corrections(snap, prepared, 2)
    prepared = reprepared(snap, prepared)
    seen = []
    for number in range(3):
        snap = _invalid(snap, prepared, number)
        question = _question(snap, key)
        seen.append((question.status, question.attempts))
        prepared = reprepared(snap, prepared)
    assert seen == [("open", 1), ("open", 2), ("unknown", 2)]
    assert question.reason.startswith("invalid_after_corrections: ")
    assert question.correction is None


def test_a_stale_question_gets_a_correction_on_its_first_invalid_reply(one_child):
    snap, prepared = one_child
    key = prepared.children[0]
    snap = _stale_after_spending_its_corrections(snap, prepared, 2)
    after = _invalid(snap, reprepared(snap, prepared), 0)
    question = _question(after, key)
    assert (question.status, question.attempts) == ("open", 1)
    assert question.correction


def test_the_same_invalid_reply_twice_ends_unknown_at_once(one_child):
    snap, prepared = one_child
    key = prepared.children[0]
    bad = flat_of(key, kind="answer", status="bogus")
    for expected in ("open", "unknown"):
        delta = compile_submission(snap, prepared, submission(prepared, c1=bad))
        snap = apply(snap, delta)
        question = _question(snap, key)
        assert question.status == expected
        prepared = reprepared(snap, prepared)
    assert (question.attempts, question.reason) == (1, "identical_failure")


def test_a_failed_decode_changes_only_the_ledger_and_the_record(three_children):
    snap, prepared = three_children
    sent = submission_raw(prepared, "not json {")
    failure = compile_submission(snap, prepared, sent)
    assert isinstance(failure, DecodeFailure)
    delta = failure_delta(snap, prepared, failure, sent)
    after = apply(snap, delta)
    for name, _ in TABLES:
        assert getattr(after, name) == getattr(snap, name)
    assert after.rev == snap.rev + 1
    assert after.requests == (delta.request,)
    assert after.requests[0].outcome == "decode_failed"
    asked_keys = set(prepared.children)
    changed = [q for q in after.questions if q.key in asked_keys]
    assert [(q.status, q.attempts) for q in changed] == [("open", 1)] * 3
    assert all(
        q.correction.startswith("the reply was not valid JSON for the schema")
        for q in changed
    )


def test_the_same_failure_twice_ends_the_questions_unknown(three_children):
    snap, prepared = three_children
    sent = submission_raw(prepared, "not json {")
    failure = compile_submission(snap, prepared, sent)
    once = apply(snap, failure_delta(snap, prepared, failure, sent))
    retry = reprepared(once, prepared)
    resent = submission_raw(retry, "not json {")
    again = compile_submission(once, retry, resent)
    twice = apply(once, failure_delta(once, retry, again, resent))
    keys = set(prepared.children)
    ended = [q for q in twice.questions if q.key in keys]
    assert [(q.status, q.reason) for q in ended] == [
        ("unknown", "identical_failure")
    ] * 3
    assert twice.requests[-1].outcome == "identical_failure"
    assert twice.rev == once.rev + 1


def test_a_partial_batch_applies_what_is_valid(three_children):
    snap, prepared = three_children
    bad = flat_of(prepared.children[1], kind="answer")
    after = apply(
        snap, delta_of(three_children, {**three_replies(prepared), "c2": bad})
    )
    assert [q.status for q in after.questions if q.key in set(prepared.children)] == [
        "answered",
        "open",
        "answered",
    ]
    assert len(after.losses) == len(snap.losses) + 2


def test_an_extra_child_changes_no_question(three_children):
    snap, prepared = three_children
    replies = {**three_replies(prepared), "c9": {"kind": "unknown", "note": "x"}}
    after = apply(snap, delta_of(three_children, replies))
    assert after.requests[0].unknown_children == ("c9",)
    keys = set(prepared.children)
    assert [q.key for q in after.questions if q.key not in keys] == [
        q.key for q in snap.questions if q.key not in keys
    ]
    assert len(after.answers) == 3


# Children that need a split, and children that collapse.


def _dangling_in(snap):
    """The messages of the dangling references that `snap` holds. The questions
    that name a document in their subjects hold two before any delta applies."""
    return [f.message for f in check_structure(snap) if "dangling" in f.rule]


def _dangling(delta):
    """The delta whose first risk disposition names a loss that does not exist."""

    def broken(new):
        if new.handle != "n2":
            return new
        record = new.record.model_copy(update={"losses": ("L-999",)})
        return new.model_copy(update={"record": record})

    return delta.model_copy(update={"new": tuple(broken(n) for n in delta.new)})


def test_a_split_delta_applies_without_a_dangling_reference(
    three_children, delta_three_answers
):
    snap, prepared = three_children
    broken = _dangling(delta_three_answers)
    report = check(snap, broken)
    assert [f.rule for f in report.blocking] == ["structure.dangling_reference"]
    after = apply(snap, split_rejected(snap, broken, report))
    assert _dangling_in(after) == _dangling_in(snap)
    held = {q.key: q for q in after.questions}
    first, second, third = (held[key] for key in prepared.children)
    assert (first.status, first.attempts, first.answer) == ("open", 1, None)
    assert first.correction == report.blocking[0].message
    assert (second.status, third.status) == ("answered", "answered")
    assert [a.question for a in after.answers] == [
        prepared.children[1],
        prepared.children[2],
    ]
    assert after.requests[0].outcome == "partial"
    assert len(after.losses) == len(snap.losses) + 2


def test_a_delta_that_dangles_shows_in_the_snapshot_it_makes(snap, delta_three_answers):
    after = apply(snap, _dangling(delta_three_answers))
    new = [m for m in _dangling_in(after) if m not in _dangling_in(snap)]
    assert len(new) == 1 and "L-999" in new[0]
    assert len(_dangling_in(after)) == len(_dangling_in(snap)) + 1


def test_placeholder_batch_collapses_to_one_answer(open_path):
    snap, prepared = open_path
    after = apply(snap, delta_of(open_path, gap_replies(prepared, "the hops of CF-1")))
    assert len(after.answers) == len(snap.answers) + 1
    held = {q.key: q for q in after.questions}
    first, *rest = (held[key] for key in prepared.children)
    assert (first.status, first.answer) == ("not_assessable", "ANS-1")
    assert first.reason == "the hops of CF-1" and first.discharged_by is None
    spec = by_name("explain_control_path")
    deps = {(s.key, s.scope): s.deps for s in spec.enumerate(after)}
    assert len(rest) == 7
    for question in rest:
        assert (question.status, question.answer) == ("answered", None)
        assert question.discharged_by == first.key.text()
        assert question.deps == deps[("SD-3", question.key.scope)]
    assert first.deps == deps[("SD-3", first.key.scope)]
    assert after.requests[0].outcome == "applied"


def test_placeholder_children_that_lack_different_input_each_answer(open_path):
    snap, prepared = open_path
    replies = gap_replies(prepared, "the hops of CF-1", "the owner")
    after = apply(snap, delta_of(open_path, replies))
    assert len(after.answers) == len(snap.answers) + 8
    asked_keys = set(prepared.children)
    ended = [q for q in after.questions if q.key in asked_keys]
    assert {q.status for q in ended} == {"not_assessable"}
    assert {q.discharged_by for q in ended} == {None}


# Consequences, whole.


def test_a_non_answer_is_recorded_without_records(three_children, monkeypatch):
    use_spec(monkeypatch, "relate_risks_to_losses", not_applicable=True)
    snap, prepared = three_children
    key = prepared.children[0]
    reply = flat_of(key, kind="not_applicable", reason="Out of scope.")
    after = apply(snap, delta_of(three_children, {"c1": reply}))
    question = _question(after, key)
    assert (question.status, question.reason) == ("not_applicable", "Out of scope.")
    assert question.answer == "ANS-1"
    assert after.losses == snap.losses
    assert after.answers[0].premises == question.deps != QuestionDeps()


def test_a_restricted_tool_alias_ends_as_the_tool(tools_child):
    snap, prepared = tools_child
    key = prepared.children[0]
    reply = flat_of(key, kind="answer", binding="T1")
    after = apply(snap, delta_of(tools_child, {"c1": reply}))
    binding = next(c for c in after.claims if c.attribute == "binding")
    assert binding.value.tool_operation == "TL-1"
    assert binding.subject == "CA-1"
    assert json.loads(after.answers[0].payload_json)["binding"] == "TL-1"
    assert _question(after, key).status == "answered"
    new = [c for c in after.claims if c not in snap.claims]
    assert new
    for claim in new:
        assert not [i for i in claim.scope.items if HANDLE.match(i)]
        assert not [ref for _, ref in references(claim) if HANDLE.match(ref)]
    assert not [f for f in check_structure(after) if "dangling" in f.rule]


def test_actors_that_children_make_stay_distinct(attack_pair):
    snap, prepared = attack_pair
    one, two = prepared.children
    replies = {
        "c1": attack_reply(one, "operator"),
        "c2": attack_reply(two, "peer_agent"),
    }
    after = apply(snap, delta_of(attack_pair, replies))
    assert [a.id for a in after.actors] == ["A-1", "A-2", "A-3"]
    assert [a.role for a in after.actors[1:]] == ["operator", "peer_agent"]
    assert not [f for f in check_structure(after) if "dangling" in f.rule]
    granted = {c.value.actor for c in after.claims if c.attribute == "access"}
    assert granted <= {a.id for a in after.actors}


def test_children_that_name_one_actor_share_it(attack_pair):
    snap, prepared = attack_pair
    one, two = prepared.children
    replies = {
        "c1": attack_reply(one, "operator"),
        "c2": attack_reply(two, "operator"),
    }
    after = apply(snap, delta_of(attack_pair, replies))
    assert [a.role for a in after.actors] == ["counterparty", "operator"]
    assert len(after.answers) == 2


def test_an_edit_and_its_finding_name_the_answer_that_made_them(
    snap_vuln_review, delta_rewrite_vuln
):
    after = apply(snap_vuln_review, delta_rewrite_vuln)
    (finding,) = after.findings
    cited = [p for p in finding.derived_from if p.kind == "answer"]
    assert [p.ref for p in cited] == ["ANS-1"]
    assert not [p for p in _provenance(finding) if HANDLE.match(p.ref)]


# More of the chain.


def _revised_origin(origin):
    """A delta that gives V-1 new provenance `origin`, with one answer under a
    handle."""
    value = json.dumps([ref.model_dump(mode="json") for ref in origin])
    return CandidateDelta(
        answers=(_answer("n1"),),
        edits=(Edit(id="V-1", rev=0, fields=(("derived_from", value),)),),
    )


def _with_vulnerability(payments_input):
    return with_added(_bare(payments_input), _vulnerability("V-1", ()))


def test_an_edit_of_provenance_cites_the_answer_that_makes_it(payments_input):
    origin = (
        ProvenanceRef(kind="answer", ref="n0", rev=0),
        ProvenanceRef(kind="record", ref="L-1", rev=2),
    )
    snap = _with_vulnerability(payments_input)
    done = allocate_handles(snap, _revised_origin(origin))
    ((name, value),) = done.edits[0].fields
    assert name == "derived_from"
    assert json.loads(value) == [
        {"kind": "answer", "ref": "ANS-1", "rev": 0},
        {"kind": "record", "ref": "L-1", "rev": 2},
    ]
    after = add_outputs(snap, done)
    assert after.vulnerabilities[0].derived_from == (
        ProvenanceRef(kind="answer", ref="ANS-1", rev=0),
        ProvenanceRef(kind="record", ref="L-1", rev=2),
    )
    assert after.vulnerabilities[0].rev == 0


def test_an_edit_that_sets_a_field_gives_the_record_its_next_revision(payments_input):
    snap = _with_vulnerability(payments_input)
    delta = CandidateDelta(
        answers=(_answer("n1"),),
        edits=(Edit(id="V-1", rev=0, fields=(("condition", '"x"'),)),),
    )
    after = add_outputs(snap, allocate_handles(snap, delta))
    assert after.vulnerabilities[0].rev == 1


def test_an_edit_of_provenance_follows_the_handles_of_its_delta(payments_input):
    origin = (ProvenanceRef(kind="record", ref="n2", rev=0),)
    delta = _revised_origin(origin).model_copy(
        update={"new": (NewRecord(handle="n2", record=_loss("n2")),)}
    )
    done = allocate_handles(_with_vulnerability(payments_input), delta)
    ((_, value),) = done.edits[0].fields
    assert json.loads(value) == [{"kind": "record", "ref": "L-1", "rev": 0}]


def test_an_edit_that_cites_a_missing_answer_is_refused(payments_input):
    origin = (ProvenanceRef(kind="answer", ref="n0", rev=0),)
    delta = _revised_origin(origin).model_copy(update={"answers": ()})
    with pytest.raises(ValueError, match="holds no answer"):
        allocate_handles(_with_vulnerability(payments_input), delta)


def test_an_edit_of_another_field_keeps_its_value(payments_input):
    snap = _with_vulnerability(payments_input)
    delta = _editing(snap, "V-1", about=["X-1"])
    assert allocate_handles(snap, delta).edits == delta.edits


def test_the_sole_answer_or_run_keeps_a_canonical_id_the_mapping_lacks():
    one = CandidateDelta(answers=(_answer("ANS-5"),))
    assert _sole(one, {}) == {"answer": "ANS-5"}
    assert _sole(one, {"ANS-5": "ANS-6"}) == {"answer": "ANS-6"}
    two = CandidateDelta(answers=(_answer("n1"), _answer("n2")))
    assert _sole(two, {}) == {}
    assert _sole(CandidateDelta(), {}) == {}


def _run(handle, *cited):
    return DeterministicRun(
        id=handle,
        action="seed_scenarios",
        subject="SD-1",
        deps=QuestionDeps(),
        input_digest="d",
        outcome="no_output",
        outputs=(),
        findings=(),
        derived_from=cited,
    )


def test_a_pending_reference_of_an_answer_or_a_run_becomes_the_other(payments_input):
    on_run = ProvenanceRef(kind="deterministic", ref="n0", rev=0)
    on_answer = ProvenanceRef(kind="answer", ref="n0", rev=0)
    answer = _answer("n3").model_copy(update={"derived_from": (on_run,)})
    delta = CandidateDelta(answers=(answer,), runs=(_run("n2", on_answer),))
    done = allocate_handles(_bare(payments_input), delta)
    assert done.answers[0].derived_from == (
        ProvenanceRef(kind="deterministic", ref="DR-1", rev=0),
    )
    assert done.runs[0].derived_from == (
        ProvenanceRef(kind="answer", ref="ANS-1", rev=0),
    )


def test_a_question_the_delta_answers_is_not_staled_by_what_it_edits(
    snap_vuln_review, delta_rewrite_vuln
):
    key = delta_rewrite_vuln.answers[0].question
    asked = next(q for q in snap_vuln_review.questions if q.key == key)
    read = asked.model_copy(
        update={
            "status": "answered",
            "answer": "ANS-0",
            "deps": QuestionDeps(records=(("V-1", 0),)),
        }
    )
    other = read.model_copy(
        update={"key": QuestionKey(action="define_scope", subject="doc-other")}
    )
    snap = snap_vuln_review.model_copy(update={"questions": (read, other)})
    delta = delta_rewrite_vuln.model_copy(update={"question_updates": ()})
    after = apply(snap, delta)
    assert after.vulnerabilities[0].rev == 1
    assert {q.key: q.status for q in after.questions} == {
        key: "answered",
        other.key: "stale",
    }


def test_failures_that_differ_end_unknown_after_two_corrections(three_children):
    snap, prepared = three_children
    keys = set(prepared.children)
    for number, expected in enumerate(("open", "open", "unknown")):
        sent = submission_raw(prepared, f"not json {number}")
        failure = compile_submission(snap, prepared, sent)
        snap = apply(snap, failure_delta(snap, prepared, failure, sent))
        assert {q.status for q in snap.questions if q.key in keys} == {expected}
        prepared = reprepared(snap, prepared)


def _on_other_interface(claim):
    scope = ClaimScope(items=frozenset({"IF-2"}))
    return claim.model_copy(update={"subject": "IF-2", "scope": scope})


def test_each_new_conflict_gets_one_finding_and_no_old_one_is_recorded_again(
    snap_with_monthly_claim,
):
    snap = apply(
        with_added(
            snap_with_monthly_claim,
            _on_other_interface(freshness_claim("CL-2", "periodic_copy", "month")),
        ),
        CandidateDelta(
            base_rev=snap_with_monthly_claim.rev,
            claims=(
                freshness_claim("n1", "polled", "day"),
                _on_other_interface(freshness_claim("n2", "polled", "day")),
            ),
        ),
    )
    assert [c.id for c in snap.claim_conflicts] == ["CCF-1", "CCF-2"]
    found = [f for f in snap.findings if f.rule == "claims.conflicting"]
    assert [f.id for f in found] == ["FND-1", "FND-2"]
    assert [f.subjects for f in found] == [("IF-1",), ("IF-2",)]
    assert [f.message.split(":")[0] for f in found] == ["CCF-1", "CCF-2"]
    again = apply(
        snap,
        CandidateDelta(
            base_rev=snap.rev,
            claims=(access_claim("n1", "A-1"),),
        ),
    )
    assert again.claim_conflicts == snap.claim_conflicts
    assert again.findings == snap.findings


# Staleness by the digest of a collection.


def _settled(snap, action):
    """`snap` whose ledger holds the questions `action` enumerates, all answered."""
    held = questions_for(snap, by_name(action))
    rows = tuple(q.model_copy(update={"status": "answered"}) for q in held)
    return snap.model_copy(update={"questions": rows})


def _statuses_by_subject(snap):
    found = {}
    for q in snap.questions:
        found.setdefault(q.key.subject, set()).add(q.status)
    return found


def test_a_delta_that_names_the_collections_a_question_read_leaves_it_answered():
    snap = _settled(payments_complete().snapshot, "identify_beliefs")
    change = Change(collections=frozenset({"control_actions", "variables"}))
    after = apply(snap, CandidateDelta(base_rev=snap.rev, change=change))
    assert _statuses_by_subject(after) == {"R-1": {"answered"}, "R-2": {"answered"}}


def test_an_edit_of_one_issuers_action_stales_the_questions_of_that_issuer_only():
    snap = _settled(payments_complete().snapshot, "identify_beliefs")
    edit = Edit(id="CA-1", rev=0, fields=(("label", '"settle_invoice"'),))
    after = apply(snap, CandidateDelta(base_rev=snap.rev, edits=(edit,)))
    assert after.control_actions[0].issuers == ("R-2",)
    assert _statuses_by_subject(after) == {"R-1": {"answered"}, "R-2": {"stale"}}


def test_the_digest_a_question_reads_is_the_one_the_delta_leaves(one_child):
    snap, prepared = one_child
    spent = asked(snap, prepared, status="answered")
    unchanged = Change(collections=frozenset({"losses"}))
    same = apply(spent, CandidateDelta(base_rev=spent.rev, change=unchanged))
    adds = NewRecord(handle="n1", record=_loss("n1"))
    more = apply(spent, CandidateDelta(base_rev=spent.rev, new=(adds,)))
    assert [q.status for q in same.questions if q.key in prepared.children] == [
        "answered"
    ]
    assert [q.status for q in more.questions if q.key in prepared.children] == ["stale"]


def test_a_question_that_no_action_enumerates_goes_stale_on_the_collection_name(
    one_child,
):
    snap, prepared = one_child
    gone = QuestionKey(action="relate_risks_to_losses", subject="RK-gone")
    reader = Question(
        key=gone,
        status="answered",
        deps=QuestionDeps(collections=(("losses", "x"),)),
        subjects=(),
        template_hash="t",
    )
    held = snap.model_copy(update={"questions": (*snap.questions, reader)})
    change = Change(collections=frozenset({"losses"}))
    after = apply(held, CandidateDelta(base_rev=held.rev, change=change))
    assert _question(after, gone).status == "stale"


def test_only_the_actions_of_the_questions_that_read_a_collection_are_enumerated():
    snap = payments_complete().snapshot
    beliefs = _settled(snap, "identify_beliefs").questions
    actions = _settled(snap, "identify_control_actions").questions
    held = snap.model_copy(update={"questions": (*beliefs, *actions)})
    delta = CandidateDelta(base_rev=snap.rev)
    change = Change(collections=frozenset({"variables"}))
    found = _current_deps(held, change, frozenset(), delta)
    assert found
    assert {key.action for key in found} == {"identify_beliefs"}
    assert _current_deps(held, Change(), frozenset(), delta) == {}
    exclude = frozenset(q.key for q in beliefs)
    assert _current_deps(held, change, exclude, delta) == {}
