"""Tests for what the findings of the structure review read.

A finding that a model answer raised reads what its question read, so it goes
stale when the question does. The finding of an edit that cannot apply reads the
record the edit names. The end-to-end tests make each finding through the engine
(`compile_submission`, `run_deterministic` and `apply`), never by hand.
"""

import asyncio
import json
import re
from collections.abc import Iterable

import pytest
from answer_helpers import question_of
from core_helpers import case_of, child_of, delta_of, flat_of
from ledger import ledger_helpers as h
from logic.logic_helpers import claim, effect, effect_claim, freshness_claim
from method_helpers import consequence_of
from rerun_helpers import checked, due

from asago_stpa.acquire.protocol import RenderedRequest, Submission, Usage
from asago_stpa.aliasing import ViewRefs, build_alias_table
from asago_stpa.core import apply, record_conflicts, run_deterministic
from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.logic.claim_state import standings
from asago_stpa.method.common import collection, deps, structure_variables
from asago_stpa.method.registry import by_name
from asago_stpa.method.spec import Subject
from asago_stpa.model.base import QuestionDeps, Record
from asago_stpa.model.claims import Claim
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import Answer, Budgets, QuestionKey
from asago_stpa.model.snapshot import TABLES, Snapshot, get, with_added, with_replaced
from asago_stpa.resolve import ResolutionEntry, resolve
from asago_stpa.runner import resume
from asago_stpa.testing.scripted import UNSCRIPTED
from asago_stpa.views.project import _REVIEWED as _SHOWN

ENFORCEMENT = "assess_constraint_enforcement"
COORDINATION = "assess_coordination"
REVIEW = "review_control_structure"
REVISIONS = "apply_structure_revisions"
UNENFORCED = "structure.constraint_unenforced"
UNDOCUMENTED = "structure.enforcement_undocumented"
INCONSISTENT = "coordination.models_inconsistent"
NOTE = "structure.review_note"
DANGLING = "structure.dangling_reference"
UNRELATED = "inputs.risk_incomplete"
HANDLE = re.compile(r"^n[0-9]+$")

# The tables of the records a review may revise, in the order it reads them.
STRUCTURE = (
    "entities",
    "responsibilities",
    "allocations",
    "responsibility_constraints",
    "control_actions",
    "control_flows",
)
# The tables of the control structure that the reviewer sees, in the order it sees
# them: the six above and the variables the review reads but does not revise.
REVIEWED = (
    "entities",
    "responsibilities",
    "allocations",
    "responsibility_constraints",
    "variables",
    "control_actions",
    "control_flows",
)
RENAME = {"element": "CA-1", "field": "label", "value": "pay_it"}
SINK = {"element": "E-9", "field": "name", "value": "the sink"}

# The collections that a finding of the review reads besides the tables: one for
# each note and one for each edit that cannot apply, so that a newer review answer
# can stale the finding of what it no longer says.
NOTE_READ = "review_note:"
EDIT_READ = "review_edit:"


# What each question reads, written out from the tables.


def _constraint_reads(snap: Snapshot, constraint: str) -> QuestionDeps:
    holders = {a.holder for a in snap.allocations}
    named = {x for v in snap.vulnerabilities for x in v.about}
    return deps(
        snap,
        (get(snap, constraint), *(v for v in snap.variables if v.id in named)),
        (
            collection("vulnerabilities", snap.vulnerabilities),
            collection("control_actions", snap.control_actions),
            collection("control_flows", snap.control_flows),
            collection("responsibilities", snap.responsibilities),
            collection("allocations", snap.allocations),
            collection("entities", [e for e in snap.entities if e.id in holders]),
        ),
    )


def _coordination_reads(
    snap: Snapshot,
    subjects: tuple[str, ...],
    pairs: Iterable[str] = (),
    shown: bool = False,
) -> QuestionDeps:
    """The reads of the enumeration, or of a question when `shown` adds the updates
    and flows around its subject, and the variables of its domain pairs, each at its
    revision."""
    around = (
        (
            collection("belief_updates", snap.belief_updates),
            collection("information_flows", snap.information_flows),
        )
        if shown
        else ()
    )
    named = {pair.split("|")[0] for pair in pairs if pair.endswith("|domain")}
    variables = (
        tuple(v for v in snap.variables if v.id in named and v.id not in subjects)
        if shown
        else ()
    )
    return deps(
        snap,
        (*(get(snap, subject) for subject in subjects), *variables),
        (
            collection("allocations", snap.allocations),
            collection("beliefs", snap.beliefs),
            collection("control_actions", snap.control_actions),
            collection("control_flows", snap.control_flows),
            collection("responsibilities", snap.responsibilities),
            collection("vulnerabilities", snap.vulnerabilities),
            collection("entities", snap.entities),
            collection("claim_resolutions", snap.claim_resolutions),
            *around,
        ),
        pairs,
    )


def _review_reads(snap: Snapshot) -> QuestionDeps:
    """The records the review may revise, and each table of the others it sees."""
    return deps(
        snap,
        tuple(r for name in STRUCTURE for r in getattr(snap, name)),
        tuple(
            collection(
                name,
                structure_variables(snap)
                if name == "variables"
                else getattr(snap, name),
            )
            for name in REVIEWED
            if name not in STRUCTURE
        )
        + (collection("system_constraints", snap.system_constraints),),
    )


def _names(reads: QuestionDeps, prefix: str) -> list[str]:
    """The names of the collections `reads` holds under `prefix`."""
    return [name for name, _ in reads.collections if name.startswith(prefix)]


def _apart_from(reads: QuestionDeps, prefix: str) -> QuestionDeps:
    """`reads` without the collections it holds under `prefix`."""
    kept = tuple(c for c in reads.collections if not c[0].startswith(prefix))
    return reads.model_copy(update={"collections": kept})


# Consequences on a snapshot.


def _subject(name: str, snap: Snapshot, key: str) -> Subject:
    return next(s for s in by_name(name).enumerate(snap) if s.key == key)


def _findings(name: str, snap: Snapshot, key: str, payload: dict):
    subject = _subject(name, snap, key)
    return consequence_of(by_name(name), snap, payload, subject).findings


def _no_action(**fields) -> dict:
    return {
        "kind": "answer",
        "status": "no_action",
        "actions": [],
        "reason": "no enforcing action",
        "spans": [],
        **fields,
    }


def _inconsistent() -> dict:
    reason = "the two holders can act against each other"
    return {"kind": "answer", "answer": "inconsistent", "reason": reason, "spans": []}


def _noted(*notes: str) -> dict:
    """A review that mends nothing and leaves one note on each of its tips."""
    tips = ("functional_labels", "no_vague_labels", "every_process_controlled")
    return {
        "kind": "answer",
        "tips": [
            {"tip": tip, "ok": False, "edits": [], "note": note}
            for tip, note in zip(tips, notes, strict=False)
        ],
    }


def _bumped(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    """`snap` with the record `item_id` at its next revision."""
    current = get(snap, item_id)
    return with_replaced(
        snap, current.model_copy(update={"rev": current.rev + 1, **changes})
    )


def _reviewed_by(
    snap: Snapshot,
    edits: list[dict],
    read: tuple[tuple[str, int], ...] = (),
    note: str = "",
    answer_id: str = "ANS-1",
) -> Snapshot:
    """`snap` with a review answer `answer_id` that asks for `edits` and leaves
    `note`, after it read the revisions `read`. No revision has applied them."""
    tip = {"tip": "no_vague_labels", "ok": False, "edits": edits, "note": note}
    answer = Answer(
        id=answer_id,
        question=QuestionKey(action=REVIEW, subject="control_structure"),
        request_id="req-1",
        content_digest="digest-1",
        payload_json=json.dumps({"kind": "answer", "tips": [tip]}),
        premises=QuestionDeps(records=read),
    )
    return with_added(snap, answer)


def _revision_findings(snap: Snapshot) -> tuple[Finding, ...]:
    return consequence_of(by_name(REVISIONS), snap).findings


# The findings a model answer raises read what the question read.


@pytest.mark.parametrize(
    ("spans", "rule"), [(["SP-1"], UNENFORCED), ([], UNDOCUMENTED)]
)
def test_an_unenforced_constraint_reads_what_its_question_read(
    pay_snapshot_controllers, spans, rule
):
    snap = pay_snapshot_controllers
    (found,) = _findings(ENFORCEMENT, snap, "SC-1a", _no_action(spans=spans))
    assert found.rule == rule
    assert found.dependencies == _constraint_reads(snap, "SC-1a")
    assert found.dependencies.records[0] == ("SC-1a", 0)
    assert found.dependencies.sources
    assert found.dependencies == _subject(ENFORCEMENT, snap, "SC-1a").deps


def test_each_constraint_finding_reads_its_own_constraint(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    (found,) = _findings(ENFORCEMENT, snap, "SC-5b", _no_action())
    assert found.dependencies == _constraint_reads(snap, "SC-5b")
    assert found.dependencies.records[0] == ("SC-5b", 0)


def test_a_constraint_finding_reads_the_revision_its_question_read(
    pay_snapshot_controllers,
):
    snap = _bumped(pay_snapshot_controllers, "SC-1a", statement="Pay approved bills.")
    (found,) = _findings(ENFORCEMENT, snap, "SC-1a", _no_action())
    assert found.dependencies.records[0] == ("SC-1a", 1)
    assert found.dependencies == _constraint_reads(snap, "SC-1a")


def test_an_inconsistent_subject_reads_what_its_question_read(pay_snapshot_two_holders):
    snap = pay_snapshot_two_holders
    (found,) = _findings(COORDINATION, snap, "R-1", _inconsistent())
    assert found.rule == INCONSISTENT
    assert found.dependencies == _coordination_reads(snap, ("R-1",), shown=True)
    assert found.dependencies.records == (("R-1", 0),)
    assert found.dependencies.sources
    assert found.dependencies == _subject(COORDINATION, snap, "R-1").deps


def test_a_review_note_reads_the_structure_the_review_read(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    (found,) = _findings(REVIEW, snap, "control_structure", _noted("Vague."))
    assert found.rule == NOTE
    assert _apart_from(found.dependencies, NOTE_READ) == _review_reads(snap)
    assert [
        name for name, _ in _apart_from(found.dependencies, NOTE_READ).collections
    ] == ["variables", "system_constraints"]
    assert len(_names(found.dependencies, NOTE_READ)) == 1
    assert [record for record, _ in found.dependencies.records] == [
        "E-1",
        "E-2",
        "E-3",
        "E-4",
        "R-1",
        "R-2",
        "RAL-1",
        "RAL-2",
        "CA-1",
        "CF-1",
    ]
    assert found.dependencies.sources


def test_the_review_reads_every_table_the_reviewer_sees():
    assert REVIEWED == _SHOWN


def test_the_review_subject_reads_the_tables_the_reviewer_sees(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    subject = _subject(REVIEW, snap, "control_structure")
    assert subject.deps == _review_reads(snap)
    revisable = {r.id for name in STRUCTURE for r in getattr(snap, name)}
    assert {record for record, _ in subject.deps.records} == revisable


def test_the_revisions_read_only_the_records_a_review_may_revise(
    pay_snapshot_reviewed,
):
    snap = pay_snapshot_reviewed
    subject = _subject(REVISIONS, snap, "structure_revisions")
    revisable = {r.id for name in STRUCTURE for r in getattr(snap, name)}
    assert {record for record, _ in subject.deps.records} == revisable


def test_every_note_of_a_review_reads_the_same_structure_and_its_own_note(
    pay_snapshot_controllers,
):
    snap = _bumped(pay_snapshot_controllers, "CA-1", label="pay_elsewhere")
    found = _findings(REVIEW, snap, "control_structure", _noted("One.", "Two."))
    assert len(found) == 2
    assert {_apart_from(f.dependencies, NOTE_READ) for f in found} == {
        _review_reads(snap)
    }
    assert ("CA-1", 1) in found[0].dependencies.records
    first, second = (_names(f.dependencies, NOTE_READ) for f in found)
    assert len(first) == len(second) == 1
    assert first != second


# The finding of an edit that cannot apply reads the record the edit names.


def test_an_edit_of_a_record_that_moved_on_reads_the_record_it_found(
    pay_snapshot_controllers,
):
    snap = _reviewed_by(pay_snapshot_controllers, [RENAME], read=(("CA-1", 0),))
    (found,) = _revision_findings(_bumped(snap, "CA-1", label="pay_elsewhere"))
    assert found.rule == DANGLING
    assert _apart_from(found.dependencies, EDIT_READ) == QuestionDeps(
        records=(("CA-1", 1),)
    )
    assert _names(found.dependencies, EDIT_READ) == ["review_edit:CA-1.label"]


@pytest.mark.parametrize(
    ("element", "field", "value", "table"),
    [
        ("E-1", "name", "the owner", "entities"),
        ("R-1", "statement", "Approve invoices.", "responsibilities"),
        ("RAL-1", "share", "shared", "allocations"),
        ("CA-1", "label", "pay_it", "control_actions"),
        ("CF-1", "recipient", "E-4", "control_flows"),
    ],
)
def test_an_edit_of_a_vanished_record_reads_the_table_that_held_it(
    pay_snapshot_controllers, element, field, value, table
):
    edit = {"element": element, "field": field, "value": value}
    snap = _reviewed_by(pay_snapshot_controllers, [edit])
    snap = snap.model_copy(update={table: ()})
    (found,) = _revision_findings(snap)
    assert found.subjects == (element,)
    assert _apart_from(found.dependencies, EDIT_READ) == QuestionDeps(
        collections=(collection(table, ()),)
    )
    assert _names(found.dependencies, EDIT_READ) == [f"review_edit:{element}.{field}"]


def test_an_edit_of_a_missing_element_reads_the_table_as_it_stands(
    pay_snapshot_controllers,
):
    snap = _reviewed_by(pay_snapshot_controllers, [SINK])
    (found,) = _revision_findings(snap)
    assert snap.entities
    assert _apart_from(found.dependencies, EDIT_READ) == QuestionDeps(
        collections=(collection("entities", snap.entities),)
    )
    assert _names(found.dependencies, EDIT_READ) == ["review_edit:E-9.name"]


def test_each_blocked_edit_reads_its_own_element(pay_snapshot_controllers):
    snap = _reviewed_by(pay_snapshot_controllers, [RENAME, SINK], read=(("CA-1", 0),))
    snap = _bumped(snap, "CA-1", label="pay_elsewhere")
    found = _revision_findings(snap)
    assert [(f.subjects, _apart_from(f.dependencies, EDIT_READ)) for f in found] == [
        (("CA-1",), QuestionDeps(records=(("CA-1", 1),))),
        (("E-9",), QuestionDeps(collections=(collection("entities", snap.entities),))),
    ]
    assert [_names(f.dependencies, EDIT_READ) for f in found] == [
        ["review_edit:CA-1.label"],
        ["review_edit:E-9.name"],
    ]


# End to end: a finding goes stale with what it read.


def _answered(snap: Snapshot, name: str, reply_of, refs: ViewRefs | None = None):
    """`snap` after the engine compiled and applied the replies `reply_of` gives
    to the one request that asks every subject of `name`."""
    return _answered_held(h.open_rows(snap, name), name, reply_of, refs)


def _applied(
    opened: Snapshot,
    name: str,
    reply_of,
    refs: ViewRefs | None = None,
    request_id: str = "req-1",
) -> Snapshot:
    """`opened` after the engine compiled and applied the replies to the request
    `request_id`, which asks every subject of `name`. `opened` holds their
    questions."""
    children = tuple(
        child_of(opened, name, s.key, s.scope, child=f"c{number}")
        for number, s in enumerate(by_name(name).enumerate(opened), 1)
    )
    aliases = build_alias_table(opened, refs or ViewRefs())
    case = case_of(opened, children, aliases=aliases, request_id=request_id)
    replies = {c.child: reply_of(c.key) for c in children}
    return apply(case.snap, delta_of(case, replies))


def _answered_held(
    opened: Snapshot,
    name: str,
    reply_of,
    refs: ViewRefs | None = None,
    request_id: str = "req-1",
):
    """`opened` after the engine compiled and applied the replies to the request
    `request_id`, which asks every subject of `name`, with every question
    answered. `opened` holds their questions."""
    after = _applied(opened, name, reply_of, refs, request_id)
    assert {q.status for q in after.questions} == {"answered"}
    return after


def _enforcement_reply(key: QuestionKey) -> dict:
    """SC-1a is unenforced and a sentence shows it, SC-1b is unenforced and no
    sentence does; the others cannot be assessed."""
    status = "no_action" if key.subject in ("SC-1a", "SC-1b") else "not_assessable"
    spans = ["S1"] if key.subject == "SC-1a" else []
    return flat_of(
        key, kind="answer", status=status, actions=[], reason="none", spans=spans
    )


def _coordination_reply(key: QuestionKey) -> dict:
    return flat_of(
        key, kind="answer", answer="inconsistent", reason="they clash", spans=[]
    )


def _review_reply(key: QuestionKey) -> dict:
    tips = [
        {"tip": "no_vague_labels", "ok": False, "edits": [RENAME], "note": "Vague."},
        {"tip": "every_process_controlled", "ok": False, "edits": [], "note": "None."},
    ]
    return flat_of(key, kind="answer", tips=tips)


def _enforced(snap: Snapshot) -> Snapshot:
    return _answered(snap, ENFORCEMENT, _enforcement_reply, ViewRefs(spans={"SP-1"}))


def _coordinated(snap: Snapshot) -> Snapshot:
    return _answered(snap, COORDINATION, _coordination_reply)


def _note_reply(key: QuestionKey) -> dict:
    """A review that mends nothing and leaves one note."""
    tips = [
        {"tip": "every_process_controlled", "ok": False, "edits": [], "note": "None."}
    ]
    return flat_of(key, kind="answer", tips=tips)


def _reviewed(snap: Snapshot) -> Snapshot:
    return _answered(snap, REVIEW, _review_reply, ViewRefs(elements={"CA-1"}))


def _reviewed_by_note(snap: Snapshot) -> Snapshot:
    """`snap` after a review that asks for no edit. It revises nothing, so the
    review reads on whatever moves."""
    return _answered(snap, REVIEW, _note_reply, ViewRefs(elements={"CA-1"}))


def _revised(snap: Snapshot) -> Snapshot:
    """`snap` after the deterministic action that applies the review's edits."""
    return apply(snap, run_deterministic(snap, h.item(snap, REVISIONS)))


def _with_unrelated(snap: Snapshot) -> Snapshot:
    """`snap` with an open finding that reads a table no delta here touches."""
    other = Finding(
        id="FND-9",
        rule=UNRELATED,
        kind="coverage_gap",
        severity="warning",
        subjects=(),
        dependencies=QuestionDeps(collections=(("risk_dispositions", "x"),)),
        status="open",
        message="A risk is incomplete.",
    )
    return with_added(snap, other)


def _adding(snap: Snapshot, *records: Record) -> CandidateDelta:
    """The delta that adds `records`, whose ids are their handles."""
    return CandidateDelta(
        base_rev=snap.rev,
        new=tuple(NewRecord(handle=r.id, record=r) for r in records),
    )


def _editing(snap: Snapshot, item_id: str, **fields) -> CandidateDelta:
    """The delta that sets `fields` of a record at the revision it holds."""
    edit = Edit(
        id=item_id,
        rev=get(snap, item_id).rev,
        fields=tuple((name, json.dumps(value)) for name, value in fields.items()),
    )
    return CandidateDelta(base_rev=snap.rev, edits=(edit,))


def _copy_of(snap: Snapshot, item_id: str) -> Record:
    """The record `item_id` as a new record under a handle."""
    return get(snap, item_id).model_copy(update={"id": "n1", "rev": 0})


def _statuses(snap: Snapshot) -> dict[tuple[str, tuple[str, ...]], str]:
    """The status of each finding, by its rule and the elements it names."""
    return {(f.rule, f.subjects): f.status for f in snap.findings}


def _reads_only_the_snapshot(snap: Snapshot, finding: Finding) -> None:
    """The finding reads no handle, each record at the revision `snap` holds and
    the claims of an element the snapshot holds. Every collection is a table or one
    of the names a review finding reads."""
    reads = finding.dependencies
    for record_id, rev in reads.records:
        assert not HANDLE.match(record_id)
        assert get(snap, record_id).rev == rev
    for pair in reads.claims:
        assert get(snap, pair.partition("|")[0])
    review = (NOTE_READ, EDIT_READ)
    assert all(
        name in dict(TABLES) or name.startswith(review) for name, _ in reads.collections
    )


def test_the_enforcement_findings_read_what_their_questions_read(
    pay_snapshot_controllers,
):
    snap = _enforced(pay_snapshot_controllers)
    assert _statuses(snap) == {
        (UNENFORCED, ("SC-1a",)): "open",
        (UNDOCUMENTED, ("SC-1b",)): "open",
    }
    asked = {q.key.subject: q for q in snap.questions}
    for found in snap.findings:
        assert found.dependencies != QuestionDeps()
        assert found.dependencies == asked[found.subjects[0]].deps
        _reads_only_the_snapshot(snap, found)


def test_editing_a_constraint_stales_only_the_finding_about_it(
    pay_snapshot_controllers,
):
    snap = _with_unrelated(_enforced(pay_snapshot_controllers))
    after = apply(snap, _editing(snap, "SC-1a", statement="Pay approved bills."))
    assert _statuses(after) == {
        (UNENFORCED, ("SC-1a",)): "stale",
        (UNDOCUMENTED, ("SC-1b",)): "open",
        (UNRELATED, ()): "open",
    }


def test_editing_a_control_action_stales_every_enforcement_finding(
    pay_snapshot_controllers,
):
    snap = _with_unrelated(_enforced(pay_snapshot_controllers))
    after = apply(snap, _editing(snap, "CA-1", label="pay_it"))
    assert _statuses(after) == {
        (UNENFORCED, ("SC-1a",)): "stale",
        (UNDOCUMENTED, ("SC-1b",)): "stale",
        (UNRELATED, ()): "open",
    }


def test_a_record_no_enforcement_question_reads_leaves_its_findings_open(
    pay_snapshot_controllers,
):
    snap = _enforced(pay_snapshot_controllers)
    after = apply(snap, _adding(snap, _copy_of(snap, "B-1")))
    assert set(_statuses(after).values()) == {"open"}


def test_the_inconsistency_finding_reads_what_its_question_read(
    pay_snapshot_two_holders,
):
    snap = _coordinated(pay_snapshot_two_holders)
    (found,) = snap.findings
    (asked,) = snap.questions
    assert found.rule == INCONSISTENT
    assert found.dependencies == asked.deps != QuestionDeps()
    _reads_only_the_snapshot(snap, found)


def test_editing_the_responsibility_stales_the_inconsistency_finding(
    pay_snapshot_two_holders,
):
    snap = _with_unrelated(_coordinated(pay_snapshot_two_holders))
    after = apply(snap, _editing(snap, "R-1", statement="Approve each bill."))
    assert _statuses(after) == {
        (INCONSISTENT, ("R-1",)): "stale",
        (UNRELATED, ()): "open",
    }


def test_an_allocation_made_later_stales_the_inconsistency_finding(
    pay_snapshot_two_holders,
):
    snap = _with_unrelated(_coordinated(pay_snapshot_two_holders))
    after = apply(snap, _adding(snap, _copy_of(snap, "RAL-2")))
    assert _statuses(after) == {
        (INCONSISTENT, ("R-1",)): "stale",
        (UNRELATED, ()): "open",
    }


def test_a_record_no_coordination_question_reads_leaves_its_finding_open(
    pay_snapshot_two_holders,
):
    snap = _coordinated(pay_snapshot_two_holders)
    after = apply(snap, _adding(snap, _copy_of(snap, "SC-1a")))
    assert _statuses(after) == {(INCONSISTENT, ("R-1",)): "open"}


# The coordination subjects read the effect claims their answer depends on, by claim
# pair, so a new claim or a resolution of a conflict between them stales what
# only the subjects of its action answered.

ENUMERATION = "enumerate_coordination_subjects"
SHA = "ab" * 32

# The questions of `pay_snapshot_acting`, by key, and the elements each finding
# names.
BY_CA_1 = "CA-1+F-1+V-1"
BY_CA_2 = "CA-2+F-1+V-5"
ACTING = {
    BY_CA_1: ("CA-1", "F-1", "V-1"),
    BY_CA_2: ("CA-2", "F-1", "V-5"),
    "R-1": ("R-1",),
    "X-2": ("X-2",),
    "E-2": ("E-2",),
}
# The subject that an effect claim of each flow of `pay_snapshot_acting` can move.
ACTION_OF = {"CF-1": BY_CA_1, "CF-3": BY_CA_1, "CF-2": BY_CA_2}


def _claiming(snap: Snapshot, *claims: Claim) -> CandidateDelta:
    """The delta that adds `claims`, whose ids are handles."""
    return CandidateDelta(base_rev=snap.rev, claims=claims)


def _effect_on(claim_id: str, flow: str, variable: str, result: str = "pay") -> Claim:
    """An effect claim saying that `flow` changes `variable`. Two of them on one
    flow and variable clash when their results differ."""
    return claim(
        flow, "effect", items={variable}, value=effect(result), claim_id=claim_id
    )


def _outcomes(snap: Snapshot) -> dict[str, tuple[str, str]]:
    """The status of each question of `pay_snapshot_acting` and of the finding it
    raised."""
    held = {f.subjects: f.status for f in snap.findings if f.rule == INCONSISTENT}
    return {
        q.key.subject: (q.status, held[ACTING[q.key.subject]]) for q in snap.questions
    }


def _settled(moved: dict[str, tuple[str, str]]) -> dict[str, tuple[str, str]]:
    """The outcomes when every question is answered and every finding open, but
    the ones in `moved`."""
    return {**{key: ("answered", "open") for key in ACTING}, **moved}


def _in_conflict(snap: Snapshot) -> Snapshot:
    """`snap` with two effect claims of `CF-1` that clash and the open conflict
    between them, added so that no question or finding of the ledger moves."""
    clashing = (effect_claim("CL-90", "refund"), effect_claim("CL-91", "charge"))
    return record_conflicts(with_added(snap, *clashing))


def _clashing(snap: Snapshot) -> Snapshot:
    """`snap` with a claim that clashes with `CL-80` and the open conflict between
    them, added so that no question or finding of the ledger moves."""
    return record_conflicts(with_added(snap, _effect_on("CL-90", "CF-1", "X-1", "no")))


def _keeping_first(snap: Snapshot) -> ResolutionEntry:
    """The decision that keeps the first claim of the only conflict."""
    (conflict,) = snap.claim_conflicts
    return ResolutionEntry(
        conflict=conflict.id,
        bundle_sha256=SHA,
        claims=conflict.claims,
        outcome="keep",
        keep=(conflict.claims[0][0],),
        reason="the owner confirmed it",
    )


def _inconsistencies(snap: Snapshot) -> list[str]:
    """The status of each inconsistency finding, sorted."""
    return sorted(f.status for f in snap.findings if f.rule == INCONSISTENT)


def test_each_kind_of_coordination_subject_reads_the_effect_claims_its_answer_needs(
    pay_snapshot_acting,
):
    snap = pay_snapshot_acting
    asked = {s.key: s.deps for s in by_name(COORDINATION).enumerate(snap)}
    assert asked == {
        BY_CA_1: _coordination_reads(
            snap, ACTING[BY_CA_1], {"CF-1|effect", "CF-3|effect", "X-1|domain"}, True
        ),
        BY_CA_2: _coordination_reads(
            snap, ACTING[BY_CA_2], {"CF-2|effect", "X-4|domain"}, True
        ),
        "R-1": _coordination_reads(snap, ("R-1",), shown=True),
        "X-2": _coordination_reads(snap, ("X-2",), {"X-2|domain"}, True),
        "E-2": _coordination_reads(snap, ("E-2",), shown=True),
    }
    assert all(
        name in dict(TABLES) for d in asked.values() for name, _ in d.collections
    )


def test_the_enumeration_reads_the_effect_claims_of_every_flow(
    pay_snapshot_acting,
):
    snap = pay_snapshot_acting
    (enumerated,) = by_name(ENUMERATION).enumerate(snap)
    pairs = {"CF-1|effect", "CF-2|effect", "CF-3|effect"}
    assert enumerated.deps == _coordination_reads(snap, (), pairs)


def test_every_kind_of_subject_is_answered_and_held_open_before_a_claim_moves(
    pay_snapshot_acting,
):
    snap = _coordinated(pay_snapshot_acting)
    assert _outcomes(snap) == _settled({})
    assert len(snap.findings) == len(ACTING)


@pytest.mark.parametrize("flow", ACTION_OF)
def test_a_new_effect_claim_stales_only_the_subjects_of_its_action(
    pay_snapshot_acting, flow
):
    snap = _coordinated(pay_snapshot_acting)
    after = apply(snap, _claiming(snap, _effect_on("n1", flow, "X-3")))
    assert _outcomes(after) == _settled({ACTION_OF[flow]: ("stale", "stale")})


@pytest.mark.parametrize("flow", ["CF-1", "CF-2"])
def test_an_effect_conflict_blocks_only_the_subjects_of_its_action(
    pay_snapshot_acting, flow
):
    snap = _coordinated(pay_snapshot_acting)
    variable = "X-1" if flow == "CF-1" else "X-4"
    clash = _effect_on("n1", flow, variable, "refund")
    after = apply(snap, _claiming(snap, clash))
    assert len(after.claim_conflicts) == 1
    assert _outcomes(after) == _settled(
        {ACTION_OF[flow]: ("blocked_conflict", "stale")}
    )


UNREAD = {
    "an effect claim of an element that is no flow": lambda: effect_claim(
        "n1", "refund", "IF-1"
    ),
    "another attribute of the flow": lambda: freshness_claim("n1", 1, "day", "CF-1"),
}


@pytest.mark.parametrize("make", UNREAD.values(), ids=UNREAD.keys())
def test_a_claim_on_a_pair_the_coordination_does_not_read_leaves_both_alone(
    pay_snapshot_two_holders, make
):
    snap = _with_unrelated(_coordinated(pay_snapshot_two_holders))
    after = apply(snap, _claiming(snap, make()))
    assert _statuses(after) == {
        (INCONSISTENT, ("R-1",)): "open",
        (UNRELATED, ()): "open",
    }
    assert [q.status for q in after.questions] == ["answered"]


@pytest.mark.parametrize("make", UNREAD.values(), ids=UNREAD.keys())
def test_a_claim_on_a_pair_no_subject_reads_leaves_every_question_alone(
    pay_snapshot_acting, make
):
    snap = _coordinated(pay_snapshot_acting)
    after = apply(snap, _claiming(snap, make()))
    assert _outcomes(after) == _settled({})


def test_resolving_a_conflict_of_effect_claims_stales_only_the_subjects_of_its_action(
    pay_snapshot_acting,
):
    snap = _clashing(_coordinated(pay_snapshot_acting))
    assert _outcomes(snap) == _settled({})
    after = resolve(snap, [_keeping_first(snap)], person="maria", bundle_sha256=SHA)
    assert _outcomes(after) == _settled({BY_CA_1: ("stale", "stale")})


def test_a_resolution_that_only_moves_standings_makes_the_enumeration_due(
    pay_snapshot_two_holders,
):
    snap = checked(_in_conflict(pay_snapshot_two_holders), ENUMERATION)
    assert due(snap, ENUMERATION) == ()
    after = resolve(snap, [_keeping_first(snap)], person="maria", bundle_sha256=SHA)
    assert after.claims == snap.claims
    assert dict(standings(after))["CL-91"] != "active"
    assert due(after, ENUMERATION) == ("coordination",)


def test_a_resolved_effect_conflict_leaves_one_open_finding_when_answered_again(
    pay_snapshot_acting,
):
    snap = _coordinated(pay_snapshot_acting)
    clash = _effect_on("n1", "CF-1", "X-1", "refund")
    conflicted = apply(snap, _claiming(snap, clash))
    assert _outcomes(conflicted)[BY_CA_1] == ("blocked_conflict", "stale")
    entry = _keeping_first(conflicted)
    resolved = resolve(conflicted, [entry], person="maria", bundle_sha256=SHA)
    assert _outcomes(resolved)[BY_CA_1] == ("stale", "stale")
    again = _answered_held(
        resolved, COORDINATION, _coordination_reply, request_id="req-2"
    )
    assert _inconsistencies(again) == ["open"] * len(ACTING) + ["stale"]


def test_the_review_note_reads_what_its_question_read(pay_snapshot_controllers):
    snap = _reviewed(pay_snapshot_controllers)
    (found,) = snap.findings
    (asked,) = snap.questions
    assert found.rule == NOTE
    assert _apart_from(found.dependencies, NOTE_READ) == asked.deps != QuestionDeps()
    assert len(_names(found.dependencies, NOTE_READ)) == 1
    _reads_only_the_snapshot(snap, found)


def test_the_revisions_a_review_asked_for_leave_its_note_and_its_question(
    pay_snapshot_controllers,
):
    snap = _with_unrelated(_reviewed(pay_snapshot_controllers))
    assert _statuses(snap) == {(NOTE, ()): "open", (UNRELATED, ()): "open"}
    after = _revised(snap)
    assert get(after, "CA-1").label == "pay_it"
    assert _statuses(after) == {(NOTE, ()): "open", (UNRELATED, ()): "open"}
    assert [q.status for q in after.questions] == ["answered"]


def test_editing_a_record_of_the_structure_stales_the_review_note(
    pay_snapshot_controllers,
):
    snap = _reviewed_by_note(pay_snapshot_controllers)
    after = apply(snap, _editing(snap, "E-4", name="the mail service"))
    assert _statuses(after) == {(NOTE, ()): "stale"}


@pytest.mark.parametrize(
    ("item_id", "fields"),
    [
        ("X-1", {"name": "the amount"}),
        ("SC-1a", {"statement": "Pay only invoices the owner has approved."}),
    ],
)
def test_editing_a_record_the_reviewer_sees_stales_the_review_and_its_note(
    pay_snapshot_controllers, item_id, fields
):
    snap = _reviewed_by_note(pay_snapshot_controllers)
    assert all(getattr(get(snap, item_id), name) != v for name, v in fields.items())
    after = apply(snap, _editing(snap, item_id, **fields))
    assert _statuses(after) == {(NOTE, ()): "stale"}
    assert [q.status for q in after.questions] == ["stale"]


@pytest.mark.parametrize("item_id", ["L-1", "V-1", "F-1"])
def test_a_record_the_reviewer_does_not_see_leaves_the_review_and_its_note_open(
    pay_snapshot_controllers, item_id
):
    snap = _reviewed(pay_snapshot_controllers)
    after = apply(snap, _adding(snap, _copy_of(snap, item_id)))
    assert _statuses(after) == {(NOTE, ()): "open"}
    assert [q.status for q in after.questions] == ["answered"]


@pytest.mark.parametrize(
    ("item_id", "fields"),
    [
        ("B-1", {"category": "previous_states"}),
        ("II-1", {"label": "the invoice total"}),
        ("IF-1", {"role": "proposed"}),
        ("BU-1", {"belief": "B-2"}),
    ],
)
def test_a_belief_or_information_record_leaves_the_review_and_its_note_open(
    pay_snapshot_controllers, item_id, fields
):
    snap = _reviewed_by_note(pay_snapshot_controllers)
    after = apply(snap, _editing(snap, item_id, **fields))
    assert _statuses(after) == {(NOTE, ()): "open"}
    assert [q.status for q in after.questions] == ["answered"]


def _moved_on(snap: Snapshot) -> Snapshot:
    """The reviewed snapshot after `CA-1` moved on, and the run that blocks the
    edit of it."""
    return _revised(_bumped(snap, "CA-1", label="pay_elsewhere"))


def test_a_blocked_edit_reads_the_record_it_found(pay_snapshot_reviewed):
    snap = _moved_on(pay_snapshot_reviewed)
    (found,) = snap.findings
    assert (found.rule, found.subjects, found.status) == (DANGLING, ("CA-1",), "open")
    assert _apart_from(found.dependencies, EDIT_READ) == QuestionDeps(
        records=(("CA-1", 1),)
    )
    assert _names(found.dependencies, EDIT_READ) == ["review_edit:CA-1.label"]
    _reads_only_the_snapshot(snap, found)


def test_editing_the_record_again_stales_the_finding_of_the_blocked_edit(
    pay_snapshot_reviewed,
):
    snap = _with_unrelated(_moved_on(pay_snapshot_reviewed))
    after = apply(snap, _editing(snap, "CA-1", label="pay_again"))
    assert _statuses(after) == {(DANGLING, ("CA-1",)): "stale", (UNRELATED, ()): "open"}


def test_editing_another_record_leaves_the_finding_of_the_blocked_edit_open(
    pay_snapshot_reviewed,
):
    snap = _moved_on(pay_snapshot_reviewed)
    after = apply(snap, _editing(snap, "E-1", name="the payer"))
    assert _statuses(after) == {(DANGLING, ("CA-1",)): "open"}


def _vanished(snap: Snapshot) -> Snapshot:
    """The reviewed snapshot after `CA-1` vanished, and the run that blocks the
    edit of it."""
    return _revised(snap.model_copy(update={"control_actions": ()}))


def test_a_record_added_to_the_table_stales_the_finding_of_a_vanished_edit(
    pay_snapshot_reviewed,
):
    snap = _with_unrelated(_vanished(pay_snapshot_reviewed))
    (found,) = (f for f in snap.findings if f.rule == DANGLING)
    assert _apart_from(found.dependencies, EDIT_READ) == QuestionDeps(
        collections=(collection("control_actions", ()),)
    )
    returned = _copy_of(pay_snapshot_reviewed, "CA-1")
    after = apply(snap, _adding(snap, returned))
    assert get(after, "CA-1").label == returned.label
    assert _statuses(after) == {(DANGLING, ("CA-1",)): "stale", (UNRELATED, ()): "open"}


def test_a_record_of_another_table_leaves_the_finding_of_a_vanished_edit_open(
    pay_snapshot_reviewed,
):
    snap = _vanished(pay_snapshot_reviewed)
    after = apply(snap, _adding(snap, _copy_of(snap, "E-4")))
    assert _statuses(after) == {(DANGLING, ("CA-1",)): "open"}


# A newer review answer stales the findings of what it no longer says. The old
# findings read the answer they came from, which no change names, so each note and
# each blocked edit reads a collection of its own.


def _answered_again(snap: Snapshot, reply_of) -> Snapshot:
    """`snap` after the review question went stale and the engine applied the
    reply `reply_of` gives to the request that asks it again."""
    held = tuple(
        h.with_status(q, "stale") if q.key.action == REVIEW else q
        for q in snap.questions
    )
    stale = snap.model_copy(update={"questions": held})
    return _answered_held(
        stale,
        REVIEW,
        reply_of,
        ViewRefs(elements={"CA-1"}),
        request_id=f"req-{len(snap.requests) + 1}",
    )


def _noting(*notes: tuple[str, str]):
    """The reply that mends nothing and leaves each note under its tip."""

    def reply(key: QuestionKey) -> dict:
        tips = [
            {"tip": tip, "ok": False, "edits": [], "note": note} for tip, note in notes
        ]
        return flat_of(key, kind="answer", tips=tips)

    return reply


def _of_rule(snap: Snapshot, rule: str) -> dict[str, str]:
    """The status of each finding of `rule`, by id."""
    return {f.id: f.status for f in snap.findings if f.rule == rule}


def test_a_newer_review_with_no_edit_stales_the_finding_of_the_blocked_edit(
    pay_snapshot_reviewed,
):
    snap = _with_unrelated(_moved_on(pay_snapshot_reviewed))
    assert _statuses(snap) == {(DANGLING, ("CA-1",)): "open", (UNRELATED, ()): "open"}
    again = _reviewed_by(snap, [], note="Still vague.", answer_id="ANS-2")
    after = _revised(again)
    assert _statuses(after) == {(DANGLING, ("CA-1",)): "stale", (UNRELATED, ()): "open"}
    assert len(after.findings) == len(snap.findings)


def test_asking_the_same_blocked_edit_again_keeps_one_open_finding(
    pay_snapshot_reviewed,
):
    snap = _moved_on(pay_snapshot_reviewed)
    (held,) = snap.findings
    edit = {"element": "CA-1", "field": "label", "value": "pay_approved_invoice"}
    again = _reviewed_by(snap, [edit], read=(("CA-1", 0),), answer_id="ANS-2")
    after = _revised(again)
    assert after.findings == snap.findings == (held,)
    assert held.status == "open"


def test_asking_the_blocked_edit_with_another_value_keeps_one_open_finding(
    pay_snapshot_reviewed,
):
    snap = _moved_on(pay_snapshot_reviewed)
    (held,) = snap.findings
    edit = {"element": "CA-1", "field": "label", "value": "settle_invoice"}
    again = _reviewed_by(snap, [edit], read=(("CA-1", 0),), answer_id="ANS-2")
    assert _of_rule(_revised(again), DANGLING) == {held.id: "open"}


def test_a_blocked_edit_that_fails_for_another_reason_replaces_the_old_finding(
    pay_snapshot_reviewed,
):
    snap = _moved_on(pay_snapshot_reviewed)
    (held,) = snap.findings
    edit = {"element": "CA-1", "field": "label", "value": "pay_approved_invoice"}
    again = _reviewed_by(snap, [edit], read=(("CA-1", 5),), answer_id="ANS-2")
    after = _revised(again)
    (fresh,) = (f for f in after.findings if f.id != held.id)
    assert _of_rule(after, DANGLING) == {held.id: "stale", fresh.id: "open"}
    assert "revision 5" in fresh.message


def test_a_newer_review_that_applies_the_edit_stales_the_finding_of_the_block(
    pay_snapshot_reviewed,
):
    snap = _moved_on(pay_snapshot_reviewed)
    (held,) = snap.findings
    edit = {"element": "CA-1", "field": "label", "value": "pay_approved_invoice"}
    again = _reviewed_by(snap, [edit], read=(("CA-1", 1),), answer_id="ANS-2")
    after = _revised(again)
    assert get(after, "CA-1").label == "pay_approved_invoice"
    assert _of_rule(after, DANGLING) == {held.id: "stale"}


def test_a_newer_review_that_asks_for_what_the_record_holds_stales_the_block(
    pay_snapshot_reviewed,
):
    snap = _moved_on(pay_snapshot_reviewed)
    (held,) = snap.findings
    edit = {"element": "CA-1", "field": "label", "value": "pay_elsewhere"}
    again = _reviewed_by(snap, [edit], read=(("CA-1", 0),), answer_id="ANS-2")
    after = _revised(again)
    assert get(after, "CA-1").rev == 1
    assert _of_rule(after, DANGLING) == {held.id: "stale"}


def test_a_newer_review_stales_only_the_blocked_edits_it_no_longer_asks_for(
    pay_snapshot_controllers,
):
    kept = {"element": "E-1", "field": "name", "value": "the payer"}
    both = [RENAME, kept, SINK]
    snap = _reviewed_by(pay_snapshot_controllers, both, read=(("CA-1", 0), ("E-1", 0)))
    snap = _bumped(_bumped(snap, "CA-1", label="pay_elsewhere"), "E-1", name="owner")
    blocked = _revised(snap)
    assert sorted(f.subjects for f in blocked.findings) == [
        ("CA-1",),
        ("E-1",),
        ("E-9",),
    ]
    again = _reviewed_by(blocked, [kept, SINK], read=(("E-1", 0),), answer_id="ANS-2")
    after = _revised(again)
    assert {f.subjects: f.status for f in after.findings} == {
        ("CA-1",): "stale",
        ("E-1",): "open",
        ("E-9",): "open",
    }


def test_the_consequence_of_a_revision_names_the_blocked_edits_it_no_longer_finds(
    pay_snapshot_reviewed,
):
    snap = _moved_on(pay_snapshot_reviewed)
    (held,) = snap.findings
    again = _reviewed_by(snap, [], note="Still vague.", answer_id="ANS-2")
    delta = consequence_of(by_name(REVISIONS), again)
    assert delta.findings == ()
    assert delta.change.collections == frozenset(_names(held.dependencies, EDIT_READ))
    assert delta.change.collections == {"review_edit:CA-1.label"}


def test_the_consequence_of_a_revision_names_nothing_while_the_edit_is_still_blocked(
    pay_snapshot_reviewed,
):
    snap = _moved_on(pay_snapshot_reviewed)
    edit = {"element": "CA-1", "field": "label", "value": "settle_invoice"}
    again = _reviewed_by(snap, [edit], read=(("CA-1", 0),), answer_id="ANS-2")
    delta = consequence_of(by_name(REVISIONS), again)
    assert delta.change.collections == frozenset()


def test_a_newer_review_with_another_note_stales_the_old_note_and_opens_the_new_one(
    pay_snapshot_controllers,
):
    first = _with_unrelated(_reviewed(pay_snapshot_controllers))
    (old,) = (f for f in first.findings if f.rule == NOTE)
    again = _answered_again(first, _noting(("every_process_controlled", "A gap.")))
    (fresh,) = (f for f in again.findings if f.rule == NOTE and f.id != old.id)
    assert _of_rule(again, NOTE) == {old.id: "stale", fresh.id: "open"}
    assert fresh.message == "every_process_controlled: A gap."
    assert _statuses(again)[(UNRELATED, ())] == "open"


def test_a_newer_review_with_no_note_stales_the_old_note(pay_snapshot_controllers):
    first = _reviewed(pay_snapshot_controllers)
    (old,) = first.findings
    ok = flat_of(
        QuestionKey(action=REVIEW, subject="control_structure"),
        kind="answer",
        tips=[{"tip": "functional_labels", "ok": True, "edits": [], "note": ""}],
    )
    again = _answered_again(first, lambda key: ok)
    assert _of_rule(again, NOTE) == {old.id: "stale"}


def test_the_same_note_again_keeps_one_open_note(pay_snapshot_controllers):
    first = _with_unrelated(_reviewed(pay_snapshot_controllers))
    again = _answered_again(first, _review_reply)
    assert again.findings == first.findings
    assert [f.status for f in again.findings if f.rule == NOTE] == ["open"]


def test_a_newer_review_stales_only_the_notes_it_no_longer_gives(
    pay_snapshot_controllers,
):
    tips = (("no_vague_labels", "One."), ("every_process_controlled", "Two."))
    first = _answered_again(_reviewed(pay_snapshot_controllers), _noting(*tips))
    held = {f.message: f.id for f in first.findings if f.status == "open"}
    assert set(held) == {"no_vague_labels: One.", "every_process_controlled: Two."}
    again = _answered_again(first, _noting(tips[1]))
    assert {f.message: f.status for f in again.findings if f.id in held.values()} == {
        "no_vague_labels: One.": "stale",
        "every_process_controlled: Two.": "open",
    }
    assert len([f for f in again.findings if f.status == "open"]) == 1


def test_the_same_words_under_another_tip_are_another_note(pay_snapshot_controllers):
    first = _answered_again(
        _reviewed(pay_snapshot_controllers),
        _noting(("no_vague_labels", "Unclear.")),
    )
    again = _answered_again(first, _noting(("functional_labels", "Unclear.")))
    assert sorted((f.message, f.status) for f in again.findings if f.rule == NOTE) == [
        ("every_process_controlled: None.", "stale"),
        ("functional_labels: Unclear.", "open"),
        ("no_vague_labels: Unclear.", "stale"),
    ]


def test_the_consequence_of_a_review_names_the_notes_it_no_longer_gives(
    pay_snapshot_controllers,
):
    first = _reviewed(pay_snapshot_controllers)
    (old,) = first.findings
    other = {
        "kind": "answer",
        "tips": [
            {"tip": "functional_labels", "ok": False, "edits": [], "note": "Other."}
        ],
    }
    subject = _subject(REVIEW, first, "control_structure")
    delta = consequence_of(by_name(REVIEW), first, other, subject)
    assert delta.change.collections == frozenset(_names(old.dependencies, NOTE_READ))
    assert len(delta.change.collections) == 1


def test_the_consequence_of_a_review_names_nothing_while_the_note_stands(
    pay_snapshot_controllers,
):
    first = _reviewed(pay_snapshot_controllers)
    same = {
        "kind": "answer",
        "tips": [
            {
                "tip": "every_process_controlled",
                "ok": False,
                "edits": [],
                "note": " None. ",
            }
        ],
    }
    subject = _subject(REVIEW, first, "control_structure")
    delta = consequence_of(by_name(REVIEW), first, same, subject)
    assert delta.change.collections == frozenset()
    (found,) = delta.findings
    assert _names(found.dependencies, NOTE_READ) == _names(
        first.findings[0].dependencies, NOTE_READ
    )


def test_a_stale_note_that_a_review_gives_again_opens_as_a_fresh_finding(
    pay_snapshot_controllers,
):
    first = _reviewed(pay_snapshot_controllers)
    (old,) = first.findings
    other = _answered_again(first, _noting(("functional_labels", "Other.")))
    back = _answered_again(other, _review_reply)
    assert _of_rule(back, NOTE)[old.id] == "stale"
    reopened = [f for f in back.findings if f.message == old.message]
    assert [f.status for f in reopened] == ["stale", "open"]


# End to end: a clash between effect claims on a flow the review read blocks its
# question, a person resolves the conflict, and the run asks the review again.


class _Reviewing:
    """An acquirer that gives the review question the reply it was built with and
    every other child the answer unknown."""

    name = "reviewing"

    def __init__(self, reply: dict) -> None:
        self.reply = reply

    async def acquire(self, request: RenderedRequest) -> Submission:
        children = {
            info.child: dict(self.reply if info.key.action == REVIEW else UNSCRIPTED)
            for info in request.child_info
        }
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer=self.name,
            model_profile=None,
            usage=Usage(),
        )


def _reviewed_in_a_run(snap: Snapshot) -> Snapshot:
    """`snap` with every action before the review settled, and the review
    answered once, with a note and no edit. The review is the only question that
    reads the flow `CF-1`, so a clash of claims on it blocks no other."""
    opened = h.open_rows(h.settled_before(snap, REVIEW), REVIEW)
    reviewed = _applied(opened, REVIEW, _note_reply, ViewRefs(elements={"CA-1"}))
    return _with_unrelated(reviewed)


def _blocked_review(snap: Snapshot) -> Snapshot:
    """`snap` after two effect claims of `CF-1` clashed."""
    clash = (effect_claim("n1", "refund"), effect_claim("n2", "charge"))
    return apply(snap, _claiming(snap, *clash))


def _status_of_review(snap: Snapshot) -> str:
    return question_of(snap, REVIEW, "control_structure").status


def _resolved(snap: Snapshot) -> Snapshot:
    """`snap` after a person keeps the first claim of its only conflict."""
    return resolve(snap, [_keeping_first(snap)], person="maria", bundle_sha256=SHA)


def _resumed(snap: Snapshot, tips: list[dict]) -> Snapshot:
    """The snapshot after the run asks the open pass one request, which the
    acquirer answers with a review that gives `tips`."""
    key = QuestionKey(action=REVIEW, subject="control_structure")
    reply = flat_of(key, kind="answer", tips=tips)
    budgets = Budgets(max_requests=len(snap.requests) + 1)
    opened = snap.model_copy(update={"pass_open": True})
    return asyncio.run(resume(opened, _Reviewing(reply), budgets)).snapshot


def test_the_review_asked_again_after_a_resolution_stales_its_old_note(
    pay_snapshot_controllers,
):
    reviewed = _reviewed_in_a_run(pay_snapshot_controllers)
    (old,) = (f for f in reviewed.findings if f.rule == NOTE)
    blocked = _blocked_review(reviewed)
    assert _status_of_review(blocked) == "blocked_conflict"
    assert _of_rule(blocked, NOTE) == {old.id: "open"}
    resolved = _resolved(blocked)
    assert _status_of_review(resolved) == "stale"
    assert _of_rule(resolved, NOTE) == {old.id: "open"}
    gap = {"tip": "functional_labels", "ok": False, "edits": [], "note": "A gap."}
    after = _resumed(resolved, [gap])
    assert len(after.requests) == len(resolved.requests) + 1
    assert _status_of_review(after) == "answered"
    (fresh,) = (f for f in after.findings if f.rule == NOTE and f.id != old.id)
    assert _of_rule(after, NOTE) == {old.id: "stale", fresh.id: "open"}
    assert fresh.message == "functional_labels: A gap."
    assert _statuses(after)[(UNRELATED, ())] == "open"


def test_the_review_asked_again_after_a_resolution_keeps_the_note_it_gives_again(
    pay_snapshot_controllers,
):
    blocked = _blocked_review(_reviewed_in_a_run(pay_snapshot_controllers))
    none = {
        "tip": "every_process_controlled",
        "ok": False,
        "edits": [],
        "note": "None.",
    }
    after = _resumed(_resolved(blocked), [none])
    assert _status_of_review(after) == "answered"
    assert [f.status for f in after.findings if f.rule == NOTE] == ["open"]


# A clash of claims about a record holds the review back only when the review may
# revise that record. The review shows the other records and reads each table of
# them as a whole, so a clash of claims about one of them, such as the freshness of
# an update, leaves the review and everything after it free to run.

SHOWN_ONLY = ("X-1", "B-1", "II-1", "IF-1", "BU-1")
REVISABLE = ("E-1", "R-1", "RAL-1", "CA-1", "CF-1")


def _clashing_on(snap: Snapshot, subject: str) -> Snapshot:
    """`snap` after two effect claims about `subject` clashed."""
    clash = (
        effect_claim("n1", "refund", subject),
        effect_claim("n2", "charge", subject),
    )
    return apply(snap, _claiming(snap, *clash))


@pytest.mark.parametrize("subject", SHOWN_ONLY)
def test_a_clash_of_claims_about_a_record_the_review_only_shows_leaves_it_answered(
    pay_snapshot_controllers, subject
):
    reviewed = _reviewed_in_a_run(pay_snapshot_controllers)
    after = _clashing_on(reviewed, subject)
    assert len(after.claim_conflicts) == 1
    assert _status_of_review(after) == "answered"


@pytest.mark.parametrize("subject", REVISABLE)
def test_a_clash_of_claims_about_a_record_the_review_may_revise_blocks_it(
    pay_snapshot_controllers, subject
):
    reviewed = _reviewed_in_a_run(pay_snapshot_controllers)
    after = _clashing_on(reviewed, subject)
    assert len(after.claim_conflicts) == 1
    assert _status_of_review(after) == "blocked_conflict"


# A change to each of the records the review only shows, as the fields it sets.
MOVED = {
    "X-1": {"name": "The payee is listed"},
}
# Records that come after the review: they are no part of what it reads.
LATER = {
    "B-1": {"category": "capabilities"},
    "II-1": {"label": "The supplier names"},
    "IF-1": {"role": "required"},
    "BU-1": {"flow": "IF-2"},
}


@pytest.mark.parametrize("subject", MOVED)
def test_a_record_the_review_only_shows_stales_it_when_it_moves(
    pay_snapshot_controllers, subject
):
    reviewed = _reviewed_in_a_run(pay_snapshot_controllers)
    after = apply(reviewed, _editing(reviewed, subject, **MOVED[subject]))
    assert _status_of_review(after) == "stale"


@pytest.mark.parametrize("subject", LATER)
def test_a_record_that_comes_after_the_review_leaves_it_answered(
    pay_snapshot_controllers, subject
):
    reviewed = _reviewed_in_a_run(pay_snapshot_controllers)
    after = apply(reviewed, _editing(reviewed, subject, **LATER[subject]))
    assert _status_of_review(after) == "answered"


@pytest.mark.parametrize("subject", MOVED)
def test_an_edit_that_sets_what_a_shown_record_holds_leaves_the_review_answered(
    pay_snapshot_controllers, subject
):
    reviewed = _reviewed_in_a_run(pay_snapshot_controllers)
    held = {name: getattr(get(reviewed, subject), name) for name in MOVED[subject]}
    after = apply(reviewed, _editing(reviewed, subject, **held))
    assert get(after, subject).rev == get(reviewed, subject).rev + 1
    assert _status_of_review(after) == "answered"
