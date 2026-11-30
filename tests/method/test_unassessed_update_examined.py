"""A not_assessable belief update may name what it looked at.

Live run 27 (GLM): beliefs wrote status not_assessable with the source, item, sink
and sentences they had examined, and the engine rejected the reply. The reply is
now accepted and the claim records what it examined. It makes no item, flow or
update. A reply that names a flow reaching the holder and cites a sentence gets a
review finding, since it may have missed an update.
"""

import pytest

from asago_stpa.core import _BLOCKING
from asago_stpa.export.report import _assumed_line, _missed_line
from asago_stpa.method.structure_sources import (
    IdentifyBeliefUpdatesAnswer,
    belief_update_subjects,
    belief_updates_consequence,
)
from asago_stpa.model.base import references
from asago_stpa.model.claims import Examined, NotAssessableValue
from asago_stpa.model.findings import RULES
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import (
    Belief,
    InformationFlow,
    InformationItem,
    ResponsibilityAllocation,
)

MISSED = "structure.update_possibly_missed"
GAP = "structure.feedback_undocumented"


def snapshot(payments_input, sink="E1") -> Snapshot:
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
                    id="I1", rev=1, label="x", describes=("V1",)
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
    answer = IdentifyBeliefUpdatesAnswer(
        kind="answer", status="not_assessable", **fields
    )
    return belief_updates_consequence(snap, subject, answer)


FILLED = {
    "source": "E2",
    "item": " the supplier list ",
    "sink": "E1",
    "spans": ("SP1",),
    "flows": ("IF1",),
}


def test_a_reply_that_names_what_it_looked_at_makes_one_claim_and_no_record(
    payments_input,
):
    got = delta(snapshot(payments_input, sink="E9"), **FILLED)
    assert (got.new, got.edits) == ((), ())
    (claim,) = got.claims
    assert claim.subject == "B1"
    assert claim.basis == "assumption" and claim.evidence == ()
    assert isinstance(claim.value, NotAssessableValue)
    assert claim.value.examined == Examined(
        source="E2",
        item="the supplier list",
        sink="E1",
        spans=("SP1",),
        flows=("IF1",),
    )
    assert [f.rule for f in got.findings] == [GAP]


def test_the_bare_reply_records_nothing_examined(payments_input):
    got = delta(snapshot(payments_input, sink="E9"))
    (claim,) = got.claims
    assert claim.value.examined is None
    assert "examined" not in claim.value.model_dump_json()


def test_a_reaching_flow_with_a_cited_sentence_may_have_missed_an_update(
    payments_input,
):
    got = delta(snapshot(payments_input), **FILLED)
    (finding,) = got.findings
    assert (finding.rule, finding.kind, finding.severity) == (MISSED, "review", "info")
    assert finding.subjects == ("B1",)
    assert "B1" in finding.message
    assert "IF1" in finding.message and "SP1" in finding.message
    assert "may have missed an update" in finding.message


@pytest.mark.parametrize(
    ("sink", "fields"),
    [
        ("E1", {"flows": ("IF1",)}),
        ("E1", {"spans": ("SP1",)}),
        ("E9", {"flows": ("IF1",), "spans": ("SP1",)}),
        ("E1", {"source": "E2", "item": "x", "sink": "E1"}),
    ],
    ids=["no sentence", "no flow", "flow misses the holder", "no flow or sentence"],
)
def test_no_review_finding_without_a_reaching_flow_and_a_sentence(
    payments_input, sink, fields
):
    got = delta(snapshot(payments_input, sink=sink), **fields)
    assert MISSED not in [f.rule for f in got.findings]


def test_the_review_finding_blocks_nothing(payments_input):
    spec = next(r for r in RULES if r.name == MISSED)
    assert spec.kind == "review" and not spec.blocking
    assert MISSED not in _BLOCKING
    snap = snapshot(payments_input)
    got = delta(snap, **FILLED)
    assert [f for f in got.findings if f.rule in _BLOCKING] == []


def test_the_examined_ids_are_references_the_dangling_rule_reads(payments_input):
    claim = delta(snapshot(payments_input), **FILLED).claims[0]
    assert dict.fromkeys(references(claim)).keys() >= {
        ("value.examined.source", "E2"),
        ("value.examined.sink", "E1"),
        ("value.examined.spans[]", "SP1"),
        ("value.examined.flows[]", "IF1"),
    }


def test_the_report_shows_what_was_examined_and_counts_the_findings(payments_input):
    snap = snapshot(payments_input)
    got = delta(snap, **FILLED)
    claim = got.claims[0].model_copy(update={"id": "CL1"})
    line = _assumed_line(claim)
    assert line == (
        "- CL1 (Claim): not assessed for B1; examined source E2; item "
        '"the supplier list"; sink E1; spans SP1; flows IF1'
    )
    assert _missed_line(snap) == []
    found = got.findings[0].model_copy(update={"id": "FND1"})
    held = snap.model_copy(update={"findings": (found,)})
    assert _missed_line(held) == [
        "- Belief updates that may have been missed: 1 (listed under Findings by rule)."
    ]
