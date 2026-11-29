"""Tests that a run asks no question whose subject no action enumerates.

A question settles stale while nothing enumerates its subject. The runner used to
ask it again at every step, so the request budget ran out before the questions
about the subjects that stand. Each test starts a run from a snapshot whose edit,
or whose resolution, leaves such a question, and shows that the run ends inside
its budget and asks the questions of the subjects that stand.

Each budget is one request more than the run needs, so a run that asks a question
without a subject again and again exhausts it.
"""

import asyncio

import pytest
from ledger import ledger_helpers as h
from stale_helpers import (
    CURRENT,
    HISTORY,
    PROVIDING,
    Recording,
    before_judging,
    edit_delta,
    judged,
    rejudging,
    upstream_answered,
)

from asago_stpa.core import apply
from asago_stpa.delta import CandidateDelta
from asago_stpa.ledger.generate import run_status_of
from asago_stpa.logic.claim_state import open_conflicts
from asago_stpa.logic.current import current_ucas
from asago_stpa.logic.ledger_state import question_unfinished
from asago_stpa.method.registry import by_name
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.resolve import ResolutionEntry, resolve
from asago_stpa.runner import resume

LOOP_OF_X4 = "assess_loop_conditions|X-4|"

# The requests the runs below make, plus one.
REJUDGED_BUDGET = 11
DROPPED_BUDGET = 7
# The total after the variable returns: the requests of the run that dropped it
# and those that ask the questions the return makes stale.
RESTORED_BUDGET = 14


def run_from(snap: Snapshot, acquirer: Recording, requests: int) -> Snapshot:
    """The snapshot a run that continues from `snap` ends with."""
    return asyncio.run(resume(snap, acquirer, Budgets(max_requests=requests))).snapshot


def narrower_domain() -> Claim:
    """A claim that `X-1` is delegated or revoked, which the claim `CL-1`
    contradicts by allowing a third value."""
    return Claim(
        id="n1",
        subject="X-1",
        attribute="domain",
        scope=ClaimScope(items=frozenset({"delegated", "revoked"}), exhaustive=True),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="assumption",
        evidence=(),
        rationale="Assumed for the test.",
    )


def dropped_run(tabled: Snapshot) -> Snapshot:
    """The run that ends after `V-5` stops being about `X-4`: nothing enumerates
    the loop conditions of `X-4` any more, and the run answers every other
    question with unknown."""
    snap = before_judging(tabled)
    dropped = apply(snap, edit_delta(snap, "V-5", about=[]))
    return run_from(dropped, Recording(), DROPPED_BUDGET)


def test_an_edited_label_asks_the_questions_of_the_current_ucas_only(
    pay_snapshot_tabled,
):
    snap = judged(pay_snapshot_tabled)
    edited = upstream_answered(
        apply(snap, edit_delta(snap, "CA-1", label="pay_approved_invoice"))
    )
    acquirer = Recording(rejudging(edited))
    final = run_from(edited, acquirer, REJUDGED_BUDGET)
    assert not final.budget_exhausted
    assert len(final.requests) < REJUDGED_BUDGET
    assert [uca.id for uca in current_ucas(final)] == ["UCA-2"]
    assert acquirer.asked[CURRENT] >= 1
    assert HISTORY not in acquirer.asked


def test_a_conflict_resolved_asks_the_questions_of_the_rebuilt_table(
    pay_snapshot_tabled,
):
    snap = judged(pay_snapshot_tabled)
    clashed = apply(
        snap, CandidateDelta(base_rev=snap.rev, claims=(narrower_domain(),))
    )
    (conflict,) = open_conflicts(clashed)
    entry = ResolutionEntry(
        conflict=conflict.id,
        bundle_sha256="0" * 64,
        claims=conflict.claims,
        outcome="keep",
        keep=("CL-4",),
        reason="The narrow domain stands.",
    )
    resolved = upstream_answered(resolve(clashed, (entry,), "Ada", "0" * 64))
    acquirer = Recording(rejudging(resolved))
    final = run_from(resolved, acquirer, REJUDGED_BUDGET)
    assert not final.budget_exhausted
    assert len(final.requests) < REJUDGED_BUDGET
    assert [table.id for table in final.context_tables] == ["CT-1", "CT-2"]
    assert acquirer.asked[f"{PROVIDING}|CA-1|"] >= 1
    assert acquirer.asked[CURRENT] >= 1
    assert HISTORY not in acquirer.asked


@pytest.mark.usefixtures("no_roots")
def test_a_variable_that_leaves_a_vulnerability_is_asked_again_when_it_returns(
    pay_snapshot_tabled,
):
    snap = before_judging(pay_snapshot_tabled)
    dropped = apply(snap, edit_delta(snap, "V-5", about=[]))
    first = Recording()
    ended = run_from(dropped, first, DROPPED_BUDGET)
    assert not ended.budget_exhausted
    assert LOOP_OF_X4 not in first.asked
    assert first.asked[f"{PROVIDING}|CA-1|"] >= 1
    restored = apply(ended, edit_delta(ended, "V-5", about=["X-4"]))
    second = Recording()
    again = run_from(restored, second, RESTORED_BUDGET)
    assert not again.budget_exhausted
    assert second.asked[LOOP_OF_X4] >= 1


ALLOCATING = {"allocate_variables": {"kind": "answer", "subject": "E-2"}}
# The requests the allocating runs make, plus one: the run from the start, then the
# total after an entity changes.
ALLOCATION_BUDGET = 26
REALLOCATION_BUDGET = 29


def allocation_states(snap: Snapshot) -> dict[str, str]:
    """The status of each allocation question, by variable."""
    return {
        q.key.subject: q.status
        for q in snap.questions
        if q.key.action == "allocate_variables"
    }


@pytest.mark.usefixtures("no_roots")
def test_a_variable_the_run_allocates_ends_answered_not_stale(pay_snapshot_allocation):
    final = run_from(pay_snapshot_allocation, Recording(ALLOCATING), ALLOCATION_BUDGET)
    assert not final.budget_exhausted
    assert {v.id: v.subject for v in final.variables} == dict.fromkeys(
        ("X-1", "X-2", "X-3", "X-4"), "E-2"
    )
    assert allocation_states(final) == dict.fromkeys(
        ("X-1", "X-2", "X-3", "X-4"), "answered"
    )


@pytest.mark.usefixtures("no_roots")
def test_an_allocated_variable_is_asked_again_when_an_entity_changes(
    pay_snapshot_allocation,
):
    first = run_from(pay_snapshot_allocation, Recording(ALLOCATING), ALLOCATION_BUDGET)
    edited = apply(first, edit_delta(first, "E-3", name="The bookkeeping clerk"))
    acquirer = Recording(ALLOCATING)
    again = run_from(edited, acquirer, REALLOCATION_BUDGET)
    assert not again.budget_exhausted
    assert [acquirer.asked[f"allocate_variables|{v}|"] for v in ("X-1", "X-4")] == [
        1,
        1,
    ]
    assert set(allocation_states(again).values()) == {"answered"}


@pytest.mark.usefixtures("no_roots")
def test_the_run_status_stays_incomplete_while_only_unenumerated_questions_are_stale(
    pay_snapshot_tabled,
):
    """Pins what `run_status` gives today: it reads question statuses alone, so a
    run that ended inside its budget with nothing left to ask is `incomplete`
    for a stale question of a subject no action enumerates."""
    ended = dropped_run(pay_snapshot_tabled)
    assert not ended.budget_exhausted
    left = [q for q in ended.questions if question_unfinished(q)]
    assert [q.key.text() for q in left] == [LOOP_OF_X4]
    assert [q.status for q in left] == ["stale"]
    spec = by_name("assess_loop_conditions")
    assert left[0].key not in {h.key_of(spec, s) for s in spec.enumerate(ended)}
    assert run_status_of(ended) == "incomplete"
