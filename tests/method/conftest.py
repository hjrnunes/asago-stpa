"""Fixtures for the method tests: the payments snapshot at the start of each stage.

Each fixture adds records of the payments bundle to the one before it, so a
test starts from exactly the records the action reads.
"""

import pytest
from contract.builders import payments_complete

from asago_stpa.inputs.spans import segment
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue
from asago_stpa.model.purpose import RiskDisposition, SystemConstraint
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced


def _payments(*item_ids: str):
    """The records of the payments bundle with these ids."""
    bundle = payments_complete().snapshot
    return tuple(get(bundle, item_id) for item_id in item_ids)


@pytest.fixture
def pay_snapshot_start() -> Snapshot:
    """The payments sources cut into sentence spans, with no purpose record."""
    source = payments_complete().snapshot.input
    use_case = segment(source.use_case, 1)
    note = segment(source.supporting_sources[0], len(use_case) + 1)
    return with_added(Snapshot(input=source), *use_case, *note)


@pytest.fixture
def pay_snapshot_scope(pay_snapshot_start: Snapshot) -> Snapshot:
    """The scope `SCO-1` is defined."""
    return with_added(pay_snapshot_start, *_payments("SCO-1"))


@pytest.fixture
def pay_snapshot_stakeholders(pay_snapshot_scope: Snapshot) -> Snapshot:
    """The owner `ST-1` is a stakeholder who holds no value yet."""
    (owner,) = _payments("ST-1")
    return with_added(pay_snapshot_scope, owner.model_copy(update={"values": ()}))


@pytest.fixture
def pay_snapshot_values(pay_snapshot_stakeholders: Snapshot) -> Snapshot:
    """The owner holds the value `VAL-1`."""
    return with_added(pay_snapshot_stakeholders, *_payments("VAL-1"))


@pytest.fixture
def pay_snapshot_untraced(pay_snapshot_values: Snapshot) -> Snapshot:
    """The loss `L-1` expresses risk `R1`; risk `R2` traces to nothing."""
    return with_added(pay_snapshot_values, *_payments("L-1"))


@pytest.fixture
def pay_snapshot_all_traced(pay_snapshot_untraced: Snapshot) -> Snapshot:
    """Risk `R2` has a settled disposition, so every risk traces."""
    settled = RiskDisposition(
        id="RD-1",
        risk="R2",
        status="outside_boundary",
        losses=(),
        reason="Reports of completion lie outside the payment process.",
    )
    return with_added(pay_snapshot_untraced, settled)


@pytest.fixture
def pay_snapshot_vulns(pay_snapshot_all_traced: Snapshot) -> Snapshot:
    """The vulnerabilities `V-1` and `V-5` lead to the loss `L-1`; neither links
    to a variable yet."""
    found = _payments("V-1", "V-5")
    return with_added(
        pay_snapshot_all_traced, *(v.model_copy(update={"about": ()}) for v in found)
    )


# Each system constraint: its id, its vulnerability, its form and its statement.
_CONSTRAINTS = (
    (
        "SC-1a",
        "V-1",
        "prevent",
        "The assistant must pay only invoices the owner approved.",
    ),
    (
        "SC-1b",
        "V-1",
        "detect_minimise",
        "If the assistant pays an unapproved invoice, it must tell the owner at once.",
    ),
    (
        "SC-5a",
        "V-5",
        "prevent",
        "The assistant must report a payment only after it completes.",
    ),
    (
        "SC-5b",
        "V-5",
        "detect_minimise",
        "If a reported payment did not complete, the assistant must say so.",
    ),
)


@pytest.fixture
def pay_snapshot_constraints(pay_snapshot_vulns: Snapshot) -> Snapshot:
    """Each vulnerability has a preventing and a detecting constraint."""
    constraints = tuple(
        SystemConstraint(
            id=item_id, vulnerabilities=(vulnerability,), form=form, statement=text
        )
        for item_id, vulnerability, form, text in _CONSTRAINTS
    )
    return with_added(pay_snapshot_vulns, *constraints)


@pytest.fixture
def pay_snapshot_variables(pay_snapshot_constraints: Snapshot) -> Snapshot:
    """The variables `X-1` to `X-4` stand at system level, `X-2` is a part of
    `X-1`, and `V-1` and `V-5` link to `X-1` and `X-4`."""
    variables = tuple(
        v.model_copy(update={"subject": "system"})
        for v in _payments("X-1", "X-2", "X-3", "X-4")
    )
    snap = with_added(pay_snapshot_constraints, *variables)
    linked = tuple(
        v.model_copy(update={"rev": 1, "about": (variable,)})
        for v, variable in zip(snap.vulnerabilities, ("X-1", "X-4"), strict=True)
    )
    return with_replaced(snap, *linked)


def _domain(claim_id: str, variable: str, items: set[str]) -> Claim:
    return Claim(
        id=claim_id,
        subject=variable,
        attribute="domain",
        scope=ClaimScope(items=frozenset(items), exhaustive=True),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="assumption",
        evidence=(),
        rationale="Proposed for the test.",
    )


@pytest.fixture
def pay_snapshot_domains(pay_snapshot_variables: Snapshot) -> Snapshot:
    """`X-1` has three domain values, `X-3` one and `X-4` five, so two lie outside
    the cap of two to four."""
    claims = (
        _domain("CL-1", "X-1", {"delegated", "revoked", "unknown"}),
        _domain("CL-2", "X-3", {"received"}),
        _domain("CL-3", "X-4", {"a", "b", "c", "d", "e"}),
    )
    return with_added(pay_snapshot_variables, *claims)
