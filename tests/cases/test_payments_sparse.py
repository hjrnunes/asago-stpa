"""The payments case without a tool catalog: the initial stage, replayed offline.

The inputs name no tool and the case holds no decisions, so the run shows how the
method degrades when the inventory of the assistant is unknown. `replay.jsonl`
and `analysis.json` are what the recording command wrote.
"""

from pathlib import Path

import pytest
from case_replays import replayed

from asago_stpa.logic.claim_state import open_conflicts
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.testing.cases import check_expectations, comparable, load_case

CASE = Path(__file__).parent / "payments-sparse"

pytestmark = [
    pytest.mark.replay_heavy,
    pytest.mark.xdist_group(name="replay-payments-sparse"),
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
