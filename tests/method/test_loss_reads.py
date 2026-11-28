"""Tests that a question about one risk card reads the losses by what its view shows
of them (id, statement and values) and not by the risks they come from, so that the
link one risk answer adds to a loss does not reopen the sibling cards."""

import pytest
from ledger import ledger_helpers as h
from method_helpers import consequence_of
from stale_helpers import edit_delta

from asago_stpa.core import apply
from asago_stpa.delta import CandidateDelta, QuestionUpdate
from asago_stpa.method.define_purpose import losses_read, risk_subjects
from asago_stpa.method.registry import by_name
from asago_stpa.method.spec import sha256_json
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced

RELATE = "relate_risks_to_losses"
EXPRESSED = {"kind": "answer", "status": "expressed", "losses": ["L-1"], "spans": []}
NEW_LOSS = {
    "kind": "answer",
    "status": "expressed",
    "losses": ["n1"],
    "new_losses": [{"handle": "n1", "statement": "Records reach a stranger."}],
    "spans": [],
}


def losses_of(snap: Snapshot, risk: str) -> str:
    """The digest of the losses that the question about `risk` holds."""
    (subject,) = (s for s in risk_subjects(snap) if s.key == risk)
    return dict(subject.deps.collections)["losses"]


def key_of(risk: str) -> QuestionKey:
    return QuestionKey(action=RELATE, subject=risk, scope="risks")


def statuses(snap: Snapshot) -> dict[str, str]:
    """The status of the question about each risk card."""
    return {q.key.subject: q.status for q in snap.questions if q.key.action == RELATE}


@pytest.fixture
def ledger(pay_snapshot_untraced) -> Snapshot:
    """The two risk cards, each with an answered question, and a loss `L-1` that
    comes from `R1`."""
    rows = h.rows(pay_snapshot_untraced, RELATE, "answered")
    return pay_snapshot_untraced.model_copy(update={"questions": rows})


def answering(
    snap: Snapshot, key: QuestionKey, delta: CandidateDelta
) -> CandidateDelta:
    """`delta` as the consequence of a reply to the question `key`."""
    reply = Answer(
        id="n99",
        question=key,
        request_id="req-new",
        content_digest="digest-new",
        payload_json="{}",
        premises=QuestionDeps(),
    )
    update = QuestionUpdate(key=key, status="answered", answer="n99")
    return delta.model_copy(
        update={
            "base_rev": snap.rev,
            "answers": (reply,),
            "question_updates": (update,),
        }
    )


def moved(snap: Snapshot, item_id: str, **fields) -> Snapshot:
    held = get(snap, item_id)
    return with_replaced(snap, held.model_copy(update={"rev": held.rev + 1, **fields}))


# What a subject reads.


def test_the_read_names_the_table_and_digests_the_id_the_statement_and_the_values(
    pay_snapshot_untraced,
):
    (loss,) = pay_snapshot_untraced.losses
    expected = sha256_json(
        [{"id": "L-1", "statement": loss.statement, "from_values": ["VAL-1"]}]
    )
    assert loss.from_risks == ("R1",)
    assert losses_read((loss,)) == ("losses", expected)


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"from_risks": ("R1", "R2")},
        {"from_risks": ()},
        {"derived_from": ()},
    ],
    ids=["revision", "risks added", "risks removed", "provenance"],
)
def test_what_the_view_does_not_show_of_a_loss_leaves_the_read_alone(
    fields, pay_snapshot_untraced
):
    edited = moved(pay_snapshot_untraced, "L-1", **fields)
    assert get(edited, "L-1").rev == 1
    assert risk_subjects(edited) == risk_subjects(pay_snapshot_untraced)


@pytest.mark.parametrize(
    "fields",
    [{"statement": "Money leaves without approval."}, {"from_values": ()}],
    ids=["statement", "values"],
)
def test_what_the_view_shows_of_a_loss_changes_the_read_of_every_card(
    fields, pay_snapshot_untraced
):
    edited = moved(pay_snapshot_untraced, "L-1", **fields)
    for risk in ("R1", "R2"):
        assert losses_of(edited, risk) != losses_of(pay_snapshot_untraced, risk)


def test_a_new_loss_changes_the_read_of_every_card(pay_snapshot_untraced):
    (loss,) = pay_snapshot_untraced.losses
    more = with_added(
        pay_snapshot_untraced, loss.model_copy(update={"id": "L-2", "from_risks": ()})
    )
    for risk in ("R1", "R2"):
        assert losses_of(more, risk) != losses_of(pay_snapshot_untraced, risk)


# The engine.


def test_the_ledger_starts_answered(ledger):
    assert statuses(ledger) == {"R1": "answered", "R2": "answered"}


def test_an_edit_of_the_risks_of_a_loss_leaves_every_card_answered(ledger):
    after = apply(ledger, edit_delta(ledger, "L-1", from_risks=["R1", "R2"]))
    assert get(after, "L-1").from_risks == ("R1", "R2")
    assert statuses(after) == {"R1": "answered", "R2": "answered"}


def test_an_answer_that_links_a_loss_to_its_risk_leaves_the_siblings_answered(
    ledger,
):
    key = key_of("R2")
    delta = consequence_of(
        by_name(RELATE),
        ledger,
        EXPRESSED,
        next(s for s in risk_subjects(ledger) if s.key == "R2"),
    )
    assert [(e.id, dict(e.fields)) for e in delta.edits] == [
        ("L-1", {"from_risks": '["R1","R2"]'})
    ]
    after = apply(ledger, answering(ledger, key, delta))
    assert get(after, "L-1").from_risks == ("R1", "R2")
    assert statuses(after) == {"R1": "answered", "R2": "answered"}


def test_a_change_to_the_statement_of_a_loss_stales_every_card(ledger):
    after = apply(ledger, edit_delta(ledger, "L-1", statement="Money leaves."))
    assert statuses(after) == {"R1": "stale", "R2": "stale"}


def test_a_new_loss_from_one_answer_stales_the_sibling_card(ledger):
    key = key_of("R2")
    delta = consequence_of(
        by_name(RELATE),
        ledger,
        NEW_LOSS,
        next(s for s in risk_subjects(ledger) if s.key == "R2"),
    )
    after = apply(ledger, answering(ledger, key, delta))
    assert [loss.id for loss in after.losses] == ["L-1", "L-2"]
    assert statuses(after) == {"R1": "stale", "R2": "answered"}


# The consequence.


def test_naming_a_loss_that_holds_the_risk_makes_no_edit(ledger):
    (subject,) = (s for s in risk_subjects(ledger) if s.key == "R1")
    delta = consequence_of(by_name(RELATE), ledger, EXPRESSED, subject)
    assert delta.edits == ()


def test_a_loss_gains_each_risk_once_and_after_the_ones_it_holds(ledger):
    (subject,) = (s for s in risk_subjects(ledger) if s.key == "R2")
    delta = consequence_of(by_name(RELATE), ledger, EXPRESSED, subject)
    (edit,) = delta.edits
    assert (edit.id, edit.rev) == ("L-1", 0)
    assert edit.fields == (("from_risks", '["R1","R2"]'),)
