"""Replay a recorded case through the command line and compare it with the case.

A case is a folder `tests/cases/<name>/` that holds `inputs/` and a `v2/` folder:

- `case.json`: the `analyse` arguments, paths relative to the case folder.
- `recording.jsonl`: the replies of a live run.
- `analysis.json`, `report.md`, `exit.json`: what the first pass produced.
- `resolutions.yaml`, `analysis-resolved.json.gz`, `report-resolved.md`: the
  second pass, only when the first pass stopped at a conflict.
- `prompts/<family>.txt`: the first request of each call family.

`replay_case` runs the passes offline against the recording. `differences` names
every file whose bytes differ from the case. `write_case` rebuilds the expected
files from a recording; `scripts/build_case.py` calls it.
"""

import gzip
import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

from asago_stpa import cli
from asago_stpa.acquire.protocol import RenderedRequest
from asago_stpa.acquire.replay import ReplayAcquirer

CASES = Path(__file__).parent / "cases"
V2 = "v2"
PERSON = "case replay"
PLACEHOLDER_PROFILE = "model-a-prof"
_SHA = re.compile(r"\b[0-9a-f]{64}\b")


@dataclass
class CaseRun:
    """What replaying a case produced: files by name, exit codes and requests."""

    files: dict[str, bytes] = field(default_factory=dict)
    exits: dict[str, int] = field(default_factory=dict)
    requests: list[RenderedRequest] = field(default_factory=list)


def neutral_recording(data: bytes) -> bytes:
    """`data`, the lines of a recording, with each model profile renamed to the
    placeholder: a replay copies the name into every file of the case."""
    lines = []
    for raw in data.decode().splitlines():
        line = json.loads(raw)
        if line.get("model_profile") is not None:
            line["model_profile"] = PLACEHOLDER_PROFILE
        lines.append(json.dumps(line, ensure_ascii=False, separators=(",", ":")))
    return ("\n".join(lines) + "\n").encode()


def case_dirs(root: Path = CASES) -> list[Path]:
    """The cases that hold a v2 recording, in name order."""
    return sorted(p.parent.parent for p in root.glob(f"*/{V2}/recording.jsonl"))


def _arguments(case: Path) -> list[str]:
    spec = json.loads((case / V2 / "case.json").read_text())
    return [str(case / a) if (case / a).exists() else a for a in spec["analyse"]]


def _main(argv: Sequence[str], run: CaseRun) -> int:
    """`cli.main` with each replayed request kept in `run.requests`."""
    original = ReplayAcquirer.acquire

    async def capture(self, request):  # noqa: ANN001, ANN202
        run.requests.append(request)
        return await original(self, request)

    with mock.patch.object(ReplayAcquirer, "acquire", capture):
        return cli.main(list(argv))


def _keep(run: CaseRun, name: str, path: Path, convert=lambda data: data) -> None:  # noqa: ANN001
    """Keep a file the run wrote; a pass that stopped early wrote none."""
    if path.exists():
        run.files[name] = convert(path.read_bytes())


def replay_case(case: Path, out: Path, resolutions: Path | None = None) -> CaseRun:
    """Run the first pass, and the second when the case holds resolutions or
    `resolutions` names a file, all from the recording and into `out`."""
    run = CaseRun()
    recording = case / V2 / "recording.jsonl"
    first = out / "first"
    run.exits["analyse"] = _main(
        ["analyse", *_arguments(case), "--replay", str(recording), "--out", str(first)],
        run,
    )
    _keep(run, "analysis.json", first / "analysis.json")
    _keep(run, "report.md", first / "report.md")
    chosen = resolutions or (case / V2 / "resolutions.yaml")
    if chosen.exists() and "analysis.json" in run.files:
        second = out / "second"
        run.exits["resolve"] = _main(
            [
                "resolve",
                "--analysis", str(first / "analysis.json"),
                "--resolutions", str(chosen),
                "--person", PERSON,
                "--replay", str(recording),
                "--out", str(second),
            ],
            run,
        )  # fmt: skip
        _keep(run, "analysis-resolved.json.gz", second / "analysis.json", gzipped)
        _keep(run, "report-resolved.md", second / "report.md")
    run.files.update(
        {f"prompts/{f}.txt": t.encode() for f, t in first_prompts(run.requests).items()}
    )
    run.files["exit.json"] = (json.dumps(run.exits, sort_keys=True) + "\n").encode()
    return run


def gzipped(data: bytes) -> bytes:
    """`data` as gzip with no timestamp, so the same bytes give the same file."""
    return gzip.compress(data, compresslevel=9, mtime=0)


def first_prompts(requests: Sequence[RenderedRequest]) -> dict[str, str]:
    """The system and user text of the first request of each family: the one of
    attempt 0 whose request id sorts first."""
    first: dict[str, RenderedRequest] = {}
    for request in sorted(requests, key=lambda r: r.request_id):
        if request.attempt == 0:
            first.setdefault(request.family, request)
    return {
        family: f"## system\n{r.system}\n\n## user\n{r.user}\n"
        for family, r in sorted(first.items())
    }


def expected_files(case: Path) -> dict[str, bytes]:
    """The files of the case that a replay must reproduce."""
    base = case / V2
    names = [
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if p.is_file()
        and p.name not in ("recording.jsonl", "case.json", "resolutions.yaml")
    ]
    return {name: (base / name).read_bytes() for name in sorted(names)}


def differences(case: Path, run: CaseRun) -> list[str]:
    """One line for each file that is missing, unexpected or different."""
    expected = expected_files(case)
    found = []
    for name in sorted(expected.keys() | run.files.keys()):
        if name not in run.files:
            found.append(f"{name}: the replay did not produce it")
        elif name not in expected:
            found.append(f"{name}: the case does not hold it")
        elif expected[name] != run.files[name]:
            why = _first_difference(expected[name], run.files[name])
            found.append(f"{name}: {why}")
    return found


def _first_difference(want: bytes, got: bytes) -> str:
    if want[:2] == b"\x1f\x8b":
        want, got = gzip.decompress(want), gzip.decompress(got)
    left, right = want.decode().splitlines(), got.decode().splitlines()
    for number, (a, b) in enumerate(zip(left, right, strict=False), 1):
        if a != b:
            return f"line {number}: expected {a[:100]!r}, got {b[:100]!r}"
    return f"{len(left)} lines expected, {len(right)} got"


def point_resolutions_at(text: str, analysis: bytes) -> str:
    """`text` with every `bundle_sha256` replaced by the digest of `analysis`."""
    digest = hashlib.sha256(analysis).hexdigest()
    return _SHA.sub(digest, text)


def write_case(
    case: Path,
    recording: Path,
    analyse: Sequence[str],
    resolutions: Path | None,
    scratch: Path,
) -> list[str]:
    """Write the `v2` folder of `case` from a recording.

    `analyse` holds the arguments of the first pass; a path that exists under the
    case folder is written relative to it. `resolutions` is the decision file of a
    live second pass: its digests are pointed at the replayed first pass. The
    expected files come from replaying the recording, and the list returned names
    the files written.
    """
    base = case / V2
    base.mkdir(parents=True, exist_ok=True)
    (base / "recording.jsonl").write_bytes(neutral_recording(recording.read_bytes()))
    spec = json.dumps({"analyse": list(analyse)}, indent=2)
    (base / "case.json").write_text(spec + "\n")
    first = replay_case(case, scratch / "probe")
    chosen = None
    if resolutions is not None:
        held = first.files["analysis.json"]
        text = point_resolutions_at(resolutions.read_text(), held)
        chosen = base / "resolutions.yaml"
        chosen.write_text(text)
    run = replay_case(case, scratch / "final", chosen)
    for name in [p for p in expected_files(case) if p not in run.files]:
        (base / name).unlink()
    for name, data in run.files.items():
        target = base / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return sorted(run.files)


def main(argv: Sequence[str]) -> int:
    """`python tests/case_harness.py <case folder> <scratch folder>`: replay the
    case and print each difference. The test of another hash seed runs this."""
    case, scratch = Path(argv[0]), Path(argv[1])
    found = differences(case, replay_case(case, scratch))
    print("\n".join(found))
    return 1 if found else 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
