"""A model that varies its answers must not keep the run asking.

A recorded case gives a question the same answer every time, so it cannot show a
loop that starts when a model rewords, reorders or adds an item on the second
ask. These tests run `payments-tools` against `VaryingAcquirer`, which does,
and hold the run to the number of requests the steady model needs, doubled. Each
run takes about a minute, so the module runs on one worker and the mutation run
leaves it out.

The handoff of a varied run can differ from the recorded one without a loop: a
script entry that names a variable by its id answers another variable once a
reordered answer hands the ids out in another order. The tests hold the run to
ending on its own, with no question open, so they leave the handoff alone.
"""

import asyncio
from pathlib import Path

import pytest

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.runner import run
from asago_stpa.testing.cases import BUDGETS, load_case
from asago_stpa.testing.churn import AskingAcquirer, UnknownAcquirer, VaryingAcquirer
from asago_stpa.testing.scripted import ScriptedAcquirer

pytestmark = [pytest.mark.replay_heavy, pytest.mark.xdist_group(name="churn")]

CASE = load_case(Path(__file__).parent / "cases" / "payments-tools")
# What a question may be asked at most. The variables of a vulnerability are asked
# again each time a sibling adds a variable, once for each of the two asks that
# add one, and once more for the wordings.
MOST_ASKS = 8
UNSETTLED = {"open", "stale", "in_progress"}


def _snapshot(acquirer: ScriptedAcquirer) -> Snapshot:
    return asyncio.run(run(CASE.input, acquirer, BUDGETS)).snapshot


@pytest.fixture(scope="module")
def steady_requests() -> int:
    return len(_snapshot(ScriptedAcquirer(CASE.script)).requests)


@pytest.mark.parametrize(
    ("seed", "reword", "factor"),
    [(1, False, 2.0), (2, False, 2.0), (1, True, 2.5)],
    ids=["seed-1", "seed-2", "variables-reworded"],
)
def test_a_varying_model_settles_within_a_bound(
    steady_requests: int, seed: int, reword: bool, factor: float
):
    model = VaryingAcquirer(CASE.script, seed=seed, reword=reword)
    snap = _snapshot(model)
    assert not snap.budget_exhausted
    assert len(snap.requests) <= factor * steady_requests
    assert {q.status for q in snap.questions}.isdisjoint(UNSETTLED)
    assert max(model.asked.values()) <= MOST_ASKS, model.asked.most_common(3)


# A model that asks for context as a non-answer, or ends a whole action unknown.

NON_ANSWER_ASKS = ("not_assessable", "unknown")
# An action whose questions the rest of the run reads, so its unknowns spread.
UNKNOWN_ACTION = "identify_control_actions"


def _statuses(snap: Snapshot) -> list[tuple[str, str, str | None]]:
    return sorted((q.key.text(), q.status, q.reason) for q in snap.questions)


@pytest.fixture(scope="module")
def asking_snapshot() -> Snapshot:
    return _snapshot(VaryingAcquirer(CASE.script, seed=1))


@pytest.mark.parametrize("asks_as", NON_ANSWER_ASKS)
def test_a_model_that_asks_for_context_as_a_non_answer_ends_as_one_that_asks_plainly(
    asking_snapshot: Snapshot, asks_as: str
):
    assert any(entry.needs for entry in CASE.script)
    model = AskingAcquirer(CASE.script, asks_as, seed=1)
    snap = _snapshot(model)
    assert len(snap.requests) == len(asking_snapshot.requests)
    assert _statuses(snap) == _statuses(asking_snapshot)
    assert {q.status for q in snap.questions}.isdisjoint(UNSETTLED)
    assert max(model.asked.values()) <= MOST_ASKS


def test_a_model_that_answers_a_whole_action_unknown_still_ends_within_a_bound(
    steady_requests: int,
):
    model = UnknownAcquirer(CASE.script, UNKNOWN_ACTION, seed=1)
    snap = _snapshot(model)
    unknown = [q for q in snap.questions if q.key.action == UNKNOWN_ACTION]
    assert unknown and {q.status for q in unknown} == {"unknown"}
    assert not snap.budget_exhausted
    assert len(snap.requests) <= 2.0 * steady_requests
    assert {q.status for q in snap.questions}.isdisjoint(UNSETTLED)
    assert max(model.asked.values()) <= MOST_ASKS
