"""Fixtures for the reply tests."""

import pytest

from asago_stpa.aliasing import AliasTable, ViewRefs, build_alias_table
from asago_stpa.model.snapshot import Snapshot


@pytest.fixture
def empty_aliases() -> AliasTable:
    """A request that shows nothing, so every alias enum is empty."""
    return AliasTable(entries=())


@pytest.fixture
def one_risk_aliases(pay_snap_aliased: Snapshot) -> AliasTable:
    """A table that holds one input risk and nothing else."""
    return build_alias_table(pay_snap_aliased, ViewRefs(risks={"credo-risk-026"}))
