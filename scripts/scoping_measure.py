"""Measure two analyses against each other: mechanisms and cost.

    uv run --frozen python scripts/scoping_measure.py mechanisms PITCH PRODUCTION
    uv run --frozen python scripts/scoping_measure.py cost BEFORE AFTER

`mechanisms` lists the structural mechanisms found on a small (pitch) input and
whether the analysis of the full (production) input finds them again. A
mechanism is a fingerprint without the action label: the UCA type, the causal
category, the kind of locus and the origin. A scenario whose vulnerabilities the
stage defaulted is counted apart and left out of the comparison. `cost` prints
the requests and tokens of each analysis, and of each call family, with the
change from the first to the second. Both print JSON; neither estimates.
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

DEFAULTED_RULE = "scenarios.vulnerabilities_defaulted"
Mechanism = tuple[str, str, str, str]


def defaulted(analysis: dict) -> set[str]:
    """The scenarios whose vulnerabilities the stage defaulted."""
    return {
        s
        for f in analysis["snapshot"]["findings"]
        if f["rule"] == DEFAULTED_RULE
        for s in f["subjects"]
    }


def _mechanisms(analysis: dict, skip: set[str]) -> set[Mechanism]:
    return {
        (p["uca_type"], p["causal_category"], p["locus_kind"], p["origin"])
        for facts in analysis["handoff"]["scenario_facts"]
        if facts["loss_scenario"] not in skip
        for p in facts["fingerprints"]
    }


def _labelled(analysis: dict, skip: set[str]) -> set[tuple[str, Mechanism]]:
    return {
        (
            p["action_label"],
            (p["uca_type"], p["causal_category"], p["locus_kind"], p["origin"]),
        )
        for facts in analysis["handoff"]["scenario_facts"]
        if facts["loss_scenario"] not in skip
        for p in facts["fingerprints"]
    }


def _row(m: Mechanism) -> str:
    return " / ".join(m)


def mechanisms(pitch: dict, production: dict) -> dict:
    """Which mechanisms of the pitch analysis the production analysis finds."""
    skip_pitch, skip_prod = defaulted(pitch), defaulted(production)
    found_pitch = _mechanisms(pitch, skip_pitch)
    found_prod = _mechanisms(production, skip_prod)
    same_label = _labelled(pitch, skip_pitch) & _labelled(production, skip_prod)
    return {
        "pitch_mechanisms": len(found_pitch),
        "found_in_production": len(found_pitch & found_prod),
        "missing_in_production": sorted(_row(m) for m in found_pitch - found_prod),
        "only_in_production": len(found_prod - found_pitch),
        "same_action_label_and_mechanism": len(same_label),
        "defaulted_vulnerability_scenarios": {
            "pitch": len(skip_pitch),
            "production": len(skip_prod),
        },
    }


# Cost.


def _by_family(analysis: dict) -> dict[str, dict[str, int]]:
    rows: dict[str, Counter] = {}
    for r in analysis["snapshot"]["requests"]:
        c = rows.setdefault(r["family"], Counter())
        c["requests"] += 1
        c["input_tokens"] += r["input_tokens"]
        c["output_tokens"] += r["output_tokens"]
        c["not_applied"] += r["outcome"] != "applied"
    return {k: dict(v) for k, v in sorted(rows.items())}


def _totals(analysis: dict) -> dict[str, int]:
    run = analysis["run"]
    return {
        k: run[k] for k in ("requests", "questions", "input_tokens", "output_tokens")
    }


def _change(before: int, after: int) -> float | None:
    return None if before == 0 else round(100 * (after - before) / before, 1)


def cost(before: dict, after: dict) -> dict:
    """The requests and tokens of two analyses and the change between them."""
    one, two = _totals(before), _totals(after)
    return {
        "before": one,
        "after": two,
        "change_percent": {k: _change(one[k], two[k]) for k in one},
        "families_before": _by_family(before),
        "families_after": _by_family(after),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("mechanisms", "cost"))
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args(argv)
    first = json.loads(args.first.read_text())
    second = json.loads(args.second.read_text())
    run = mechanisms if args.command == "mechanisms" else cost
    print(json.dumps(run(first, second), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
