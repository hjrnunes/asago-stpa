"""Tests for question generation, the deterministic work that is due and the
work the runner takes next."""

import re
from collections import Counter
from typing import get_args

import pytest
from ledger import ledger_helpers as h
from pydantic import ValidationError

from asago_stpa.core import (
    WorkItem,
    apply,
    askable,
    batches,
    deterministic_items,
    pending_work,
    recorded_run,
    run_deterministic,
)
from asago_stpa.delta import CandidateDelta, Edit, QuestionUpdate
from asago_stpa.ledger.generate import (
    action_complete,
    admit,
    cited_elements,
    completed_steps,
    due_deterministic,
    questions_for,
    reopen_deferred,
    requirements_met,
    sync_ledger,
)
from asago_stpa.logic.checks import check_structure
from asago_stpa.logic.ledger_state import (
    NO_QUESTION_REASON,
    Change,
    discharge_scheduled,
)
from asago_stpa.method.common import documents
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.method.spec import StepName, Subject, spec_digest
from asago_stpa.model.base import ProvenanceRef, QuestionDeps, deps_digest
from asago_stpa.model.ledger import (
    TERMINAL,
    Budgets,
    DeterministicRun,
    QuestionKey,
    QuestionStatus,
)
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.structure import BeliefUpdate

STATUSES = get_args(QuestionStatus)
ALL_STEPS = frozenset(get_args(StepName))
BUDGET_REASON = "budget: new subjects per pass"
DANGLING = "structure.dangling_reference"


@pytest.fixture(scope="module")
def settled_bundle() -> Snapshot:
    """Every record of the payments analysis, with every action settled."""
    return h.settled(h.bundle())


@pytest.fixture(scope="module")
def settled_structure() -> Snapshot:
    """The payments control structure, with every action settled."""
    return h.settled(h.structure())


NOT_RUNNABLE = r"^only a deterministic item that names an action runs$"


def due_names(snap: Snapshot) -> list[str]:
    """The deterministic actions that have a subject due, in method order."""
    return list(dict.fromkeys(spec.name for spec, _ in due_deterministic(snap)))


def keys_of(items: tuple[WorkItem, ...]) -> list[QuestionKey]:
    return [key for item in items for key in item.children]


def runs_of(snap: Snapshot, name: str) -> list[DeterministicRun]:
    return [run for run in snap.deterministic_runs if run.action == name]


def rows_of(snap: Snapshot, name: str):
    return [q for q in snap.questions if q.key.action == name]


def dangling(snap: Snapshot) -> list:
    return [f for f in check_structure(snap) if f.rule == DANGLING]


# Questions for the subjects of an action.


def test_one_question_per_subject(pay_snapshot_structure):
    spec = by_name("identify_beliefs")
    subjects = spec.enumerate(pay_snapshot_structure)
    questions = h.generate_for(pay_snapshot_structure, "identify_beliefs")
    assert len(subjects) == 20
    assert len(questions) == len(subjects)
    for subject, question in zip(subjects, questions, strict=True):
        assert question.key == QuestionKey(
            action="identify_beliefs", subject=subject.key, scope=subject.scope
        )
        assert question.deps == subject.deps
        assert question.subjects == subject.subjects
        assert question.template_hash == spec_digest(spec)
        assert (question.attempts, question.answer, question.reason) == (0, None, None)


def test_actuator_and_sensor_beliefs_are_scheduled(pay_snapshot_structure):
    questions = h.generate_for(pay_snapshot_structure, "identify_beliefs")
    scheduled = {
        (q.key.scope, q.scheduled_into) for q in questions if q.status == "scheduled"
    }
    assert ("category=actuators", "explain_control_path") in scheduled
    assert ("category=sensors", "check_information_causes") in scheduled
    assert scheduled == {
        ("category=actuators", "explain_control_path"),
        ("category=sensors", "check_information_causes"),
    }
    assert Counter(q.status for q in questions) == {"open": 16, "scheduled": 4}
    assert all(q.scheduled_into is None for q in questions if q.status == "open")


def test_each_holder_has_ten_belief_questions(pay_snapshot_structure):
    questions = h.generate_for(pay_snapshot_structure, "identify_beliefs")
    holders = Counter(q.key.subject for q in questions)
    assert holders == {"R-1": 10, "R-2": 10}
    for holder in holders:
        scopes = [q.key.scope for q in questions if q.key.subject == holder]
        assert len(set(scopes)) == 10


@pytest.mark.parametrize("status", STATUSES)
def test_a_held_question_with_equal_dependencies_is_returned_as_it_is(
    status, pay_snapshot_structure
):
    first, *_ = h.rows(pay_snapshot_structure, "identify_beliefs", "open")
    held = h.with_status(first, status, reason="why", answer="ANS-7", attempts=2)
    snap = h.with_rows(pay_snapshot_structure, held)
    questions = questions_for(snap, by_name("identify_beliefs"))
    assert questions[0] == held
    assert len(questions) == 20
    assert {q.status for q in questions[1:]} == {"open", "scheduled"}


@pytest.mark.parametrize("status", STATUSES)
def test_changed_dependencies_make_a_terminal_question_stale(
    status, pay_snapshot_structure
):
    first, *_ = h.rows(pay_snapshot_structure, "identify_beliefs", "open")
    read = first.deps.model_copy(update={"claims": frozenset({"R-1|beliefs"})})
    assert deps_digest(read) != deps_digest(first.deps)
    held = h.with_status(first, status, deps=read, answer="ANS-7")
    snap = h.with_rows(pay_snapshot_structure, held)
    (found, *_) = questions_for(snap, by_name("identify_beliefs"))
    expected = "stale" if status in TERMINAL else status
    assert found == held.model_copy(update={"status": expected})


def _read_elsewhere(snap):
    """The first question of the beliefs action and a held copy of it that read
    something else, so that `questions_for` finds its dependencies changed."""
    first, *_ = h.rows(snap, "identify_beliefs", "open")
    read = first.deps.model_copy(update={"claims": frozenset({"R-1|beliefs"})})
    assert deps_digest(read) != deps_digest(first.deps)
    return first, read


@pytest.mark.parametrize("attempts", [0, 1, 2, 3])
@pytest.mark.parametrize("status", TERMINAL)
def test_a_question_that_went_stale_has_its_corrections_again(
    status, attempts, pay_snapshot_structure
):
    first, read = _read_elsewhere(pay_snapshot_structure)
    held = h.with_status(
        first,
        status,
        deps=read,
        answer="ANS-7",
        reason="why",
        correction="fix",
        attempts=attempts,
    )
    snap = h.with_rows(pay_snapshot_structure, held)
    (found, *_) = questions_for(snap, by_name("identify_beliefs"))
    assert found == held.model_copy(update={"status": "stale", "attempts": 0})


@pytest.mark.parametrize("status", [s for s in STATUSES if s not in TERMINAL])
def test_a_question_without_an_outcome_keeps_its_attempts_when_its_subject_changed(
    status, pay_snapshot_structure
):
    first, read = _read_elsewhere(pay_snapshot_structure)
    held = h.with_status(first, status, deps=read, attempts=2)
    snap = h.with_rows(pay_snapshot_structure, held)
    (found, *_) = questions_for(snap, by_name("identify_beliefs"))
    assert found == held


def test_a_question_whose_subject_did_not_change_keeps_its_attempts(
    pay_snapshot_structure,
):
    first, _ = _read_elsewhere(pay_snapshot_structure)
    held = h.with_status(first, "unknown", attempts=2)
    snap = h.with_rows(pay_snapshot_structure, held)
    (found, *_) = questions_for(snap, by_name("identify_beliefs"))
    assert found == held


def test_a_stale_question_stays_as_it_is_when_its_subject_changed_again(
    pay_snapshot_structure,
):
    first, read = _read_elsewhere(pay_snapshot_structure)
    held = h.with_status(first, "answered", deps=read, attempts=2)
    once = h.with_rows(pay_snapshot_structure, held)
    (stale, *_) = questions_for(once, by_name("identify_beliefs"))
    again = h.with_rows(pay_snapshot_structure, stale)
    assert questions_for(again, by_name("identify_beliefs"))[0] == stale


def test_a_held_question_matches_by_key_only(pay_snapshot_structure):
    spec = by_name("identify_beliefs")
    elsewhere = h.question("identify_beliefs", "R-1", "answered", "category=other")
    snap = h.with_rows(pay_snapshot_structure, elsewhere)
    questions = questions_for(snap, spec)
    assert elsewhere.key not in {q.key for q in questions}
    assert Counter(q.status for q in questions) == {"open": 16, "scheduled": 4}


def test_a_question_cites_no_source_document():
    snap = h.start()
    spec = by_name("define_scope")
    (subject,) = spec.enumerate(snap)
    sources = {document.id for document in documents(snap)}
    assert sources <= set(subject.subjects)
    (question,) = questions_for(snap, spec)
    assert not sources & set(question.subjects)
    assert question.subjects == tuple(i for i in subject.subjects if i not in sources)
    with_question = snap.model_copy(update={"questions": (question,)})
    assert dangling(with_question) == []
    raw = question.model_copy(update={"subjects": subject.subjects})
    assert dangling(snap.model_copy(update={"questions": (raw,)}))


def test_a_question_keeps_an_id_the_snapshot_does_not_hold():
    snap = h.start()
    subject = Subject(
        key="K",
        subjects=("doc-use-case", "V-99", "R1"),
        deps=QuestionDeps(),
    )
    spec = by_name("define_scope").model_copy(
        update={"enumerate": lambda _: (subject,)}
    )
    (question,) = questions_for(snap, spec)
    assert question.subjects == ("V-99", "R1")
    found = dangling(snap.model_copy(update={"questions": (question,)}))
    assert len(found) == 1 and "V-99" in found[0].message


def test_cited_elements_drops_only_the_source_documents():
    snap = h.start()
    ids = ("doc-use-case", "V-1", "doc-procedures", "R1", "V-1")
    assert cited_elements(snap, ids) == ("V-1", "R1", "V-1")
    assert cited_elements(snap, ()) == ()
    assert cited_elements(snap, ("doc-use-case", "doc-procedures")) == ()


# Syncing the ledger.


def test_generation_is_idempotent(pay_snap_after_scope):
    once = sync_ledger(pay_snap_after_scope, Budgets())
    twice = sync_ledger(once, Budgets())
    assert len(once.questions) > len(pay_snap_after_scope.questions)
    assert twice.questions == once.questions


def test_generation_is_idempotent_on_a_settled_ledger(settled_structure):
    once = sync_ledger(settled_structure, Budgets())
    assert once.questions == settled_structure.questions
    assert sync_ledger(once, Budgets()).questions == once.questions


def test_sync_adds_the_questions_of_the_actions_whose_requirements_are_met(
    pay_snap_after_scope,
):
    snap = pay_snap_after_scope
    once = sync_ledger(snap, Budgets())
    assert len(snap.spans) > 1
    assert once.questions[: len(snap.questions)] == snap.questions
    assert Counter(q.key.action for q in once.questions) == {
        "define_scope": 1,
        "identify_stakeholders": 1,
        "classify_source_spans": len(snap.spans),
    }
    added = once.questions[len(snap.questions) :]
    assert {q.status for q in added} == {"open"}


def test_each_sync_moves_the_pass_index_up_by_one(pay_snap_after_scope):
    start = pay_snap_after_scope.model_copy(update={"pass_index": 3})
    once = sync_ledger(start, Budgets())
    assert (start.pass_index, once.pass_index) == (3, 4)
    assert sync_ledger(once, Budgets()).pass_index == 5


def test_sync_marks_a_question_stale_when_what_it_read_changed(pay_snap_after_scope):
    once = sync_ledger(pay_snap_after_scope, Budgets())
    (held,) = rows_of(once, "identify_stakeholders")
    read = held.deps.model_copy(update={"claims": frozenset({"SCO-1|scope"})})
    answered = held.model_copy(update={"status": "answered", "deps": read})
    snap = once.model_copy(
        update={
            "questions": tuple(answered if q is held else q for q in once.questions)
        }
    )
    after = sync_ledger(snap, Budgets())
    assert rows_of(after, "identify_stakeholders") == [
        answered.model_copy(update={"status": "stale"})
    ]
    # Answering the question makes the actions after it ready; the questions the
    # ledger held already keep their place and their state.
    held_after = after.questions[: len(snap.questions)]
    assert [q.key for q in held_after] == [q.key for q in snap.questions]
    unchanged = [
        (a, b)
        for a, b in zip(held_after, snap.questions, strict=True)
        if b is not answered
    ]
    assert unchanged and all(a == b for a, b in unchanged)
    assert len(after.questions) > len(snap.questions)


def test_new_subjects_per_pass_are_capped(snap_with_300_new_subjects):
    snap = snap_with_300_new_subjects
    assert len(by_name("classify_source_spans").enumerate(snap)) == 300
    assert not rows_of(snap, "classify_source_spans")
    assert not [q for q in snap.questions if q.status == "deferred"]
    after = sync_ledger(snap, Budgets(max_new_subjects_per_pass=200))
    deferred = [q for q in after.questions if q.status == "deferred"]
    assert len(deferred) == 100
    assert {q.reason for q in deferred} == {BUDGET_REASON}
    reads = rows_of(after, "classify_source_spans")
    assert [q.status for q in reads] == ["open"] * 200 + ["deferred"] * 100
    assert len(after.questions) == len(snap.questions) + 300


def test_deferred_questions_open_in_later_passes(snap_with_300_new_subjects):
    budgets = Budgets(max_new_subjects_per_pass=200)
    first = sync_ledger(snap_with_300_new_subjects, budgets)
    second = sync_ledger(first, budgets)
    reads = rows_of(second, "classify_source_spans")
    assert [q.status for q in reads] == ["open"] * 300
    assert {q.reason for q in reads} == {None}
    assert sync_ledger(second, budgets).questions == second.questions


def test_the_cap_restarts_with_each_pass():
    snap = h.with_spans(20)
    budgets = Budgets(max_new_subjects_per_pass=7)
    counts = []
    for _ in range(3):
        snap = sync_ledger(snap, budgets)
        statuses = Counter(q.status for q in rows_of(snap, "classify_source_spans"))
        counts.append((statuses["open"], statuses["deferred"]))
    assert counts == [(7, 13), (14, 6), (20, 0)]


def test_reopened_questions_use_the_room_of_the_pass():
    snap = h.with_spans(20)
    reads = h.rows(snap, "classify_source_spans", "open")
    deferred = tuple(
        h.with_status(q, "deferred", reason=BUDGET_REASON) for q in reads[:5]
    )
    held = h.with_rows(snap, *deferred)
    after = sync_ledger(held, Budgets(max_new_subjects_per_pass=8))
    found = rows_of(after, "classify_source_spans")
    assert [q.key for q in found] == [q.key for q in reads]
    assert [q.status for q in found] == ["open"] * 8 + ["deferred"] * 12


def test_a_pass_whose_room_the_reopened_questions_fill_defers_every_new_one():
    snap = h.with_spans(20)
    reads = h.rows(snap, "classify_source_spans", "open")
    deferred = tuple(
        h.with_status(q, "deferred", reason=BUDGET_REASON) for q in reads[:5]
    )
    after = sync_ledger(
        h.with_rows(snap, *deferred), Budgets(max_new_subjects_per_pass=5)
    )
    found = rows_of(after, "classify_source_spans")
    assert [q.status for q in found] == ["open"] * 5 + ["deferred"] * 15


def test_admit_opens_the_first_cap_open_questions_and_defers_the_rest():
    new = tuple(h.question("classify_source_spans", f"SP-{n}") for n in range(1, 6))
    admitted = admit(new, 3)
    assert [q.key for q in admitted] == [q.key for q in new]
    assert [q.status for q in admitted] == ["open"] * 3 + ["deferred"] * 2
    assert [q.reason for q in admitted] == [None] * 3 + [BUDGET_REASON] * 2


def test_admit_never_defers_or_counts_a_scheduled_question():
    spans = [h.question("classify_source_spans", f"SP-{n}") for n in range(1, 6)]
    scheduled = [h.question("identify_beliefs", f"R-{n}", "scheduled") for n in (1, 2)]
    new = (spans[0], scheduled[0], spans[1], spans[2], scheduled[1], spans[3])
    admitted = admit(new, 2)
    assert [q.status for q in admitted] == [
        "open",
        "scheduled",
        "open",
        "deferred",
        "scheduled",
        "deferred",
    ]


@pytest.mark.parametrize("cap, deferred", [(0, 4), (4, 0), (9, 0)])
def test_admit_at_the_edges_of_the_cap(cap, deferred):
    new = tuple(h.question("classify_source_spans", f"SP-{n}") for n in range(1, 5))
    admitted = admit(new, cap)
    assert sum(q.status == "deferred" for q in admitted) == deferred
    assert admit((), cap) == ()


def test_reopen_deferred_opens_the_first_room_questions():
    answered = h.question("define_scope", "doc-use-case", "answered")
    deferred = tuple(
        h.with_status(
            h.question("classify_source_spans", f"SP-{n}"),
            "deferred",
            reason=BUDGET_REASON,
        )
        for n in range(1, 6)
    )
    snap = h.with_rows(h.start(), answered, *deferred)
    after = reopen_deferred(snap, 2)
    assert [q.status for q in after.questions] == ["answered"] + ["open"] * 2 + [
        "deferred"
    ] * 3
    assert [q.reason for q in after.questions] == [None] * 3 + [BUDGET_REASON] * 3
    assert [q.key for q in after.questions] == [q.key for q in snap.questions]
    assert reopen_deferred(snap, 0) == snap
    assert {q.status for q in reopen_deferred(snap, 5).questions} == {
        "answered",
        "open",
    }


# Which actions are complete, and which deterministic work is due.


def test_due_deterministic_lists_the_unrun_subjects_in_method_order(settled_bundle):
    assert due_deterministic(settled_bundle) == ()
    snap = h.without_runs(settled_bundle, "check_structure", "check_variable_hierarchy")
    due = due_deterministic(snap)
    assert [(spec.name, subject.key) for spec, subject in due] == [
        ("check_variable_hierarchy", "variable_hierarchy"),
        ("check_structure", "control_structure"),
    ]
    assert all(isinstance(subject, Subject) for _, subject in due)


@pytest.mark.parametrize(
    "field, value",
    [
        ("action", "another_action"),
        ("subject", "another_subject"),
        ("scope", "another_scope"),
        ("input_digest", "0" * 64),
    ],
)
def test_a_run_that_differs_in_one_field_leaves_the_subject_due(
    settled_bundle, field, value
):
    assert due_deterministic(settled_bundle) == ()
    (run,) = runs_of(settled_bundle, "check_variable_hierarchy")
    runs = tuple(
        r.model_copy(update={field: value}) if r is run else r
        for r in settled_bundle.deterministic_runs
    )
    snap = settled_bundle.model_copy(update={"deterministic_runs": runs})
    assert [(s.name, sub.key) for s, sub in due_deterministic(snap)] == [
        ("check_variable_hierarchy", "variable_hierarchy")
    ]


def test_deterministic_work_waits_for_its_requirements(pay_snap_all_traced):
    snap = pay_snap_all_traced
    assert due_names(snap) == ["check_risk_loss_tracing"]
    kept = tuple(q for q in snap.questions if q.key.action != "relate_risks_to_losses")
    gated = snap.model_copy(update={"questions": kept})
    assert len(kept) < len(snap.questions)
    assert due_names(gated) == []


@pytest.mark.parametrize("status", STATUSES)
def test_a_judgement_action_is_complete_only_when_its_questions_are_terminal(
    status, settled_structure
):
    spec = by_name("derive_losses_from_values")
    assert action_complete(settled_structure, spec)
    (held,) = rows_of(settled_structure, spec.name)
    other = h.with_status(held, status)
    questions = tuple(other if q is held else q for q in settled_structure.questions)
    snap = settled_structure.model_copy(update={"questions": questions})
    assert action_complete(snap, spec) == (status in TERMINAL)


def test_a_scheduled_question_completes_its_action_once_discharged(settled_structure):
    spec = by_name("identify_beliefs")
    scheduled = [q for q in settled_structure.questions if q.status == "scheduled"]
    assert len(scheduled) == 4
    assert not action_complete(settled_structure, spec)
    discharged = {
        q.key: q.model_copy(update={"discharged_by": "x|y|z"}) for q in scheduled
    }
    questions = tuple(discharged.get(q.key, q) for q in settled_structure.questions)
    snap = settled_structure.model_copy(update={"questions": questions})
    assert action_complete(snap, spec)
    one = tuple(
        discharged[q.key] if q.key == scheduled[0].key else q
        for q in settled_structure.questions
    )
    assert not action_complete(
        settled_structure.model_copy(update={"questions": one}), spec
    )


def test_an_action_with_a_subject_and_no_question_is_not_complete(settled_structure):
    spec = by_name("identify_stakeholders")
    kept = tuple(q for q in settled_structure.questions if q.key.action != spec.name)
    snap = settled_structure.model_copy(update={"questions": kept})
    assert len(spec.enumerate(snap)) == 1
    assert not action_complete(snap, spec)


def test_an_action_with_no_subject_is_complete_once_its_requirements_are(
    settled_structure,
):
    spec = by_name("judge_providing")
    assert spec.enumerate(settled_structure) == ()
    assert action_complete(settled_structure, spec)
    runs = tuple(
        r
        for r in settled_structure.deterministic_runs
        if r.action != "build_context_table"
    )
    snap = settled_structure.model_copy(update={"deterministic_runs": runs})
    assert not action_complete(snap, spec)


def test_a_deterministic_action_is_complete_when_no_subject_is_due(pay_snap_all_traced):
    spec = by_name("check_risk_loss_tracing")
    assert not action_complete(pay_snap_all_traced, spec)
    snap = pay_snap_all_traced
    after = apply(snap, run_deterministic(snap, h.item(snap, spec.name)))
    assert action_complete(after, spec)


def test_requirements_met_follows_the_actions_the_spec_requires(pay_snap_after_scope):
    scope = h.after_scope()
    first = by_name("segment_sources")
    assert first.requires == ()
    assert requirements_met(scope, first)
    second = by_name("identify_stakeholders")
    assert second.requires == ("define_scope",)
    assert not requirements_met(scope, second)
    assert requirements_met(pay_snap_after_scope, second)


def test_a_scheduled_question_lets_the_next_actions_start(settled_structure):
    belief_updates = by_name("identify_belief_updates")
    assert belief_updates.requires == ("identify_beliefs",)
    assert not action_complete(settled_structure, by_name("identify_beliefs"))
    assert requirements_met(settled_structure, belief_updates)
    (open_row,) = [
        q
        for q in settled_structure.questions
        if q.key.action == "identify_beliefs"
        and q.key.scope == "category=capabilities"
        and q.key.subject == "R-1"
    ]
    reopened = h.with_status(open_row, "open")
    questions = tuple(
        reopened if q is open_row else q for q in settled_structure.questions
    )
    snap = settled_structure.model_copy(update={"questions": questions})
    assert not requirements_met(snap, belief_updates)


def test_a_scheduled_question_is_discharged_when_its_destination_step_completes(
    settled_structure,
):
    steps = completed_steps(settled_structure)
    assert steps == ALL_STEPS - {"model_control_structure"}
    scheduled = [q for q in settled_structure.questions if q.status == "scheduled"]
    assert len(scheduled) == 4
    discharged = discharge_scheduled(settled_structure, steps)
    after = [q for q in discharged.questions if q.status == "scheduled"]
    assert [q.discharged_by for q in after] == [NO_QUESTION_REASON] * 4
    assert completed_steps(discharged) == ALL_STEPS
    assert action_complete(discharged, by_name("identify_beliefs"))


def test_a_scheduled_question_waits_while_its_destination_step_is_open(
    settled_structure,
):
    runs = tuple(
        r
        for r in settled_structure.deterministic_runs
        if r.action != "check_scenario_grounding"
    )
    snap = settled_structure.model_copy(update={"deterministic_runs": runs})
    assert due_names(snap) == ["check_scenario_grounding"]
    steps = completed_steps(snap)
    assert "identify_loss_scenarios" not in steps
    assert "define_purpose" in steps
    held = discharge_scheduled(snap, steps)
    waiting = [q for q in held.questions if q.status == "scheduled"]
    assert len(waiting) == 4
    assert {q.discharged_by for q in waiting} == {None}
    assert not action_complete(held, by_name("identify_beliefs"))


def test_a_snapshot_with_nothing_settled_completes_only_the_step_with_nothing_to_do():
    snap = h.start()
    assert by_name("check_claim_conflicts").enumerate(snap) == ()
    assert [s.name for s in ACTION_SPECS if s.step == "all"] == [
        "check_claim_conflicts"
    ]
    assert completed_steps(snap) == frozenset({"all"})


def test_the_requirements_of_each_action_come_earlier_in_the_method():
    names = [spec.name for spec in ACTION_SPECS]
    for position, spec in enumerate(ACTION_SPECS):
        assert all(names.index(name) < position for name in spec.requires)


# The work that is next.


def test_requirements_gate_judgements(pay_snap_before_table):
    before = pay_snap_before_table
    table = apply(
        before, run_deterministic(before, h.item(before, "build_context_table"))
    )
    waiting = h.with_rows(before, *h.rows(table, "judge_providing", "open"))
    assert [i.action for i in deterministic_items(waiting)] == ["build_context_table"]
    items = pending_work(waiting, Budgets())
    assert "build_context_table" in {i.action for i in items}
    assert "judge_providing" not in {k.action for k in keys_of(items)}
    assert askable(waiting) == ()
    built = apply(
        waiting, run_deterministic(waiting, h.item(waiting, "build_context_table"))
    )
    built = h.settled(built, ["check_structure"])
    assert due_names(built) == []
    assert [q.key.action for q in askable(built)] == ["judge_providing"]
    (item,) = pending_work(built, Budgets())
    assert item.kind == "judgement"
    assert [k.action for k in item.children] == ["judge_providing"]


def test_batches_respect_cap(snap_with_60_open_questions):
    snap = snap_with_60_open_questions
    assert due_deterministic(snap) == ()
    items = pending_work(snap, Budgets(batch_child_cap=25))
    judgement = [i for i in items if i.kind == "judgement"]
    assert [len(i.children) for i in judgement[:3]] == [25, 25, 10]
    assert len(items) == 3
    assert all(len(i.children) <= 25 for i in items)
    keys = [q.key for q in snap.questions if q.status == "open"]
    assert len(keys) == 60 and keys_of(items) == keys


def test_a_smaller_cap_makes_more_batches(snap_with_60_open_questions):
    items = pending_work(snap_with_60_open_questions, Budgets(batch_child_cap=7))
    assert [len(i.children) for i in items] == [7] * 8 + [4]


def test_blocked_and_scheduled_are_never_returned(
    snap_with_blocked_and_scheduled, blocked_or_scheduled_keys
):
    snap = snap_with_blocked_and_scheduled
    withheld = blocked_or_scheduled_keys(snap)
    statuses = {q.status for q in snap.questions if q.key in withheld}
    assert statuses == {"blocked_conflict", "scheduled", "deferred"}
    assert due_deterministic(snap) == ()
    returned = keys_of(pending_work(snap, Budgets()))
    waiting = {q.key for q in snap.questions if q.status in ("open", "stale")}
    assert len(waiting) == 6
    assert set(returned) == waiting
    assert not set(returned) & withheld


def test_askable_returns_open_and_stale_questions_of_ready_actions(
    snap_with_blocked_and_scheduled,
):
    snap = snap_with_blocked_and_scheduled
    found = askable(snap)
    assert Counter(q.status for q in found) == {"open": 4, "stale": 2}
    assert {q.key.action for q in found} == {"classify_source_spans"}


def test_askable_follows_the_order_of_the_method():
    updates = (
        BeliefUpdate(id="BU-1", flow="IF-1", belief="B-1"),
        BeliefUpdate(id="BU-2", flow="IF-2", belief="B-1"),
    )
    settled = h.settled(with_added(h.bundle(), *updates))
    moved = {
        "explain_uncited_vulnerabilities",
        "assess_belief_updates",
        "assess_context_knowledge",
    }
    kept = tuple(q for q in settled.questions if q.key.action not in moved)
    first, second = h.rows(settled, "assess_belief_updates", "open")
    extra = (
        *h.rows(settled, "explain_uncited_vulnerabilities", "open"),
        first,
        *h.rows(settled, "assess_context_knowledge", "open"),
        h.with_status(second, "stale"),
    )
    snap = settled.model_copy(update={"questions": (*kept, *extra)})
    assert [q.key.action for q in askable(snap)] == [
        "assess_belief_updates",
        "assess_belief_updates",
        "assess_context_knowledge",
        "explain_uncited_vulnerabilities",
        "explain_uncited_vulnerabilities",
    ]
    assert [q.key.subject for q in askable(snap)][:2] == ["BU-1", "BU-2"]


def test_askable_leaves_out_a_deterministic_action(settled_bundle):
    stray = h.question("check_structure", "control_structure")
    assert askable(h.with_rows(settled_bundle, stray)) == ()


def test_deterministic_work_comes_before_judgement(snap_with_blocked_and_scheduled):
    judgement_only = snap_with_blocked_and_scheduled
    assert askable(judgement_only)
    assert due_deterministic(judgement_only) == ()
    assert {i.kind for i in pending_work(judgement_only, Budgets())} == {"judgement"}
    both = h.without_runs(judgement_only, "check_variable_hierarchy")
    assert askable(both)
    assert due_names(both) == ["check_variable_hierarchy"]
    items = pending_work(both, Budgets())
    assert [(i.kind, i.action) for i in items] == [
        ("deterministic", "check_variable_hierarchy")
    ]


def test_deterministic_items_hold_one_item_per_action(settled_bundle):
    snap = h.without_runs(settled_bundle, "check_structure", "check_variable_hierarchy")
    items = deterministic_items(snap)
    assert items == (
        WorkItem(
            kind="deterministic",
            action="check_variable_hierarchy",
            family=None,
            children=(
                QuestionKey(
                    action="check_variable_hierarchy", subject="variable_hierarchy"
                ),
            ),
        ),
        WorkItem(
            kind="deterministic",
            action="check_structure",
            family=None,
            children=(
                QuestionKey(action="check_structure", subject="control_structure"),
            ),
        ),
    )


def test_a_deterministic_item_names_every_due_subject():
    snap = h.start()
    (item,) = deterministic_items(snap)
    assert item.action == "segment_sources"
    assert item.children == (
        QuestionKey(action="segment_sources", subject="doc-use-case"),
        QuestionKey(action="segment_sources", subject="doc-procedures"),
    )
    assert pending_work(snap, Budgets()) == (item,)


def test_nothing_is_pending_when_everything_is_settled(settled_bundle):
    assert due_deterministic(settled_bundle) == ()
    assert askable(settled_bundle) == ()
    assert pending_work(settled_bundle, Budgets()) == ()


def test_batches_group_the_questions_of_one_family(settled_bundle):
    questions = (
        h.question("review_vulnerability_wording", "V-1", scope="names_component"),
        h.question("define_scope", "doc-use-case"),
        h.question("derive_system_constraints", "V-1", scope="prevent"),
        h.question("review_vulnerability_wording", "V-5", scope="names_component"),
    )
    items = batches(settled_bundle, questions, 25)
    assert [(i.kind, i.action, i.family) for i in items] == [
        ("judgement", None, "identify_vulnerabilities"),
        ("judgement", None, "define_purpose"),
    ]
    assert [i.children for i in items] == [
        (questions[0].key, questions[2].key, questions[3].key),
        (questions[1].key,),
    ]


def test_a_cap_of_one_puts_each_question_in_a_batch_of_its_own(settled_bundle):
    questions = tuple(h.question("classify_source_spans", f"SP-{n}") for n in range(3))
    items = batches(settled_bundle, questions, 1)
    assert [len(i.children) for i in items] == [1, 1, 1]
    assert keys_of(items) == [q.key for q in questions]


def test_batches_split_a_family_at_the_cap_and_keep_the_order(settled_bundle):
    questions = tuple(h.question("classify_source_spans", f"SP-{n}") for n in range(7))
    items = batches(settled_bundle, questions, 3)
    assert [len(i.children) for i in items] == [3, 3, 1]
    assert keys_of(items) == [q.key for q in questions]
    assert {i.family for i in items} == {"read_sources"}
    assert batches(settled_bundle, (), 3) == ()


def test_a_batch_cap_below_one_is_refused(settled_bundle):
    with pytest.raises(ValueError, match="cap"):
        batches(settled_bundle, (h.question("define_scope", "doc-use-case"),), 0)


def test_a_work_item_has_a_kind_and_is_frozen():
    item = WorkItem(kind="judgement", action=None, family="define_purpose", children=())
    with pytest.raises(ValidationError):
        item.kind = "deterministic"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        WorkItem(kind="other", action=None, family=None, children=())  # type: ignore[arg-type]


# Running deterministic work.


def test_no_output_check_runs_once_and_again_after_a_change(
    pay_snap_all_traced, new_risk_disposition_delta
):
    snap = pay_snap_all_traced
    name = "check_risk_loss_tracing"
    due = [s for spec, s in due_deterministic(snap) if spec.name == name]
    assert due
    item = WorkItem(
        kind="deterministic",
        action=name,
        family=None,
        children=tuple(QuestionKey(action=name, subject=s.key) for s in due),
    )
    once = apply(snap, run_deterministic(snap, item))
    assert [r.outcome for r in runs_of(once, name)] == ["no_output"]
    assert [s for spec, s in due_deterministic(once) if spec.name == name] == []
    changed = apply(once, new_risk_disposition_delta(once))
    assert [s for spec, s in due_deterministic(changed) if spec.name == name]
    again = apply(changed, run_deterministic(changed, item))
    assert [r.outcome for r in runs_of(again, name)] == ["no_output", "no_output"]
    assert due_names(again) == []


def test_a_run_records_the_subject_and_what_it_read(pay_snap_all_traced):
    snap = pay_snap_all_traced
    spec = by_name("check_risk_loss_tracing")
    (subject,) = spec.enumerate(snap)
    after = apply(snap, run_deterministic(snap, h.item(snap, spec.name)))
    (run,) = runs_of(after, spec.name)
    assert run.id == f"DR-{len(snap.deterministic_runs) + 1}"
    assert (run.subject, run.scope, run.deps) == (
        subject.key,
        subject.scope,
        subject.deps,
    )
    assert run.input_digest == deps_digest(subject.deps)
    assert (run.outputs, run.findings) == ((), ())


def test_a_run_that_finds_something_is_produced():
    snap = h.bundle()
    after = apply(snap, run_deterministic(snap, h.item(snap, "check_structure")))
    (run,) = after.deterministic_runs
    made = {f.id for f in after.findings} - {f.id for f in snap.findings}
    assert run.outcome == "produced"
    assert run.outputs == ()
    assert len(run.findings) == 2 and set(run.findings) == made
    for finding in (get(after, i) for i in run.findings):
        assert finding.derived_from == (
            ProvenanceRef(kind="deterministic", ref=run.id, rev=0),
        )


def test_the_subjects_of_one_item_run_one_after_the_other():
    snap = h.two_ucas()
    item = h.item(snap, "render_ucas_and_constraints")
    assert [k.subject for k in item.children] == ["UCA-1", "UCA-2"]
    assert not snap.controller_constraints
    after = apply(snap, run_deterministic(snap, item))
    constraints = after.controller_constraints
    assert [c.uca for c in constraints] == ["UCA-1", "UCA-2"]
    assert len({c.id for c in constraints}) == 2
    runs = runs_of(after, "render_ucas_and_constraints")
    assert [(r.id, r.subject, r.outcome) for r in runs] == [
        ("DR-1", "UCA-1", "produced"),
        ("DR-2", "UCA-2", "produced"),
    ]
    for run, constraint in zip(runs, constraints, strict=True):
        assert set(run.outputs) == {constraint.id, run.subject}
        assert constraint.derived_from == (
            ProvenanceRef(kind="deterministic", ref=run.id, rev=0),
        )
        assert get(after, run.subject).rev == 1


def test_two_subjects_in_one_pass_seed_with_distinct_ids():
    snap = h.two_ucas()
    assert not snap.seeds
    item = h.item(snap, "seed_scenarios")
    assert [k.subject for k in item.children] == ["UCA-1", "UCA-2"]
    delta = run_deterministic(snap, item)
    seeds = [n.record for n in delta.new]
    assert len(seeds) == 8 and len({s.id for s in seeds}) == 8
    after = apply(snap, delta)
    assert [s.id for s in after.seeds] == [f"SD-{n}" for n in range(1, 9)]
    assert Counter(s.derived_from_uca for s in after.seeds) == {"UCA-1": 4, "UCA-2": 4}
    runs = runs_of(after, "seed_scenarios")
    assert [(r.subject, r.outcome) for r in runs] == [
        ("UCA-1", "produced"),
        ("UCA-2", "produced"),
    ]
    assert [r.outputs for r in runs] == [
        tuple(f"SD-{n}" for n in range(1, 5)),
        tuple(f"SD-{n}" for n in range(5, 9)),
    ]
    by_subject = {r.subject: r.id for r in runs}
    assert len(by_subject) == 2
    for seed in after.seeds:
        cited = [p.ref for p in seed.derived_from if p.kind == "deterministic"]
        assert cited == [by_subject[seed.derived_from_uca]]


def test_a_consequence_that_returns_runs_has_them_recorded_as_they_are():
    snap = h.bundle()
    ca = snap.control_actions[0].model_copy(update={"id": "CA-2"})
    snap = snap.model_copy(update={"control_actions": (*snap.control_actions, ca)})
    spec = by_name("propose_context_variables")
    subjects = spec.enumerate(snap)
    assert [s.key for s in subjects] == ["CA-1", "CA-2"]
    assert all(spec.consequence(snap, s).runs for s in subjects)
    after = apply(snap, run_deterministic(snap, h.item(snap, spec.name)))
    runs = runs_of(after, spec.name)
    assert [(r.id, r.subject, r.outcome) for r in runs] == [
        ("DR-1", "CA-1", "produced"),
        ("DR-2", "CA-2", "produced"),
    ]
    assert len(after.deterministic_runs) == 2
    for run, subject in zip(runs, subjects, strict=True):
        assert run.input_digest == deps_digest(subject.deps)


def test_a_deterministic_delta_applies_only_once(pay_snap_all_traced):
    snap = pay_snap_all_traced
    item = h.item(snap, "check_risk_loss_tracing")
    delta = run_deterministic(snap, item)
    assert delta.request_id and delta.content_digest
    assert delta.base_rev == snap.rev
    assert run_deterministic(snap, item) == delta
    once = apply(snap, delta)
    assert once.rev == snap.rev + 1
    assert len(once.deterministic_runs) == len(snap.deterministic_runs) + 1
    assert apply(once, delta) == once


def test_the_identity_of_a_delta_follows_the_work(
    pay_snap_all_traced, new_risk_disposition_delta
):
    snap = pay_snap_all_traced
    item = h.item(snap, "check_risk_loss_tracing")
    delta = run_deterministic(snap, item)
    emptied = run_deterministic(snap, item.model_copy(update={"children": ()}))
    assert emptied.request_id != delta.request_id
    once = apply(snap, delta)
    changed = apply(once, new_risk_disposition_delta(once))
    later = run_deterministic(changed, item)
    assert later.request_id == delta.request_id
    assert later.content_digest != delta.content_digest
    assert later.base_rev == changed.rev
    after = apply(changed, later)
    assert len(after.deterministic_runs) == len(snap.deterministic_runs) + 2
    identities = sorted(after.applied_submissions)
    assert [i.split("|")[0] for i in identities] == [delta.request_id] * 2
    assert {i.split("|")[1] for i in identities} == {
        delta.content_digest,
        later.content_digest,
    }


def test_a_delta_is_named_by_a_digest_of_its_subjects(pay_snap_all_traced):
    snap = pay_snap_all_traced
    delta = run_deterministic(snap, h.item(snap, "check_risk_loss_tracing"))
    assert re.fullmatch(r"det-[0-9a-f]{16}", delta.request_id)
    assert re.fullmatch(r"[0-9a-f]{64}", delta.content_digest)
    other = run_deterministic(snap, h.item(snap, "check_variable_hierarchy"))
    assert other.request_id != delta.request_id


def test_the_subjects_of_one_run_number_their_handles_in_sequence():
    snap = h.with_tools()
    item = h.item(snap, "seed_from_tool_schemas")
    assert [k.subject for k in item.children] == ["TL-1", "TL-2", "TL-3"]
    delta = run_deterministic(snap, item)
    assert [n.record.id for n in delta.new] == [
        *("TL-1", "TL-2", "TA-1", "TA-2", "n2"),
        *("TL-3", "TA-3", "TA-4", "TA-5", "TA-6", "n4"),
    ]
    assert [c.id for c in delta.claims] == ["n5", "n6"]
    assert [r.id for r in delta.runs] == ["n1", "n3", "n7"]
    after = apply(snap, delta)
    assert [c.id for c in after.claims] == ["CL-1", "CL-2"]
    assert [(r.id, r.subject) for r in after.deterministic_runs] == [
        ("DR-1", "TL-1"),
        ("DR-2", "TL-2"),
        ("DR-3", "TL-3"),
    ]
    assert after.deterministic_runs[2].outputs[-3:] == ("CA-2", "CL-1", "CL-2")


def test_a_run_unites_the_change_its_subjects_report(monkeypatch):
    snap = h.start()
    spec = by_name("segment_sources")

    def consequence(_snap: Snapshot, subject: Subject) -> CandidateDelta:
        return CandidateDelta(change=Change(records=frozenset({subject.key})))

    monkeypatch.setattr(
        "asago_stpa.core.by_name",
        lambda _name: spec.model_copy(update={"consequence": consequence}),
    )
    item = h.item(snap, spec.name)
    assert len(item.children) == 2
    delta = run_deterministic(snap, item)
    assert delta.change == Change(records=frozenset(k.subject for k in item.children))


def test_a_ledger_row_of_a_deterministic_key_is_answered(pay_snap_all_traced):
    snap = pay_snap_all_traced
    item = h.item(snap, "check_risk_loss_tracing")
    assert run_deterministic(snap, item).question_updates == ()
    (key,) = item.children
    held = h.with_rows(snap, h.question(key.action, key.subject))
    delta = run_deterministic(held, item)
    assert delta.question_updates == (QuestionUpdate(key=key, status="answered"),)
    (row,) = rows_of(apply(held, delta), key.action)
    assert row.status == "answered"


@pytest.mark.parametrize(
    "item, problem",
    [
        (
            WorkItem(
                kind="judgement", action=None, family="define_purpose", children=()
            ),
            NOT_RUNNABLE,
        ),
        (
            WorkItem(kind="deterministic", action=None, family=None, children=()),
            NOT_RUNNABLE,
        ),
        (
            WorkItem(
                kind="deterministic", action="define_scope", family=None, children=()
            ),
            "deterministic",
        ),
        (
            WorkItem(
                kind="deterministic",
                action="check_structure",
                family=None,
                children=(QuestionKey(action="check_structure", subject="elsewhere"),),
            ),
            "elsewhere",
        ),
        (
            WorkItem(
                kind="deterministic",
                action="check_structure",
                family=None,
                children=(
                    QuestionKey(
                        action="check_structure", subject="control_structure", scope="x"
                    ),
                ),
            ),
            "control_structure",
        ),
    ],
)
def test_an_item_that_names_no_subject_to_run_is_refused(item, problem):
    with pytest.raises(ValueError, match=problem):
        run_deterministic(h.bundle(), item)


def test_the_due_deterministic_work_runs_until_none_is_due():
    names = [spec.name for spec in ACTION_SPECS if spec.kind == "deterministic"]
    snap = h.settled_except(h.bundle(), *names)
    assert due_names(snap) == [
        "check_risk_loss_tracing",
        "check_variable_hierarchy",
        "segment_sources",
    ]
    order = []
    for _ in range(len(ACTION_SPECS)):
        items = deterministic_items(snap)
        if not items:
            break
        order.append(items[0].action)
        snap = apply(snap, run_deterministic(snap, items[0]))
        assert items[0].action not in due_names(snap)
    assert deterministic_items(snap) == ()
    assert order == [
        "check_risk_loss_tracing",
        "check_variable_hierarchy",
        "segment_sources",
    ]
    assert [(r.action, r.subject, r.outcome) for r in snap.deterministic_runs] == [
        ("check_risk_loss_tracing", "risks_and_losses", "produced"),
        ("check_variable_hierarchy", "variable_hierarchy", "no_output"),
        ("segment_sources", "doc-use-case", "produced"),
        ("segment_sources", "doc-procedures", "produced"),
    ]


# The run that records a consequence.


def _subject() -> Subject:
    return Subject(
        key="K", scope="s", subjects=(), deps=QuestionDeps(claims=frozenset({"a|b"}))
    )


def _consequence(name: str, snap: Snapshot) -> CandidateDelta:
    spec = by_name(name)
    return spec.consequence(snap, spec.enumerate(snap)[0])


def test_a_consequence_that_adds_nothing_gives_a_no_output_run():
    spec, subject = by_name("check_structure"), _subject()
    assert recorded_run(spec, subject, CandidateDelta()) == DeterministicRun(
        id="n1",
        action="check_structure",
        subject="K",
        scope="s",
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="no_output",
        outputs=(),
        findings=(),
    )


def test_a_consequence_that_makes_findings_gives_a_produced_run():
    raw = _consequence("check_structure", h.bundle())
    run = recorded_run(by_name("check_structure"), _subject(), raw)
    assert [f.id for f in raw.findings] == ["n1", "n2"]
    assert (run.id, run.outcome) == ("n3", "produced")
    assert (run.outputs, run.findings) == ((), ("n1", "n2"))


def test_a_consequence_that_makes_records_gives_a_produced_run():
    raw = h.risk_disposition_delta(h.bundle())
    run = recorded_run(by_name("check_structure"), _subject(), raw)
    assert (run.id, run.outcome, run.outputs, run.findings) == (
        "n2",
        "produced",
        ("n1",),
        (),
    )


def test_a_consequence_that_makes_a_claim_gives_a_produced_run():
    claim = h.context_claims()[0].model_copy(update={"id": "n1"})
    run = recorded_run(
        by_name("check_structure"), _subject(), CandidateDelta(claims=(claim,))
    )
    assert (run.id, run.outcome, run.outputs) == ("n2", "produced", ("n1",))


def test_a_consequence_that_only_edits_gives_a_produced_run():
    edit = Edit(id="UCA-1", rev=0, fields=())
    run = recorded_run(
        by_name("check_structure"), _subject(), CandidateDelta(edits=(edit,))
    )
    assert (run.id, run.outcome, run.outputs, run.findings) == (
        "n1",
        "produced",
        ("UCA-1",),
        (),
    )


def test_the_outputs_of_a_run_list_records_then_claims_then_edits():
    claim = h.context_claims()[0].model_copy(update={"id": "n2"})
    new = h.risk_disposition_delta(h.bundle()).new
    edit = Edit(id="UCA-1", rev=0, fields=())
    raw = CandidateDelta(new=new, claims=(claim,), edits=(edit,))
    run = recorded_run(by_name("check_structure"), _subject(), raw)
    assert run.outputs == ("n1", "n2", "UCA-1")
    assert run.id == "n3"


def test_a_run_rests_on_the_revision_its_own_edit_makes():
    deps = QuestionDeps(records=(("UCA-1", 0), ("UCA-2", 3)))
    subject = Subject(key="K", scope="s", subjects=(), deps=deps)
    edits = (Edit(id="UCA-1", rev=0, fields=()), Edit(id="UCA-3", rev=0, fields=()))
    run = recorded_run(by_name("check_structure"), subject, CandidateDelta(edits=edits))
    assert run.deps.records == (("UCA-1", 1), ("UCA-2", 3))
    assert run.input_digest == deps_digest(deps)


def test_a_run_keeps_a_read_that_an_edit_of_another_revision_leaves_alone():
    deps = QuestionDeps(records=(("UCA-1", 2),))
    subject = Subject(key="K", scope="s", subjects=(), deps=deps)
    edit = Edit(id="UCA-1", rev=3, fields=())
    run = recorded_run(
        by_name("check_structure"), subject, CandidateDelta(edits=(edit,))
    )
    assert run.deps == deps


def test_a_run_that_edits_nothing_keeps_what_it_read():
    deps = QuestionDeps(
        claims=frozenset({"a|b"}), records=(("UCA-1", 0),), spec_digest="s"
    )
    subject = Subject(key="K", scope="s", subjects=(), deps=deps)
    assert (
        recorded_run(by_name("check_structure"), subject, CandidateDelta()).deps == deps
    )


def test_a_run_moves_only_the_records_it_read_and_nothing_else_of_its_reads():
    deps = QuestionDeps(
        claims=frozenset({"a|b"}),
        records=(("UCA-1", 0),),
        collections=(("c", "d"),),
        spec_digest="s",
        sources=(("S-1", "x"),),
    )
    subject = Subject(key="K", scope="s", subjects=(), deps=deps)
    edit = Edit(id="UCA-1", rev=0, fields=())
    run = recorded_run(
        by_name("check_structure"), subject, CandidateDelta(edits=(edit,))
    )
    assert run.deps == deps.model_copy(update={"records": (("UCA-1", 1),)})


def test_a_run_takes_the_handle_after_the_highest_one_the_delta_uses():
    claim = h.context_claims()[0].model_copy(update={"id": "n3"})
    new = h.risk_disposition_delta(h.bundle()).new
    raw = CandidateDelta(new=new, claims=(claim,))
    assert recorded_run(by_name("check_structure"), _subject(), raw).id == "n4"
