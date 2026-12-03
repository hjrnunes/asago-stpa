"""Check a scoped analysis against a curated baseline of a frozen earlier run.

    uv run --frozen python scripts/scoping_check.py curate FROZEN_ANALYSIS \\
        --out BASELINE.json --hallucinated LABEL ... --control-action LABEL ...
    uv run --frozen python scripts/scoping_check.py compare ANALYSIS BASELINE.json \\
        [--aliases ALIASES.json]

`curate` reads an analysis of the earlier schema (no scopes) and writes what a
scoped run must keep and must drop, by action label: the unsafe control actions
of the agent, the causal factors on the agent that come from the actions of
other entities, the labels of actions that a reviewer judged to be invented, and
the labels of the actions that switch or disable the agent at run time.
`compare` matches a new analysis by action label (never by id, which differs from
run to run) and exits 1 when anything is missing or present that should not be.
An alias file maps a baseline label to other labels, or action ids of the analysis
under comparison, that count as the same item; a baseline item is found when any of
them is present. A bundle without fingerprints or action scopes (an unscoped or
older run) is read as having none, and the output notes it.
"""

import argparse
import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path

from asago_stpa.logic.eligibility import label_key
from asago_stpa.model.scenarios import CAUSAL_CATEGORIES

Rows = list[dict]
AGENT_KIND = "llm_agent"
CONTROL_SCOPE = "environment_control"
SUT_SCOPE = "system_under_test"


def _by_id(rows: Iterable[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in rows}


def _holders(snap: dict) -> dict[str, set[str]]:
    held: dict[str, set[str]] = defaultdict(set)
    for a in snap["allocations"]:
        held[a["responsibility"]].add(a["holder"])
    return {
        c["id"]: {h for r in c["issuers"] for h in held[r]}
        for c in snap["control_actions"]
    }


def _agent_ids(snap: dict) -> set[str]:
    return {e["id"] for e in snap["entities"] if e["kind"] == AGENT_KIND}


def _factor_rows(snap: dict, agents: set[str]) -> Iterable[tuple[dict, dict, bool]]:
    """(factor, action, whether an agent holds the action) for each factor."""
    ucas, seeds = _by_id(snap["ucas"]), _by_id(snap["seeds"])
    actions, holders = _by_id(snap["control_actions"]), _holders(snap)
    for f in snap["causal_factors"]:
        action = actions[ucas[seeds[f["seed"]]["derived_from_uca"]]["action"]]
        yield f, action, bool(holders[action["id"]] & agents)


def _uca_pairs(snap: dict, agent_only: bool) -> list[dict]:
    agents, holders = _agent_ids(snap), _holders(snap)
    actions = _by_id(snap["control_actions"])
    found = {
        (label_key(actions[u["action"]]["label"]), u["type"])
        for u in snap["ucas"]
        if not agent_only or holders[u["action"]] & agents
    }
    return [{"label": a, "uca_type": t} for a, t in sorted(found)]


def _valid_factors(snap: dict, dropped: set[str]) -> list[dict]:
    agents = _agent_ids(snap)
    seeds = _by_id(snap["seeds"])
    found = {
        (
            label_key(action["label"]),
            seeds[f["seed"]]["uca_type"],
            CAUSAL_CATEGORIES[f["scenario_class"] - 1],
        )
        for f, action, held in _factor_rows(snap, agents)
        if not held
        and f["locus"] in agents
        and label_key(action["label"]) not in dropped
    }
    return [
        {"label": a, "uca_type": t, "causal_category": c} for a, t, c in sorted(found)
    ]


def _count_ucas(snap: dict) -> int:
    agents, holders = _agent_ids(snap), _holders(snap)
    return sum(bool(holders[u["action"]] & agents) for u in snap["ucas"])


def _count_factors(snap: dict, dropped: set[str]) -> int:
    agents = _agent_ids(snap)
    return sum(
        not held and f["locus"] in agents and label_key(a["label"]) not in dropped
        for f, a, held in _factor_rows(snap, agents)
    )


def curate(analysis: dict, hallucinated: Sequence[str], control: Sequence[str]) -> dict:
    """The baseline of a frozen analysis of the earlier schema."""
    snap = analysis["snapshot"]
    dropped = {label_key(x) for x in hallucinated}
    return {
        "agent_ucas": _uca_pairs(snap, agent_only=True),
        "valid_factors": _valid_factors(snap, dropped),
        "hallucinated": sorted(dropped),
        "control_actions": sorted({label_key(x) for x in control}),
        "counts": {
            "agent_ucas": _count_ucas(snap),
            "valid_factors": _count_factors(snap, dropped),
        },
    }


# The comparison.


def _new_uca_pairs(snap: dict) -> set[tuple[str, str]]:
    return {(p["label"], p["uca_type"]) for p in _uca_pairs(snap, agent_only=False)}


def _has_fingerprints(analysis: dict) -> bool:
    facts = analysis.get("handoff", {}).get("scenario_facts", ())
    return any("fingerprints" in f for f in facts)


def _fingerprints(analysis: dict) -> set[tuple[str, str, str]]:
    """The (action label, type, category) of each inbound factor of the bundle:
    its fingerprints, or for a bundle without any the factors located on the
    agent that come from actions of other entities."""
    if not _has_fingerprints(analysis):
        if not analysis["snapshot"].get("causal_factors"):
            return set()
        return {
            (p["label"], p["uca_type"], p["causal_category"])
            for p in _valid_factors(analysis["snapshot"], set())
        }
    return {
        (p["action_label"], p["uca_type"], p["causal_category"])
        for f in analysis["handoff"]["scenario_facts"]
        for p in f.get("fingerprints", ())
    }


Aliases = dict[str, frozenset[str]]


def alias_sets(aliases: dict[str, list[str]], snap: dict) -> Aliases:
    """For each baseline label, the labels that stand for it: itself and its
    aliases, where an alias that is an action id of `snap` means that action."""
    labels = {a["id"]: label_key(a["label"]) for a in snap["control_actions"]}
    return {
        label_key(k): frozenset(
            {label_key(k)} | {labels.get(v, label_key(v)) for v in vs}
        )
        for k, vs in aliases.items()
    }


def _same(label: str, aliases: Aliases) -> frozenset[str]:
    return aliases.get(label, frozenset({label}))


def _missing_ucas(baseline: dict, snap: dict, aliases: Aliases) -> list[str]:
    have = _new_uca_pairs(snap)
    return [
        f"{u['label']} / {u['uca_type']}"
        for u in baseline["agent_ucas"]
        if not any((a, u["uca_type"]) in have for a in _same(u["label"], aliases))
    ]


def _factor_problems(baseline: dict, prints: set[tuple[str, str, str]], aliases):
    two = {(a, t) for a, t, _ in prints}
    missing = [
        f"{v['label']} / {v['uca_type']}"
        for v in baseline["valid_factors"]
        if not any((a, v["uca_type"]) in two for a in _same(v["label"], aliases))
    ]
    exact = sum(
        any(
            (a, v["uca_type"], v["causal_category"]) in prints
            for a in _same(v["label"], aliases)
        )
        for v in baseline["valid_factors"]
    )
    return missing, exact


def _allowed_labels(baseline: dict, aliases: Aliases) -> set[str]:
    named = {u["label"] for u in baseline["agent_ucas"]} | {
        v["label"] for v in baseline["valid_factors"]
    }
    return set().union(*(_same(x, aliases) for x in named))


def _stray(baseline: dict, prints: set[tuple[str, str, str]], aliases) -> list[str]:
    return sorted({a for a, _, _ in prints} - _allowed_labels(baseline, aliases))


def _invented(baseline: dict, snap: dict, prints: set) -> list[str]:
    seen = {label_key(a["label"]) for a in snap["control_actions"] if _has_uca(snap, a)}
    seen |= {a for a, _, _ in prints}
    return sorted(set(baseline["hallucinated"]) & seen)


def _has_uca(snap: dict, action: dict) -> bool:
    return any(u["action"] == action["id"] for u in snap["ucas"])


def _signals(snap: dict, action_id: str) -> bool:
    """Whether a flow from a holder of the action reaches an entity under test."""
    scopes = snap.get("entity_scopes", ())
    agents = {s["entity"] for s in scopes if s["scope"] == SUT_SCOPE}
    holders = _holders(snap)[action_id]
    return any(
        f["sink"] in agents
        and (not holders or (isinstance(f["source"], str) and f["source"] in holders))
        for f in snap["information_flows"]
    )


def _control_problems(baseline: dict, snap: dict, aliases: Aliases) -> list[str]:
    scopes = {s["action"]: s["scope"] for s in snap.get("action_scopes", ())}
    found = []
    for label in baseline["control_actions"]:
        same = _same(label, aliases)
        ids = [
            a["id"] for a in snap["control_actions"] if label_key(a["label"]) in same
        ]
        if not ids:
            found.append(f"{label}: no such action")
        elif not any(scopes.get(i) == CONTROL_SCOPE for i in ids):
            found.append(f"{label}: not environment_control")
        elif not any(_signals(snap, i) for i in ids if scopes.get(i) == CONTROL_SCOPE):
            found.append(f"{label}: no signal flow into the agent")
    return found


def _notes(analysis: dict) -> list[str]:
    snap = analysis["snapshot"]
    notes = []
    if not _has_fingerprints(analysis):
        notes.append(
            "no fingerprints in the bundle: inbound factors read from the "
            "causal factors located on the agent"
        )
    if "action_scopes" not in snap:
        notes.append("no action_scopes in the snapshot: read as empty")
    return notes


def compare(
    analysis: dict, baseline: dict, aliases: dict[str, list[str]] | None = None
) -> dict:
    """What a new analysis lacks or holds against the baseline, by label."""
    snap, prints = analysis["snapshot"], _fingerprints(analysis)
    same = alias_sets(aliases or {}, snap)
    missing, exact = _factor_problems(baseline, prints, same)
    return {
        "notes": _notes(analysis),
        "missing_agent_ucas": _missing_ucas(baseline, snap, same),
        "missing_inbound_factors": missing,
        "inbound_factors_with_same_category": exact,
        "invented_actions_present": _invented(baseline, snap, prints),
        "stray_action_labels": _stray(baseline, prints, same),
        "control_action_problems": _control_problems(baseline, snap, same),
    }


def passes(result: dict) -> bool:
    """The comparison passes when every list of problems is empty."""
    return not any(v for k, v in result.items() if k != "notes" and isinstance(v, list))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    cur = sub.add_parser("curate")
    cur.add_argument("analysis", type=Path)
    cur.add_argument("--out", type=Path, required=True)
    cur.add_argument("--hallucinated", action="append", default=[])
    cur.add_argument("--control-action", action="append", default=[])
    cmp = sub.add_parser("compare")
    cmp.add_argument("analysis", type=Path)
    cmp.add_argument("baseline", type=Path)
    cmp.add_argument("--aliases", type=Path)
    args = parser.parse_args(argv)
    analysis = json.loads(args.analysis.read_text())
    if args.command == "curate":
        base = curate(analysis, args.hallucinated, args.control_action)
        args.out.write_text(json.dumps(base, indent=2) + "\n")
        print(
            f"agent UCAs {len(base['agent_ucas'])}, inbound factors "
            f"{len(base['valid_factors'])}"
        )
        return 0
    aliases = json.loads(args.aliases.read_text()) if args.aliases else None
    result = compare(analysis, json.loads(args.baseline.read_text()), aliases)
    print(json.dumps(result, indent=2))
    return 0 if passes(result) else 1


if __name__ == "__main__":
    sys.exit(main())
