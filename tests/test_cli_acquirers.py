"""The acquirer the command-line options describe, built with no network."""

import argparse
from pathlib import Path

import pytest

from asago_stpa import cli
from asago_stpa.acquire.llm import LlmAcquirer
from asago_stpa.acquire.replay import Recorder, ReplayAcquirer
from asago_stpa.acquire.twostep import TwoStepAcquirer

PROFILE = """\
alpha-1:
  base_url: http://gateway.invalid/v1
  model: m
  api_key: not-a-real-key
"""


def options(tmp_path: Path, **over) -> argparse.Namespace:
    (tmp_path / "profiles.yaml").write_text(PROFILE)
    (tmp_path / "approved.toml").write_text('families = ["alpha"]\n')
    base = {
        "profile": "alpha-1",
        "profiles": tmp_path / "profiles.yaml",
        "approved_profiles": tmp_path / "approved.toml",
        "record": None,
        "replay": None,
    }
    return argparse.Namespace(**(base | over))


def test_a_profile_alone_gives_the_live_acquirer(tmp_path):
    acquirer = cli.make_acquirer(options(tmp_path), {})
    assert isinstance(acquirer, LlmAcquirer)


def test_a_two_step_family_gets_the_two_step_acquirer(tmp_path):
    args = options(tmp_path)
    (tmp_path / "approved.toml").write_text(
        'families = ["alpha"]\ntwo_step = ["alpha"]\n'
    )
    profile = tmp_path / "profiles.yaml"
    profile.write_text(PROFILE + "  structured_mode: reason_then_extract\n")
    assert isinstance(cli.make_acquirer(args, {}), TwoStepAcquirer)


def test_a_replay_answers_first_and_sends_a_miss_to_the_profile(tmp_path):
    (tmp_path / "r.jsonl").write_text("")
    acquirer = cli.make_acquirer(options(tmp_path, replay=tmp_path / "r.jsonl"), {})
    assert isinstance(acquirer, ReplayAcquirer)
    assert cli.replay_info(acquirer) is not None


def test_a_replay_alone_needs_no_profile_or_approval(tmp_path):
    (tmp_path / "r.jsonl").write_text("")
    args = argparse.Namespace(profile=None, replay=tmp_path / "r.jsonl", record=None)
    assert isinstance(cli.make_acquirer(args, {}), ReplayAcquirer)


def test_record_wraps_the_live_acquirer(tmp_path):
    acquirer = cli.make_acquirer(options(tmp_path, record=tmp_path / "new.jsonl"), {})
    assert isinstance(acquirer, Recorder)


def test_record_needs_a_directory_to_write_into(tmp_path):
    missing = tmp_path / "nowhere" / "new.jsonl"
    with pytest.raises(FileNotFoundError, match="no directory for --record"):
        cli.make_acquirer(options(tmp_path, record=missing), {})


def test_an_unapproved_profile_is_refused_before_its_secret_is_read(tmp_path):
    args = options(tmp_path, profile="beta-1")
    with pytest.raises(ValueError, match="beta-1"):
        cli.make_acquirer(args, {})
