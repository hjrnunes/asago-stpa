#!/usr/bin/env python
"""Writes or checks the published contract files.

With `--write` it regenerates both schema copies, the four bundle fixtures and
`labels.json` from the hand-built builders. With `--check` it exits 1 when any
of those files differs from what the builders produce, so an edited fixture is
detected before it reaches the contract.
"""

import argparse
import json
import sys
from pathlib import Path

from asago_stpa.export.schema import schema_bytes

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from contract.builders import (  # noqa: E402
    LABELS,
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)

FIXTURES = ROOT / "tests" / "fixtures" / "analysis"
SCHEMA_COPIES = (
    ROOT / "schema" / "stpa-analysis-v1.schema.json",
    ROOT / "src" / "asago_stpa" / "schema" / "stpa-analysis-v1.schema.json",
)
BUILDERS = (
    ("payments-complete", payments_complete),
    ("payments-partial", payments_partial),
    ("payments-blocked", payments_blocked),
    ("empty-complete", empty_complete),
)


def bundle_bytes(bundle) -> bytes:
    """The fixture form of one bundle: two-space indent plus a newline."""
    return bundle.model_dump_json(indent=2).encode("utf-8") + b"\n"


def labels_json() -> bytes:
    """The labels file: one mapping per fixture, label to record id."""
    mapping = {fixture: dict(labels) for fixture, labels in LABELS}
    text = json.dumps(mapping, indent=2, sort_keys=True)
    return (text + "\n").encode("utf-8")


def generated() -> tuple[tuple[Path, bytes], ...]:
    """Every generated file with the bytes it must hold."""
    files = [(path, schema_bytes()) for path in SCHEMA_COPIES]
    for name, build in BUILDERS:
        files.append((FIXTURES / f"{name}.json", bundle_bytes(build())))
    files.append((FIXTURES / "labels.json", labels_json()))
    return tuple(files)


def write() -> int:
    """Regenerate every file the contract publishes."""
    for path, content in generated():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


def check() -> int:
    """Exit 1 naming every file that differs from its generated form."""
    drift = [
        str(path.relative_to(ROOT))
        for path, content in generated()
        if not path.exists() or path.read_bytes() != content
    ]
    if drift:
        for name in drift:
            print(f"drift: {name} differs from its generated form")
        return 1
    print("contract files are current")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="regenerate the files")
    group.add_argument("--check", action="store_true", help="exit 1 on any drift")
    args = parser.parse_args()
    return write() if args.write else check()


if __name__ == "__main__":
    raise SystemExit(main())
