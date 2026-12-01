"""The case harness, on a case built from the fake chain of the CLI test."""

import gzip
import json
from pathlib import Path

import pytest
import test_cli_chain as chain
from case_harness import (
    V2,
    differences,
    expected_files,
    first_prompts,
    gzipped,
    point_resolutions_at,
    replay_case,
    write_case,
)
from helpers import FakeAcquirer

from asago_stpa import cli
from asago_stpa.acquire.replay import Recorder

ANALYSE = [
    "--use-case", str(chain.INPUTS / "use-case.md"),
    "--risks", str(chain.INPUTS / "risks.json"),
    "--tools", str(chain.INPUTS / "tools.json"),
    "--tools-completeness", "complete",
    "--supporting", str(chain.INPUTS / "supporting" / "procedures-note.md"),
]  # fmt: skip


@pytest.fixture
def recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A recording of the fake chain and the resolutions of its one conflict."""
    fake = FakeAcquirer({})
    fake.queues = chain.chain_replies()
    recording = tmp_path / "replies.jsonl"
    monkeypatch.setattr(
        cli, "make_acquirer", lambda args, env: Recorder(fake, recording)
    )
    first = tmp_path / "live-first"
    assert (
        cli.main(["analyse", *ANALYSE, "--replay", "unused", "--out", str(first)]) == 0
    )
    resolutions = chain.decision(first / "analysis.json")
    second = tmp_path / "live-second"
    assert (
        cli.main(
            [
                "resolve",
                "--analysis",
                str(first / "analysis.json"),
                "--resolutions",
                str(resolutions),
                "--person",
                "maria",
                "--replay",
                "unused",
                "--out",
                str(second),
            ]
        )  # fmt: skip
        == 0
    )
    monkeypatch.undo()
    return recording, resolutions


@pytest.fixture
def case(tmp_path: Path, recorded: tuple[Path, Path]) -> Path:
    recording, resolutions = recorded
    folder = tmp_path / "cases" / "chain"
    write_case(folder, recording, ANALYSE, resolutions, tmp_path / "scratch")
    return folder


def test_a_built_case_holds_both_passes_and_the_first_prompts(case: Path):
    names = set(expected_files(case))
    assert {"analysis.json", "report.md", "analysis-resolved.json.gz"} <= names
    assert {"report-resolved.md", "exit.json"} <= names
    assert (
        "prompts/stage1_purpose.txt" in names
        and "prompts/stage5_uca_analysis.txt" in names
    )
    assert json.loads((case / V2 / "exit.json").read_text()) == {
        "analyse": 0,
        "resolve": 0,
    }


def test_a_built_case_replays_to_its_files(case: Path, tmp_path: Path):
    run = replay_case(case, tmp_path / "again")
    assert differences(case, run) == []
    assert run.exits == {"analyse": 0, "resolve": 0}


def test_the_resolutions_of_a_case_name_the_replayed_first_pass(case: Path):
    held = (case / V2 / "resolutions.yaml").read_text()
    assert (
        point_resolutions_at(held, (case / V2 / "analysis.json").read_bytes()) == held
    )


def test_a_changed_expected_file_is_named_with_its_first_difference(
    case: Path, tmp_path: Path
):
    report = case / V2 / "report.md"
    lines = report.read_text().splitlines()
    lines[2] = "a changed line"
    report.write_text("\n".join(lines) + "\n")
    found = differences(case, replay_case(case, tmp_path / "again"))
    assert len(found) == 1 and found[0].startswith("report.md: line 3: expected ")


def test_a_missing_and_an_unexpected_file_are_named(case: Path, tmp_path: Path):
    (case / V2 / "report-resolved.md").unlink()
    (case / V2 / "prompts" / "stage9_none.txt").write_text("x\n")
    (case / V2 / "prompts" / "stage1_purpose.txt").write_text("changed\n")
    found = differences(case, replay_case(case, tmp_path / "again"))
    assert "report-resolved.md: the case does not hold it" in found
    assert "prompts/stage9_none.txt: the replay did not produce it" in found
    assert any(f.startswith("prompts/stage1_purpose.txt: line 1") for f in found)
    assert len(found) == 3


def test_a_changed_prompt_misses_the_recording(case: Path, tmp_path: Path, monkeypatch):
    from asago_stpa.pipeline.prompts import s1

    monkeypatch.setattr(s1, "SYSTEM", s1.SYSTEM + " Changed.")
    run = replay_case(case, tmp_path / "again")
    assert run.exits == {"analyse": 1}
    found = differences(case, run)
    assert "analysis.json: the replay did not produce it" in found
    assert any(f.startswith("exit.json: line 1") for f in found)


def test_gzip_output_does_not_depend_on_the_time():
    assert gzipped(b"same") == gzipped(b"same")
    assert gzip.decompress(gzipped(b"same")) == b"same"


def test_the_first_prompt_of_a_family_is_the_first_attempt_by_request_id():
    from types import SimpleNamespace as R

    requests = [
        R(request_id="f|b|#0", family="f", attempt=0, system="s-b", user="u-b"),
        R(request_id="f|a|#1", family="f", attempt=1, system="s-1", user="u-1"),
        R(request_id="f|a|#0", family="f", attempt=0, system="s-a", user="u-a"),
    ]
    assert first_prompts(requests) == {"f": "## system\ns-a\n\n## user\nu-a\n"}
