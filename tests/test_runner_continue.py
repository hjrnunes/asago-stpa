"""A run that a budget stopped continues under caps with room, and stays stopped
under the caps that stopped it.

Live run 26 resolved with higher caps made no request: the saved analysis had
`budget_exhausted` set and `resume` returned at once.
"""

import asyncio
from pathlib import Path

import pytest

from asago_stpa.acquire.replay import ReplayAcquirer
from asago_stpa.model.ledger import Budgets
from asago_stpa.runner import reopened, resume, run, spent_cap
from asago_stpa.testing.cases import load_case

CASE = Path(__file__).parent / "cases" / "payments-sparse"


@pytest.fixture(scope="module")
def stopped():
    loaded = load_case(CASE)
    result = asyncio.run(
        run(
            loaded.input, ReplayAcquirer(CASE / "replay.jsonl"), Budgets(max_requests=1)
        )
    )
    assert result.snapshot.budget_exhausted
    return result.snapshot


def test_the_cap_that_stopped_the_run_is_named_with_what_was_used(stopped):
    text = spent_cap(stopped, Budgets(max_requests=1))
    assert text == "the request cap of 1 is spent (1 made)"


def test_the_same_caps_keep_the_run_stopped_and_make_no_request(stopped):
    same = Budgets(max_requests=1)
    assert reopened(stopped, same) is stopped
    again = asyncio.run(resume(stopped, ReplayAcquirer(CASE / "replay.jsonl"), same))
    assert again.snapshot.budget_exhausted
    assert len(again.snapshot.requests) == 1


def test_a_higher_request_cap_clears_the_exhaustion(stopped):
    assert not reopened(stopped, Budgets(max_requests=2)).budget_exhausted
    assert spent_cap(stopped, Budgets(max_requests=2)) is None


def test_the_token_cap_is_spent_when_the_calls_used_it(stopped):
    used = stopped.requests[0].input_tokens + stopped.requests[0].output_tokens
    spent = stopped.model_copy(
        update={
            "requests": (stopped.requests[0].model_copy(update={"input_tokens": 10}),)
        }
    )
    budgets = Budgets(max_tokens=10)
    assert spent_cap(spent, budgets) == (
        f"the token cap of 10 is spent ({10 + spent.requests[0].output_tokens} used)"
    )
    assert reopened(spent, Budgets(max_tokens=10_000)).budget_exhausted is False
    assert used >= 0


def test_the_pass_cap_is_spent_when_every_pass_ran(stopped):
    passes = stopped.model_copy(update={"pass_index": 3, "pass_open": False})
    assert spent_cap(passes, Budgets(max_passes=3)) == (
        "the pass cap of 3 is spent (3 run)"
    )
    assert reopened(passes, Budgets(max_passes=4)).budget_exhausted is False
    assert reopened(passes, Budgets(max_passes=3)) is passes
