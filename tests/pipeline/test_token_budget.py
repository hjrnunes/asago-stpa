"""The token cap: the 80% warning, and the reason a spent cap reports."""

import logging

from helpers import budgets
from test_obligations import request, snapshot

from asago_stpa.model.ledger import Budgets, RequestRecord
from asago_stpa.pipeline.stage import Meter
from asago_stpa.pipeline.status import spent_cap_reason


def record(rid: str, tokens: int) -> RequestRecord:
    return request(tokens, 0).model_copy(update={"request_id": rid})


def warnings(caplog) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "asago_stpa.budget" and r.levelno == logging.WARNING
    ]


def test_the_default_token_cap_is_five_million():
    assert Budgets().max_tokens == 5_000_000


def test_the_warning_fires_once_when_use_reaches_eighty_percent(caplog):
    meter = Meter(budgets=budgets(tokens=1000))
    with caplog.at_level(logging.WARNING, logger="asago_stpa.budget"):
        meter.settle(record("a", 799))
        assert warnings(caplog) == []
        meter.settle(record("b", 1))
        (message,) = warnings(caplog)
        assert "800 of 1000" in message and "80%" in message
        meter.settle(record("c", 100))
        meter.settle(record("d", 100))
    assert len(warnings(caplog)) == 1


def test_a_run_that_stays_under_eighty_percent_does_not_warn(caplog):
    meter = Meter(budgets=budgets(tokens=1000))
    with caplog.at_level(logging.WARNING, logger="asago_stpa.budget"):
        meter.settle(record("a", 500))
    assert warnings(caplog) == [] and not meter.token_warned


def test_a_spent_token_cap_is_named_apart_from_the_request_cap():
    snap = snapshot().model_copy(update={"requests": (request(60, 40),)})
    assert spent_cap_reason(snap, Budgets(max_requests=5, max_tokens=100)) == (
        "token_cap",
        "the token cap of 100 is spent (100 used)",
    )
    assert spent_cap_reason(snap, Budgets(max_requests=1, max_tokens=100)) == (
        "request_cap",
        "the request cap of 1 is spent (1 made)",
    )
    assert spent_cap_reason(snap, Budgets(max_requests=5, max_tokens=101)) is None
