"""Short local codes for the input risks, so a model never copies a long id.

The prompts show `RK-1`, `RK-2`, ... in the order of the input; code maps a reply
back to the risk ids the records and the bundle keep.
"""

from collections.abc import Mapping

from asago_stpa.model.snapshot import Snapshot

PREFIX = "RK"


def alias_of(snap: Snapshot) -> dict[str, str]:
    """The alias of each input risk id, numbered from 1 in input order."""
    return {r.risk_id: f"{PREFIX}-{n}" for n, r in enumerate(snap.input.risks, 1)}


def risk_of(snap: Snapshot) -> dict[str, str]:
    """The input risk id of each alias."""
    return {a: r for r, a in alias_of(snap).items()}


def resolved(refs: tuple[str, ...], real: Mapping[str, str]) -> tuple[str, ...]:
    """`refs` with each alias replaced by its risk id; an unknown ref stays."""
    return tuple(real.get(r, r) for r in refs)
