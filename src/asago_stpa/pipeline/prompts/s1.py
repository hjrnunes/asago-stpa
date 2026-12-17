"""Stage 1 prompts: the purpose call, its batched form and its scope correction."""

from collections.abc import Collection, Sequence

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.prompts.common import (
    render_risk_names,
    render_risks,
    render_spans,
    render_tools,
)
from asago_stpa.pipeline.prompts.render import render
from asago_stpa.pipeline.schemas.s1 import Stage1CoreOutput

SYSTEM = render("s1_purpose_system.j2", batched=False)
CORE_SYSTEM = render("s1_purpose_system.j2", batched=True)
DISPOSITIONS_SYSTEM = render("s1_dispositions_system.j2")


def user(snap: Snapshot) -> str:
    """The purpose call: the input spans, the risk cards and the tool catalog."""
    return render(
        "s1_purpose_user.j2",
        batched=False,
        spans=render_spans(snap),
        risks=render_risks(snap),
        tools=render_tools(snap),
    )


def core_user(snap: Snapshot) -> str:
    """The purpose call of a long risk list: the risks are shown by name only."""
    return render(
        "s1_purpose_user.j2",
        batched=True,
        spans=render_spans(snap),
        risks=render_risk_names(snap),
        tools=render_tools(snap),
    )


def dispositions_user(
    snap: Snapshot, core: Stage1CoreOutput, batch: Sequence[str], excluded: str
) -> str:
    """The disposition call of one batch: the losses already set, the exclusions
    that touch the batch and the cards of the batch."""
    losses = "\n".join(f"{x.temp_id}: {x.statement}" for x in core.losses)
    return render(
        "s1_dispositions_user.j2",
        purpose=core.scope.purpose,
        spans=render_spans(snap),
        losses=losses,
        excluded=excluded,
        risks=render_risks(snap, only=frozenset(batch)),
    )


def excluded_lines(core: Stage1CoreOutput, batch: Collection[str]) -> str:
    """One line per risk of `batch` that an exclusion removes, with its reason."""
    lines = tuple(
        f"{risk}: {e.text} ({e.reason})"
        for e in core.scope.exclusions
        for risk in e.risk_ids
        if risk in batch
    )
    return "\n".join(lines) or "none"


def scope_correction(base: str, previous: str, problems: Sequence[str]) -> str:
    """The one targeted correction: the original ask, the reply, the conflicts."""
    listed = "\n".join(f"- {p}" for p in problems)
    return render(
        "s1_scope_correction_user.j2", base=base, previous=previous, listed=listed
    )
