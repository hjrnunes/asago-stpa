"""Risk attribution prompts: one call judges the causal factors of one UCA.

The user prompt holds the UCA, its refined causal factors and, for each factor,
the input risks the graph offers. Risk cards appear here only; the call that
writes the scenarios never reads them.
"""

from collections.abc import Mapping, Sequence

from asago_stpa.model.scenarios import CausalFactor
from asago_stpa.model.snapshot import Snapshot, get
from asago_stpa.model.structure import ControlAction
from asago_stpa.model.ucas import UCA
from asago_stpa.pipeline.aliases import alias_of
from asago_stpa.pipeline.prompts.render import render
from asago_stpa.pipeline.prompts.s5 import _tagged

SYSTEM = render("s5_risk_system.j2")


def _factor(
    snap: Snapshot, factor: CausalFactor, risks: Sequence[str], alias: Mapping[str, str]
) -> str:
    where = _tagged(snap, factor.locus)
    judged = ", ".join(alias[r] for r in risks)
    return (
        f"{factor.id} [{factor.causal_category}, origin {factor.origin}] at {where}: "
        f"{factor.explanation} Risks to judge: {judged}"
    )


def _card(snap: Snapshot, risk_id: str, alias: Mapping[str, str]) -> str:
    card = next(r for r in snap.input.risks if r.risk_id == risk_id)
    return f"{alias[risk_id]}: {card.name}. {card.description}"


def user_prompt(
    snap: Snapshot,
    uca: UCA,
    pairs: Sequence[tuple[CausalFactor, tuple[str, ...]]],
) -> str:
    """The user prompt for `uca` and its factors with their candidate risks."""
    action = get(snap, uca.action)
    assert isinstance(action, ControlAction)
    alias = alias_of(snap)
    shown = dict.fromkeys(r for _, risks in pairs for r in risks)
    return render(
        "s5_risk_user.j2",
        uca=uca,
        action=action,
        factors=[_factor(snap, f, risks, alias) for f, risks in pairs],
        risks=[_card(snap, r, alias) for r in shown],
    )
