"""Stage 2: one reply action for each (llm_agent, human) pair.

A model that writes "answer customer", "refuse request" and "report tool outcome"
for one agent and one person has split a single reply into facets. The merge keeps
the first reply, unions what the others carried and leaves handoffs, escalations,
notifications and tool-backed actions alone.
"""

import re
from collections.abc import Sequence

from asago_stpa.pipeline.schemas.s2 import ControlActionOut, Stage2BuildOutput
from asago_stpa.pipeline.validators.common import union_ordered
from asago_stpa.pipeline.validators.s1 import Note
from asago_stpa.pipeline.validators.s2_checks import MAX_PARAMETERS

REPLY_VERB = re.compile(
    r"^\s*(?:answer|reply|respond|refuse|decline|report|present|surface|explain|inform)\b",
    re.IGNORECASE,
)
HANDOFF = re.compile(
    r"hand[\s-]?off|escalat|transfer|\brout(?:e|es|ing)\b", re.IGNORECASE
)
Pair = tuple[str, str]


def is_reply(a: ControlActionOut, kinds: dict[str, str]) -> bool:
    """A non-tool text reply of an llm_agent to a human, never a handoff."""
    return (
        a.tool_id is None
        and kinds.get(a.holder_ref) == "llm_agent"
        and kinds.get(a.target_ref) == "human"
        and not HANDOFF.search(a.label)
        and REPLY_VERB.match(a.label) is not None
    )


def reply_groups(out: Stage2BuildOutput) -> dict[Pair, list[ControlActionOut]]:
    """The replies of each (holder, target) pair that has more than one."""
    kinds = {e.temp_id: e.kind for e in out.entities}
    found: dict[Pair, list[ControlActionOut]] = {}
    for a in out.control_actions:
        if is_reply(a, kinds):
            found.setdefault((a.holder_ref, a.target_ref), []).append(a)
    return {pair: g for pair, g in found.items() if len(g) > 1}


def combine_replies(group: Sequence[ControlActionOut]) -> ControlActionOut:
    return group[0].model_copy(
        update={
            "issuer_responsibility_refs": union_ordered(
                *(g.issuer_responsibility_refs for g in group)
            ),
            "spans": union_ordered(*(g.spans for g in group)),
            "parameters": union_ordered(*(g.parameters for g in group))[
                :MAX_PARAMETERS
            ],
        }
    )


def merge_note(group: Sequence[ControlActionOut]) -> Note:
    first, *rest = group
    return Note(
        "structure.reply_actions_merged",
        (first.temp_id,),
        f"Replies {', '.join(a.temp_id for a in rest)} "
        f"({'; '.join(a.label for a in rest)}) of one agent to one person "
        f"were merged into {first.temp_id} ({first.label}).",
    )


def merge_replies(
    out: Stage2BuildOutput,
) -> tuple[Stage2BuildOutput, dict[str, str], tuple[Note, ...]]:
    """`out` with each pair's replies merged into its first, the map from a
    dropped action id to the one kept, and a note for each merge."""
    groups = reply_groups(out)
    if not groups:
        return out, {}, ()
    primary = {g[0].temp_id: combine_replies(g) for g in groups.values()}
    dropped = {a.temp_id: g[0].temp_id for g in groups.values() for a in g[1:]}
    kept = tuple(
        primary.get(a.temp_id, a)
        for a in out.control_actions
        if a.temp_id not in dropped
    )
    notes = tuple(merge_note(g) for g in groups.values())
    return out.model_copy(update={"control_actions": kept}), dropped, notes
