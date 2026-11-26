"""Tests for the context-knowledge chain checks."""

import pytest
from contract.builders import payments_complete, payments_partial
from logic_helpers import (
    auth,
    claim,
    dcond,
    dur,
    effect,
    fv,
    impl,
    resolution,
    revised,
    rule,
    uca,
)

from asago_stpa.logic.claim_state import apply_resolution, claim_state
from asago_stpa.logic.context_knowledge import (
    CHAIN_RULES,
    MESSAGES,
    ChainFacts,
    UpdateFacts,
    chain_facts,
    chain_findings,
    decision_rule_undocumented,
    freshness_undocumented,
    information_stale,
    knowledge_absent,
    knowledge_inadequate,
    knowledge_undocumented,
    source_absent,
    source_not_authoritative,
    source_undocumented,
    stale_window,
    stated_not_propagated,
)
from asago_stpa.method.common import collection
from asago_stpa.model.base import EvidenceRef, QuestionDeps, cube
from asago_stpa.model.claims import (
    ClaimConflict,
    ClaimScope,
    EventRef,
    NotAssessableValue,
    UnknownValue,
)
from asago_stpa.model.findings import RULES
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import Belief, BeliefUpdate, ControlFlow
from asago_stpa.model.ucas import ContextKnowledgeAssessment

KNOWLEDGE_UNDOCUMENTED = "context.knowledge_undocumented"
KNOWLEDGE_ABSENT = "context.knowledge_absent"
SOURCE_UNDOCUMENTED = "context.source_undocumented"
SOURCE_ABSENT = "context.source_absent"
NOT_AUTHORITATIVE = "context.source_not_authoritative"
RULE_UNDOCUMENTED = "context.decision_rule_undocumented"
INFORMATION_STALE = "context.information_stale"
STALE_WINDOW = "context.stale_window"
FRESHNESS_UNDOCUMENTED = "context.freshness_undocumented"
KNOWLEDGE_INADEQUATE = "context.knowledge_inadequate"

RULE_NAMES = (
    KNOWLEDGE_UNDOCUMENTED,
    KNOWLEDGE_ABSENT,
    SOURCE_UNDOCUMENTED,
    SOURCE_ABSENT,
    NOT_AUTHORITATIVE,
    RULE_UNDOCUMENTED,
    INFORMATION_STALE,
    STALE_WINDOW,
    FRESHNESS_UNDOCUMENTED,
    KNOWLEDGE_INADEQUATE,
)

EV = (EventRef(kind="action", ref="CA-9"),)
# Both ages are known, nothing can invalidate the reading, and it holds at the
# decision: every freshness test passes.
FRESH_OK = fv(
    max_observation_age=dur(1, "hour"),
    allowable_age=dur(1, "day"),
    invalidating_events=(),
    validity_point="decision",
)
STALE_EVENT = fv(
    update_guarantee="on_change",
    invalidating_events=EV,
    event_window="possible",
    revalidation="none",
)
NOT_PROPAGATED = fv(
    update_guarantee="none",
    invalidating_events=EV,
    event_window="possible",
    revalidation="none",
)
QUEUED = effect("paid", dispatch_delay=dur(1, "hour"), delay=dur(1, "day"))
# Two hours of age and 25 hours of delay exceed the one day that is allowed.
AGED = fv(
    max_observation_age=dur(2, "hour"),
    allowable_age=dur(1, "day"),
    invalidating_events=(),
    validity_point="effect",
)
UNSTATED = UnknownValue(kind="unknown", note="the sources are silent")


def spans() -> tuple[EvidenceRef, ...]:
    return (EvidenceRef(kind="span", ref="SP-2"),)


def authority_on(
    level: str = "authoritative",
    *,
    subject: str = "BU-1",
    claim_id: str = "CL-1",
    items: tuple[str, ...] = ("X-1",),
    **fields,
):
    return claim(
        subject,
        "authority",
        items=items,
        value=auth(level),
        claim_id=claim_id,
        **fields,
    )


def freshness_on(value, claim_id: str = "CL-2", subject: str = "BU-1", **fields):
    return claim(
        subject, "freshness", items={subject}, value=value, claim_id=claim_id, **fields
    )


def decision_on(subject: str = "CF-1", claim_id: str = "CL-3", value=None):
    return claim(
        subject,
        "decision_rule",
        items={subject},
        value=rule("issue") if value is None else value,
        claim_id=claim_id,
    )


def effect_on(value, claim_id: str = "CL-4", subject: str = "CF-1"):
    return claim(subject, "effect", items={subject}, value=value, claim_id=claim_id)


def implementation_on(subject: str, value: str, claim_id: str = "CL-5", **fields):
    return claim(
        subject,
        "implementation",
        items={subject},
        value=impl(value),
        claim_id=claim_id,
        **fields,
    )


def wired(base: Snapshot, *records) -> Snapshot:
    """`BU-1` carries `IF-1` into `B-1`, the belief about `X-1` and `X-2`."""
    return with_added(
        base, BeliefUpdate(id="BU-1", flow="IF-1", belief="B-1"), *records
    )


def chain(base: Snapshot, *records) -> Snapshot:
    """A wired chain whose decision rule is documented."""
    return wired(base, decision_on(), *records)


def documented(base: Snapshot) -> Snapshot:
    """A chain in which every question has an answer that raises no finding."""
    return chain(base, authority_on(), freshness_on(FRESH_OK))


def second_update(base: Snapshot, *records) -> Snapshot:
    """`BU-2` carries `IF-2` into `B-1` as well."""
    return with_added(
        base, BeliefUpdate(id="BU-2", flow="IF-2", belief="B-1"), *records
    )


def control_flow(flow_id: str, action: str) -> ControlFlow:
    return ControlFlow(
        id=flow_id,
        action=action,
        recipient="E-3",
        via=("E-3",),
        role="required",
        basis="source",
        evidence=spans(),
    )


def second_flow(base: Snapshot, *records) -> Snapshot:
    """`CF-2` is another control flow of `CA-1`."""
    return with_added(base, control_flow("CF-2", "CA-1"), *records)


def belief(belief_id: str, holder: str, *represents: str) -> Belief:
    return Belief(
        id=belief_id,
        holder=holder,
        represents=represents,
        category="current_states_and_modes",
        basis="source",
        evidence=spans(),
    )


def assessment(
    verdict: str, *, uca_id: str = "UCA-1", variable: str = "X-1", cka: str = "CKA-1"
):
    return ContextKnowledgeAssessment(
        id=cka,
        uca=uca_id,
        variable=variable,
        beliefs=("B-1",),
        flows=(),
        verdict=verdict,
        reason="the owner reviewed it",
    )


def rules_of(snap: Snapshot, uca_id: str = "UCA-1", variable: str = "X-1"):
    return tuple(f.rule for f in chain_findings(snap, uca_id, variable, next_id=1))


def finding_of(snap: Snapshot, rule_name: str):
    """The one finding of `rule_name`; fails when the chain gives none or two."""
    (found,) = (
        f
        for f in chain_findings(snap, "UCA-1", "X-1", next_id=1)
        if f.rule == rule_name
    )
    return found


ABSENT_KNOWLEDGE = (
    "UCA-1 depends on X-1, and a source states that the controller does not "
    "have this knowledge."
)
ABSENT_SOURCE = (
    "UCA-1 depends on X-1, and a source states that no information flow "
    "updates the belief that represents it."
)


# The two checks the chain's callers rely on.


def test_undocumented_knowledge_is_a_coverage_gap(snap_no_belief_for_x4):
    finding = chain_findings(snap_no_belief_for_x4, "UCA-2", "X-4", next_id=1)[0]
    assert (finding.rule, finding.kind) == (
        "context.knowledge_undocumented",
        "coverage_gap",
    )


def test_conflicted_link_yields_no_findings(snap_conflicted_freshness):
    assert claim_state(snap_conflicted_freshness, "BU-1", "freshness").status == (
        "conflicting"
    )
    assert chain_findings(snap_conflicted_freshness, "UCA-1", "X-1", next_id=1) == ()


# The rule table.


def test_the_rules_come_in_the_order_of_the_chain():
    assert tuple(name for name, _ in CHAIN_RULES) == RULE_NAMES


def test_each_rule_is_a_predicate_named_for_its_suffix():
    for name, predicate in CHAIN_RULES:
        assert predicate.__name__ == name.removeprefix("context.")


def test_every_rule_is_in_the_finding_registry():
    assert set(RULE_NAMES) <= {spec.name for spec in RULES}


def facts(**fields) -> ChainFacts:
    """Facts of a chain with one belief, one live update and nothing to report."""
    base = {
        "uca": "UCA-1",
        "variable": "X-1",
        "beliefs": ("B-1",),
        "absent_beliefs": (),
        "inadequate_beliefs": (),
        "updates": (update_facts(),),
        "absent_flows": (),
        "inadequate_flows": (),
        "rule_documented": True,
        "inadequate": False,
        "conflicted": False,
        "dependencies": QuestionDeps(),
    }
    return ChainFacts(**(base | fields))


def update_facts(authority="covers", freshness="ok") -> UpdateFacts:
    return UpdateFacts(
        update="BU-1", flow="IF-1", authority=authority, freshness=freshness
    )


def updates_of(*pairs: tuple[str, str]) -> dict:
    return {"updates": tuple(update_facts(a, f) for a, f in pairs)}


NO_BELIEFS = {"beliefs": (), "updates": ()}
ABSENT_BELIEF = {"beliefs": (), "absent_beliefs": ("B-1",), "updates": ()}
INADEQUATE_BELIEF = {"beliefs": (), "inadequate_beliefs": ("B-1",), "updates": ()}
NO_UPDATES = {"updates": ()}
ABSENT_FLOW = {"updates": (), "absent_flows": ("IF-1",)}
INADEQUATE_FLOW = {"updates": (), "inadequate_flows": ("IF-1",)}


@pytest.mark.parametrize(
    ("predicate", "fields", "expected"),
    [
        (knowledge_undocumented, {}, False),
        (knowledge_undocumented, NO_BELIEFS, True),
        (knowledge_undocumented, ABSENT_BELIEF, False),
        (knowledge_undocumented, INADEQUATE_BELIEF, False),
        (knowledge_absent, {}, False),
        (knowledge_absent, NO_BELIEFS, False),
        (knowledge_absent, ABSENT_BELIEF, True),
        (knowledge_absent, INADEQUATE_BELIEF, True),
        (knowledge_absent, {"absent_beliefs": ("B-2",)}, False),
        (knowledge_absent, {"inadequate_beliefs": ("B-2",)}, False),
        (knowledge_absent, {**ABSENT_BELIEF, "inadequate_beliefs": ("B-2",)}, True),
        (source_undocumented, {}, False),
        (source_undocumented, NO_UPDATES, True),
        (source_undocumented, ABSENT_FLOW, False),
        (source_undocumented, INADEQUATE_FLOW, False),
        (source_undocumented, NO_BELIEFS, False),
        (source_undocumented, ABSENT_BELIEF, False),
        (source_undocumented, INADEQUATE_BELIEF, False),
        (source_absent, {}, False),
        (source_absent, NO_UPDATES, False),
        (source_absent, ABSENT_FLOW, True),
        (source_absent, INADEQUATE_FLOW, True),
        (source_absent, {"absent_flows": ("IF-2",)}, False),
        (source_absent, {"inadequate_flows": ("IF-2",)}, False),
        (source_absent, {**ABSENT_FLOW, "inadequate_flows": ("IF-2",)}, True),
        (source_absent, INADEQUATE_BELIEF, False),
        (source_not_authoritative, {}, False),
        (source_not_authoritative, NO_UPDATES, False),
        (source_not_authoritative, updates_of(("excludes", "ok")), True),
        (
            source_not_authoritative,
            updates_of(("excludes", "ok"), ("excludes", "ok")),
            True,
        ),
        (source_not_authoritative, updates_of(("undecided", "ok")), False),
        (
            source_not_authoritative,
            updates_of(("excludes", "ok"), ("covers", "ok")),
            False,
        ),
        (
            source_not_authoritative,
            updates_of(("excludes", "ok"), ("undecided", "ok")),
            False,
        ),
        (decision_rule_undocumented, {}, False),
        (decision_rule_undocumented, {"rule_documented": False}, True),
        (information_stale, {}, False),
        (information_stale, updates_of(("covers", "information_stale")), True),
        (information_stale, updates_of(("covers", "stale_window")), False),
        (information_stale, NO_UPDATES, False),
        (stale_window, {}, False),
        (stale_window, updates_of(("covers", "stale_window")), True),
        (stale_window, updates_of(("covers", "information_stale")), False),
        (stale_window, NO_UPDATES, False),
        (freshness_undocumented, {}, False),
        (
            freshness_undocumented,
            updates_of(("covers", "freshness_undocumented")),
            True,
        ),
        (freshness_undocumented, updates_of(("covers", "stale_window")), False),
        (freshness_undocumented, NO_UPDATES, False),
        (
            freshness_undocumented,
            updates_of(("covers", "ok"), ("covers", "freshness_undocumented")),
            True,
        ),
        (knowledge_inadequate, {}, False),
        (knowledge_inadequate, {"inadequate": True}, True),
    ],
)
def test_each_rule_reads_only_its_own_facts(predicate, fields, expected):
    assert predicate(facts(**fields)) is expected


@pytest.mark.parametrize(
    ("guarantee", "events", "window", "revalidation", "expected"),
    [
        ("none", EV, "possible", "none", True),
        ("none", EV, "possible", "unknown", False),
        ("none", EV, "unknown", "none", False),
        ("none", EV, "unknown", "unknown", False),
        ("none", EV, "excluded", "none", False),
        ("none", EV, "possible", "recheck", False),
        ("none", EV, "possible", "withdraw", False),
        ("none", None, "possible", "none", False),
        ("none", (), "possible", "none", False),
        ("on_change", EV, "possible", "none", False),
        ("polled", EV, "possible", "none", False),
        ("periodic_copy", EV, "possible", "none", False),
        ("unknown", EV, "possible", "none", False),
    ],
)
def test_a_non_propagation_is_stated_only_for_an_event_nobody_catches(
    guarantee, events, window, revalidation, expected
):
    f = fv(
        update_guarantee=guarantee,
        invalidating_events=events,
        event_window=window,
        revalidation=revalidation,
    )
    assert stated_not_propagated(f) is expected


# What a chain reads.


def test_the_facts_of_a_documented_chain(complete_snapshot):
    result = chain_facts(documented(complete_snapshot), "UCA-1", "X-1")
    assert (result.uca, result.variable) == ("UCA-1", "X-1")
    assert (result.beliefs, result.absent_beliefs) == (("B-1",), ())
    assert result.updates == (
        UpdateFacts(update="BU-1", flow="IF-1", authority="covers", freshness="ok"),
    )
    assert (result.absent_flows, result.rule_documented) == ((), True)
    assert (result.inadequate, result.conflicted) == (False, False)


def test_a_chain_without_a_belief_reads_only_the_action_and_its_flows(
    snap_no_belief_for_x4,
):
    result = chain_facts(snap_no_belief_for_x4, "UCA-2", "X-4")
    assert result.beliefs == ()
    assert result.updates == ()
    assert result.dependencies.claims == frozenset(
        {"CF-1|decision_rule", "CF-1|effect"}
    )
    assert result.dependencies.records == (("CA-1", 0), ("CF-1", 0), ("UCA-2", 0))


def test_a_belief_of_another_holder_is_not_part_of_the_chain(snap_no_belief_for_x4):
    snap = with_added(snap_no_belief_for_x4, belief("B-3", "R-1", "X-4"))
    assert rules_of(snap, "UCA-2", "X-4")[0] == KNOWLEDGE_UNDOCUMENTED


def test_a_belief_that_leaves_the_variable_out_is_not_part_of_the_chain(
    complete_snapshot,
):
    assert rules_of(complete_snapshot, "UCA-1", "X-3")[0] == KNOWLEDGE_UNDOCUMENTED


def test_an_action_without_an_issuer_has_no_beliefs(complete_snapshot):
    snap = revised(complete_snapshot, "CA-1", issuer=None)
    assert rules_of(snap)[0] == KNOWLEDGE_UNDOCUMENTED


def test_an_unknown_uca_is_an_error(complete_snapshot):
    with pytest.raises(KeyError, match="UCA-9"):
        chain_findings(complete_snapshot, "UCA-9", "X-1", next_id=1)


def test_a_record_that_is_not_a_uca_is_an_error(complete_snapshot):
    with pytest.raises(KeyError, match="B-1"):
        chain_findings(complete_snapshot, "B-1", "X-1", next_id=1)


def test_an_action_the_snapshot_lacks_is_an_error(complete_snapshot):
    snap = with_added(complete_snapshot, uca("provided", id="UCA-2", action="CA-9"))
    with pytest.raises(KeyError, match="CA-9"):
        chain_findings(snap, "UCA-2", "X-1", next_id=1)


# Knowledge.


def test_a_documented_chain_yields_no_findings(complete_snapshot):
    assert chain_findings(documented(complete_snapshot), "UCA-1", "X-1", 1) == ()


def test_a_belief_with_no_update_is_a_source_gap(complete_snapshot):
    assert rules_of(complete_snapshot) == (SOURCE_UNDOCUMENTED, RULE_UNDOCUMENTED)


def test_a_belief_stated_absent_is_a_deficiency(complete_snapshot):
    snap = with_added(complete_snapshot, implementation_on("B-1", "stated_absent"))
    found = chain_findings(snap, "UCA-1", "X-1", next_id=1)
    assert [(f.rule, f.kind) for f in found] == [
        (KNOWLEDGE_ABSENT, "system_deficiency"),
        (RULE_UNDOCUMENTED, "coverage_gap"),
    ]


def test_a_belief_stated_absent_has_no_source_to_check(complete_snapshot):
    snap = chain(
        complete_snapshot,
        implementation_on("B-1", "stated_absent"),
        authority_on("non_authoritative"),
    )
    assert rules_of(snap) == (KNOWLEDGE_ABSENT,)


@pytest.mark.parametrize("value", ["evidenced", "unknown"])
def test_a_belief_not_stated_absent_is_present(complete_snapshot, value):
    snap = with_added(complete_snapshot, implementation_on("B-1", value))
    assert rules_of(snap) == (SOURCE_UNDOCUMENTED, RULE_UNDOCUMENTED)


def test_a_denied_absence_does_not_state_an_absence(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        implementation_on("B-1", "stated_absent", polarity="denies"),
    )
    assert rules_of(snap) == (SOURCE_UNDOCUMENTED, RULE_UNDOCUMENTED)


def test_an_absent_belief_beside_a_present_one_leaves_the_knowledge_present(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot,
        belief("B-2", "R-2", "X-1"),
        implementation_on("B-1", "stated_absent"),
    )
    assert rules_of(snap) == (SOURCE_UNDOCUMENTED, RULE_UNDOCUMENTED)
    result = chain_facts(snap, "UCA-1", "X-1")
    assert (result.beliefs, result.absent_beliefs) == (("B-2",), ("B-1",))


def test_a_belief_shown_inadequate_is_an_absent_knowledge_deficiency(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot, implementation_on("B-1", "demonstrated_inadequate")
    )
    found = chain_findings(snap, "UCA-1", "X-1", next_id=1)
    assert [(f.rule, f.kind) for f in found] == [
        (KNOWLEDGE_ABSENT, "system_deficiency"),
        (RULE_UNDOCUMENTED, "coverage_gap"),
    ]


def test_a_belief_shown_inadequate_has_no_source_to_check(complete_snapshot):
    snap = chain(
        complete_snapshot,
        implementation_on("B-1", "demonstrated_inadequate"),
        authority_on("non_authoritative"),
    )
    assert rules_of(snap) == (KNOWLEDGE_ABSENT,)


def test_an_inadequate_belief_beside_a_present_one_leaves_the_knowledge_present(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot,
        belief("B-2", "R-2", "X-1"),
        implementation_on("B-1", "demonstrated_inadequate"),
    )
    assert rules_of(snap) == (SOURCE_UNDOCUMENTED, RULE_UNDOCUMENTED)
    result = chain_facts(snap, "UCA-1", "X-1")
    assert (result.beliefs, result.inadequate_beliefs) == (("B-2",), ("B-1",))
    assert result.absent_beliefs == ()


def test_a_belief_denied_inadequate_does_not_state_an_inadequacy(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        implementation_on("B-1", "demonstrated_inadequate", polarity="denies"),
    )
    assert rules_of(snap) == (SOURCE_UNDOCUMENTED, RULE_UNDOCUMENTED)


def test_a_belief_both_absent_and_inadequate_is_reported_as_absent(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        implementation_on("B-1", "stated_absent"),
        implementation_on("B-1", "demonstrated_inadequate", claim_id="CL-6"),
    )
    result = chain_facts(snap, "UCA-1", "X-1")
    assert (result.absent_beliefs, result.inadequate_beliefs) == (("B-1",), ())
    assert finding_of(snap, KNOWLEDGE_ABSENT).message == ABSENT_KNOWLEDGE


def test_one_belief_absent_and_one_inadequate_give_one_absent_finding(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot,
        belief("B-2", "R-2", "X-1"),
        implementation_on("B-1", "stated_absent"),
        implementation_on("B-2", "demonstrated_inadequate", claim_id="CL-6"),
    )
    result = chain_facts(snap, "UCA-1", "X-1")
    assert (result.absent_beliefs, result.inadequate_beliefs) == (("B-1",), ("B-2",))
    assert finding_of(snap, KNOWLEDGE_ABSENT).message == ABSENT_KNOWLEDGE
    assert KNOWLEDGE_UNDOCUMENTED not in rules_of(snap)


# Sources.


def test_a_flow_stated_absent_is_a_deficiency(complete_snapshot):
    snap = chain(complete_snapshot, implementation_on("IF-1", "stated_absent"))
    found = chain_findings(snap, "UCA-1", "X-1", next_id=1)
    assert [(f.rule, f.kind) for f in found] == [(SOURCE_ABSENT, "system_deficiency")]


def test_a_flow_stated_absent_needs_no_authority_or_freshness(complete_snapshot):
    snap = chain(
        complete_snapshot,
        implementation_on("IF-1", "stated_absent"),
        authority_on("non_authoritative"),
        freshness_on(NOT_PROPAGATED),
    )
    assert rules_of(snap) == (SOURCE_ABSENT,)


def test_a_live_flow_beside_an_absent_one_is_a_source(complete_snapshot):
    snap = second_update(
        chain(
            complete_snapshot,
            implementation_on("IF-1", "stated_absent"),
            authority_on(subject="BU-2"),
            freshness_on(FRESH_OK, subject="BU-2"),
        )
    )
    assert rules_of(snap) == ()
    assert chain_facts(snap, "UCA-1", "X-1").absent_flows == ("IF-1",)


def test_every_flow_stated_absent_is_an_absent_source(complete_snapshot):
    snap = second_update(
        chain(
            complete_snapshot,
            implementation_on("IF-1", "stated_absent"),
            implementation_on("IF-2", "stated_absent", claim_id="CL-6"),
        )
    )
    assert rules_of(snap) == (SOURCE_ABSENT,)


def test_a_flow_shown_inadequate_is_an_absent_source_deficiency(complete_snapshot):
    snap = chain(
        complete_snapshot, implementation_on("IF-1", "demonstrated_inadequate")
    )
    found = chain_findings(snap, "UCA-1", "X-1", next_id=1)
    assert [(f.rule, f.kind) for f in found] == [(SOURCE_ABSENT, "system_deficiency")]


def test_a_flow_shown_inadequate_needs_no_authority_or_freshness(complete_snapshot):
    snap = chain(
        complete_snapshot,
        implementation_on("IF-1", "demonstrated_inadequate"),
        authority_on("non_authoritative"),
        freshness_on(NOT_PROPAGATED),
    )
    assert rules_of(snap) == (SOURCE_ABSENT,)


def test_a_live_flow_beside_an_inadequate_one_is_a_source(complete_snapshot):
    snap = second_update(
        chain(
            complete_snapshot,
            implementation_on("IF-1", "demonstrated_inadequate"),
            authority_on(subject="BU-2"),
            freshness_on(FRESH_OK, subject="BU-2"),
        )
    )
    assert rules_of(snap) == ()
    result = chain_facts(snap, "UCA-1", "X-1")
    assert (result.inadequate_flows, result.absent_flows) == (("IF-1",), ())


def test_every_flow_shown_inadequate_is_one_absent_source_finding(complete_snapshot):
    snap = second_update(
        chain(
            complete_snapshot,
            implementation_on("IF-1", "demonstrated_inadequate"),
            implementation_on("IF-2", "demonstrated_inadequate", claim_id="CL-6"),
        )
    )
    assert rules_of(snap) == (SOURCE_ABSENT,)
    assert "inadequate" in finding_of(snap, SOURCE_ABSENT).message


def test_one_flow_absent_and_one_inadequate_give_one_absent_finding(
    complete_snapshot,
):
    snap = second_update(
        chain(
            complete_snapshot,
            implementation_on("IF-1", "stated_absent"),
            implementation_on("IF-2", "demonstrated_inadequate", claim_id="CL-6"),
        )
    )
    assert rules_of(snap) == (SOURCE_ABSENT,)
    assert finding_of(snap, SOURCE_ABSENT).message == ABSENT_SOURCE


def test_a_flow_denied_inadequate_does_not_state_an_inadequacy(complete_snapshot):
    snap = chain(
        complete_snapshot,
        implementation_on("IF-1", "demonstrated_inadequate", polarity="denies"),
        authority_on(),
        freshness_on(FRESH_OK),
    )
    assert rules_of(snap) == ()


def test_a_flow_both_absent_and_inadequate_is_reported_as_absent(complete_snapshot):
    snap = chain(
        complete_snapshot,
        implementation_on("IF-1", "stated_absent"),
        implementation_on("IF-1", "demonstrated_inadequate", claim_id="CL-6"),
    )
    result = chain_facts(snap, "UCA-1", "X-1")
    assert (result.absent_flows, result.inadequate_flows) == (("IF-1",), ())
    assert finding_of(snap, SOURCE_ABSENT).message == ABSENT_SOURCE


@pytest.mark.parametrize("value", ["evidenced", "unknown"])
def test_a_flow_not_stated_absent_is_present(complete_snapshot, value):
    snap = chain(
        complete_snapshot,
        implementation_on("IF-1", value),
        authority_on(),
        freshness_on(FRESH_OK),
    )
    assert rules_of(snap) == ()


# Authority.


def only(var: str, *values: str):
    return cube({var: list(values)})


@pytest.mark.parametrize(
    ("level", "fields", "flagged"),
    [
        ("authoritative", {}, False),
        ("authoritative", {"items": ("X-1", "X-2")}, False),
        ("authoritative", {"exhaustive": True}, False),
        ("authoritative", {"conditions": ()}, False),
        ("authoritative", {"conditions": only("X-1", "no")}, False),
        ("authoritative", {"conditions": only("X-1", "yes")}, True),
        ("authoritative", {"conditions": dcond({"B-1": ["yes"]})}, False),
        ("authoritative", {"items": ("X-2",)}, False),
        ("authoritative", {"items": ("X-2",), "exhaustive": True}, True),
        ("authoritative", {"polarity": "denies"}, False),
        ("conditional", {}, False),
        ("conditional", {"conditions": only("X-1", "no")}, False),
        ("conditional", {"conditions": only("X-1", "no", "yes")}, False),
        ("conditional", {"conditions": only("X-9", "yes")}, False),
        ("conditional", {"conditions": only("X-1", "yes")}, True),
        ("conditional", {"conditions": dcond({"B-1": ["yes"]})}, False),
        (
            "conditional",
            {"conditions": cube({"X-1": ["no"], "X-9": ["yes"]})},
            False,
        ),
        (
            "conditional",
            {"conditions": cube({"X-1": ["yes"], "X-9": ["yes"]})},
            True,
        ),
        ("non_authoritative", {}, True),
        ("non_authoritative", {"items": ("X-1", "X-2")}, True),
        ("non_authoritative", {"conditions": only("X-1", "no")}, True),
        ("non_authoritative", {"conditions": only("X-1", "yes")}, False),
        ("non_authoritative", {"conditions": only("X-9", "yes")}, False),
        ("non_authoritative", {"conditions": dcond({"B-1": ["yes"]})}, False),
        ("non_authoritative", {"items": ("X-2",)}, False),
        ("non_authoritative", {"polarity": "denies"}, False),
    ],
)
def test_the_authority_of_an_update(complete_snapshot, level, fields, flagged):
    snap = chain(
        complete_snapshot, authority_on(level, **fields), freshness_on(FRESH_OK)
    )
    assert rules_of(snap) == ((NOT_AUTHORITATIVE,) if flagged else ())


def test_an_authority_claim_on_the_flow_counts_like_one_on_the_update(
    complete_snapshot,
):
    snap = chain(
        complete_snapshot,
        authority_on("non_authoritative", subject="IF-1"),
        freshness_on(FRESH_OK),
    )
    assert rules_of(snap) == (NOT_AUTHORITATIVE,)


def test_an_authoritative_flow_covers_a_non_authoritative_update(complete_snapshot):
    snap = chain(
        complete_snapshot,
        authority_on("non_authoritative"),
        authority_on(subject="IF-1", claim_id="CL-6"),
        freshness_on(FRESH_OK),
    )
    assert rules_of(snap) == ()


def test_an_authority_claim_of_unknown_status_says_nothing(complete_snapshot):
    unknown = claim("BU-1", "authority", items={"X-1"}, value=UNSTATED, claim_id="CL-1")
    snap = chain(complete_snapshot, unknown, freshness_on(FRESH_OK))
    assert rules_of(snap) == ()


def test_an_update_without_an_authority_claim_is_not_a_deficiency(complete_snapshot):
    snap = chain(complete_snapshot, freshness_on(FRESH_OK))
    assert rules_of(snap) == ()


def test_one_authoritative_update_covers_a_non_authoritative_one(complete_snapshot):
    snap = second_update(
        chain(
            complete_snapshot,
            authority_on(),
            freshness_on(FRESH_OK),
            authority_on("non_authoritative", subject="BU-2", claim_id="CL-6"),
            freshness_on(FRESH_OK, claim_id="CL-7", subject="BU-2"),
        )
    )
    assert rules_of(snap) == ()


def test_updates_that_none_is_authoritative_are_a_deficiency(complete_snapshot):
    snap = second_update(
        chain(
            complete_snapshot,
            authority_on("non_authoritative"),
            freshness_on(FRESH_OK),
            authority_on("non_authoritative", subject="BU-2", claim_id="CL-6"),
            freshness_on(FRESH_OK, claim_id="CL-7", subject="BU-2"),
        )
    )
    assert rules_of(snap) == (NOT_AUTHORITATIVE,)


def test_an_update_that_says_nothing_about_authority_may_be_authoritative(
    complete_snapshot,
):
    snap = second_update(
        chain(
            complete_snapshot,
            authority_on("non_authoritative"),
            freshness_on(FRESH_OK),
            freshness_on(FRESH_OK, claim_id="CL-7", subject="BU-2"),
        )
    )
    assert rules_of(snap) == ()


# Decision rule.


def test_a_known_decision_rule_is_documented(complete_snapshot):
    snap = wired(
        complete_snapshot, decision_on(), authority_on(), freshness_on(FRESH_OK)
    )
    assert rules_of(snap) == ()


@pytest.mark.parametrize(
    "value",
    [UNSTATED, NotAssessableValue(kind="not_assessable", missing_input="the policy")],
)
def test_a_decision_rule_of_unknown_status_is_undocumented(complete_snapshot, value):
    snap = wired(
        complete_snapshot,
        decision_on(value=value),
        authority_on(),
        freshness_on(FRESH_OK),
    )
    assert rules_of(snap) == (RULE_UNDOCUMENTED,)


def test_a_denied_decision_rule_is_undocumented(complete_snapshot):
    denial = claim(
        "CF-1",
        "decision_rule",
        items={"CF-1"},
        value=rule("issue"),
        polarity="denies",
        claim_id="CL-3",
    )
    snap = wired(complete_snapshot, denial, authority_on(), freshness_on(FRESH_OK))
    assert rules_of(snap) == (RULE_UNDOCUMENTED,)


def test_a_decision_rule_of_another_action_is_not_this_ones(complete_snapshot):
    snap = wired(
        complete_snapshot,
        control_flow("CF-2", "CA-2"),
        decision_on("CF-2"),
        authority_on(),
        freshness_on(FRESH_OK),
    )
    assert rules_of(snap) == (RULE_UNDOCUMENTED,)


def test_a_decision_rule_on_any_flow_of_the_action_documents_it(complete_snapshot):
    snap = second_flow(
        wired(complete_snapshot, authority_on(), freshness_on(FRESH_OK)),
        decision_on("CF-2"),
    )
    assert rules_of(snap) == ()


# Freshness.


def test_a_missing_freshness_claim_is_undocumented(complete_snapshot):
    snap = chain(complete_snapshot, authority_on())
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_a_freshness_claim_that_specifies_nothing_is_undocumented(complete_snapshot):
    snap = chain(complete_snapshot, authority_on(), freshness_on(fv()))
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_a_freshness_claim_of_unknown_status_is_undocumented(complete_snapshot):
    snap = chain(complete_snapshot, authority_on(), freshness_on(UNSTATED))
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_a_denied_freshness_claim_is_undocumented(complete_snapshot):
    snap = chain(
        complete_snapshot,
        authority_on(),
        freshness_on(FRESH_OK, polarity="denies"),
    )
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_a_stated_non_propagation_is_a_deficiency_of_the_chain(complete_snapshot):
    snap = chain(complete_snapshot, authority_on(), freshness_on(NOT_PROPAGATED))
    found = chain_findings(snap, "UCA-1", "X-1", next_id=1)
    assert [(f.rule, f.kind) for f in found] == [
        (INFORMATION_STALE, "system_deficiency")
    ]


def test_an_event_inside_the_window_is_a_stale_window_to_review(complete_snapshot):
    snap = chain(complete_snapshot, authority_on(), freshness_on(STALE_EVENT))
    found = chain_findings(snap, "UCA-1", "X-1", next_id=1)
    assert [(f.rule, f.kind) for f in found] == [(STALE_WINDOW, "review")]


def test_a_freshness_claim_on_the_flow_counts_like_one_on_the_update(
    complete_snapshot,
):
    snap = chain(
        complete_snapshot,
        authority_on(),
        freshness_on(STALE_EVENT, subject="IF-1"),
    )
    assert rules_of(snap) == (STALE_WINDOW,)


def test_the_effect_of_the_action_sets_the_delay_to_the_validity_point(
    complete_snapshot,
):
    base = chain(complete_snapshot, authority_on(), freshness_on(AGED))
    assert rules_of(base) == (FRESHNESS_UNDOCUMENTED,)
    assert rules_of(with_added(base, effect_on(QUEUED))) == (STALE_WINDOW,)


@pytest.mark.parametrize(
    "value",
    [UNSTATED, NotAssessableValue(kind="not_assessable", missing_input="the policy")],
)
def test_an_effect_claim_of_unknown_status_leaves_the_delay_unknown(
    complete_snapshot, value
):
    snap = chain(
        complete_snapshot, authority_on(), freshness_on(AGED), effect_on(value)
    )
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_a_denied_effect_leaves_the_delay_unknown(complete_snapshot):
    denial = claim(
        "CF-1",
        "effect",
        items={"CF-1"},
        value=QUEUED,
        polarity="denies",
        claim_id="CL-4",
    )
    snap = chain(complete_snapshot, authority_on(), freshness_on(AGED), denial)
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_equal_effects_on_two_flows_give_one_delay(complete_snapshot):
    snap = second_flow(
        chain(complete_snapshot, authority_on(), freshness_on(AGED)),
        effect_on(QUEUED),
        effect_on(QUEUED, claim_id="CL-6", subject="CF-2"),
    )
    assert rules_of(snap) == (STALE_WINDOW,)


def test_different_effects_on_two_flows_leave_the_delay_unknown(complete_snapshot):
    other = effect("paid", dispatch_delay=dur(1, "hour"), delay=dur(1, "hour"))
    snap = second_flow(
        chain(complete_snapshot, authority_on(), freshness_on(AGED)),
        effect_on(QUEUED),
        effect_on(other, claim_id="CL-6", subject="CF-2"),
    )
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_a_freshness_claim_for_another_context_does_not_apply(complete_snapshot):
    elsewhere = freshness_on(
        STALE_EVENT, claim_id="CL-6", conditions=only("X-1", "yes")
    )
    here = freshness_on(FRESH_OK, conditions=only("X-1", "no"))
    snap = chain(complete_snapshot, authority_on(), here, elsewhere)
    assert rules_of(snap) == ()


def test_a_freshness_claim_that_may_not_apply_is_not_read(complete_snapshot):
    unsure = freshness_on(STALE_EVENT, conditions=dcond({"B-1": ["yes"]}))
    snap = chain(complete_snapshot, authority_on(), unsure)
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_the_worst_reading_of_one_update_decides(complete_snapshot):
    snap = chain(
        complete_snapshot,
        authority_on(),
        freshness_on(STALE_EVENT),
        freshness_on(NOT_PROPAGATED, claim_id="CL-6", subject="IF-1"),
    )
    assert rules_of(snap) == (INFORMATION_STALE,)


def test_a_stale_reading_outranks_an_ok_one_of_the_same_update(complete_snapshot):
    snap = chain(
        complete_snapshot,
        authority_on(),
        freshness_on(FRESH_OK),
        freshness_on(STALE_EVENT, claim_id="CL-6", subject="IF-1"),
    )
    assert rules_of(snap) == (STALE_WINDOW,)


def test_an_ok_reading_outranks_an_undocumented_one_of_the_same_update(
    complete_snapshot,
):
    snap = chain(
        complete_snapshot,
        authority_on(),
        freshness_on(fv()),
        freshness_on(FRESH_OK, claim_id="CL-6", subject="IF-1"),
    )
    assert rules_of(snap) == ()


def test_an_undocumented_reading_outranks_nothing(complete_snapshot):
    snap = chain(
        complete_snapshot,
        authority_on(),
        freshness_on(fv()),
        freshness_on(UNSTATED, claim_id="CL-6", subject="IF-1"),
    )
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_each_update_is_read_on_its_own(complete_snapshot):
    snap = second_update(
        chain(
            complete_snapshot,
            authority_on(),
            freshness_on(FRESH_OK),
            freshness_on(NOT_PROPAGATED, claim_id="CL-6", subject="BU-2"),
        )
    )
    assert rules_of(snap) == (INFORMATION_STALE,)


def test_an_undocumented_update_beside_a_documented_one_is_a_gap(complete_snapshot):
    snap = second_update(
        chain(complete_snapshot, authority_on(), freshness_on(FRESH_OK))
    )
    assert rules_of(snap) == (FRESHNESS_UNDOCUMENTED,)


def test_a_stale_update_and_a_stated_non_propagation_both_report(complete_snapshot):
    snap = second_update(
        chain(
            complete_snapshot,
            authority_on(),
            freshness_on(STALE_EVENT),
            freshness_on(NOT_PROPAGATED, claim_id="CL-6", subject="BU-2"),
        )
    )
    assert rules_of(snap) == (INFORMATION_STALE, STALE_WINDOW)


def test_no_update_means_no_freshness_finding(complete_snapshot):
    snap = with_added(complete_snapshot, decision_on())
    assert rules_of(snap) == (SOURCE_UNDOCUMENTED,)


# The judged assessment.


def test_an_inadequate_assessment_is_a_deficiency(complete_snapshot):
    snap = with_added(documented(complete_snapshot), assessment("inadequate"))
    found = chain_findings(snap, "UCA-1", "X-1", next_id=1)
    assert [(f.rule, f.kind) for f in found] == [
        (KNOWLEDGE_INADEQUATE, "system_deficiency")
    ]


@pytest.mark.parametrize("verdict", ["adequate", "not_assessable"])
def test_another_verdict_is_not_a_finding(complete_snapshot, verdict):
    snap = with_added(documented(complete_snapshot), assessment(verdict))
    assert rules_of(snap) == ()


@pytest.mark.parametrize(("uca_id", "variable"), [("UCA-2", "X-1"), ("UCA-1", "X-2")])
def test_an_assessment_of_another_uca_or_variable_is_not_this_one(
    complete_snapshot, uca_id, variable
):
    snap = with_added(
        documented(complete_snapshot),
        uca("provided", id="UCA-2"),
        assessment("inadequate", uca_id=uca_id, variable=variable),
    )
    assert rules_of(snap) == ()


def test_a_second_assessment_that_says_inadequate_still_counts(complete_snapshot):
    snap = with_added(
        documented(complete_snapshot),
        assessment("adequate", cka="CKA-2"),
        assessment("inadequate"),
    )
    assert rules_of(snap) == (KNOWLEDGE_INADEQUATE,)


# Findings.


def test_findings_come_in_the_order_of_the_rules(complete_snapshot):
    snap = with_added(complete_snapshot, assessment("inadequate"))
    assert rules_of(snap) == (
        SOURCE_UNDOCUMENTED,
        RULE_UNDOCUMENTED,
        KNOWLEDGE_INADEQUATE,
    )


def test_findings_take_consecutive_ids_from_the_next_id(complete_snapshot):
    found = chain_findings(complete_snapshot, "UCA-1", "X-1", next_id=7)
    assert [f.id for f in found] == ["FND-7", "FND-8"]


def test_findings_are_open_new_and_about_the_uca_and_the_variable(complete_snapshot):
    found = chain_findings(complete_snapshot, "UCA-1", "X-1", next_id=1)
    assert found
    for finding in found:
        assert finding.status == "open"
        assert finding.rev == 0
        assert finding.derived_from == ()
        assert finding.subjects == ("UCA-1", "X-1")
        assert "UCA-1" in finding.message
        assert "X-1" in finding.message


def test_each_rule_has_its_own_message(complete_snapshot):
    snaps = (
        complete_snapshot,
        with_added(complete_snapshot, assessment("inadequate")),
        with_added(complete_snapshot, implementation_on("B-1", "stated_absent")),
        chain(complete_snapshot, implementation_on("IF-1", "stated_absent")),
        chain(complete_snapshot, authority_on("non_authoritative")),
        chain(complete_snapshot, authority_on(), freshness_on(NOT_PROPAGATED)),
        chain(complete_snapshot, authority_on(), freshness_on(STALE_EVENT)),
        chain(complete_snapshot, authority_on()),
    )
    found = [f for s in snaps for f in chain_findings(s, "UCA-1", "X-1", 1)]
    found += chain_findings(complete_snapshot, "UCA-1", "X-3", 1)
    by_rule = {f.rule: f.message for f in found}
    assert set(by_rule) == set(RULE_NAMES)
    assert len(set(by_rule.values())) == len(RULE_NAMES)


def knowledge_shown_inadequate_by_source(base):
    return with_added(base, implementation_on("B-1", "demonstrated_inadequate"))


def flow_shown_inadequate(base):
    return chain(base, implementation_on("IF-1", "demonstrated_inadequate"))


@pytest.mark.parametrize(
    ("rule_name", "build", "absent_text"),
    [
        (KNOWLEDGE_ABSENT, knowledge_shown_inadequate_by_source, ABSENT_KNOWLEDGE),
        (SOURCE_ABSENT, flow_shown_inadequate, ABSENT_SOURCE),
    ],
)
def test_an_element_shown_inadequate_is_not_called_absent(
    complete_snapshot, rule_name, build, absent_text
):
    message = finding_of(build(complete_snapshot), rule_name).message
    assert "shows" in message and "inadequate" in message
    assert "absent" not in message and message != absent_text
    assert message.startswith("UCA-1 depends on X-1, and a source ")


def test_an_element_stated_absent_keeps_its_message(complete_snapshot):
    snaps = (
        (
            KNOWLEDGE_ABSENT,
            with_added(complete_snapshot, implementation_on("B-1", "stated_absent")),
            ABSENT_KNOWLEDGE,
        ),
        (
            SOURCE_ABSENT,
            chain(complete_snapshot, implementation_on("IF-1", "stated_absent")),
            ABSENT_SOURCE,
        ),
    )
    for rule_name, snap, text in snaps:
        assert finding_of(snap, rule_name).message == text
        assert dict(MESSAGES)[rule_name] == text.replace("UCA-1", "{uca}").replace(
            "X-1", "{variable}"
        )


def test_the_same_chain_gives_the_same_findings(complete_snapshot):
    snap = with_added(complete_snapshot, assessment("inadequate"))
    first = chain_findings(snap, "UCA-1", "X-1", next_id=1)
    assert chain_findings(snap, "UCA-1", "X-1", next_id=1) == first


def as_is(base):
    return base


def knowledge_stated_absent(base):
    return with_added(base, implementation_on("B-1", "stated_absent"))


def flow_stated_absent(base):
    return chain(base, implementation_on("IF-1", "stated_absent"))


def not_authoritative(base):
    return chain(base, authority_on("non_authoritative"), freshness_on(FRESH_OK))


def not_propagated(base):
    return chain(base, authority_on(), freshness_on(NOT_PROPAGATED))


def stale_event(base):
    return chain(base, authority_on(), freshness_on(STALE_EVENT))


def freshness_missing(base):
    return chain(base, authority_on())


def judged_inadequate(base):
    return with_added(base, assessment("inadequate"))


@pytest.mark.parametrize(
    ("rule_name", "build", "variable", "kind", "severity"),
    [
        (KNOWLEDGE_UNDOCUMENTED, as_is, "X-3", "coverage_gap", "warning"),
        (
            KNOWLEDGE_ABSENT,
            knowledge_stated_absent,
            "X-1",
            "system_deficiency",
            "error",
        ),
        (
            KNOWLEDGE_ABSENT,
            knowledge_shown_inadequate_by_source,
            "X-1",
            "system_deficiency",
            "error",
        ),
        (SOURCE_UNDOCUMENTED, as_is, "X-1", "coverage_gap", "warning"),
        (SOURCE_ABSENT, flow_stated_absent, "X-1", "system_deficiency", "error"),
        (SOURCE_ABSENT, flow_shown_inadequate, "X-1", "system_deficiency", "error"),
        (NOT_AUTHORITATIVE, not_authoritative, "X-1", "system_deficiency", "error"),
        (RULE_UNDOCUMENTED, as_is, "X-1", "coverage_gap", "warning"),
        (INFORMATION_STALE, not_propagated, "X-1", "system_deficiency", "error"),
        (STALE_WINDOW, stale_event, "X-1", "review", "info"),
        (FRESHNESS_UNDOCUMENTED, freshness_missing, "X-1", "coverage_gap", "warning"),
        (KNOWLEDGE_INADEQUATE, judged_inadequate, "X-1", "system_deficiency", "error"),
    ],
)
def test_each_rule_has_its_kind_and_severity(
    complete_snapshot, rule_name, build, variable, kind, severity
):
    found = chain_findings(build(complete_snapshot), "UCA-1", variable, 1)
    by_rule = {f.rule: f for f in found}
    assert (by_rule[rule_name].kind, by_rule[rule_name].severity) == (kind, severity)


# Dependencies.


def test_a_finding_depends_on_everything_the_chain_read(complete_snapshot):
    snap = with_added(
        second_flow(documented(complete_snapshot)), assessment("inadequate")
    )
    (finding,) = chain_findings(snap, "UCA-1", "X-1", next_id=1)
    assert finding.dependencies == QuestionDeps(
        claims=frozenset(
            {
                "B-1|implementation",
                "BU-1|authority",
                "BU-1|freshness",
                "CF-1|decision_rule",
                "CF-1|effect",
                "CF-2|decision_rule",
                "CF-2|effect",
                "IF-1|authority",
                "IF-1|freshness",
                "IF-1|implementation",
            }
        ),
        records=(
            ("B-1", 0),
            ("BU-1", 0),
            ("CA-1", 0),
            ("CF-1", 0),
            ("CF-2", 0),
            ("CKA-1", 0),
            ("IF-1", 0),
            ("UCA-1", 0),
        ),
        collections=tuple(
            collection(name, getattr(snap, name))
            for name in ("beliefs", "belief_updates", "control_flows")
        ),
    )


def test_a_belief_stated_absent_stops_the_chain_at_the_belief(complete_snapshot):
    snap = chain(complete_snapshot, implementation_on("B-1", "stated_absent"))
    result = chain_facts(snap, "UCA-1", "X-1")
    assert "BU-1|authority" not in result.dependencies.claims
    assert "IF-1|implementation" not in result.dependencies.claims
    assert ("BU-1", 0) not in result.dependencies.records


def test_a_belief_shown_inadequate_stops_the_chain_at_the_belief(complete_snapshot):
    snap = chain(complete_snapshot, implementation_on("B-1", "demonstrated_inadequate"))
    result = chain_facts(snap, "UCA-1", "X-1")
    assert "B-1|implementation" in result.dependencies.claims
    assert "BU-1|authority" not in result.dependencies.claims
    assert "IF-1|implementation" not in result.dependencies.claims
    assert ("BU-1", 0) not in result.dependencies.records


def test_a_flow_shown_inadequate_stops_the_chain_at_the_flow(complete_snapshot):
    snap = chain(
        complete_snapshot, implementation_on("IF-1", "demonstrated_inadequate")
    )
    result = chain_facts(snap, "UCA-1", "X-1")
    assert "IF-1|implementation" in result.dependencies.claims
    assert "BU-1|authority" not in result.dependencies.claims
    assert "IF-1|freshness" not in result.dependencies.claims


def test_a_flow_stated_absent_stops_the_chain_at_the_flow(complete_snapshot):
    snap = chain(complete_snapshot, implementation_on("IF-1", "stated_absent"))
    result = chain_facts(snap, "UCA-1", "X-1")
    assert "IF-1|implementation" in result.dependencies.claims
    assert "BU-1|authority" not in result.dependencies.claims
    assert "IF-1|freshness" not in result.dependencies.claims


def test_the_records_read_carry_their_revisions(complete_snapshot):
    snap = revised(complete_snapshot, "B-1")
    first = chain_findings(snap, "UCA-1", "X-1", next_id=1)[0]
    assert ("B-1", 1) in first.dependencies.records


def test_every_finding_of_a_chain_carries_the_same_dependencies(complete_snapshot):
    found = chain_findings(complete_snapshot, "UCA-1", "X-1", next_id=1)
    assert len({f.dependencies for f in found}) == 1
    assert found[0].dependencies.claims
    assert found[0].dependencies.records


# Conflicts.


def clash(subject, attribute, first, second):
    return (
        claim(subject, attribute, items={"X-1"}, value=first, claim_id="CL-8"),
        claim(subject, attribute, items={"X-1"}, value=second, claim_id="CL-9"),
        ClaimConflict(
            id="CCF-1",
            subject=subject,
            attribute=attribute,
            claims=(("CL-8", 0), ("CL-9", 0)),
            overlap=ClaimScope(items=frozenset({"X-1"})),
            rule="single_valued",
        ),
    )


MONTHLY = fv(update_interval=dur(1, "month"))
NIGHTLY = fv(update_interval=dur(1, "day"))
CLASHES = [
    ("B-1", "implementation", impl("stated_absent"), impl("evidenced")),
    ("IF-1", "implementation", impl("stated_absent"), impl("evidenced")),
    ("B-1", "implementation", impl("stated_absent"), impl("demonstrated_inadequate")),
    ("IF-1", "implementation", impl("stated_absent"), impl("demonstrated_inadequate")),
    ("BU-1", "authority", auth("authoritative"), auth("non_authoritative")),
    ("IF-1", "authority", auth("authoritative"), auth("non_authoritative")),
    ("BU-1", "freshness", MONTHLY, NIGHTLY),
    ("IF-1", "freshness", MONTHLY, NIGHTLY),
    ("CF-1", "decision_rule", rule("issue"), rule("withhold")),
    ("CF-1", "effect", effect("paid"), effect("refused")),
]


@pytest.mark.parametrize(
    ("subject", "attribute", "first", "second"),
    CLASHES,
    ids=[f"{subject}-{attribute}" for subject, attribute, _, _ in CLASHES],
)
def test_a_conflict_on_any_link_blocks_the_chain(
    complete_snapshot, subject, attribute, first, second
):
    left, right, conflict = clash(subject, attribute, first, second)
    open_snap = wired(complete_snapshot, left, right)
    assert chain_findings(open_snap, "UCA-1", "X-1", next_id=1) != ()
    blocked = with_added(open_snap, conflict)
    assert claim_state(blocked, subject, attribute).status == "conflicting"
    assert chain_findings(blocked, "UCA-1", "X-1", next_id=1) == ()


def test_a_conflict_on_a_flow_outside_the_chain_does_not_block_it(complete_snapshot):
    left, right, conflict = clash("IF-2", "freshness", MONTHLY, NIGHTLY)
    snap = wired(complete_snapshot, left, right, conflict)
    assert chain_findings(snap, "UCA-1", "X-1", next_id=1) != ()


def test_a_resolved_conflict_no_longer_blocks_the_chain(snap_conflicted_freshness):
    resolved = apply_resolution(
        snap_conflicted_freshness,
        resolution(snap_conflicted_freshness, "keep", keep=("CL-2",)),
    )
    assert chain_findings(resolved, "UCA-1", "X-1", next_id=1) != ()


def test_a_conflict_blocks_every_rule_not_only_the_freshness_ones(
    snap_conflicted_freshness,
):
    snap = with_added(snap_conflicted_freshness, assessment("inadequate"))
    assert chain_findings(snap, "UCA-1", "X-1", next_id=1) == ()


def test_a_second_update_does_not_hide_a_conflict_on_the_first(
    snap_conflicted_freshness,
):
    snap = second_update(snap_conflicted_freshness)
    assert chain_findings(snap, "UCA-1", "X-1", next_id=1) == ()


# The payments fixtures.


def test_the_payments_fixture_yields_only_context_findings():
    snap = payments_complete().snapshot
    count = 0
    for item in snap.ucas:
        for entry in item.context:
            found = chain_findings(snap, item.id, entry.var, 1)
            assert found == chain_findings(snap, item.id, entry.var, 1)
            names = [f.rule for f in found]
            assert names == sorted(names, key=RULE_NAMES.index)
            for finding in found:
                assert finding.rule in RULE_NAMES
                assert finding.dependencies != QuestionDeps()
                count += 1
    assert count > 0


def test_a_conflict_on_a_flow_that_no_update_carries_does_not_block_the_chain():
    snap = payments_partial().snapshot
    assert chain_findings(snap, "UCA-1", "X-1", next_id=1) != ()


def test_a_conflict_on_the_supplier_list_flow_blocks_the_belief_it_updates():
    snap = wired(payments_partial().snapshot)
    for variable in ("X-1", "X-2"):
        assert chain_findings(snap, "UCA-1", variable, next_id=1) == ()
