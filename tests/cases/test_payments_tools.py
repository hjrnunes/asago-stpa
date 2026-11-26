"""The payments case with a tool catalog: its initial stage, replayed offline.

The case holds the inputs, the script that answers the run, the labels that name
records and the expectations of each stage. `replay.jsonl` and `analysis.json`
are what the recording command wrote.
"""

from pathlib import Path

from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.testing.cases import (
    check_expectations,
    comparable,
    load_case,
    replay_case,
)

CASE = Path(__file__).parent / "payments-tools"


def test_initial_stage_expectations():
    bundle = replay_case(CASE, "initial")
    assert check_expectations(bundle, load_case(CASE), "initial") == ()
    assert bundle.handoff.status == "partial" and bundle.snapshot.claim_conflicts


def test_replay_reproduces_recordings_byte_for_byte():
    recorded = AnalysisBundle.model_validate_json((CASE / "analysis.json").read_text())
    assert comparable(replay_case(CASE, "initial")) == comparable(recorded)
