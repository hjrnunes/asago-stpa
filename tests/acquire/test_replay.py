"""Replay files: recording, replaying with provenance, misses and fallbacks."""

import asyncio
import hashlib
import json
import re

import pytest
from acquire_helpers import FakeAcquirer

from asago_stpa.acquire.protocol import Acquirer, TransportInfo, Usage
from asago_stpa.acquire.replay import (
    Recorder,
    ReplayAcquirer,
    ReplayMiss,
    replay_key,
)
from asago_stpa.model.bundle import ReplayInfo

LINE_KEYS = ["key", "content", "acquirer", "model_profile", "usage"]


def record(path, request, content="{}", **fake):
    return asyncio.run(Recorder(FakeAcquirer(content, **fake), path).acquire(request))


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_replay_round_trip_keeps_provenance(tmp_path, rendered):
    rec = Recorder(
        FakeAcquirer('{"children": {}}', acquirer="scripted"),
        tmp_path / "replay.jsonl",
    )
    asyncio.run(rec.acquire(rendered))
    replay = ReplayAcquirer(tmp_path / "replay.jsonl")
    again = asyncio.run(replay.acquire(rendered))
    assert (again.content, again.acquirer) == ('{"children": {}}', "scripted")
    assert replay.info().hits == 1


def test_miss_without_fallback_raises_and_with_fallback_records(
    tmp_path, rendered, other_rendered
):
    path = tmp_path / "replay.jsonl"
    asyncio.run(Recorder(FakeAcquirer("{}"), path).acquire(rendered))
    with pytest.raises(ReplayMiss):
        asyncio.run(ReplayAcquirer(path).acquire(other_rendered))
    replay = ReplayAcquirer(path, fallback=FakeAcquirer('{"children": {}}'))
    asyncio.run(replay.acquire(other_rendered))
    assert replay.info().fallbacks == 1


# The probe of the validation contract, run as written.


def test_contract_probe_recording_and_replay(tmp_path, rendered):
    path = tmp_path / "replay.jsonl"
    fake = FakeAcquirer(
        '{"children": {}}',
        acquirer="scripted",
        model_profile="fam-alpha-65k",
        usage=Usage(input_tokens=10, output_tokens=5),
    )
    asyncio.run(Recorder(fake, path).acquire(rendered))
    (line,) = lines(path)
    assert set(line) == {"key", "content", "acquirer", "model_profile", "usage"}
    replay = ReplayAcquirer(path)
    sub = asyncio.run(replay.acquire(rendered))
    assert sub.content == '{"children": {}}' and sub.acquirer == "scripted"
    assert sub.model_profile == "fam-alpha-65k"
    assert sub.usage == Usage(input_tokens=10, output_tokens=5)
    assert replay.info().hits == 1
    other_rev = rendered.model_copy(update={"base_rev": rendered.base_rev + 1})
    assert replay_key(other_rev) != replay_key(rendered)
    metadata_only = rendered.model_copy(update={"child_info": (), "alias_labels": ()})
    assert replay_key(metadata_only) == replay_key(rendered)
    with pytest.raises(ReplayMiss) as miss:
        asyncio.run(ReplayAcquirer(path).acquire(other_rev))
    assert isinstance(miss.value, KeyError) and rendered.family in str(miss.value)
    fallback = ReplayAcquirer(path, fallback=FakeAcquirer("{}"))
    asyncio.run(fallback.acquire(other_rev))
    assert fallback.info().fallbacks == 1
    text = path.read_text()
    assert "SECRET" not in text and "base_url" not in text and "api_key" not in text


# The key.


def test_the_key_is_a_sha256_digest(rendered):
    assert re.fullmatch(r"[0-9a-f]{64}", replay_key(rendered))
    assert replay_key(rendered) == replay_key(rendered.model_copy())


@pytest.mark.parametrize(
    "update",
    [
        {"children": ("define_scope|doc-use-case|",)},
        {"children": ("define_scope|doc-notes|part", "define_scope|doc-use-case|")},
        {"prompt_hash": "1" * 64},
        {"schema_hash": "2" * 64},
        {"alias_hash": "3" * 64},
        {"base_rev": 4},
    ],
)
def test_each_part_of_the_identity_changes_the_key(rendered, update):
    assert replay_key(rendered.model_copy(update=update)) != replay_key(rendered)


def test_two_parts_that_swap_values_do_not_collide(rendered):
    swapped = rendered.model_copy(
        update={
            "prompt_hash": rendered.schema_hash,
            "schema_hash": rendered.prompt_hash,
        }
    )
    assert replay_key(swapped) != replay_key(rendered)


@pytest.mark.parametrize(
    "update",
    [
        {"child_info": ()},
        {"alias_labels": (("R9", "other"),)},
    ],
)
def test_harness_metadata_does_not_change_the_key(rendered, update):
    assert replay_key(rendered.model_copy(update=update)) == replay_key(rendered)


# Recording.


def test_a_recorded_line_has_the_five_keys_in_order(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    record(
        path,
        rendered,
        "text",
        acquirer="scripted",
        model_profile="fam-alpha-65k",
        usage=Usage(input_tokens=10, output_tokens=5),
    )
    (line,) = lines(path)
    assert list(line) == LINE_KEYS
    assert line == {
        "key": replay_key(rendered),
        "content": "text",
        "acquirer": "scripted",
        "model_profile": "fam-alpha-65k",
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


def test_the_recorder_returns_the_submission_it_wrapped(tmp_path, rendered):
    sub = record(tmp_path / "r.jsonl", rendered, "text", acquirer="scripted")
    assert (sub.content, sub.acquirer, sub.request_id) == (
        "text",
        "scripted",
        rendered.request_id,
    )


def test_each_call_appends_one_line(tmp_path, rendered, other_rendered):
    path = tmp_path / "r.jsonl"
    record(path, rendered, "one")
    record(path, other_rendered, "two")
    assert [line["content"] for line in lines(path)] == ["one", "two"]
    assert path.read_text().endswith("\n")


def test_a_recorder_keeps_non_ascii_text_as_utf8(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    record(path, rendered, "naïve – 検証")
    assert "naïve – 検証" in path.read_text(encoding="utf-8")
    assert ReplayAcquirer(path).info().hits == 0
    assert asyncio.run(ReplayAcquirer(path).acquire(rendered)).content == "naïve – 検証"


def test_a_recording_holds_the_profile_name_and_nothing_else_of_a_profile(
    tmp_path, rendered
):
    path = tmp_path / "r.jsonl"
    record(path, rendered, "{}", model_profile="fam-alpha-65k")
    assert "fam-alpha-65k" in path.read_text()
    assert set(lines(path)[0]) == set(LINE_KEYS)


def test_the_recorder_is_an_acquirer(tmp_path):
    assert isinstance(Recorder(FakeAcquirer("{}"), tmp_path / "r.jsonl"), Acquirer)


# Replay.


def test_a_hit_returns_the_recording_under_the_new_request_id(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    record(
        path,
        rendered,
        "text",
        acquirer="scripted",
        model_profile="fam-alpha-65k",
        usage=Usage(input_tokens=7, output_tokens=3),
    )
    renamed = rendered.model_copy(update={"request_id": "ffffffffffffffff"})
    sub = asyncio.run(ReplayAcquirer(path).acquire(renamed))
    assert sub.request_id == "ffffffffffffffff"
    assert sub.model_profile == "fam-alpha-65k"
    assert sub.usage == Usage(input_tokens=7, output_tokens=3)
    assert sub.transport_retries == 0


def test_hits_and_fallbacks_are_counted_apart(tmp_path, rendered, other_rendered):
    path = tmp_path / "r.jsonl"
    record(path, rendered)
    fallback = FakeAcquirer("answer", acquirer="live", model_profile="fam-beta")
    replay = ReplayAcquirer(path, fallback=fallback)
    assert replay.info().hits == 0 and replay.info().fallbacks == 0

    async def ask():
        await replay.acquire(rendered)
        await replay.acquire(rendered)
        return await replay.acquire(other_rendered)

    sub = asyncio.run(ask())
    assert (replay.info().hits, replay.info().fallbacks) == (2, 1)
    assert fallback.calls == [other_rendered]
    assert (sub.content, sub.acquirer, sub.model_profile) == (
        "answer",
        "live",
        "fam-beta",
    )


def test_a_miss_names_the_family(tmp_path, rendered, other_rendered):
    path = tmp_path / "r.jsonl"
    record(path, rendered)
    with pytest.raises(ReplayMiss) as e:
        asyncio.run(ReplayAcquirer(path).acquire(other_rendered))
    assert isinstance(e.value, KeyError)
    assert str(e.value) == "no recorded reply for a relate_risks request"


def test_a_miss_counts_nothing(tmp_path, rendered, other_rendered):
    path = tmp_path / "r.jsonl"
    record(path, rendered)
    replay = ReplayAcquirer(path)
    with pytest.raises(ReplayMiss):
        asyncio.run(replay.acquire(other_rendered))
    assert (replay.info().hits, replay.info().fallbacks) == (0, 0)


def test_info_digests_the_file_as_loaded(tmp_path, rendered, other_rendered):
    path = tmp_path / "r.jsonl"
    record(path, rendered)
    loaded = hashlib.sha256(path.read_bytes()).hexdigest()
    replay = ReplayAcquirer(path, fallback=Recorder(FakeAcquirer("{}"), path))
    asyncio.run(replay.acquire(other_rendered))
    assert len(lines(path)) == 2
    assert replay.info() == ReplayInfo(file_sha256=loaded, hits=0, fallbacks=1)


def test_a_fallback_recorded_in_the_file_is_replayed_next_time(
    tmp_path, rendered, other_rendered
):
    path = tmp_path / "r.jsonl"
    record(path, rendered)
    first = ReplayAcquirer(path, fallback=Recorder(FakeAcquirer("new"), path))
    asyncio.run(first.acquire(other_rendered))
    second = ReplayAcquirer(path)
    assert asyncio.run(second.acquire(other_rendered)).content == "new"
    assert second.info().hits == 1


def test_the_latest_recording_of_a_key_wins(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    record(path, rendered, "old")
    record(path, rendered, "new")
    assert asyncio.run(ReplayAcquirer(path).acquire(rendered)).content == "new"


def test_blank_lines_in_a_replay_file_are_skipped(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    record(path, rendered, "text")
    path.write_text("\n" + path.read_text() + "\n   \n")
    assert asyncio.run(ReplayAcquirer(path).acquire(rendered)).content == "text"


def test_an_empty_replay_file_misses_everything(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    path.write_text("")
    with pytest.raises(ReplayMiss):
        asyncio.run(ReplayAcquirer(path).acquire(rendered))
    assert ReplayAcquirer(path).info().file_sha256 == hashlib.sha256(b"").hexdigest()


def test_a_missing_replay_file_is_an_os_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        ReplayAcquirer(tmp_path / "absent.jsonl")


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        "[]",
        '{"key": "k"}',
        '{"key": "k", "content": "c", "acquirer": "a", "model_profile": null,'
        ' "usage": {"input_tokens": 1, "output_tokens": 1}, "extra": 1}',
    ],
)
def test_a_bad_line_is_named_by_file_and_number(tmp_path, rendered, bad):
    path = tmp_path / "r.jsonl"
    record(path, rendered)
    path.write_text(path.read_text() + bad + "\n")
    with pytest.raises(ValueError) as e:
        ReplayAcquirer(path)
    assert str(e.value) == f"{path}:2: not a replay line"


def test_the_replay_acquirer_is_an_acquirer(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_text("")
    assert isinstance(ReplayAcquirer(path), Acquirer)


def test_a_finish_reason_is_recorded_and_replayed(tmp_path, rendered):
    path = tmp_path / "r.jsonl"
    live = FakeAcquirer("{")
    inner = live.acquire

    async def finishing(request):
        sub = await inner(request)
        return sub.model_copy(update={"detail": TransportInfo(finish_reason="length")})

    live.acquire = finishing
    asyncio.run(Recorder(live, path).acquire(rendered))
    assert lines(path)[0]["finish_reason"] == "length"
    again = asyncio.run(ReplayAcquirer(path).acquire(rendered))
    assert again.detail.finish_reason == "length"


def test_a_line_without_a_finish_reason_is_written_and_read_as_before(
    tmp_path, rendered
):
    path = tmp_path / "r.jsonl"
    record(path, rendered, "{}")
    assert list(lines(path)[0]) == LINE_KEYS
    again = asyncio.run(ReplayAcquirer(path).acquire(rendered))
    assert again.detail.finish_reason is None


def test_transport_retries_are_recorded_only_when_positive_and_replayed(
    tmp_path, rendered, other_rendered
):
    path = tmp_path / "r.jsonl"
    live = FakeAcquirer("{}")
    inner = live.acquire

    async def retried(request):
        sub = await inner(request)
        n = 2 if request is rendered else 0
        return sub.model_copy(update={"transport_retries": n})

    live.acquire = retried
    asyncio.run(Recorder(live, path).acquire(rendered))
    asyncio.run(Recorder(live, path).acquire(other_rendered))
    first, second = lines(path)
    assert first["transport_retries"] == 2
    assert "transport_retries" not in second
    replay = ReplayAcquirer(path)
    assert asyncio.run(replay.acquire(rendered)).transport_retries == 2
    assert asyncio.run(replay.acquire(other_rendered)).transport_retries == 0
