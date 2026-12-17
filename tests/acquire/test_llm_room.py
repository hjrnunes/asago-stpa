"""The input room of a live profile and the message of a context-length 400."""

import asyncio

import pytest
from acquire_helpers import (
    FAKE_KEY,
    ScriptedClient,
    profile_entry,
    profiles_file,
    status_error,
    write_profiles,
)

from asago_stpa.acquire.llm import LlmAcquirer, load_profile
from asago_stpa.acquire.protocol import TransportError

FAMILIES = ("fam-alpha",)


def acq(tmp_path, *script):
    profile = load_profile(profiles_file(tmp_path), "fam-alpha-65k")
    return LlmAcquirer(profile, FAMILIES, client=ScriptedClient(script))


def test_the_room_is_the_window_less_the_completion_cap(tmp_path):
    assert acq(tmp_path).input_room_tokens == 65536 - 8192


def test_the_room_also_leaves_the_safety_margin(tmp_path):
    path = tmp_path / "p.yaml"
    write_profiles(
        path,
        {
            "fam-alpha": profile_entry(
                context_window=1000, max_completion_tokens=100, safety_margin=50
            )
        },
    )
    got = LlmAcquirer(
        load_profile(path, "fam-alpha"), FAMILIES, client=ScriptedClient(())
    )
    assert got.input_room_tokens == 850


def test_a_profile_without_a_window_has_no_room(tmp_path):
    path = tmp_path / "p.yaml"
    write_profiles(path, {"fam-alpha": profile_entry(max_completion_tokens=100)})
    got = LlmAcquirer(
        load_profile(path, "fam-alpha"), FAMILIES, client=ScriptedClient(())
    )
    assert got.input_room_tokens is None


def test_a_window_the_cap_exceeds_leaves_no_room_rather_than_a_negative_one(tmp_path):
    path = tmp_path / "p.yaml"
    write_profiles(
        path,
        {"fam-alpha": profile_entry(context_window=100, max_completion_tokens=500)},
    )
    got = LlmAcquirer(
        load_profile(path, "fam-alpha"), FAMILIES, client=ScriptedClient(())
    )
    assert got.input_room_tokens == 0


@pytest.mark.parametrize(
    "message",
    [
        "This model's maximum context length is 29696 tokens. " + FAKE_KEY,
        "Input is too long for the context window",
        "too many tokens in the prompt",
    ],
)
def test_a_context_length_400_says_the_request_was_too_large(
    tmp_path, rendered, message
):
    client = acq(tmp_path, status_error(400, message))
    with pytest.raises(TransportError) as caught:
        asyncio.run(client.acquire(rendered))
    text = str(caught.value)
    assert "larger than the model's context window" in text and "HTTP 400" in text
    assert "SECRET" not in text and "29696" not in text


def test_another_400_keeps_the_plain_message(tmp_path, rendered):
    client = acq(tmp_path, status_error(400, "bad field"))
    with pytest.raises(TransportError) as caught:
        asyncio.run(client.acquire(rendered))
    assert "BadRequestError (HTTP 400)" in str(caught.value)


def test_a_context_message_on_another_status_keeps_the_plain_message(
    tmp_path, rendered
):
    client = acq(tmp_path, status_error(422, "context length exceeded"))
    with pytest.raises(TransportError) as caught:
        asyncio.run(client.acquire(rendered))
    assert "context window" not in str(caught.value)
