"""Tests that a control action added after the table of another action exists
leaves that table, and the judgements that rest on it, alone.

The table of an action reads the action, its selection, the selected variables and
their domain claims. A new action reopens the questions that read the actions held,
the structure questions, and none that judges the table of another action. The
new variable of its selection makes the proposal of the candidates of `CA-1` run
again, a run that asks nothing and records no table. Each
test starts from the table `CT-1` of `CA-1`, judged, and adds `CA-2` as the
answer to the question of the responsibility that issues it. The action, its
selection and its table come from the engine (`answered`, `resume`).
"""

import asyncio

import pytest
from answer_helpers import answered, reply_of
from rerun_helpers import due
from stale_helpers import Recording, judged

from asago_stpa.logic.current import current_table, current_ucas
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.runner import resume

TABLE = "build_context_table"
SELECT = "select_context_variables"
# The actions whose answers rest on the table of an action.
JUDGING = (
    SELECT,
    "judge_providing",
    "judge_not_providing",
    "judge_timing",
    "judge_duration",
    "judge_function_need",
    "assess_context_knowledge",
)

# The requests the run after the new action needs, plus one.
NEW_ACTION_BUDGET = 24

ACTION = {
    "handle": "n1",
    "label": "send reminder",
    "temporality": "discrete",
    "is_stop_command": False,
    "confirms": None,
    "spans": [],
}
# The columns of the table of the new action: a variable of the analysis and a new
# one, whose domain claim the answer adds.
VARIABLE = {
    "handle": "n1",
    "name": "reminder sent",
    "domain": ["yes", "no"],
    "spans": [],
}


def _added(tabled: Snapshot) -> Snapshot:
    """The judged table of `CA-1`, and `CA-2` as the answer to the question of the
    responsibility `R-2`, which issues `CA-1`."""
    return answered(judged(tabled), "identify_control_actions", "R-2", actions=[ACTION])


def _selection(snap: Snapshot) -> dict:
    """The reply that selects the columns of the table of `CA-2`."""
    return reply_of(snap, SELECT, "CA-2", selected=["X-1", "n1"], new=[VARIABLE])


def _tables_built(snap: Snapshot, action: str) -> int:
    """How many times the table of `action` was built."""
    return sum(
        r.action == TABLE and r.subject == action for r in snap.deterministic_runs
    )


def _new_runs(after: Snapshot, before: Snapshot, action: str) -> set[str]:
    """The actions of the runs about `action` that `after` holds and `before`
    lacks."""
    seen = {r.id for r in before.deterministic_runs}
    return {
        r.action
        for r in after.deterministic_runs
        if r.subject == action and r.id not in seen
    }


def _held(snap: Snapshot) -> set[str]:
    """The keys of the answered questions that rest on the table of `CA-1`."""
    return {
        q.key.text()
        for q in snap.questions
        if q.status == "answered"
        and q.key.action in JUDGING
        and q.key.subject.startswith(("CA-1", "UCA-1"))
    }


def test_a_new_action_makes_the_table_of_no_other_action_due(pay_snapshot_tabled):
    snap = judged(pay_snapshot_tabled)
    added = _added(pay_snapshot_tabled)
    assert [a.id for a in added.control_actions] == ["CA-1", "CA-2"]
    assert due(added, TABLE) == ()
    assert _held(added) == _held(snap) != set()


def test_the_selection_of_the_new_action_makes_only_its_own_table_due(
    pay_snapshot_tabled,
):
    added = _added(pay_snapshot_tabled)
    chosen = answered(added, SELECT, "CA-2", selected=["X-1", "n1"], new=[VARIABLE])
    assert [c.id for c in chosen.context_tables] == ["CT-1"]
    assert due(chosen, TABLE) == ("CA-2",)
    assert _held(chosen) == _held(added)


@pytest.mark.usefixtures("no_roots")
def test_a_run_after_a_new_action_builds_its_table_and_leaves_the_other_table_alone(
    pay_snapshot_tabled,
):
    added = _added(pay_snapshot_tabled)
    held = _held(added)
    acquirer = Recording({SELECT: _selection(added)})
    budgets = Budgets(max_requests=len(added.requests) + NEW_ACTION_BUDGET)
    final = asyncio.run(resume(added, acquirer, budgets)).snapshot
    assert not final.budget_exhausted
    assert [(t.id, t.action) for t in final.context_tables] == [
        ("CT-1", "CA-1"),
        ("CT-2", "CA-2"),
    ]
    assert current_table(final, "CA-1").id == "CT-1"
    assert [u.id for u in current_ucas(final)] == ["UCA-1"]
    assert {r.subject for r in final.deterministic_runs if r.action == TABLE} == {
        "CA-1",
        "CA-2",
    }
    assert _tables_built(final, "CA-1") == _tables_built(added, "CA-1")
    assert _new_runs(final, added, "CA-1") == {"propose_context_variables"}
    assert acquirer.asked[f"{SELECT}|CA-2|"] == 1
    assert held.isdisjoint(acquirer.asked)
    assert held <= _held(final)
