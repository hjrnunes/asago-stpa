"""Tests that a check of the unsafe-control-action step runs again whenever a change
makes its findings stale.

Each test makes the findings through the engine (`run_deterministic` and
`apply`), applies one change that names something a finding read while the cause
of the finding stays, and shows three things: the finding is stale, the check is
due again, and the next run reports the cause as a fresh open finding. A change
that names nothing a finding or its subject read leaves both alone.
"""

import json

from ledger import ledger_helpers as h
from rerun_helpers import checked, due, left_alone, reported_once, reruns, statuses

from asago_stpa.core import apply, record_conflicts
from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.model.base import cube
from asago_stpa.model.claims import (
    Claim,
    ClaimScope,
    DecisionRuleValue,
    DomainValue,
    UnknownValue,
)
from asago_stpa.model.purpose import Loss
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.ucas import FunctionJudgement, RegionJudgement
from asago_stpa.resolve import ResolutionEntry, resolve

TABLE = "build_context_table"
CONTRADICTORY = "check_contradictory_judgements"
CONFLICTS = "check_control_conflicts"
UNASSESSED = "check_unassessed_cells"
KNOWLEDGE = "check_context_knowledge"

DOMAIN_UNKNOWN = "uca.domain_unknown"
DISPUTED = "uca.contradictory_judgements"
CONTROL = "uca.control_conflict"
FUNCTIONAL = "uca.functional_conflict"
UNASSESSED_CELLS = "uca.unassessed_cells"
UNDOCUMENTED = "context.decision_rule_undocumented"

THE_PAIRS = ("UCA-1+X-1", "UCA-1+X-2", "UCA-2+X-1")


# Builders.


def _adding(snap: Snapshot, *records) -> CandidateDelta:
    """The delta that adds `records`, whose ids are their handles."""
    return CandidateDelta(
        base_rev=snap.rev,
        new=tuple(NewRecord(handle=r.id, record=r) for r in records),
    )


def _editing(snap: Snapshot, item_id: str, **fields) -> CandidateDelta:
    """The delta that sets `fields` of a record at the revision it holds."""
    edit = Edit(
        id=item_id,
        rev=get(snap, item_id).rev,
        fields=tuple((name, json.dumps(value)) for name, value in fields.items()),
    )
    return CandidateDelta(base_rev=snap.rev, edits=(edit,))


def _claiming(snap: Snapshot, claim: Claim) -> CandidateDelta:
    return CandidateDelta(base_rev=snap.rev, claims=(claim,))


def _after(delta_of):
    """The change that applies the delta `delta_of` makes from the snapshot."""
    return lambda snap: apply(snap, delta_of(snap))


def _claim(handle: str, subject: str, attribute: str, value) -> Claim:
    return Claim(
        id=handle,
        subject=subject,
        attribute=attribute,
        scope=ClaimScope(items=frozenset(), exhaustive=False),
        polarity="asserts",
        value=value,
        basis="assumption",
        evidence=(),
        rationale="Assumed for the test.",
    )


def _unknown(handle: str, subject: str, attribute: str) -> Claim:
    """A claim that the sources do not settle the attribute."""
    return _claim(handle, subject, attribute, UnknownValue(kind="unknown", note="?"))


def _region(handle: str, table: str, action: str, verdict: str) -> RegionJudgement:
    """A judgement of providing `action` over `table`, where `X-1` is delegated."""
    return RegionJudgement(
        id=handle,
        action=action,
        table=table,
        type="provided",
        cube=cube({"X-1": ["delegated"]}),
        parameter=None,
        timing=None,
        duration=None,
        verdict=verdict,
        vulnerabilities=("V-1",),
        scope_assumptions=(),
        rationale="Judged for the test.",
    )


def _need(handle: str, table: str, action: str) -> FunctionJudgement:
    return FunctionJudgement(
        id=handle,
        action=action,
        table=table,
        cube=cube({"X-1": ["delegated"]}),
        functions=("F-1",),
        verdict="not_needed",
        rationale="Judged for the test.",
    )


def _beside(snap: Snapshot) -> Snapshot:
    """`snap` with a second action `CA-2`, its table `CT-2` and a hazardous
    judgement `RJ-9` of it."""
    action = get(snap, "CA-1").model_copy(update={"id": "CA-2", "label": "send"})
    table = get(snap, "CT-1").model_copy(update={"id": "CT-2", "action": "CA-2"})
    return with_added(snap, action, table, _region("RJ-9", "CT-2", "CA-2", "hazardous"))


# The table, from the domains.


def test_a_domain_claim_added_later_runs_the_table_check_again(
    pay_snapshot_unknown_domain,
):
    reruns(
        checked(pay_snapshot_unknown_domain, TABLE),
        TABLE,
        _after(lambda snap: _claiming(snap, _unknown("n1", "X-4", "domain"))),
        rule=DOMAIN_UNKNOWN,
        keys=("CA-1",),
    )


def test_a_claim_about_another_variable_leaves_the_table_check_covered(
    pay_snapshot_unknown_domain,
):
    left_alone(
        checked(pay_snapshot_unknown_domain, TABLE),
        TABLE,
        _after(lambda snap: _claiming(snap, _unknown("n1", "X-3", "domain"))),
    )


# The judgements that contradict each other.


def _disputed(snap: Snapshot) -> Snapshot:
    return checked(_beside(h.open_rows(snap, "judge_providing")), CONTRADICTORY)


def test_editing_a_judgement_of_the_table_runs_the_contradiction_check_again(
    pay_snapshot_contradictory,
):
    reruns(
        _disputed(pay_snapshot_contradictory),
        CONTRADICTORY,
        _after(lambda snap: _editing(snap, "RJ-2", rationale="Judged again.")),
        rule=DISPUTED,
        keys=("CA-1",),
    )


def test_a_judgement_of_another_table_leaves_the_contradictions_of_a_table_alone(
    pay_snapshot_contradictory,
):
    snap = _disputed(pay_snapshot_contradictory)
    after = apply(snap, _adding(snap, _region("n1", "CT-2", "CA-2", "excluded")))
    assert statuses(after) == statuses(snap)
    assert due(after, CONTRADICTORY) == ("CA-2",)


def test_a_record_the_contradictions_do_not_read_leaves_the_check_covered(
    pay_snapshot_contradictory,
):
    left_alone(
        _disputed(pay_snapshot_contradictory),
        CONTRADICTORY,
        _after(lambda snap: _adding(snap, _loss())),
    )


def _loss() -> Loss:
    return Loss(id="n1", statement="A loss.", from_values=(), from_risks=())


# The conflicts of the cells.


def test_a_region_judged_for_another_table_runs_the_conflict_check_again(
    pay_snapshot_judged,
):
    reruns(
        checked(_beside(pay_snapshot_judged), CONFLICTS),
        CONFLICTS,
        _after(lambda snap: _adding(snap, _region("n1", "CT-2", "CA-2", "excluded"))),
        rule=CONTROL,
        keys=("CA-1", "CA-2"),
    )


def test_a_function_judged_for_another_table_runs_the_conflict_check_again(
    pay_snapshot_judged,
):
    reruns(
        checked(_beside(pay_snapshot_judged), CONFLICTS),
        CONFLICTS,
        _after(lambda snap: _adding(snap, _need("n1", "CT-2", "CA-2"))),
        rule=FUNCTIONAL,
        keys=("CA-1", "CA-2"),
    )


def test_a_record_the_conflicts_do_not_read_leaves_the_check_covered(
    pay_snapshot_judged,
):
    left_alone(
        checked(_beside(pay_snapshot_judged), CONFLICTS),
        CONFLICTS,
        _after(lambda snap: _adding(snap, _loss())),
    )


# The cells no region decides.


def test_a_region_judged_for_another_table_runs_the_unassessed_check_again(
    pay_snapshot_provided,
):
    reruns(
        checked(_beside(pay_snapshot_provided), UNASSESSED),
        UNASSESSED,
        _after(lambda snap: _adding(snap, _region("n1", "CT-2", "CA-2", "excluded"))),
        rule=UNASSESSED_CELLS,
        subjects=("CA-1", "CT-1"),
        keys=("CA-1", "CA-2"),
    )


def test_a_record_the_unassessed_cells_do_not_read_leaves_the_check_covered(
    pay_snapshot_provided,
):
    left_alone(
        checked(_beside(pay_snapshot_provided), UNASSESSED),
        UNASSESSED,
        _after(lambda snap: _adding(snap, _loss())),
    )


# What the controller knows.


def test_a_claim_added_to_a_pair_the_chain_reads_runs_the_knowledge_check_again(
    pay_snapshot_rendered,
):
    held, _ = reruns(
        checked(pay_snapshot_rendered, KNOWLEDGE),
        KNOWLEDGE,
        _after(lambda snap: _claiming(snap, _unknown("n1", "CF-1", "decision_rule"))),
        rule=UNDOCUMENTED,
        keys=THE_PAIRS,
    )
    assert len(held) == len(THE_PAIRS)


def test_a_claim_added_to_a_pair_no_chain_reads_leaves_the_knowledge_check_covered(
    pay_snapshot_rendered,
):
    domain = _claim("n1", "X-3", "domain", DomainValue(kind="domain"))
    left_alone(
        checked(pay_snapshot_rendered, KNOWLEDGE),
        KNOWLEDGE,
        _after(lambda snap: _claiming(snap, domain)),
    )


def test_a_decision_rule_claim_documents_the_rule_the_chain_asked_for(
    pay_snapshot_rendered,
):
    rule = _claim(
        "n1",
        "CF-1",
        "decision_rule",
        DecisionRuleValue(kind="decision_rule", outcome="issue"),
    )
    snap = checked(pay_snapshot_rendered, KNOWLEDGE)
    after = apply(snap, _claiming(snap, rule))
    assert due(after, KNOWLEDGE) == THE_PAIRS
    again = checked(after, KNOWLEDGE)
    assert [f.rule for f in again.findings if f.status == "open"] == [
        "context.freshness_undocumented"
    ] * len(THE_PAIRS)


# A run that finds a held finding again.


def _domain(handle: str, variable: str, *values: str) -> Claim:
    """A claim that the variable takes exactly these values."""
    scope = ClaimScope(items=frozenset(values), exhaustive=True)
    return _claim(handle, variable, "domain", DomainValue(kind="domain")).model_copy(
        update={"scope": scope}
    )


def test_conflicts_still_held_are_reported_once(pay_snapshot_judged):
    reported_once(
        checked(_beside(pay_snapshot_judged), CONFLICTS),
        CONFLICTS,
        _after(lambda snap: _adding(snap, _need("n1", "CT-2", "CA-2"))),
        rule=CONTROL,
        keys=("CA-1", "CA-2"),
    )


def test_knowledge_findings_still_held_are_reported_once(pay_snapshot_rendered):
    clash = record_conflicts(
        with_added(
            pay_snapshot_rendered,
            _domain("CL-91", "X-3", "a"),
            _domain("CL-92", "X-3", *"bcdef"),
        )
    )
    entry = ResolutionEntry(
        conflict="CCF-1",
        bundle_sha256="0" * 64,
        claims=(("CL-91", 0), ("CL-92", 0)),
        outcome="keep",
        keep=("CL-92",),
        reason="The wide domain stands.",
    )
    reported_once(
        checked(clash, KNOWLEDGE),
        KNOWLEDGE,
        lambda snap: resolve(snap, (entry,), "Ada", "0" * 64),
        rule=UNDOCUMENTED,
        keys=THE_PAIRS,
    )
