"""Tests that the loss-scenario questions ask about the seeds of the unsafe control
actions that stand and about no others.

A new table, or a new answer to a judging question, makes the unsafe control
actions it replaces history. The seeds of a history action stay in the snapshot,
but asking about them again spends requests on records no view shows, so every
enumerator that walks seeds leaves them out. The tables, the judgements and the
seeds come from the engine (`answered`, `checked`), never from records written
by hand.
"""

import asyncio

import pytest
from answer_helpers import answered
from rerun_helpers import checked
from stale_helpers import (
    PROVIDING,
    REVOKED,
    Recording,
    judged,
    rejudging,
    settled_through,
    upstream_answered,
)

from asago_stpa.logic.current import current_ucas
from asago_stpa.method.identify_loss_scenarios import (
    algorithm_subjects,
    belief_update_subjects,
    decision_subjects,
    flow_subjects,
    information_subjects,
    other_cause_subjects,
    path_subjects,
    process_subjects,
)
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.scenarios import CausalFactor
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.runner import resume

SELECT = "select_context_variables"
TABLE = "build_context_table"
SEEDING = "seed_scenarios"

# The seeds of `UCA-1`, which a new table or a new answer makes history, and of
# `UCA-2`, which the run after it gives. A seed of class 1 keeps the decision of
# the controller, class 2 its information, class 3 the control path and class 4
# the controlled process.
HISTORY = frozenset({"SD-1", "SD-2", "SD-3", "SD-4"})
STANDING = frozenset({"SD-5", "SD-6", "SD-7", "SD-8"})

# The requests that the run after a new table needs: the judging questions, the
# knowledge questions and the loss-scenario questions of the seeds of `UCA-2`.
REPLACED_BUDGET = 11


def _seeded(tabled: Snapshot) -> Snapshot:
    """`UCA-1` is judged and has its seeds `SD-1` to `SD-4`."""
    return settled_through(judged(tabled), SEEDING)


def _rejudged(tabled: Snapshot) -> Snapshot:
    """A new answer to the judging question replaces `UCA-1` by `UCA-2`, which has
    the seeds `SD-5` to `SD-8`; the seeds of `UCA-1` stay as history."""
    snap = answered(_seeded(tabled), PROVIDING, "CA-1", regions=[REVOKED])
    return settled_through(snap, SEEDING)


def _retabled(snap: Snapshot) -> Snapshot:
    """The table `CT-2` of `CA-1`, built from a second selection, replaces `CT-1`
    and the unsafe control actions that rest on it."""
    chosen = answered(snap, SELECT, "CA-1", selected=["X-1", "X-2", "X-4"], new=[])
    return checked(chosen, TABLE)


def _factors(snap: Snapshot) -> Snapshot:
    """`snap` with a factor of component C at the belief `B-1` for the class 1 seeds
    `SD-1` and `SD-5`, which puts that belief in question."""
    wrong = (
        CausalFactor(
            id=f"FAC-{number}",
            seed=seed,
            scenario_class=1,
            locus="B-1",
            component="C",
            origin="agent_flaw",
            adversary=None,
            explanation="The belief is wrong.",
            failure=True,
        )
        for number, seed in ((1, "SD-1"), (2, "SD-5"))
    )
    return with_added(snap, *wrong)


def _named(subjects) -> set[str]:
    """The seeds a question names first."""
    return {subject.subjects[0] for subject in subjects}


# The enumerators and the seeds each names while every seed stands, and after the
# unsafe control action of `SD-1` to `SD-4` is history.
ENUMERATORS = {
    "decision": (decision_subjects, {"SD-1"}, {"SD-5"}),
    "belief_update": (belief_update_subjects, {"SD-1"}, {"SD-5"}),
    "algorithm": (algorithm_subjects, {"SD-1"}, {"SD-5"}),
    "flow": (flow_subjects, {"SD-2"}, {"SD-6"}),
    "information": (information_subjects, {"SD-2"}, {"SD-6"}),
    "path": (path_subjects, {"SD-3"}, {"SD-7"}),
    "process": (process_subjects, {"SD-4"}, {"SD-8"}),
    "other_causes": (other_cause_subjects, HISTORY, STANDING),
}


@pytest.mark.parametrize("name", ENUMERATORS)
def test_an_enumerator_names_the_seeds_of_the_only_uca_while_it_stands(
    pay_snapshot_tabled, name
):
    enumerate_, before, _ = ENUMERATORS[name]
    snap = _factors(_seeded(pay_snapshot_tabled))
    assert [u.id for u in current_ucas(snap)] == ["UCA-1"]
    assert {s.id for s in snap.seeds} == HISTORY
    assert _named(enumerate_(snap)) == before


@pytest.mark.parametrize("name", ENUMERATORS)
def test_an_enumerator_names_no_seed_of_a_uca_a_new_answer_replaced(
    pay_snapshot_tabled, name
):
    enumerate_, _, after = ENUMERATORS[name]
    snap = _factors(_rejudged(pay_snapshot_tabled))
    assert [u.id for u in current_ucas(snap)] == ["UCA-2"]
    assert {s.id for s in snap.seeds} == HISTORY | STANDING
    assert _named(enumerate_(snap)) == after


@pytest.mark.parametrize("name", ENUMERATORS)
def test_an_enumerator_names_no_seed_once_a_new_table_replaced_every_uca(
    pay_snapshot_tabled, name
):
    enumerate_ = ENUMERATORS[name][0]
    snap = _factors(_retabled(_seeded(pay_snapshot_tabled)))
    assert current_ucas(snap) == ()
    assert snap.seeds
    assert enumerate_(snap) == ()


# A run that replaces the table before it asks the loss-scenario questions.


def _asked_seeds(asked) -> set[str]:
    """The seeds that the keys of the questions asked name, the first id of each
    subject."""
    heads = (key.split("|")[1].split("+")[0] for key in asked)
    return {head for head in heads if head.startswith("SD-")}


def test_a_run_after_a_new_table_asks_about_the_seeds_of_the_ucas_that_stand_only(
    pay_snapshot_tabled,
):
    snap = _seeded(pay_snapshot_tabled)
    replaced = upstream_answered(_retabled(snap))
    assert current_ucas(replaced) == ()
    assert {s.id for s in replaced.seeds} == HISTORY
    assert {q.key.subject.split("+")[0] for q in replaced.questions}.isdisjoint(HISTORY)
    acquirer = Recording(rejudging(replaced))
    budget = Budgets(max_requests=REPLACED_BUDGET)
    final = asyncio.run(resume(replaced, acquirer, budget)).snapshot
    assert not final.budget_exhausted
    assert len(final.requests) == REPLACED_BUDGET
    assert [u.id for u in current_ucas(final)] == ["UCA-2"]
    assert {s.id for s in final.seeds} == HISTORY | STANDING
    assert _asked_seeds(acquirer.asked) == STANDING
    assert {q.key.subject.split("+")[0] for q in final.questions}.isdisjoint(HISTORY)
