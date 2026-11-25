"""Tests that a check runs again whenever a change makes its findings stale.

Each test makes the findings through the engine (`run_deterministic` and
`apply`), applies one change that names something a finding read while the cause
of the finding stays, and shows three things: the finding is stale, the check is
due again (`_unrun` lists its subject), and the next run reports the cause as a
fresh open finding. A change that names nothing a finding or its subject read
leaves both alone.
"""

import json

from ledger import ledger_helpers as h
from rerun_helpers import (
    checked,
    due,
    left_alone,
    open_findings,
    reported_once,
    reruns,
    standing,
    statuses,
)

from asago_stpa.core import apply, record_conflicts
from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.ids import next_ids
from asago_stpa.method.define_purpose import HIERARCHY_KEY, TRACING_KEY
from asago_stpa.method.identify_loss_scenarios import GROUNDING_KEY
from asago_stpa.method.structure_review import REVISIONS_KEY, STRUCTURE_KEY
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.claims import AccessValue, Claim, ClaimScope, DomainValue
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.purpose import Loss, RiskDisposition
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.resolve import ResolutionEntry, resolve

STRUCTURE = "check_structure"
TRACING = "check_risk_loss_tracing"
HIERARCHY = "check_variable_hierarchy"
GROUNDING = "check_scenario_grounding"
REVISIONS = "apply_structure_revisions"
REVIEW = "review_control_structure"
CLAIM_CONFLICTS = "check_claim_conflicts"

DANGLING = "structure.dangling_reference"
UNALLOCATED = "structure.responsibility_unallocated"
UNTRACED = "risks.untraced"
CAPPED = "structure.cap_reached"
UNGROUNDED = "scenarios.ungrounded"
CONFLICTING = "claims.conflicting"

SHA = "0" * 64


# Builders.


def _revised(snap, item_id, **update):
    item = get(snap, item_id)
    return with_replaced(snap, item.model_copy(update={"rev": item.rev + 1, **update}))


def _adding(snap, *records):
    """The delta that adds `records`, whose ids are their handles."""
    return CandidateDelta(
        base_rev=snap.rev,
        new=tuple(NewRecord(handle=r.id, record=r) for r in records),
    )


def _editing(snap, item_id, **fields):
    """The delta that sets `fields` of a record at the revision it holds."""
    edit = Edit(
        id=item_id,
        rev=get(snap, item_id).rev,
        fields=tuple((name, json.dumps(value)) for name, value in fields.items()),
    )
    return CandidateDelta(base_rev=snap.rev, edits=(edit,))


def _claiming(snap, *claims):
    return CandidateDelta(base_rev=snap.rev, claims=claims)


def _loss(handle):
    return Loss(id=handle, statement="A loss.", from_values=(), from_risks=())


def _disposition(handle, risk, status="expressed"):
    return RiskDisposition(
        id=handle, risk=risk, status=status, losses=(), reason="Checked."
    )


def _claim(handle, subject, attribute, value, *items, polarity="asserts"):
    return Claim(
        id=handle,
        subject=subject,
        attribute=attribute,
        scope=ClaimScope(items=frozenset(items), exhaustive=attribute == "domain"),
        polarity=polarity,
        value=value,
        basis="assumption",
        evidence=(),
        rationale="Assumed for the test.",
    )


def _domain_claim(handle, variable, *values):
    return _claim(handle, variable, "domain", DomainValue(kind="domain"), *values)


def _access_claim(handle, locus, polarity="asserts"):
    value = AccessValue(kind="access", actor="A-1")
    return _claim(handle, locus, "access", value, "A-1:inject", polarity=polarity)


def _after(delta_of):
    """The change that applies the delta `delta_of` makes from the snapshot."""
    return lambda snap: apply(snap, delta_of(snap))


# The control structure.


def _dangling_loss():
    """`V-1` names the loss `L-999`, which no table holds; checked, the
    reference is dangling."""
    return checked(_revised(h.bundle(), "V-1", losses=("L-999",)), STRUCTURE)


def test_a_loss_added_while_a_reference_to_a_loss_dangles_runs_the_check_again():
    reruns(
        _dangling_loss(),
        STRUCTURE,
        _after(lambda snap: _adding(snap, _loss("n1"))),
        rule=DANGLING,
        subjects=("V-1",),
        keys=(STRUCTURE_KEY,),
    )


def test_editing_the_holder_of_a_dangling_reference_runs_the_check_again():
    reruns(
        _dangling_loss(),
        STRUCTURE,
        _after(lambda snap: _editing(snap, "V-1", condition="Pays without a check.")),
        rule=DANGLING,
        subjects=("V-1",),
        keys=(STRUCTURE_KEY,),
    )


def test_the_run_of_another_check_leaves_the_structure_check_covered():
    left_alone(_dangling_loss(), STRUCTURE, lambda snap: checked(snap, TRACING))


def test_an_unallocated_responsibility_runs_the_check_again_once_edited():
    reruns(
        checked(h.bundle(), STRUCTURE),
        STRUCTURE,
        _after(lambda snap: _editing(snap, "R-2", statement="Pay approved invoices.")),
        rule=UNALLOCATED,
        subjects=("R-2",),
        keys=(STRUCTURE_KEY,),
    )


# The risks and the losses.


def _untraced():
    """The payments bundle with a loss that names no value and no risk, checked."""
    return checked(with_added(h.bundle(), _loss("L-2")), TRACING)


def test_a_disposition_that_leaves_a_risk_unsettled_runs_the_check_again():
    reruns(
        _untraced(),
        TRACING,
        _after(lambda snap: _adding(snap, _disposition("n1", "R2", "unresolved"))),
        rule=UNTRACED,
        about="risk R2",
        keys=(TRACING_KEY,),
    )


def test_editing_a_loss_that_names_no_source_runs_the_check_again():
    reruns(
        _untraced(),
        TRACING,
        _after(lambda snap: _editing(snap, "L-2", statement="Another loss.")),
        rule=UNTRACED,
        subjects=("L-2",),
        keys=(TRACING_KEY,),
    )


def test_a_claim_leaves_the_tracing_check_covered():
    left_alone(
        _untraced(),
        TRACING,
        _after(lambda snap: _claiming(snap, _access_claim("n1", "IF-1"))),
    )


# The variable hierarchy.


def _conflicting_domains():
    """`X-4` has two domain claims that clash: one value against five."""
    narrow = _domain_claim("CL-1", "X-4", "a")
    wide = _domain_claim("CL-2", "X-4", *"bcdef")
    return record_conflicts(with_added(h.bundle(), narrow, wide))


def _keeping_the_wide_domain(snap):
    entry = ResolutionEntry(
        conflict="CCF-1",
        bundle_sha256=SHA,
        claims=(("CL-1", 0), ("CL-2", 0)),
        outcome="keep",
        keep=("CL-2",),
        reason="The wide domain stands.",
    )
    return resolve(snap, (entry,), "Ada", SHA)


def test_a_resolution_that_keeps_the_domain_out_of_bounds_runs_the_check_again():
    ((held,), (fresh,)) = reruns(
        checked(_conflicting_domains(), HIERARCHY),
        HIERARCHY,
        _keeping_the_wide_domain,
        rule=CAPPED,
        subjects=("X-4",),
        keys=(HIERARCHY_KEY,),
    )
    assert "6 domain values" in held.message
    assert "5 domain values" in fresh.message


def test_a_domain_claim_added_later_runs_the_hierarchy_check_again():
    snap = checked(with_added(h.bundle(), _domain_claim("CL-1", "X-4", "a")), HIERARCHY)
    reruns(
        snap,
        HIERARCHY,
        _after(lambda s: _claiming(s, _domain_claim("n1", "X-4", "a"))),
        rule=CAPPED,
        subjects=("X-4",),
        keys=(HIERARCHY_KEY,),
    )


def test_a_claim_about_no_domain_leaves_the_hierarchy_check_covered():
    snap = checked(with_added(h.bundle(), _domain_claim("CL-1", "X-4", "a")), HIERARCHY)
    left_alone(
        snap, HIERARCHY, _after(lambda s: _claiming(s, _access_claim("n1", "IF-1")))
    )


# The grounding of the scenarios.


def _beliefless_factor():
    """`FAC-3` sits on the next belief id, which no belief holds; checked, the
    factor is ungrounded."""
    snap = h.bundle()
    (missing,) = next_ids((b.id for b in snap.beliefs), "B", 1)
    return checked(_revised(snap, "FAC-3", locus=missing), GROUNDING)


def test_editing_a_record_of_the_table_that_lacks_the_locus_runs_the_check_again():
    reruns(
        _beliefless_factor(),
        GROUNDING,
        _after(lambda snap: _editing(snap, "B-1", basis="inference")),
        rule=UNGROUNDED,
        subjects=("FAC-3",),
        keys=(GROUNDING_KEY,),
    )


def _clashing_access():
    """`FAC-1` uses what an access claim on `IF-2` grants and denies at once,
    and what no claim covers; checked, the factor is ungrounded."""
    snap = h.bundle()
    uses = snap.adversary_assumptions[0].uses
    snap = _revised(
        snap,
        "ADV-1",
        uses=uses.model_copy(update={"verbs": frozenset({"inject", "read"})}),
        supported_by=("CL-1", "CL-2"),
    )
    snap = with_added(
        snap, _access_claim("CL-1", "IF-2"), _access_claim("CL-2", "IF-2", "denies")
    )
    return checked(record_conflicts(snap), GROUNDING)


def test_a_resolution_of_the_access_claims_runs_the_grounding_check_again():
    entry = ResolutionEntry(
        conflict="CCF-1",
        bundle_sha256=SHA,
        claims=(("CL-1", 0), ("CL-2", 0)),
        outcome="keep",
        keep=("CL-2",),
        reason="The channel is closed.",
    )
    ((held,), (fresh,)) = reruns(
        _clashing_access(),
        GROUNDING,
        lambda snap: resolve(snap, (entry,), "Ada", SHA),
        rule=UNGROUNDED,
        subjects=("FAC-1",),
        keys=(GROUNDING_KEY,),
    )
    assert "uses A-1:read," in held.message
    assert "uses A-1:inject, A-1:read," in fresh.message


def test_an_edit_of_a_record_no_grounding_finding_reads_leaves_the_check_covered():
    left_alone(
        _beliefless_factor(),
        GROUNDING,
        _after(lambda snap: _editing(snap, "L-1", statement="Another loss.")),
    )


# The edits of a review.


def _reviewed(snap: Snapshot, element: str, read: tuple[tuple[str, int], ...] = ()):
    """`snap` with a review answer that asks to rename `element` after it read the
    revisions `read`, and the snapshot after the check of the revisions blocked it.
    The answer is made by hand: the compiler of a reply refuses an element that no
    revisable record holds."""
    edit = {"element": element, "field": "name", "value": "Another name."}
    tip = {"tip": "no_vague_labels", "ok": False, "edits": [edit], "note": ""}
    answer = Answer(
        id="ANS-1",
        question=QuestionKey(action=REVIEW, subject="control_structure"),
        request_id="req-1",
        content_digest="digest-1",
        payload_json=json.dumps({"kind": "answer", "tips": [tip]}),
        premises=QuestionDeps(records=read),
    )
    return checked(with_added(snap, answer), REVISIONS)


def test_a_record_added_to_the_table_of_a_vanished_element_runs_the_check_again():
    snap = _reviewed(h.bundle(), "V-9")
    vulnerability = get(snap, "V-1").model_copy(update={"id": "n1", "rev": 0})
    reruns(
        snap,
        REVISIONS,
        _after(lambda s: _adding(s, vulnerability)),
        rule=DANGLING,
        subjects=("V-9",),
        keys=(REVISIONS_KEY,),
    )


def test_editing_an_element_a_review_read_at_another_revision_runs_the_check_again():
    snap = _reviewed(h.bundle(), "V-1", read=(("V-1", 5),))
    reruns(
        snap,
        REVISIONS,
        _after(lambda s: _editing(s, "V-1", condition="Pays without a check.")),
        rule=DANGLING,
        subjects=("V-1",),
        keys=(REVISIONS_KEY,),
    )


def test_a_record_of_another_table_leaves_the_check_of_the_revisions_covered():
    left_alone(
        _reviewed(h.bundle(), "V-9"),
        REVISIONS,
        _after(lambda snap: _adding(snap, _loss("n1"))),
    )


# The conflicts of the claims.


def _unrecorded_conflict():
    """`X-4` has two domain claims that clash and no record of it, as if a step
    added the claims without `apply`; checked, the conflict is recorded."""
    narrow = _domain_claim("CL-1", "X-4", "a")
    wide = _domain_claim("CL-2", "X-4", *"bcdef")
    return checked(with_added(h.bundle(), narrow, wide), CLAIM_CONFLICTS)


def test_a_claim_added_to_a_clashing_pair_runs_the_conflict_check_again():
    snap = _unrecorded_conflict()
    (held,) = open_findings(snap, CONFLICTING, ("X-4",))
    after = apply(snap, _claiming(snap, _domain_claim("n1", "X-4", "g")))
    assert statuses(after)[held.id] == "stale"
    assert due(after, CLAIM_CONFLICTS) == ("X-4|domain",)


def test_a_claim_on_another_pair_leaves_the_conflict_check_covered():
    snap = _unrecorded_conflict()
    (held,) = open_findings(snap, CONFLICTING, ("X-4",))
    after = apply(snap, _claiming(snap, _access_claim("n1", "IF-1")))
    assert statuses(after)[held.id] == "open"
    assert due(after, CLAIM_CONFLICTS) == ("IF-1|access",)


def _conflicting_beside_another_finding():
    """`_unrecorded_conflict` and an open finding that no claim change touches."""
    other = Finding(
        id="FND-9",
        rule="inputs.risk_incomplete",
        kind="coverage_gap",
        severity="warning",
        subjects=(),
        dependencies=QuestionDeps(collections=(("risk_dispositions", "x"),)),
        status="open",
        message="A risk is incomplete.",
    )
    return with_added(_unrecorded_conflict(), other)


def test_a_conflict_that_remains_is_reported_once_after_its_finding_goes_stale():
    snap = _conflicting_beside_another_finding()
    held, fresh = reruns(
        snap,
        CLAIM_CONFLICTS,
        _after(lambda s: _claiming(s, _domain_claim("n1", "X-4", "g"))),
        rule=CONFLICTING,
        subjects=("X-4",),
        keys=("X-4|domain",),
    )
    (new,) = fresh
    assert [f.id for f in held] != [new.id]
    assert "CCF-1" in held[0].message and "CCF-1" not in new.message
    again = checked(
        apply(snap, _claiming(snap, _domain_claim("n1", "X-4", "g"))), CLAIM_CONFLICTS
    )
    assert [f.subjects for f in again.findings if f.status == "open"] == [
        (),
        ("X-4",),
    ]
    assert statuses(again)["FND-9"] == "open"


def test_an_unrelated_finding_stays_open_while_the_conflict_goes_stale_and_returns():
    snap = _conflicting_beside_another_finding()
    after = apply(snap, _claiming(snap, _domain_claim("n1", "X-4", "g")))
    assert statuses(after)["FND-9"] == "open"
    assert statuses(checked(after, CLAIM_CONFLICTS))["FND-9"] == "open"


def test_a_check_that_runs_again_on_the_same_conflict_reports_it_once():
    snap = _conflicting_beside_another_finding()
    again = checked(snap, CLAIM_CONFLICTS)
    assert standing(again) == standing(snap)
    assert len(open_findings(again, CONFLICTING, ("X-4",))) == 1
    assert checked(again, CLAIM_CONFLICTS).findings == snap.findings


# A run that finds a held finding again.


def test_structure_findings_still_held_are_reported_once():
    reported_once(
        _dangling_loss(),
        STRUCTURE,
        _after(lambda snap: _adding(snap, _disposition("n1", "R2"))),
        rule=DANGLING,
        subjects=("V-1",),
        keys=(STRUCTURE_KEY,),
    )


def test_tracing_findings_still_held_are_reported_once():
    reported_once(
        _untraced(),
        TRACING,
        _after(lambda snap: _editing(snap, "L-1", statement="Another loss.")),
        rule=UNTRACED,
        subjects=("L-2",),
        keys=(TRACING_KEY,),
    )


def test_hierarchy_findings_still_held_are_reported_once():
    snap = checked(with_added(h.bundle(), _domain_claim("CL-1", "X-4", "a")), HIERARCHY)
    reported_once(
        snap,
        HIERARCHY,
        _after(lambda s: _claiming(s, _domain_claim("n1", "X-3", "a", "b"))),
        rule=CAPPED,
        subjects=("X-4",),
        keys=(HIERARCHY_KEY,),
    )


def test_grounding_findings_still_held_are_reported_once():
    reported_once(
        _beliefless_factor(),
        GROUNDING,
        _after(lambda snap: _claiming(snap, _domain_claim("n1", "X-4", "a", "b"))),
        rule=UNGROUNDED,
        subjects=("FAC-3",),
        keys=(GROUNDING_KEY,),
    )


def test_revision_findings_still_held_are_reported_once():
    reported_once(
        _reviewed(h.bundle(), "V-9"),
        REVISIONS,
        _after(lambda snap: _editing(snap, "E-1", name="Another name.")),
        rule=DANGLING,
        subjects=("V-9",),
        keys=(REVISIONS_KEY,),
    )
