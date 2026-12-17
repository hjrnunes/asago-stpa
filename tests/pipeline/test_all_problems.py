"""A rejected reply lists every problem the checks found, up to a cap."""

from types import SimpleNamespace

from helpers import call

from asago_stpa.diagnostics import CORRECTION_LIMIT, corrections_of
from asago_stpa.pipeline.calls import PROBLEM_LIMIT, user_for


def note(count: int):
    return SimpleNamespace(problems=tuple(f"problem {n}" for n in range(1, count + 1)))


def test_the_log_lists_each_problem_numbered():
    assert corrections_of(note(3)) == (
        "c1: problem 1",
        "c2: problem 2",
        "c3: problem 3",
    )


def test_the_log_counts_the_problems_past_the_cap():
    found = corrections_of(note(CORRECTION_LIMIT + 4))
    assert len(found) == CORRECTION_LIMIT + 1
    assert found[-2] == f"c{CORRECTION_LIMIT}: problem {CORRECTION_LIMIT}"
    assert found[-1] == "and 4 more"


def test_a_reply_without_problems_has_no_corrections():
    assert corrections_of(note(0)) == ()


def test_the_correction_prompt_lists_every_problem_up_to_the_cap():
    problems = tuple(f"problem {n}" for n in range(1, PROBLEM_LIMIT + 1))
    text = user_for(call("A"), 1, problems)
    assert all(f"- {p}" in text for p in problems)
    assert "more of the same kinds" not in text


def test_the_correction_prompt_counts_the_problems_past_the_cap():
    problems = tuple(f"problem {n}" for n in range(1, PROBLEM_LIMIT + 4))
    text = user_for(call("A"), 1, problems)
    assert f"- problem {PROBLEM_LIMIT}" in text
    assert f"- problem {PROBLEM_LIMIT + 1}" not in text
    assert "- and 3 more of the same kinds" in text
