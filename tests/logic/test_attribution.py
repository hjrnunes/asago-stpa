"""Tests for the risks the graph offers a causal factor and the summaries of the
verdicts."""

import pytest
from contract.builders import payments_complete

from asago_stpa.logic.attribution import candidate_risks, factor_risks, risk_summary
from asago_stpa.model.purpose import Loss, RiskDisposition
from asago_stpa.model.scenarios import RiskAttribution
from asago_stpa.model.snapshot import with_added
from asago_stpa.pipeline.stages.s5_risk import untested_risks


def _verdict(number: int, factor: str, risk: str, verdict: str, **over):
    fields = {
        "id": f"RAT-{number}",
        "factor": factor,
        "risk": risk,
        "verdict": verdict,
        "mechanism": "no_adversary",
        "rationale": "The factor leads to that loss.",
        "evidence": (),
    } | over
    return RiskAttribution(**fields)


def _snap():
    return payments_complete().snapshot


def test_a_factor_is_offered_the_risks_of_the_losses_its_vulnerabilities_reach():
    assert candidate_risks(_snap()) == {
        "FAC-1": ("R1",),
        "FAC-2": ("R1",),
        "FAC-3": ("R1",),
        "FAC-4": ("R1",),
    }


def test_a_risk_the_loss_adds_is_offered_in_the_order_of_the_cards():
    snap = _snap()
    loss = snap.losses[0].model_copy(update={"from_risks": ("R2", "R1")})
    held = snap.model_copy(update={"losses": (loss,)})
    assert candidate_risks(held)["FAC-1"] == ("R1", "R2")


def test_a_scenario_narrows_the_vulnerabilities_of_its_factors():
    snap = _snap()
    other = Loss(
        id="L-2", statement="Another loss.", from_values=(), from_risks=("R2",)
    )
    snap = with_added(snap, other)
    narrowed = tuple(
        v.model_copy(update={"losses": ("L-2",)}) if v.id == "V-5" else v
        for v in snap.vulnerabilities
    )
    scenarios = tuple(
        s.model_copy(update={"vulnerabilities": ("V-5",)}) if s.id == "LS-2" else s
        for s in snap.loss_scenarios
    )
    held = snap.model_copy(
        update={"vulnerabilities": narrowed, "loss_scenarios": scenarios}
    )
    offered = candidate_risks(held)
    assert offered["FAC-3"] == ("R2",)
    assert offered["FAC-1"] == ("R1",)


def test_a_factor_whose_vulnerabilities_reach_no_risk_is_left_out():
    snap = _snap()
    loss = snap.losses[0].model_copy(update={"from_risks": ()})
    held = snap.model_copy(update={"losses": (loss,)})
    assert candidate_risks(held) == {}


def test_no_verdict_gives_no_factor_row_and_every_risk_untested():
    snap = _snap()
    assert factor_risks(snap) == ()
    rows = risk_summary(snap)
    assert [(r.risk, r.untested) for r in rows] == [("R1", True), ("R2", True)]
    assert rows[0].motivated_by == ("FAC-1", "FAC-2", "FAC-3", "FAC-4")
    assert rows[1].motivated_by == ()


def test_the_summaries_sort_each_factor_and_risk_by_verdict():
    snap = with_added(
        _snap(),
        _verdict(1, "FAC-1", "R1", "tests"),
        _verdict(2, "FAC-2", "R1", "motivated_only"),
        _verdict(3, "FAC-3", "R1", "unresolved"),
    )
    by_factor = {f.factor: f for f in factor_risks(snap)}
    assert by_factor["FAC-1"].tests == ("R1",)
    assert by_factor["FAC-2"].motivated_only == ("R1",)
    assert by_factor["FAC-3"].unresolved == ("R1",)
    assert "FAC-4" not in by_factor
    first = risk_summary(snap)[0]
    assert first.tested_by == ("FAC-1",) and not first.untested
    assert first.motivated_by == ("FAC-1", "FAC-2", "FAC-3", "FAC-4")


def _with_risks(snap, *ids):
    cards = {r.risk_id: r for r in snap.input.risks}
    kept = snap.input.model_copy(update={"risks": tuple(cards[i] for i in ids)})
    return snap.model_copy(update={"input": kept})


def test_the_risks_follow_the_order_of_the_cards_not_the_alphabet():
    snap = _with_risks(_snap(), "R2", "R1")
    loss = snap.losses[0].model_copy(update={"from_risks": ("R1", "R2")})
    held = snap.model_copy(update={"losses": (loss,)})
    assert candidate_risks(held)["FAC-1"] == ("R2", "R1")


def test_a_disposition_offers_its_risk_through_the_losses_it_names():
    snap = _snap()
    loss = snap.losses[0].model_copy(update={"from_risks": ()})
    held = with_added(
        snap.model_copy(update={"losses": (loss,)}),
        RiskDisposition(
            id="RD-1", risk="R2", status="expressed", losses=("L-1",), reason=None
        ),
    )
    assert candidate_risks(held)["FAC-1"] == ("R2",)


def test_an_id_the_snapshot_does_not_hold_offers_nothing():
    snap = _snap()
    vulns = tuple(
        v.model_copy(update={"losses": ("L-404", *v.losses)})
        for v in snap.vulnerabilities
    )
    ucas = tuple(
        u.model_copy(update={"vulnerabilities": ("V-404", *u.vulnerabilities)})
        for u in snap.ucas
    )
    scenarios = snap.loss_scenarios[1:]
    held = snap.model_copy(
        update={"vulnerabilities": vulns, "ucas": ucas, "loss_scenarios": scenarios}
    )
    assert candidate_risks(held)["FAC-1"] == ("R1",)
    assert candidate_risks(held)["FAC-3"] == ("R1",)


def test_a_factor_in_no_scenario_takes_the_vulnerabilities_of_its_own_uca():
    snap = _snap()
    other = Loss(id="L-2", statement="Another.", from_values=(), from_risks=("R2",))
    snap = with_added(snap, other)
    vulns = tuple(
        v.model_copy(update={"losses": ("L-2",)}) if v.id == "V-5" else v
        for v in snap.vulnerabilities
    )
    uca = next(u for u in snap.ucas if u.id == "UCA-1")
    uca2 = uca.model_copy(update={"id": "UCA-2", "vulnerabilities": ("V-5",)})
    seed = next(s for s in snap.seeds if s.id == "SD-1")
    seed9 = seed.model_copy(update={"id": "SD-9", "derived_from_uca": "UCA-2"})
    factor = next(f for f in snap.causal_factors if f.id == "FAC-3")
    factor9 = factor.model_copy(update={"id": "FAC-9", "seed": "SD-9"})
    held = snap.model_copy(
        update={
            "vulnerabilities": vulns,
            "loss_scenarios": (),
            "ucas": (*snap.ucas, uca2),
            "seeds": (*snap.seeds, seed9),
            "causal_factors": (*snap.causal_factors, factor9),
        }
    )
    offered = candidate_risks(held)
    assert offered["FAC-9"] == ("R2",)
    assert offered["FAC-3"] == ("R1",)


@pytest.mark.parametrize("status", ["outside_boundary", "not_applicable"])
def test_a_risk_left_out_of_the_analysis_is_not_called_untested(status):
    snap = with_added(
        _snap(),
        RiskDisposition(id="RD-9", risk="R2", status=status, losses=(), reason=None),
    )
    by_risk = {r.risk: r.untested for r in risk_summary(snap)}
    assert by_risk["R2"] is False and by_risk["R1"] is True
    assert untested_risks(snap) == ()
