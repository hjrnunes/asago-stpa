"""Tests for what the findings of the structure review read.

A finding that a model answer raised reads what its question read, so it goes
stale when the question does. The finding of an edit that cannot apply reads the
record the edit names. The end-to-end tests make each finding through the engine
(`compile_submission`, `run_deterministic` and `apply`), never by hand.
"""

import json
import re
from collections.abc import Iterable

import pytest
from core_helpers import case_of, child_of, delta_of, flat_of
from ledger import ledger_helpers as h
from logic.logic_helpers import claim, effect, effect_claim, freshness_claim
from method_helpers import consequence_of
from rerun_helpers import checked, due

from asago_stpa.aliasing import ViewRefs, build_alias_table
from asago_stpa.core import apply, record_conflicts, run_deterministic
from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.logic.claim_state import standings
from asago_stpa.method.common import collection, deps
from asago_stpa.method.registry import by_name
from asago_stpa.method.spec import Subject
from asago_stpa.model.base import QuestionDeps, Record
from asago_stpa.model.claims import Claim
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.snapshot import TABLES, Snapshot, get, with_added, with_replaced
from asago_stpa.resolve import ResolutionEntry, resolve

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
RENAME = {"element": "CA-1", "field": "label", "value": "pay_it"}
SINK = {"element": "E-9", "field": "name", "value": "the sink"}


# What each question reads, written out from the tables.


def _constraint_reads(snap: Snapshot, constraint: str) -> QuestionDeps:
    return deps(
        snap,
        (get(snap, constraint),),
        (
            collection("control_actions", snap.control_actions),
            collection("control_flows", snap.control_flows),
            collection("responsibilities", snap.responsibilities),
        ),
    )


def _coordination_reads(
    snap: Snapshot, subjects: tuple[str, ...], pairs: Iterable[str] = ()
) -> QuestionDeps:
    return deps(
        snap,
        tuple(get(snap, subject) for subject in subjects),
        (
            collection("allocations", snap.allocations),
            collection("beliefs", snap.beliefs),
            collection("control_actions", snap.control_actions),
            collection("control_flows", snap.control_flows),
            collection("responsibilities", snap.responsibilities),
            collection("vulnerabilities", snap.vulnerabilities),
            collection("entities", snap.entities),
            collection("claim_resolutions", snap.claim_resolutions),
        ),
        pairs,
    )


def _review_reads(snap: Snapshot) -> QuestionDeps:
    return deps(snap, tuple(r for name in STRUCTURE for r in getattr(snap, name)))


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
    snap: Snapshot, edits: list[dict], read: tuple[tuple[str, int], ...] = ()
) -> Snapshot:
    """`snap` with a review answer that asks for `edits` after it read the
    revisions `read`. No revision has applied them."""
    tip = {"tip": "no_vague_labels", "ok": False, "edits": edits, "note": ""}
    answer = Answer(
        id="ANS-1",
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
    assert found.dependencies.records == (("SC-1a", 0),)
    assert found.dependencies.sources
    assert found.dependencies == _subject(ENFORCEMENT, snap, "SC-1a").deps


def test_each_constraint_finding_reads_its_own_constraint(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    (found,) = _findings(ENFORCEMENT, snap, "SC-5b", _no_action())
    assert found.dependencies == _constraint_reads(snap, "SC-5b")
    assert found.dependencies.records == (("SC-5b", 0),)


def test_a_constraint_finding_reads_the_revision_its_question_read(
    pay_snapshot_controllers,
):
    snap = _bumped(pay_snapshot_controllers, "SC-1a", statement="Pay approved bills.")
    (found,) = _findings(ENFORCEMENT, snap, "SC-1a", _no_action())
    assert found.dependencies.records == (("SC-1a", 1),)
    assert found.dependencies == _constraint_reads(snap, "SC-1a")


def test_an_inconsistent_subject_reads_what_its_question_read(pay_snapshot_two_holders):
    snap = pay_snapshot_two_holders
    (found,) = _findings(COORDINATION, snap, "R-1", _inconsistent())
    assert found.rule == INCONSISTENT
    assert found.dependencies == _coordination_reads(snap, ("R-1",))
    assert found.dependencies.records == (("R-1", 0),)
    assert found.dependencies.sources
    assert found.dependencies == _subject(COORDINATION, snap, "R-1").deps


def test_a_review_note_reads_the_structure_the_review_read(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    (found,) = _findings(REVIEW, snap, "control_structure", _noted("Vague."))
    assert found.rule == NOTE
    assert found.dependencies == _review_reads(snap)
    assert found.dependencies.collections == ()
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


def test_every_note_of_a_review_reads_the_same(pay_snapshot_controllers):
    snap = _bumped(pay_snapshot_controllers, "CA-1", label="pay_elsewhere")
    found = _findings(REVIEW, snap, "control_structure", _noted("One.", "Two."))
    assert len(found) == 2
    assert {f.dependencies for f in found} == {_review_reads(snap)}
    assert ("CA-1", 1) in found[0].dependencies.records


# The finding of an edit that cannot apply reads the record the edit names.


def test_an_edit_of_a_record_that_moved_on_reads_the_record_it_found(
    pay_snapshot_controllers,
):
    snap = _reviewed_by(pay_snapshot_controllers, [RENAME], read=(("CA-1", 0),))
    (found,) = _revision_findings(_bumped(snap, "CA-1", label="pay_elsewhere"))
    assert found.rule == DANGLING
    assert found.dependencies == QuestionDeps(records=(("CA-1", 1),))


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
    assert found.dependencies == QuestionDeps(collections=(collection(table, ()),))


def test_an_edit_of_a_missing_element_reads_the_table_as_it_stands(
    pay_snapshot_controllers,
):
    snap = _reviewed_by(pay_snapshot_controllers, [SINK])
    (found,) = _revision_findings(snap)
    assert snap.entities
    assert found.dependencies == QuestionDeps(
        collections=(collection("entities", snap.entities),)
    )


def test_each_blocked_edit_reads_its_own_element(pay_snapshot_controllers):
    snap = _reviewed_by(pay_snapshot_controllers, [RENAME, SINK], read=(("CA-1", 0),))
    snap = _bumped(snap, "CA-1", label="pay_elsewhere")
    found = _revision_findings(snap)
    assert [(f.subjects, f.dependencies) for f in found] == [
        (("CA-1",), QuestionDeps(records=(("CA-1", 1),))),
        (("E-9",), QuestionDeps(collections=(collection("entities", snap.entities),))),
    ]


# End to end: a finding goes stale with what it read.


def _answered(snap: Snapshot, name: str, reply_of, refs: ViewRefs | None = None):
    """`snap` after the engine compiled and applied the replies `reply_of` gives
    to the one request that asks every subject of `name`."""
    return _answered_held(h.open_rows(snap, name), name, reply_of, refs)


def _answered_held(
    opened: Snapshot,
    name: str,
    reply_of,
    refs: ViewRefs | None = None,
    request_id: str = "req-1",
):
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
    after = apply(case.snap, delta_of(case, replies))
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


def _reviewed(snap: Snapshot) -> Snapshot:
    return _answered(snap, REVIEW, _review_reply, ViewRefs(elements={"CA-1"}))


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
    the claims of an element the snapshot holds. Every collection is a table."""
    reads = finding.dependencies
    for record_id, rev in reads.records:
        assert not HANDLE.match(record_id)
        assert get(snap, record_id).rev == rev
    for pair in reads.claims:
        assert get(snap, pair.partition("|")[0])
    assert all(name in dict(TABLES) for name, _ in reads.collections)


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
    after = apply(snap, _adding(snap, _copy_of(snap, "E-4")))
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
            snap, ACTING[BY_CA_1], {"CF-1|effect", "CF-3|effect"}
        ),
        BY_CA_2: _coordination_reads(snap, ACTING[BY_CA_2], {"CF-2|effect"}),
        "R-1": _coordination_reads(snap, ("R-1",)),
        "X-2": _coordination_reads(snap, ("X-2",)),
        "E-2": _coordination_reads(snap, ("E-2",)),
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
    assert found.dependencies == asked.deps != QuestionDeps()
    _reads_only_the_snapshot(snap, found)


def test_the_revisions_a_review_asked_for_stale_its_note_with_its_question(
    pay_snapshot_controllers,
):
    snap = _with_unrelated(_reviewed(pay_snapshot_controllers))
    assert _statuses(snap) == {(NOTE, ()): "open", (UNRELATED, ()): "open"}
    after = _revised(snap)
    assert get(after, "CA-1").label == "pay_it"
    assert _statuses(after) == {(NOTE, ()): "stale", (UNRELATED, ()): "open"}
    assert [q.status for q in after.questions] == ["stale"]


def test_editing_a_record_of_the_structure_stales_the_review_note(
    pay_snapshot_controllers,
):
    snap = _reviewed(pay_snapshot_controllers)
    after = apply(snap, _editing(snap, "E-4", name="the mail service"))
    assert _statuses(after) == {(NOTE, ()): "stale"}


def test_a_record_the_review_did_not_read_leaves_its_note_open(
    pay_snapshot_controllers,
):
    snap = _reviewed(pay_snapshot_controllers)
    after = apply(snap, _adding(snap, _copy_of(snap, "B-1")))
    assert _statuses(after) == {(NOTE, ()): "open"}


def _moved_on(snap: Snapshot) -> Snapshot:
    """The reviewed snapshot after `CA-1` moved on, and the run that blocks the
    edit of it."""
    return _revised(_bumped(snap, "CA-1", label="pay_elsewhere"))


def test_a_blocked_edit_reads_the_record_it_found(pay_snapshot_reviewed):
    snap = _moved_on(pay_snapshot_reviewed)
    (found,) = snap.findings
    assert (found.rule, found.subjects, found.status) == (DANGLING, ("CA-1",), "open")
    assert found.dependencies == QuestionDeps(records=(("CA-1", 1),))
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
    assert found.dependencies == QuestionDeps(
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
