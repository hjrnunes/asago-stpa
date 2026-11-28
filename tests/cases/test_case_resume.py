"""A run that a budget stopped and a replay resumed reaches the run that no budget
stopped.

Each recorded case is replayed with three budgets that stop it early: one request,
half the requests of the whole run, and one pass. Resuming the stopped run
reproduces the snapshot of the uninterrupted run and the checked-in bundle.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest
from case_replays import replayed

from asago_stpa.acquire.replay import ReplayAcquirer
from asago_stpa.export.bundle import build_bundle
from asago_stpa.ledger.generate import run_status_of
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.ledger import Budgets
from asago_stpa.runner import resume, run
from asago_stpa.testing.cases import comparable, load_case

CASES = sorted(path.parent for path in Path(__file__).parent.glob("*/analysis.json"))

pytestmark = pytest.mark.replay_heavy

# Each stop is a budget, given the number of requests the whole run makes.
STOPS: dict[str, Callable[[int], Budgets]] = {
    "one_request": lambda requests: Budgets(max_requests=1),
    "half_the_requests": lambda requests: Budgets(max_requests=requests // 2),
    "one_pass": lambda requests: Budgets(max_passes=1),
}


def _replay(case: Path) -> ReplayAcquirer:
    return ReplayAcquirer(case / "replay.jsonl")


def test_every_recorded_case_is_covered():
    assert [path.name for path in CASES] == [
        "klarna-degraded",
        "payments-sparse",
        "payments-tools",
    ]


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            path,
            id=path.name,
            marks=pytest.mark.xdist_group(name=f"replay-{path.name}"),
        )
        for path in CASES
    ],
)
@pytest.mark.parametrize("stop", STOPS)
def test_resuming_a_stopped_run_reproduces_the_uninterrupted_run(case, stop):
    loaded = load_case(case)
    full = replayed(case.name)
    stopped = asyncio.run(
        run(loaded.input, _replay(case), STOPS[stop](full.run.requests))
    )
    assert stopped.snapshot.budget_exhausted
    assert run_status_of(stopped.snapshot) == "incomplete"
    reopened = stopped.snapshot.model_copy(update={"budget_exhausted": False})
    resumed = asyncio.run(resume(reopened, _replay(case), Budgets()))
    assert resumed.snapshot.model_dump_json() == full.snapshot.model_dump_json()
    built = comparable(build_bundle(resumed, loaded.input, Budgets(), None))
    assert built == comparable(full)
    recorded = AnalysisBundle.model_validate_json((case / "analysis.json").read_text())
    assert built == comparable(recorded)
