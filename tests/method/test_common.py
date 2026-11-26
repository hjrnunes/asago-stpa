"""Tests for the helpers every step module shares."""

import hashlib
import json

import pytest
from pydantic import TypeAdapter, ValidationError

from asago_stpa.delta import Edit, NewRecord
from asago_stpa.logic.judgements import canonical
from asago_stpa.method.common import (
    ANSWER_REF,
    PENDING,
    RUN_REF,
    UNSTATED_DOMAIN,
    added,
    cited_by_run,
    collection,
    deps,
    documents,
    domain_claim,
    evidence,
    made_by,
    merged,
    next_handles,
    numbered,
    per_record,
    provenance,
    read_ref,
    recited,
    revision_of,
    template_path,
    words,
)
from asago_stpa.method.replies import Handle
from asago_stpa.method.spec import Subject
from asago_stpa.model.base import EvidenceRef, ProvenanceRef, QuestionDeps
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.purpose import Loss, Vulnerability
from asago_stpa.model.snapshot import Snapshot, with_added

HANDLE = TypeAdapter(Handle)


def source_pairs(snap: Snapshot):
    return tuple((d.id, d.digest) for d in (documents(snap)))


def loss(handle: str, statement: str = "s") -> Loss:
    return Loss(id=handle, statement=statement, from_values=(), from_risks=())


# The reserved refs.


def test_pending_is_not_a_handle():
    assert PENDING == "n0"
    with pytest.raises(ValidationError):
        HANDLE.validate_python(PENDING)
    assert HANDLE.validate_python("n1") == "n1"


def test_the_answer_and_run_are_cited_under_the_pending_ref():
    assert ANSWER_REF == ProvenanceRef(kind="answer", ref="n0", rev=0)
    assert RUN_REF == ProvenanceRef(kind="deterministic", ref="n0", rev=0)
    assert (ANSWER_REF.kind, ANSWER_REF.ref, ANSWER_REF.rev) == ("answer", PENDING, 0)
    assert (RUN_REF.kind, RUN_REF.ref, RUN_REF.rev) == ("deterministic", PENDING, 0)


# Subjects and dependencies.


def test_documents_list_the_use_case_then_the_supporting_sources(pay_snapshot_start):
    source = pay_snapshot_start.input
    assert documents(pay_snapshot_start) == (
        source.use_case,
        *source.supporting_sources,
    )
    assert [d.id for d in documents(pay_snapshot_start)] == [
        "doc-use-case",
        "doc-procedures",
    ]


def test_a_collection_is_named_and_digested(pay_snapshot_values):
    name, digest = collection("values", pay_snapshot_values.values)
    assert name == "values"
    assert len(digest) == 64 and int(digest, 16) >= 0


def test_an_empty_collection_digests_the_empty_list():
    assert collection("none", ()) == ("none", hashlib.sha256(b"[]").hexdigest())


def test_a_collection_digest_is_stable_for_equal_items(pay_snapshot_values):
    first = collection("values", pay_snapshot_values.values)
    copies = tuple(v.model_copy() for v in pay_snapshot_values.values)
    assert collection("values", copies) == first
    assert collection("values", iter(pay_snapshot_values.values)) == first


def test_a_collection_digest_changes_when_an_item_changes(pay_snapshot_values):
    (value,) = pay_snapshot_values.values
    before = collection("values", (value,))
    edited = value.model_copy(update={"statement": "A different statement."})
    assert collection("values", (edited,))[1] != before[1]
    other = value.model_copy(update={"id": "VAL-2"})
    assert collection("values", (value, other))[1] != before[1]
    assert (
        collection("values", (other, value))[1]
        != collection("values", (value, other))[1]
    )


def test_a_collection_digest_ignores_the_revision_and_the_provenance_of_an_item(
    pay_snapshot_values,
):
    (value,) = pay_snapshot_values.values
    before = collection("values", (value,))
    cited = ProvenanceRef(kind="answer", ref="ANS-9", rev=0)
    moved = value.model_copy(update={"rev": value.rev + 1, "derived_from": (cited,)})
    assert collection("values", (moved,)) == before


def test_a_collection_name_does_not_change_the_digest(pay_snapshot_values):
    first = collection("values", pay_snapshot_values.values)
    second = collection("goals", pay_snapshot_values.values)
    assert (first[0], second[0]) == ("values", "goals")
    assert first[1] == second[1]


def test_deps_list_the_records_the_collections_and_every_source(pay_snapshot_values):
    snap = pay_snapshot_values
    revised = snap.stakeholders[0].model_copy(update={"rev": 3})
    gathered = (collection("losses", snap.losses), collection("values", snap.values))
    result = deps(snap, (revised, snap.values[0]), gathered)
    assert isinstance(result, QuestionDeps)
    assert result.records == (("ST-1", 3), ("VAL-1", 0))
    assert result.collections == gathered
    assert result.sources == source_pairs(snap)
    assert len(result.sources) == 2
    assert (result.claims, result.spec_digest) == (frozenset(), "")


def test_deps_list_the_claim_pairs_they_read(pay_snapshot_values):
    snap = pay_snapshot_values
    gathered = (collection("losses", snap.losses),)
    result = deps(snap, snap.values, gathered, ("CF-2|effect", "CF-1|effect"))
    assert result.claims == frozenset({"CF-1|effect", "CF-2|effect"})
    assert result == deps(snap, snap.values, gathered).model_copy(
        update={"claims": result.claims}
    )


def test_deps_without_records_or_collections_still_list_the_sources(
    pay_snapshot_start,
):
    result = deps(pay_snapshot_start, ())
    assert result.records == () and result.collections == ()
    assert result.sources == source_pairs(pay_snapshot_start)


def test_deps_follow_the_text_of_a_source(pay_snapshot_start):
    base = deps(pay_snapshot_start, ())
    edited_use_case = pay_snapshot_start.input.use_case.model_copy(
        update={"text": "A different use case."}
    )
    edited = pay_snapshot_start.model_copy(
        update={
            "input": pay_snapshot_start.input.model_copy(
                update={"use_case": edited_use_case}
            )
        }
    )
    assert deps(edited, ()).sources != base.sources


def test_per_record_yields_one_subject_for_each_record(pay_snapshot_stakeholders):
    snap = pay_snapshot_stakeholders
    second = snap.stakeholders[0].model_copy(update={"id": "ST-2", "rev": 4})
    snap = with_added(snap, second)
    subjects = per_record(snap, snap.stakeholders)
    assert [s.key for s in subjects] == ["ST-1", "ST-2"]
    assert [s.subjects for s in subjects] == [("ST-1",), ("ST-2",)]
    assert [s.deps.records for s in subjects] == [(("ST-1", 0),), (("ST-2", 4),)]
    assert all(isinstance(s, Subject) and s.scope == "" for s in subjects)
    assert all(s.deps.sources == source_pairs(snap) for s in subjects)
    assert subjects[0].deps == deps(snap, snap.stakeholders[:1])


def test_per_record_with_no_record_yields_no_subject(pay_snapshot_start):
    assert per_record(pay_snapshot_start, ()) == ()


# Provenance and evidence.


def test_read_ref_cites_a_held_record_at_its_revision(pay_snapshot_scope):
    later = pay_snapshot_scope.scopes[0].model_copy(update={"id": "SCO-2", "rev": 3})
    snap = with_added(pay_snapshot_scope, later)
    assert read_ref(snap, "SCO-1") == ProvenanceRef(kind="record", ref="SCO-1", rev=0)
    assert read_ref(snap, "SCO-2") == ProvenanceRef(kind="record", ref="SCO-2", rev=3)


@pytest.mark.parametrize("item", ["doc-use-case", "R1", "ST-9"])
def test_read_ref_cites_anything_else_as_an_input_at_revision_zero(
    item, pay_snapshot_scope
):
    assert read_ref(pay_snapshot_scope, item) == ProvenanceRef(
        kind="input", ref=item, rev=0
    )


def test_provenance_starts_with_the_answer_and_follows_the_subject(
    pay_snapshot_scope,
):
    subject = Subject(
        key="k",
        subjects=("doc-use-case", "SCO-1", "R2"),
        deps=QuestionDeps(),
    )
    assert provenance(pay_snapshot_scope, subject) == (
        ANSWER_REF,
        ProvenanceRef(kind="input", ref="doc-use-case", rev=0),
        ProvenanceRef(kind="record", ref="SCO-1", rev=0),
        ProvenanceRef(kind="input", ref="R2", rev=0),
    )


def test_provenance_of_a_subject_that_concerns_nothing_is_the_answer(
    pay_snapshot_scope,
):
    subject = Subject(key="k", subjects=(), deps=QuestionDeps())
    assert provenance(pay_snapshot_scope, subject) == (ANSWER_REF,)


def test_evidence_gives_one_span_ref_for_each_span():
    assert evidence(["SP-2", "SP-1"]) == (
        EvidenceRef(kind="span", ref="SP-2"),
        EvidenceRef(kind="span", ref="SP-1"),
    )
    assert evidence(()) == ()


# Domain claims.


def test_a_domain_claim_that_cites_spans_rests_on_the_sources():
    claim = domain_claim(
        "n3", "n1", ("approved", "not approved"), ("SP-1", "SP-2"), (ANSWER_REF,)
    )
    assert claim == Claim(
        id="n3",
        subject="n1",
        attribute="domain",
        scope=ClaimScope(
            items=frozenset({"approved", "not approved"}), exhaustive=True
        ),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="source",
        evidence=(
            EvidenceRef(kind="span", ref="SP-1"),
            EvidenceRef(kind="span", ref="SP-2"),
        ),
        rationale=None,
        derived_from=(ANSWER_REF,),
    )


def test_a_domain_claim_that_cites_no_span_is_an_assumption():
    claim = domain_claim("n2", "n1", ("yes", "no"), (), (ANSWER_REF,))
    assert claim == Claim(
        id="n2",
        subject="n1",
        attribute="domain",
        scope=ClaimScope(items=frozenset({"yes", "no"}), exhaustive=True),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="assumption",
        evidence=(),
        rationale=UNSTATED_DOMAIN,
        derived_from=(ANSWER_REF,),
    )


# New records.


def test_added_files_each_record_under_its_own_id(pay_snapshot_values):
    first = pay_snapshot_values.values[0].model_copy(update={"id": "n1"})
    second = loss("n7")
    assert added((first, second)) == (
        NewRecord(handle="n1", record=first),
        NewRecord(handle="n7", record=second),
    )
    assert added(()) == ()


def test_numbered_hands_out_n1_n2_and_so_on():
    seen: list[tuple[str, str]] = []

    def build(handle: str, item: str) -> Loss:
        seen.append((handle, item))
        return loss(handle, item)

    new = numbered(["a", "b", "c"], build)
    assert seen == [("n1", "a"), ("n2", "b"), ("n3", "c")]
    assert [n.handle for n in new] == ["n1", "n2", "n3"]
    assert [n.record.id for n in new] == ["n1", "n2", "n3"]
    assert [n.record.statement for n in new] == ["a", "b", "c"]


def test_numbered_with_no_item_adds_nothing():
    assert numbered((), lambda handle, item: loss(handle)) == ()


# Templates.


def test_template_path_names_the_question_template():
    assert template_path("x") == "prompts/templates/questions/x.j2"


# Handles.


def test_next_handles_follow_the_highest_one_taken():
    assert next_handles((), 2) == ("n1", "n2")
    assert next_handles(["n1", "n3"], 2) == ("n4", "n5")
    assert next_handles(iter(["n2"]), 1) == ("n3",)


def test_next_handles_compare_numbers_not_text():
    assert next_handles(["n9", "n10"], 1) == ("n11",)
    assert next_handles(["n10", "n9"], 2) == ("n11", "n12")


def test_next_handles_for_a_count_of_zero_is_empty():
    assert next_handles(["n1"], 0) == ()


def test_next_handles_are_valid_handles():
    assert all(HANDLE.validate_python(h) == h for h in next_handles(["n41"], 3))


# Merging and revising.


def test_merged_keeps_first_seen_order_and_drops_repeats():
    assert merged(("X-2", "X-1"), ["X-1", "X-3"], iter(["X-2", "n1"])) == (
        "X-2",
        "X-1",
        "X-3",
        "n1",
    )
    assert merged() == () and merged((), ()) == ()


def vulnerability(**update) -> Vulnerability:
    fields = {
        "id": "V-1",
        "rev": 2,
        "system": "The assistant",
        "condition": "It pays an unapproved invoice.",
        "losses": ("L-1",),
        "about": ("X-1",),
        "parent": None,
    }
    return Vulnerability(**(fields | update))


def test_revision_of_sets_each_changed_field_as_canonical_json():
    edits = revision_of(
        vulnerability(), (("about", ("X-1", "n1")), ("system", "The payer"))
    )
    assert edits == (
        Edit(
            id="V-1",
            rev=2,
            fields=(("about", canonical(["X-1", "n1"])), ("system", '"The payer"')),
        ),
    )


def test_revision_of_leaves_out_a_field_that_does_not_change():
    edits = revision_of(
        vulnerability(), (("system", "The assistant"), ("about", ("X-1", "n1")))
    )
    assert [name for name, _ in edits[0].fields] == ["about"]


def test_revision_of_with_no_change_makes_no_edit():
    record = vulnerability()
    assert revision_of(record, (("system", "The assistant"), ("about", ("X-1",)))) == ()
    assert revision_of(record, ()) == ()


def test_recited_makes_the_record_rest_on_the_origin():
    origin = (ANSWER_REF, ProvenanceRef(kind="record", ref="L-1", rev=3))
    (edit,) = (recited(vulnerability(), origin),)
    assert (edit.id, edit.rev) == ("V-1", 2)
    assert [name for name, _ in edit.fields] == ["derived_from"]
    assert json.loads(dict(edit.fields)["derived_from"]) == [
        {"kind": "answer", "ref": "n0", "rev": 0},
        {"kind": "record", "ref": "L-1", "rev": 3},
    ]


def test_recited_sets_the_changed_fields_before_the_provenance():
    edit = recited(
        vulnerability(),
        (ANSWER_REF,),
        (("system", "The payer"), ("about", ("X-1",))),
    )
    assert [name for name, _ in edit.fields] == ["system", "derived_from"]
    assert dict(edit.fields)["system"] == '"The payer"'


def test_recited_sets_the_provenance_even_when_nothing_else_changes():
    record = vulnerability()
    edit = recited(record, record.derived_from, (("system", record.system),))
    assert [name for name, _ in edit.fields] == ["derived_from"]


@pytest.mark.parametrize(
    ("text", "spelled"),
    [
        ("Record Approval", "record approval"),
        ("  record\tapproval\n", "record approval"),
        ("RECORD_APPROVAL", "record_approval"),
        ("", ""),
    ],
)
def test_words_leave_the_words_of_a_text_in_lower_case_and_single_spaces(text, spelled):
    assert words(text) == spelled


def test_two_spellings_of_a_label_have_the_same_words():
    assert words(" Pay   Invoice ") == words("pay invoice")
    assert words("pay_invoice") != words("pay invoice")


def answer_to(question: QuestionKey, answer_id: str) -> Answer:
    return Answer(
        id=answer_id,
        question=question,
        request_id=f"req-{answer_id}",
        content_digest=f"digest-{answer_id}",
        payload_json="{}",
        premises=QuestionDeps(),
    )


def citing(record, *refs: ProvenanceRef):
    return record.model_copy(update={"derived_from": refs})


ASKED = QuestionKey(action="identify_vulnerabilities", subject="scope")
OTHER = QuestionKey(action="identify_vulnerabilities", subject="other")


def test_a_record_that_cites_an_answer_to_the_question_is_made_by_it(
    pay_snapshot_start,
):
    snap = with_added(pay_snapshot_start, answer_to(ASKED, "ANS-1"))
    cited = citing(vulnerability(), ProvenanceRef(kind="answer", ref="ANS-1", rev=0))
    assert made_by(snap, ASKED, cited)


def test_a_record_that_cites_an_answer_to_another_question_is_not_made_by_it(
    pay_snapshot_start,
):
    snap = with_added(
        pay_snapshot_start, answer_to(ASKED, "ANS-1"), answer_to(OTHER, "ANS-2")
    )
    cited = citing(vulnerability(), ProvenanceRef(kind="answer", ref="ANS-2", rev=0))
    assert not made_by(snap, ASKED, cited)


def test_a_record_that_cites_a_record_with_the_id_of_an_answer_is_not_made_by_it(
    pay_snapshot_start,
):
    snap = with_added(pay_snapshot_start, answer_to(ASKED, "ANS-1"))
    cited = citing(vulnerability(), ProvenanceRef(kind="record", ref="ANS-1", rev=0))
    assert not made_by(snap, ASKED, cited)


def test_a_record_that_cites_no_answer_is_made_by_none(pay_snapshot_start):
    snap = with_added(pay_snapshot_start, answer_to(ASKED, "ANS-1"))
    assert not made_by(snap, ASKED, citing(vulnerability()))


def test_a_record_that_cites_several_answers_is_made_by_any_of_them(pay_snapshot_start):
    snap = with_added(pay_snapshot_start, answer_to(ASKED, "ANS-2"))
    cited = citing(
        vulnerability(),
        ProvenanceRef(kind="answer", ref="ANS-1", rev=0),
        ProvenanceRef(kind="answer", ref="ANS-2", rev=0),
    )
    assert made_by(snap, ASKED, cited)


# Findings of a run.


def finding(handle: str) -> Finding:
    return Finding(
        id=handle,
        rule="risks.untraced",
        kind="coverage_gap",
        severity="warning",
        subjects=(),
        status="open",
        message=f"finding {handle}",
    )


def test_cited_by_run_gives_each_finding_the_run_as_its_source():
    cited = cited_by_run(iter([finding("n1"), finding("n2")]))
    assert [f.derived_from for f in cited] == [(RUN_REF,), (RUN_REF,)]
    assert [f.model_copy(update={"derived_from": ()}) for f in cited] == [
        finding("n1"),
        finding("n2"),
    ]


def test_cited_by_run_with_no_finding_is_empty():
    assert cited_by_run(()) == ()
