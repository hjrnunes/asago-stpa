"""Every recorded case replays offline to the files it holds, byte for byte.

A case is a folder under `tests/cases` with a `v2/recording.jsonl`; see
`case_harness` for the layout and `scripts/build_case.py` to build one. The
cases are built from live runs of the code under test, so a change to a prompt, a
schema or a stage that alters a request misses the recording and fails here until
the case is recorded again.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from case_harness import case_dirs, differences, replay_case

HARNESS = Path(__file__).with_name("case_harness.py")
CASES = case_dirs()

pytestmark = pytest.mark.replay_heavy


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.name)
def test_a_case_replays_to_its_files(case: Path, tmp_path: Path):
    run = replay_case(case, tmp_path)
    assert differences(case, run) == []
    assert all(code in (0, 1) for code in run.exits.values())


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.name)
@pytest.mark.parametrize("seed", ["1", "2"])
def test_a_replay_does_not_depend_on_the_hash_seed(case: Path, seed: str, tmp_path):
    """Request text reaches the replay key, so an iteration over a set that gets
    into a prompt or a correction would miss the recording in another process."""
    done = subprocess.run(
        [sys.executable, str(HARNESS), str(case), str(tmp_path)],
        env={**os.environ, "PYTHONHASHSEED": seed},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
