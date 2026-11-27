"""The payments case with a tool catalog: both stages, replayed offline.

The case holds the inputs, the script that answers the run, the labels that name
records, the expectations of each stage and the decision that settles the claim
conflict of the initial stage. `replay.jsonl`, `analysis.json` and
`analysis-resolved.json` are what the recording command wrote.
"""

from pathlib import Path

import pytest
from case_replays import replayed

from asago_stpa.logic.claim_state import open_conflicts
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.testing.cases import check_expectations, comparable, load_case

CASE = Path(__file__).parent / "payments-tools"

pytestmark = [
    pytest.mark.replay_heavy,
    pytest.mark.xdist_group(name="replay-payments-tools"),
]


def test_initial_stage_expectations():
    bundle = replayed(CASE.name, "initial")
    assert check_expectations(bundle, load_case(CASE), "initial") == ()
    assert bundle.handoff.status == "partial" and bundle.snapshot.claim_conflicts


def test_resolved_stage_expectations():
    bundle = replayed(CASE.name, "resolved")
    assert check_expectations(bundle, load_case(CASE), "resolved") == ()
    assert not open_conflicts(bundle.snapshot)
    assert bundle.handoff.status == "complete"


def test_replay_reproduces_recordings_byte_for_byte():
    recorded = AnalysisBundle.model_validate_json((CASE / "analysis.json").read_text())
    assert comparable(replayed(CASE.name, "initial")) == comparable(recorded)
    resolved = AnalysisBundle.model_validate_json(
        (CASE / "analysis-resolved.json").read_text()
    )
    assert comparable(replayed(CASE.name, "resolved")) == comparable(resolved)
