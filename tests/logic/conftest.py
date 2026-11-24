"""Fixtures shared by the logic tests."""

import pytest
from logic_helpers import claim

from asago_stpa.model.claims import Claim, DomainValue


@pytest.fixture
def only_a() -> Claim:
    """The domain of `X-1` contains only `a`."""
    return claim(
        "X-1",
        "domain",
        items={"a"},
        exhaustive=True,
        value=DomainValue(kind="domain"),
        claim_id="CL-1",
    )


@pytest.fixture
def has_b() -> Claim:
    """The domain of `X-1` includes `b`."""
    return claim(
        "X-1",
        "domain",
        items={"b"},
        value=DomainValue(kind="domain"),
        claim_id="CL-2",
    )
