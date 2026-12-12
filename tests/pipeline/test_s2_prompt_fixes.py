"""A constraint without a linked vulnerability, a pair that shares one, and an
entity marked outside the boundary."""

from helpers import FakeAcquirer
from s2_helpers import replies, run2
from s5_helpers import frozen_snapshot

from asago_stpa.model.snapshot import get
from asago_stpa.pipeline.prompts import s2
from asago_stpa.pipeline.validators.s5 import untrusted_flows

SNAP = run2(FakeAcquirer(replies())).snapshot


def test_a_constraint_with_no_vulnerability_prints_no_addresses_clause():
    first, *rest = SNAP.system_constraints
    bare = first.model_copy(update={"vulnerabilities": ()})
    snap = SNAP.model_copy(update={"system_constraints": (bare, *rest)})
    line = next(
        x for x in s2.render_purpose(snap).splitlines() if x.startswith(bare.id)
    )
    assert "addresses" not in line and line.endswith(bare.statement)


def test_neighbours_that_answer_the_same_vulnerability_print_its_condition_once():
    text = s2.render_purpose(SNAP)
    pairs = [
        (a, b)
        for a, b in zip(
            SNAP.system_constraints, SNAP.system_constraints[1:], strict=False
        )
        if a.vulnerabilities == b.vulnerabilities
    ]
    assert pairs and "[both address:" in text
    for a, _ in pairs:
        condition = next(
            v.condition for v in SNAP.vulnerabilities if v.id == a.vulnerabilities[0]
        )
        assert text.count(condition) == 1


def test_a_constraint_alone_keeps_its_condition_on_its_own_line():
    assert "[addresses: " in s2.render_purpose(SNAP)


def test_an_approver_marked_outside_makes_its_flows_untrusted():
    snap = frozen_snapshot(1)
    uca = get(snap, "UCA-1")
    flow = get(snap, "IF-1")
    assert [f.id for f in untrusted_flows(snap, uca)] == ["IF-1"]
    # the mail system moves inside, the owner (a human who holds approvals) goes
    # outside and becomes the source of the flow
    entities = tuple(
        e.model_copy(update={"in_boundary": e.id != "E-1" and True})
        for e in snap.entities
    )
    rerouted = flow.model_copy(update={"source": "E-1"})
    flows = tuple(rerouted if f.id == "IF-1" else f for f in snap.information_flows)
    moved = snap.model_copy(update={"entities": entities, "information_flows": flows})
    assert [f.id for f in untrusted_flows(moved, uca)] == ["IF-1"]
    # a person stays untrusted inside the boundary; an owner that is in-boundary
    # software no person feeds does not
    owner_inside = moved.model_copy(
        update={
            "entities": tuple(
                e.model_copy(update={"in_boundary": True, "kind": "software"})
                for e in moved.entities
            )
        }
    )
    assert untrusted_flows(owner_inside, uca) == ()
