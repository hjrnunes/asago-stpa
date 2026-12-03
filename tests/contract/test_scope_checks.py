"""Tests for the contract checks of the scope records, the causal categories, the
risk verdicts and the observables."""

import pytest

from asago_stpa.contract import (
    ContractIssue,
    check_attributions,
    check_categories,
    check_observables,
    check_scopes,
    validate_bundle,
)
from asago_stpa.logic.attribution import factor_risks, risk_summary
from asago_stpa.model.purpose import RiskDisposition
from asago_stpa.model.scenarios import RiskAttribution
from asago_stpa.model.snapshot import with_added
from asago_stpa.pipeline.stages.s5_risk import untested_risks
from contract.builders import empty_complete, payments_complete


def _bundle(**fields):
    base = payments_complete()
    snap = base.snapshot.model_copy(update=fields)
    return base.model_copy(update={"snapshot": snap})


def _verdict(factor="FAC-1", risk="R1", verdict="tests", mechanism="no_adversary"):
    return RiskAttribution(
        id="RAT-1",
        factor=factor,
        risk=risk,
        verdict=verdict,
        mechanism=mechanism,
        rationale="The factor leads to that loss.",
        evidence=(),
    )


def _refreshed(bundle):
    """The bundle with the derived summaries recomputed from its snapshot."""
    return bundle.model_copy(
        update={
            "causal_factor_risks": factor_risks(bundle.snapshot),
            "risk_summary": risk_summary(bundle.snapshot),
        }
    )


def _codes(issues):
    return [i.code for i in issues]


def test_the_published_bundles_pass_each_check():
    for bundle in (payments_complete(), empty_complete()):
        for check in (
            check_scopes,
            check_categories,
            check_attributions,
            check_observables,
        ):
            assert check(bundle) == ()


def test_an_entity_with_no_scope_is_reported():
    snap = payments_complete().snapshot
    held = _bundle(entity_scopes=snap.entity_scopes[1:])
    (issue,) = check_scopes(held)
    assert issue == ContractIssue(
        code="scopes.missing",
        path="/snapshot",
        detail="E-1 has no entity scope record",
    )


def test_an_action_with_no_scope_is_reported():
    (issue,) = check_scopes(_bundle(action_scopes=()))
    assert issue.detail == "CA-1 has no action scope record"


def test_a_scope_with_a_blank_reason_is_reported():
    scopes = tuple(
        s.model_copy(update={"reason": " "}) if s.id == "ES-1" else s
        for s in payments_complete().snapshot.entity_scopes
    )
    (issue,) = check_scopes(_bundle(entity_scopes=scopes))
    assert issue.detail == "ES-1 states no reason"


def test_a_snapshot_before_the_scope_step_is_not_checked():
    assert check_scopes(_bundle(entity_scopes=(), action_scopes=())) == ()


def test_a_seed_with_neither_factor_nor_disposition_is_reported():
    (issue,) = check_categories(_bundle(category_dispositions=()))
    assert issue == ContractIssue(
        code="categories.unaccounted",
        path="/snapshot/seeds",
        detail="SD-4 (controlled_process of UCA-1) has neither a causal factor "
        "nor a disposition",
    )


def test_a_uca_with_no_analysed_seed_is_not_reported():
    held = _bundle(category_dispositions=(), causal_factors=(), loss_scenarios=())
    assert check_categories(held) == ()


def test_a_verdict_on_a_pair_the_graph_did_not_offer_is_inconsistent():
    held = _refreshed(_bundle(risk_attributions=(_verdict(risk="R2"),)))
    (issue,) = check_attributions(held)
    assert issue == ContractIssue(
        code="verdicts.inconsistent",
        path="/snapshot",
        detail="RAT-1 judges FAC-1 against R2, not an offered pair",
    )


def test_a_repeated_pair_is_inconsistent():
    twice = (_verdict(), _verdict().model_copy(update={"id": "RAT-2"}))
    held = _refreshed(_bundle(risk_attributions=twice))
    assert _codes(check_attributions(held)) == ["verdicts.inconsistent"]


def test_a_test_of_an_adversary_through_a_plain_factor_is_inconsistent():
    held = _refreshed(
        _bundle(
            risk_attributions=(_verdict(factor="FAC-2", mechanism="adversary_acts"),)
        )
    )
    (issue,) = check_attributions(held)
    assert issue.detail == "RAT-1 says FAC-2 tests an adversary's risk"


def test_an_adversarial_factor_may_test_an_adversary_risk():
    held = _refreshed(
        _bundle(risk_attributions=(_verdict(mechanism="adversary_acts"),))
    )
    assert check_attributions(held) == ()


def test_a_stale_summary_is_reported():
    held = _bundle(risk_attributions=(_verdict(),))
    (issue,) = check_attributions(held)
    assert issue == ContractIssue(
        code="verdicts.summary_mismatch",
        path="/risk_summary",
        detail="the per-factor or per-risk summary differs from the one the "
        "snapshot gives",
    )


def test_a_stale_factor_summary_alone_is_reported():
    held = _refreshed(_bundle(risk_attributions=(_verdict(),)))
    held = held.model_copy(update={"causal_factor_risks": ()})
    assert _codes(check_attributions(held)) == ["verdicts.summary_mismatch"]


def test_an_observable_that_cannot_carry_the_evidence_kind_is_reported():
    observed = tuple(
        o.model_copy(update={"observable": "post_run_state"}) if o.id == "OBS-1" else o
        for o in payments_complete().snapshot.observability
    )
    (issue,) = check_observables(_bundle(observability=observed))
    assert issue.code == "observables.mismatch"
    assert issue.path == "/snapshot/observability/0"
    assert "OBS-1 reads 'post_run_state' for evidence kind attempt" in issue.detail


def test_the_whole_document_check_reports_a_missing_scope():
    held = _bundle(entity_scopes=payments_complete().snapshot.entity_scopes[1:])
    doc = held.model_dump(mode="json")
    assert "scopes.missing" in _codes(validate_bundle(doc))


def _disposition(status="expressed", risk="R1", number=1):
    return RiskDisposition(
        id=f"RD-{number}",
        risk=risk,
        status=status,
        losses=("L-1",),
        reason=None,
    )


def test_a_standing_risk_no_factor_tests_is_listed_with_its_disposition():
    snap = with_added(
        payments_complete().snapshot,
        _disposition(),
        _disposition(risk="R2", number=2),
        _verdict(),
    )
    assert untested_risks(snap) == (("RD-2", "R2"),)


@pytest.mark.parametrize("status", ["outside_boundary", "not_applicable"])
def test_a_risk_outside_the_boundary_needs_no_test(status):
    snap = with_added(payments_complete().snapshot, _disposition(status))
    assert untested_risks(snap) == ()


def test_a_motivated_only_verdict_does_not_test_the_risk():
    snap = with_added(
        payments_complete().snapshot,
        _disposition(),
        _verdict(verdict="motivated_only"),
    )
    assert untested_risks(snap) == (("RD-1", "R1"),)


def test_a_verdict_on_a_factor_the_graph_offers_nothing_is_inconsistent():
    snap = payments_complete().snapshot
    loss = snap.losses[0].model_copy(update={"from_risks": ()})
    held = _refreshed(
        _bundle(losses=(loss,), risk_attributions=(_verdict(),)),
    )
    (issue,) = check_attributions(held)
    assert issue.detail == "RAT-1 judges FAC-1 against R1, not an offered pair"
