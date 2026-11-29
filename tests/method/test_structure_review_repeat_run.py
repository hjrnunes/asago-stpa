"""A model that gives the same edit on every review of the structure settles the run.

`RepeatingReview` asks to set the label of the control action to one value each
time it reviews the structure. The first review renames the record. The reviews
after it ask for the value the record has, so an answer that repeats the answer
before changes nothing: the record keeps its revision, the questions that read it
are not asked again, and the run ends by itself inside the bound of the reviews.
"""

import asyncio
from typing import Any

import pytest
from answer_helpers import answered
from rerun_helpers import checked, due

from asago_stpa.ledger.generate import run_status_of
from asago_stpa.method.structure_review import (
    MAX_REVIEW_ROUNDS,
    REVIEW_ACTION,
    review_rounds,
)
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot, get
from asago_stpa.runner import resume
from asago_stpa.testing.scripted import ScriptedAcquirer
from asago_stpa.testing.structure_churn import StructureChurnAcquirer

BUDGET = Budgets(max_requests=120)
LABEL = "pay_invoice"


class RepeatingReview(StructureChurnAcquirer):
    """Answers every review with the edit that sets the label to one value."""

    def _review(self, element: str) -> dict[str, Any]:
        reply = super()._review(element)
        reply["tips"][0]["edits"][0]["value"] = f"{LABEL} same"
        return reply


def run(snap: Snapshot, model: StructureChurnAcquirer) -> Snapshot:
    return asyncio.run(resume(snap, model, BUDGET)).snapshot


@pytest.fixture
def repeated(pay_snapshot_controllers: Snapshot):
    model = RepeatingReview(ScriptedAcquirer(()), LABEL, "label")
    return model, run(pay_snapshot_controllers, model)


@pytest.fixture
def calm(pay_snapshot_controllers: Snapshot):
    return run(
        pay_snapshot_controllers, RepeatingReview(ScriptedAcquirer(()), "none", "label")
    )


@pytest.mark.usefixtures("no_roots")
def test_the_run_ends_by_itself_inside_the_bound_of_the_reviews(repeated):
    model, snap = repeated
    assert not snap.budget_exhausted
    assert run_status_of(snap) != "incomplete"
    assert 1 <= model.reviews <= MAX_REVIEW_ROUNDS
    assert {q.status for q in snap.questions if q.key.action == REVIEW_ACTION} == {
        "answered"
    }


@pytest.mark.usefixtures("no_roots")
def test_the_edit_that_repeats_the_one_before_changes_nothing(repeated, calm):
    _, snap = repeated
    base = calm
    assert get(snap, "CA-1").label == f"{LABEL} same"
    assert get(snap, "CA-1").rev == get(base, "CA-1").rev + 1


def test_the_questions_that_read_the_record_are_asked_once_more_at_most(repeated, calm):
    _, snap = repeated
    base = calm
    for action in ("identify_control_actions", "trace_control_paths"):
        asked = [a for a in snap.answers if a.question.action == action]
        plain = [a for a in base.answers if a.question.action == action]
        assert len(asked) - len(plain) <= len({a.question for a in plain})


TIP = {
    "tip": "no_vague_labels",
    "ok": False,
    "note": "",
    "edits": [{"element": "CA-1", "field": "label", "value": f"{LABEL} same"}],
}


def test_a_review_that_repeats_its_answer_changes_no_record_and_stales_no_question(
    pay_snapshot_controllers: Snapshot,
):
    """The review asks for the edit, `apply_structure_revisions` makes it, and the
    same answer again asks for what the record already is."""
    once = answered(
        pay_snapshot_controllers, REVIEW_ACTION, "control_structure", tips=[TIP]
    )
    applied = checked(once, "apply_structure_revisions")
    again = answered(applied, REVIEW_ACTION, "control_structure", tips=[TIP])
    assert get(again, "CA-1") == get(applied, "CA-1")
    assert get(again, "CA-1").rev == get(pay_snapshot_controllers, "CA-1").rev + 1
    assert {q.status for q in again.questions} == {"answered"}
    assert again.findings == applied.findings
    # The answer is new to the ledger, so the edits are due once more and apply as
    # no change: the review counts its rounds by answer.
    settled = checked(again, "apply_structure_revisions")
    assert get(settled, "CA-1") == get(applied, "CA-1")
    assert settled.findings == applied.findings
    assert due(settled, "apply_structure_revisions") == ()
    assert review_rounds(again) <= review_rounds(applied) + 1
