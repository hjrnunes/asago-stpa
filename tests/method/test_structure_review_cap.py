"""The review of the structure takes one answer that asks for edits.

The edits of that answer apply once. The review then reads no record, so the edits
leave it answered, and the questions that read the records the edits revised ask
again once (R-5). A review that asks for no edit revises nothing and reads on.
"""

import json

import pytest
from ledger import ledger_helpers as h

from asago_stpa.core import apply, run_deterministic
from asago_stpa.method.structure_review import (
    MAX_REVIEW_ROUNDS,
    REVIEW_ACTION,
    SETTLED_READ,
    review_rounds,
    review_subjects,
    revision_subjects,
)
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced

REVISIONS = "apply_structure_revisions"
RENAME = {"element": "CA-1", "field": "label", "value": "pay_it"}


def answered_with(snap: Snapshot, payload: dict, number: int = 1) -> Snapshot:
    """`snap` with a review answer that holds `payload`."""
    answer = Answer(
        id=f"ANS-{number}",
        question=QuestionKey(action=REVIEW_ACTION, subject="control_structure"),
        request_id=f"req-{number}",
        content_digest=f"digest-{number}",
        payload_json=json.dumps(payload),
        premises=QuestionDeps(),
    )
    return with_added(snap, answer)


def asking(*edits: dict) -> dict:
    tip = {
        "tip": "no_vague_labels",
        "ok": False,
        "edits": list(edits),
        "note": "Vague.",
    }
    return {"kind": "answer", "tips": [tip]}


def bumped(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    current = get(snap, item_id)
    held = current.model_copy(update={"rev": current.rev + 1, **changes})
    return with_replaced(snap, held)


def reads_of(snap: Snapshot) -> QuestionDeps:
    (subject,) = review_subjects(snap)
    return subject.deps


def test_the_review_takes_one_round():
    assert MAX_REVIEW_ROUNDS == 1


def test_an_answer_that_asks_for_an_edit_is_a_round(pay_snapshot_controllers):
    snap = answered_with(pay_snapshot_controllers, asking(RENAME))
    assert review_rounds(pay_snapshot_controllers) == 0
    assert review_rounds(snap) == 1


@pytest.mark.parametrize(
    "payload",
    [
        asking(),
        {"kind": "unknown", "note": "not scripted"},
        {"kind": "answer", "tips": []},
    ],
    ids=["a note", "unknown", "no tip"],
)
def test_an_answer_that_asks_for_no_edit_is_no_round(pay_snapshot_controllers, payload):
    assert review_rounds(answered_with(pay_snapshot_controllers, payload)) == 0


def test_the_review_reads_the_records_it_may_revise_until_it_asks_for_an_edit(
    pay_snapshot_controllers,
):
    before = reads_of(pay_snapshot_controllers)
    assert before.records
    after = reads_of(answered_with(pay_snapshot_controllers, asking()))
    assert after == before


def test_a_review_that_asked_for_an_edit_reads_no_record_and_a_fixed_digest(
    pay_snapshot_controllers,
):
    snap = answered_with(pay_snapshot_controllers, asking(RENAME))
    reads = reads_of(snap)
    plain = reads_of(pay_snapshot_controllers)
    assert reads.records == ()
    assert [name for name, _ in reads.collections] == [
        name for name, _ in plain.collections
    ]
    assert {digest for _, digest in reads.collections} == {SETTLED_READ}
    assert (reads.sources, reads.spec_digest) == (plain.sources, plain.spec_digest)


@pytest.mark.parametrize(
    ("item_id", "changes"),
    [
        ("CA-1", {"label": "pay_it"}),
        ("E-4", {"name": "the mail service"}),
        ("X-1", {"name": "the amount"}),
        ("IF-1", {"role": "proposed"}),
    ],
)
def test_a_change_to_the_structure_leaves_a_review_that_asked_for_an_edit_as_it_was(
    pay_snapshot_controllers, item_id, changes
):
    snap = answered_with(pay_snapshot_controllers, asking(RENAME))
    assert reads_of(bumped(snap, item_id, **changes)) == reads_of(snap)


def test_a_change_to_the_structure_moves_a_review_that_asked_for_no_edit(
    pay_snapshot_controllers,
):
    snap = answered_with(pay_snapshot_controllers, asking())
    assert reads_of(bumped(snap, "CA-1", label="pay_it")) != reads_of(snap)


def test_the_edits_of_an_answer_apply_once(pay_snapshot_controllers):
    snap = answered_with(pay_snapshot_controllers, asking(RENAME))
    applied = apply(snap, run_deterministic(snap, h.item(snap, REVISIONS)))
    assert get(applied, "CA-1").label == "pay_it"
    elsewhere = bumped(applied, "CA-1", label="pay_elsewhere")
    assert [s.key for s in revision_subjects(elsewhere)] == ["structure_revisions"]
    again = apply(elsewhere, run_deterministic(elsewhere, h.item(elsewhere, REVISIONS)))
    assert get(again, "CA-1").label == "pay_elsewhere"
    assert again.findings == elsewhere.findings


def test_a_newer_answer_applies_its_edits_again(pay_snapshot_controllers):
    snap = answered_with(pay_snapshot_controllers, asking(RENAME))
    applied = apply(snap, run_deterministic(snap, h.item(snap, REVISIONS)))
    other = {"element": "E-4", "field": "name", "value": "the mail service"}
    again = answered_with(applied, asking(other), number=2)
    assert [s.key for s in revision_subjects(again)] == ["structure_revisions"]
