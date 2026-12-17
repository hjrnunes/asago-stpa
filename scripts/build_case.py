"""Build the `v2` folder of a recorded case from the recording of a live run.

    uv run --frozen python scripts/build_case.py payments-tools \\
        --recording runs/<run>/replies.jsonl \\
        [--resolutions runs/<run>/resolutions.yaml] \\
        -- --use-case inputs/use-case.md --risks inputs/risks.json

The arguments after `--` are those of `asago-stpa analyse`; a path that exists under
the case folder is written relative to it. The script replays the recording,
writes the expected files and prints their names. Run it with the same code that
made the recording: a changed prompt or schema misses the recording.
"""

import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from case_harness import CASES, write_case  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("case", help="the folder name under tests/cases")
    parser.add_argument("--recording", type=Path, required=True)
    parser.add_argument("--resolutions", type=Path)
    given = list(sys.argv[1:] if argv is None else argv)
    split = given.index("--") if "--" in given else len(given)
    args = parser.parse_args(given[:split])
    analyse = given[split + 1 :]
    with tempfile.TemporaryDirectory() as scratch:
        written = write_case(
            CASES / args.case, args.recording, analyse, args.resolutions, Path(scratch)
        )
    print("\n".join(written))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
