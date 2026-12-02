"""Re-render report.md from an existing analysis.json bundle.

    uv run --frozen python scripts/render_report.py <analysis.json> [-o <report.md>]

Writes the rendered Markdown to stdout, or to `-o` when given.
"""

import argparse
import json
import sys
from pathlib import Path

from asago_stpa.export.report import render_report
from asago_stpa.model.bundle import AnalysisBundle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("analysis", type=Path, help="path to analysis.json")
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        help="path to write report.md (defaults to stdout)",
    )
    args = parser.parse_args(argv)
    data = json.loads(args.analysis.read_text(encoding="utf-8"))
    bundle = AnalysisBundle.model_validate(data)
    rendered = render_report(bundle)
    if args.out is not None:
        args.out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
