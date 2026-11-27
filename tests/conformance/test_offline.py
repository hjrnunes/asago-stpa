"""The recorded cases replay with the network closed."""

import socket
from pathlib import Path

import pytest

from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.testing.cases import comparable, replay_case

CASES = Path(__file__).resolve().parents[1] / "cases"

# Each case with the file its stage was recorded into.
STAGES = (
    ("payments-tools", "initial", "analysis.json"),
    ("payments-tools", "resolved", "analysis-resolved.json"),
    ("payments-sparse", "initial", "analysis.json"),
    ("klarna-degraded", "initial", "analysis.json"),
)


def test_cases_replay_without_network(monkeypatch: pytest.MonkeyPatch):
    def refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    with pytest.raises(RuntimeError, match="network"):
        socket.socket().connect(("host.invalid", 9))
    for name, stage, recorded in STAGES:
        bundle = replay_case(CASES / name, stage)
        held = AnalysisBundle.model_validate_json((CASES / name / recorded).read_text())
        assert comparable(bundle) == comparable(held), (name, stage)
        assert bundle.run.replay is not None, (name, stage)
