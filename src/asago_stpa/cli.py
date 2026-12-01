"""The asago-stpa command line: analyse, resolve, validate, schema and method.

Exit codes:

- 0: the command did what it was asked. `analyse` and `resolve` wrote a valid bundle,
  whatever the run status; `validate` found no issue.
- 1: a runtime failure. The acquirer failed, a loop reached a bound a correct run
  never reaches, or the output would break the contract. No bundle is written.
  `validate` also returns 1 for a bundle that has issues.
- 2: a usage or input error, such as a bad flag, an unreadable or invalid file, an
  unapproved profile or a resolution made on another analysis.

A live run checks the approved-profiles file before it reads a profile, so a
profile that no family covers never has its secret read.

A run with `--profile` also appends one line for each model request to
`diagnostics.jsonl` in `--out`, as the request ends, so a run that fails or is
killed leaves the lines of the requests before it. That file is the one thing an
exit 1 or an exit 2 after the first request can leave behind.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import get_args

from asago_stpa.acquire.approval import (
    approved_profiles_path,
    load_families,
    require_approved,
)
from asago_stpa.acquire.llm import LlmAcquirer, load_profile
from asago_stpa.acquire.protocol import Acquirer, TransportError
from asago_stpa.acquire.replay import Recorder, ReplayAcquirer
from asago_stpa.contract import ContractError, check_document, validate_bundle
from asago_stpa.diagnostics import (
    DIAGNOSTICS_FILE,
    DiagnosticsLog,
    Observer,
    TimedAcquirer,
)
from asago_stpa.export.bundle import build_bundle, write_failed, write_outputs
from asago_stpa.export.report import render_report
from asago_stpa.export.schema import schema_bytes
from asago_stpa.inputs.risks import load_risks
from asago_stpa.inputs.tools import load_catalog
from asago_stpa.invariants import InvariantError
from asago_stpa.ledger.generate import held_questions
from asago_stpa.logic.claim_state import open_conflicts
from asago_stpa.logic.ledger_state import question_unfinished
from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.method.spec import ActionSpec, StepName
from asago_stpa.model.bundle import AnalysisBundle, ReplayInfo
from asago_stpa.model.inputs import AnalysisInput, SourceDocument, ToolCatalog
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.resolve import load_resolutions, resolve
from asago_stpa.runner import RunAborted, RunResult, resume, run, spent_cap

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

# The id of the use case. A recording keys its requests by the input it ran on,
# so the command and the recording command must name documents alike.
USE_CASE_ID = "doc-use-case"
BATCH_CAP_MIN = 20
BATCH_CAP_MAX = 30


# Flags.


def batch_cap(text: str) -> int:
    """The batch cap that `text` spells, within the range a run may use."""
    try:
        value = int(text)
    except ValueError:
        value = None
    if value is None or not BATCH_CAP_MIN <= value <= BATCH_CAP_MAX:
        raise argparse.ArgumentTypeError(
            f"must be an integer from {BATCH_CAP_MIN} to {BATCH_CAP_MAX}"
        )
    return value


def positive_int(text: str) -> int:
    """The positive integer that `text` spells, as a cap on a budget."""
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


MAX_PASSES_LIMIT = 4096


def pass_count(text: str) -> int:
    """The number of passes that `text` spells, from 1 to `MAX_PASSES_LIMIT`."""
    value = positive_int(text)
    if value > MAX_PASSES_LIMIT:
        raise argparse.ArgumentTypeError(f"must be at most {MAX_PASSES_LIMIT}")
    return value


def acquisition_options() -> argparse.ArgumentParser:
    """The options that say where answers come from, shared by `analyse` and
    `resolve`."""
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--out",
        type=Path,
        required=True,
        help="output directory; a run with --profile also logs requests here",
    )
    parent.add_argument("--replay", type=Path, help="replay file that answers requests")
    parent.add_argument(
        "--profile", help="model profile for requests no replay answers"
    )
    parent.add_argument(
        "--profiles", type=Path, help="YAML file that holds the profile"
    )
    parent.add_argument(
        "--approved-profiles",
        type=Path,
        help="TOML file that lists the approved model families",
    )
    parent.add_argument(
        "--record", type=Path, help="append each live reply to this replay file"
    )
    parent.add_argument(
        "--max-requests",
        type=positive_int,
        help="most model requests the whole run may hold",
    )
    parent.add_argument(
        "--max-tokens",
        type=positive_int,
        help="most input and output tokens the whole run may use",
    )
    parent.add_argument(
        "--max-passes",
        type=pass_count,
        help=f"most passes the whole run may make, at most {MAX_PASSES_LIMIT}",
    )
    return parent


def add_analyse(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "analyse",
        parents=[acquisition_options()],
        help="run the method over a use case and risk cards",
        description="Run the method and write analysis.json and report.md to --out.",
    )
    parser.add_argument("--use-case", type=Path, required=True, help="use case text")
    parser.add_argument("--risks", type=Path, required=True, help="risk cards, JSON")
    parser.add_argument("--tools", type=Path, help="tool catalog, MCP or OpenAPI 3")
    parser.add_argument(
        "--tools-completeness",
        choices=("complete", "partial"),
        help="whether the catalog lists every tool; needed with --tools",
    )
    parser.add_argument(
        "--supporting",
        type=Path,
        action="append",
        help="supporting document; repeat the flag for more",
    )
    parser.add_argument(
        "--batch-cap",
        type=batch_cap,
        default=Budgets().batch_child_cap,
        help=f"most questions in one request, {BATCH_CAP_MIN} to {BATCH_CAP_MAX}",
    )


def add_resolve(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "resolve",
        parents=[acquisition_options()],
        help="apply a person's decisions on claim conflicts and continue the run",
        description=(
            "Apply the decisions of --resolutions to the analysis, continue the run "
            "and write analysis.json and report.md to --out. Each decision names "
            "the sha256 of the analysis file it was made on."
        ),
    )
    parser.add_argument("--analysis", type=Path, required=True, help="analysis.json")
    parser.add_argument(
        "--resolutions", type=Path, required=True, help="decisions, YAML"
    )
    parser.add_argument(
        "--person", required=True, help="the person who made the decisions"
    )


def add_validate(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "validate",
        help="check an analysis file against the contract",
        description="Print the issues of an analysis file as a JSON list.",
    )
    parser.add_argument("path", type=Path, help="analysis.json")


def add_schema(commands: argparse._SubParsersAction) -> None:
    commands.add_parser(
        "schema",
        help="print the JSON Schema of the analysis file",
        description="Write the published JSON Schema to standard output.",
    )


def add_method(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "method",
        help="list the actions of the method",
        description="List each action of the method with its kind, label and sources.",
    )
    parser.add_argument("--step", choices=get_args(StepName), help="only this step")
    parser.add_argument("--format", choices=("md", "json"), default="md")


def build_parser() -> argparse.ArgumentParser:
    """The parser of the command line."""
    parser = argparse.ArgumentParser(
        prog="asago-stpa",
        description="Run the STPA-Sec method over a use case and risk cards.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for add in (add_analyse, add_resolve, add_validate, add_schema, add_method):
        add(commands)
    return parser


def require_valid(*problems: str | None) -> None:
    """Raise `ValueError` with the first problem that is not None."""
    for problem in problems:
        if problem is not None:
            raise ValueError(problem)


def tools_problem(args: argparse.Namespace) -> str | None:
    if args.tools is not None and args.tools_completeness is None:
        return "--tools needs --tools-completeness"
    if args.tools is None and args.tools_completeness is not None:
        return "--tools-completeness needs --tools"
    return None


def needs_profile(args: argparse.Namespace) -> str | None:
    """The flag that has no effect without a live profile, if one is given."""
    flags = (
        ("--approved-profiles", args.approved_profiles),
        ("--profiles", args.profiles),
        ("--record", args.record),
    )
    for flag, value in flags:
        if value is not None:
            return f"{flag} needs --profile"
    return None


def acquisition_problem(args: argparse.Namespace) -> str | None:
    if args.replay is None and args.profile is None:
        return "give --replay, --profile or both"
    if args.profile is None:
        return needs_profile(args)
    if args.profiles is None:
        return "--profile needs --profiles"
    return None


def out_problem(args: argparse.Namespace) -> str | None:
    if args.out.exists() and not args.out.is_dir():
        return f"--out {args.out} exists and is not a directory"
    return None


# Reading inputs.


def read_text(path: Path) -> str:
    """The UTF-8 text of `path`; `ValueError` when it is not UTF-8."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{path}: not UTF-8 text") from None


def decode_json(path: Path, data: bytes) -> object:
    """The JSON value of `data`, read from `path`."""
    try:
        return json.loads(data)
    except ValueError as error:
        raise ValueError(f"{path}: invalid JSON: {error}") from None


def read_json(path: Path) -> object:
    return decode_json(path, read_text(path).encode("utf-8"))


def read_tools(args: argparse.Namespace) -> ToolCatalog | None:
    if args.tools is None:
        return None
    return load_catalog(read_json(args.tools), args.tools_completeness)


def supporting_sources(paths: Sequence[Path]) -> tuple[SourceDocument, ...]:
    """One supporting document for each file, with the id `doc-<file stem>`.

    Raises `ValueError` when two documents, the use case included, share an id.
    """
    documents = tuple(
        SourceDocument(id=f"doc-{path.stem}", kind="supporting", text=read_text(path))
        for path in paths
    )
    seen = {USE_CASE_ID}
    for document in documents:
        if document.id in seen:
            raise ValueError(
                f"two documents share the id {document.id}; rename a supporting file"
            )
        seen.add(document.id)
    return documents


def load_analysis_input(args: argparse.Namespace) -> AnalysisInput:
    """The input of `analyse`: the use case, the risk cards, the optional tool
    catalog and the supporting documents, in the order of the flags."""
    use_case = SourceDocument(
        id=USE_CASE_ID, kind="use_case", text=read_text(args.use_case)
    )
    risks, _ = load_risks(read_json(args.risks))
    return AnalysisInput(
        use_case=use_case,
        risks=risks,
        tools=read_tools(args),
        supporting_sources=supporting_sources(args.supporting or ()),
    )


def parse_analysis(path: Path, data: bytes) -> AnalysisBundle:
    """The valid bundle in `data`; `ValueError` naming `path` otherwise."""
    checked = check_document(decode_json(path, data))
    if isinstance(checked, tuple):
        raise ValueError(f"{path}: not a valid analysis: {checked[0].describe()}")
    return checked


# Acquirers.


def live_acquirer(args: argparse.Namespace, env: Mapping[str, str]) -> Acquirer:
    """The acquirer of the profile, once the approved-profiles file lists it.

    The approval check comes first and reads no profile, so the secret of an
    unapproved profile is never read.
    """
    path = approved_profiles_path(args.approved_profiles, env)
    families = load_families(path)
    require_approved(args.profile, families, str(path))
    acquirer = LlmAcquirer(load_profile(args.profiles, args.profile), families)
    if args.record is None:
        return acquirer
    if not args.record.parent.is_dir():
        raise FileNotFoundError(f"no directory for --record: {args.record.parent}")
    return Recorder(acquirer, args.record)


def make_acquirer(args: argparse.Namespace, env: Mapping[str, str]) -> Acquirer:
    """The acquirer the options describe.

    A replay answers what it recorded and sends a miss to the live profile when
    there is one; without a replay every request goes to the profile.
    """
    live = live_acquirer(args, env) if args.profile is not None else None
    if args.replay is None:
        return live
    return ReplayAcquirer(args.replay, fallback=live)


def replay_info(acquirer: Acquirer) -> ReplayInfo | None:
    return acquirer.info() if isinstance(acquirer, ReplayAcquirer) else None


def observed(
    args: argparse.Namespace, acquirer: Acquirer, *, replace: bool
) -> tuple[Acquirer, Observer | None]:
    """The acquirer to run with and the observer that logs its requests.

    Only a run with `--profile` logs: a replay-only run leaves `--out` as it was.
    `replace` removes the file of an earlier run first; without it the lines
    follow the ones already there.
    """
    if args.profile is None:
        return acquirer, None
    path = args.out / DIAGNOSTICS_FILE
    if replace:
        path.unlink(missing_ok=True)
    timed = TimedAcquirer(acquirer)
    return timed, DiagnosticsLog(path, timed)


def capped(
    budgets: Budgets,
    max_requests: int | None,
    max_tokens: int | None = None,
    max_passes: int | None = None,
) -> Budgets:
    """The budgets with the caps that the options set; an option left out keeps
    the budget as it was."""
    caps = {
        "max_requests": max_requests,
        "max_tokens": max_tokens,
        "max_passes": max_passes,
    }
    set_caps = {name: cap for name, cap in caps.items() if cap is not None}
    return budgets.model_copy(update=set_caps)


# Reporting.


HELD_NOTE_KEYS = 5


def held_note(snap: Snapshot) -> str:
    """`; held by ` and the keys of the first questions that hold later steps,
    with the number of the others, or an empty string when none does."""
    held = held_questions(snap)
    shown = ", ".join(q.key.text() for q in held[:HELD_NOTE_KEYS])
    more = len(held) - HELD_NOTE_KEYS
    rest = f" and {more} more" if more > 0 else ""
    return f"; held by {shown}{rest}" if held else ""


def incomplete_note(bundle: AnalysisBundle) -> str | None:
    """A line that says why an incomplete run is, or None for any other run."""
    if bundle.run.status != "incomplete":
        return None
    snap = bundle.snapshot
    unfinished = sum(question_unfinished(q) for q in snap.questions)
    cause = ""
    if bundle.run.budget_exhausted:
        spent = spent_cap(snap, bundle.run.budgets)
        cause = f"a budget stopped it: {spent}; " if spent else "a budget stopped it; "
    return (
        f"note: the run is incomplete: {cause}{unfinished} unfinished questions, "
        f"{len(open_conflicts(snap))} open conflicts; "
        f"the handoff is {bundle.handoff.status}{held_note(snap)}"
    )


def print_summary(bundle: AnalysisBundle) -> None:
    print(f"run status: {bundle.run.status}")
    print(f"handoff status: {bundle.handoff.status}")
    print(f"requests: {bundle.run.requests}")
    print(f"questions: {bundle.run.questions}")
    note = incomplete_note(bundle)
    if note is not None:
        print(note, file=sys.stderr)


def stopped_report(report: str, reason: str) -> str:
    """The report with a line under its title that says why the run stopped."""
    title, rest = report.split("\n\n", 1)
    return f"{title}\n\n> **The run stopped early.** {reason}\n\n{rest}"


def publish_aborted(
    aborted: RunAborted,
    inp: AnalysisInput,
    budgets: Budgets,
    acquirer: Acquirer,
    out: Path,
) -> None:
    """Write the outputs of a run that a transport failure stopped: the state
    before the failing request, as an incomplete run, and a report that opens
    with the stop reason. A replay miss writes nothing. A bundle that breaks the
    contract leaves only `failed-snapshot.json`; the abort still propagates."""
    if not isinstance(aborted.__cause__, TransportError):
        return
    bundle = build_bundle(
        RunResult(snapshot=aborted.snapshot), inp, budgets, replay_info(acquirer)
    )
    report = stopped_report(render_report(bundle), str(aborted))
    try:
        write_outputs(bundle, report, out)
    except ContractError as error:
        write_failed(bundle, error, out)
        return
    print_summary(bundle)


def publish_run(
    result: RunResult,
    inp: AnalysisInput,
    budgets: Budgets,
    acquirer: Acquirer,
    out: Path,
) -> int:
    """Write the outputs of a finished run and print its summary."""
    bundle = build_bundle(result, inp, budgets, replay_info(acquirer))
    try:
        write_outputs(bundle, render_report(bundle), out)
    except ContractError as error:
        write_failed(bundle, error, out)
        raise
    print_summary(bundle)
    return EXIT_OK


# Commands.


def cmd_analyse(args: argparse.Namespace) -> int:
    require_valid(tools_problem(args), acquisition_problem(args), out_problem(args))
    inp = load_analysis_input(args)
    budgets = capped(
        Budgets(batch_child_cap=args.batch_cap),
        args.max_requests,
        args.max_tokens,
        args.max_passes,
    )
    acquirer = make_acquirer(args, os.environ)
    timed, observer = observed(args, acquirer, replace=True)
    try:
        result = asyncio.run(run(inp, timed, budgets, observer))
    except RunAborted as aborted:
        publish_aborted(aborted, inp, budgets, acquirer, args.out)
        raise
    return publish_run(result, inp, budgets, acquirer, args.out)


def cmd_resolve(args: argparse.Namespace) -> int:
    require_valid(acquisition_problem(args), out_problem(args))
    data = args.analysis.read_bytes()
    bundle = parse_analysis(args.analysis, data)
    entries = load_resolutions(args.resolutions)
    digest = hashlib.sha256(data).hexdigest()
    snap = resolve(bundle.snapshot, entries, args.person, digest)
    budgets = capped(
        bundle.run.budgets, args.max_requests, args.max_tokens, args.max_passes
    )
    acquirer = make_acquirer(args, os.environ)
    timed, observer = observed(args, acquirer, replace=False)
    try:
        result = asyncio.run(resume(snap, timed, budgets, observer))
    except RunAborted as aborted:
        publish_aborted(aborted, snap.input, budgets, acquirer, args.out)
        raise
    return publish_run(result, snap.input, budgets, acquirer, args.out)


def cmd_validate(args: argparse.Namespace) -> int:
    document = decode_json(args.path, args.path.read_bytes())
    issues = [issue.model_dump(mode="json") for issue in validate_bundle(document)]
    print(json.dumps(issues, indent=2))
    return EXIT_FAILED if issues else EXIT_OK


def cmd_schema(args: argparse.Namespace) -> int:
    sys.stdout.write(schema_bytes().decode("utf-8"))
    return EXIT_OK


def method_row(spec: ActionSpec) -> dict[str, object]:
    return {
        "name": spec.name,
        "title": spec.title,
        "kind": spec.kind,
        "label": spec.label,
        "sources": [c.model_dump(mode="json") for c in spec.sources],
    }


def cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def method_markdown(rows: Sequence[dict[str, object]]) -> str:
    lines = [
        "| Name | Kind | Label | Title | Sources |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        sources = "; ".join(f"{s['source']} {s['locator']}" for s in row["sources"])
        lines.append(
            f"| {row['name']} | {row['kind']} | {row['label']} "
            f"| {cell(str(row['title']))} | {cell(sources)} |"
        )
    return "\n".join(lines)


def cmd_method(args: argparse.Namespace) -> int:
    rows = [
        method_row(spec)
        for spec in ACTION_SPECS
        if args.step is None or spec.step == args.step
    ]
    print(
        json.dumps(rows, indent=2) if args.format == "json" else method_markdown(rows)
    )
    return EXIT_OK


COMMANDS: tuple[tuple[str, Callable[[argparse.Namespace], int]], ...] = (
    ("analyse", cmd_analyse),
    ("resolve", cmd_resolve),
    ("validate", cmd_validate),
    ("schema", cmd_schema),
    ("method", cmd_method),
)


# Entry point.


def exit_status(stop: SystemExit) -> int:
    """The exit code of an argparse exit: its number, 0 for none, 1 for text."""
    if stop.code is None:
        return EXIT_OK
    return stop.code if isinstance(stop.code, int) else EXIT_FAILED


def fail(error: Exception, status: int) -> int:
    print(f"error: {error}", file=sys.stderr)
    return status


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return its exit code."""
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as stop:
        return exit_status(stop)
    try:
        return dict(COMMANDS)[args.command](args)
    except (RunAborted, InvariantError, ContractError) as error:
        return fail(error, EXIT_FAILED)
    except (ValueError, OSError) as error:
        return fail(error, EXIT_USAGE)
