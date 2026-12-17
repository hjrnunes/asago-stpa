"""The run status and the coverage table of a pipeline snapshot.

The status reads the ledger, the open claim conflicts, the budget flag and the
stage markers. It is the one function the bundle and the validation share, so
they cannot differ on what holds a run.
"""

from collections import Counter
from typing import get_args

from asago_stpa.logic.claim_state import open_conflicts
from asago_stpa.logic.eligibility import lacks_process_model
from asago_stpa.model.bundle import CoverageRow
from asago_stpa.model.ledger import Budgets, Question, QuestionStatus, RunStatus
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.schemas import STAGE_SCHEMAS

FINAL_STAGE = 5
UNFINISHED = frozenset({"open", "stale", "blocked_conflict", "deferred"})
UNKNOWN = frozenset({"unknown", "not_assessable"})
QUESTION_STATUSES: tuple[str, ...] = get_args(QuestionStatus)


def marker_action(stage: int) -> str:
    """The action name of the deterministic run that marks stage `stage` frozen."""
    return f"stage{stage}_freeze"


def completed_stages(snap: Snapshot) -> frozenset[int]:
    """The stages whose freeze marker the snapshot holds."""
    markers = {marker_action(n): n for n in range(1, FINAL_STAGE + 1)}
    return frozenset(
        markers[run.action] for run in snap.deterministic_runs if run.action in markers
    )


def question_unfinished(q: Question) -> bool:
    if q.status == "scheduled":
        return q.discharged_by is None
    return q.status in UNFINISHED


def spent_cap_reason(snap: Snapshot, budgets: Budgets) -> tuple[str, str] | None:
    """The first cap that `budgets` leaves no room under, as `request_cap` or
    `token_cap` and a sentence with what the run used, or None when both the
    requests and the tokens have room."""
    made = len(snap.requests)
    tokens = sum(r.input_tokens + r.output_tokens for r in snap.requests)
    if made >= budgets.max_requests:
        text = f"the request cap of {budgets.max_requests} is spent ({made} made)"
        return "request_cap", text
    if tokens >= budgets.max_tokens:
        text = f"the token cap of {budgets.max_tokens} is spent ({tokens} used)"
        return "token_cap", text
    return None


def spent_cap(snap: Snapshot, budgets: Budgets) -> str | None:
    """The sentence of `spent_cap_reason`, or None."""
    reason = spent_cap_reason(snap, budgets)
    return None if reason is None else reason[1]


def has_work_left(snap: Snapshot) -> bool:
    return (
        FINAL_STAGE not in completed_stages(snap)
        or snap.budget_exhausted
        or any(question_unfinished(q) for q in snap.questions)
        or bool(open_conflicts(snap))
    )


def run_status_of(snap: Snapshot) -> RunStatus:
    """`incomplete` while a stage is missing, a question is unfinished, a claim
    conflict is open or a budget stopped the run; else `closed_with_unknowns`
    when any question ended unknown or an agent has no process model; else
    `closed`."""
    if has_work_left(snap):
        return "incomplete"
    if lacks_process_model(snap) or any(q.status in UNKNOWN for q in snap.questions):
        return "closed_with_unknowns"
    return "closed"


def judgement_rows(snap: Snapshot) -> tuple[CoverageRow, ...]:
    """One row per call family that asked a question, in stage order; the
    statuses a family has no question in are left out."""
    rows = []
    for family, _ in STAGE_SCHEMAS:
        held = Counter(q.status for q in snap.questions if q.key.action == family)
        if held:
            counts = tuple((s, held[s]) for s in QUESTION_STATUSES if held[s])
            rows.append(CoverageRow(action=family, kind="judgement", counts=counts))
    return tuple(rows)


def deterministic_rows(snap: Snapshot) -> tuple[CoverageRow, ...]:
    """One row per deterministic action, in the order of its first run."""
    actions = tuple(dict.fromkeys(r.action for r in snap.deterministic_runs))
    rows = []
    for action in actions:
        held = Counter(r.outcome for r in snap.deterministic_runs if r.action == action)
        counts = (
            ("runs", held.total()),
            ("produced", held["produced"]),
            ("no_output", held["no_output"]),
        )
        rows.append(CoverageRow(action=action, kind="deterministic", counts=counts))
    return tuple(rows)


def coverage_rows(snap: Snapshot) -> tuple[CoverageRow, ...]:
    """The coverage table: the call families, then the deterministic actions."""
    return (*judgement_rows(snap), *deterministic_rows(snap))
