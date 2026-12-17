"""Stage 3b: the dynamics of each controller's process model.

One call per controller runs concurrently after stage 3 wrote the variables, and
names, over their canonical ids, the combinations of states that cannot occur,
the variables whose values form a scale, and what each control action requires,
produces and precedes. A controller with no action and fewer than two variables
that list a domain has nothing to relate and is skipped.
"""

import asyncio

from asago_stpa.logic.constraints import MAX_DOMAIN_CONSTRAINTS, minimal_positions
from asago_stpa.model.base import ProvenanceRef, cube
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import (
    ActionTransition,
    DomainConstraint,
    ItemClassification,
    ValueOrder,
    VarDynamics,
    VarEffect,
)
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.calls import Call, CallResult, ask, record_calls
from asago_stpa.pipeline.prompts.s3 import dynamics_prompt
from asago_stpa.pipeline.schemas.s3 import DomainConstraintOut, Stage3DynamicsOutput
from asago_stpa.pipeline.stage import StageContext
from asago_stpa.pipeline.stages.s3_common import (
    CONSTRAINTS_REDUCED_RULE,
    DYNAMICS_ITEM_RULE,
    ITEM_CLASSIFICATION_RULE,
    STRUCTURE_RULE,
    VAR_DYNAMICS_RULE,
    answer_ref,
    basis_of,
    evidence_of,
    with_findings,
)
from asago_stpa.pipeline.validators.s3_structure import (
    dynamics_check,
    dynamics_frame_of,
    filtered_dynamics,
    merged,
    needs_dynamics,
    valid_item_classifications,
    valid_var_dynamics,
)

Origin = tuple[ProvenanceRef, ...]


def reduced_constraints(
    out: Stage3DynamicsOutput,
) -> tuple[tuple[DomainConstraintOut, ...], int, int]:
    """The constraints that no other one subsumes, at most
    `MAX_DOMAIN_CONSTRAINTS`, with the number dropped as subsumed and as over
    the cap."""
    given = out.domain_constraints
    minimal = minimal_positions([cube(merged(c.forbids)) for c in given])
    kept = minimal[:MAX_DOMAIN_CONSTRAINTS]
    return (
        tuple(given[i] for i in kept),
        len(given) - len(minimal),
        len(minimal) - len(kept),
    )


def add_constraints(
    snap: Snapshot, controller: str, out: Stage3DynamicsOutput, origin: Origin
) -> Snapshot:
    """One domain constraint per constraint of the reply that is not redundant,
    and one finding when some were dropped."""
    kept, subsumed, capped = reduced_constraints(out)
    ids = new_ids(snap, "DomainConstraint", len(kept))
    records = [
        DomainConstraint(
            id=i,
            controller=controller,
            forbids=cube(merged(c.forbids)),
            reason=c.reason.strip(),
            basis=basis_of(c.spans),
            evidence=evidence_of(c.spans),
            derived_from=origin,
        )
        for i, c in zip(ids, kept, strict=True)
    ]
    snap = with_added(snap, *records)
    if not subsumed and not capped:
        return snap
    message = (
        f"The domain constraints of {controller} were reduced to {len(kept)}: "
        f"{subsumed} implied by a simpler one, {capped} over the cap of "
        f"{MAX_DOMAIN_CONSTRAINTS}."
    )
    return with_findings(
        snap, CONSTRAINTS_REDUCED_RULE, [((controller,), message)], origin
    )


def add_orders(snap: Snapshot, out: Stage3DynamicsOutput, origin: Origin) -> Snapshot:
    """One value order per order of the reply."""
    ids = new_ids(snap, "ValueOrder", len(out.value_orders))
    records = [
        ValueOrder(
            id=i,
            variable=o.variable_ref,
            ordered_values=tuple(dict.fromkeys(o.ordered_values)),
            scale=o.scale.strip(),
            basis=basis_of(o.spans),
            evidence=evidence_of(o.spans),
            derived_from=origin,
        )
        for i, o in zip(ids, out.value_orders, strict=True)
    ]
    return with_added(snap, *records)


def add_transitions(
    snap: Snapshot, out: Stage3DynamicsOutput, origin: Origin
) -> Snapshot:
    """One action transition per transition of the reply."""
    ids = new_ids(snap, "ActionTransition", len(out.action_transitions))
    records = [
        ActionTransition(
            id=i,
            action=t.action_ref,
            requires_state=cube(merged(t.requires_state)),
            produces=tuple(
                VarEffect(variable=var, values=values)
                for var, values in sorted(merged(t.produces).items())
            ),
            precedes=tuple(dict.fromkeys(t.precedes)),
            terminal=t.terminal,
            deadline_after=tuple(dict.fromkeys(t.deadline_after)),
            basis=basis_of(t.spans),
            evidence=evidence_of(t.spans),
            derived_from=origin,
        )
        for i, t in zip(ids, out.action_transitions, strict=True)
    ]
    return with_added(snap, *records)


def add_var_dynamics(
    snap: Snapshot, controller: str, out: Stage3DynamicsOutput, origin: Origin
) -> Snapshot:
    """One record per valid entry of the reply, and one finding per entry dropped:
    an entry that would hide a state an agent test can reach never stays."""
    kept, dropped = valid_var_dynamics(out, dynamics_frame_of(snap, controller))
    ids = new_ids(snap, "VarDynamics", len(kept))
    records = [
        VarDynamics(
            id=i,
            variable=e.variable_ref,
            origin=e.origin,
            initial_values=tuple(dict.fromkeys(e.initial_values)),
            basis=basis_of(e.spans),
            evidence=evidence_of(e.spans),
            derived_from=origin,
        )
        for i, e in zip(ids, kept, strict=True)
    ]
    snap = with_added(snap, *records)
    gaps = [
        ((variable,), f"The dynamics of {variable} were dropped: {why}")
        for variable, why in dropped
    ]
    return with_findings(snap, VAR_DYNAMICS_RULE, gaps, origin)


def add_item_classifications(
    snap: Snapshot, controller: str, out: Stage3DynamicsOutput, origin: Origin
) -> Snapshot:
    """One record per valid classification of the reply for an item no earlier
    controller classified, and one finding per entry dropped."""
    held = frozenset(c.item for c in snap.item_classifications)
    kept, dropped = valid_item_classifications(
        out, dynamics_frame_of(snap, controller), held
    )
    ids = new_ids(snap, "ItemClassification", len(kept))
    records = [
        ItemClassification(
            id=i,
            item=e.item_ref,
            sensitivity=e.sensitivity,
            scope=e.scope,
            owner_entity=e.owner_ref,
            basis=basis_of(e.spans),
            evidence=evidence_of(e.spans),
            derived_from=origin,
        )
        for i, e in zip(ids, kept, strict=True)
    ]
    snap = with_added(snap, *records)
    gaps = [
        ((item,), f"The classification of {item} was dropped: {why}")
        for item, why in dropped
    ]
    return with_findings(snap, ITEM_CLASSIFICATION_RULE, gaps, origin)


def write_dynamics(snap: Snapshot, result: CallResult) -> Snapshot:
    """The records of one controller's dynamics reply, or one finding when it
    failed."""
    controller = result.call.subjects[0]
    out = result.output
    if not isinstance(out, Stage3DynamicsOutput):
        message = (
            f"The process dynamics of {controller} were not obtained: {result.reason}"
        )
        return with_findings(snap, STRUCTURE_RULE, [((controller,), message)], ())
    origin = answer_ref(snap, result.call.key)
    out, notes = filtered_dynamics(out, dynamics_frame_of(snap, controller))
    gaps = [((controller,), f"The dynamics of {controller}: {n}") for n in notes]
    snap = with_findings(snap, DYNAMICS_ITEM_RULE, gaps, origin)
    snap = add_constraints(snap, controller, out, origin)
    snap = add_orders(snap, out, origin)
    snap = add_transitions(snap, out, origin)
    snap = add_var_dynamics(snap, controller, out, origin)
    return add_item_classifications(snap, controller, out, origin)


def dynamics_call(snap: Snapshot, controller: str) -> Call:
    system, user = dynamics_prompt(snap, controller)
    key = QuestionKey(action="stage3_process_dynamics", subject=controller, scope="")
    return Call(key, system, user, Stage3DynamicsOutput, (controller,))


async def add_dynamics(
    snap: Snapshot, ctx: StageContext, controllers: tuple[str, ...]
) -> Snapshot:
    """The dynamics of every controller that has some to state."""
    wanted = tuple(c for c in controllers if needs_dynamics(snap, c))
    calls = [dynamics_call(snap, c) for c in wanted]
    frames = [dynamics_frame_of(snap, c) for c in wanted]
    results = await asyncio.gather(
        *(
            ask(ctx, call, dynamics_check(frame), dynamics_check(frame, final=True))
            for call, frame in zip(calls, frames, strict=True)
        )
    )
    ordered = sorted(results, key=lambda r: r.call.key.text())
    snap = record_calls(snap, ordered)
    for result in ordered:
        snap = write_dynamics(snap, result)
    return snap
