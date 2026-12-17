"""The command line over the pipeline, with fake acquirers and no network."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from asago_stpa import cli
from asago_stpa.acquire.protocol import TransportError
from asago_stpa.model.ledger import Budgets
from asago_stpa.pipeline.obligations import OBLIGATIONS

INPUTS = Path(__file__).parent / "cases" / "payments-tools" / "inputs"


class Down:
    """An acquirer whose every request fails in transport."""

    async def acquire(self, request):
        raise TransportError("gateway down", notes=("down",), attempts=2)


def analyse_args(out: Path, *extra: str) -> list[str]:
    return [
        "analyse",
        "--use-case", str(INPUTS / "use-case.md"),
        "--risks", str(INPUTS / "risks.json"),
        "--replay", "unused.jsonl",
        "--out", str(out),
        *extra,
    ]  # fmt: skip


def test_method_lists_every_obligation_of_a_stage(capsys):
    assert cli.main(["method", "--stage", "4", "--format", "json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows and {r["stage"] for r in rows} == {4}
    assert len(rows) == len([o for o in OBLIGATIONS if o.stage == 4])


def test_method_prints_a_table_of_all_stages_by_default(capsys):
    assert cli.main(["method"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("| Stage | Obligation | Label | Title | Sources |")
    assert len(out.splitlines()) == len(OBLIGATIONS) + 2


def test_a_stage_outside_one_to_five_is_refused():
    assert cli.main(["method", "--stage", "6"]) == 2


@pytest.mark.parametrize("flag", ["0", "9", "x"])
def test_concurrency_is_one_to_eight(tmp_path, flag):
    assert cli.main(analyse_args(tmp_path / "o", "--concurrency", flag)) == 2


def test_both_commands_take_concurrency():
    parser = cli.build_parser()
    for command in ("analyse", "resolve"):
        base = {
            "analyse": ["--use-case", "u", "--risks", "r"],
            "resolve": ["--analysis", "a", "--resolutions", "r", "--person", "p"],
        }
        args = parser.parse_args(
            [command, *base[command], "--out", "o", "--concurrency", "3"]
        )  # fmt: skip
        assert args.concurrency == 3


@pytest.mark.parametrize("flag", ["0", "6", "x"])
def test_stage4_votes_is_one_to_five(tmp_path, flag):
    assert cli.main(analyse_args(tmp_path / "o", "--stage4-votes", flag)) == 2


def test_both_commands_take_stage4_votes_and_default_to_three():
    parser = cli.build_parser()
    base = {
        "analyse": ["--use-case", "u", "--risks", "r"],
        "resolve": ["--analysis", "a", "--resolutions", "r", "--person", "p"],
    }
    for command in ("analyse", "resolve"):
        plain = parser.parse_args([command, *base[command], "--out", "o"])
        five = parser.parse_args(
            [command, *base[command], "--out", "o", "--stage4-votes", "5"]
        )
        assert (plain.stage4_votes, five.stage4_votes) == (3, 5)


def test_batch_cap_is_a_noted_no_op(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "make_acquirer", lambda args, env: Down())
    cli.main(analyse_args(tmp_path / "o", "--batch-cap", "5"))
    assert "--batch-cap is deprecated" in capsys.readouterr().err


def test_a_run_without_batch_cap_prints_no_note(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "make_acquirer", lambda args, env: Down())
    cli.main(analyse_args(tmp_path / "o"))
    assert "deprecated" not in capsys.readouterr().err


def test_a_transport_failure_writes_the_state_before_it_and_exits_1(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(cli, "make_acquirer", lambda args, env: Down())
    out = tmp_path / "o"
    assert cli.main(analyse_args(out)) == 1
    assert (out / "analysis.json").exists() and not (out / "report.md").exists()
    assert cli.main(["validate", str(out / "analysis.json")]) == 0
    err = capsys.readouterr().err
    assert "note: the run stopped early:" in err and "error:" in err


def test_a_run_needs_a_replay_or_a_profile(tmp_path):
    args = analyse_args(tmp_path / "o")
    del args[args.index("--replay") : args.index("--replay") + 2]
    assert cli.main(args) == 2


def test_validate_reports_a_file_that_is_not_an_analysis(tmp_path, capsys):
    path = tmp_path / "a.json"
    path.write_text("{}")
    assert cli.main(["validate", str(path)]) == 1
    assert json.loads(capsys.readouterr().out)


def token_args(value: int | None) -> argparse.Namespace:
    return argparse.Namespace(max_tokens=value)


def test_the_token_cap_is_the_option_then_the_environment_then_none():
    env = {cli.MAX_TOKENS_ENV: "1234"}
    assert cli.token_cap(token_args(99), env) == 99
    assert cli.token_cap(token_args(None), env) == 1234
    assert cli.token_cap(token_args(None), {}) is None


@pytest.mark.parametrize("text", ["0", "-5", "abc", ""])
def test_a_bad_token_cap_in_the_environment_is_a_usage_error(text):
    with pytest.raises(ValueError, match="ASAGO_STPA_MAX_TOKENS"):
        cli.token_cap(token_args(None), {cli.MAX_TOKENS_ENV: text})


def test_the_environment_cap_reaches_the_budgets_and_a_bad_one_exits_two(
    tmp_path, monkeypatch
):
    monkeypatch.setenv(cli.MAX_TOKENS_ENV, "abc")
    assert cli.main(analyse_args(tmp_path / "o")) == 2
    budgets = cli.capped(
        Budgets(), None, cli.token_cap(token_args(None), {cli.MAX_TOKENS_ENV: "777"})
    )
    assert budgets.max_tokens == 777 and budgets.max_requests == Budgets().max_requests


def spent_bundle(exhausted: bool, tokens: int) -> SimpleNamespace:
    record = SimpleNamespace(input_tokens=tokens, output_tokens=0)
    return SimpleNamespace(
        run=SimpleNamespace(
            budget_exhausted=exhausted, budgets=Budgets(max_tokens=100)
        ),
        snapshot=SimpleNamespace(requests=(record,)),
    )


def test_the_summary_names_the_cap_that_stopped_the_run():
    assert cli.budget_line(spent_bundle(False, 5)) == "no"
    line = cli.budget_line(spent_bundle(True, 120))
    assert line == "yes (token_cap: the token cap of 100 is spent (120 used))"


def test_a_token_cap_halt_leaves_a_budget_exhausted_line_in_the_diagnostics(tmp_path):
    log = tmp_path / cli.DIAGNOSTICS_FILE
    cli.log_budget_stop(spent_bundle(True, 120), tmp_path)
    assert not log.exists()
    log.write_text('{"request_id":"r"}\n')
    cli.log_budget_stop(spent_bundle(False, 120), tmp_path)
    cli.log_budget_stop(spent_bundle(True, 120), tmp_path)
    first, last = (json.loads(x) for x in log.read_text().splitlines())
    assert first == {"request_id": "r"}
    assert last["event"] == "budget_exhausted" and last["reason"] == "token_cap"
