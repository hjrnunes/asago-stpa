"""Building and writing the analysis bundle.

`build_bundle` turns a finished run into the published bundle. It pins the input
by digest, counts model calls and ledger questions apart, and states the parts a
reader recomputes (run status, unavailable ids, handoff) from the snapshot
itself. `write_outputs` refuses a bundle that breaks the contract and publishes
`analysis.json` and `report.md` together or not at all.

Nothing here reads a clock, draws a random value or iterates an unordered
collection, so one run always gives the same bytes.
"""

import hashlib
import json
import os
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import get_args

from asago_stpa.contract import ContractError, validate_bundle
from asago_stpa.ledger.generate import run_status_of
from asago_stpa.logic.availability import unavailable_ids
from asago_stpa.logic.eligibility import build_handoff
from asago_stpa.logic.trace import risk_branches
from asago_stpa.method.registry import ACTION_SPECS, method_digest
from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.bundle import (
    OUT_OF_SCOPE,
    SCHEMA_VERSION,
    AnalysisBundle,
    CoverageRow,
    InputPins,
    ReplayInfo,
    RunInfo,
)
from asago_stpa.model.inputs import AnalysisInput, RiskInput
from asago_stpa.model.ledger import Budgets, QuestionStatus, RequestRecord
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.prompts.render import template_hashes
from asago_stpa.runner import RunResult

ANALYSIS_FILE = "analysis.json"
REPORT_FILE = "report.md"
FAILED_FILE = "failed-snapshot.json"
# What a run reports when no request named an acquirer or a profile.
NONE = "none"
# The question statuses, in the order the contract declares them.
QUESTION_STATUSES: tuple[str, ...] = get_args(QuestionStatus)


# Who answered and what it cost.


def joined(values: Iterable[str]) -> str:
    """The distinct values in sorted order joined by `+`, or `none` when there
    are no values."""
    distinct = sorted(set(values))
    return "+".join(distinct) if distinct else NONE


def run_identity(requests: Sequence[RequestRecord]) -> tuple[str, str]:
    """The acquirer and the model profile of a run, from its request records.

    Each is the one distinct value the requests share, else the distinct values
    in sorted order joined by `+`. A request with no profile counts as `none`,
    and a run with no request reports `none` for both.
    """
    return (
        joined(r.acquirer for r in requests),
        joined(NONE if r.model_profile is None else r.model_profile for r in requests),
    )


def token_totals(requests: Sequence[RequestRecord]) -> tuple[int, int]:
    """The input and the output tokens the request records report."""
    return (
        sum(r.input_tokens for r in requests),
        sum(r.output_tokens for r in requests),
    )


# The pins of the input.


def risk_digest(risk: RiskInput) -> str:
    """The sha256 of everything the analysis reads from a risk card."""
    return hashlib.sha256(risk.model_dump_json().encode("utf-8")).hexdigest()


def input_pins(inp: AnalysisInput) -> InputPins:
    """The digests of the documents, the risk cards and the tool catalog.

    Documents come in the order of the input: the use case, then the supporting
    sources. A catalog of `None` is an unknown inventory.
    """
    catalog = inp.tools
    return InputPins(
        documents=tuple(
            (document.id, document.digest)
            for document in (inp.use_case, *inp.supporting_sources)
        ),
        risks=tuple((risk.risk_id, risk_digest(risk)) for risk in inp.risks),
        tool_catalog=None if catalog is None else catalog.raw_digest,
        tool_completeness=None if catalog is None else catalog.completeness,
    )


# Coverage.


def judgement_row(snap: Snapshot, spec: ActionSpec) -> CoverageRow:
    """The questions of one judgement action by status, in the declared order of
    the statuses. A status no question has is left out."""
    held = Counter(q.status for q in snap.questions if q.key.action == spec.name)
    return CoverageRow(
        action=spec.name,
        kind="judgement",
        counts=tuple(
            (status, held[status]) for status in QUESTION_STATUSES if held[status]
        ),
    )


def deterministic_row(snap: Snapshot, spec: ActionSpec) -> CoverageRow:
    """The runs of one deterministic action: all of them, and how many produced
    output or found nothing."""
    held = Counter(r.outcome for r in snap.deterministic_runs if r.action == spec.name)
    return CoverageRow(
        action=spec.name,
        kind="deterministic",
        counts=(
            ("runs", held.total()),
            ("produced", held["produced"]),
            ("no_output", held["no_output"]),
        ),
    )


def coverage_rows(snap: Snapshot) -> tuple[CoverageRow, ...]:
    """One row for each registered action, in method order."""
    return tuple(
        judgement_row(snap, spec)
        if spec.kind == "judgement"
        else deterministic_row(snap, spec)
        for spec in ACTION_SPECS
    )


# The bundle.


def run_info(snap: Snapshot, budgets: Budgets, replay: ReplayInfo | None) -> RunInfo:
    """How the run went. The status is the one the snapshot gives, so a run
    that still holds stale or unfinished questions reports `incomplete`."""
    acquirer, profile = run_identity(snap.requests)
    input_tokens, output_tokens = token_totals(snap.requests)
    return RunInfo(
        status=run_status_of(snap),
        budgets=budgets,
        budget_exhausted=snap.budget_exhausted,
        acquirer=acquirer,
        model_profile=profile,
        method_digest=method_digest(),
        template_hashes=template_hashes(),
        requests=len(snap.requests),
        questions=len(snap.questions),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        replay=replay,
    )


def build_bundle(
    result: RunResult,
    inp: AnalysisInput,
    budgets: Budgets,
    replay: ReplayInfo | None = None,
) -> AnalysisBundle:
    """The published bundle of a finished run.

    `inp` supplies the pins. A caller that resolves conflicts in a loaded bundle
    passes that bundle's own input. The run status, the unavailable ids and the
    handoff are the ones the snapshot gives, never a recomputation of someone
    else's.
    """
    snap = result.snapshot
    run = run_info(snap, budgets, replay)
    return AnalysisBundle(
        schema_version=SCHEMA_VERSION,
        run=run,
        inputs=input_pins(inp),
        snapshot=snap,
        unavailable=tuple(sorted(unavailable_ids(snap))),
        handoff=build_handoff(snap, run.status),
        coverage=coverage_rows(snap),
        funnel=risk_branches(snap),
        out_of_scope=OUT_OF_SCOPE,
    )


def bundle_bytes(bundle: AnalysisBundle) -> bytes:
    """The bytes of `analysis.json`: two-space JSON in UTF-8 and one newline."""
    return bundle.model_dump_json(indent=2).encode("utf-8") + b"\n"


# Writing.


def restore(path: Path, previous: bytes | None) -> None:
    """Put `path` back as it was: its old bytes, or no file."""
    if previous is None:
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(previous)


def replace_all(staged: Sequence[tuple[Path, Path]]) -> None:
    """Move each staged file over its target. When a move fails, the targets
    already moved go back to what they held and the error propagates."""
    done: list[tuple[Path, bytes | None]] = []
    try:
        for temp, target in staged:
            previous = target.read_bytes() if target.exists() else None
            os.replace(temp, target)
            done.append((target, previous))
    except BaseException:
        for target, previous in reversed(done):
            restore(target, previous)
        raise


def publish(out_dir: Path, files: Sequence[tuple[str, bytes]]) -> None:
    """Write every file or none.

    Each file is first written beside its target under a temporary name, so a
    failed write never touches a target. The temporary files are gone when this
    returns, whether it succeeds or not.
    """
    staged: list[tuple[Path, Path]] = []
    try:
        for name, data in files:
            temp = out_dir / f".{name}.{os.getpid()}.tmp"
            temp.touch(exist_ok=False)
            staged.append((temp, out_dir / name))
            temp.write_bytes(data)
        replace_all(staged)
    finally:
        for temp, _ in staged:
            temp.unlink(missing_ok=True)


def write_outputs(bundle: AnalysisBundle, report: str, out_dir: Path) -> None:
    """Write `analysis.json` and `report.md` into `out_dir`, or nothing.

    The bundle is checked as the bytes that would be written. Raises
    `ContractError` when they break the contract, before any file or directory
    is made. `out_dir` is created when it does not exist.
    """
    document = bundle_bytes(bundle)
    issues = validate_bundle(json.loads(document))
    if issues:
        raise ContractError(issues)
    out_dir.mkdir(parents=True, exist_ok=True)
    publish(out_dir, ((ANALYSIS_FILE, document), (REPORT_FILE, report.encode("utf-8"))))


def write_failed(bundle: AnalysisBundle, error: ContractError, out_dir: Path) -> None:
    """Keep what a run ended with when the bundle breaks the contract.

    `failed-snapshot.json` holds the issues and the bundle that failed them. It is
    a diagnostic only: no schema describes it and no command reads it. A run
    that fails the contract writes no `analysis.json`.
    """
    document = {
        "diagnostic_only": True,
        "issues": [issue.describe() for issue in error.issues],
        "bundle": json.loads(bundle_bytes(bundle)),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    data = json.dumps(document, indent=2).encode("utf-8") + b"\n"
    publish(out_dir, ((FAILED_FILE, data),))
