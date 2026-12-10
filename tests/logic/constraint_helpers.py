"""Builders for domain constraints, value orders and transitions in tests."""

from asago_stpa.model.base import cube
from asago_stpa.model.structure import (
    ActionTransition,
    DomainConstraint,
    ValueOrder,
    VarEffect,
)


def forbid(n: int, **entries: tuple[str, ...]) -> DomainConstraint:
    """A constraint that forbids the cube of `entries` (variable id with _ for -)."""
    return DomainConstraint(
        id=f"DC-{n}",
        controller="E-1",
        forbids=cube({k.replace("_", "-"): v for k, v in entries.items()}),
        reason="cannot happen",
        basis="inference",
    )


def order(n: int, variable: str, *values: str) -> ValueOrder:
    return ValueOrder(
        id=f"VO-{n}",
        variable=variable,
        ordered_values=values,
        scale="risk",
        basis="inference",
    )


def transition(
    n: int,
    action: str,
    *,
    requires: dict[str, tuple[str, ...]] | None = None,
    produces: dict[str, tuple[str, ...]] | None = None,
    precedes: tuple[str, ...] = (),
    terminal: bool = False,
    deadline_after: tuple[str, ...] = (),
) -> ActionTransition:
    return ActionTransition(
        id=f"AT-{n}",
        action=action,
        requires_state=cube(requires or {}),
        produces=tuple(
            VarEffect(variable=v, values=frozenset(vals))
            for v, vals in (produces or {}).items()
        ),
        precedes=precedes,
        terminal=terminal,
        deadline_after=deadline_after,
        basis="inference",
    )
