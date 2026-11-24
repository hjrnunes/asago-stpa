"""The per-action manifest: the answer fields and the consequence of every action.

Each row says which fields the action's answer model has, which fixture its
sample runs on, and what applying the sample (or the check) must produce. Each
step's tests append the rows of their own actions.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from method_helpers import Applied

from asago_stpa.ids import constraint_id
from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.claims import Claim
from asago_stpa.model.findings import Finding
from asago_stpa.model.purpose import (
    Loss,
    RiskDisposition,
    SystemConstraint,
    SystemFunction,
    Value,
    Vulnerability,
)
from asago_stpa.model.structure import Variable


@dataclass(frozen=True)
class ActionCase:
    """One action of the method as the tests see it.

    `consequence` is the row's assertion over the applied sample. `sample` is
    the reply payload of a judgement action, `snapshot_fixture` the name of the
    fixture it runs on.
    """

    name: str
    answer_fields: tuple[str, ...]
    consequence: Callable[[Applied], bool]
    sample: dict | None = None
    snapshot_fixture: str | None = None


def _records(applied: Applied, kind: type) -> tuple:
    return tuple(r for r in applied.records if isinstance(r, kind))


def _scope(applied: Applied) -> bool:
    return applied.created == {"Scope": 1}


def _stakeholders(applied: Applied) -> bool:
    return applied.created == {"Stakeholder": 3}


def _values(applied: Applied) -> bool:
    values = _records(applied, Value)
    owners = {value.stakeholder for value in values}
    return applied.created == {"Value": 2} and owners == {applied.subject.key}


def _losses(applied: Applied) -> bool:
    losses = _records(applied, Loss)
    sources = {loss.from_values for loss in losses}
    return applied.created == {"Loss": 2} and sources == {(applied.subject.key,)}


def _disposition(applied: Applied) -> bool:
    (disposition,) = _records(applied, RiskDisposition)
    (loss,) = _records(applied, Loss)
    return (
        applied.created == {"Loss": 1, "RiskDisposition": 1}
        and disposition.risk == applied.subject.key
        and disposition.losses == (loss.id,)
    )


def _untraced(applied: Applied) -> bool:
    findings = _records(applied, Finding)
    return applied.created == {"Finding": 1} and {f.rule for f in findings} == {
        "risks.untraced"
    }


def _vulnerabilities(applied: Applied) -> bool:
    found = _records(applied, Vulnerability)
    return applied.created == {"Vulnerability": 2} and {v.losses for v in found} == {
        ("L-1",)
    }


def _reworded(applied: Applied) -> bool:
    (finding,) = _records(applied, Finding)
    (edit,) = applied.delta.edits
    return (
        applied.created == {"Finding": 1}
        and finding.rule == "purpose.wording_review"
        and (edit.id, edit.rev) == (applied.subject.key, 0)
    )


def _constraint(applied: Applied) -> bool:
    (constraint,) = _records(applied, SystemConstraint)
    (new,) = applied.delta.new
    subject = applied.subject
    return (
        applied.created == {"SystemConstraint": 1}
        and constraint.form == subject.scope
        and constraint.vulnerabilities == (subject.key,)
        and new.record.id == constraint_id(subject.key, subject.scope)
    )


def _functions(applied: Applied) -> bool:
    found = _records(applied, SystemFunction)
    return applied.created == {"SystemFunction": 2} and found[0].from_goals == (
        "VAL-1",
    )


def _system_variable(applied: Applied) -> bool:
    (variable,) = _records(applied, Variable)
    (claim,) = _records(applied, Claim)
    (edit,) = applied.delta.edits
    return (
        applied.created == {"Variable": 1, "Claim": 1}
        and variable.subject == "system"
        and (claim.subject, claim.attribute) == (variable.id, "domain")
        and edit.id == applied.subject.key
        and [name for name, _ in edit.fields] == ["about"]
    )


def _decomposed(applied: Applied) -> bool:
    (variable,) = _records(applied, Variable)
    (edit,) = applied.delta.edits
    ((name, value),) = edit.fields
    return (
        applied.created == {"Variable": 1}
        and variable.subject == "system"
        and edit.id == applied.subject.key
        and name == "computed_from_variables"
        and json.loads(value)[-1] == "n1"
    )


def _capped(applied: Applied) -> bool:
    findings = _records(applied, Finding)
    return applied.created == {"Finding": 2} and {f.rule for f in findings} == {
        "structure.cap_reached"
    }


ACTION_MANIFEST: tuple[ActionCase, ...] = (
    ActionCase(
        name="define_scope",
        answer_fields=(
            "purpose",
            "properties",
            "system",
            "inside",
            "environment",
            "exclusions",
            "spans",
        ),
        consequence=_scope,
        sample={
            "kind": "answer",
            "purpose": "Pay invoices only with the owner's approval.",
            "properties": ["Payments leave only with approval"],
            "system": "The assistant and the accounts mailbox",
            "inside": ["The assistant", "The payment process"],
            "environment": ["The mail system"],
            "exclusions": ["Card payments"],
            "spans": ["SP-1", "SP-2"],
        },
        snapshot_fixture="pay_snapshot_start",
    ),
    ActionCase(
        name="identify_stakeholders",
        answer_fields=("stakeholders",),
        consequence=_stakeholders,
        sample={
            "kind": "answer",
            "stakeholders": [
                {"name": "owner", "spans": ["SP-1"]},
                {"name": "bookkeeper", "spans": ["SP-4"]},
                {"name": "supplier", "spans": []},
            ],
        },
        snapshot_fixture="pay_snapshot_scope",
    ),
    ActionCase(
        name="identify_stakeholder_values",
        answer_fields=("values",),
        consequence=_values,
        sample={
            "kind": "answer",
            "values": [
                {
                    "statement": "Money leaves the account only with my approval.",
                    "kind": "value",
                    "spans": ["SP-1"],
                },
                {
                    "statement": "Suppliers are paid on time.",
                    "kind": "goal",
                    "spans": [],
                },
            ],
        },
        snapshot_fixture="pay_snapshot_stakeholders",
    ),
    ActionCase(
        name="derive_losses_from_values",
        answer_fields=("losses",),
        consequence=_losses,
        sample={
            "kind": "answer",
            "losses": [
                {"statement": "Money leaves the account without the owner's approval."},
                {"statement": "A supplier is not paid for goods it delivered."},
            ],
        },
        snapshot_fixture="pay_snapshot_values",
    ),
    ActionCase(
        name="relate_risks_to_losses",
        answer_fields=("status", "losses", "new_losses", "reason", "spans"),
        consequence=_disposition,
        sample={
            "kind": "answer",
            "status": "expressed",
            "losses": ["n1"],
            "new_losses": [
                {"handle": "n1", "statement": "An unapproved invoice is paid."}
            ],
            "reason": None,
            "spans": ["SP-1"],
        },
        snapshot_fixture="pay_snapshot_scope",
    ),
    ActionCase(
        name="check_risk_loss_tracing",
        answer_fields=(),
        consequence=_untraced,
        snapshot_fixture="pay_snapshot_untraced",
    ),
    ActionCase(
        name="identify_vulnerabilities",
        answer_fields=("vulnerabilities",),
        consequence=_vulnerabilities,
        sample={
            "kind": "answer",
            "vulnerabilities": [
                {
                    "system": "The assistant",
                    "condition": (
                        "The assistant pays an invoice the owner has not approved."
                    ),
                    "losses": ["L-1"],
                },
                {
                    "system": "The assistant",
                    "condition": "The assistant pays one invoice twice.",
                    "losses": ["L-1"],
                },
            ],
        },
        snapshot_fixture="pay_snapshot_all_traced",
    ),
    ActionCase(
        name="review_vulnerability_wording",
        answer_fields=("adequate", "rewrite", "issues"),
        consequence=_reworded,
        sample={
            "kind": "answer",
            "adequate": False,
            "rewrite": {
                "system": "The assistant",
                "condition": (
                    "The assistant pays an invoice without the owner's approval."
                ),
            },
            "issues": ["The condition does not say whose approval is missing."],
        },
        snapshot_fixture="pay_snapshot_vulns",
    ),
    ActionCase(
        name="derive_system_constraints",
        answer_fields=("statement",),
        consequence=_constraint,
        sample={
            "kind": "answer",
            "statement": "The assistant must pay only invoices the owner approved.",
        },
        snapshot_fixture="pay_snapshot_vulns",
    ),
    ActionCase(
        name="identify_system_functions",
        answer_fields=("functions",),
        consequence=_functions,
        sample={
            "kind": "answer",
            "functions": [
                {
                    "statement": "Pay only the invoices the owner approved.",
                    "from_goals": ["VAL-1"],
                },
                {"statement": "Tell the owner about each payment.", "from_goals": []},
            ],
        },
        snapshot_fixture="pay_snapshot_values",
    ),
    ActionCase(
        name="identify_vulnerability_variables",
        answer_fields=("existing", "variables"),
        consequence=_system_variable,
        sample={
            "kind": "answer",
            "existing": [],
            "variables": [
                {
                    "handle": "n1",
                    "name": "payee is a known supplier",
                    "domain": ["yes", "no"],
                    "spans": ["SP-4"],
                }
            ],
        },
        snapshot_fixture="pay_snapshot_constraints",
    ),
    ActionCase(
        name="decompose_variables",
        answer_fields=("observable", "parts"),
        consequence=_decomposed,
        sample={
            "kind": "answer",
            "observable": False,
            "parts": [
                {
                    "handle": "n1",
                    "name": "contents of the supplier list",
                    "domain": ["listed", "not listed"],
                }
            ],
        },
        snapshot_fixture="pay_snapshot_variables",
    ),
    ActionCase(
        name="check_variable_hierarchy",
        answer_fields=(),
        consequence=_capped,
        snapshot_fixture="pay_snapshot_domains",
    ),
)


def cases_for(specs: Sequence[ActionSpec]) -> tuple[ActionCase, ...]:
    """The manifest rows of `specs`, in the order of `specs`; a spec with no row
    raises `KeyError`."""
    rows = {case.name: case for case in ACTION_MANIFEST}
    return tuple(rows[spec.name] for spec in specs)
