"""Stage 5, last step: say which input risks each causal factor tests.

One call per UCA and part judges its refined causal factors against the input
risks the graph offers them (`logic/attribution.py`); a UCA whose pairs exceed
`PAIR_LIMIT` is judged in parts, so a reply stays within the output budget. The
scenario calls never see a risk card. A reply lists only the pairs it judges
`tests` or `unresolved`; the rest are `motivated_only`. A reply that stays invalid
is repaired pair by pair, and a UCA whose call fails leaves its factors without a
verdict, with a finding. A risk that no factor tests gets a finding too.
"""

import asyncio
from collections.abc import Mapping, Sequence
from typing import cast

from asago_stpa.logic.attribution import LEFT_OUT, candidate_risks
from asago_stpa.logic.current import current_dispositions
from asago_stpa.model.base import EvidenceRef, ProvenanceRef
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.scenarios import CausalFactor, RiskAttribution, RiskMechanism
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.ucas import UCA
from asago_stpa.pipeline.aliases import alias_of, risk_of
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.calls import Call, CallResult, ask, record_calls
from asago_stpa.pipeline.prompts.s5_risk import SYSTEM, user_prompt
from asago_stpa.pipeline.schemas.s5 import RiskVerdictOut, Stage5RiskOutput
from asago_stpa.pipeline.stage import StageContext
from asago_stpa.pipeline.validators.s5_risk import (
    RiskFrame,
    Settled,
    risk_problems,
    settle,
)

FAMILY = "stage5_risk_attribution"
UNATTRIBUTED_RULE = "attribution.unattributed"
UNTESTED_RULE = "attribution.risk_untested"
REASON_LIMIT = 300
PAIR_LIMIT = 150

Pairs = tuple[tuple[CausalFactor, tuple[str, ...]], ...]


def factor_groups(snap: Snapshot) -> tuple[tuple[UCA, Pairs], ...]:
    """The factors that have candidate risks, grouped by UCA in id order."""
    candidates = candidate_risks(snap)
    seeds = {s.id: s.derived_from_uca for s in snap.seeds}
    ucas = {u.id: u for u in snap.ucas}
    grouped: dict[str, list[tuple[CausalFactor, tuple[str, ...]]]] = {}
    for factor in snap.causal_factors:
        if factor.id in candidates:
            grouped.setdefault(seeds[factor.seed], []).append(
                (factor, candidates[factor.id])
            )
    return tuple((ucas[u], tuple(grouped[u])) for u in sorted(grouped))


def parts_of(
    groups: tuple[tuple[UCA, Pairs], ...],
) -> tuple[tuple[UCA, str, Pairs], ...]:
    """Each UCA's pairs in parts of at most `PAIR_LIMIT`, factor by factor in
    order. A factor whose risks span two parts appears in both with its share."""
    parts: list[tuple[UCA, str, Pairs]] = []
    for uca, pairs in groups:
        flat = tuple((f, r) for f, risks in pairs for r in risks)
        for n, start in enumerate(range(0, len(flat), PAIR_LIMIT), 1):
            shown: dict[str, tuple[CausalFactor, list[str]]] = {}
            for f, r in flat[start : start + PAIR_LIMIT]:
                shown.setdefault(f.id, (f, []))[1].append(r)
            share = tuple((f, tuple(risks)) for f, risks in shown.values())
            parts.append((uca, f"p{n}", share))
    return tuple(parts)


def frame_of(uca: UCA, pairs: Pairs, alias: Mapping[str, str]) -> RiskFrame:
    """The frame of a reply, which names each risk by its alias."""
    return RiskFrame(
        uca=uca.id,
        pairs=tuple((f.id, alias[r]) for f, risks in pairs for r in risks),
        adversarial=frozenset(f.id for f, _ in pairs if f.origin == "adversarial"),
    )


def _call(snap: Snapshot, uca: UCA, part: str, pairs: Pairs) -> Call:
    return Call(
        key=QuestionKey(action=FAMILY, subject=uca.id, scope=part),
        system=SYSTEM,
        user=user_prompt(snap, uca, pairs),
        output=Stage5RiskOutput,
        subjects=(uca.id,),
    )


def _mechanism(
    v: RiskVerdictOut, settled: Settled, factors: dict[str, CausalFactor]
) -> RiskMechanism:
    """An adversary acts when the risk needs one, or when its need is unknown and
    an adversarial factor tests it."""
    acts = settled.needs[v.risk_ref] or (
        v.risk_ref in settled.unknown
        and v.verdict == "tests"
        and factors[v.factor_ref].origin == "adversarial"
    )
    return "adversary_acts" if acts else "no_adversary"


def _records(
    snap: Snapshot,
    settled: Settled,
    answer: str,
    factors: dict[str, CausalFactor],
    real: Mapping[str, str],
) -> tuple[RiskAttribution, ...]:
    ids = new_ids(snap, "RiskAttribution", len(settled.verdicts))
    return tuple(
        RiskAttribution(
            id=rid,
            factor=v.factor_ref,
            risk=real[v.risk_ref],
            verdict=v.verdict,
            mechanism=_mechanism(v, settled, factors),
            rationale=v.rationale.strip(),
            evidence=(
                EvidenceRef(kind="risk", ref=real[v.risk_ref]),
                EvidenceRef(kind="element", ref=v.factor_ref),
            ),
            derived_from=(
                ProvenanceRef(kind="answer", ref=answer, rev=0),
                ProvenanceRef(
                    kind="record",
                    ref=v.factor_ref,
                    rev=factors[v.factor_ref].rev,
                ),
            ),
        )
        for rid, v in zip(ids, settled.verdicts, strict=True)
    )


def _finding(
    snap: Snapshot, rule: str, subjects: tuple[str, ...], text: str
) -> Finding:
    (fid,) = new_ids(snap, "Finding", 1)
    return Finding(
        id=fid,
        rule=rule,
        kind="coverage_gap" if rule != "attribution.verdict_repaired" else "review",
        severity="warning" if rule != "attribution.verdict_repaired" else "info",
        subjects=subjects,
        status="open",
        message=text,
    )


def _with_findings(
    snap: Snapshot, found: Sequence[tuple[str, tuple[str, ...], str]]
) -> Snapshot:
    for rule, subjects, text in found:
        snap = with_added(snap, _finding(snap, rule, subjects, text))
    return snap


def _apply(
    snap: Snapshot,
    result: CallResult,
    frame: RiskFrame,
    pairs: Pairs,
    answers: dict[str, str],
    real: Mapping[str, str],
) -> Snapshot:
    uca = frame.uca
    if not isinstance(result.output, Stage5RiskOutput):
        why = (result.reason or "no valid reply")[:REASON_LIMIT]
        text = f"{uca}: its causes are not matched to the input risks: {why}"
        return _with_findings(snap, [(UNATTRIBUTED_RULE, (uca,), text)])
    settled = settle(result.output, frame, real)
    factors = {f.id: f for f, _ in pairs}
    answer = answers[result.call.key.text()]
    snap = with_added(snap, *_records(snap, settled, answer, factors, real))
    return _with_findings(
        snap, [(rule, (uca,), f"{uca}: {text}") for rule, text in settled.notes]
    )


def untested_risks(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    """The (disposition id, risk id) of each input risk that stands and that no
    factor tests."""
    tested = {a.risk for a in snap.risk_attributions if a.verdict == "tests"}
    return tuple(
        (d.id, d.risk)
        for d in current_dispositions(snap)
        if d.status not in LEFT_OUT and d.risk not in tested
    )


def _untested(snap: Snapshot) -> Snapshot:
    return _with_findings(
        snap,
        [
            (
                UNTESTED_RULE,
                (disposition,),
                f"No causal factor tests the input risk {risk}.",
            )
            for disposition, risk in untested_risks(snap)
        ],
    )


async def attribute_risks(ctx: StageContext, snap: Snapshot) -> Snapshot:
    """`snap` with a verdict on each pair of a factor and an offered risk."""
    parts = parts_of(factor_groups(snap))
    calls = tuple(_call(snap, u, part, pairs) for u, part, pairs in parts)
    alias, real = alias_of(snap), risk_of(snap)
    frames = {
        c.key.text(): frame_of(u, p, alias)
        for c, (u, _, p) in zip(calls, parts, strict=True)
    }
    shares = {c.key.text(): p for c, (_, _, p) in zip(calls, parts, strict=True)}

    def check(call: Call, final: bool):
        frame = frames[call.key.text()]
        return lambda out: risk_problems(cast(Stage5RiskOutput, out), frame, final)

    results = await asyncio.gather(
        *(ask(ctx, c, check(c, False), check(c, True)) for c in calls)
    )
    snap = record_calls(snap, results)
    answers = {a.question.text(): a.id for a in snap.answers}
    ordered = sorted(zip(calls, results, strict=True), key=lambda cr: cr[0].key.text())
    for call, result in ordered:
        key = call.key.text()
        snap = _apply(snap, result, frames[key], shares[key], answers, real)
    return _untested(snap)
