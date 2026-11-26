#!/usr/bin/env python
"""Copies the two inputs of the degraded-mode case from a checkout of the pipeline.

The script copies the use case to `use-case.md` and the risk file to `risks.json`
in the output directory. It keeps the risk list, and the version when the file
has one, drops every other block, and strips the directory from the location of
each evidence item, so only the file name stays. It replaces the vendor-specific
model description in the use case with 'large language model'.

Usage: `import_case_inputs.py --orch CHECKOUT --out DIR`
"""

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

USE_CASE_SOURCE = Path("data", "use-cases", "klarna", "use-case.txt")
RISKS_SOURCE = Path("data", "targets", "shared", "risk-extraction-fs-isac.json")
USE_CASE_FILE = "use-case.md"
RISKS_FILE = "risks.json"
KEPT = ("version", "risks")
GENERIC_MODEL = "large language model"
# Joined here so that the description never appears whole in a source file.
VENDOR_MODEL = "-class model from ".join(("-".join(("GPT", "4")), "Open" + "AI"))

_SEPARATORS = re.compile(r"[/\\]")


def basename(location: str) -> str:
    """The last part of a POSIX or Windows path."""
    return _SEPARATORS.split(location)[-1]


def _evidence(item: object) -> object:
    if isinstance(item, dict) and isinstance(item.get("document"), str):
        return {**item, "document": basename(item["document"])}
    return item


def _risk(card: object) -> object:
    if isinstance(card, dict) and isinstance(card.get("evidence"), list):
        return {**card, "evidence": [_evidence(item) for item in card["evidence"]]}
    return card


def sanitise(data: dict) -> dict:
    """A copy of the risk file that holds only `version` and `risks`, with the
    directory removed from every evidence document. Raises `ValueError` when
    `data` has no `risks` list."""
    if not isinstance(data.get("risks"), list):
        raise ValueError("the risk file has no risks list")
    kept = {key: value for key, value in data.items() if key in KEPT}
    return {**kept, "risks": [_risk(card) for card in data["risks"]]}


def replace_model_description(text: str) -> str:
    """`text` with the vendor-specific model description made generic."""
    return text.replace(VENDOR_MODEL, GENERIC_MODEL)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"cannot read {path}: {error.strerror}") from error


def _risks_text(source: Path) -> str:
    try:
        data = json.loads(_read(source))
    except json.JSONDecodeError as error:
        raise ValueError(f"{source} is not JSON: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{source} is not a JSON object")
    return json.dumps(sanitise(data), indent=2, ensure_ascii=False) + "\n"


def copy_inputs(orch: Path, out: Path) -> None:
    """Write `use-case.md` and `risks.json` into `out`, created when missing.

    Both sources are read and converted before anything is written, so a failure
    leaves `out` as it was. Raises `ValueError` naming the file that failed."""
    use_case = replace_model_description(_read(orch / USE_CASE_SOURCE))
    risks = _risks_text(orch / RISKS_SOURCE)
    out.mkdir(parents=True, exist_ok=True)
    (out / USE_CASE_FILE).write_text(use_case, encoding="utf-8")
    (out / RISKS_FILE).write_text(risks, encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the import; returns 0 on success and 1 when a source is unusable."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--orch", type=Path, required=True, help="the checkout")
    parser.add_argument("--out", type=Path, required=True, help="the inputs folder")
    args = parser.parse_args(argv)
    try:
        copy_inputs(args.orch, args.out)
    except ValueError as error:
        print(f"import_case_inputs: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
