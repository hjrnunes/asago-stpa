"""Pin or dump the prompts the stages write for the recorded case snapshots.

    uv run --frozen python scripts/prompt_golden.py write
    uv run --frozen python scripts/prompt_golden.py dump /tmp/prompts-before

`write` regenerates the digests that `tests/pipeline/test_prompt_golden.py`
checks; run it only in a commit that changes prompt text on purpose. `dump`
writes every prompt in full, so two checkouts compare with `diff -r`.
"""

import importlib
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent.parent / "tests" / "pipeline"


def main(argv: list[str]) -> int:
    sys.path.insert(0, str(TESTS))
    prompt_golden = importlib.import_module("prompt_golden")
    if argv[:1] == ["write"] and len(argv) == 1:
        prompt_golden.write_golden()
        return 0
    if argv[:1] == ["dump"] and len(argv) == 2:
        prompt_golden.dump(Path(argv[1]))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
