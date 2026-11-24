"""Tests for the method test helpers: settling a delta keeps canonical ids."""

from types import SimpleNamespace

import pytest
from method_helpers import apply_one, consequence_of, settle

from asago_stpa.delta import CandidateDelta, NewRecord
from asago_stpa.ids import constraint_id
from asago_stpa.method.registry import by_name
from asago_stpa.model.purpose import Loss, Vulnerability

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
