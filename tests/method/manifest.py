"""The per-action manifest: the answer fields and the consequence of every action.

Each row says which fields the action's answer model has, which fixture its
sample runs on, and what applying the sample (or the check) must produce. Each
step's tests append the rows of their own actions.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from method_helpers import Applied

from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.findings import Finding
from asago_stpa.model.purpose import Loss, RiskDisposition, Value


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
)


def cases_for(specs: Sequence[ActionSpec]) -> tuple[ActionCase, ...]:
    """The manifest rows of `specs`, in the order of `specs`; a spec with no row
    raises `KeyError`."""
    rows = {case.name: case for case in ACTION_MANIFEST}
    return tuple(rows[spec.name] for spec in specs)
