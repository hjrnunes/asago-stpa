"""The tests that the mutation run leaves out.

A recorded case costs from 25 to 125 seconds to replay, and the mutation run
repeats every test it selects for each mutated function. `pyproject.toml` makes
that run select tests with `-m "not replay_heavy"`. The list below names every
test that carries the marker, so a new replay test cannot join or leave the
marked set without a change to this file.
"""

import tomllib
from pathlib import Path

import case_replays
import pytest

ROOT = Path(__file__).resolve().parents[1]

# A prefix is a test file, or a test of a file that also holds unit tests: the
# command-line tests. A prefix matches its own tests and their parameters.
REPLAY_HEAVY = (
    "tests/cases/test_case_resume.py",
    "tests/cases/test_klarna_degraded.py",
    "tests/cases/test_payments_sparse.py",
    "tests/cases/test_payments_tools.py",
    "tests/conformance/test_offline.py",
    "tests/test_churn.py",
    "tests/test_churn_prolific.py",
    "tests/test_cli.py::test_a_closed_run_prints_no_incomplete_note",
    "tests/test_cli.py::test_a_conflict_blocks_work_until_a_person_resolves_it",
    "tests/test_cli.py::test_a_request_budget_stops_each_case_with_an_honest_status",
    "tests/test_cli.py::test_a_resolved_conflict_is_not_resolved_again",
    "tests/test_cli.py::test_a_run_with_stale_unenumerated_work_reports_incomplete_and_partial",
    "tests/test_cli.py::test_analyse_replays_case",
    "tests/test_cli.py::test_analyse_reproduces_each_recording_byte_stably",
    "tests/test_cli.py::test_default_runs_never_exhaust_a_budget",
    "tests/test_cli.py::test_every_case_bundle_agrees_with_its_snapshot",
    "tests/test_cli.py::test_foreign_stale_and_machine_decisions_are_refused",
    "tests/test_cli.py::test_outputs_carry_no_taxonomy_tag_and_the_out_of_scope_line",
    "tests/test_cli.py::test_questions_runs_and_digests_agree_with_the_registry",
    "tests/test_cli.py::test_replay_only_needs_no_approval_file",
    "tests/test_cli.py::test_replay_pins_the_replay_file_it_used",
    "tests/test_cli.py::test_resolve_keeps_the_budgets_of_the_analysis_and_caps_the_whole_run",
    "tests/test_cli.py::test_resolve_needs_a_person",
    "tests/test_cli.py::test_resolve_overrides_the_pass_cap_of_the_analysis_and_keeps_it_otherwise",
    "tests/test_cli.py::test_resolve_replay_miss_exits_1_and_writes_nothing",
    "tests/test_cli.py::test_resolve_reproduces_the_resolved_recording",
    "tests/test_cli.py::test_the_api_key_appears_nowhere",
    "tests/test_cli.py::test_the_cli_builds_the_input_a_case_was_recorded_with",
)

# The fixtures of the command-line tests that replay a recorded case.
REPLAY_FIXTURES = frozenset({"replayed", "done", "stage_one", "stage_two"})


class Collected:
    """Hold the items that a collection-only run gathers."""

    def __init__(self) -> None:
        self.items: list[pytest.Item] = []

    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        self.items = list(items)


@pytest.fixture(scope="module")
def items() -> list[pytest.Item]:
    collected = Collected()
    args = ["--collect-only", "-q", "-p", "no:cacheprovider", f"--rootdir={ROOT}"]
    code = pytest.main([*args, str(ROOT / "tests")], plugins=[collected])
    assert code == 0
    assert len(collected.items) > 1000
    return collected.items


def covers(prefix: str, node_id: str) -> bool:
    if prefix.endswith(".py"):
        return node_id.startswith(prefix + "::")
    return node_id == prefix or node_id.startswith(prefix + "[")


def marked(item: pytest.Item) -> bool:
    return item.get_closest_marker("replay_heavy") is not None


def test_the_list_is_sorted_and_free_of_repeats():
    assert list(REPLAY_HEAVY) == sorted(set(REPLAY_HEAVY))


def test_the_marked_tests_are_the_listed_tests(items):
    named = {i.nodeid for i in items if any(covers(p, i.nodeid) for p in REPLAY_HEAVY)}
    carrying = {i.nodeid for i in items if marked(i)}
    assert sorted(named - carrying) == [], "listed but unmarked"
    assert sorted(carrying - named) == [], "marked but not listed"


def test_every_listed_prefix_names_a_test(items):
    unused = [p for p in REPLAY_HEAVY if not any(covers(p, i.nodeid) for i in items)]
    assert unused == []


def test_a_test_that_reads_a_shared_replay_carries_the_marker(items):
    unmarked = [
        item.nodeid
        for item in items
        if not marked(item)
        and (
            REPLAY_FIXTURES & set(item.fixturenames)
            or getattr(item.module, "replayed", None) is case_replays.replayed
        )
    ]
    assert unmarked == []


def test_the_mutation_run_leaves_out_the_marked_tests():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]
    assert config["mutmut"]["pytest_add_cli_args_test_selection"] == [
        "tests",
        "-m",
        "not replay_heavy",
    ]
    markers = config["pytest"]["ini_options"]["markers"]
    assert [m for m in markers if m.startswith("replay_heavy:")] != []
