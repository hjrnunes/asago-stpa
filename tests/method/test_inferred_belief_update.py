"""A belief update the model infers from flows the analysis holds.

Live run 16 (GLM) invented an item and wrote status evidenced with no sentence
for beliefs that no sentence updates. The reply may name the existing flows
that carry the variable to the holder; the engine checks them.
"""

import pytest
from pydantic import ValidationError

from asago_stpa.method.structure_sources import (
    IdentifyBeliefUpdatesAnswer,
    belief_update_subjects,
    belief_updates_consequence,
)
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import (
    Belief,
    InformationFlow,
    InformationItem,
    ResponsibilityAllocation,
)


def answer(**fields) -> IdentifyBeliefUpdatesAnswer:
    return IdentifyBeliefUpdatesAnswer(kind="answer", **fields)


def snapshot(payments_input, sink="E1", describes=("V1",)) -> Snapshot:
    return Snapshot(input=payments_input).model_copy(
        update={
            "beliefs": (
                Belief.model_construct(id="B1", rev=1, holder="R1", represents=("V1",)),
            ),
            "allocations": (
                ResponsibilityAllocation.model_construct(
                    id="A1", rev=1, responsibility="R1", holder="E1"
                ),
            ),
            "information_items": (
                InformationItem.model_construct(
                    id="I1", rev=1, label="x", describes=describes
                ),
            ),
            "information_flows": (
                InformationFlow.model_construct(
                    id="IF1", rev=1, item="I1", source="E2", sink=sink
                ),
            ),
        }
    )


def delta(snap, **fields):
    (subject,) = belief_update_subjects(snap)
    return belief_updates_consequence(snap, subject, answer(**fields))


def test_an_inferred_reply_names_only_flows():
    assert answer(status="inferred", flows=("IF1",)).flows == ("IF1",)
    for stray in ({"spans": ("S1",)}, {"item": "x"}, {}):
        with pytest.raises(ValidationError, match="inferred"):
            answer(status="inferred", flows=("IF1",) if stray else (), **stray)


CITED = {"item": "x", "sink": "E1", "spans": ("S1",), "source": "E2"}


@pytest.mark.parametrize(
    "status", ["evidenced", "demonstrated_inadequate", "stated_absent"]
)
def test_a_cited_reply_may_name_the_flow_it_states(payments_input, status):
    """Final GLM run, B-99: evidenced with the item, the sink, two sentences and
    IF-14, the flow that states the same. The reply is read as its sentences."""
    snap = snapshot(payments_input)
    plain = delta(snap, status=status, **CITED)
    named = delta(snap, status=status, flows=("IF1",), **CITED)
    assert (named.new, named.edits, named.claims) == (
        plain.new,
        plain.edits,
        plain.claims,
    )
    assert plain.findings == ()
    (found,) = named.findings
    assert found.rule == "structure.update_flows_ignored"
    assert found.subjects == ("B1",)
    assert status in found.message and "IF1" in found.message and "S1" in found.message


def test_the_flows_of_a_cited_reply_are_named_in_the_finding(payments_input):
    got = delta(
        snapshot(payments_input), status="evidenced", flows=("IF1", "IF2"), **CITED
    )
    assert "IF1, IF2" in got.findings[0].message


def test_the_flows_make_updates_and_one_uncited_claim(payments_input):
    snap = snapshot(payments_input)
    got = delta(snap, status="inferred", flows=("IF1",))
    (update,) = (n.record for n in got.new)
    assert (update.flow, update.belief) == ("IF1", "B1")
    (claim,) = got.claims
    assert claim.basis == "assumption"
    assert claim.rationale == "The reply cites no sentence."
    assert ("record", "IF1") in {(r.kind, r.ref) for r in claim.derived_from}


def test_a_flow_that_does_not_reach_the_holder_is_refused(payments_input):
    snap = snapshot(payments_input, sink="E9")
    with pytest.raises(ValueError, match="IF1 does not reach the holder"):
        delta(snap, status="inferred", flows=("IF1",))


def test_a_flow_of_another_variable_is_refused(payments_input):
    snap = snapshot(payments_input, describes=("V2",))
    with pytest.raises(ValueError, match="carries no variable the belief"):
        delta(snap, status="inferred", flows=("IF1",))


def test_an_unknown_flow_is_refused(payments_input):
    with pytest.raises(ValueError, match="IF7 is not a flow"):
        delta(snapshot(payments_input), status="inferred", flows=("IF7",))
