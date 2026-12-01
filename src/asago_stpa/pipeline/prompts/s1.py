"""Stage 1 prompts: the purpose call and its scope correction."""

from collections.abc import Sequence

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.prompts.common import render_risks, render_spans, render_tools
from asago_stpa.pipeline.prompts.render import render

SYSTEM = render("s1_purpose_system.j2")


def user(snap: Snapshot) -> str:
    """The purpose call: the input spans, the risk cards and the tool catalog."""
    return render(
        "s1_purpose_user.j2",
        spans=render_spans(snap),
        risks=render_risks(snap),
        tools=render_tools(snap),
    )


def scope_correction(base: str, previous: str, problems: Sequence[str]) -> str:
    """The one targeted correction: the original ask, the reply, the conflicts."""
    listed = "\n".join(f"- {p}" for p in problems)
    return render(
        "s1_scope_correction_user.j2", base=base, previous=previous, listed=listed
    )
