"""A prolific model, one that lists more new records on every ask, cannot break the run.

A run against it does not end on its own: no kind merges a reworded copy of a
record, so every answer adds records and every record opens questions. These
tests hold what must stay true while it grows: the run stops at its request
budget, the snapshot stays well formed (unique ids, no question left half done),
and the variant grows the kinds the first steps make. The growth by kind is
measured in `ledger/evidence/record-identity.md`; no test here asks the engine to
merge.
"""

import asyncio
from collections import Counter
from pathlib import Path

import pytest

from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import all_records
from asago_stpa.runner import run
from asago_stpa.testing.cases import load_case
from asago_stpa.testing.churn import VaryingAcquirer
from asago_stpa.testing.prolific import PER_LISTING, ProlificAcquirer, record_counts

pytestmark = [pytest.mark.replay_heavy, pytest.mark.xdist_group(name="churn")]

CASE = load_case(Path(__file__).parent / "cases" / "payments-tools")
REQUESTS = 30
BUDGET = Budgets(max_requests=REQUESTS)
# The kinds the first steps make from a list in a reply.
EARLY_KINDS = ("Stakeholder", "Value", "Loss", "SystemFunction", "Vulnerability")


def _snapshot(model: VaryingAcquirer):
    return asyncio.run(run(CASE.input, model, BUDGET)).snapshot


@pytest.fixture(scope="module")
def steady():
    return _snapshot(VaryingAcquirer(CASE.script, steady=True))


@pytest.fixture(scope="module")
def prolific():
    model = ProlificAcquirer(CASE.script)
    return model, _snapshot(model)


def test_a_run_against_a_prolific_model_stops_at_the_request_budget(prolific):
    _, snap = prolific
    assert snap.budget_exhausted
    assert len(snap.requests) <= REQUESTS


def test_the_snapshot_of_a_prolific_run_holds_no_id_twice(prolific):
    _, snap = prolific
    ids = Counter(record.id for record in all_records(snap))
    assert [i for i, n in ids.items() if n > 1] == []


def test_the_early_kinds_grow_with_the_added_items(steady, prolific):
    _, snap = prolific
    held, grown = record_counts(steady), record_counts(snap)
    assert all(grown[kind] >= held[kind] for kind in EARLY_KINDS)
    assert grown["Vulnerability"] >= held["Vulnerability"] + PER_LISTING


def test_the_acquirer_measures_the_largest_request_of_each_family(prolific):
    model, snap = prolific
    assert len(model.requests) == len(snap.requests)
    assert set(model.largest) == {family for family, _, _ in model.requests}
