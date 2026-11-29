"""A model that edits the structure each time it reviews it still ends the run.

`StructureChurnAcquirer` asks to rename the control action on every review it
answers. Each rename revises a record that the review and the questions before it
read. The review takes one answer that asks for edits, so the run ends by itself,
not by the request budget, and a question that reads the renamed record is asked
once more, and no more.
"""

import asyncio
from collections import Counter

import pytest

from asago_stpa.ledger.generate import run_status_of
from asago_stpa.method.structure_review import MAX_REVIEW_ROUNDS, REVIEW_ACTION
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot, get
from asago_stpa.runner import resume
from asago_stpa.testing.scripted import ScriptedAcquirer
from asago_stpa.testing.structure_churn import StructureChurnAcquirer

REVISIONS = "apply_structure_revisions"
# The questions that read the control actions, which the rename revises, and how
# many more times each is asked than in a calm run. The question of the control
# actions of a responsibility shows each action by its words, not its label, so
# the rename leaves it as it is.
READERS = {"identify_control_actions": 0, "trace_control_paths": 1}
# A run that never settles would use all of these.
BUDGET = Budgets(max_requests=120)


def run(snap: Snapshot, churn: bool) -> tuple[StructureChurnAcquirer, Snapshot]:
    model = StructureChurnAcquirer(
        ScriptedAcquirer(()), "pay_invoice" if churn else "no such label", "label"
    )
    return model, asyncio.run(resume(snap, model, BUDGET)).snapshot


def answers_to(snap: Snapshot, action: str) -> Counter[str]:
    return Counter(
        a.question.text() for a in snap.answers if a.question.action == action
    )


@pytest.fixture
def churned(pay_snapshot_controllers: Snapshot):
    return run(pay_snapshot_controllers, True)


@pytest.fixture
def calm(pay_snapshot_controllers: Snapshot):
    return run(pay_snapshot_controllers, False)


@pytest.mark.usefixtures("no_roots")
def test_a_model_that_edits_on_every_review_ends_the_run_by_itself(churned):
    model, snap = churned
    assert not snap.budget_exhausted
    assert run_status_of(snap) != "incomplete"
    assert model.reviews == MAX_REVIEW_ROUNDS
    assert answers_to(snap, REVIEW_ACTION) == Counter(
        {f"{REVIEW_ACTION}|control_structure|": 1}
    )
    assert {q.status for q in snap.questions if q.key.action == REVIEW_ACTION} == {
        "answered"
    }


@pytest.mark.usefixtures("no_roots")
def test_the_edits_apply_once(churned):
    _, snap = churned
    assert get(snap, "CA-1").label == "pay_invoice 0"
    runs = [r for r in snap.deterministic_runs if r.action == REVISIONS]
    assert [r.outcome for r in runs].count("produced") == 1
    assert {r.outcome for r in runs[1:]} <= {"no_output"}


@pytest.mark.parametrize("action", READERS)
def test_a_question_that_reads_the_renamed_record_is_asked_once_more_at_most(
    churned, calm, action
):
    _, snap = churned
    _, base = calm
    asked, plain = answers_to(snap, action), answers_to(base, action)
    assert set(asked) == set(plain)
    assert {key: asked[key] - plain[key] for key in asked} == {
        key: READERS[action] for key in asked
    }


@pytest.mark.usefixtures("no_roots")
def test_a_model_that_edits_nothing_leaves_the_questions_asked_once(calm):
    model, snap = calm
    assert model.reviews == 0
    assert not snap.budget_exhausted
    assert get(snap, "CA-1").label == "pay_invoice"
    assert max(answers_to(snap, "identify_control_actions").values()) == 1
