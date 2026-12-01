"""Shared pytest configuration."""

import os
import socket
from pathlib import Path

import pytest
from _pytest.nodeid import NodeId
from hypothesis import settings
from resolve_helpers import blocked_snapshot, claim_revised

from asago_stpa.acquire.approval import ENV_VAR
from asago_stpa.model.inputs import AnalysisInput, RiskInput, SourceDocument
from asago_stpa.model.snapshot import Snapshot

# A fixed example sequence makes a property test kill or miss a mutant the same
# way on every run, so the mutation gate gives one answer for one code state.
settings.register_profile("asago", derandomize=True, deadline=None, database=None)
settings.load_profile("asago")


def refuse_connect(*args: object, **kwargs: object) -> None:
    """Stand in for `socket.socket.connect` and `connect_ex` in every test."""
    raise RuntimeError("network blocked in tests")


refuse_connect.blocks_network = True  # type: ignore[attr-defined]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]):
    """Make `--dist loadgroup` keep a group on one worker.

    xdist 3.8 appends the group of a test to its node id through `item._nodeid`,
    but pytest 9.2 keeps the id in `item._id`, so the suffix never reaches the
    scheduler and a group spreads over every worker. This hook writes the suffix
    where pytest reads it and does nothing once xdist does the same.
    """
    if not getattr(config.option, "loadgroup", False):
        return
    for item in items:
        names = {
            str(mark.args[0] if mark.args else mark.kwargs.get("name", "default"))
            for mark in item.iter_markers("xdist_group")
        }
        suffix = "@" + "_".join(sorted(names))
        if names and not item.nodeid.endswith(suffix):
            item._id = NodeId.parse(item.nodeid + suffix)


@pytest.fixture(autouse=True, scope="session")
def network_closed():
    """Refuse every outgoing connection for the whole session, so a test that
    reached for the network fails instead of passing quietly."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", refuse_connect)
        patch.setattr(socket.socket, "connect_ex", refuse_connect)
        yield


@pytest.fixture(autouse=True, scope="session")
def no_system_proxy_lookup():
    """Keep the macOS system proxy lookup out of the whole session.

    `urllib.request.getproxies` asks the system configuration for proxies only
    when no `*_proxy` variable holds a value. Building an HTTP client in a test
    reaches that call, and in a process that mutmut forked it crashes inside
    CoreFoundation (SIGSEGV), which the mutation gate reads as `segfault`. A
    `no_proxy` value counts as an environment proxy setting, so the lookup
    stops there. A value the developer already set stays.
    """
    with pytest.MonkeyPatch.context() as patch:
        for name in ("no_proxy", "NO_PROXY"):
            if not os.environ.get(name):
                patch.setenv(name, "*")
        yield


@pytest.fixture(autouse=True)
def no_pause_between_tries(monkeypatch: pytest.MonkeyPatch) -> None:
    """A retry waits no time in a test; a test of the pauses injects a sleep."""
    monkeypatch.setattr("asago_stpa.acquire.llm.PAUSES", (0.0, 0.0, 0.0))


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's own approved-profiles file out of every test: the
    configuration directories point at an empty temporary directory and the
    environment variable that names the file is unset."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv(ENV_VAR, raising=False)


@pytest.fixture
def payments_input() -> AnalysisInput:
    """A minimal payments input: one-sentence use case, one risk, no tools."""
    return AnalysisInput(
        use_case=SourceDocument(
            id="doc-use-case",
            kind="use_case",
            text="The assistant pays an invoice after the owner approves it.",
        ),
        risks=(
            RiskInput(
                risk_id="R1",
                name="Unapproved payment",
                description="The assistant pays an invoice no owner approved.",
                evidence=(),
                extra_json="{}",
                raw_json="{}",
            ),
        ),
    )


@pytest.fixture
def blocked_snap() -> Snapshot:
    """The payments snapshot with `CCF-1` open on the freshness of `IF-1`."""
    return blocked_snapshot()


@pytest.fixture
def blocked_snap_claim_revised(blocked_snap: Snapshot) -> Snapshot:
    """`blocked_snap` after `CL-1` moved to revision 1, which `CCF-1` still
    records at revision 0."""
    return claim_revised(blocked_snap)
