"""Admitting the questions of a group in the same pass gives fewer requests."""

from ledger import ledger_helpers as h

from asago_stpa.core import batch_group, pending_work
from asago_stpa.ledger.generate import BUDGET_REASON, sync_ledger
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.model.snapshot import Snapshot

ACTIONS = (
    "explain_misleading_information",
    "check_information_causes",
    "consider_attacked_information",
)


def deferred_ledger(snap: Snapshot) -> Snapshot:
    """The snapshot with every question of the information family deferred,
    action by action as a ledger holds them, so that the questions of one seed
    lie far apart."""
    rows = (
        h.with_status(q, "deferred", reason=BUDGET_REASON)
        for action in ACTIONS
        for q in h.rows(snap, action, "open")
    )
    return h.with_rows(snap, *rows)


def answered(snap: Snapshot, keys: set[QuestionKey]) -> Snapshot:
    questions = tuple(
        q.model_copy(update={"status": "answered"}) if q.key in keys else q
        for q in snap.questions
    )
    return snap.model_copy(update={"questions": questions})


def requests_to_finish(snap: Snapshot, budgets: Budgets, grouped: bool):
    """The requests that settle every question, and the keys asked in each pass,
    when each request is answered at once."""
    passes: list[list[int]] = []
    asked: set[QuestionKey] = set()
    for _ in range(100):
        opened = (
            sync_ledger(snap, budgets, batch_group)
            if grouped
            else sync_ledger(snap, budgets)
        )
        work = pending_work(opened, budgets)
        if not work:
            return passes, asked
        keys = {key for item in work for key in item.children}
        passes.append([len(item.children) for item in work])
        asked |= keys
        snap = answered(opened, keys)
    raise AssertionError("the ledger did not settle")


def test_admitting_by_group_needs_fewer_requests(pay_snapshot_actors):
    snap = deferred_ledger(h.settled_except(pay_snapshot_actors, *ACTIONS))
    budgets = Budgets(max_new_subjects_per_pass=10)
    plain, asked_plain = requests_to_finish(snap, budgets, grouped=False)
    grouped, asked_grouped = requests_to_finish(snap, budgets, grouped=True)
    assert asked_plain == asked_grouped
    assert sum(map(len, grouped)) < sum(map(len, plain))
    assert sum(map(sum, grouped)) == sum(map(sum, plain))
