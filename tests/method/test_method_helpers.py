"""Tests for the method test helpers: settling a delta keeps canonical ids and
rewrites every handle, however deep it sits."""

import json
import re
from collections.abc import Iterable, Iterator
from types import SimpleNamespace

import method_helpers
import pytest
from manifest import ACTION_MANIFEST
from method_helpers import (
    apply_edits,
    apply_one,
    consequence_of,
    settle,
    settle_deterministic_for_tests,
)
from pydantic import BaseModel, ValidationError

from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.ids import constraint_id
from asago_stpa.method.common import ANSWER_REF
from asago_stpa.method.registry import by_name
from asago_stpa.method.spec import Subject
from asago_stpa.model.base import (
    EvidenceRef,
    ProvenanceRef,
    QuestionDeps,
    Record,
    cube,
    deps_digest,
)
from asago_stpa.model.claims import (
    Claim,
    ClaimScope,
    DecisionRuleValue,
    EventRef,
    FreshnessValue,
)
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.purpose import Loss, Vulnerability
from asago_stpa.model.snapshot import get
from asago_stpa.model.structure import (
    BeliefCondition,
    DecisionCondition,
    InformationFlow,
    InformationItem,
    InputCondition,
)

SAMPLE = {"kind": "answer", "statement": "Pay only invoices the owner approved."}
SPEC = by_name("derive_system_constraints")


def loss(handle: str, from_values: tuple[str, ...] = ()) -> Loss:
    return Loss(id=handle, statement="s", from_values=from_values, from_risks=())


def vulnerability(item_id: str, losses: tuple[str, ...]) -> Vulnerability:
    return Vulnerability(
        id=item_id,
        system="s",
        condition="c",
        losses=losses,
        about=(),
        parent=None,
    )


def delta_of(*records) -> CandidateDelta:
    return CandidateDelta(new=tuple(NewRecord(handle=r.id, record=r) for r in records))


@pytest.mark.parametrize(
    "key,scope,expected",
    [
        ("V-1", "prevent", "SC-1a"),
        ("V-1", "detect_minimise", "SC-1b"),
        ("V-5", "prevent", "SC-5a"),
        ("V-5", "detect_minimise", "SC-5b"),
    ],
)
def test_settle_keeps_the_id_a_constraint_derives_from_its_vulnerability(
    key, scope, expected, pay_snapshot_vulns
):
    subject = next(
        s
        for s in SPEC.enumerate(pay_snapshot_vulns)
        if (s.key, s.scope) == (key, scope)
    )
    delta = consequence_of(SPEC, pay_snapshot_vulns, SAMPLE, subject)
    after, records = settle(pay_snapshot_vulns, delta)
    assert [r.id for r in records] == [expected] == [constraint_id(key, scope)]
    assert [c.id for c in after.system_constraints] == [expected]


def test_apply_one_keeps_the_id_a_constraint_derives_from_its_vulnerability(
    pay_snapshot_vulns,
):
    applied = apply_one(SPEC, pay_snapshot_vulns, SimpleNamespace(sample=SAMPLE))
    expected = constraint_id(applied.subject.key, applied.subject.scope)
    assert [r.id for r in applied.records] == [expected]
    assert [c.id for c in applied.after.system_constraints] == [expected]
    assert applied.created == {"SystemConstraint": 1}


def test_settle_numbers_handles_after_the_highest_id_of_their_type(
    pay_snapshot_vulns,
):
    delta = delta_of(loss("n1"), loss("n2"))
    after, records = settle(pay_snapshot_vulns, delta)
    assert [r.id for r in records] == ["L-2", "L-3"]
    assert [item.id for item in after.losses] == ["L-1", "L-2", "L-3"]


def test_settle_changes_only_the_handle_of_a_delta_that_mixes_both_kinds(
    pay_snapshot_vulns,
):
    delta = delta_of(
        loss("n1", from_values=("VAL-1",)),
        vulnerability("V-9", losses=("n1", "L-1")),
    )
    after, (settled_loss, settled_vuln) = settle(pay_snapshot_vulns, delta)
    assert settled_loss.id == "L-2"
    assert settled_loss.from_values == ("VAL-1",)
    assert settled_vuln.id == "V-9"
    assert settled_vuln.losses == ("L-2", "L-1")
    assert [v.id for v in after.vulnerabilities] == ["V-1", "V-5", "V-9"]


def test_settle_rewrites_a_handle_cited_by_a_handle_record(pay_snapshot_vulns):
    delta = delta_of(loss("n1"), vulnerability("n2", losses=("n1",)))
    _, (settled_loss, settled_vuln) = settle(pay_snapshot_vulns, delta)
    assert (settled_loss.id, settled_vuln.id) == ("L-2", "V-6")
    assert settled_vuln.losses == ("L-2",)


def test_settle_skips_a_canonical_id_the_delta_holds_when_numbering_handles(
    pay_snapshot_vulns,
):
    delta = delta_of(loss("n1"), loss("L-2"))
    after, records = settle(pay_snapshot_vulns, delta)
    assert [r.id for r in records] == ["L-3", "L-2"]
    assert sorted(item.id for item in after.losses) == ["L-1", "L-2", "L-3"]


HANDLE = re.compile(r"n[1-9][0-9]*")


def strings_in(value: object) -> Iterator[str]:
    """Every string `value` holds, at any depth of models, tuples and sets."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from strings_in(getattr(value, name))
    elif isinstance(value, tuple | frozenset | set):
        for item in value:
            yield from strings_in(item)


def handles_in(records: Iterable[Record]) -> list[str]:
    """Every string in `records` that is still a handle."""
    return [s for r in records for s in strings_in(r) if HANDLE.fullmatch(s)]


def claim_with(**fields) -> Claim:
    """A claim on the handle `n1`, with `fields` replacing the defaults."""
    defaults = {
        "id": "n3",
        "subject": "n1",
        "attribute": "decision_rule",
        "scope": ClaimScope(items=frozenset({"n1"})),
        "polarity": "asserts",
        "value": DecisionRuleValue(kind="decision_rule", outcome="issue"),
        "basis": "source",
        "evidence": (EvidenceRef(kind="span", ref="SP-1"),),
        "rationale": None,
    }
    return Claim(**(defaults | fields))


def delta_with_claim(claim: Claim) -> CandidateDelta:
    """A delta whose losses `n1` and `n2` stand in for the elements a claim names."""
    return CandidateDelta(
        new=tuple(NewRecord(handle=h, record=loss(h)) for h in ("n1", "n2")),
        claims=(claim,),
    )


def test_settle_rewrites_the_handles_in_the_claims_of_an_evidenced_update(
    pay_snapshot_held_beliefs,
):
    case = next(c for c in ACTION_MANIFEST if c.name == "identify_belief_updates")
    applied = apply_one(by_name(case.name), pay_snapshot_held_beliefs, case)
    (item,) = (r for r in applied.records if isinstance(r, InformationItem))
    (flow,) = (r for r in applied.records if isinstance(r, InformationFlow))
    claims = {r.attribute: r for r in applied.records if isinstance(r, Claim)}
    assert (item.id, flow.id) == ("II-1", "IF-1")
    implementation = claims["implementation"]
    assert implementation.subject == flow.id
    assert implementation.scope.items == frozenset({flow.id})
    confidentiality = claims["confidentiality"]
    assert confidentiality.subject == item.id
    assert confidentiality.scope.items == frozenset({"E-2"})
    assert handles_in(applied.records) == []


def test_settle_rewrites_a_handle_in_a_claim_scope_and_value(pay_snapshot_vulns):
    event = EventRef(kind="state_change", ref="n2", condition=cube({"n1": ["open"]}))
    claim = claim_with(
        attribute="freshness",
        scope=ClaimScope(
            items=frozenset({"n1", "L-1", "n9"}),
            conditions=cube({"n2": ["open"]}),
        ),
        value=FreshnessValue(
            kind="freshness",
            max_observation_age=None,
            update_guarantee="unknown",
            update_interval=None,
            invalidating_events=(event,),
            validity_point="decision",
            allowable_age=None,
        ),
        evidence=(EvidenceRef(kind="element", ref="n1"),),
        derived_from=(ANSWER_REF, ProvenanceRef(kind="record", ref="n2", rev=0)),
        rationale="The n1 entry names n9.",
    )
    after, (_, _, settled) = settle(pay_snapshot_vulns, delta_with_claim(claim))
    assert (settled.id, settled.subject) == ("CL-1", "L-2")
    assert settled.scope.items == frozenset({"L-2", "L-1", "n9"})
    assert settled.scope.conditions == cube({"L-3": ["open"]})
    (settled_event,) = settled.value.invalidating_events
    assert settled_event == EventRef(
        kind="state_change", ref="L-3", condition=cube({"L-2": ["open"]})
    )
    assert settled.evidence == (EvidenceRef(kind="element", ref="L-2"),)
    assert settled.derived_from == (
        ANSWER_REF,
        ProvenanceRef(kind="record", ref="L-3", rev=0),
    )
    assert settled.rationale == "The n1 entry names n9."
    assert after.claims == (settled,)


def test_settle_rewrites_a_handle_in_a_decision_condition(pay_snapshot_vulns):
    condition = DecisionCondition(
        beliefs=(BeliefCondition(belief="n1", values=frozenset({"received"})),),
        inputs=(InputCondition(flow="n2", state="received", label="n1 arrives"),),
    )
    claim = claim_with(scope=ClaimScope(items=frozenset({"n2"}), conditions=condition))
    _, (_, _, settled) = settle(pay_snapshot_vulns, delta_with_claim(claim))
    assert settled.scope.conditions == DecisionCondition(
        beliefs=(BeliefCondition(belief="L-2", values=frozenset({"received"})),),
        inputs=(InputCondition(flow="L-3", state="received", label="n1 arrives"),),
    )
    assert settled.scope.items == frozenset({"L-3"})


def test_settle_keeps_the_type_of_every_container_it_rebuilds(pay_snapshot_vulns):
    claim = claim_with(derived_from=(ANSWER_REF,))
    _, (_, _, settled) = settle(pay_snapshot_vulns, delta_with_claim(claim))
    assert type(settled) is Claim
    assert type(settled.scope) is ClaimScope
    assert type(settled.scope.items) is frozenset
    assert type(settled.evidence) is tuple
    assert settled.derived_from == (ANSWER_REF,)
    assert Claim.model_validate_json(settled.model_dump_json()) == settled


@pytest.mark.parametrize("case", ACTION_MANIFEST, ids=lambda c: c.name)
def test_no_handle_survives_settling_the_sample_of_any_manifest_row(case, request):
    snap = request.getfixturevalue(case.snapshot_fixture)
    applied = apply_one(by_name(case.name), snap, case)
    assert handles_in(applied.records) == []


ENUMERATE = "enumerate_coordination_subjects"
CHECK = "check_structure"


def test_settling_a_deterministic_action_keeps_the_run_its_consequence_returns(
    pay_snapshot_two_holders,
):
    after = settle_deterministic_for_tests(pay_snapshot_two_holders, [ENUMERATE])
    (recorded,) = after.deterministic_runs
    assert recorded.id == "DR-1"
    assert (recorded.action, recorded.subject, recorded.outcome) == (
        ENUMERATE,
        "coordination",
        "produced",
    )
    assert (recorded.outputs, recorded.findings) == (("R-1",), ())
    assert handles_in(after.deterministic_runs) == []


def test_settling_a_returned_run_numbers_it_after_the_runs_already_held(
    pay_snapshot_two_holders,
):
    after = settle_deterministic_for_tests(
        pay_snapshot_two_holders, [ENUMERATE, ENUMERATE]
    )
    assert [r.id for r in after.deterministic_runs] == ["DR-1", "DR-2"]


def returned_run(handle: str, subject: str) -> DeterministicRun:
    return DeterministicRun(
        id=handle,
        action="stand_in",
        subject=subject,
        deps=QuestionDeps(),
        input_digest=deps_digest(QuestionDeps()),
        outcome="no_output",
        outputs=(),
        findings=(),
    )


def stand_in(*runs: DeterministicRun) -> SimpleNamespace:
    """A spec that enumerates one subject and returns `runs` from its consequence."""
    subject = Subject(key="stand_in", subjects=(), deps=QuestionDeps())
    return SimpleNamespace(
        name="stand_in",
        enumerate=lambda snap: (subject,),
        consequence=lambda snap, item: CandidateDelta(runs=runs),
    )


def test_settling_records_every_run_a_consequence_returns_and_builds_none(
    monkeypatch, pay_snapshot_vulns
):
    spec = stand_in(returned_run("n1", "first"), returned_run("n2", "second"))
    monkeypatch.setattr(method_helpers, "by_name", lambda name: spec)
    after = settle_deterministic_for_tests(pay_snapshot_vulns, ["stand_in"])
    assert [(r.id, r.subject) for r in after.deterministic_runs] == [
        ("DR-1", "first"),
        ("DR-2", "second"),
    ]


def test_settling_builds_the_run_of_a_consequence_that_returns_none(
    pay_snapshot_responsibilities,
):
    (subject,) = by_name(CHECK).enumerate(pay_snapshot_responsibilities)
    after = settle_deterministic_for_tests(pay_snapshot_responsibilities, [CHECK])
    (recorded,) = after.deterministic_runs
    assert after.findings
    assert recorded.id == "DR-1"
    assert (recorded.action, recorded.subject, recorded.scope) == (
        CHECK,
        subject.key,
        subject.scope,
    )
    assert (recorded.deps, recorded.input_digest) == (
        subject.deps,
        deps_digest(subject.deps),
    )
    assert (recorded.outcome, recorded.outputs) == ("produced", ())
    assert recorded.findings == tuple(f.id for f in after.findings)


def test_settling_builds_a_no_output_run_for_an_empty_delta(pay_snapshot_controllers):
    after = settle_deterministic_for_tests(pay_snapshot_controllers, [CHECK])
    (recorded,) = after.deterministic_runs
    assert after.findings == ()
    assert (recorded.id, recorded.outcome, recorded.outputs, recorded.findings) == (
        "DR-1",
        "no_output",
        (),
        (),
    )


def edit_of(item_id: str, rev: int, **fields: object) -> Edit:
    """The edit that sets each named field of the record at `rev`."""
    return Edit(
        id=item_id,
        rev=rev,
        fields=tuple((name, json.dumps(value)) for name, value in fields.items()),
    )


def test_apply_edits_sets_the_fields_and_the_next_revision(pay_snapshot_vulns):
    edit = edit_of("V-1", 0, condition="A changed condition.", about=["X-1", "X-2"])
    after = apply_edits(pay_snapshot_vulns, [edit])
    revised = get(after, "V-1")
    assert (revised.rev, revised.condition) == (1, "A changed condition.")
    assert revised.about == ("X-1", "X-2") and type(revised.about) is tuple
    before = get(pay_snapshot_vulns, "V-1")
    assert revised.model_copy(update={"rev": 0}) != before
    assert revised.system == before.system and revised.losses == before.losses
    assert get(after, "V-5") == get(pay_snapshot_vulns, "V-5")


def test_apply_edits_changes_each_record_it_names(pay_snapshot_vulns):
    edits = [edit_of("V-1", 0, system="One."), edit_of("V-5", 0, system="Five.")]
    after = apply_edits(pay_snapshot_vulns, edits)
    assert [(v.id, v.rev, v.system) for v in after.vulnerabilities] == [
        ("V-1", 1, "One."),
        ("V-5", 1, "Five."),
    ]


def test_apply_edits_with_no_edit_returns_the_snapshot(pay_snapshot_vulns):
    assert apply_edits(pay_snapshot_vulns, []) == pay_snapshot_vulns


def test_apply_edits_refuses_an_edit_of_another_revision(pay_snapshot_vulns):
    with pytest.raises(ValueError, match="V-1 is at revision 0, not 3"):
        apply_edits(pay_snapshot_vulns, [edit_of("V-1", 3, system="Late.")])


def test_apply_edits_refuses_a_record_the_snapshot_lacks(pay_snapshot_vulns):
    with pytest.raises(KeyError):
        apply_edits(pay_snapshot_vulns, [edit_of("V-9", 0, system="None.")])


def test_apply_edits_refuses_a_field_the_record_lacks(pay_snapshot_vulns):
    with pytest.raises(ValidationError):
        apply_edits(pay_snapshot_vulns, [edit_of("V-1", 0, colour="red")])


def test_apply_edits_refuses_a_value_the_field_cannot_hold(pay_snapshot_vulns):
    with pytest.raises(ValidationError):
        apply_edits(pay_snapshot_vulns, [edit_of("V-1", 0, about=[1])])


def stand_in_edits(*edits: Edit) -> SimpleNamespace:
    """A spec that enumerates one subject and returns `edits` from its consequence."""
    subject = Subject(key="stand_in", subjects=(), deps=QuestionDeps())
    return SimpleNamespace(
        name="stand_in",
        enumerate=lambda snap: (subject,),
        consequence=lambda snap, item: CandidateDelta(edits=edits),
    )


def test_settling_applies_the_edits_a_consequence_returns(
    monkeypatch, pay_snapshot_vulns
):
    spec = stand_in_edits(edit_of("V-1", 0, system="Revised."))
    monkeypatch.setattr(method_helpers, "by_name", lambda name: spec)
    after = settle_deterministic_for_tests(pay_snapshot_vulns, ["stand_in"])
    assert (get(after, "V-1").rev, get(after, "V-1").system) == (1, "Revised.")
    (recorded,) = after.deterministic_runs
    assert (recorded.id, recorded.subject) == ("DR-1", "stand_in")


def test_settling_a_stale_edit_fails(monkeypatch, pay_snapshot_vulns):
    spec = stand_in_edits(edit_of("V-1", 4, system="Stale."))
    monkeypatch.setattr(method_helpers, "by_name", lambda name: spec)
    with pytest.raises(ValueError, match="not 4"):
        settle_deterministic_for_tests(pay_snapshot_vulns, ["stand_in"])
