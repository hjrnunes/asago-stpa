"""The two-step reply mode: its calls, accounting, recording, replay and approval."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from acquire_helpers import (
    FakeAcquirer,
    ScriptedClient,
    completion,
    connection_error,
    profile_entry,
    write_profiles,
)

from asago_stpa.acquire.approval import ApprovalError, load_approvals, require_two_step
from asago_stpa.acquire.llm import (
    LlmAcquirer,
    ModelProfile,
    ProfileError,
    apply_mode,
    load_profile,
    request_kwargs,
)
from asago_stpa.acquire.protocol import (
    Acquirer,
    RenderedRequest,
    Submission,
    TransportError,
    Usage,
)
from asago_stpa.acquire.replay import Recorder, ReplayAcquirer, ReplayMiss, replay_key
from asago_stpa.acquire.twostep import (
    EXTRACT_SYSTEM,
    TwoStepAcquirer,
    extract_request,
    reason_request,
)
from asago_stpa.diagnostics import RequestEvent, event_line, failed_event

TWO = {"structured_mode": "reason_then_extract"}


def one(tmp_path, **fields) -> ModelProfile:
    path = write_profiles(tmp_path / "p.yaml", {"x": profile_entry(**fields)})
    return load_profile(path, "x")


async def no_sleep(_):
    return None


def build(tmp_path, client, **fields) -> Acquirer:
    profile = one(tmp_path, **{**TWO, **fields})
    inner = LlmAcquirer(profile, ("x",), client=client, sleep=no_sleep, two_step=("x",))
    return apply_mode(profile, inner)


def run(acquirer, request) -> Submission:
    return asyncio.run(acquirer.acquire(request))


# The profile setting.


def test_the_mode_defaults_to_single_and_takes_both_values(tmp_path):
    assert one(tmp_path).structured_mode == "single"
    assert one(tmp_path, **TWO).structured_mode == "reason_then_extract"
    assert one(tmp_path, structured_mode="single").structured_mode == "single"


@pytest.mark.parametrize("value", ["both", "", 1, True])
def test_another_mode_is_named_not_shown(tmp_path, value):
    with pytest.raises(ProfileError) as error:
        one(tmp_path, structured_mode=value)
    assert error.value.field == "structured_mode"


def test_a_plain_call_sends_no_schema(tmp_path):
    profile = one(tmp_path)
    plain = request_kwargs(profile, "s", "u", {}, "R", plain=True)
    strict = request_kwargs(profile, "s", "u", {}, "R")
    assert "response_format" not in plain
    assert strict["response_format"]["json_schema"]["name"] == "R"
    assert {k: v for k, v in strict.items() if k != "response_format"} == plain


def test_single_mode_leaves_the_acquirer_as_it_is(tmp_path):
    fake = FakeAcquirer("{}")
    assert apply_mode(one(tmp_path), fake) is fake
    assert isinstance(apply_mode(one(tmp_path, **TWO), fake), TwoStepAcquirer)


# The two requests.


def test_the_calls_have_their_own_identity(rendered):
    reason = reason_request(rendered)
    extract = extract_request(rendered, "analysis")
    keys = {replay_key(r) for r in (rendered, reason, extract)}
    assert len(keys) == 3
    assert reason.reply_format == "text" and reason.reply_schema == {}
    assert extract.reply_format == "json_schema"
    assert extract.reply_schema == rendered.reply_schema
    assert extract.schema_hash == rendered.schema_hash
    assert reason.schema_hash != rendered.schema_hash
    assert reason.request_id == rendered.request_id + "#reason"
    assert extract.request_id == rendered.request_id + "#extract"
    assert reason.children == extract.children == rendered.children
    assert reason.base_rev == extract.base_rev == rendered.base_rev


def test_the_reason_prompt_keeps_the_task_and_names_the_schema(rendered):
    reason = reason_request(rendered)
    assert reason.system.startswith(rendered.system)
    assert reason.user.startswith(rendered.user)
    assert json.dumps(rendered.reply_schema, sort_keys=True, separators=(",", ":")) in (
        reason.user
    )


def test_the_extract_prompt_is_compact_and_holds_the_analysis(rendered):
    extract = extract_request(rendered, "the analysis text")
    assert extract.system == EXTRACT_SYSTEM
    assert extract.user.endswith("the analysis text")
    assert rendered.user not in extract.user
    other = extract_request(rendered, "another analysis")
    assert replay_key(other) != replay_key(extract)


# The live pair.


def test_two_calls_go_out_plain_then_strict(tmp_path, rendered):
    client = ScriptedClient([completion("my analysis"), completion('{"children":{}}')])
    sub = run(build(tmp_path, client), rendered)
    first, second = client.calls
    assert "response_format" not in first
    assert second["response_format"]["json_schema"]["strict"] is True
    assert first["messages"][1]["content"].startswith(rendered.user)
    assert second["messages"][1]["content"].endswith("my analysis")
    assert sub.content == '{"children":{}}'
    assert sub.request_id == rendered.request_id
    assert sub.acquirer == "llm"


def test_both_calls_are_charged(tmp_path, rendered):
    client = ScriptedClient(
        [completion("analysis", usage=(100, 40)), completion("{}", usage=(10, 5))]
    )
    sub = run(build(tmp_path, client), rendered)
    assert sub.usage == Usage(input_tokens=110, output_tokens=45)


def test_each_call_retries_and_the_retries_add_up(tmp_path, rendered):
    client = ScriptedClient(
        [
            connection_error(),
            completion("analysis"),
            connection_error(),
            connection_error(),
            completion("{}"),
        ]
    )
    sub = run(build(tmp_path, client), rendered)
    assert len(client.calls) == 5
    assert sub.transport_retries == 3
    reason, extract = sub.detail.calls
    assert (reason.transport_retries, extract.transport_retries) == (1, 2)
    assert len(sub.detail.attempt_errors) == 3


def test_the_detail_lists_both_calls_linked_to_the_request(tmp_path, rendered):
    client = ScriptedClient(
        [completion("analysis", usage=(7, 3)), completion("{}", usage=(2, 1))]
    )
    sub = run(build(tmp_path, client), rendered)
    reason, extract = sub.detail.calls
    assert (reason.call, extract.call) == ("reason", "extract")
    assert reason.request_id == rendered.request_id + "#reason"
    assert extract.request_id == rendered.request_id + "#extract"
    assert (reason.input_tokens, reason.output_tokens) == (7, 3)
    assert (extract.input_tokens, extract.output_tokens) == (2, 1)
    assert reason.reply_chars == len("analysis") and extract.reply_chars == 2
    assert reason.finish_reason == extract.finish_reason == "stop"


def test_a_failed_extract_names_both_calls(tmp_path, rendered):
    client = ScriptedClient([completion("analysis")] + [connection_error()] * 4)
    with pytest.raises(TransportError) as error:
        run(build(tmp_path, client), rendered)
    reason, extract = error.value.calls
    assert reason.output_tokens == 5 and reason.reply_chars == len("analysis")
    assert extract.call == "extract" and extract.transport_retries == 3
    assert len(extract.attempt_errors) == 4
    assert error.value.attempts == 4


def test_a_failed_reason_stops_before_the_extract(tmp_path, rendered):
    client = ScriptedClient([connection_error()] * 4)
    with pytest.raises(TransportError) as error:
        run(build(tmp_path, client), rendered)
    assert len(client.calls) == 4
    assert [c.call for c in error.value.calls] == ["reason"]


@pytest.mark.parametrize("text", ["", "  \n ", None])
def test_a_blank_analysis_stops_before_the_extract(tmp_path, rendered, text):
    client = ScriptedClient([completion(text)])
    with pytest.raises(TransportError, match="no text") as error:
        run(build(tmp_path, client), rendered)
    assert len(client.calls) == 1
    assert [c.call for c in error.value.calls] == ["reason"]


def test_the_room_of_the_inner_acquirer_shows_through(tmp_path):
    profile = one(tmp_path, context_window=1000, max_completion_tokens=100, **TWO)
    inner = LlmAcquirer(profile, ("x",), client=ScriptedClient([]), two_step=("x",))
    assert apply_mode(profile, inner).input_room_tokens == 900
    assert TwoStepAcquirer(FakeAcquirer("")).input_room_tokens is None


# Recording and replay: one line for each call.


def two_calls(content_reason="analysis", content_extract='{"children":{}}'):
    class Pair:
        def __init__(self):
            self.calls: list[RenderedRequest] = []

        async def acquire(self, request):
            self.calls.append(request)
            text = content_reason if request.reply_format == "text" else content_extract
            return Submission(
                request_id=request.request_id,
                content=text,
                acquirer="scripted",
                model_profile="fam-alpha",
                usage=Usage(input_tokens=4, output_tokens=2),
            )

    return Pair()


def test_the_recorder_writes_a_line_for_each_call(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    run(TwoStepAcquirer(Recorder(two_calls(), path)), rendered)
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert [line["content"] for line in lines] == ["analysis", '{"children":{}}']
    assert len({line["key"] for line in lines}) == 2
    assert replay_key(rendered) not in {line["key"] for line in lines}


def record_pair(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    run(TwoStepAcquirer(Recorder(two_calls(), path)), rendered)
    return path


def test_a_two_step_replay_answers_both_calls(tmp_path, rendered):
    replay = ReplayAcquirer(record_pair(tmp_path, rendered))
    sub = run(TwoStepAcquirer(replay), rendered)
    assert sub.content == '{"children":{}}'
    assert sub.usage == Usage(input_tokens=8, output_tokens=4)
    assert replay.info().hits == 2 and replay.info().fallbacks == 0


def test_a_replay_alone_finds_a_two_step_recording(tmp_path, rendered):
    replay = ReplayAcquirer(record_pair(tmp_path, rendered))
    sub = run(replay, rendered)
    assert sub.content == '{"children":{}}' and sub.request_id == rendered.request_id
    assert [c.call for c in sub.detail.calls] == ["reason", "extract"]
    assert replay.info().hits == 2


def test_a_replay_miss_in_the_second_call_is_a_miss(tmp_path, rendered):
    path = record_pair(tmp_path, rendered)
    first = path.read_text().splitlines()[0]
    path.write_text(first + "\n")
    with pytest.raises(ReplayMiss):
        run(TwoStepAcquirer(ReplayAcquirer(path)), rendered)


def test_a_recorded_reason_replays_and_a_missing_extract_goes_live(tmp_path, rendered):
    path = record_pair(tmp_path, rendered)
    path.write_text(path.read_text().splitlines()[0] + "\n")
    live = two_calls(content_extract='{"children":{"c1":1}}')
    replay = ReplayAcquirer(path, fallback=live)
    sub = run(TwoStepAcquirer(replay), rendered)
    assert sub.content == '{"children":{"c1":1}}'
    assert [c.reply_format for c in live.calls] == ["json_schema"]
    assert (replay.info().hits, replay.info().fallbacks) == (1, 1)


def test_a_one_call_recording_still_replays_unchanged(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    run(Recorder(FakeAcquirer("{}"), path), rendered)
    replay = ReplayAcquirer(path)
    assert run(replay, rendered).content == "{}"
    assert [json.loads(x)["key"] for x in path.read_text().splitlines()] == [
        replay_key(rendered)
    ]


def test_an_unrecorded_request_is_still_a_miss(tmp_path, rendered, other_rendered):
    replay = ReplayAcquirer(record_pair(tmp_path, rendered))
    with pytest.raises(ReplayMiss):
        run(replay, other_rendered)


# Approval.


def test_an_unapproved_mode_fails_closed(tmp_path):
    profile = one(tmp_path, **TWO)
    with pytest.raises(ApprovalError, match="reason_then_extract"):
        LlmAcquirer(profile, ("x",), client=ScriptedClient([]))
    with pytest.raises(ApprovalError):
        LlmAcquirer(profile, ("x",), client=ScriptedClient([]), two_step=("y",))
    LlmAcquirer(profile, ("x",), client=ScriptedClient([]), two_step=("x",))
    LlmAcquirer(one(tmp_path), ("x",), client=ScriptedClient([]))


def test_two_step_families_match_like_families():
    require_two_step("fam-alpha-65k", ("fam-alpha",), "f")
    with pytest.raises(ApprovalError):
        require_two_step("fam-alphax", ("fam-alpha",), "f")
    with pytest.raises(ApprovalError):
        require_two_step("fam-alpha", (), "f")


def write(tmp_path, text):
    path = tmp_path / "ap.toml"
    path.write_text(text)
    return path


def test_the_file_lists_two_step_families(tmp_path):
    both = load_approvals(
        write(tmp_path, 'families = ["fam-a", "fam-b"]\ntwo_step = ["fam-b"]\n')
    )
    assert (both.families, both.two_step) == (("fam-a", "fam-b"), ("fam-b",))
    bare = load_approvals(write(tmp_path, 'families = ["fam-a"]\n'))
    assert bare.two_step == ()
    empty = load_approvals(write(tmp_path, 'families = ["fam-a"]\ntwo_step = []\n'))
    assert empty.two_step == ()


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('families = ["a"]\ntwo_step = ["b"]\n', "'two_step' entry 'b' is not in"),
        ('families = ["a"]\ntwo_step = "a"\n', "'two_step' must be a list"),
        ('families = ["a"]\ntwo_step = ["a", "a"]\n', "repeated"),
        ('families = ["a"]\ntwo_step = [1]\n', "not a string"),
        ('families = ["a"]\ntwo = []\n', "unknown key 'two'"),
        ("two_step = []\n", "missing key 'families'"),
    ],
)
def test_a_malformed_two_step_list_fails_closed(tmp_path, text, message):
    with pytest.raises(ApprovalError, match=message):
        load_approvals(write(tmp_path, text))


# Diagnostics.


def event(**fields) -> RequestEvent:
    return RequestEvent(
        request_id="r",
        family="f",
        attempt=0,
        pass_index=0,
        children=(),
        system_chars=1,
        user_chars=1,
        outcome="applied",
        decoded=True,
        **fields,
    )


def test_a_line_of_a_one_call_reply_has_no_calls_field():
    assert "calls" not in json.loads(event_line(event(), 0.5))


def test_a_line_of_a_two_step_reply_lists_the_calls(tmp_path, rendered):
    client = ScriptedClient([completion("a", usage=(7, 3)), completion("{}")])
    sub = run(build(tmp_path, client), rendered)
    line = json.loads(event_line(event(calls=sub.detail.calls), 1.0))
    assert [c["call"] for c in line["calls"]] == ["reason", "extract"]
    assert line["calls"][0]["request_id"].endswith("#reason")
    assert line["calls"][0]["input_tokens"] == 7


def test_a_failed_event_keeps_the_calls_of_the_error():
    from asago_stpa.acquire.protocol import CallInfo

    calls = (CallInfo(call="reason", request_id="r#reason"),)
    error = TransportError("x", notes=("n",), attempts=2, calls=calls)

    prepared: Any = SimpleNamespace(
        request_id="r", family="f", attempt=0, children=(), system="", user=""
    )
    note: Any = SimpleNamespace(request=prepared, failure=error)
    failed = failed_event(note)
    assert failed.calls == calls and failed.transport_retries == 1


def test_the_attempts_of_a_request_have_their_own_replay_keys(rendered):
    first = rendered.model_copy(update={"attempt": 0})
    second = rendered.model_copy(update={"attempt": 1})
    assert replay_key(reason_request(first)) != replay_key(reason_request(second))
    assert replay_key(extract_request(first, "text")) != replay_key(
        extract_request(second, "text")
    )


def test_the_reason_call_tells_the_model_to_cite_only_the_ids_the_task_gives(rendered):
    system = reason_request(rendered).system
    assert "Cite ids exactly as the task gives them" in system
    assert "invent no label of your own" in system
    assert "cite span ids only" in system
