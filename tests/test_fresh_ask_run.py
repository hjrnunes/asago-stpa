"""A run gives a question that invalid replies hold one fresh ask.

The ask comes in a last pass, when the run would end otherwise, and carries no
correction and no earlier reply. A question that fails it ends as before. Every
run here asks the four risk questions, and a flaky model fails the questions it
is told to for a number of asks (see `FlakyAcquirer`).
"""

import asyncio
from functools import cache

import pytest
from fresh_ask_helpers import RELATE, FlakyAcquirer
from runner_helpers import RISK_IDS, payments_run_input

import asago_stpa.runner as runner
from asago_stpa.ledger.generate import held_questions, run_status_of
from asago_stpa.model.ledger import Budgets, Question
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.runner import RunResult, next_pass, resume, run
from asago_stpa.testing.scripted import ScriptedAcquirer

pytestmark = pytest.mark.usefixtures("no_roots")

FIRST, SECOND = RISK_IDS[:2]
# A correction of the engine names the handle a reply leaves undeclared.
CORRECTION = "does not declare"
# The asks of a chain: the first one and the two corrections.
CHAIN = 3
MARK = Budgets().max_corrections + 1


def go(acq: FlakyAcquirer, **budgets: int) -> RunResult:
    return asyncio.run(run(payments_run_input(), acq, Budgets(**budgets)))


def relate(snap: Snapshot) -> dict[str, Question]:
    return {q.key.subject: q for q in snap.questions if q.key.action == RELATE}


def relate_requests(snap: Snapshot) -> list[tuple[str, ...]]:
    """The subjects of each request that asked a risk question, in order."""
    return [
        tuple(k.subject for k in r.children)
        for r in snap.requests
        if any(k.action == RELATE for k in r.children)
    ]


def asked_actions(snap: Snapshot) -> set[str]:
    return {key.action for r in snap.requests for key in r.children}


def without_fresh_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    """The runner as it was: a run ends when a pass would add and ask nothing."""
    monkeypatch.setattr(runner, "reopen_for_fresh_ask", lambda snap, budgets: snap)


# One question fails its chain, then answers its fresh ask.


@cache
def _recovered() -> tuple[FlakyAcquirer, RunResult]:
    acq = FlakyAcquirer({FIRST: CHAIN})
    return acq, go(acq)


def test_a_held_question_is_asked_once_more_and_answers():
    acq, res = _recovered()
    assert acq.asks[FIRST] == CHAIN + 1
    assert relate(res.snapshot)[FIRST].status == "answered"
    assert held_questions(res.snapshot) == ()
    assert run_status_of(res.snapshot) == "closed_with_unknowns"
    assert not res.snapshot.budget_exhausted


def test_the_fresh_ask_comes_alone_after_the_other_work_is_done():
    _, res = _recovered()
    snap = res.snapshot
    assert relate_requests(snap)[:4] == [tuple(RISK_IDS), (FIRST,), (FIRST,), (FIRST,)]
    fresh = [i for i, r in enumerate(snap.requests) if r.attempt == MARK]
    assert len(fresh) == 1 and snap.requests[fresh[0]].children[0].subject == FIRST
    reads = [i for i, r in enumerate(snap.requests) if r.family == "read_sources"]
    assert max(reads) < fresh[0]


def test_the_fresh_ask_carries_no_correction_and_no_earlier_reply():
    acq, _ = _recovered()
    singles = [c for c in acq.calls if [i.key.subject for i in c.child_info] == [FIRST]]
    assert len(singles) == CHAIN
    assert [CORRECTION in c.user for c in singles] == [True, True, False]
    fresh = singles[-1].user
    for handle in ("n1", "n2", "n3"):
        assert f"names {handle}" not in fresh


def test_the_answer_lets_the_actions_that_need_it_go_on():
    _, res = _recovered()
    assert "identify_vulnerabilities" in asked_actions(res.snapshot)
    assert res.snapshot.pass_index == 5


def test_an_answered_fresh_ask_keeps_its_mark():
    _, res = _recovered()
    assert relate(res.snapshot)[FIRST].attempts == MARK
    assert relate(res.snapshot)[SECOND].attempts == 0


# The fresh ask fails too.


@cache
def _failed() -> tuple[FlakyAcquirer, RunResult]:
    acq = FlakyAcquirer({FIRST: 99})
    return acq, go(acq)


def test_a_question_that_fails_its_fresh_ask_ends_unknown_and_holds_as_before():
    _, res = _failed()
    held = relate(res.snapshot)[FIRST]
    assert held.status == "unknown"
    assert (held.reason or "").startswith("invalid_after_corrections:")
    assert held.attempts == MARK
    assert held_questions(res.snapshot) == (held,)
    assert run_status_of(res.snapshot) == "incomplete"
    assert not res.snapshot.budget_exhausted
    assert "identify_vulnerabilities" not in asked_actions(res.snapshot)


def test_no_third_ask_follows_a_failed_fresh_ask():
    acq, res = _failed()
    assert acq.asks[FIRST] == CHAIN + 1
    assert len(relate_requests(res.snapshot)) == CHAIN + 1
    assert next_pass(res.snapshot, Budgets()) is None


def test_a_failed_fresh_ask_costs_one_request(monkeypatch):
    fresh = _failed()[1].snapshot
    without_fresh_asks(monkeypatch)
    plain = go(FlakyAcquirer({FIRST: 99})).snapshot
    assert len(plain.requests) == 7
    assert len(fresh.requests) == 8
    assert relate(plain)[FIRST].attempts == MARK - 1


def test_a_run_that_ended_held_does_not_ask_again_when_resumed():
    _, res = _failed()
    acq = FlakyAcquirer({})
    again = asyncio.run(resume(res.snapshot, acq, Budgets()))
    assert acq.calls == []
    assert again.snapshot.model_dump_json() == res.snapshot.model_dump_json()


# An identical failure is eligible too.


def test_a_question_that_ended_on_an_identical_failure_gets_its_fresh_ask(
    monkeypatch,
):
    with monkeypatch.context() as patch:
        without_fresh_asks(patch)
        before = go(FlakyAcquirer({FIRST: CHAIN}, vary=False)).snapshot
    assert relate(before)[FIRST].reason == "identical_failure"
    acq = FlakyAcquirer({FIRST: CHAIN}, vary=False)
    snap = go(acq).snapshot
    assert acq.asks[FIRST] == CHAIN + 1
    assert relate(snap)[FIRST].status == "answered"
    assert held_questions(snap) == ()


def test_an_identical_failure_that_repeats_is_held_after_one_fresh_ask():
    acq = FlakyAcquirer({FIRST: 99}, vary=False)
    snap = go(acq).snapshot
    held = relate(snap)[FIRST]
    assert acq.asks[FIRST] == CHAIN + 1
    assert (held.status, held.reason, held.attempts) == (
        "unknown",
        "identical_failure",
        MARK,
    )
    assert held_questions(snap) == (held,)


# Bounds.


def test_a_correction_bound_of_zero_gives_no_fresh_ask():
    acq = FlakyAcquirer({FIRST: 99})
    snap = go(acq, max_corrections=0).snapshot
    assert acq.asks[FIRST] == 1
    held = relate(snap)[FIRST]
    assert (held.status, held.attempts) == ("unknown", 0)
    assert run_status_of(snap) == "incomplete"


def test_a_correction_bound_of_one_marks_the_fresh_ask_with_two():
    acq = FlakyAcquirer({FIRST: 2})
    snap = go(acq, max_corrections=1).snapshot
    assert acq.asks[FIRST] == 3
    assert (relate(snap)[FIRST].status, relate(snap)[FIRST].attempts) == (
        "answered",
        2,
    )


@pytest.mark.parametrize("cap", [5, 6])
def test_a_run_the_request_budget_stopped_gets_no_fresh_ask(cap):
    acq = FlakyAcquirer({FIRST: CHAIN})
    snap = go(acq, max_requests=cap).snapshot
    held = relate(snap)[FIRST]
    assert snap.budget_exhausted and len(snap.requests) == cap
    assert (held.status, held.attempts) == ("unknown", MARK - 1)
    assert acq.asks[FIRST] == CHAIN


def test_a_run_that_spent_every_request_on_its_chain_gets_no_fresh_ask():
    acq = FlakyAcquirer({FIRST: CHAIN})
    snap = go(acq, max_requests=7).snapshot
    assert acq.asks[FIRST] == CHAIN and len(snap.requests) == 7
    assert held_questions(snap) == (relate(snap)[FIRST],)
    assert run_status_of(snap) == "incomplete"


def test_one_request_left_is_enough_for_the_fresh_ask():
    acq = FlakyAcquirer({FIRST: CHAIN})
    snap = go(acq, max_requests=8).snapshot
    assert acq.asks[FIRST] == CHAIN + 1
    assert relate(snap)[FIRST].status == "answered"
    assert snap.budget_exhausted


@pytest.fixture
def ended_held(monkeypatch) -> Snapshot:
    """The snapshot of a run that ended held, as the runner left it before the
    fresh ask."""
    with monkeypatch.context() as patch:
        without_fresh_asks(patch)
        snap = go(FlakyAcquirer({FIRST: CHAIN})).snapshot
    assert held_questions(snap) != ()
    return snap


def test_a_run_with_no_pass_left_gets_no_fresh_ask_and_is_stopped(ended_held):
    acq = FlakyAcquirer({FIRST: CHAIN})
    res = asyncio.run(
        resume(ended_held, acq, Budgets(max_passes=ended_held.pass_index))
    )
    assert acq.calls == []
    assert res.snapshot.budget_exhausted
    assert relate(res.snapshot)[FIRST].status == "unknown"


def test_a_run_with_one_pass_left_gets_the_fresh_ask(ended_held):
    acq = FlakyAcquirer({FIRST: CHAIN})
    acq.asks[FIRST] = CHAIN
    budgets = Budgets(max_passes=ended_held.pass_index + 1)
    res = asyncio.run(resume(ended_held, acq, budgets))
    assert acq.asks[FIRST] == CHAIN + 1
    assert relate(res.snapshot)[FIRST].status == "answered"
    assert res.snapshot.pass_index == ended_held.pass_index + 1


# Several held questions share the pass.


def test_every_held_question_is_asked_again_in_one_request():
    acq = FlakyAcquirer({"*": CHAIN})
    snap = go(acq).snapshot
    assert [acq.asks[s] for s in RISK_IDS] == [CHAIN + 1] * 4
    assert relate_requests(snap) == [tuple(RISK_IDS)] * (CHAIN + 1)
    assert held_questions(snap) == ()
    assert {q.attempts for q in relate(snap).values()} == {MARK}


def test_the_questions_that_fail_the_fresh_ask_stay_held_and_the_rest_answer():
    acq = FlakyAcquirer({FIRST: CHAIN, SECOND: 99})
    snap = go(acq).snapshot
    assert [q.key.subject for q in held_questions(snap)] == [SECOND]
    assert relate(snap)[FIRST].status == "answered"
    assert acq.asks[SECOND] == CHAIN + 1


# A run with no invalid unknown is as it was.


def test_a_run_with_no_invalid_unknown_is_as_it_was(monkeypatch):
    new = asyncio.run(run(payments_run_input(), ScriptedAcquirer(()), Budgets()))
    without_fresh_asks(monkeypatch)
    old = asyncio.run(run(payments_run_input(), ScriptedAcquirer(()), Budgets()))
    assert new.snapshot.model_dump_json() == old.snapshot.model_dump_json()
    assert all(q.attempts <= MARK - 1 for q in new.snapshot.questions)
    assert next_pass(new.snapshot, Budgets()) is None
