"""Tests that the findings of the context-knowledge chain go stale when a record
that mends their cause joins the chain.

A finding of the chain says that a link is missing or weak. A record added or edited
later can mend it, though no record the chain read names it: a belief of the issuer
about the variable, an update of that belief, a control flow of the action. So each
finding reads the tables where such a record lands, and the check reads them too,
because only a new run can report a cause that stays.

Each test makes the findings through the engine (`run_deterministic` and `apply`),
applies one change, and shows what happens to the findings of one rule: they go
stale, the check is due again, and the next run reports the cause as a fresh open
finding when it stays, and nothing when the change mended it.
"""

import json
from collections.abc import Callable

import pytest
from rerun_helpers import checked, mended, reruns

from asago_stpa.core import apply
from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.logic.context_knowledge import chain_findings
from asago_stpa.method.common import collection
from asago_stpa.method.registry import by_name
from asago_stpa.model.base import Duration, EvidenceRef, QuestionDeps
from asago_stpa.model.claims import (
    AuthorityValue,
    Claim,
    ClaimScope,
    DecisionRuleValue,
    EffectValue,
    EventRef,
    FreshnessValue,
    ImplementationValue,
    UnknownValue,
)
from asago_stpa.model.findings import Finding
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import Belief, BeliefUpdate, ControlFlow
from asago_stpa.model.ucas import ContextKnowledgeAssessment

KNOWLEDGE = "check_context_knowledge"
ASSESS = "assess_context_knowledge"

# One pair of an unsafe control action and a context variable for each subject.
THE_PAIRS = ("UCA-1+X-1", "UCA-1+X-2", "UCA-2+X-1")
ABOUT_X1 = (("UCA-1", "X-1"), ("UCA-2", "X-1"))
SPAN = (EvidenceRef(kind="span", ref="SP-1"),)
EVENT = (EventRef(kind="action", ref="CA-1"),)

# The tables a finding of the chain reads, in order.
TABLES = ("beliefs", "belief_updates", "control_flows")

# A finding that reads none of them.
UNRELATED = "FND-90"


# Builders.


def _hours(amount: int) -> Duration:
    return Duration(amount=amount, unit="hour")


def _days(amount: int) -> Duration:
    return Duration(amount=amount, unit="day")


def _freshness(**fields) -> FreshnessValue:
    """A freshness value that says nothing but its validity point."""
    base = {
        "max_observation_age": None,
        "update_guarantee": "unknown",
        "update_interval": None,
        "invalidating_events": None,
        "validity_point": "effect",
        "allowable_age": None,
        "event_window": "unknown",
        "revalidation": "unknown",
    }
    return FreshnessValue(kind="freshness", **(base | fields))


# A source states that an event the reading depends on is not propagated.
NOT_PROPAGATED = _freshness(
    update_guarantee="none",
    invalidating_events=EVENT,
    event_window="possible",
    revalidation="none",
)
# The same reading once the path checks again.
RECHECKED = NOT_PROPAGATED.model_copy(update={"revalidation": "recheck"})
# Two hours old at the observation: it is too old when the effect comes, a day and
# an hour after the decision, but only when the effect is known.
AGED = _freshness(
    max_observation_age=_hours(2),
    allowable_age=_days(1),
    invalidating_events=(),
    validity_point="effect",
)
QUEUED = EffectValue(
    kind="effect", result="paid", dispatch_delay=_hours(1), delay=_days(1)
)
REFUSED = EffectValue(kind="effect", result="refused")
STATED_ABSENT = ImplementationValue(
    kind="implementation", implementation="stated_absent"
)
NOT_AUTHORITATIVE = AuthorityValue(
    kind="authority", level="non_authoritative", observation="measures"
)
ISSUE = DecisionRuleValue(kind="decision_rule", outcome="issue")
UNSTATED = UnknownValue(kind="unknown", note="the sources are silent")


def _claim(handle: str, subject: str, attribute: str, value, *items: str) -> Claim:
    return Claim(
        id=handle,
        subject=subject,
        attribute=attribute,
        scope=ClaimScope(items=frozenset(items or (subject,)), exhaustive=False),
        polarity="asserts",
        value=value,
        basis="assumption",
        evidence=(),
        rationale="Assumed for the test.",
    )


def _belief(handle: str, holder: str, *represents: str) -> Belief:
    return Belief(
        id=handle,
        holder=holder,
        represents=represents,
        category="current_states_and_modes",
        basis="source",
        evidence=SPAN,
    )


def _control_flow(handle: str) -> ControlFlow:
    """A control flow of `CA-1`."""
    return ControlFlow(
        id=handle,
        action="CA-1",
        recipient="E-3",
        via=("E-3",),
        role="required",
        basis="source",
        evidence=SPAN,
    )


def _assessment(verdict: str) -> ContextKnowledgeAssessment:
    return ContextKnowledgeAssessment(
        id="CKA-1",
        uca="UCA-1",
        variable="X-1",
        beliefs=("B-1",),
        flows=("IF-1",),
        verdict=verdict,
        reason="The owner reviewed it.",
    )


def _unrelated() -> Finding:
    """An open finding about a risk, which no table of the chain can change."""
    return Finding(
        id=UNRELATED,
        rule="risks.untraced",
        kind="coverage_gap",
        severity="warning",
        subjects=(),
        dependencies=QuestionDeps(collections=(("risk_dispositions", "digest"),)),
        status="open",
        message="risk R9 has no settled disposition",
    )


def _adding(snap: Snapshot, *records, claims: tuple[Claim, ...] = ()) -> CandidateDelta:
    """The delta that adds `records`, whose ids are their handles, and `claims`."""
    return CandidateDelta(
        base_rev=snap.rev,
        new=tuple(NewRecord(handle=r.id, record=r) for r in records),
        claims=claims,
    )


def _editing(snap: Snapshot, item_id: str, **fields) -> CandidateDelta:
    """The delta that sets `fields` of a record at the revision it holds."""
    edit = Edit(
        id=item_id,
        rev=get(snap, item_id).rev,
        fields=tuple((name, json.dumps(value)) for name, value in fields.items()),
    )
    return CandidateDelta(base_rev=snap.rev, edits=(edit,))


def _after(delta_of: Callable[[Snapshot], CandidateDelta]):
    """The change that applies the delta `delta_of` makes from the snapshot."""
    return lambda snap: apply(snap, delta_of(snap))


def _replaced(snap: Snapshot, item_id: str, **update) -> Snapshot:
    """`snap` with the record `item_id` at its next revision, with `update` set."""
    current = get(snap, item_id)
    return with_replaced(
        snap, current.model_copy(update={"rev": current.rev + 1, **update})
    )


# The snapshots that raise each rule, from the payments chain. `B-1` is the belief of
# `CA-1`'s issuer about `X-1` and `X-2`, `BU-1` carries `IF-1` into it, `CF-1` is the
# control flow of `CA-1`, and the sources document neither the rule nor the freshness.


def _plain(snap: Snapshot) -> Snapshot:
    return snap


def _without_belief(snap: Snapshot) -> Snapshot:
    """No belief of the issuer is about `X-1`."""
    return _replaced(snap, "B-1", represents=("X-2",))


def _belief_absent(snap: Snapshot) -> Snapshot:
    return with_added(snap, _claim("CL-91", "B-1", "implementation", STATED_ABSENT))


def _without_update(snap: Snapshot) -> Snapshot:
    """No update feeds `B-1`."""
    kept = tuple(u for u in snap.belief_updates if u.id != "BU-1")
    return snap.model_copy(update={"belief_updates": kept})


def _flow_absent(snap: Snapshot) -> Snapshot:
    return with_added(snap, _claim("CL-91", "IF-1", "implementation", STATED_ABSENT))


def _not_authoritative(snap: Snapshot) -> Snapshot:
    claim = _claim("CL-91", "BU-1", "authority", NOT_AUTHORITATIVE, "X-1", "X-2")
    return with_added(snap, claim)


def _not_propagated(snap: Snapshot) -> Snapshot:
    return with_added(snap, _claim("CL-91", "BU-1", "freshness", NOT_PROPAGATED))


def _aged(snap: Snapshot) -> Snapshot:
    """The reading is too old when the queued effect comes."""
    return with_added(
        snap,
        _claim("CL-91", "BU-1", "freshness", AGED),
        _claim("CL-92", "CF-1", "effect", QUEUED),
    )


def _inadequate(snap: Snapshot) -> Snapshot:
    return with_added(snap, _assessment("inadequate"))


def _raised(build: Callable[[Snapshot], Snapshot], snap: Snapshot) -> Snapshot:
    """`snap` built, with an unrelated finding open, after the check ran."""
    return checked(with_added(build(snap), _unrelated()), KNOWLEDGE)


# Changes that leave the cause of the findings where it is.


def _foreign_belief(snap: Snapshot) -> Snapshot:
    """A belief of another holder, about another variable."""
    return apply(snap, _adding(snap, _belief("n1", "R-1", "X-3")))


def _foreign_update(snap: Snapshot) -> Snapshot:
    """An update that feeds the belief of another holder."""
    return apply(snap, _adding(snap, BeliefUpdate(id="n1", flow="IF-1", belief="B-2")))


def _unmarked_flow(snap: Snapshot) -> Snapshot:
    """A second control flow of `CA-1`, which no claim speaks about."""
    return apply(snap, _adding(snap, _control_flow("n1")))


def _unstated_freshness(snap: Snapshot) -> Snapshot:
    """A claim that the sources say nothing about the freshness of `BU-1`."""
    claim = _claim("n1", "BU-1", "freshness", UNSTATED)
    return apply(snap, CandidateDelta(base_rev=snap.rev, claims=(claim,)))


def _reworded(snap: Snapshot) -> Snapshot:
    return apply(snap, _editing(snap, "CKA-1", reason="The owner reviewed it again."))


# What the findings of each rule read, and what leaves their cause where it is.
# Each row: the rule, the snapshot that raises it, the change that leaves its
# cause, the subjects the check is due for, and how many findings it raises.
REMAINS = [
    ("knowledge_undocumented", _without_belief, _foreign_belief, THE_PAIRS, 2),
    ("knowledge_absent", _belief_absent, _foreign_belief, THE_PAIRS, 3),
    ("source_undocumented", _without_update, _foreign_update, THE_PAIRS, 3),
    ("source_absent", _flow_absent, _foreign_update, THE_PAIRS, 3),
    ("source_not_authoritative", _not_authoritative, _foreign_update, THE_PAIRS, 3),
    ("decision_rule_undocumented", _plain, _unmarked_flow, THE_PAIRS, 3),
    ("information_stale", _not_propagated, _unstated_freshness, THE_PAIRS, 3),
    ("stale_window", _aged, _unmarked_flow, THE_PAIRS, 3),
    ("freshness_undocumented", _plain, _unmarked_flow, THE_PAIRS, 3),
    ("knowledge_inadequate", _inadequate, _reworded, ("UCA-1+X-1",), 1),
]


@pytest.mark.parametrize(
    ("rule", "build", "change", "keys", "count"),
    REMAINS,
    ids=[row[0] for row in REMAINS],
)
def test_a_change_that_leaves_the_cause_gives_one_fresh_finding(
    rule, build, change, keys, count, pay_snapshot_rendered
):
    held, fresh = reruns(
        _raised(build, pay_snapshot_rendered),
        KNOWLEDGE,
        change,
        rule=f"context.{rule}",
        keys=keys,
    )
    assert len(held) == len(fresh) == count


# Changes that mend the cause.


def _new_belief(*variables: str):
    return _after(lambda snap: _adding(snap, _belief("n1", "R-2", *variables)))


def _edited_belief(*variables: str):
    """`B-2`, the belief of another holder, now the issuer's."""
    return _after(
        lambda snap: _editing(snap, "B-2", holder="R-2", represents=list(variables))
    )


def _new_update(snap: Snapshot) -> Snapshot:
    """An update that carries `IF-2` into `B-1`."""
    update = BeliefUpdate(id="n1", flow="IF-2", belief="B-1")
    return apply(snap, _adding(snap, update))


def _edited_update(snap: Snapshot) -> Snapshot:
    """`BU-2`, which feeds the belief of another holder, now feeds `B-1`."""
    return apply(snap, _editing(snap, "BU-2", belief="B-1"))


def _new_flow_with_rule(snap: Snapshot) -> Snapshot:
    """A second control flow of `CA-1`, with a rule that decides it."""
    rule = _claim("n2", "n1", "decision_rule", ISSUE)
    return apply(snap, _adding(snap, _control_flow("n1"), claims=(rule,)))


def _new_flow_with_effect(snap: Snapshot) -> Snapshot:
    """A second control flow of `CA-1` whose effect differs from `CF-1`'s: the
    action has no one effect, so the delay to the validity point is unknown."""
    effect = _claim("n2", "n1", "effect", REFUSED)
    return apply(snap, _adding(snap, _control_flow("n1"), claims=(effect,)))


def _edited_freshness(snap: Snapshot) -> Snapshot:
    """The reading of `BU-1` now says that the path checks again."""
    value = RECHECKED.model_dump(mode="json")
    return apply(snap, _editing(snap, "CL-91", value=value))


def _edited_verdict(snap: Snapshot) -> Snapshot:
    return apply(snap, _editing(snap, "CKA-1", verdict="adequate"))


# Each row: the rule, the snapshot that raises it, the change that mends it and the
# subjects the check is due for.
MENDS = {
    "a new belief": (
        "knowledge_undocumented",
        _without_belief,
        _new_belief("X-1"),
        THE_PAIRS,
    ),
    "an edited belief": (
        "knowledge_undocumented",
        _without_belief,
        _edited_belief("X-1"),
        THE_PAIRS,
    ),
    "a new belief that is live": (
        "knowledge_absent",
        _belief_absent,
        _new_belief("X-1", "X-2"),
        THE_PAIRS,
    ),
    "an edited belief that is live": (
        "knowledge_absent",
        _belief_absent,
        _edited_belief("X-1", "X-2"),
        THE_PAIRS,
    ),
    "a new update": (
        "source_undocumented",
        _without_update,
        _new_update,
        THE_PAIRS,
    ),
    "an edited update": (
        "source_undocumented",
        _without_update,
        _edited_update,
        THE_PAIRS,
    ),
    "a new update of a live flow": (
        "source_absent",
        _flow_absent,
        _new_update,
        THE_PAIRS,
    ),
    "an edited update of a live flow": (
        "source_absent",
        _flow_absent,
        _edited_update,
        THE_PAIRS,
    ),
    "a new update that is not excluded": (
        "source_not_authoritative",
        _not_authoritative,
        _new_update,
        THE_PAIRS,
    ),
    "an edited update that is not excluded": (
        "source_not_authoritative",
        _not_authoritative,
        _edited_update,
        THE_PAIRS,
    ),
    "a new control flow with a rule": (
        "decision_rule_undocumented",
        _plain,
        _new_flow_with_rule,
        THE_PAIRS,
    ),
    "a new control flow with another effect": (
        "stale_window",
        _aged,
        _new_flow_with_effect,
        THE_PAIRS,
    ),
    "an edited freshness claim": (
        "information_stale",
        _not_propagated,
        _edited_freshness,
        THE_PAIRS,
    ),
    "an edited verdict": (
        "knowledge_inadequate",
        _inadequate,
        _edited_verdict,
        ("UCA-1+X-1",),
    ),
}


@pytest.mark.parametrize(
    ("rule", "build", "change", "keys"), MENDS.values(), ids=list(MENDS)
)
def test_a_record_that_mends_the_cause_stales_the_finding_and_ends_it(
    rule, build, change, keys, pay_snapshot_rendered
):
    mended(
        _raised(build, pay_snapshot_rendered),
        KNOWLEDGE,
        change,
        rule=f"context.{rule}",
        keys=keys,
        apart=(UNRELATED,),
    )


# What each rule reads.

FULL_CLAIMS = (
    "B-1|implementation",
    "IF-1|implementation",
    "BU-1|authority",
    "BU-1|freshness",
    "IF-1|authority",
    "IF-1|freshness",
    "CF-1|decision_rule",
    "CF-1|effect",
)
FULL_RECORDS = ("B-1", "BU-1", "CA-1", "CF-1", "IF-1", "UCA-1")
# The chain stops at the belief when a source states the belief absent or no update
# feeds it, and before the belief when no belief is about the variable.
TO_THE_BELIEF = ("B-1|implementation", "CF-1|decision_rule", "CF-1|effect")
NO_BELIEF = ("CF-1|decision_rule", "CF-1|effect")

# Each row: the rule, the snapshot that raises it for (`UCA-1`, `X-1`), the claim
# pairs it reads and the records it reads. Every row reads the three tables.
READS = [
    ("knowledge_undocumented", _without_belief, NO_BELIEF, ("CA-1", "CF-1", "UCA-1")),
    (
        "knowledge_absent",
        _belief_absent,
        TO_THE_BELIEF,
        ("B-1", "CA-1", "CF-1", "UCA-1"),
    ),
    (
        "source_undocumented",
        _without_update,
        TO_THE_BELIEF,
        ("B-1", "CA-1", "CF-1", "UCA-1"),
    ),
    (
        "source_absent",
        _flow_absent,
        (
            "B-1|implementation",
            "IF-1|implementation",
            "CF-1|decision_rule",
            "CF-1|effect",
        ),
        ("B-1", "BU-1", "CA-1", "CF-1", "IF-1", "UCA-1"),
    ),
    ("source_not_authoritative", _not_authoritative, FULL_CLAIMS, FULL_RECORDS),
    ("decision_rule_undocumented", _plain, FULL_CLAIMS, FULL_RECORDS),
    ("information_stale", _not_propagated, FULL_CLAIMS, FULL_RECORDS),
    ("stale_window", _aged, FULL_CLAIMS, FULL_RECORDS),
    ("freshness_undocumented", _plain, FULL_CLAIMS, FULL_RECORDS),
    (
        "knowledge_inadequate",
        _inadequate,
        FULL_CLAIMS,
        ("B-1", "BU-1", "CA-1", "CF-1", "CKA-1", "IF-1", "UCA-1"),
    ),
]


def _finding_of(snap: Snapshot, rule: str) -> Finding:
    (found,) = (
        f for f in chain_findings(snap, "UCA-1", "X-1", next_id=1) if f.rule == rule
    )
    return found


def _tables(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    return tuple((name, collection(name, getattr(snap, name))[1]) for name in TABLES)


@pytest.mark.parametrize(
    ("rule", "build", "claims", "records"), READS, ids=[row[0] for row in READS]
)
def test_a_finding_reads_the_claims_records_and_tables_of_its_chain(
    rule, build, claims, records, pay_snapshot_rendered
):
    snap = build(pay_snapshot_rendered)
    assert _finding_of(snap, f"context.{rule}").dependencies == QuestionDeps(
        claims=frozenset(claims),
        records=tuple(sorted((item, get(snap, item).rev) for item in records)),
        collections=_tables(snap),
    )


@pytest.mark.parametrize(
    ("rule", "build"), [r[:2] for r in READS], ids=[r[0] for r in READS]
)
def test_the_check_reads_at_least_what_its_findings_read(
    rule, build, pay_snapshot_rendered
):
    snap = build(pay_snapshot_rendered)
    read = _finding_of(snap, f"context.{rule}").dependencies
    (subject,) = (s for s in by_name(KNOWLEDGE).enumerate(snap) if s.key == "UCA-1+X-1")
    assert read.claims <= subject.deps.claims
    assert set(read.records) <= set(subject.deps.records)
    assert set(read.collections) <= set(subject.deps.collections)


def test_the_question_reads_none_of_the_tables(pay_snapshot_rendered):
    subjects = by_name(ASSESS).enumerate(pay_snapshot_rendered)
    assert len(subjects) == len(THE_PAIRS)
    assert [s.deps.collections for s in subjects] == [()] * len(THE_PAIRS)
