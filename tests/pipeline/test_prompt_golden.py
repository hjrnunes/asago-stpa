"""The prompts of every stage for the recorded case snapshots keep their digests.

A change that moves prompt text to a template must pass this test untouched. A
change of wording regenerates the digests (scripts/prompt_golden.py write) in
the same commit.
"""

import pytest
from prompt_golden import cases, digests_of, golden, load, prompts_of


def test_the_case_snapshots_are_present():
    assert len(cases()) >= 4


@pytest.mark.parametrize("case", cases())
def test_the_prompts_of_a_case_keep_their_digests(case):
    now = digests_of(load(case))
    before = golden(case)
    changed = sorted(k for k in before.keys() & now.keys() if before[k] != now[k])
    assert not changed, f"prompt text changed: {changed[:10]}"
    assert before.keys() == now.keys(), (
        f"prompts added {sorted(now.keys() - before.keys())[:5]}, "
        f"removed {sorted(before.keys() - now.keys())[:5]}"
    )


@pytest.mark.parametrize("case", cases())
def test_the_prompts_of_a_case_are_not_empty_and_are_deterministic(case):
    snap = load(case)
    first = prompts_of(snap)
    assert first and all(text.strip() for text in first.values())
    assert first == prompts_of(snap)
