"""What the risk card question shows of the losses and reads of them.

The view lists each loss with its words and the values it comes from, and not the
risks it comes from, which the risk questions write. The question reads exactly
that (`losses_read`), so the link one answer adds changes neither the view nor
the read of the sibling cards.
"""

import pytest

from asago_stpa.aliasing import build_alias_table
from asago_stpa.method.define_purpose import losses_read, risk_subjects
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import get, with_replaced
from asago_stpa.views.project import project, view_ids

FAMILY = "define_purpose"
RELATE = QuestionKey(
    action="relate_risks_to_losses", subject="credo-risk-026", scope="risks"
)
OTHER = QuestionKey(action="derive_losses_from_values", subject="VAL-1")


def shown(snap, key, ext=frozenset()):
    refs = view_ids(snap, FAMILY, key, ext)
    return project(snap, FAMILY, key, build_alias_table(snap, refs), ext)


def revised(snap, ident, **update):
    record = get(snap, ident)
    return with_replaced(
        snap, record.model_copy(update={"rev": record.rev + 1, **update})
    )


@pytest.mark.parametrize("key", [RELATE, OTHER], ids=lambda k: k.action)
def test_the_purpose_view_lists_a_loss_without_its_risks(key, pay_snap_requirements):
    snap = revised(pay_snap_requirements, "L-1", from_risks=("credo-risk-026",))
    (loss,) = shown(snap, key).losses
    assert (loss.ref, loss.kind, loss.risks) == ("L-1", "Loss", ())
    assert loss.text == get(snap, "L-1").statement
    assert loss.links == get(snap, "L-1").from_values


def test_a_risk_link_of_a_loss_changes_neither_the_view_nor_the_read(
    pay_snap_requirements,
):
    base = pay_snap_requirements
    linked = revised(base, "L-1", from_risks=("credo-risk-026", "atlas-hallucination"))
    assert shown(linked, RELATE) == shown(base, RELATE)
    assert risk_subjects(linked) == risk_subjects(base)


def test_what_the_view_shows_of_a_loss_is_what_the_read_digests(
    pay_snap_requirements,
):
    base = pay_snap_requirements
    for update in ({"statement": "Money leaves."}, {"from_values": ()}):
        changed = revised(base, "L-1", **update)
        assert shown(changed, RELATE).losses != shown(base, RELATE).losses
        assert losses_read(changed.losses) != losses_read(base.losses)
