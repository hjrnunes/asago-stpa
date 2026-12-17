"""The provider-call log: records of the text of each request, the writer and the
wiring of the command line. No test reaches a network."""

import argparse
import json
from pathlib import Path

import pytest

from asago_stpa import cli
from asago_stpa.acquire.protocol import (
    CallInfo,
    RenderedRequest,
    Submission,
    TransportError,
    TransportInfo,
    Usage,
)
from asago_stpa.diagnostics import TimedAcquirer
from asago_stpa.pipeline.stage import RequestNote
from asago_stpa.provider_calls import (
    PROVIDER_CALLS_FILE,
    RECORD_KIND,
    ProviderCallRecord,
    ProviderCallWriter,
    line_count,
    open_provider_call_log,
    record_of,
    request_digest,
    serialize_record,
)

INPUTS = Path(__file__).parent / "cases" / "payments-tools" / "inputs"
STAMP = "2026-01-02T03:04:05.678+00:00"


def rendered(system: str = "sys \u00e9", user: str = "usr") -> RenderedRequest:
    return RenderedRequest(
        request_id="rid-1",
        family="stage1_purpose",
        children=("stage1_purpose|doc-use-case|",),
        child_info=(),
        alias_labels=(),
        system=system,
        user=user,
        reply_schema={},
        prompt_hash="p",
        schema_hash="s",
        alias_hash="a",
        base_rev=0,
        attempt=1,
    )


def submission(content: str = '{"a":1}', **detail) -> Submission:
    return Submission(
        request_id="rid-1",
        content=content,
        acquirer="llm",
        model_profile="model-a",
        usage=Usage(input_tokens=11, output_tokens=7),
        transport_retries=2,
        detail=TransportInfo(
            finish_reason="stop", reasoning_tokens=3, max_completion_tokens=99, **detail
        ),
    )


def note(outcome: str = "applied", **over) -> RequestNote:
    values = {"request": rendered(), "outcome": outcome, "submission": submission()}
    return RequestNote(**(values | over))


def record(n: RequestNote, sequence: int = 0) -> ProviderCallRecord:
    return record_of(n, sequence=sequence, timestamp=STAMP, seconds=1.23456)


def test_an_applied_request_keeps_the_verbatim_text():
    r = record(note())
    assert r.kind == RECORD_KIND == "provider-call-record-v1"
    assert [(m.role, m.content) for m in r.request.messages] == [
        ("system", "sys \u00e9"),
        ("user", "usr"),
    ]
    assert r.request.model_profile == "model-a"
    assert r.request.max_completion_tokens == 99
    assert r.identity.request_id == "rid-1"
    assert r.identity.attempt == 1 and r.identity.pass_index == 0
    assert r.identity.children == ("stage1_purpose|doc-use-case|",)
    assert r.outcome == "applied" and r.error is None and r.corrections == ()
    assert r.response is not None
    assert r.response.content == '{"a":1}'
    assert (r.response.input_tokens, r.response.output_tokens) == (11, 7)
    assert r.response.reasoning_tokens == 3 and r.response.transport_retries == 2
    assert r.response.finish_reason == "stop" and r.response.acquirer == "llm"
    assert (r.timestamp, r.seconds, r.sequence) == (STAMP, 1.235, 0)


def test_a_rejected_reply_is_decode_failed_with_its_corrections():
    r = record(note("rejected", problems=("value: missing",)))
    assert r.outcome == "decode_failed"
    assert r.corrections == ("c1: value: missing",)
    assert r.response is not None


def test_a_reply_with_many_problems_is_cut_as_in_the_diagnostics_log():
    problems = tuple(f"p{n}" for n in range(12))
    r = record(note("rejected", problems=problems))
    assert len(r.corrections) == 11 and r.corrections[-1] == "and 2 more"


def test_a_transport_failure_has_no_response_and_only_the_class_name():
    failure = TransportError("secret-key-xyz leaked", attempts=3)
    r = record(note("failed", submission=None, failure=failure))
    assert r.outcome == "transport_error"
    assert r.response is None
    assert r.error == "TransportError"
    assert r.request.model_profile is None
    assert "secret-key-xyz" not in serialize_record(r)


def test_a_two_step_reply_lists_its_calls():
    call = CallInfo(call="reason", request_id="rid-1#reason", output_tokens=5)
    r = record(note(submission=submission(calls=(call,))))
    assert r.response is not None and r.response.calls == (call,)


def test_the_digest_is_stable_and_depends_on_each_message():
    assert request_digest("a", "b") == request_digest("a", "b")
    assert len(request_digest("a", "b")) == 64
    assert request_digest("a", "b") != request_digest("a", "c")
    assert request_digest("a", "b") != request_digest("b", "a")
    assert record(note()).request_sha256 == request_digest("sys \u00e9", "usr")


def test_a_line_round_trips_and_is_canonical_ascii():
    r = record(note("rejected", problems=("x",)))
    line = serialize_record(r)
    assert "\n" not in line and line.isascii()
    assert ProviderCallRecord.model_validate_json(line) == r
    assert line == serialize_record(record(note("rejected", problems=("x",))))
    keys = list(json.loads(line))
    assert keys == sorted(keys)


def test_a_record_has_no_field_for_a_key_or_an_endpoint():
    fields = json.loads(serialize_record(record(note())))

    def names(value: object) -> set[str]:
        if isinstance(value, dict):
            return set(value) | {n for v in value.values() for n in names(v)}
        if isinstance(value, list):
            return {n for v in value for n in names(v)}
        return set()

    found = names(fields)
    assert not {n for n in found if "key" in n or "url" in n or "endpoint" in n}
    assert not {n for n in found if "header" in n or "auth" in n}


def timer() -> TimedAcquirer:
    stub = TimedAcquirer(object())  # type: ignore[arg-type]
    stub.seconds = 0.5
    return stub


def test_the_writer_numbers_and_stamps_each_line(tmp_path):
    path = tmp_path / "out" / PROVIDER_CALLS_FILE
    writer = ProviderCallWriter(path, timer(), clock=lambda: STAMP)
    assert not path.exists()
    writer(note())
    writer(note())
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert [x["sequence"] for x in lines] == [0, 1]
    assert {x["timestamp"] for x in lines} == {STAMP}
    assert lines[0]["seconds"] == 0.5


def test_replace_removes_the_old_file_and_append_continues_it(tmp_path):
    path = tmp_path / PROVIDER_CALLS_FILE
    path.write_text('{"old":1}\n{"old":2}\n')
    fresh = open_provider_call_log(path, timer(), append=False)
    assert not path.exists()
    fresh(note())
    assert line_count(path) == 1
    more = open_provider_call_log(path, timer(), append=True)
    more(note())
    sequences = [json.loads(x)["sequence"] for x in path.read_text().splitlines()]
    assert sequences == [0, 1]


def test_line_count_of_a_missing_file_is_zero(tmp_path):
    assert line_count(tmp_path / "none") == 0


def options(out: Path, profile: str | None) -> argparse.Namespace:
    return argparse.Namespace(out=out, profile=profile)


def test_a_replay_only_run_writes_neither_log(tmp_path):
    acquirer = object()
    got, observer = cli.observed(options(tmp_path, None), acquirer, replace=True)  # type: ignore[arg-type]
    assert got is acquirer and observer is None
    assert list(tmp_path.iterdir()) == []


def test_a_live_run_writes_both_logs_and_resolve_appends(tmp_path):
    _, first = cli.observed(options(tmp_path, "alpha-1"), object(), replace=True)  # type: ignore[arg-type]
    assert first is not None
    first(note())
    _, second = cli.observed(options(tmp_path, "alpha-1"), object(), replace=False)  # type: ignore[arg-type]
    assert second is not None
    second(note())
    assert line_count(tmp_path / "diagnostics.jsonl") == 2
    sequences = [
        json.loads(x)["sequence"]
        for x in (tmp_path / PROVIDER_CALLS_FILE).read_text().splitlines()
    ]
    assert sequences == [0, 1]
    _, third = cli.observed(options(tmp_path, "alpha-1"), object(), replace=True)  # type: ignore[arg-type]
    assert third is not None and not (tmp_path / PROVIDER_CALLS_FILE).exists()
    assert not (tmp_path / "diagnostics.jsonl").exists()


class Failing:
    async def acquire(self, request: RenderedRequest) -> Submission:
        raise TransportError("gateway down", attempts=2)


def run_analyse(out: Path, extra: list[str]) -> int:
    return cli.main(
        [
            "analyse",
            "--use-case", str(INPUTS / "use-case.md"),
            "--risks", str(INPUTS / "risks.json"),
            "--out", str(out),
            *extra,
        ]
    )  # fmt: skip


def test_the_command_writes_the_log_next_to_the_diagnostics(
    tmp_path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(cli, "make_acquirer", lambda args, env: Failing())
    out = tmp_path / "out"
    code = run_analyse(out, ["--profile", "alpha-1", "--profiles", "unused.yaml"])
    assert code == 1
    (line,) = (out / PROVIDER_CALLS_FILE).read_text().splitlines()
    parsed = json.loads(line)
    assert parsed["outcome"] == "transport_error" and parsed["response"] is None
    assert parsed["error"] == "TransportError"
    assert parsed["request"]["messages"][0]["role"] == "system"
    assert "gateway down" not in line
    diagnostics = (out / "diagnostics.jsonl").read_text().splitlines()
    assert json.loads(diagnostics[0])["request_id"] == parsed["identity"]["request_id"]


def test_a_replay_only_command_leaves_no_log(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "make_acquirer", lambda args, env: Failing())
    out = tmp_path / "out"
    run_analyse(out, ["--replay", "unused.jsonl"])
    assert not (out / PROVIDER_CALLS_FILE).exists()
    assert not (out / "diagnostics.jsonl").exists()
