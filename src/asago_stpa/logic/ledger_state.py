"""Staleness, blocking, scheduled discharge and the run status of the ledger.

Each function reads a snapshot and returns a new one, or a status, and reads
nothing else. `mark_stale` reacts to a `Change`, `refresh_blocks` to the open
claim conflicts and `discharge_scheduled` to the questions the ledger holds.
The run status reads the ledger, the open conflicts, the budget flag and
whether a question holds later steps.

A `Change` names the collections a step touched, but a question reads a view of
a collection, and only the digest of that view says whether it moved. So a
question that a change touches only through a collection name goes stale when
the dependencies its subject has after the change differ in digest from the ones
it holds, which `mark_stale` reads from `current_deps`. A finding is never
enumerated again, so it goes stale on the name alone.
"""

from collections.abc import Iterable, Mapping

from asago_stpa.logic.availability import (
    ConflictReach,
    Edges,
    blocking_conflicts,
)
from asago_stpa.logic.claim_state import open_conflicts
from asago_stpa.model.base import Frozen, QuestionDeps, SortedSet, deps_changed
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import (
    IDENTICAL_FAILURE,
    INVALID_AFTER_CORRECTIONS,
    TERMINAL,
    Question,
    QuestionKey,
    RunStatus,
)
from asago_stpa.model.snapshot import Snapshot

# A question in one of these statuses needs more work before the run can close.
INCOMPLETE_STATUSES = frozenset({"open", "stale", "blocked_conflict", "deferred"})

# These questions never wait on a conflict: a scheduled one is asked in its
# destination step, and a deferred one waits for room in a later pass.
UNBLOCKABLE_STATUSES = frozenset({"scheduled", "deferred"})

UNKNOWN_STATUSES = frozenset({"unknown", "not_assessable"})

NO_QUESTION_REASON = "no question generated for this element"

# The start of the reason of a question that ended on invalid replies after its
# corrections.
INVALID_REPLY_PREFIX = f"{INVALID_AFTER_CORRECTIONS}:"


class Change(Frozen):
    """What one step changed, in the terms a question's dependencies use.

    `records` and `collections` hold record ids and query names,
    `claim_pairs` hold `<subject>|<attribute>`, `sources` hold document ids
    and `spec_digests` the digests of the action specs that changed. A record,
    source or claim name stands for every revision or digest of it.

    A collection name carries no digest, because a question reads a view of the
    collection and the change cannot say which. A finding that reads the name
    goes stale. A question goes stale only when the dependencies its subject has
    after the change differ from the ones it holds (see `mark_stale`).

    `retired` holds the ids of records that become history. A finding that reads
    one goes stale. A question does not: the seeds and scenarios of a record in
    history stay answered, and asking again would spend requests on records no
    view shows.
    """

    records: SortedSet = frozenset()
    claim_pairs: SortedSet = frozenset()
    collections: SortedSet = frozenset()
    sources: SortedSet = frozenset()
    spec_digests: SortedSet = frozenset()
    retired: SortedSet = frozenset()


# Staleness.


def heads(pairs: Iterable[tuple[str, object]]) -> frozenset[str]:
    """The first element of each pair."""
    return frozenset(head for head, _ in pairs)


# What each question reads after a change, by question: the dependencies its
# subject has once the output of the step is in.
CurrentDeps = Mapping[QuestionKey, QuestionDeps]


def reads_touched(deps: QuestionDeps, change: Change) -> bool:
    """Whether `change` names a claim pair, record, source or spec that `deps`
    read."""
    return (
        not deps.claims.isdisjoint(change.claim_pairs)
        or not heads(deps.records).isdisjoint(change.records)
        or not heads(deps.sources).isdisjoint(change.sources)
        or deps.spec_digest in change.spec_digests
    )


def collections_touched(deps: QuestionDeps, change: Change) -> bool:
    """Whether `change` names a collection that `deps` read, whatever its digest."""
    return not heads(deps.collections).isdisjoint(change.collections)


def deps_touched(deps: QuestionDeps, change: Change) -> bool:
    """Whether `change` names anything `deps` read. A collection counts by its
    name."""
    return reads_touched(deps, change) or collections_touched(deps, change)


def question_touched(
    q: Question, change: Change, current_deps: CurrentDeps | None = None
) -> bool:
    """Whether `change` touches what the question read.

    A claim pair, record, source or spec the change names touches it. A
    collection it names touches it only when `current_deps` holds the
    dependencies of its subject and they differ in digest from the ones the
    question holds, or when `current_deps` holds none for it: its subject is
    gone, or the caller has no enumeration, and then the name decides.
    """
    if reads_touched(q.deps, change):
        return True
    if not collections_touched(q.deps, change):
        return False
    now = (current_deps or {}).get(q.key)
    return now is None or deps_changed(q.deps, now)


def collection_readers(
    snap: Snapshot, change: Change, exclude: frozenset[QuestionKey] = frozenset()
) -> tuple[QuestionKey, ...]:
    """The keys of the questions that `change` touches through a collection name
    alone and that `staled_question` would stale on that name: the questions whose
    fate depends on the digest of what they read."""
    return tuple(
        q.key
        for q in snap.questions
        if q.key not in exclude
        and q.status in TERMINAL
        and not reads_touched(q.deps, change)
        and collections_touched(q.deps, change)
    )


def finding_touched(f: Finding, change: Change) -> bool:
    """Whether `change` names anything the finding read, or retires a record it
    read."""
    return deps_touched(f.dependencies, change) or not heads(
        f.dependencies.records
    ).isdisjoint(change.retired)


def staled(q: Question) -> Question:
    """The question stale, with its corrections to spend again.

    A question goes stale because what it reads changed, which is a new
    situation: the corrections it spent on the old one do not count against it.
    A question that is stale already comes back as it is.
    """
    if q.status == "stale":
        return q
    return q.model_copy(update={"status": "stale", "attempts": 0})


def staled_question(
    q: Question,
    change: Change,
    exclude: frozenset[QuestionKey],
    current_deps: CurrentDeps | None = None,
) -> Question:
    """The question, stale when it has an answer and `change` touches it."""
    if q.key in exclude or q.status not in TERMINAL:
        return q
    if not question_touched(q, change, current_deps):
        return q
    return staled(q)


def staled_finding(f: Finding, change: Change) -> Finding:
    """The finding, stale when it is open and `change` touches it.

    A finding keeps its revision: only its standing moves, not what it says.
    """
    if f.status != "open" or not finding_touched(f, change):
        return f
    return f.model_copy(update={"status": "stale"})


def mark_stale(
    snap: Snapshot,
    change: Change,
    exclude: frozenset[QuestionKey] = frozenset(),
    current_deps: CurrentDeps | None = None,
) -> Snapshot:
    """The snapshot with every question and finding that read `change` stale.

    A question with an answer, even an unknown or not assessable one, becomes
    `stale` and is asked again. Questions waiting on a conflict stay blocked,
    and the `exclude`d keys, which the triggering step itself answers, stay as
    they are. Only an open finding becomes stale.

    A question that the change touches through a collection name alone stays
    as it is when `current_deps` holds its dependencies after the change and
    their digest equals the one it holds. Without `current_deps`, and for a
    finding, the name decides.
    """
    return snap.model_copy(
        update={
            "questions": tuple(
                staled_question(q, change, exclude, current_deps)
                for q in snap.questions
            ),
            "findings": tuple(staled_finding(f, change) for f in snap.findings),
        }
    )


# Blocking.


def reblocked(snap: Snapshot, q: Question, edges: Edges | None = None) -> Question:
    """The question blocked by the open conflicts its dependencies reach.

    A blocked question that reaches none any more becomes stale, so it is asked
    again with its corrections to spend. `edges` are the dependency edges of
    `snap`, built here when omitted.
    """
    if q.status in UNBLOCKABLE_STATUSES:
        return q
    return with_blocks(q, blocking_conflicts(snap, q.key, edges))


def with_blocks(q: Question, conflicts: tuple[str, ...]) -> Question:
    """`q` blocked by `conflicts`, or released from its block when there are none."""
    if conflicts:
        return q.model_copy(
            update={"status": "blocked_conflict", "blocked_by": conflicts}
        )
    if q.status == "blocked_conflict":
        return staled(q).model_copy(update={"blocked_by": ()})
    return q


def refresh_blocks(snap: Snapshot) -> Snapshot:
    """The snapshot with each question's blocked status brought up to date.

    What reaches each open conflict is computed once and read for every
    question.
    """
    conflict_reach = ConflictReach(snap)
    return snap.model_copy(
        update={
            "questions": tuple(
                q
                if q.status in UNBLOCKABLE_STATUSES
                else with_blocks(q, conflict_reach.blocking(q.deps))
                for q in snap.questions
            )
        }
    )


# Scheduled discharge.


def shares_element(first: Question, second: Question) -> bool:
    """Whether the two questions name at least one element in common."""
    return not set(first.subjects).isdisjoint(second.subjects)


def destination_questions(snap: Snapshot, q: Question) -> tuple[Question, ...]:
    """The questions of the destination action about an element of `q`."""
    return tuple(
        d
        for d in snap.questions
        if d.key.action == q.scheduled_into and shares_element(q, d)
    )


# The method step each scheduling destination is an action of.
DESTINATION_STEPS: tuple[tuple[str, str], ...] = (
    ("check_information_causes", "identify_loss_scenarios"),
    ("explain_control_path", "identify_loss_scenarios"),
)


def destination_done(q: Question, completed_steps: frozenset[str]) -> bool:
    """Whether the destination the scheduled question `q` waits on is done.

    A destination counts once its own action name or its method step is
    among the completed steps. An action the table does not name counts
    only by its own name.
    """
    step = dict(DESTINATION_STEPS).get(q.scheduled_into)
    return q.scheduled_into in completed_steps or step in completed_steps


def discharger(
    snap: Snapshot, q: Question, completed_steps: frozenset[str]
) -> str | None:
    """What discharges the scheduled question `q`, or None.

    The first destination question that holds an answer discharges it, and the
    answer's own status then carries the outcome into the run status. With no
    destination question at all, the destination's step being complete
    discharges it with a stated reason.
    """
    destinations = destination_questions(snap, q)
    answered = next((d for d in destinations if d.status in TERMINAL), None)
    if answered is not None:
        return answered.key.text()
    if not destinations and destination_done(q, completed_steps):
        return NO_QUESTION_REASON
    return None


def discharged(
    snap: Snapshot, q: Question, completed_steps: frozenset[str]
) -> Question:
    """The scheduled question with its discharge, once one exists.

    A discharge, once made, stays.
    """
    if q.status != "scheduled" or q.discharged_by is not None:
        return q
    return q.model_copy(update={"discharged_by": discharger(snap, q, completed_steps)})


def discharge_scheduled(snap: Snapshot, completed_steps: frozenset[str]) -> Snapshot:
    """The snapshot with each dischargeable scheduled question discharged.

    `completed_steps` holds step names, and a destination action also counts
    by its own name once its work is done.
    """
    return snap.model_copy(
        update={
            "questions": tuple(
                discharged(snap, q, completed_steps) for q in snap.questions
            )
        }
    )


# Run status.


def question_unfinished(q: Question) -> bool:
    """Whether the question still needs work.

    A scheduled question needs none once something has discharged it.
    """
    if q.status == "scheduled":
        return q.discharged_by is None
    return q.status in INCOMPLETE_STATUSES


def ended_on_invalid_replies(q: Question) -> bool:
    """Whether the question ended `unknown` because no reply to it was valid:
    its reason is exactly `identical_failure`, or starts with
    `invalid_after_corrections:`. A model that answers `unknown` itself, and any
    other reason, do not count."""
    reason = q.reason
    return (
        q.status == "unknown"
        and reason is not None
        and (reason == IDENTICAL_FAILURE or reason.startswith(INVALID_REPLY_PREFIX))
    )


def has_incomplete_work(snap: Snapshot, held: bool) -> bool:
    """Whether a question, an open conflict, a spent budget or a question that
    `held` says holds later steps leaves work."""
    return (
        held
        or snap.budget_exhausted
        or any(question_unfinished(q) for q in snap.questions)
        or bool(open_conflicts(snap))
    )


def has_unknowns(snap: Snapshot) -> bool:
    """Whether any question ended unknown or not assessable."""
    return any(q.status in UNKNOWN_STATUSES for q in snap.questions)


def run_status(snap: Snapshot, held: bool) -> RunStatus:
    """Where the run stands: incomplete, then closed with unknowns, then closed.

    `held` says that a question ended on invalid replies and later steps wait
    for it (see `ledger.generate.held_questions`). The snapshot alone cannot say,
    because only the method knows which actions depend on which."""
    if has_incomplete_work(snap, held):
        return "incomplete"
    if has_unknowns(snap):
        return "closed_with_unknowns"
    return "closed"
