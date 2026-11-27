"""The recorded cases replay with the network closed.

`tests/conftest.py` closes the network for the whole session, so every replay
that the tests share ran with it closed. These tests check that the block is in
place and that a shared replay equals its checked-in bundle.
"""

import socket
from pathlib import Path

import pytest
from case_replays import network_is_blocked, replayed

from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.testing.cases import comparable

CASES = Path(__file__).resolve().parents[1] / "cases"

pytestmark = pytest.mark.replay_heavy

# Each case with the file its stage was recorded into.
STAGES = tuple(
    pytest.param(
        name,
        stage,
        recorded,
        id=f"{name}-{stage}",
        marks=pytest.mark.xdist_group(name=f"replay-{name}"),
    )
    for name, stage, recorded in (
        ("payments-tools", "initial", "analysis.json"),
        ("payments-tools", "resolved", "analysis-resolved.json"),
        ("payments-sparse", "initial", "analysis.json"),
        ("klarna-degraded", "initial", "analysis.json"),
    )
)


def _refused(connect) -> bool:
    try:
        connect(("host.invalid", 9))
    except RuntimeError as error:
        return "network" in str(error)
    return False


@pytest.mark.parametrize(("name", "stage", "recorded"), STAGES)
def test_cases_replay_without_network(name: str, stage: str, recorded: str):
    assert network_is_blocked()
    with socket.socket() as probe:
        assert _refused(probe.connect) and _refused(probe.connect_ex)
    bundle = replayed(name, stage)
    held = AnalysisBundle.model_validate_json((CASES / name / recorded).read_text())
    assert comparable(bundle) == comparable(held), (name, stage)
    assert bundle.run.replay is not None, (name, stage)


def test_a_shared_replay_refuses_to_run_while_connections_are_allowed(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(socket.socket, "connect", lambda *args: None)
    assert not network_is_blocked()
    with pytest.raises(RuntimeError, match="needs the network blocked"):
        replayed("klarna-degraded")


def test_a_half_open_block_does_not_count(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(socket.socket, "connect_ex", lambda *args: 0)
    assert not network_is_blocked()
