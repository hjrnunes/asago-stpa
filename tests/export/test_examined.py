"""The line the report gives for a belief update that was not assessable."""

from contract.builders import payments_blocked

from asago_stpa.export.report import _examined_text
from asago_stpa.model.claims import Claim, Examined, NotAssessableValue


def claim_with(examined: Examined | None) -> Claim:
    base = payments_blocked().snapshot.claims[0]
    value = NotAssessableValue(
        kind="not_assessable", missing_input="the sender", examined=examined
    )
    return base.model_copy(update={"value": value})


def test_a_claim_of_another_kind_says_nothing():
    assert _examined_text(payments_blocked().snapshot.claims[0]) is None


def test_a_not_assessable_claim_that_names_nothing_says_nothing():
    assert _examined_text(claim_with(None)) is None


def test_the_line_lists_each_part_the_reply_named_in_order():
    seen = Examined(
        source="E-1", item="the approval", sink="E-2", spans=("SP-1", "SP-2"),
        flows=("IF-1",),
    )  # fmt: skip
    claim = claim_with(seen)
    assert _examined_text(claim) == (
        f"not assessed for {claim.subject}; examined source E-1; "
        'item "the approval"; sink E-2; spans SP-1, SP-2; flows IF-1'
    )


def test_the_line_leaves_out_the_parts_the_reply_did_not_name():
    claim = claim_with(Examined(spans=("SP-3",)))
    assert _examined_text(claim) == (
        f"not assessed for {claim.subject}; examined spans SP-3"
    )
