"""The recording command: `python -m asago_stpa.testing.record CASE_DIR`.

The command runs the case in `CASE_DIR` with the answers of its `script.yaml` and
writes `replay.jsonl`, `analysis.json` and, when the case has `resolutions.yaml`,
`analysis-resolved.json`. Rerun it after a change of the method, the script or the
inputs, and commit what it writes. A replay file is never edited by hand.

The command exits with 0 when it wrote the files, 1 when the case could not be
read or the run could not finish, and 2 when it got no case directory.
"""

import sys
from collections.abc import Sequence
from pathlib import Path

from asago_stpa.runner import RunAborted
from asago_stpa.testing.cases import record_case

USAGE = "usage: python -m asago_stpa.testing.record CASE_DIR"


def main(argv: Sequence[str]) -> int:
    """Record the case named by `argv` and return the exit status."""
    if len(argv) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        record_case(Path(argv[0]))
    except (OSError, ValueError, RunAborted) as error:
        print(f"record: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
