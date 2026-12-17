"""Stage 5 prompt: sentences that govern the UCA, places cut to the UCA, claim text."""

from s5_helpers import frozen_snapshot

from asago_stpa.model.base import Duration, EvidenceRef
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue, FreshnessValue
from asago_stpa.model.snapshot import get, with_added
from asago_stpa.model.structure import (
    InformationFlow,
    InformationItem,
    ResponsibilityConstraint,
)
from asago_stpa.pipeline.prompts.s5 import (
    SYSTEM,
    _claim_text,
    _spans_cited,
    user_prompt,
)
from asago_stpa.pipeline.prompts.s5_places import cited_spans
from asago_stpa.pipeline.validators.s5 import slice_of


def span(ref):
    return EvidenceRef(kind="span", ref=ref)


def with_rule(snap):
    rule = ResponsibilityConstraint(
        id="RC-1",
        responsibility="R-1",
        statement="Check before paying.",
        basis="source",
        evidence=(span("SP-4"),),
    )
    return with_added(snap, rule)


def freshness(**fields):
    typed = {
        "max_observation_age": None,
        "update_guarantee": "unknown",
        "update_interval": None,
        "invalidating_events": None,
        "validity_point": "decision",
        "allowable_age": None,
        **fields,
    }
    return Claim(
        id="CL-9",
        subject="BU-1",
        attribute="freshness",
        scope=ClaimScope(items=frozenset({"B-1"})),
        polarity="asserts",
        value=FreshnessValue(kind="freshness", **typed),
        basis="source",
        evidence=(span("SP-5"),),
        rationale=None,
    )


def test_the_cited_sentences_cover_the_action_duty_rule_path_flow_and_belief():
    snap = with_rule(frozen_snapshot(2))
    cited = set(_spans_cited(snap, get(snap, "UCA-1")))
    assert {"SP-1", "SP-2", "SP-4", "SP-5"} <= cited


def test_a_cap_keeps_the_heaviest_sources_first():
    snap = with_rule(frozen_snapshot(2))
    uca = get(snap, "UCA-1")
    from asago_stpa.pipeline.prompts.s5 import _claims_of
    from asago_stpa.pipeline.prompts.s5_places import source_records

    records = source_records(snap, uca, _claims_of(snap, uca))
    assert cited_spans(records, 1) == ("SP-2",)


def test_the_places_leave_out_a_flow_that_never_reaches_the_controller():
    snap = frozen_snapshot(2)
    item = InformationItem(id="II-9", label="weather report", describes=())
    flow = InformationFlow(
        id="IF-9",
        item="II-9",
        source="E-1",
        sink="E-3",
        role="descriptive",
        basis="source",
        evidence=(span("SP-3"),),
    )
    snap = with_added(snap, item, flow)
    text = user_prompt(snap, slice_of(snap, "UCA-1"))
    assert "IF-9" not in text and "weather report" not in text
    assert "IF-1: approval reply (II-1) from " in text
    assert "E-4: mail system (external_service, outside boundary)" in slice_text(snap)


def slice_text(snap):
    return user_prompt(snap, slice_of(snap, "UCA-1"))


def test_the_slice_still_accepts_every_place_of_the_snapshot():
    snap = frozen_snapshot(2)
    assert {"IF-1", "BU-1", "E-4", "CA-1"} <= slice_of(snap, "UCA-1").loci


def test_a_freshness_claim_reads_as_plain_words_without_its_id():
    snap = frozen_snapshot(2)
    claim = freshness(
        update_guarantee="periodic_copy",
        update_interval=Duration(amount=30, unit="day"),
    )
    assert _claim_text(snap, claim) == (
        "Freshness of BU-1 (updates B-1): periodic_copy, update_interval=30 day (SP-5)"
    )


def test_a_freshness_claim_with_nothing_typed_and_no_rationale_is_left_out():
    snap = frozen_snapshot(2)
    assert _claim_text(snap, freshness()) is None


def test_a_domain_claim_is_not_shown():
    snap = frozen_snapshot(2)
    domain = Claim(
        id="CL-8",
        subject="X-1",
        attribute="domain",
        scope=ClaimScope(items=frozenset()),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="source",
        evidence=(span("SP-1"),),
        rationale=None,
    )
    shown = user_prompt(with_added(snap, domain), slice_of(snap, "UCA-1"))
    assert "CL-8" not in shown and '"kind": "domain"' not in shown


def test_the_system_prompt_names_the_ids_a_spans_field_must_not_hold():
    assert "A spans field accepts SP-n ids only; never UCA-1, E-1, B-1, V-1." in SYSTEM
    assert "CL-3" not in SYSTEM


def test_the_system_prompt_asks_for_empty_lists_not_a_placeholder_attack():
    text = " ".join(SYSTEM.split())
    assert "Return empty lists [] for actors and adversary_assumptions" in text
    assert "never add a placeholder entry named 'none'" in text
    assert "Add none when" not in text
