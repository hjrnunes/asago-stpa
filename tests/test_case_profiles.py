"""Recorded cases hold only the placeholder model profile.

A live run names its profile in every reply; a recorded case must not carry that
name, so `case_harness.write_case` renames it before the replay copies it into
the files of the case.
"""

import gzip
import json
from pathlib import Path

import pytest
from case_harness import PLACEHOLDER_PROFILE, case_dirs, neutral_recording

CASES = case_dirs()


def profiles_in(node) -> set[str]:
    """Every value stored under a key that names a model profile."""
    found: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("model_profile", "profile") and isinstance(value, str):
                found.add(value)
            found |= profiles_in(value)
    elif isinstance(node, list):
        for item in node:
            found |= profiles_in(item)
    return found


def test_a_recording_is_renamed_line_by_line():
    raw = b'{"key":"k","content":"x","model_profile":"live-name","usage":{}}\n'
    raw += b'{"key":"j","content":"y","model_profile":null}\n'
    lines = [json.loads(x) for x in neutral_recording(raw).decode().splitlines()]
    assert [line["model_profile"] for line in lines] == [PLACEHOLDER_PROFILE, None]
    assert lines[0]["content"] == "x"


def test_a_neutral_recording_is_unchanged_by_the_rename():
    raw = b'{"key":"k","content":"a\\nb","model_profile":"model-a-prof"}\n'
    assert neutral_recording(raw) == raw


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.name)
def test_a_case_names_no_profile_but_the_placeholder(case: Path):
    base = case / "v2"
    found: set[str] = set()
    for line in (base / "recording.jsonl").read_text().splitlines():
        found |= profiles_in(json.loads(line))
    for name in ("analysis.json", "analysis-resolved.json.gz"):
        path = base / name
        if path.exists():
            data = path.read_bytes()
            data = gzip.decompress(data) if name.endswith(".gz") else data
            found |= profiles_in(json.loads(data))
    assert found == {PLACEHOLDER_PROFILE}
