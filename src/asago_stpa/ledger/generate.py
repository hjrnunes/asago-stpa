"""Generate the questions of a pass and find the work that is due.

An action is *complete* when it has nothing left to do: a judgement action holds
a settled entry for every subject it enumerates, a deterministic action holds a
run for every subject. Requirements make the check transitive. An action counts
as complete only when every action it requires does too, so an action whose
subjects an earlier answer has yet to make is never complete, and never lets its
dependants start early.

An entry that ended `unknown` on invalid replies is not handled while another
action requires its action (see `holds_later_steps`): the actions that need it
wait. The run asks such an entry once more when nothing else is left (see
`reopen_for_fresh_ask`), and ends incomplete with the entry named by
`held_questions` when that ask fails too.

A `scheduled` entry is asked later, in its destination step, and that step
cannot start before the action that scheduled it finishes. For the actions that
require its action, the entry counts as handled while it waits: demanding its
discharge first would make the step wait for itself. The action is *complete*
for `action_complete` and `completed_steps`, though, only once something has
discharged every entry of it.
"""

from collections.abc import Callable, Hashable, Sequence
from functools import partial
from typing import NamedTuple

from asago_stpa.logic.current import live_snapshot
from asago_stpa.logic.ledger_state import (
    UNKNOWN_STATUSES,
    ended_on_invalid_replies,
    run_status,
    staled,
)
from asago_stpa.method.common import documents
from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.method.roots import ROOT_ACTIONS
from asago_stpa.method.spec import ActionSpec, Subject, spec_digest
from asago_stpa.model.base import deps_changed, deps_digest
from asago_stpa.model.ledger import TERMINAL, Budgets, Question, QuestionKey, RunStatus
from asago_stpa.model.snapshot import Snapshot

# What a request can share: the key that puts questions in one group, read on a
# snapshot.
GroupOf = Callable[[Snapshot, Question], Hashable]

# The reason a question carries while the cap on new subjects per pass holds it.
BUDGET_REASON = "budget: new subjects per pass"

# The actions that another action requires. A question of one of them that ends
# on invalid replies holds the actions that need it.
REQUIRED_ACTIONS = frozenset(name for spec in ACTION_SPECS for name in spec.requires)


class Progress(NamedTuple):
    """Where the method stands on a snapshot: the names of the actions that are
    complete, the deterministic subjects that are due, in method order, and the
    keys of the questions that the judgement actions with complete requirements
    enumerate."""

    done: frozenset[str]
    due: tuple[tuple[ActionSpec, Subject], ...]
    enumerated: frozenset[QuestionKey]


def key_of(spec: ActionSpec, subject: Subject) -> QuestionKey:
    """The key of the question that asks `spec` about `subject`."""
    return QuestionKey(action=spec.name, subject=subject.key, scope=subject.scope)


# Questions.


def cited_elements(snap: Snapshot, ids: Sequence[str]) -> tuple[str, ...]:
    """`ids` without the source documents of the input.

    `Question.subjects` names records and input risks only. A document is cited
    through the spans of its text and through provenance, never as an element:
    no table holds one, so its id in `Question.subjects` would dangle. Every
    other id stays, an unknown record included, so the structure check still
    reports the reference that breaks.
    """
    sources = frozenset(document.id for document in documents(snap))
    return tuple(item for item in ids if item not in sources)


def _new_question(snap: Snapshot, spec: ActionSpec, subject: Subject) -> Question:
    """The question of a subject the ledger holds none for: `scheduled` when
    another action asks it later, else `open`."""
    return Question(
        key=key_of(spec, subject),
        status="open" if subject.scheduled_into is None else "scheduled",
        deps=subject.deps,
        subjects=cited_elements(snap, subject.subjects),
        template_hash=spec_digest(spec),
        scheduled_into=subject.scheduled_into,
    )


def _carried(held: Question, current: Question) -> Question:
    """The held question, stale when it has an outcome and its subject reads
    something else now."""
    if deps_changed(held.deps, current.deps) and held.status in TERMINAL:
        return staled(held)
    return held


def questions_for(snap: Snapshot, spec: ActionSpec) -> tuple[Question, ...]:
    """One question for each subject `spec` enumerates on `snap`.

    A question the ledger holds with an equal key and equal dependencies comes
    back as it is. When its dependencies changed it goes stale if it has an
    outcome. A new question is `scheduled`, with its destination, when the
    subject belongs to a later action, and `open` otherwise.
    """
    return _questions_on(live_snapshot(snap), spec)


def _questions_on(live: Snapshot, spec: ActionSpec) -> tuple[Question, ...]:
    """The questions of `questions_for` on `live`, the live snapshot: it holds the
    ledger and the input as the snapshot does."""
    held = {question.key: question for question in live.questions}
    current = (_new_question(live, spec, subject) for subject in spec.enumerate(live))
    return tuple(
        _carried(held[question.key], question) if question.key in held else question
        for question in current
    )


# What is complete and what is due.


def _unrun(live: Snapshot, spec: ActionSpec) -> tuple[Subject, ...]:
    """The subjects of the deterministic action on `live`, the live snapshot, that
    no run covers: a run covers a subject when it names the same action, subject
    and scope and its input digest is the digest of what the subject reads now."""
    ran = {
        (run.subject, run.scope, run.input_digest)
        for run in live.deterministic_runs
        if run.action == spec.name
    }
    return tuple(
        subject
        for subject in spec.enumerate(live)
        if (subject.key, subject.scope, deps_digest(subject.deps)) not in ran
    )


def holds_later_steps(question: Question) -> bool:
    """Whether the question ended on invalid replies and another action requires
    its action. A run that goes on with whatever the action left would build on
    nothing, so the actions that need it wait. A question of an action that no
    other action requires holds nothing back."""
    return question.key.action in REQUIRED_ACTIONS and ended_on_invalid_replies(
        question
    )


def holds_without_an_answer(action: str, questions: Sequence[Question]) -> bool:
    """Whether `action`, a root action, has questions and none of them is
    answered: every one ended unknown or not assessable. The actions that need it
    would build on nothing, so they wait. One answered question, or one that ended
    not applicable, is a result the dependents can read, and the non-answers of
    its other subjects hold nothing back; an action with no question holds
    nothing."""
    return (
        action in ROOT_ACTIONS
        and bool(questions)
        and all(q.status in UNKNOWN_STATUSES for q in questions)
    )


def _handled(question: Question) -> bool:
    if holds_later_steps(question):
        return False
    return question.status in TERMINAL or question.status == "scheduled"


def _settled(snap: Snapshot, spec: ActionSpec, wanted: frozenset[QuestionKey]) -> bool:
    """Whether the judgement action asks nothing more: the ledger holds an entry
    for each of the `wanted` keys, the subjects the action enumerates, and each
    of those entries is handled. An entry of a subject the action no longer
    enumerates asks nothing and holds nothing back."""
    held = {q.key: q for q in snap.questions if q.key.action == spec.name}
    entries = [held[key] for key in wanted if key in held]
    return (
        wanted <= held.keys()
        and all(map(_handled, entries))
        and not holds_without_an_answer(spec.name, entries)
    )


class _Standing(NamedTuple):
    """Whether an action is complete, the deterministic subjects of it that are
    due and the keys a judgement action enumerates."""

    complete: bool = False
    due: tuple[Subject, ...] = ()
    enumerated: frozenset[QuestionKey] = frozenset()


def _standing(live: Snapshot, spec: ActionSpec, done: frozenset[str]) -> _Standing:
    """Where `spec` stands, given the actions complete before it. An action whose
    requirements are not all complete is not complete, has nothing due and
    enumerates nothing."""
    if not done.issuperset(spec.requires):
        return _Standing()
    if spec.kind == "judgement":
        wanted = frozenset(key_of(spec, s) for s in spec.enumerate(live))
        return _Standing(_settled(live, spec, wanted), enumerated=wanted)
    pending = _unrun(live, spec)
    return _Standing(not pending, due=pending)


def progress(snap: Snapshot) -> Progress:
    """Where the method stands on `snap`. Each action enumerates its subjects once
    for the whole answer, on the live snapshot."""
    return _progress(live_snapshot(snap))


def _progress(live: Snapshot) -> Progress:
    """`progress` on `live`, the live snapshot."""
    done: frozenset[str] = frozenset()
    due: tuple[tuple[ActionSpec, Subject], ...] = ()
    enumerated: frozenset[QuestionKey] = frozenset()
    for spec in ACTION_SPECS:
        standing = _standing(live, spec, done)
        due += tuple((spec, subject) for subject in standing.due)
        enumerated |= standing.enumerated
        done |= {spec.name} if standing.complete else frozenset()
    return Progress(done=done, due=due, enumerated=enumerated)


def completed_actions(snap: Snapshot) -> frozenset[str]:
    """The names of the actions that are complete, requirements included. A
    scheduled entry counts as handled whether or not it is discharged."""
    return progress(snap).done


def held_questions(snap: Snapshot) -> tuple[Question, ...]:
    """The questions that hold later steps, in ledger order: those that ended on
    invalid replies in an action that another action requires and whose subject
    an action enumerates now. A question of a subject nothing enumerates asks
    nothing and holds nothing back, as in `_settled`."""
    enumerated = progress(snap).enumerated
    current = tuple(q for q in snap.questions if q.key in enumerated)
    unanswered = frozenset(
        spec.name
        for spec in ACTION_SPECS
        if holds_without_an_answer(
            spec.name, [q for q in current if q.key.action == spec.name]
        )
    )
    return tuple(
        q for q in current if holds_later_steps(q) or q.key.action in unanswered
    )


def fresh_ask_questions(snap: Snapshot, budgets: Budgets) -> tuple[Question, ...]:
    """The held questions that have not had their fresh ask, in ledger order: those
    that hold later steps (see `held_questions`) with attempts at most
    `max_corrections`. A bound of 0 leaves none, since a question then ends at its
    first invalid reply and has no chance to be given."""
    bound = budgets.max_corrections
    return tuple(
        q
        for q in held_questions(snap)
        if bound >= 1 and holds_later_steps(q) and q.attempts <= bound
    )


def run_status_of(snap: Snapshot) -> RunStatus:
    """The run status of the snapshot: the one entry point that the bundle and
    the validation share, so that they cannot differ on what holds the run."""
    return run_status(snap, held=bool(held_questions(snap)))


def judgements_ready(done: frozenset[str]) -> tuple[ActionSpec, ...]:
    """The judgement actions all of whose requirements are among `done`."""
    return tuple(
        spec
        for spec in ACTION_SPECS
        if spec.kind == "judgement" and done.issuperset(spec.requires)
    )


def due_deterministic(snap: Snapshot) -> tuple[tuple[ActionSpec, Subject], ...]:
    """The subjects of deterministic actions whose requirements are complete and
    that no run covers, in method order."""
    return progress(snap).due


def _discharged(snap: Snapshot, spec: ActionSpec) -> bool:
    """Whether every scheduled entry of the action has a discharge."""
    return all(
        question.discharged_by is not None
        for question in snap.questions
        if question.key.action == spec.name and question.status == "scheduled"
    )


def action_complete(snap: Snapshot, spec: ActionSpec) -> bool:
    """Whether the action has nothing left.

    A judgement action is complete when its questions are all terminal, or
    scheduled and discharged; a deterministic action when no subject is due. An
    action whose requirements are not complete is not complete.
    """
    return spec.name in completed_actions(snap) and _discharged(snap, spec)


def requirements_met(snap: Snapshot, spec: ActionSpec) -> bool:
    """Whether every action `spec` requires is complete. A scheduled entry
    counts as handled here, discharged or not."""
    return completed_actions(snap).issuperset(spec.requires)


def completed_steps(snap: Snapshot) -> frozenset[str]:
    """The method steps all of whose actions are complete, in the names
    `discharge_scheduled` takes."""
    done = completed_actions(snap)
    open_steps = {
        spec.step
        for spec in ACTION_SPECS
        if spec.name not in done or not _discharged(snap, spec)
    }
    return frozenset(spec.step for spec in ACTION_SPECS) - open_steps


# Admitting questions within the budget.


def _deferred(question: Question) -> Question:
    return question.model_copy(update={"status": "deferred", "reason": BUDGET_REASON})


def own_group(question: Question) -> QuestionKey:
    """The group of a question that belongs to none: itself."""
    return question.key


def alone(_: Snapshot, question: Question) -> QuestionKey:
    """`own_group` as a `GroupOf`, which reads a question on a snapshot."""
    return own_group(question)


def _groups(
    questions: Sequence[Question],
    at: Sequence[int],
    group_of: Callable[[Question], Hashable],
) -> tuple[tuple[int, ...], ...]:
    """The positions `at` of `questions` by group, the groups in the order of
    their first question and each group in ledger order."""
    groups: dict[Hashable, list[int]] = {}
    for place in at:
        groups.setdefault(group_of(questions[place]), []).append(place)
    return tuple(map(tuple, groups.values()))


def _chosen(
    groups: Sequence[tuple[int, ...]], room: int, split: bool
) -> frozenset[int]:
    """The positions that open within `room`: every group that fits whole in what
    is left, taken in order, so a group that does not fit waits for a later pass
    and a smaller group after it may go first. When no group fits and `split`
    holds, the first `room` questions of the first group open, so that a group
    larger than the cap, or any deferred question, still comes up."""
    left = room
    taken: list[int] = []
    for group in groups:
        if len(group) <= left:
            taken.extend(group)
            left -= len(group)
    if not taken and split and groups:
        taken.extend(groups[0][:room])
    return frozenset(taken)


def admit(
    new: Sequence[Question],
    room: int,
    group_of: Callable[[Question], Hashable] = own_group,
    split: bool = True,
) -> tuple[Question, ...]:
    """The new questions with the open ones that fit in `room` left open and the
    rest `deferred` with the budget reason. Questions of one group (see
    `sync_ledger`) open together or wait together; a group of one question is
    its own. A scheduled question costs nothing, so it neither counts against
    `room` nor waits for it. With `split` false, a group that does not fit whole
    is deferred whole even when nothing else fits."""
    wanted = tuple(at for at, question in enumerate(new) if question.status == "open")
    taken = _chosen(_groups(new, wanted, group_of), room, split)
    return tuple(
        _deferred(question) if at in wanted and at not in taken else question
        for at, question in enumerate(new)
    )


def _reopened(question: Question) -> Question:
    return question.model_copy(update={"status": "open", "reason": None})


def reopen_deferred(
    snap: Snapshot,
    room: int,
    group_of: Callable[[Question], Hashable] = own_group,
) -> Snapshot:
    """The snapshot with up to `room` deferred questions open again: the
    deferred questions of each group, in the order of the group's first one, open
    together while they fit (see `admit`). Some group always opens when
    `room` is above 0 and a question is deferred."""
    waiting = tuple(
        at
        for at, question in enumerate(snap.questions)
        if question.status == "deferred"
    )
    taken = _chosen(_groups(snap.questions, waiting, group_of), room, True)
    questions = tuple(
        _reopened(question) if at in taken else question
        for at, question in enumerate(snap.questions)
    )
    return snap.model_copy(update={"questions": questions})


def _fresh(question: Question, budgets: Budgets) -> Question:
    """The question open for its fresh ask. Its attempts go one past the correction
    bound, which stays as the mark that the ask is spent: a reply that fails ends
    the question at once (no correction is left) and `fresh_ask_questions` skips it."""
    return question.model_copy(
        update={
            "status": "open",
            "reason": None,
            "correction": None,
            "attempts": budgets.max_corrections + 1,
        }
    )


def reopen_for_fresh_ask(snap: Snapshot, budgets: Budgets) -> Snapshot:
    """The snapshot with each question of `fresh_ask_questions` open for one fresh
    ask, with no correction and no reason, so that its request shows nothing of the
    failed chain. A snapshot with no such question comes back as it is."""
    keys = frozenset(q.key for q in fresh_ask_questions(snap, budgets))
    if not keys:
        return snap
    questions = tuple(
        _fresh(q, budgets) if q.key in keys else q for q in snap.questions
    )
    return snap.model_copy(update={"questions": questions})


def deferred_count(snap: Snapshot) -> int:
    """The number of questions that wait on the cap on new subjects."""
    return sum(question.status == "deferred" for question in snap.questions)


def _generated(snap: Snapshot) -> tuple[Question, ...]:
    """The question of every subject of every judgement action whose
    requirements are complete, in method order."""
    live = live_snapshot(snap)
    ready = judgements_ready(_progress(live).done)
    return tuple(q for spec in ready for q in _questions_on(live, spec))


def sync_ledger(
    snap: Snapshot, budgets: Budgets, group_of: GroupOf = alone
) -> Snapshot:
    """The snapshot at the start of the next pass.

    The pass index moves up by one. Deferred questions open again while the cap
    on new subjects allows. Then every judgement action whose requirements are
    complete adds a question for each subject the ledger lacks: the ones that
    fit in what is left of the cap open, the rest deferred. A pass opens at most
    the cap, and fewer when a group does not fit whole; with each question its
    own group it opens exactly the cap. `group_of` names what a request can share
    (see `core.batch_group`): the questions of one group open in the same pass
    whenever the cap holds them, so that one request carries them. Without it
    each question is its own group and the first ones in ledger order open. A
    question the ledger holds is read against what its subject reads now.
    A snapshot with nothing deferred comes back with the same questions.
    """
    cap = budgets.max_new_subjects_per_pass
    reopened = reopen_deferred(snap, cap, partial(group_of, snap))
    room = max(cap - deferred_count(snap), 0)
    generated = _generated(reopened)
    held = {question.key for question in reopened.questions}
    carried = {q.key: q for q in generated if q.key in held}
    fresh = tuple(q for q in generated if q.key not in held)
    return reopened.model_copy(
        update={
            "pass_index": snap.pass_index + 1,
            "questions": (
                *(carried.get(q.key, q) for q in reopened.questions),
                *admit(fresh, room, partial(group_of, reopened), room == cap),
            ),
        }
    )
