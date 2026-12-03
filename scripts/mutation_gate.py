"""Turn mutmut results into a pass or fail for the critical modules.

`mutmut run` exits 0 whatever survives. This script reads `mutmut results` and
fails on every mutant that no test detected, unless a reviewed entry in
`mutation/equivalent-mutants.toml` records why no test can tell it apart.

Usage: mutation_gate.py [--list | MODULE ...]
"""

import hashlib
import re
import subprocess
import sys
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EQUIVALENTS = ROOT / "mutation" / "equivalent-mutants.toml"

CRITICAL_MODULES: tuple[str, ...] = (
    "asago_stpa.logic.compatibility",
    "asago_stpa.logic.graph",
    "asago_stpa.logic.claim_state",
    "asago_stpa.logic.availability",
    "asago_stpa.logic.eligibility",
    "asago_stpa.contract",
    "asago_stpa.logic.cubes",
    "asago_stpa.logic.context_table",
    "asago_stpa.logic.judgements",
    "asago_stpa.logic.seeds",
    "asago_stpa.logic.freshness",
    "asago_stpa.pipeline.dag",
    "asago_stpa.pipeline.status",
    "asago_stpa.pipeline.calls",
    "asago_stpa.pipeline.validators.common",
    "asago_stpa.pipeline.validators.s1",
    "asago_stpa.pipeline.validators.s2",
    "asago_stpa.pipeline.validators.s2_checks",
    "asago_stpa.pipeline.validators.s3",
    "asago_stpa.pipeline.validators.s4",
    "asago_stpa.pipeline.validators.s5",
    "asago_stpa.pipeline.stages.s2_structure",
    "asago_stpa.pipeline.stages.s3_conflicts",
    "asago_stpa.pipeline.stages.s3_process_models",
    "asago_stpa.pipeline.stages.s4_ucas",
    "asago_stpa.pipeline.stages.s4_records",
    "asago_stpa.resolve",
    "asago_stpa.acquire.approval",
    "asago_stpa.logic.current",
    "asago_stpa.pipeline.validators.s2_scope",
    "asago_stpa.pipeline.stages.s2_scope",
    "asago_stpa.logic.attribution",
    "asago_stpa.pipeline.validators.s5_risk",
    "asago_stpa.pipeline.stages.s5_risk",
)

DETECTED = frozenset({"killed", "timeout", "caught by type check"})
REPORT_ORDER = ("killed", "timeout", "caught by type check", "survived")
EQUIVALENT_KEYS = frozenset({"name", "diff_sha256", "reason"})
RESULT_LINE = re.compile(r"^ {4}(\S+): (.+?)\s*$")


@dataclass(frozen=True)
class Equivalent:
    name: str
    diff_sha256: str
    reason: str


def module_path(module: str) -> str:
    return "src/" + module.replace(".", "/") + ".py"


def parse_results(text: str) -> tuple[tuple[str, str], ...]:
    matches = (RESULT_LINE.match(line) for line in text.splitlines())
    return tuple((m[1], m[2]) for m in matches if m)


def load_equivalents(path: Path) -> tuple[Equivalent, ...]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = sorted(set(data) - {"mutant"})
    if unknown:
        raise ValueError(f"{path.name}: unknown top-level key {unknown[0]!r}")
    tables = data.get("mutant", [])
    if not isinstance(tables, list):
        raise ValueError(f"{path.name}: 'mutant' must be an array of tables")
    entries = tuple(_equivalent(i, table) for i, table in enumerate(tables, 1))
    _reject_repeated_names(entries)
    return entries


def _label(index: int, table: Mapping[str, object]) -> str:
    name = table.get("name")
    if isinstance(name, str) and name:
        return f"entry {index} ({name})"
    return f"entry {index}"


def _equivalent(index: int, table: object) -> Equivalent:
    if not isinstance(table, dict):
        raise ValueError(f"entry {index}: expected a table")
    label = _label(index, table)
    missing = sorted(EQUIVALENT_KEYS - set(table))
    if missing:
        raise ValueError(f"{label}: missing key {missing[0]}")
    unknown = sorted(set(table) - EQUIVALENT_KEYS)
    if unknown:
        raise ValueError(f"{label}: unknown key {unknown[0]}")
    for key in sorted(EQUIVALENT_KEYS):
        value = table[key]
        if not (isinstance(value, str) and value.strip()):
            raise ValueError(f"{label}: {key} must be a non-blank string")
    return Equivalent(table["name"], table["diff_sha256"], table["reason"])


def _reject_repeated_names(entries: Sequence[Equivalent]) -> None:
    seen: set[str] = set()
    for index, entry in enumerate(entries, 1):
        if entry.name in seen:
            raise ValueError(
                f"entry {index} ({entry.name}): name appears more than once"
            )
        seen.add(entry.name)


def _prefixes(modules: Sequence[str]) -> tuple[str, ...]:
    return tuple(f"{module}." for module in modules)


def _status_problem(
    name: str,
    status: str,
    listed: Mapping[str, Equivalent],
    diffs: Mapping[str, str],
) -> str | None:
    if status in DETECTED:
        return None
    if status != "survived":
        return f"{name}: {status}"
    entry = listed.get(name)
    if entry is None:
        return f"{name}: survived, not in mutation/equivalent-mutants.toml"
    if entry.diff_sha256 != diffs.get(name):
        return f"{name}: stale entry (diff changed)"
    return None


def judge(
    results: Sequence[tuple[str, str]],
    equivalents: Sequence[Equivalent],
    diffs: Mapping[str, str],
    modules: Sequence[str],
) -> tuple[str, ...]:
    """Return the problems that fail the gate, sorted by mutant name.

    For one mutant the status problem comes before the stale-entry problem.
    """
    prefixes = _prefixes(modules)
    chosen = tuple((n, s) for n, s in results if n.startswith(prefixes))
    listed = {entry.name: entry for entry in equivalents}
    surviving = {name for name, status in chosen if status == "survived"}
    found = [
        (name, 0, problem)
        for name, status in chosen
        if (problem := _status_problem(name, status, listed, diffs))
    ]
    stale = [
        (entry.name, 1, f"{entry.name}: stale entry (no surviving mutant)")
        for entry in equivalents
        if entry.name.startswith(prefixes) and entry.name not in surviving
    ]
    return tuple(problem for _, _, problem in sorted(found + stale))


def _status_order(statuses: Sequence[str]) -> list[str]:
    present = set(statuses)
    known = [status for status in REPORT_ORDER if status in present]
    return known + sorted(present - set(REPORT_ORDER))


def report(results: Sequence[tuple[str, str]], modules: Sequence[str]) -> str:
    """Count mutants per status and list the timeouts apart from `killed`."""
    prefixes = _prefixes(modules)
    chosen = [(n, s) for n, s in results if n.startswith(prefixes)]
    statuses = [status for _, status in chosen]
    lines = [f"{s}: {statuses.count(s)}" for s in _status_order(statuses)]
    timeouts = sorted(name for name, status in chosen if status == "timeout")
    if timeouts:
        lines.append(f"timeouts ({len(timeouts)}):")
        lines.extend(f"    {name}" for name in timeouts)
    return "\n".join(lines)


def run_mutmut(*args: str) -> str:
    # The console script sits beside the interpreter of the active environment.
    executable = Path(sys.executable).with_name("mutmut")
    done = subprocess.run(
        [str(executable), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if done.returncode != 0:
        raise SystemExit(f"mutmut {' '.join(args)} failed:\n{done.stderr}{done.stdout}")
    return done.stdout


def diff_hashes(names: Sequence[str]) -> dict[str, str]:
    return {
        name: hashlib.sha256(run_mutmut("show", name).encode("utf-8")).hexdigest()
        for name in names
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--list" in args:
        print("\n".join(CRITICAL_MODULES))
        return 0
    modules = tuple(args) or CRITICAL_MODULES
    # Plain `mutmut results` leaves out the killed mutants.
    results = parse_results(run_mutmut("results", "--all", "true"))
    prefixes = _prefixes(modules)
    survivors = [
        name
        for name, status in results
        if status == "survived" and name.startswith(prefixes)
    ]
    problems = judge(
        results, load_equivalents(EQUIVALENTS), diff_hashes(survivors), modules
    )
    summary = report(results, modules)
    if summary:
        print(summary)
    for problem in problems:
        print(problem)
    if problems:
        return 1
    print("mutation gate: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
