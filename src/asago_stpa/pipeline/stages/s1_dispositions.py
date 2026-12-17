"""Stage 1 for a long risk list: the dispositions are asked for in batches.

One reply that holds the whole purpose and a disposition for every risk grows
with the number of risks and can pass the reply limit. Above
`RISK_DISPOSITION_BATCH_SIZE` risks the purpose is asked for without
dispositions, then each batch of risks gets its own call with the losses and
exclusions already set, and each batch is checked and retried alone.
"""

from collections.abc import Sequence
from typing import cast

from pydantic import BaseModel

from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.aliases import alias_of
from asago_stpa.pipeline.calls import Call, CallResult, gather_checked
from asago_stpa.pipeline.prompts import s1 as prompts
from asago_stpa.pipeline.schemas.s1 import Stage1CoreOutput, Stage1DispositionsOutput
from asago_stpa.pipeline.stage import StageContext
from asago_stpa.pipeline.validators import s1 as rules

RISK_DISPOSITION_BATCH_SIZE = 50
CORE_KEY = QuestionKey(action="stage1_purpose", subject="doc-use-case", scope="core")


def batch_key(index: int) -> QuestionKey:
    """The key of batch `index` (from 1); the zero padding keeps key order equal
    to batch order."""
    return QuestionKey(
        action="stage1_purpose", subject="doc-use-case", scope=f"risks-{index:03d}"
    )


def is_long(snap: Snapshot) -> bool:
    return len(snap.input.risks) > RISK_DISPOSITION_BATCH_SIZE


def batches(
    risks: Sequence[str], size: int = RISK_DISPOSITION_BATCH_SIZE
) -> tuple[tuple[str, ...], ...]:
    """`risks` in input order as the fewest batches of at most `size`, as even
    as the width allows."""
    count = -(-len(risks) // size)
    width = -(-len(risks) // count)
    return tuple(tuple(risks[i : i + width]) for i in range(0, len(risks), width))


def core_checker(snap: Snapshot):
    known = frozenset(s.id for s in snap.spans)
    risks = tuple(alias_of(snap).values())

    def check(reply: BaseModel) -> tuple[str, ...]:
        return rules.core_problems(cast(Stage1CoreOutput, reply), known, risks)

    return check


def batch_checker(snap: Snapshot, core: Stage1CoreOutput, batch: Sequence[str]):
    known = frozenset(s.id for s in snap.spans)
    losses = tuple(x.temp_id for x in core.losses)
    excluded = frozenset(r for e in core.scope.exclusions for r in e.risk_ids)

    def check(reply: BaseModel) -> tuple[str, ...]:
        out = cast(Stage1DispositionsOutput, reply)
        return rules.batch_problems(out, known, batch, losses, excluded)

    return check


def batch_calls(
    snap: Snapshot, core: Stage1CoreOutput, held: Sequence[Sequence[str]]
) -> tuple[Call, ...]:
    return tuple(
        Call(
            batch_key(n),
            prompts.DISPOSITIONS_SYSTEM,
            prompts.dispositions_user(
                snap, core, batch, prompts.excluded_lines(core, batch)
            ),
            Stage1DispositionsOutput,
        )
        for n, batch in enumerate(held, 1)
    )


async def ask_batches(
    ctx: StageContext, snap: Snapshot, core: Stage1CoreOutput
) -> tuple[tuple[CallResult, ...], tuple[tuple[str, ...], ...]]:
    """One call per batch, run together, with the results in batch order."""
    held = batches(tuple(alias_of(snap).values()))
    calls = batch_calls(snap, core, held)
    checks = {
        c.key: batch_checker(snap, core, b) for c, b in zip(calls, held, strict=True)
    }
    results = await gather_checked(ctx, calls, lambda c: checks[c.key])
    return results, held


def merged_output(
    core: Stage1CoreOutput,
    results: Sequence[CallResult],
    held: Sequence[Sequence[str]],
):
    """The full reply: the core with the dispositions of every batch."""
    replies = [cast(Stage1DispositionsOutput, r.output) for r in results]
    dispositions = rules.merged_batches(held, replies, core.scope.exclusions)
    return rules.widened(core).model_copy(update={"risk_dispositions": dispositions})
