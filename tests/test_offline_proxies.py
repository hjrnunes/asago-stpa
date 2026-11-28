"""The test session never asks the system configuration for proxies."""

import os
import urllib.request

import pytest


def test_the_session_sets_a_no_proxy_value_in_both_spellings():
    assert os.environ["no_proxy"]
    assert os.environ["NO_PROXY"]


def test_the_environment_alone_answers_the_proxy_lookup():
    assert urllib.request.getproxies_environment()


def test_the_proxy_lookup_never_reaches_the_system_configuration(
    monkeypatch: pytest.MonkeyPatch,
):
    def refuse() -> dict[str, str]:
        raise AssertionError("the system proxy lookup ran")

    monkeypatch.setattr(
        urllib.request, "getproxies_macosx_sysconf", refuse, raising=False
    )
    assert urllib.request.getproxies()
