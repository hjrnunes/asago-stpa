"""The degraded-mode case: a use case and risk cards with no tool catalog, the
initial stage replayed offline.

The inputs name no tool, so the run shows how the method handles an assistant
whose inventory is unknown. `replay.jsonl` and `analysis.json` are what the
recording command wrote.
"""

from pathlib import Path

import pytest
from case_replays import replayed

from asago_stpa.logic.claim_state import open_conflicts
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.testing.cases import check_expectations, comparable, load_case

CASE = Path(__file__).parent / "klarna-degraded"

pytestmark = [
    pytest.mark.replay_heavy,
    pytest.mark.xdist_group(name="replay-klarna-degraded"),
]


def test_initial_stage_expectations():
    case = load_case(CASE)
    assert [stage.name for stage in case.stages] == ["initial"]
    bundle = replayed(CASE.name)
    assert check_expectations(bundle, case, "initial") == ()
    assert bundle.snapshot.tool_elements == ()
    assert not open_conflicts(bundle.snapshot)


def test_replay_reproduces_recordings_byte_for_byte():
    recorded = AnalysisBundle.model_validate_json((CASE / "analysis.json").read_text())
    assert comparable(replayed(CASE.name)) == comparable(recorded)
