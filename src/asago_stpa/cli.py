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
`diagnostics.jsonl` and the verbatim prompt and reply to `provider-calls.jsonl` in
`--out`, as the request ends, so a run that fails or is killed leaves the lines of
the requests before it. Those files are the one thing an exit 1 or an exit 2
after the first request can leave behind.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from asago_stpa.acquire.approval import (
    approved_profiles_path,
    load_approvals,
    require_approved,
)
from asago_stpa.acquire.llm import (
    LlmAcquirer,
    ModelProfile,
    apply_mode,
    load_profile,
)
from asago_stpa.acquire.protocol import Acquirer
from asago_stpa.acquire.replay import Recorder, ReplayAcquirer
from asago_stpa.acquire.twostep import TwoStepAcquirer
from asago_stpa.contract import ContractError, check_document, validate_bundle
from asago_stpa.diagnostics import (
    DIAGNOSTICS_FILE,
    DiagnosticsLog,
    TimedAcquirer,
    append_line,
)
from asago_stpa.export.bundle import build_bundle, write_failed, write_outputs
from asago_stpa.export.schema import schema_bytes
from asago_stpa.inputs.risks import load_risks
from asago_stpa.inputs.tools import load_catalog
from asago_stpa.invariants import InvariantError
from asago_stpa.logic.claim_state import open_conflicts
from asago_stpa.model.bundle import AnalysisBundle, ReplayInfo
from asago_stpa.model.inputs import AnalysisInput, SourceDocument, ToolCatalog
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.dag import PipelineAborted, PipelineResult, run_pipeline
from asago_stpa.pipeline.obligations import OBLIGATIONS, Obligation
from asago_stpa.pipeline.seed import initial_snapshot
from asago_stpa.pipeline.stage import Limits, Observer, RequestNote
from asago_stpa.pipeline.status import (
    completed_stages,
    question_unfinished,
    spent_cap,
    spent_cap_reason,
)
from asago_stpa.provider_calls import PROVIDER_CALLS_FILE, open_provider_call_log
from asago_stpa.resolve import load_resolutions, resolve

MAX_TOKENS_ENV = "ASAGO_STPA_MAX_TOKENS"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

# The id of the use case. A recording keys its requests by the input it ran on,
# so the command and the recording command must name documents alike.
USE_CASE_ID = "doc-use-case"


# Flags.


def bounded_int(text: str, high: int) -> int:
    """The integer that `text` spells, from 1 to `high`."""
    try:
        value = int(text)
    except ValueError:
        value = None
    if value is None or not 1 <= value <= high:
        raise argparse.ArgumentTypeError(f"must be an integer from 1 to {high}")
    return value


def concurrency(text: str) -> int:
    """The number of requests in flight that `text` spells, from 1 to 8."""
    return bounded_int(text, 8)


def stage4_votes(text: str) -> int:
    """The number of stage 4 judgement votes that `text` spells, from 1 to 5."""
    return bounded_int(text, 5)


def positive_int(text: str) -> int:
    """The positive integer that `text` spells, as a cap on a budget."""
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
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
        "--concurrency",
        type=concurrency,
        default=4,
        help="requests in flight at once, 1 to 8",
    )
    parent.add_argument(
        "--stage4-votes",
        type=stage4_votes,
        default=3,
        help="judgement votes per control action in stage 4, 1 to 5",
    )
    return parent


def add_analyse(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "analyse",
        parents=[acquisition_options()],
        help="run the method over a use case and risk cards",
        description="Run the method and write analysis.json to --out.",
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
        type=positive_int,
        default=None,
        help="deprecated; the pipeline ignores it",
    )


def add_resolve(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "resolve",
        parents=[acquisition_options()],
        help="apply a person's decisions on claim conflicts and continue the run",
        description=(
            "Apply the decisions of --resolutions to the analysis, continue the run "
            "and write analysis.json to --out. Each decision names "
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
        help="list the Handbook obligations and the stage of each",
        description="List each obligation with its stage, label and sources.",
    )
    parser.add_argument("--stage", type=int, choices=range(1, 6), help="one stage")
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


def live_acquirer(
    args: argparse.Namespace, env: Mapping[str, str]
) -> tuple[Acquirer, ModelProfile]:
    """The one-call acquirer of the profile and the profile, once the
    approved-profiles file lists it (and lists its two-step mode, when it sets
    one).

    The approval check comes first and reads no profile, so the secret of an
    unapproved profile is never read.
    """
    path = approved_profiles_path(args.approved_profiles, env)
    approvals = load_approvals(path)
    require_approved(args.profile, approvals.families, str(path))
    profile = load_profile(args.profiles, args.profile)
    acquirer = LlmAcquirer(profile, approvals.families, two_step=approvals.two_step)
    if args.record is None:
        return acquirer, profile
    if not args.record.parent.is_dir():
        raise FileNotFoundError(f"no directory for --record: {args.record.parent}")
    return Recorder(acquirer, args.record), profile


def make_acquirer(args: argparse.Namespace, env: Mapping[str, str]) -> Acquirer:
    """The acquirer the options describe.

    A replay answers what it recorded and sends a miss to the live profile when
    there is one; without a replay every request goes to the profile.
    """
    live, profile = (None, None)
    if args.profile is not None:
        live, profile = live_acquirer(args, env)
    core = live if args.replay is None else ReplayAcquirer(args.replay, fallback=live)
    return core if profile is None else apply_mode(profile, core)


def replay_info(acquirer: Acquirer) -> ReplayInfo | None:
    if isinstance(acquirer, TwoStepAcquirer):
        return replay_info(acquirer.inner)
    return acquirer.info() if isinstance(acquirer, ReplayAcquirer) else None


def compose_observers(*observers: Observer) -> Observer:
    """One observer that hands each note to every observer in turn."""

    def observe(note: RequestNote) -> None:
        for observer in observers:
            observer(note)

    return observe


def observed(
    args: argparse.Namespace, acquirer: Acquirer, *, replace: bool
) -> tuple[Acquirer, Observer | None]:
    """The acquirer to run with and the observer that logs its requests, to
    `diagnostics.jsonl` and `provider-calls.jsonl`.

    Only a run with `--profile` logs: a replay-only run leaves `--out` as it was.
    `replace` removes the files of an earlier run first; without it the lines
    follow the ones already there.
    """
    if args.profile is None:
        return acquirer, None
    path = args.out / DIAGNOSTICS_FILE
    if replace:
        path.unlink(missing_ok=True)
    timed = TimedAcquirer(acquirer)
    calls = open_provider_call_log(
        args.out / PROVIDER_CALLS_FILE, timed, append=not replace
    )
    return timed, compose_observers(DiagnosticsLog(path, timed), calls)


def token_cap(args: argparse.Namespace, env: Mapping[str, str]) -> int | None:
    """The token cap: `--max-tokens`, else `$ASAGO_STPA_MAX_TOKENS`, else None.
    `ValueError` (a usage error) when the variable is not a positive integer."""
    if args.max_tokens is not None:
        return args.max_tokens
    text = env.get(MAX_TOKENS_ENV)
    if text is None:
        return None
    try:
        return positive_int(text)
    except argparse.ArgumentTypeError:
        raise ValueError(f"{MAX_TOKENS_ENV} must be a positive integer") from None


def capped(
    budgets: Budgets, max_requests: int | None, max_tokens: int | None = None
) -> Budgets:
    """The budgets with the caps that the options set; an option left out keeps
    the budget as it was."""
    caps = {"max_requests": max_requests, "max_tokens": max_tokens}
    set_caps = {name: cap for name, cap in caps.items() if cap is not None}
    return budgets.model_copy(update=set_caps)


# Reporting.


def stages_done(snap: Snapshot) -> str:
    """The stages the run completed, as `1-3`, or `none`."""
    done = sorted(completed_stages(snap))
    return "none" if not done else f"{done[0]}-{done[-1]}"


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
        f"note: the run is incomplete: {cause}stages done: {stages_done(snap)}; "
        f"{unfinished} unfinished questions, "
        f"{len(open_conflicts(snap))} open conflicts; "
        f"the handoff is {bundle.handoff.status}"
    )


def budget_line(bundle: AnalysisBundle) -> str:
    """`no`, or `yes` with the cap that stopped the run (`token_cap` or
    `request_cap`), so a cap halt never reads as a structural failure."""
    if not bundle.run.budget_exhausted:
        return "no"
    reason = spent_cap_reason(bundle.snapshot, bundle.run.budgets)
    return "yes" if reason is None else f"yes ({reason[0]}: {reason[1]})"


def log_budget_stop(bundle: AnalysisBundle, out: Path) -> None:
    """Append a `budget_exhausted` line to a live run's diagnostics log, which
    otherwise ends on the last request with no sign of why the run stopped."""
    path = out / DIAGNOSTICS_FILE
    reason = spent_cap_reason(bundle.snapshot, bundle.run.budgets)
    if not bundle.run.budget_exhausted or reason is None or not path.exists():
        return
    event = {"event": "budget_exhausted", "reason": reason[0], "detail": reason[1]}
    append_line(path, json.dumps(event, sort_keys=True, separators=(",", ":")))


def print_summary(bundle: AnalysisBundle) -> None:
    print(f"run status: {bundle.run.status}")
    print(f"handoff status: {bundle.handoff.status}")
    print(f"requests: {bundle.run.requests}")
    print(f"questions: {bundle.run.questions}")
    print(f"budget_exhausted: {budget_line(bundle)}")
    note = incomplete_note(bundle)
    if note is not None:
        print(note, file=sys.stderr)


def publish_aborted(
    aborted: PipelineAborted,
    inp: AnalysisInput,
    budgets: Budgets,
    acquirer: Acquirer,
    out: Path,
) -> None:
    """Write the outputs of a run that a transport failure stopped: the state
    before the failing request, as an incomplete run, and a note on standard
    error with the stop reason. A replay miss writes nothing. A bundle that breaks the
    contract leaves only `failed-snapshot.json`; the abort still propagates."""
    if not aborted.transport:
        return
    bundle = build_bundle(aborted.snapshot, inp, budgets, replay_info(acquirer))
    try:
        write_outputs(bundle, out)
    except ContractError as error:
        write_failed(bundle, error, out)
        return
    print_summary(bundle)
    print(f"note: the run stopped early: {aborted}", file=sys.stderr)


def publish_run(
    result: PipelineResult,
    inp: AnalysisInput,
    budgets: Budgets,
    acquirer: Acquirer,
    out: Path,
) -> int:
    """Write the outputs of a finished run and print its summary."""
    bundle = build_bundle(result.snapshot, inp, budgets, replay_info(acquirer))
    try:
        write_outputs(bundle, out)
    except ContractError as error:
        write_failed(bundle, error, out)
        raise
    print_summary(bundle)
    log_budget_stop(bundle, out)
    return EXIT_OK


# Commands.


def note_deprecated(args: argparse.Namespace) -> None:
    if getattr(args, "batch_cap", None) is not None:
        print("note: --batch-cap is deprecated and has no effect", file=sys.stderr)


def cmd_analyse(args: argparse.Namespace) -> int:
    require_valid(tools_problem(args), acquisition_problem(args), out_problem(args))
    inp = load_analysis_input(args)
    note_deprecated(args)
    budgets = capped(Budgets(), args.max_requests, token_cap(args, os.environ))
    acquirer = make_acquirer(args, os.environ)
    timed, observer = observed(args, acquirer, replace=True)
    limits = Limits(concurrency=args.concurrency, stage4_votes=args.stage4_votes)
    try:
        result = asyncio.run(
            run_pipeline(initial_snapshot(inp), timed, budgets, limits, observer)
        )
    except PipelineAborted as aborted:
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
    cap = token_cap(args, os.environ)
    budgets = capped(bundle.run.budgets, args.max_requests, cap)
    acquirer = make_acquirer(args, os.environ)
    timed, observer = observed(args, acquirer, replace=False)
    limits = Limits(concurrency=args.concurrency, stage4_votes=args.stage4_votes)
    try:
        result = asyncio.run(run_pipeline(snap, timed, budgets, limits, observer))
    except PipelineAborted as aborted:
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


def method_row(item: Obligation) -> dict[str, object]:
    return {
        "name": item.name,
        "stage": item.stage,
        "title": item.title,
        "label": item.label,
        "sources": [{"source": c.source, "locator": c.locator} for c in item.sources],
    }


def cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def method_markdown(rows: Sequence[dict[str, object]]) -> str:
    lines = [
        "| Stage | Obligation | Label | Title | Sources |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        sources = "; ".join(f"{s['source']} {s['locator']}" for s in row["sources"])
        lines.append(
            f"| {row['stage']} | {row['name']} | {row['label']} "
            f"| {cell(str(row['title']))} | {cell(sources)} |"
        )
    return "\n".join(lines)


def cmd_method(args: argparse.Namespace) -> int:
    rows = [
        method_row(item)
        for item in OBLIGATIONS
        if args.stage is None or item.stage == args.stage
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
    except (PipelineAborted, InvariantError, ContractError) as error:
        return fail(error, EXIT_FAILED)
    except (ValueError, OSError) as error:
        return fail(error, EXIT_USAGE)
