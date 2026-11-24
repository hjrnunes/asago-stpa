"""Fixtures for the method tests: the payments snapshot at the start of each stage.

Each fixture adds records of the payments bundle to the one before it, so a
test starts from exactly the records the action reads.
"""

import pytest
from contract.builders import payments_complete

from asago_stpa.inputs.spans import segment
from asago_stpa.model.purpose import RiskDisposition
from asago_stpa.model.snapshot import Snapshot, get, with_added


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
