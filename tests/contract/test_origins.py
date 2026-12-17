"""The contract check on the origin of each cause."""

import json

from asago_stpa.contract import check_origins, validate_bundle
from contract.builders import payments_complete


def with_factor(bundle, factor_id: str, **changes):
    snap = bundle.snapshot
    factors = tuple(
        f.model_copy(update=changes) if f.id == factor_id else f
        for f in snap.causal_factors
    )
    return bundle.model_copy(
        update={"snapshot": snap.model_copy(update={"causal_factors": factors})}
    )


def test_the_published_bundle_has_no_origin_issue():
    assert check_origins(payments_complete()) == ()


def test_an_agent_flaw_at_a_backend_is_an_issue():
    bundle = with_factor(payments_complete(), "FAC-3", locus="E-3")
    [issue] = check_origins(bundle)
    assert issue.code == "origin.agent_flaw_locus"
    assert issue.path == "/snapshot/causal_factors/2"
    assert issue.detail == (
        "FAC-3 has the origin agent_flaw at E-3, which the agent does not own"
    )


def test_a_software_flaw_at_a_backend_is_no_issue():
    bundle = with_factor(
        payments_complete(), "FAC-3", locus="E-3", origin="software_flaw"
    )
    assert check_origins(bundle) == ()


def test_the_document_check_reports_the_issue():
    bundle = with_factor(payments_complete(), "FAC-3", locus="E-3")
    found = validate_bundle(json.loads(bundle.model_dump_json()))
    assert [i.code for i in found] == ["origin.agent_flaw_locus"]
