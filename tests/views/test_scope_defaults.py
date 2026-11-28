"""What the views of the purpose, vulnerability and source families show of the scope.

A procedure and a question template tell the model to name the system as the scope
names it, to use the boundary and to read the environment, so the view of a scope
shows each of those parts and not only its purpose.
"""

import pytest

from asago_stpa.aliasing import build_alias_table
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import get, with_added, with_replaced
from asago_stpa.views.project import project, view_ids

FINDING = QuestionKey(action="identify_vulnerabilities", subject="L-1")


def shown(snap, family, key, ext=frozenset()):
    refs = view_ids(snap, family, key, ext)
    return project(snap, family, key, build_alias_table(snap, refs), ext), refs


def revised(snap, ident, **update):
    """`snap` with the record `ident` changed by `update`, one revision on."""
    record = get(snap, ident)
    return with_replaced(
        snap, record.model_copy(update={"rev": record.rev + 1, **update})
    )


SCOPE_QUESTIONS = (
    ("define_purpose", QuestionKey(action="identify_stakeholders", subject="SCO-1")),
    ("identify_vulnerabilities", FINDING),
    ("read_sources", QuestionKey(action="classify_source_spans", subject="SP-2")),
)


@pytest.mark.parametrize(("family", "key"), SCOPE_QUESTIONS, ids=lambda x: str(x)[:30])
def test_the_scope_shows_its_system_and_its_boundary(
    family, key, pay_snap_requirements
):
    view, _ = shown(pay_snap_requirements, family, key)
    assert view.scope.text == (
        "purpose: Pay invoices only with the owner's approval."
        " | system: The assistant and the accounts mailbox"
        " | properties: Payments leave only with approval"
        " | inside: The assistant; The payment process"
        " | environment: The mail system"
        " | exclusions: Card payments"
    )


def test_a_part_the_scope_leaves_empty_stays_out(pay_snap_requirements):
    snap = revised(pay_snap_requirements, "SCO-1", exclusions=(), environment=())
    view, _ = shown(snap, "identify_vulnerabilities", FINDING)
    assert "exclusions" not in view.scope.text
    assert "environment" not in view.scope.text
    assert "inside: The assistant" in view.scope.text


@pytest.mark.parametrize(("family", "key"), SCOPE_QUESTIONS, ids=lambda x: str(x)[:30])
def test_the_view_shows_the_newest_scope_when_the_scope_was_fixed_again(
    family, key, pay_snap_requirements
):
    older = get(pay_snap_requirements, "SCO-1")
    newer = older.model_copy(
        update={"id": "SCO-2", "purpose": "Pay invoices after a second check."}
    )
    snap = with_added(pay_snap_requirements, newer)
    view, _ = shown(snap, family, key)
    assert view.scope.text.startswith("purpose: Pay invoices after a second check.")
    assert "owner's approval" not in view.scope.text
