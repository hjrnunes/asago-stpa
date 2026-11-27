"""One replay of each recorded case stage per process.

A replay costs from 25 to 125 seconds, so the tests that only read a replayed
bundle share it. `AnalysisBundle` is a frozen model made of tuples, so no test
can change what another test reads. A test that replays on purpose, to compare a
second run with the first, calls `replay_case` itself.
"""

import socket
from functools import cache
from pathlib import Path

from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.testing.cases import replay_case

CASES = Path(__file__).parent / "cases"


def refuse_connect(*args: object, **kwargs: object) -> None:
    """Stand in for `socket.socket.connect` and `connect_ex` in every test."""
    raise RuntimeError("network blocked in tests")


refuse_connect.blocks_network = True  # type: ignore[attr-defined]


def network_is_blocked() -> bool:
    """Whether both ways to open a connection refuse to."""
    return all(
        getattr(getattr(socket.socket, name), "blocks_network", False)
        for name in ("connect", "connect_ex")
    )


@cache
def _replayed(case: str, stage: str) -> AnalysisBundle:
    return replay_case(CASES / case, stage)


def replayed(case: str, stage: str = "initial") -> AnalysisBundle:
    """The bundle of `stage` of the recorded case `case`, replayed once.

    The first call replays and later calls return the same bundle. A replay that
    ran while connections were allowed would make the offline claim vacuous, so
    the call refuses to run then.
    """
    if not network_is_blocked():
        raise RuntimeError("a shared replay needs the network blocked")
    return _replayed(case, stage)
