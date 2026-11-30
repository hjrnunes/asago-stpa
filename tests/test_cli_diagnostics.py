"""The diagnostics log of a live run, through the command line.

A live run here talks to a fake chat client that follows a script, so no test
reaches a model or a network. The key is built at run time.
"""

import hashlib
import io
import json
import secrets
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import openai
import pytest
import yaml
from acquire.acquire_helpers import status_error

from asago_stpa.cli import main
from asago_stpa.diagnostics import DIAGNOSTICS_FILE

CASE = Path(__file__).parent / "cases" / "payments-sparse"
RESOLVED = Path(__file__).parent / "cases" / "payments-tools"
KEY = "sk-" + secrets.token_hex(12)
EMPTY = '{"children": {}}'
ANALYSE = [
    "--use-case",
    str(CASE / "inputs" / "use-case.md"),
    "--risks",
    str(CASE / "inputs" / "risks.json"),
]


class Client:
    """A chat client that follows a script: an exception is raised and any other
    item is returned as the content of a reply. A call past the end fails."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script[len(self.calls) - 1]
        if isinstance(item, Exception):
            raise item
        return reply(*item) if isinstance(item, tuple) else reply(item)


def reply(content, finish="stop", reasoning=3):
    details = SimpleNamespace(reasoning_tokens=reasoning)
    usage = SimpleNamespace(
        prompt_tokens=21, completion_tokens=8, completion_tokens_details=details
    )
    message = SimpleNamespace(content=content)
    choice = SimpleNamespace(finish_reason=finish, message=message)
    return SimpleNamespace(choices=[choice], usage=usage)


@pytest.fixture
def live(tmp_path, monkeypatch):
    """A function that runs the command live against a script and returns the
    status and the output directory."""
    profiles = tmp_path / "profiles.yaml"
    entry = {"base_url": "http://a.invalid/v1", "model": "model-a", "api_key": KEY}
    profiles.write_text(yaml.safe_dump({"fam-alpha": entry}))

    def go(script, *extra, command="analyse", base=None, out="out", family="fam-alpha"):
        approved = tmp_path / "approved.toml"
        approved.write_text(f'families = ["{family}"]\n')
        client = Client(script)
        monkeypatch.setattr("asago_stpa.acquire.llm.AsyncOpenAI", lambda **kw: client)
        argv = [
            command,
            *(ANALYSE if base is None else base),
            "--out",
            str(tmp_path / out),
            "--profile",
            "fam-alpha",
            "--profiles",
            str(profiles),
            "--approved-profiles",
            str(approved),
            *extra,
        ]
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = main(argv)
        return SimpleNamespace(
            status=status, out=tmp_path / out, client=client, err=stderr.getvalue()
        )

    return go


def lines_of(out: Path) -> list[dict]:
    text = (out / DIAGNOSTICS_FILE).read_text()
    assert text.endswith("\n")
    return [json.loads(line) for line in text.splitlines()]


def test_the_file_is_named_diagnostics_jsonl():
    assert DIAGNOSTICS_FILE == "diagnostics.jsonl"


def test_a_live_run_writes_one_line_for_each_request(live):
    run = live([EMPTY, EMPTY, EMPTY], "--max-requests", "3")
    assert run.status == 0 and len(run.client.calls) == 3
    lines = lines_of(run.out)
    assert len(lines) == 3
    bundle = json.loads((run.out / "analysis.json").read_text())
    recorded = bundle["snapshot"]["requests"]
    assert [line["request_id"] for line in lines] == [r["request_id"] for r in recorded]
    assert [line["outcome"] for line in lines] == [r["outcome"] for r in recorded]


def test_a_line_holds_the_sizes_the_transport_and_the_reasons(live):
    run = live([EMPTY, EMPTY], "--max-requests", "2")
    first = lines_of(run.out)[0]
    sent = run.client.calls[0]["messages"]
    assert first["system_chars"] == len(sent[0]["content"])
    assert first["user_chars"] == len(sent[1]["content"])
    assert (first["input_tokens"], first["output_tokens"]) == (21, 8)
    assert (first["reasoning_tokens"], first["finish_reason"]) == (3, "stop")
    assert (first["acquirer"], first["model_profile"]) == ("llm", "fam-alpha")
    assert first["reply_chars"] == len(EMPTY) and first["transport_retries"] == 0
    assert first["decoded"] is True and first["outcome"] == "partial"
    assert first["corrections"] == ["c1: the reply holds no child 'c1'"]
    assert first["error"] is None and first["pass_index"] == 1
    assert isinstance(first["seconds"], float) and first["seconds"] >= 0


def test_a_reply_cut_at_the_token_cap_shows_its_finish_reason(live):
    run = live([('{"children": {"c1"', "length", 0)], "--max-requests", "1")
    (line,) = lines_of(run.out)
    assert (line["finish_reason"], line["reasoning_tokens"]) == ("length", 0)
    assert line["decoded"] is False and line["outcome"] == "decode_failed"
    assert line["corrections"][0].startswith("c1: the reply was cut off")
    assert "max_completion_tokens" in line


def test_the_key_and_the_prompt_never_reach_the_file(live):
    run = live([EMPTY, EMPTY], "--max-requests", "2")
    text = (run.out / DIAGNOSTICS_FILE).read_text()
    assert KEY not in text and "a.invalid" not in text
    assert run.client.calls[0]["messages"][1]["content"][:80] not in text
    assert KEY not in run.err


def test_a_failed_request_leaves_the_lines_before_it(live):
    boom = openai.OpenAIError("boom " + KEY)
    run = live([EMPTY, EMPTY, boom])
    assert run.status == 1
    lines = lines_of(run.out)
    assert [line["outcome"] for line in lines] == [
        "partial",
        "partial",
        "transport_error",
    ]
    assert lines[2]["error"] == "TransportError" and lines[2]["decoded"] is None
    assert lines[2]["request_id"] not in {
        lines[0]["request_id"],
        lines[1]["request_id"],
    }
    assert KEY not in (run.out / DIAGNOSTICS_FILE).read_text()


def test_a_failed_line_holds_a_note_for_each_try_and_the_count(live):
    errors = [status_error(503, "gateway down " + KEY)] * 4
    run = live([EMPTY, EMPTY, *errors])
    assert run.status == 1
    last = lines_of(run.out)[2]
    assert last["transport_retries"] == 3 and len(last["attempt_errors"]) == 4
    assert last["attempt_errors"][0] == (
        "InternalServerError status=503 code=None: gateway down <secret>"
    )
    assert KEY not in (run.out / DIAGNOSTICS_FILE).read_text()


def test_a_transport_failure_leaves_a_partial_analysis_and_the_stop_reason(live):
    run = live([EMPTY, EMPTY, openai.OpenAIError("boom " + KEY)])
    assert run.status == 1 and "error: model request failed" in run.err
    bundle = json.loads((run.out / "analysis.json").read_text())
    assert bundle["run"]["status"] == "incomplete" and bundle["run"]["requests"] == 2
    report = (run.out / "report.md").read_text()
    assert "**The run stopped early.** model request failed" in report.split("\n")[2]
    assert KEY not in report and KEY not in run.err


def test_a_context_length_400_names_the_window_in_the_error_and_the_report(live):
    message = "maximum context length is 29696 tokens, request has 40000"
    run = live([status_error(400, message)])
    assert run.status == 1
    assert "larger than the model's context window" in run.err
    assert message not in run.err
    bundle = json.loads((run.out / "analysis.json").read_text())
    assert bundle["run"]["status"] == "incomplete" and bundle["run"]["requests"] == 0
    assert (
        "larger than the model's context window" in (run.out / "report.md").read_text()
    )


def test_a_run_that_fails_before_its_first_request_leaves_no_directory(live):
    run = live([EMPTY], family="fam-beta")
    assert run.status == 2 and "not approved" in run.err
    assert not run.out.exists() and run.client.calls == []


def test_a_new_run_replaces_the_file_of_an_earlier_one(live, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / DIAGNOSTICS_FILE).write_text('{"old":1}\n{"old":2}\n')
    run = live([EMPTY], "--max-requests", "1")
    lines = lines_of(run.out)
    assert len(lines) == 1 and "old" not in lines[0]


def test_a_replay_run_with_a_profile_logs_the_requests_it_answers(live):
    replay = ["--replay", str(CASE / "replay.jsonl")]
    run = live([], "--max-requests", "1", *replay)
    assert run.status == 0 and run.client.calls == []
    (line,) = lines_of(run.out)
    recorded = json.loads((run.out / "analysis.json").read_text())
    assert line["request_id"] == recorded["snapshot"]["requests"][0]["request_id"]


def test_a_replay_run_without_a_profile_writes_no_log(tmp_path):
    out = tmp_path / "out"
    argv = [
        "analyse",
        *ANALYSE,
        "--out",
        str(out),
        "--replay",
        str(CASE / "replay.jsonl"),
        "--max-requests",
        "1",
    ]
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        assert main(argv) == 0
    assert sorted(p.name for p in out.iterdir()) == ["analysis.json", "report.md"]


def test_a_replay_run_into_a_directory_with_a_log_leaves_the_log(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / DIAGNOSTICS_FILE).write_text("kept\n")
    argv = ["analyse", *ANALYSE, "--out", str(out)]
    argv += ["--replay", str(CASE / "replay.jsonl"), "--max-requests", "1"]
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        assert main(argv) == 0
    assert (out / DIAGNOSTICS_FILE).read_text() == "kept\n"


def test_validate_schema_and_method_write_no_log(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for argv in (["schema"], ["method"], ["validate", str(CASE / "analysis.json")]):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            main(argv)
    assert list(tmp_path.iterdir()) == []


def stamped(tmp_path: Path) -> Path:
    digest = hashlib.sha256((RESOLVED / "analysis.json").read_bytes()).hexdigest()
    entries = yaml.safe_load((RESOLVED / "resolutions.yaml").read_text())
    path = tmp_path / "resolutions.yaml"
    path.write_text(
        yaml.safe_dump([{**entry, "bundle_sha256": digest} for entry in entries])
    )
    return path


def test_resolve_adds_its_lines_after_those_of_the_run_it_continues(live, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / DIAGNOSTICS_FILE).write_text('{"earlier":1}\n')
    base = [
        "--analysis",
        str(RESOLVED / "analysis.json"),
        "--resolutions",
        str(stamped(tmp_path)),
        "--person",
        "case-reviewer",
    ]
    run = live([openai.OpenAIError("down")], command="resolve", base=base)
    assert run.status == 1
    text = (run.out / DIAGNOSTICS_FILE).read_text().splitlines()
    assert text[0] == '{"earlier":1}' and len(text) == 2
    assert json.loads(text[1])["outcome"] == "transport_error"
