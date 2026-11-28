"""A model that varies its answers must not keep the run asking.

A recorded case gives a question the same answer every time, so it cannot show a
loop that starts when a model rewords, reorders or adds an item on the second
ask. These tests run `payments-tools` against `VaryingAcquirer`, which does so
for every action whose answer lists items, and hold the run to the number of
requests the steady model needs, doubled. They also hold the steps that ask
about one responsibility to the asks and the prompt size of the steady run:
a question that reads what its siblings make is asked again each time one of
them answers, and a view that shows whole collections grows with the analysis.
Each run takes about a minute, so the module runs on one worker and the mutation
run leaves it out.

The handoff of a varied run can differ from the recorded one without a loop: a
script entry that names a variable by its id answers another variable once a
reordered answer hands the ids out in another order. The tests hold the run to
ending on its own, with no question open, so they leave the handoff alone.
"""

import asyncio
from pathlib import Path
from typing import NamedTuple

import pytest

from asago_stpa.logic.availability import unavailable_ids
from asago_stpa.method.common import words
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.runner import run
from asago_stpa.testing.cases import BUDGETS, load_case
from asago_stpa.testing.churn import AskingAcquirer, UnknownAcquirer, VaryingAcquirer

pytestmark = [pytest.mark.replay_heavy, pytest.mark.xdist_group(name="churn")]

CASE = load_case(Path(__file__).parent / "cases" / "payments-tools")
# What a question may be asked at most.
MOST_ASKS = 8
UNSETTLED = {"open", "stale", "in_progress"}
# The steps that ask about one responsibility, one constraint or one
# vulnerability. A varying model adds items to their answers, but nothing the
# siblings make is something they read, so they are asked as often as when the
# model is steady.
PER_RESPONSIBILITY = (
    "identify_responsibility_constraints",
    "identify_control_actions",
    "identify_vulnerability_variables",
    "assign_responsibilities",
)
# The steps whose question reads its own variable by revision and nothing else
# that another answer makes: the decomposition of one variable and the allocation
# of one variable. They move the variable on for each other, so each asks again
# once for it, and for nothing else the siblings make.
PER_VARIABLE = ("decompose_variables", "allocate_variables")
MOST_PER_VARIABLE = 2
# The widest view of a child may grow with the analysis by this factor, by
# family. The families that show one responsibility, one vulnerability or one
# sentence hold the slice of their subject and may not grow at all, up to a
# rounding of the aliases. The four families below read a whole collection by
# their procedures (the variables of the analysis, the structure under review),
# so their views grow with it: the allowance is the growth of the case, whose
# varying models add up to ten times the variables.
PER_RESPONSIBILITY_FAMILY = "assign_responsibilities"
SLICE_GROWTH = 1.1
WHOLE_COLLECTION_GROWTH = {
    "identify_beliefs_and_updates": 4.5,
    "review_control_structure": 3.0,
    "identify_variables": 2.5,
    "judge_control_actions": 2.0,
}
OTHER_GROWTH = 1.5


class Run(NamedTuple):
    """A run of the case: what it asked, how wide its views were and what it
    left."""

    model: VaryingAcquirer
    snap: Snapshot


def _run(model: VaryingAcquirer) -> Run:
    snap = asyncio.run(run(CASE.input, model, BUDGETS)).snapshot
    return Run(model, snap)


def _asks(model: VaryingAcquirer, actions: tuple[str, ...]) -> int:
    return sum(n for key, n in model.asked.items() if key.split("|")[0] in actions)


@pytest.fixture(scope="module")
def steady() -> Run:
    return _run(VaryingAcquirer(CASE.script, steady=True))


class Varied(NamedTuple):
    run: Run
    factor: float


@pytest.fixture(
    scope="module",
    params=[(1, False, 2.0), (2, False, 2.0), (1, True, 2.5)],
    ids=["seed-1", "seed-2", "variables-reworded"],
)
def varied(request: pytest.FixtureRequest) -> Varied:
    seed, reword, factor = request.param
    return Varied(_run(VaryingAcquirer(CASE.script, seed=seed, reword=reword)), factor)


def test_a_varying_model_settles_within_a_bound(steady: Run, varied: Varied):
    model, snap = varied.run
    assert not snap.budget_exhausted
    assert len(snap.requests) <= varied.factor * len(steady.snap.requests)
    assert {q.status for q in snap.questions}.isdisjoint(UNSETTLED)
    assert max(model.asked.values()) <= MOST_ASKS, model.asked.most_common(3)


def test_the_steps_of_one_responsibility_are_asked_as_often_as_when_steady(
    steady: Run, varied: Varied
):
    model = varied.run.model
    assert _asks(model, PER_RESPONSIBILITY) == _asks(steady.model, PER_RESPONSIBILITY)


def test_a_decomposition_and_an_allocation_are_asked_again_once_for_each_variable(
    steady: Run,
):
    asked = steady.model.asked
    again = {
        key: n
        for key, n in asked.items()
        if key.split("|")[0] in PER_VARIABLE and n > MOST_PER_VARIABLE
    }
    assert again == {}


def _repeated_parts(snap: Snapshot) -> list[tuple[str, str]]:
    """The parts of one variable that carry the same words, as (parent, words)."""
    held = {v.id: v for v in snap.variables}
    repeated = []
    for parent in snap.variables:
        seen: set[str] = set()
        for part in (held[i] for i in parent.computed_from_variables if i in held):
            if words(part.name) in seen:
                repeated.append((parent.id, words(part.name)))
            seen.add(words(part.name))
    return repeated


def test_no_variable_goes_unavailable_through_a_later_step(steady: Run):
    """The allocation of a variable moves it on, and the answer that stated the
    variable again stays available."""
    snap = steady.snap
    assert {v.id for v in snap.variables} & unavailable_ids(snap) == set()


def test_no_two_entities_carry_the_same_words(varied: Varied):
    names = [words(entity.name) for entity in varied.run.snap.entities]
    assert len(names) == len(set(names))


def test_a_model_that_declares_a_part_again_makes_no_second_variable(varied: Varied):
    assert _repeated_parts(varied.run.snap) == []


def test_the_views_of_a_varying_model_stay_within_a_bound(steady: Run, varied: Varied):
    held, widest = steady.model.widest, varied.run.model.widest
    assert (
        widest[PER_RESPONSIBILITY_FAMILY]
        <= SLICE_GROWTH * held[PER_RESPONSIBILITY_FAMILY]
    )
    for name, width in widest.items():
        allowed = WHOLE_COLLECTION_GROWTH.get(name, OTHER_GROWTH) * held[name]
        assert width <= allowed, (name, width, held[name])


# A model that asks for context as a non-answer, or ends a whole action unknown.

NON_ANSWER_ASKS = ("not_assessable", "unknown")
# An action whose questions the rest of the run reads, so its unknowns spread.
UNKNOWN_ACTION = "identify_control_actions"


def _statuses(snap: Snapshot) -> list[tuple[str, str, str | None]]:
    return sorted((q.key.text(), q.status, q.reason) for q in snap.questions)


@pytest.fixture(scope="module")
def asking_snapshot() -> Snapshot:
    return _run(VaryingAcquirer(CASE.script, seed=1)).snap


@pytest.mark.parametrize("asks_as", NON_ANSWER_ASKS)
def test_a_model_that_asks_for_context_as_a_non_answer_ends_as_one_that_asks_plainly(
    asking_snapshot: Snapshot, asks_as: str
):
    assert any(entry.needs for entry in CASE.script)
    model = AskingAcquirer(CASE.script, asks_as, seed=1)
    snap = _run(model).snap
    assert len(snap.requests) == len(asking_snapshot.requests)
    assert _statuses(snap) == _statuses(asking_snapshot)
    assert {q.status for q in snap.questions}.isdisjoint(UNSETTLED)
    assert max(model.asked.values()) <= MOST_ASKS


def test_a_model_that_answers_a_whole_action_unknown_still_ends_within_a_bound(
    steady: Run,
):
    model = UnknownAcquirer(CASE.script, UNKNOWN_ACTION, seed=1)
    snap = _run(model).snap
    unknown = [q for q in snap.questions if q.key.action == UNKNOWN_ACTION]
    assert unknown and {q.status for q in unknown} == {"unknown"}
    assert not snap.budget_exhausted
    assert len(snap.requests) <= 2.0 * len(steady.snap.requests)
    assert {q.status for q in snap.questions}.isdisjoint(UNSETTLED)
    assert max(model.asked.values()) <= MOST_ASKS
