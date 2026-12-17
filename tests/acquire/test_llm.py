"""The live acquirer: its client, its one retry and its silence about the key."""

import asyncio
import io
import logging
from contextlib import contextmanager

import openai
import pytest
from acquire_helpers import (
    FAKE_KEY,
    URL,
    FakeAcquirer,
    ScriptedClient,
    completion,
    connection_error,
    profile_entry,
    profiles_file,
    status_error,
    timeout_error,
    write_profiles,
)

from asago_stpa.acquire.approval import ApprovalError
from asago_stpa.acquire.llm import LlmAcquirer, load_profile
from asago_stpa.acquire.protocol import Acquirer, TransportError, Usage
from asago_stpa.acquire.replay import Recorder

FAMILIES = ("fam-alpha",)


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    """Make a test that builds a real client fail instead of reaching a network."""

    def refuse(**kwargs):
        raise AssertionError("a test built a real client")

    monkeypatch.setattr("asago_stpa.acquire.llm.AsyncOpenAI", refuse)


class Constructions:
    """Stands for the client class: records each construction and hands out
    `client`."""

    def __init__(self, client):
        self.client = client
        self.kwargs = []

    def __call__(self, **kwargs):
        self.kwargs.append(kwargs)
        return self.client


@contextmanager
def debug_log():
    """The root logger at DEBUG, writing to a buffer."""
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    root = logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield buffer
    finally:
        root.removeHandler(handler)
        root.setLevel(level)


def alpha(tmp_path):
    return load_profile(profiles_file(tmp_path), "fam-alpha-65k")


def acquirer(tmp_path, *script):
    client = ScriptedClient(script)
    return LlmAcquirer(alpha(tmp_path), FAMILIES, client=client), client


def acquire(acq, request):
    return asyncio.run(acq.acquire(request))


def test_secret_never_leaks(tmp_path, rendered, failing_client):
    prof = load_profile(profiles_file(tmp_path), "fam-alpha-65k")
    assert "SECRET" not in repr(prof)
    acq = LlmAcquirer(
        prof, families=("fam-alpha",), client=failing_client("boom " + FAKE_KEY)
    )
    with pytest.raises(TransportError) as e:
        asyncio.run(acq.acquire(rendered))
    assert "SECRET" not in str(e.value)
    rec_path = tmp_path / "r.jsonl"
    asyncio.run(Recorder(FakeAcquirer("{}"), rec_path).acquire(rendered))
    assert "SECRET" not in rec_path.read_text()


# The client.


def test_the_client_is_built_without_sdk_retries(tmp_path, monkeypatch):
    built = Constructions(ScriptedClient([]))
    monkeypatch.setattr("asago_stpa.acquire.llm.AsyncOpenAI", built)
    LlmAcquirer(alpha(tmp_path), FAMILIES)
    assert built.kwargs == [
        {
            "api_key": FAKE_KEY,
            "base_url": URL,
            "max_retries": 0,
            "default_headers": None,
        }
    ]


def test_profile_headers_become_the_default_headers(tmp_path, monkeypatch):
    path = write_profiles(
        tmp_path / "p.yaml",
        {"fam-alpha": profile_entry(headers={"x-b": "2", "x-a": "1"})},
    )
    built = Constructions(ScriptedClient([]))
    monkeypatch.setattr("asago_stpa.acquire.llm.AsyncOpenAI", built)
    LlmAcquirer(load_profile(path, "fam-alpha"), FAMILIES)
    assert built.kwargs[0]["default_headers"] == {"x-a": "1", "x-b": "2"}


def test_an_injected_client_is_used_and_none_is_built(tmp_path, rendered, monkeypatch):
    built = Constructions(ScriptedClient([]))
    monkeypatch.setattr("asago_stpa.acquire.llm.AsyncOpenAI", built)
    acq, client = acquirer(tmp_path, completion())
    acquire(acq, rendered)
    assert built.kwargs == [] and len(client.calls) == 1


def test_an_unapproved_profile_builds_no_client(tmp_path, monkeypatch):
    built = Constructions(ScriptedClient([]))
    monkeypatch.setattr("asago_stpa.acquire.llm.AsyncOpenAI", built)
    with pytest.raises(ApprovalError, match="profile not approved: fam-alpha-65k"):
        LlmAcquirer(alpha(tmp_path), ("fam-beta",))
    assert built.kwargs == []


def test_a_listed_family_alone_does_not_approve_a_near_miss(tmp_path):
    path = write_profiles(tmp_path / "p.yaml", {"fam-alphax": profile_entry()})
    with pytest.raises(ApprovalError, match="profile not approved: fam-alphax"):
        LlmAcquirer(
            load_profile(path, "fam-alphax"), FAMILIES, client=ScriptedClient([])
        )


def test_the_acquirer_is_an_acquirer_and_its_repr_hides_the_profile(tmp_path):
    acq, _ = acquirer(tmp_path)
    assert isinstance(acq, Acquirer)
    assert "SECRET" not in repr(acq) and "SECRET" not in str(acq)


# One call.


def test_a_reply_becomes_a_submission(tmp_path, rendered):
    acq, client = acquirer(tmp_path, completion('{"children": {}}', (10, 5)))
    sub = acquire(acq, rendered)
    assert sub.request_id == rendered.request_id
    assert sub.content == '{"children": {}}'
    assert (sub.acquirer, sub.model_profile) == ("llm", "fam-alpha-65k")
    assert sub.usage == Usage(input_tokens=10, output_tokens=5)
    assert sub.transport_retries == 0
    assert len(client.calls) == 1


def test_the_call_carries_the_request_and_the_profile_controls(tmp_path, rendered):
    acq, client = acquirer(tmp_path, completion())
    acquire(acq, rendered)
    (call,) = client.calls
    assert call["model"] == "model-a"
    assert call["messages"] == [
        {"role": "system", "content": rendered.system},
        {"role": "user", "content": rendered.user},
    ]
    assert call["response_format"]["json_schema"]["name"] == rendered.request_id
    assert call["response_format"]["json_schema"]["schema"] == rendered.reply_schema
    assert call["max_completion_tokens"] == 8192 and "max_tokens" not in call
    assert call["extra_body"] == {"top_k": 64}
    assert call["timeout"] == 300


def test_a_reply_without_content_is_empty_text(tmp_path, rendered):
    acq, _ = acquirer(tmp_path, completion(content=None))
    assert acquire(acq, rendered).content == ""


def test_a_reply_without_choices_is_empty_text(tmp_path, rendered):
    empty = completion().model_copy(update={"choices": []})
    acq, _ = acquirer(tmp_path, empty)
    assert acquire(acq, rendered).content == ""


def test_a_reply_without_usage_counts_zero_tokens(tmp_path, rendered):
    acq, _ = acquirer(tmp_path, completion(usage=None))
    assert acquire(acq, rendered).usage == Usage()


# The one retry.


def test_one_server_error_then_success_retries_once(tmp_path, rendered):
    acq, client = acquirer(tmp_path, status_error(500), completion('{"a": 1}'))
    sub = acquire(acq, rendered)
    assert len(client.calls) == 2 and sub.transport_retries == 1
    assert sub.content == '{"a": 1}' and sub.acquirer == "llm"
    assert all("max_completion_tokens" in call for call in client.calls)


def test_server_errors_stop_at_the_bound(tmp_path, rendered):
    errors = [
        status_error(500),
        status_error(502),
        status_error(503),
        status_error(504),
    ]
    acq, client = acquirer(tmp_path, *errors, completion())
    with pytest.raises(TransportError) as e:
        acquire(acq, rendered)
    assert len(client.calls) == 4
    assert str(e.value) == (
        "model request failed after 4 attempt(s): InternalServerError (HTTP 504)"
    )


def test_a_connection_error_then_success_retries_once(tmp_path, rendered):
    acq, client = acquirer(tmp_path, connection_error(), completion())
    sub = acquire(acq, rendered)
    assert len(client.calls) == 2 and sub.transport_retries == 1


def test_connection_errors_stop_at_the_bound(tmp_path, rendered):
    acq, client = acquirer(tmp_path, *[connection_error()] * 4, completion())
    with pytest.raises(TransportError) as e:
        acquire(acq, rendered)
    assert len(client.calls) == 4
    assert str(e.value) == "model request failed after 4 attempt(s): APIConnectionError"


def test_a_timeout_is_not_retried(tmp_path, rendered):
    acq, client = acquirer(tmp_path, timeout_error(), completion())
    with pytest.raises(TransportError) as e:
        acquire(acq, rendered)
    assert len(client.calls) == 1
    assert str(e.value) == "model request failed after 1 attempt(s): APITimeoutError"


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422, 499])
def test_a_client_error_is_not_retried(tmp_path, rendered, status):
    acq, client = acquirer(tmp_path, status_error(status), completion())
    with pytest.raises(TransportError) as e:
        acquire(acq, rendered)
    assert len(client.calls) == 1
    assert f"(HTTP {status})" in str(e.value) and "after 1 attempt(s)" in str(e.value)


@pytest.mark.parametrize("status", [408, 429, 500, 501, 503, 504, 599])
def test_every_server_error_is_retried(tmp_path, rendered, status):
    acq, client = acquirer(tmp_path, status_error(status), completion())
    assert acquire(acq, rendered).transport_retries == 1
    assert len(client.calls) == 2


def test_a_client_error_after_a_server_error_is_not_retried_again(tmp_path, rendered):
    acq, client = acquirer(tmp_path, status_error(500), status_error(400))
    with pytest.raises(TransportError) as e:
        acquire(acq, rendered)
    assert len(client.calls) == 2
    assert "BadRequestError (HTTP 400)" in str(e.value)


def test_an_error_outside_the_sdk_is_not_swallowed(tmp_path, rendered):
    acq, client = acquirer(tmp_path, RuntimeError("bug"), completion())
    with pytest.raises(RuntimeError, match="bug"):
        acquire(acq, rendered)
    assert len(client.calls) == 1


def test_a_failed_request_leaves_no_cause_to_print(tmp_path, rendered):
    acq, _ = acquirer(tmp_path, status_error(400, "bad " + FAKE_KEY), status_error(400))
    with pytest.raises(TransportError) as e:
        acquire(acq, rendered)
    assert e.value.__cause__ is None and e.value.__context__ is None


# The key stays out of every message, representation and log line.


SCENARIOS = {
    "server error four times": lambda t: (status_error(500, t),) * 4,
    "connection error four times": lambda t: (connection_error(t),) * 4,
    "timeout": lambda t: (timeout_error(),),
    "bad request": lambda t: (status_error(400, t),),
    "rate limit": lambda t: (status_error(429, t),) * 4,
    "server error then client error": lambda t: (
        status_error(500, t),
        status_error(401, t),
    ),
}


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_key_never_reaches_a_message_or_a_log(tmp_path, rendered, scenario):
    text = "denied for " + FAKE_KEY
    acq, _ = acquirer(tmp_path, *SCENARIOS[scenario](text))
    with debug_log() as buffer:
        with pytest.raises(TransportError) as e:
            acquire(acq, rendered)
    assert "SECRET" not in str(e.value) and "SECRET" not in repr(e.value)
    assert "SECRET" not in buffer.getvalue()
    assert "SECRET" not in repr(acq)


def test_a_success_logs_no_key(tmp_path, rendered):
    acq, _ = acquirer(tmp_path, completion())
    with debug_log() as buffer:
        acquire(acq, rendered)
    assert "SECRET" not in buffer.getvalue()


def test_a_recording_of_a_live_call_holds_no_key_or_endpoint(tmp_path, rendered):
    acq, _ = acquirer(tmp_path, completion('{"children": {}}'))
    path = tmp_path / "replay.jsonl"
    asyncio.run(Recorder(acq, path).acquire(rendered))
    written = path.read_text()
    assert "SECRET" not in written and "base_url" not in written
    assert "api_key" not in written and "a.invalid" not in written
    assert '"model_profile":"fam-alpha-65k"' in written.replace(" ", "")


# The probes of the validation contract, run as written.


def test_contract_probe_client_construction_and_retry_script(
    tmp_path, rendered, monkeypatch
):
    fake = ScriptedClient([completion()])
    built = Constructions(fake)
    monkeypatch.setattr(openai, "AsyncOpenAI", built)
    monkeypatch.setattr("asago_stpa.acquire.llm.AsyncOpenAI", built)
    acq = LlmAcquirer(alpha(tmp_path), families=("fam-alpha",))
    if not built.kwargs:
        acquire(acq, rendered)
    assert len(built.kwargs) == 1 and built.kwargs[0]["max_retries"] == 0
    assert len(fake.calls) <= 1


def test_the_scripted_errors_are_the_sdk_types_of_the_contract():
    assert isinstance(status_error(500), openai.InternalServerError)
    assert isinstance(status_error(400), openai.BadRequestError)
    assert isinstance(status_error(429), openai.RateLimitError)
    assert isinstance(connection_error(), openai.APIConnectionError)
    assert not isinstance(connection_error(), openai.APITimeoutError)
    assert isinstance(timeout_error(), openai.APIConnectionError)
