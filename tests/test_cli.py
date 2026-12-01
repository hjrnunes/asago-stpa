"""The asago-stpa command line, driven in process over the recorded cases.

Every run replays a recording, so no test needs a model or a network. A live
profile in a test names a made-up family, a host under .invalid and a key built
at run time, and a test that reaches the live path fails closed before any
request goes out.
"""

import asyncio
import hashlib
import io
import json
import logging
import re
import secrets
import socket
import tomllib
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from contract.builders import payments_partial
from ledger import ledger_helpers as h
from runner_helpers import ConstantAcquirer, CountingAcquirer, payments_run_input

from asago_stpa import cli
from asago_stpa.acquire.approval import ENV_VAR
from asago_stpa.cli import build_parser, load_analysis_input, main
from asago_stpa.contract import ContractError, ContractIssue, validate_bundle
from asago_stpa.export.bundle import coverage_rows
from asago_stpa.export.schema import schema_bytes
from asago_stpa.logic.trace import risk_branches
from asago_stpa.method.registry import ACTION_SPECS, method_digest
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.ledger import Budgets
from asago_stpa.prompts.render import template_hashes
from asago_stpa.runner import run
from asago_stpa.testing.cases import comparable, load_case

CASES_DIR = Path(__file__).parent / "cases"
CASES = sorted(path.parent for path in CASES_DIR.glob("*/analysis.json"))
CASE = CASES_DIR / "payments-tools"
PARTIAL = Path(__file__).parent / "fixtures" / "analysis" / "payments-partial.json"
SCHEMA = Path(__file__).parent.parent / "schema" / "stpa-analysis-v1.schema.json"
PYPROJECT = Path(__file__).parent.parent / "pyproject.toml"

OUT_OF_SCOPE = "Scheming or deliberately subversive model behaviour is out of scope."
TAG = re.compile(
    r"CWE-[0-9]|CAPEC-[0-9]|AML\.T[0-9]{4}|ATT&CK|MITRE ATLAS|OWASP|STRIDE"
)


@dataclass(frozen=True)
class Outcome:
    status: int
    out: str
    err: str


def run_cli(argv: list[str]) -> Outcome:
    """Run main in process and capture what it prints."""
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = main(argv)
    return Outcome(status, stdout.getvalue(), stderr.getvalue())


def case_args(case: Path, out: Path, *extra: str) -> list[str]:
    """The analyse command line for the inputs of a case: its catalog and every
    supporting document the case holds."""
    inputs = case / "inputs"
    args = [
        "analyse",
        "--use-case",
        str(inputs / "use-case.md"),
        "--risks",
        str(inputs / "risks.json"),
        "--out",
        str(out),
    ]
    if (inputs / "tools.json").exists():
        args += ["--tools", str(inputs / "tools.json"), "--tools-completeness"]
        args += ["complete"]
    for document in sorted((inputs / "supporting").glob("*")):
        args += ["--supporting", str(document)]
    return [*args, *extra]


def analyse_args(out: Path, *extra: str) -> list[str]:
    return case_args(CASE, out, *extra)


def replay_args(case: Path, out: Path, *extra: str) -> list[str]:
    return case_args(case, out, "--replay", str(case / "replay.jsonl"), *extra)


def read_bundle(path: Path) -> AnalysisBundle:
    return AnalysisBundle.model_validate_json(path.read_text())


def stamped_resolutions(case: Path, scratch: Path, digest_of: Path | None = None):
    """The case's resolutions with every entry stamped with the sha256 of the
    bytes of an analysis file: the case's checked-in analysis by default."""
    digest = hashlib.sha256((digest_of or case / "analysis.json").read_bytes())
    entries = yaml.safe_load((case / "resolutions.yaml").read_text())
    stamped = [{**entry, "bundle_sha256": digest.hexdigest()} for entry in entries]
    path = scratch / f"resolutions-{digest.hexdigest()[:8]}.yaml"
    path.write_text(yaml.safe_dump(stamped))
    return path


def resolve_args(
    analysis: Path, resolutions: Path, out: Path, *extra: str, person="case-reviewer"
) -> list[str]:
    return [
        "resolve",
        "--analysis",
        str(analysis),
        "--resolutions",
        str(resolutions),
        "--person",
        person,
        "--out",
        str(out),
        *extra,
    ]


@pytest.fixture
def empty_replay(tmp_path: Path) -> Path:
    path = tmp_path / "empty.jsonl"
    path.write_text("")
    return path


@pytest.fixture
def duplicate_risks(tmp_path: Path) -> Path:
    card = {"risk_id": "dup-1", "risk_name": "n", "risk_description": "d"}
    path = tmp_path / "risks.json"
    path.write_text(json.dumps([card, card]))
    return path


@dataclass(frozen=True)
class Replayed:
    out: Path
    again: Path
    first: Outcome
    second: Outcome


class Replays:
    """Each recorded case, analysed twice offline into its own directory the first
    time a test asks for it. The tests of one case share a worker, so a worker
    analyses only the cases that its tests name."""

    def __init__(self, factory: pytest.TempPathFactory) -> None:
        self._factory = factory
        self._runs: dict[str, Replayed] = {}

    def __getitem__(self, name: str) -> Replayed:
        if name not in self._runs:
            self._runs[name] = self._analyse(name)
        return self._runs[name]

    def _analyse(self, name: str) -> Replayed:
        case = CASES_DIR / name
        config = self._factory.mktemp("config")
        out = self._factory.mktemp(f"{name}-a")
        again = self._factory.mktemp(f"{name}-b")
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("XDG_CONFIG_HOME", str(config / "xdg"))
            patch.setenv("HOME", str(config / "home"))
            patch.delenv(ENV_VAR, raising=False)
            first = run_cli(replay_args(case, out))
            second = run_cli(replay_args(case, again))
        return Replayed(out, again, first, second)


@pytest.fixture(scope="module")
def replayed(tmp_path_factory: pytest.TempPathFactory) -> Replays:
    return Replays(tmp_path_factory)


def in_group(case: str) -> pytest.MarkDecorator:
    """Run the tests that read the analysis of `case` on one worker."""
    return pytest.mark.xdist_group(name=f"cli-{case}")


TOOLS_GROUP = in_group("payments-tools")

# Marks the tests that replay a recorded case through the command line. The
# mutation run leaves them out.
REPLAY_HEAVY = pytest.mark.replay_heavy


@pytest.fixture(
    params=[
        pytest.param(case.name, marks=in_group(case.name), id=case.name)
        for case in CASES
    ]
)
def done(request: pytest.FixtureRequest, replayed) -> tuple[Path, Replayed]:
    return CASES_DIR / request.param, replayed[request.param]


# analyse over every recorded case.


def test_every_recorded_case_is_covered():
    assert [case.name for case in CASES] == [
        "klarna-degraded",
        "payments-sparse",
        "payments-tools",
    ]


@TOOLS_GROUP
@REPLAY_HEAVY
def test_analyse_replays_case(replayed):
    ran = replayed[CASE.name]
    assert ran.first.status == 0
    assert comparable(read_bundle(ran.out / "analysis.json")) == comparable(
        read_bundle(CASE / "analysis.json")
    )


@REPLAY_HEAVY
def test_analyse_reproduces_each_recording_byte_stably(done):
    case, ran = done
    assert ran.first.status == 0
    assert sorted(path.name for path in ran.out.iterdir()) == [
        "analysis.json",
        "report.md",
    ]
    bundle = read_bundle(ran.out / "analysis.json")
    lines = ran.first.out.splitlines()
    assert lines == [
        f"run status: {bundle.run.status}",
        f"handoff status: {bundle.handoff.status}",
        f"requests: {bundle.run.requests}",
        f"questions: {bundle.run.questions}",
    ]
    assert comparable(bundle) == comparable(read_bundle(case / "analysis.json"))
    check = run_cli(["validate", str(ran.out / "analysis.json")])
    assert (check.status, json.loads(check.out)) == (0, [])
    for name in ("analysis.json", "report.md"):
        assert (ran.out / name).read_bytes() == (ran.again / name).read_bytes()
    assert ran.second.out == ran.first.out


@REPLAY_HEAVY
def test_the_cli_builds_the_input_a_case_was_recorded_with(done):
    case, _ = done
    args = build_parser().parse_args(replay_args(case, case / "unused"))
    assert load_analysis_input(args) == load_case(case).input


@REPLAY_HEAVY
def test_replay_pins_the_replay_file_it_used(done):
    case, ran = done
    replay = read_bundle(ran.out / "analysis.json").run.replay
    assert replay is not None
    assert (
        replay.file_sha256
        == hashlib.sha256((case / "replay.jsonl").read_bytes()).hexdigest()
    )
    assert replay.fallbacks == 0 and replay.hits > 0


@REPLAY_HEAVY
def test_outputs_carry_no_taxonomy_tag_and_the_out_of_scope_line(done):
    case, ran = done
    document = json.loads((ran.out / "analysis.json").read_text())
    assert document["out_of_scope"] == [OUT_OF_SCOPE]
    report = (ran.out / "report.md").read_text()
    assert OUT_OF_SCOPE in report
    inputs = "\n".join(
        p.read_text() for p in (case / "inputs").rglob("*") if p.is_file()
    )
    for name in ("analysis.json", "report.md"):
        found = TAG.findall((ran.out / name).read_text())
        assert [tag for tag in found if tag not in inputs] == []


@REPLAY_HEAVY
def test_default_runs_never_exhaust_a_budget(done):
    _, ran = done
    run = read_bundle(ran.out / "analysis.json").run
    assert run.budget_exhausted is False
    assert run.budgets.batch_child_cap == 25
    assert "InvariantError" not in ran.first.err


@REPLAY_HEAVY
def test_a_request_budget_stops_each_case_with_an_honest_status(done, tmp_path):
    case, _ = done
    result = run_cli(replay_args(case, tmp_path, "--max-requests", "2"))
    assert result.status == 0 and "InvariantError" not in result.err
    bundle = read_bundle(tmp_path / "analysis.json")
    assert bundle.run.requests == 2 and bundle.run.budget_exhausted
    assert bundle.run.status == "incomplete"
    assert bundle.handoff.status in ("partial", "blocked")
    assert run_cli(["validate", str(tmp_path / "analysis.json")]).status == 0
    status = (tmp_path / "report.md").read_text().split("## Status")[1].split("##")[0]
    assert "- Run status: incomplete" in status and "- Model requests: 2" in status
    assert "a budget stopped it" in result.err


def test_max_requests_limits_the_run(tmp_path):
    args = analyse_args(
        tmp_path, "--replay", str(CASE / "replay.jsonl"), "--max-requests", "2"
    )
    assert main(args) == 0
    b = read_bundle(tmp_path / "analysis.json")
    assert (
        b.run.requests == 2 and b.run.budget_exhausted and b.run.status == "incomplete"
    )


def test_max_tokens_stops_a_run_at_the_token_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli, "make_acquirer", lambda args, env: CountingAcquirer(tokens_per_call=600)
    )
    args = analyse_args(
        tmp_path, "--replay", str(CASE / "replay.jsonl"), "--max-tokens", "1000"
    )
    assert main(args) == 0
    run = read_bundle(tmp_path / "analysis.json").run
    assert (run.requests, run.budget_exhausted, run.status) == (2, True, "incomplete")
    assert (run.budgets.max_tokens, run.budgets.max_requests) == (1000, 400)


def test_a_run_without_max_tokens_keeps_the_default_token_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli, "make_acquirer", lambda args, env: CountingAcquirer(tokens_per_call=600)
    )
    args = analyse_args(tmp_path, "--replay", str(CASE / "replay.jsonl"))
    assert main([*args, "--max-requests", "3"]) == 0
    budgets = read_bundle(tmp_path / "analysis.json").run.budgets
    assert (budgets.max_tokens, budgets.max_requests) == (3_000_000, 3)


@pytest.mark.parametrize("value", ["0", "-5", "many", "1.5"])
def test_max_tokens_wants_a_positive_integer(tmp_path, value):
    args = analyse_args(tmp_path / "o", "--max-tokens", value)
    result = run_cli(args)
    assert result.status == 2 and "positive integer" in result.err
    assert not (tmp_path / "o").exists()


def test_the_caps_are_set_one_by_one_or_together():
    held = cli.Budgets()
    assert cli.capped(held, None, None) == held
    assert cli.capped(held, 7, None) == held.model_copy(update={"max_requests": 7})
    assert cli.capped(held, None, 5_000_000) == held.model_copy(
        update={"max_tokens": 5_000_000}
    )
    both = cli.capped(held, 7, 9)
    assert (both.max_requests, both.max_tokens) == (7, 9)
    assert both.batch_child_cap == held.batch_child_cap


@pytest.mark.parametrize("value", ["0", "-5", "many", "1.5", "4097"])
def test_max_passes_wants_an_integer_from_one_to_the_limit(tmp_path, value):
    result = run_cli(analyse_args(tmp_path / "o", "--max-passes", value))
    assert result.status == 2 and "--max-passes" in result.err
    assert not (tmp_path / "o").exists()


@pytest.mark.parametrize("value", ["1", "4096"])
def test_max_passes_takes_the_ends_of_its_range(value):
    parsed = build_parser().parse_args(
        ["analyse", "--use-case", "u", "--risks", "r", "--out", "o"]
        + ["--max-passes", value]
    )
    assert parsed.max_passes == int(value)


def test_max_passes_sets_the_pass_cap_and_keeps_the_others():
    held = cli.Budgets(max_passes=10)
    assert cli.capped(held, None, None, None) == held
    raised = cli.capped(held, None, None, 500)
    assert raised == held.model_copy(update={"max_passes": 500})
    assert cli.Budgets().max_passes == 64


def test_resolve_takes_max_passes_like_analyse():
    parsed = build_parser().parse_args(
        ["resolve", "--analysis", "a.json", "--resolutions", "r.yaml"]
        + ["--person", "someone", "--out", "o", "--max-passes", "300"]
    )
    assert parsed.max_passes == 300


def test_a_run_without_max_passes_keeps_the_default_pass_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli, "make_acquirer", lambda args, env: CountingAcquirer(tokens_per_call=600)
    )
    args = analyse_args(tmp_path, "--replay", str(CASE / "replay.jsonl"))
    assert main([*args, "--max-requests", "3"]) == 0
    assert read_bundle(tmp_path / "analysis.json").run.budgets.max_passes == 64


def test_max_passes_is_recorded_in_the_budgets_of_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli, "make_acquirer", lambda args, env: CountingAcquirer(tokens_per_call=600)
    )
    args = analyse_args(tmp_path, "--replay", str(CASE / "replay.jsonl"))
    assert main([*args, "--max-requests", "3", "--max-passes", "300"]) == 0
    assert read_bundle(tmp_path / "analysis.json").run.budgets.max_passes == 300


@REPLAY_HEAVY
def test_resolve_overrides_the_pass_cap_of_the_analysis_and_keeps_it_otherwise(
    tmp_path,
):
    document = json.loads((CASE / "analysis.json").read_text())
    document["run"]["budgets"]["max_passes"] = 7
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(document))
    res = stamped_resolutions(CASE, tmp_path, analysis)
    cap = ["--max-requests", str(document["run"]["requests"] + 2)]
    for name, extra, expected in (
        ("kept", [], 7),
        ("raised", ["--max-passes", "99"], 99),
    ):
        args = resolve_args(
            analysis, res, tmp_path / name, "--replay", str(CASE / "replay.jsonl")
        )
        assert run_cli([*args, *cap, *extra]).status == 0
        bundle = read_bundle(tmp_path / name / "analysis.json")
        assert bundle.run.budgets.max_passes == expected


def test_resolve_takes_max_tokens_like_analyse():
    parsed = build_parser().parse_args(
        [
            "resolve",
            "--analysis",
            "a.json",
            "--resolutions",
            "r.yaml",
            "--person",
            "someone",
            "--out",
            "o",
            "--max-tokens",
            "5000000",
        ]
    )
    assert parsed.max_tokens == 5_000_000 and parsed.max_requests is None


@REPLAY_HEAVY
def test_every_case_bundle_agrees_with_its_snapshot(done, tmp_path):
    case, ran = done
    bundles = [ran.out / "analysis.json", case / "analysis.json"]
    bundles += [case / "analysis-resolved.json"] * (
        case / "analysis-resolved.json"
    ).exists()
    for path in bundles:
        check = run_cli(["validate", str(path)])
        assert (check.status, json.loads(check.out)) == (0, [])
        bundle = read_bundle(path)
        assert coverage_rows(bundle.snapshot) == bundle.coverage
        assert bundle.funnel == risk_branches(bundle.snapshot)


@REPLAY_HEAVY
def test_questions_runs_and_digests_agree_with_the_registry(done):
    _, ran = done
    bundle = read_bundle(ran.out / "analysis.json")
    kinds = {spec.name: spec.kind for spec in ACTION_SPECS}
    assert {q.key.action for q in bundle.snapshot.questions} <= {
        name for name, kind in kinds.items() if kind == "judgement"
    }
    runs = {run.action for run in bundle.snapshot.deterministic_runs}
    assert runs <= {name for name, kind in kinds.items() if kind == "deterministic"}
    assert bundle.run.method_digest == method_digest()
    assert bundle.run.template_hashes == template_hashes()


# The run status the command reports.


@TOOLS_GROUP
@REPLAY_HEAVY
def test_a_run_with_stale_unenumerated_work_reports_incomplete_and_partial(replayed):
    ran = replayed["payments-tools"]
    assert ran.first.status == 0
    assert ran.first.out.splitlines()[:2] == [
        "run status: incomplete",
        "handoff status: partial",
    ]
    assert "note: the run is incomplete" in ran.first.err
    assert "unfinished question" in ran.first.err and "open conflict" in ran.first.err


@in_group("klarna-degraded")
@REPLAY_HEAVY
def test_a_closed_run_prints_no_incomplete_note(replayed):
    ran = replayed["klarna-degraded"]
    assert ran.first.out.splitlines()[0] == "run status: closed_with_unknowns"
    assert ran.first.err == ""


# The note of a run that a question holds.

HELD_NOTE = (
    "note: the run is incomplete: 0 unfinished questions, 0 open conflicts; "
    "the handoff is partial; held by define_scope|doc-use-case|"
)


def test_the_note_of_a_run_that_a_question_holds_names_the_question():
    assert cli.incomplete_note(h.held_bundle()) == HELD_NOTE


def test_the_note_of_another_incomplete_run_is_what_it_was():
    bundle = payments_partial()
    assert cli.held_note(bundle.snapshot) == ""
    assert cli.incomplete_note(bundle) == (
        "note: the run is incomplete: 0 unfinished questions, 1 open conflicts; "
        "the handoff is partial"
    )


def test_a_run_of_invalid_replies_prints_the_note_with_the_questions_that_hold_it(
    tmp_path, capsys
):
    inp = payments_run_input()
    acquirer = ConstantAcquirer("not json")
    result = asyncio.run(run(inp, acquirer, Budgets()))
    assert cli.publish_run(result, inp, Budgets(), acquirer, tmp_path) == 0
    printed = capsys.readouterr()
    assert printed.out.splitlines()[:2] == [
        "run status: incomplete",
        "handoff status: blocked",
    ]
    head = (
        "note: the run is incomplete: 0 unfinished questions, 0 open conflicts; "
        "the handoff is blocked; held by define_scope|doc-use-case|, "
        "classify_source_spans|SP-1|, "
    )
    assert printed.err.startswith(head)
    assert printed.err.count("classify_source_spans|SP-") == 4
    assert printed.err.endswith(" and 56 more\n")
    assert validate_bundle(json.loads((tmp_path / "analysis.json").read_text())) == ()


# resolve.


@REPLAY_HEAVY
def test_resolve_reproduces_the_resolved_recording(tmp_path):
    assert (
        main(
            [
                "resolve",
                "--analysis",
                str(CASE / "analysis.json"),
                "--resolutions",
                str(stamped_resolutions(CASE, tmp_path)),
                "--person",
                "case-reviewer",
                "--out",
                str(tmp_path / "r"),
                "--replay",
                str(CASE / "replay.jsonl"),
            ]
        )
        == 0
    )
    resolved = read_bundle(tmp_path / "r/analysis.json")
    assert comparable(resolved) == comparable(
        read_bundle(CASE / "analysis-resolved.json")
    )
    assert resolved.handoff.status == "complete"
    assert sorted(p.name for p in (tmp_path / "r").iterdir()) == [
        "analysis.json",
        "report.md",
    ]


@pytest.fixture(scope="module")
def stage_one(replayed) -> Path:
    return replayed[CASE.name].out


@pytest.fixture(scope="module")
def stage_two(stage_one, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The payments case after a person resolved its conflict, from the analysis
    the command itself wrote."""
    scratch = tmp_path_factory.mktemp("stage-two-input")
    out = tmp_path_factory.mktemp("stage-two")
    res = stamped_resolutions(CASE, scratch, stage_one / "analysis.json")
    args = resolve_args(
        stage_one / "analysis.json", res, out, "--replay", str(CASE / "replay.jsonl")
    )
    assert run_cli(args).status == 0
    return out


@REPLAY_HEAVY
def test_resolve_keeps_the_budgets_of_the_analysis_and_caps_the_whole_run(tmp_path):
    document = json.loads((CASE / "analysis.json").read_text())
    document["run"]["budgets"]["max_tokens"] = 4_000_000
    analysis = tmp_path / "analysis.json"
    analysis.write_text(json.dumps(document))
    res = stamped_resolutions(CASE, tmp_path, analysis)
    args = resolve_args(
        analysis, res, tmp_path / "r", "--replay", str(CASE / "replay.jsonl")
    )
    # The cap counts the requests of the analysis too: it leaves four new ones.
    cap = document["run"]["requests"] + 4
    assert run_cli([*args, "--max-requests", str(cap)]).status == 0
    bundle = read_bundle(tmp_path / "r" / "analysis.json")
    assert bundle.run.budgets.max_tokens == 4_000_000
    assert bundle.run.requests == cap and bundle.run.budget_exhausted


@TOOLS_GROUP
@REPLAY_HEAVY
def test_a_conflict_blocks_work_until_a_person_resolves_it(stage_one, stage_two):
    first = read_bundle(stage_one / "analysis.json")
    assert first.handoff.status == "partial" and first.run.status == "incomplete"
    assert first.snapshot.claim_conflicts and first.handoff.ineligible
    conflict = first.snapshot.claim_conflicts[0].id
    blocked = (
        (stage_one / "report.md").read_text().split("## Conflicts and blocked work")[1]
    )
    assert conflict in blocked
    second = read_bundle(stage_two / "analysis.json")
    assert second.handoff.status == "complete" and not second.handoff.ineligible
    assert set(first.handoff.loss_scenarios) <= set(second.handoff.loss_scenarios)
    assert second.run.requests > first.run.requests
    assert any(f.rule == "context.stale_window" for f in second.snapshot.findings)
    assert not {q.status for q in second.snapshot.questions} & {
        "stale",
        "blocked_conflict",
    }
    assert run_cli(["validate", str(stage_two / "analysis.json")]).status == 0


def refused(stage_one: Path, tmp_path: Path, how: str) -> list[str]:
    analysis = stage_one / "analysis.json"
    entries = yaml.safe_load(stamped_resolutions(CASE, tmp_path, analysis).read_text())
    person = "case-reviewer"
    if how == "foreign":
        entries = [{**e, "bundle_sha256": "0" * 64} for e in entries]
    if how == "stale":
        entries = [
            {**e, "claims": [[c, r + 1] for c, r in e["claims"]]} for e in entries
        ]
    if how == "llm":
        person = "llm"
    path = tmp_path / "entries.yaml"
    path.write_text(yaml.safe_dump(entries))
    return resolve_args(
        analysis,
        path,
        tmp_path / "o",
        "--replay",
        str(CASE / "replay.jsonl"),
        person=person,
    )


@TOOLS_GROUP
@pytest.mark.parametrize(
    ("how", "message"),
    [
        ("foreign", "another analysis"),
        ("stale", "stale decision"),
        ("llm", "acquirer"),
    ],
)
@REPLAY_HEAVY
def test_foreign_stale_and_machine_decisions_are_refused(
    stage_one, tmp_path, how, message
):
    result = run_cli(refused(stage_one, tmp_path, how))
    assert result.status == 2
    assert result.err.startswith("error:") and message in result.err
    assert not (tmp_path / "o").exists()


@TOOLS_GROUP
@REPLAY_HEAVY
def test_a_resolved_conflict_is_not_resolved_again(stage_two, tmp_path):
    again = stamped_resolutions(CASE, tmp_path, stage_two / "analysis.json")
    args = resolve_args(
        stage_two / "analysis.json",
        again,
        tmp_path / "C",
        "--replay",
        str(CASE / "replay.jsonl"),
    )
    result = run_cli(args)
    assert result.status == 2 and result.err.startswith("error:")
    assert not (tmp_path / "C").exists()


@TOOLS_GROUP
@REPLAY_HEAVY
def test_resolve_needs_a_person(stage_one, tmp_path):
    res = stamped_resolutions(CASE, tmp_path, stage_one / "analysis.json")
    args = resolve_args(
        stage_one / "analysis.json",
        res,
        tmp_path / "o",
        "--replay",
        str(CASE / "replay.jsonl"),
    )
    args.remove("--person")
    args.remove("case-reviewer")
    result = run_cli(args)
    assert result.status == 2 and "--person" in result.err


def test_resolve_refuses_a_file_that_is_not_a_valid_analysis(tmp_path):
    bad = tmp_path / "analysis.json"
    bad.write_text(json.dumps({"schema_version": "stpa-analysis/999"}))
    res = stamped_resolutions(CASE, tmp_path)
    result = run_cli(
        resolve_args(bad, res, tmp_path / "o", "--replay", str(CASE / "replay.jsonl"))
    )
    assert result.status == 2 and "not a valid analysis" in result.err
    bad.write_text("not json")
    result = run_cli(
        resolve_args(bad, res, tmp_path / "o", "--replay", str(CASE / "replay.jsonl"))
    )
    assert result.status == 2 and "invalid JSON" in result.err
    assert not (tmp_path / "o").exists()


# Usage and input errors.


def test_input_error_exits_2(tmp_path, duplicate_risks):
    args = analyse_args(tmp_path, "--replay", str(CASE / "replay.jsonl"))
    args[args.index("--risks") + 1] = str(duplicate_risks)
    assert main(args) == 2


def write_duplicate_risks(tmp: Path) -> None:
    card = {"risk_id": "dup-1", "risk_name": "n", "risk_description": "d"}
    (tmp / "dup.json").write_text(json.dumps([card, card]))


def usage_errors(tmp: Path) -> dict[str, list[str]]:
    inputs = CASE / "inputs"
    replay = str(CASE / "replay.jsonl")
    base = [
        "--use-case",
        str(inputs / "use-case.md"),
        "--risks",
        str(inputs / "risks.json"),
    ]
    out = ["--out", str(tmp / "o")]
    duplicate = tmp / "dup.json"
    return {
        "unknown command": ["frobnicate"],
        "no out": ["analyse", *base, "--replay", replay],
        "missing use case": [
            "analyse",
            "--use-case",
            str(tmp / "no.md"),
            "--risks",
            str(inputs / "risks.json"),
            *out,
            "--replay",
            replay,
        ],
        "no replay or profile": ["analyse", *base, *out],
        "tools without completeness": [
            "analyse",
            *base,
            "--tools",
            str(inputs / "tools.json"),
            *out,
            "--replay",
            replay,
        ],
        "completeness without tools": [
            "analyse",
            *base,
            "--tools-completeness",
            "complete",
            *out,
            "--replay",
            replay,
        ],
        "profile without profiles": ["analyse", *base, *out, "--profile", "fam-alpha"],
        "approved without profile": [
            "analyse",
            *base,
            *out,
            "--replay",
            replay,
            "--approved-profiles",
            str(tmp / "ap.toml"),
        ],
        "profiles without profile": [
            "analyse",
            *base,
            *out,
            "--replay",
            replay,
            "--profiles",
            str(tmp / "p.yaml"),
        ],
        "record without profile": [
            "analyse",
            *base,
            *out,
            "--replay",
            replay,
            "--record",
            str(tmp / "r.jsonl"),
        ],
        "batch cap too high": [
            "analyse",
            *base,
            *out,
            "--replay",
            str(tmp / "missing.jsonl"),
            "--batch-cap",
            "40",
        ],
        "batch cap too low": [
            "analyse",
            *base,
            *out,
            "--replay",
            replay,
            "--batch-cap",
            "19",
        ],
        "batch cap not a number": [
            "analyse",
            *base,
            *out,
            "--replay",
            replay,
            "--batch-cap",
            "many",
        ],
        "no requests allowed": [
            "analyse",
            *base,
            *out,
            "--replay",
            replay,
            "--max-requests",
            "0",
        ],
        "out is a file": [
            "analyse",
            *base,
            "--out",
            str(duplicate),
            "--replay",
            replay,
        ],
        "duplicate risk id": [
            "analyse",
            "--use-case",
            str(inputs / "use-case.md"),
            "--risks",
            str(duplicate),
            *out,
            "--replay",
            replay,
        ],
        "missing replay file": [
            "analyse",
            *base,
            *out,
            "--replay",
            str(tmp / "missing.jsonl"),
        ],
        "replay file is not a replay": [
            "analyse",
            *base,
            *out,
            "--replay",
            str(duplicate),
        ],
        "missing supporting file": [
            "analyse",
            *base,
            *out,
            "--replay",
            replay,
            "--supporting",
            str(tmp / "s.md"),
        ],
        "unknown method format": ["method", "--format", "xml"],
        "unknown method step": ["method", "--step", "nothing"],
        "missing analysis": [
            "resolve",
            "--analysis",
            str(tmp / "missing.json"),
            "--resolutions",
            str(CASE / "resolutions.yaml"),
            "--person",
            "case-reviewer",
            "--out",
            str(tmp / "o12"),
            "--replay",
            replay,
        ],
        "validate nothing": ["validate"],
    }


@pytest.mark.parametrize("name", list(usage_errors(Path("x"))))
def test_usage_and_input_errors_exit_2_and_write_nothing(tmp_path, name):
    write_duplicate_risks(tmp_path)
    result = run_cli(usage_errors(tmp_path)[name])
    assert result.status == 2
    assert "error:" in result.err and "Traceback" not in result.err
    assert not (tmp_path / "o" / "analysis.json").exists()
    assert not (tmp_path / "o12").exists()


def test_a_duplicate_risk_id_is_named(tmp_path):
    write_duplicate_risks(tmp_path)
    assert "dup-1" in run_cli(usage_errors(tmp_path)["duplicate risk id"]).err


def test_a_missing_supporting_file_is_an_input_error(tmp_path):
    write_duplicate_risks(tmp_path)
    result = run_cli(usage_errors(tmp_path)["missing supporting file"])
    assert "s.md" in result.err


@pytest.mark.parametrize("cap", ["20", "30"])
def test_the_batch_cap_bounds_are_accepted(tmp_path, cap):
    result = run_cli(
        analyse_args(
            tmp_path / "o", "--replay", str(CASE / "replay.jsonl"), "--batch-cap", cap
        )
    )
    assert result.status in (0, 1)


def test_batch_cap_out_of_range_is_rejected(tmp_path):
    assert main(analyse_args(tmp_path, "--replay", "r", "--batch-cap", "40")) == 2


def test_main_returns_the_exit_code_of_argparse(capsys):
    assert main(["--help"]) == 0
    assert "analyse" in capsys.readouterr().out
    assert main([]) == 2
    assert main(["analyse", "--help"]) == 0
    assert "--supporting" in capsys.readouterr().out


def test_an_exit_status_without_a_number_is_a_failure():
    assert cli.exit_status(SystemExit(None)) == 0
    assert cli.exit_status(SystemExit("text")) == 1
    assert cli.exit_status(SystemExit(2)) == 2


# Replay misses and loop bounds.


def test_replay_miss_without_profile_exits_1_and_writes_nothing(tmp_path, empty_replay):
    result = run_cli(analyse_args(tmp_path / "o", "--replay", str(empty_replay)))
    assert result.status == 1
    assert result.err.startswith("error: no recorded reply")
    assert "Traceback" not in result.err
    assert not (tmp_path / "o").exists()


def test_a_miss_in_a_later_request_writes_nothing(tmp_path):
    case = CASES_DIR / "payments-sparse"
    first = (case / "replay.jsonl").read_text().splitlines()[0]
    short = tmp_path / "short.jsonl"
    short.write_text(first + "\n")
    result = run_cli(case_args(case, tmp_path / "o", "--replay", str(short)))
    assert result.status == 1
    assert not (tmp_path / "o").exists()


@REPLAY_HEAVY
def test_resolve_replay_miss_exits_1_and_writes_nothing(tmp_path, empty_replay):
    res = stamped_resolutions(CASE, tmp_path)
    result = run_cli(
        resolve_args(
            CASE / "analysis.json", res, tmp_path / "r", "--replay", str(empty_replay)
        )
    )
    assert result.status == 1 and not (tmp_path / "r").exists()


def test_a_bound_a_correct_run_never_reaches_exits_1(tmp_path, monkeypatch):
    monkeypatch.setattr("asago_stpa.runner.settle_bound", lambda: 0)
    result = run_cli(
        analyse_args(tmp_path / "o", "--replay", str(CASE / "replay.jsonl"))
    )
    assert result.status == 1 and "did not settle" in result.err
    assert not (tmp_path / "o").exists()


def test_an_output_that_breaks_the_contract_exits_1_and_keeps_only_a_diagnostic(
    tmp_path, monkeypatch
):
    def forged(bundle, report, out):
        raise ContractError(
            (ContractIssue(code="handoff.mismatch", path="/handoff", detail="x"),)
        )

    monkeypatch.setattr(cli, "render_report", lambda bundle: "")
    monkeypatch.setattr(cli, "write_outputs", forged)
    args = analyse_args(
        tmp_path / "o", "--replay", str(CASE / "replay.jsonl"), "--max-requests", "1"
    )
    result = run_cli(args)
    assert result.status == 1 and "handoff.mismatch" in result.err
    assert sorted(p.name for p in (tmp_path / "o").iterdir()) == [
        "failed-snapshot.json"
    ]
    kept = json.loads((tmp_path / "o" / "failed-snapshot.json").read_text())
    assert kept["diagnostic_only"] is True
    assert kept["issues"] and kept["bundle"]["run"]


# validate, schema and method.


def test_validate_and_schema(capsys, tmp_path):
    assert main(["validate", str(PARTIAL)]) == 0
    forged = json.loads(PARTIAL.read_text())
    forged["handoff"]["loss_scenarios"].append("LS-3")
    (tmp_path / "f.json").write_text(json.dumps(forged))
    capsys.readouterr()
    assert main(["validate", str(tmp_path / "f.json")]) == 1
    assert json.loads(capsys.readouterr().out)[0]["code"] == "handoff.mismatch"
    main(["schema"])
    assert capsys.readouterr().out.encode() == SCHEMA.read_bytes()


def test_validate_prints_an_empty_list_for_a_valid_bundle(capsys):
    assert main(["validate", str(PARTIAL)]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_validate_exits_2_for_a_file_it_cannot_read(tmp_path):
    missing = run_cli(["validate", str(tmp_path / "missing.json")])
    assert missing.status == 2 and missing.err.startswith("error:")
    (tmp_path / "bad.json").write_text("{")
    bad = run_cli(["validate", str(tmp_path / "bad.json")])
    assert bad.status == 2 and "invalid JSON" in bad.err
    (tmp_path / "binary.json").write_bytes(b"\xff\xfe\x00\xd8")
    assert run_cli(["validate", str(tmp_path / "binary.json")]).status == 2


def test_validate_reports_a_document_that_is_not_an_object(tmp_path):
    (tmp_path / "list.json").write_text("[]")
    result = run_cli(["validate", str(tmp_path / "list.json")])
    assert result.status == 1 and json.loads(result.out)[0]["code"].startswith("schema")


def test_schema_prints_the_published_bytes_unchanged(capsys):
    assert main(["schema"]) == 0
    assert capsys.readouterr().out.encode() == schema_bytes() == SCHEMA.read_bytes()


def test_method_lists_66(capsys):
    main(["method", "--format", "json"])
    assert len(json.loads(capsys.readouterr().out)) == 66


def test_method_json_matches_the_registry(capsys):
    assert main(["method", "--format", "json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert all(
        set(row) == {"name", "title", "kind", "label", "sources"} for row in rows
    )
    assert [row["name"] for row in rows] == [spec.name for spec in ACTION_SPECS]
    assert Counter(r["kind"] for r in rows) == {"judgement": 45, "deterministic": 21}
    assert Counter(r["label"] for r in rows) == {
        "transcription": 24,
        "operationalisation": 35,
        "ours": 7,
    }
    first = ACTION_SPECS[0]
    assert rows[0]["sources"] == [
        {"source": c.source, "locator": c.locator} for c in first.sources
    ]


def test_method_markdown_names_every_action(capsys):
    assert main(["method", "--format", "md"]) == 0
    text = capsys.readouterr().out
    assert all(spec.name in text for spec in ACTION_SPECS)
    assert main(["method"]) == 0 and capsys.readouterr().out == text


@pytest.mark.parametrize(
    ("step", "rows"),
    [
        ("define_purpose", 13),
        ("model_control_structure", 19),
        ("identify_ucas", 17),
        ("identify_loss_scenarios", 13),
        ("derive_requirements", 3),
        ("all", 1),
    ],
)
def test_method_step_lists_its_actions(capsys, step, rows):
    assert main(["method", "--step", step, "--format", "json"]) == 0
    names = [row["name"] for row in json.loads(capsys.readouterr().out)]
    assert len(names) == rows
    assert (step == "all") == ("check_claim_conflicts" in names)


def test_the_package_installs_the_console_script():
    scripts = tomllib.loads(PYPROJECT.read_text())["project"]["scripts"]
    assert scripts["asago-stpa"] == "asago_stpa.cli:main"
    assert callable(main)


# Supporting documents.


def test_supporting_files_repeat_and_are_pinned_as_supporting_sources(tmp_path):
    first, second = tmp_path / "s1.md", tmp_path / "s2.md"
    first.write_text("One.")
    second.write_text("Two.")
    base = [
        "analyse",
        "--use-case",
        str(CASE / "inputs/use-case.md"),
        "--risks",
        str(CASE / "inputs/risks.json"),
        "--out",
        str(tmp_path / "o"),
        "--replay",
        str(CASE / "replay.jsonl"),
    ]
    args = build_parser().parse_args(
        [*base, "--supporting", str(first), "--supporting", str(second)]
    )
    held = load_analysis_input(args).supporting_sources
    assert [(d.kind, d.id, d.text) for d in held] == [
        ("supporting", "doc-s1", "One."),
        ("supporting", "doc-s2", "Two."),
    ]
    assert load_analysis_input(build_parser().parse_args(base)).supporting_sources == ()


def test_two_documents_with_one_id_are_refused(tmp_path):
    first = tmp_path / "a" / "note.md"
    second = tmp_path / "b" / "note.md"
    for path in (first, second):
        path.parent.mkdir()
        path.write_text("x")
    args = case_args(
        CASES_DIR / "payments-sparse",
        tmp_path / "o",
        "--replay",
        "r",
        "--supporting",
        str(first),
        "--supporting",
        str(second),
    )
    result = run_cli(args)
    assert result.status == 2 and "doc-note" in result.err
    args = case_args(
        CASES_DIR / "payments-sparse",
        tmp_path / "o",
        "--replay",
        "r",
        "--supporting",
        str(tmp_path / "a" / "note.md"),
    )
    (tmp_path / "use-case.md").write_text("x")
    clash = [*args[:-1], str(tmp_path / "use-case.md")]
    assert run_cli(clash).status == 2


def test_a_tool_catalog_that_is_not_utf8_text_is_an_input_error(tmp_path):
    binary = tmp_path / "tools.json"
    binary.write_bytes(b"\xff\xfe")
    args = case_args(
        CASES_DIR / "payments-sparse",
        tmp_path / "o",
        "--replay",
        "r",
        "--tools",
        str(binary),
        "--tools-completeness",
        "partial",
    )
    result = run_cli(args)
    assert result.status == 2 and "UTF-8" in result.err


def test_a_partial_catalog_is_pinned_as_partial(tmp_path):
    args = case_args(
        CASES_DIR / "payments-sparse",
        tmp_path / "o",
        "--replay",
        "r",
        "--tools",
        str(CASE / "inputs/tools.json"),
        "--tools-completeness",
        "partial",
    )
    parsed = build_parser().parse_args(args)
    assert load_analysis_input(parsed).tools.completeness == "partial"


# Live runs: approval comes first.

API_KEY = "sk-test-" + secrets.token_hex(12)


@pytest.fixture
def fam_profiles(tmp_path: Path) -> Path:
    entry = {"base_url": "http://a.invalid/v1", "model": "model-a", "api_key": API_KEY}
    path = tmp_path / "profiles.yaml"
    path.write_text(yaml.safe_dump({"fam-alpha": entry}))
    return path


@pytest.fixture
def no_secret_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args, **kwargs):
        raise AssertionError("a profile was read before approval")

    monkeypatch.setattr(cli, "load_profile", refuse)
    monkeypatch.setattr(cli, "LlmAcquirer", refuse)


def live(tmp_path: Path, profiles: Path, *extra: str) -> list[str]:
    return analyse_args(
        tmp_path / "o", "--profile", "fam-alpha", "--profiles", str(profiles), *extra
    )


def test_live_run_without_approval_file_exits_2(
    tmp_path, capsys, fam_profiles, no_secret_read
):
    assert main(live(tmp_path, fam_profiles)) == 2
    assert "approved-profiles file not found" in capsys.readouterr().err
    assert not (tmp_path / "o" / "analysis.json").exists()


def test_unlisted_profile_exits_2(tmp_path, capsys, fam_profiles, no_secret_read):
    ap = tmp_path / "ap.toml"
    ap.write_text('families = ["fam-beta"]\n')
    args = live(tmp_path, fam_profiles, "--approved-profiles", str(ap))
    assert main(args) == 2
    assert "profile not approved: fam-alpha" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


@TOOLS_GROUP
@REPLAY_HEAVY
def test_replay_only_needs_no_approval_file(tmp_path, replayed, monkeypatch):
    assert replayed[CASE.name].first.status == 0

    def refuse(*args, **kwargs):
        raise AssertionError("a replay-only run looked for the approval file")

    monkeypatch.setattr(cli, "approved_profiles_path", refuse)
    args = analyse_args(
        tmp_path, "--replay", str(CASE / "replay.jsonl"), "--max-requests", "1"
    )
    assert main(args) == 0


@pytest.mark.parametrize(
    "text", ["families = []\n", 'families = ["fam-alpha"]\nextra = 1\n', "not toml ["]
)
def test_a_malformed_approval_file_exits_2_naming_the_file(
    tmp_path, fam_profiles, no_secret_read, text
):
    ap = tmp_path / "ap.toml"
    ap.write_text(text)
    result = run_cli(live(tmp_path, fam_profiles, "--approved-profiles", str(ap)))
    assert result.status == 2 and str(ap) in result.err


def test_approval_is_checked_before_the_profiles_file_is_read(tmp_path, no_secret_read):
    result = run_cli(live(tmp_path, tmp_path / "missing.yaml"))
    assert result.status == 2 and "approved-profiles file not found" in result.err


def test_the_environment_file_outranks_the_default_file(
    tmp_path, monkeypatch, fam_profiles, no_secret_read
):
    other = tmp_path / "other.toml"
    other.write_text('families = ["fam-beta"]\n')
    default = tmp_path / "xdg" / "asago-stpa" / "approved-profiles.toml"
    default.parent.mkdir(parents=True)
    default.write_text('families = ["fam-alpha"]\n')
    monkeypatch.setenv(ENV_VAR, str(other))
    result = run_cli(live(tmp_path, fam_profiles))
    assert result.status == 2 and "profile not approved: fam-alpha" in result.err


@pytest.mark.parametrize("xdg", [None, ""])
def test_the_default_file_falls_back_to_home(
    tmp_path, monkeypatch, fam_profiles, no_secret_read, xdg
):
    home = tmp_path / "home"
    path = home / ".config" / "asago-stpa" / "approved-profiles.toml"
    path.parent.mkdir(parents=True)
    path.write_text('families = ["fam-beta"]\n')
    monkeypatch.setenv("HOME", str(home))
    if xdg is None:
        monkeypatch.delenv("XDG_CONFIG_HOME")
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", xdg)
    result = run_cli(live(tmp_path, fam_profiles))
    assert result.status == 2
    assert f"profile not approved: fam-alpha (not listed in {path})" in result.err


def test_the_default_file_under_xdg_approves_the_profile(
    tmp_path, monkeypatch, fam_profiles
):
    default = tmp_path / "xdg" / "asago-stpa" / "approved-profiles.toml"
    default.parent.mkdir(parents=True)
    default.write_text('families = ["fam-alpha"]\n')
    args = live(
        tmp_path,
        fam_profiles,
        "--replay",
        str(CASE / "replay.jsonl"),
        "--max-requests",
        "1",
    )
    result = run_cli(args)
    assert result.status == 0
    assert read_bundle(tmp_path / "o" / "analysis.json").run.replay.fallbacks == 0


def test_a_record_file_in_a_missing_directory_is_refused_before_a_request(
    tmp_path, fam_profiles
):
    ap = tmp_path / "ap.toml"
    ap.write_text('families = ["fam-alpha"]\n')
    args = live(
        tmp_path,
        fam_profiles,
        "--approved-profiles",
        str(ap),
        "--record",
        str(tmp_path / "no" / "r.jsonl"),
    )
    result = run_cli(args)
    assert result.status == 2 and "no" in result.err and not (tmp_path / "o").exists()


# No secret leaves the process, and no packet either.


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args, **kwargs):
        raise OSError("the network is off in tests")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)


def scan(root: Path, skip: tuple[Path, ...]) -> list[Path]:
    return [
        p
        for p in root.rglob("*")
        if p.is_file() and p not in skip and API_KEY.encode() in p.read_bytes()
    ]


@REPLAY_HEAVY
def test_the_api_key_appears_nowhere(
    tmp_path, caplog, offline, fam_profiles, empty_replay
):
    caplog.set_level(logging.DEBUG)
    ap = tmp_path / "ap.toml"
    ap.write_text('families = ["fam-alpha"]\n')
    unlisted = tmp_path / "unlisted.toml"
    unlisted.write_text('families = ["fam-beta"]\n')
    options = (
        "--profile",
        "fam-alpha",
        "--profiles",
        str(fam_profiles),
        "--approved-profiles",
        str(ap),
    )
    record = tmp_path / "rec.jsonl"
    res = stamped_resolutions(CASE, tmp_path)
    runs = [
        (
            0,
            analyse_args(
                tmp_path / "a",
                "--replay",
                str(CASE / "replay.jsonl"),
                *options,
                "--record",
                str(record),
                "--max-requests",
                "3",
            ),
        ),
        (
            1,
            analyse_args(
                tmp_path / "b",
                "--replay",
                str(empty_replay),
                *options,
                "--record",
                str(record),
            ),
        ),
        (
            1,
            resolve_args(
                CASE / "analysis.json",
                res,
                tmp_path / "c",
                "--replay",
                str(empty_replay),
                *options,
            ),
        ),
        (
            2,
            analyse_args(
                tmp_path / "d",
                "--replay",
                str(CASE / "replay.jsonl"),
                *options[:4],
                "--approved-profiles",
                str(unlisted),
            ),
        ),
    ]
    for field, value in (("temprature", "1"), ("temperature", "-1")):
        profile = tmp_path / f"{field}.yaml"
        entry = {
            "base_url": "http://a.invalid/v1",
            "model": "model-a",
            "api_key": API_KEY,
            field: float(value),
        }
        profile.write_text(yaml.safe_dump({"fam-alpha": entry}))
        profile_options = (
            "--profile",
            "fam-alpha",
            "--profiles",
            str(profile),
            "--approved-profiles",
            str(ap),
        )
        runs.append(
            (
                2,
                analyse_args(
                    tmp_path / field,
                    "--replay",
                    str(CASE / "replay.jsonl"),
                    *profile_options,
                ),
            )
        )
    seen = []
    for expected, argv in runs:
        result = run_cli(argv)
        assert result.status == expected, result.err
        seen += [result.out, result.err]
    assert not [text for text in seen if API_KEY in text]
    assert API_KEY not in caplog.text
    assert (
        scan(
            tmp_path,
            (fam_profiles, tmp_path / "temprature.yaml", tmp_path / "temperature.yaml"),
        )
        == []
    )
    for failed in ("b", "c"):
        assert sorted(p.name for p in (tmp_path / failed).iterdir()) == [
            "analysis.json",
            "diagnostics.jsonl",
            "report.md",
        ]
    assert not record.exists()
    assert "temprature" in seen[9] and "temperature" in seen[11]


def test_a_field_error_names_the_field_and_not_the_key(tmp_path, fam_profiles):
    ap = tmp_path / "ap.toml"
    ap.write_text('families = ["fam-alpha"]\n')
    profile = tmp_path / "bad.yaml"
    entry = {
        "base_url": "http://a.invalid/v1",
        "model": "model-a",
        "api_key": API_KEY,
        "temperature": -1,
    }
    profile.write_text(yaml.safe_dump({"fam-alpha": entry}))
    result = run_cli(live(tmp_path, profile, "--approved-profiles", str(ap)))
    assert (
        result.status == 2 and "temperature" in result.err and API_KEY not in result.err
    )
    entry = {**entry, "temperature": 0.1, "temprature": 1}
    profile.write_text(yaml.safe_dump({"fam-alpha": entry}))
    result = run_cli(live(tmp_path, profile, "--approved-profiles", str(ap)))
    assert (
        result.status == 2 and "temprature" in result.err and API_KEY not in result.err
    )


def test_a_live_miss_goes_to_the_profile_and_a_failed_transport_aborts(
    tmp_path, offline, fam_profiles, empty_replay
):
    ap = tmp_path / "ap.toml"
    ap.write_text('families = ["fam-alpha"]\n')
    args = live(
        tmp_path,
        fam_profiles,
        "--approved-profiles",
        str(ap),
        "--replay",
        str(empty_replay),
    )
    result = run_cli(args)
    assert result.status == 1 and "\nerror: model request failed" in result.err
    assert "The run stopped early" in (tmp_path / "o" / "report.md").read_text()
    (line,) = (tmp_path / "o" / "diagnostics.jsonl").read_text().splitlines()
    assert json.loads(line)["outcome"] == "transport_error"


def test_a_replay_with_no_miss_never_calls_the_profile(tmp_path, offline, fam_profiles):
    ap = tmp_path / "ap.toml"
    ap.write_text('families = ["fam-alpha"]\n')
    record = tmp_path / "rec.jsonl"
    args = live(
        tmp_path,
        fam_profiles,
        "--approved-profiles",
        str(ap),
        "--replay",
        str(CASE / "replay.jsonl"),
        "--record",
        str(record),
        "--max-requests",
        "3",
    )
    assert main(args) == 0
    bundle = read_bundle(tmp_path / "o" / "analysis.json")
    assert bundle.run.replay.fallbacks == 0 and not record.exists()
