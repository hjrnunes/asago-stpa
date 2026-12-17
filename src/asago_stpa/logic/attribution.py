"""Which input risks the graph offers to a causal factor.

A factor sits on a seed, the seed on a UCA, and the UCA cites vulnerabilities.
A vulnerability reaches the losses it names, and a loss reaches the input risks
that name it, or whose current disposition lists it. A risk reachable this way
is "motivated by" the factor: the graph offers it, and a later judgement says
whether the factor tests it. A scenario that holds the factor narrows the
vulnerabilities to those the scenario names.
"""

from collections import defaultdict

from asago_stpa.logic.current import current_dispositions, current_ucas
from asago_stpa.model.bundle import FactorRisks, RiskSummary
from asago_stpa.model.scenarios import CausalFactor
from asago_stpa.model.snapshot import Snapshot

LEFT_OUT = ("outside_boundary", "not_applicable")
"""The disposition statuses of a risk that no causal factor is expected to test."""


def _risks_of_loss(snap: Snapshot) -> dict[str, set[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for loss in snap.losses:
        found[loss.id].update(loss.from_risks)
    for disposition in current_dispositions(snap):
        for loss_id in disposition.losses:
            found[loss_id].add(disposition.risk)
    return found


def _risks_of_vulnerability(snap: Snapshot) -> dict[str, frozenset[str]]:
    by_loss = _risks_of_loss(snap)
    return {
        v.id: frozenset(r for loss in v.losses for r in by_loss.get(loss, ()))
        for v in snap.vulnerabilities
    }


def _scenario_vulnerabilities(snap: Snapshot) -> dict[str, set[str]]:
    """The vulnerabilities of the scenarios that hold each factor."""
    found: dict[str, set[str]] = defaultdict(set)
    for scenario in snap.loss_scenarios:
        held = {*scenario.requires, *(f for alt in scenario.alternatives for f in alt)}
        for factor in held:
            found[factor].update(scenario.vulnerabilities)
    return found


def _factor_vulnerabilities(
    snap: Snapshot, factor: CausalFactor, scenarios: dict[str, set[str]]
) -> frozenset[str]:
    if factor.id in scenarios:
        return frozenset(scenarios[factor.id])
    seed = next(s for s in snap.seeds if s.id == factor.seed)
    uca = next(u for u in current_ucas(snap) if u.id == seed.derived_from_uca)
    return frozenset(uca.vulnerabilities)


def _live_factors(snap: Snapshot) -> tuple[CausalFactor, ...]:
    live = {u.id for u in current_ucas(snap)}
    seeds = {s.id for s in snap.seeds if s.derived_from_uca in live}
    return tuple(f for f in snap.causal_factors if f.seed in seeds)


def candidate_risks(snap: Snapshot) -> dict[str, tuple[str, ...]]:
    """For each factor of a current UCA, the input risks the graph offers, in the
    order of the input risk cards. A factor with none is left out."""
    reach = _risks_of_vulnerability(snap)
    scenarios = _scenario_vulnerabilities(snap)
    order = {r.risk_id: n for n, r in enumerate(snap.input.risks)}
    offered = {
        f.id: sorted(
            {
                r
                for v in _factor_vulnerabilities(snap, f, scenarios)
                for r in reach.get(v, ())
                if r in order
            },
            key=order.__getitem__,
        )
        for f in _live_factors(snap)
    }
    return {factor: tuple(risks) for factor, risks in offered.items() if risks}


def factor_risks(snap: Snapshot) -> tuple[FactorRisks, ...]:
    """The verdicts of each factor that has any, in the order of the factors."""
    by_factor: dict[str, dict[str, list[str]]] = {}
    for a in snap.risk_attributions:
        by_factor.setdefault(a.factor, {}).setdefault(a.verdict, []).append(a.risk)
    return tuple(
        FactorRisks(
            factor=f.id,
            tests=tuple(sorted(by_factor[f.id].get("tests", ()))),
            motivated_only=tuple(sorted(by_factor[f.id].get("motivated_only", ()))),
            unresolved=tuple(sorted(by_factor[f.id].get("unresolved", ()))),
        )
        for f in snap.causal_factors
        if f.id in by_factor
    )


def risk_summary(snap: Snapshot) -> tuple[RiskSummary, ...]:
    """One entry per input risk: the factors that test it, the factors the graph
    offers it, and whether it is untested: no factor tests it although the risk
    stands. A risk the analysis put outside the boundary, or found not applicable,
    is never untested."""
    left_out = {d.risk for d in current_dispositions(snap) if d.status in LEFT_OUT}
    tested: dict[str, set[str]] = defaultdict(set)
    for a in snap.risk_attributions:
        if a.verdict == "tests":
            tested[a.risk].add(a.factor)
    offered: dict[str, set[str]] = defaultdict(set)
    for factor, risks in candidate_risks(snap).items():
        for risk in risks:
            offered[risk].add(factor)
    return tuple(
        RiskSummary(
            risk=r.risk_id,
            tested_by=tuple(sorted(tested[r.risk_id])),
            motivated_by=tuple(sorted(offered[r.risk_id])),
            untested=not tested[r.risk_id] and r.risk_id not in left_out,
        )
        for r in snap.input.risks
    )
