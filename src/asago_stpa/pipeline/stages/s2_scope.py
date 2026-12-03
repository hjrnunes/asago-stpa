"""Stage 2, last step: scope the structure to what an agent test can reach.

Rules propose a scope for every entity and control action (`logic/scoping.py`).
One call, `stage2_scope_structure`, lists only the proposals it overrides, each
with a reason, and probes every action outside the scope. A promotion adds an action of
the agent or an information flow into it, never an unsafe control action. Code
then makes sure that an action which acts on the agent at run time has a flow
that tells the agent, and records the scopes. A reply that never validates
leaves the rules' proposal standing, with a finding for each action left outside.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import cast

from pydantic import BaseModel

from asago_stpa.logic.scoping import (
    Proposal,
    holders_of,
    propose_actions,
    propose_entities,
    recipients_of,
)
from asago_stpa.model.base import Placeholder, ProvenanceRef
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import (
    ActionScope,
    ControlAction,
    ControlFlow,
    EntityScope,
    InformationFlow,
    InformationItem,
)
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.calls import Call, CallResult, ask, record_calls
from asago_stpa.pipeline.prompts import s2 as prompts
from asago_stpa.pipeline.schemas.s2 import ProbeOut, Stage2ScopeOutput
from asago_stpa.pipeline.stage import StageContext
from asago_stpa.pipeline.validators import s2_scope as rules
from asago_stpa.pipeline.validators.s1 import (
    Note,
    answer_of,
    basis_of,
    evidence_of,
    findings_of,
    provenance_of,
)

NO_SOURCE = Placeholder(
    missing="the sources do not say where this information comes from"
)
SCOPE_KEY = QuestionKey(
    action="stage2_scope_structure", subject="doc-use-case", scope=""
)
SYSTEM_UNDER_TEST = "system_under_test"
UNDER_TEST = "under_test"
ENVIRONMENT_CONTROL = "environment_control"
OUTSIDE = "outside_scope"

Derived = tuple[ProvenanceRef, ...]


def scope_checker(frame: rules.ScopeFrame):
    def check(reply: BaseModel) -> tuple[str, ...]:
        return rules.scope_problems(cast(Stage2ScopeOutput, reply), frame)

    return check


# Records a promotion adds.


def role_of(spans: Sequence[str]) -> str:
    return "descriptive" if spans else "proposed"


def agent_action(
    action_id: str, flow_id: str, probe: ProbeOut, derived: Derived
) -> tuple[ControlAction, ControlFlow]:
    """The action of the agent that a probe adds and the flow that carries it."""
    new = probe.new_action
    assert new is not None
    spans = probe.spans
    action = ControlAction(
        id=action_id,
        derived_from=derived,
        issuers=new.issuer_responsibility_refs,
        label=new.label,
        params=(),
        temporality="discrete",
        is_stop_command=False,
        role=role_of(spans),  # type: ignore[arg-type]
        basis=basis_of(spans),  # type: ignore[arg-type]
        evidence=evidence_of(spans),
        confirmed=True,
        seeded_from=None,
    )
    flow = ControlFlow(
        id=flow_id,
        derived_from=derived,
        action=action_id,
        recipient=new.target_ref,
        via=(),
        role=role_of(spans),  # type: ignore[arg-type]
        basis=basis_of(spans),  # type: ignore[arg-type]
        evidence=evidence_of(spans),
    )
    return action, flow


def promoted_actions(
    snap: Snapshot, probes: Sequence[ProbeOut], derived: Derived
) -> tuple[tuple[ControlAction | ControlFlow, ...], tuple[rules.Decision, ...]]:
    """The records and the scopes of the actions of the agent that probes add."""
    chosen = tuple(p for p in probes if p.new_action is not None)
    action_ids = new_ids(snap, "ControlAction", len(chosen))
    flow_ids = new_ids(snap, "ControlFlow", len(chosen))
    made = tuple(
        agent_action(a, f, p, derived)
        for p, a, f in zip(chosen, action_ids, flow_ids, strict=True)
    )
    decisions = tuple(
        rules.Decision(a, UNDER_TEST, UNDER_TEST, p.reason, p)
        for p, a in zip(chosen, action_ids, strict=True)
    )
    return tuple(r for pair in made for r in pair), decisions


def inbound_flow(
    item_id: str,
    flow_id: str,
    label: str,
    ends: tuple[str | Placeholder, str],
    derived: Derived,
    spans: Sequence[str] = (),
) -> tuple[InformationItem, InformationFlow]:
    """An information item and the flow that carries it to `ends[1]`."""
    return (
        InformationItem(id=item_id, derived_from=derived, label=label, describes=()),
        InformationFlow(
            id=flow_id,
            derived_from=derived,
            item=item_id,
            source=ends[0],
            sink=ends[1],
            role="proposed",
            basis=basis_of(spans),
            evidence=evidence_of(spans),
        ),
    )


def promoted_flows(
    snap: Snapshot, probes: Sequence[ProbeOut], derived: Derived
) -> tuple[InformationItem | InformationFlow, ...]:
    chosen = tuple(p for p in probes if p.new_flow is not None)
    item_ids = new_ids(snap, "InformationItem", len(chosen))
    flow_ids = new_ids(snap, "InformationFlow", len(chosen))
    records: list[InformationItem | InformationFlow] = []
    for probe, item_id, flow_id in zip(chosen, item_ids, flow_ids, strict=True):
        new = probe.new_flow
        assert new is not None
        ends = (new.source_ref or NO_SOURCE, new.sink_ref)
        records.extend(
            inbound_flow(item_id, flow_id, new.item_label, ends, derived, probe.spans)
        )
    return tuple(records)


# The signal into the agent.


def _free_flow(
    snap: Snapshot, holders: frozenset[str], target: str, spent: set[str]
) -> str | None:
    """A flow from a holder into `target` that no other action has used."""
    return next(
        (
            f.id
            for f in snap.information_flows
            if f.id not in spent
            and f.sink == target
            and (not holders or f.source in holders)
        ),
        None,
    )


def missing_signals(
    snap: Snapshot, controlling: Sequence[ControlAction], agents: frozenset[str]
) -> tuple[tuple[ControlAction, str, str | Placeholder], ...]:
    """The (action, agent, source) triples that have no flow of their own from the
    acting entity into the agent they act on. One flow tells one action, so a
    second action of the same holder needs a second flow. An action with no
    holder has no source to name, so any flow into the agent tells it, but only
    after the actions that name their holder have taken theirs."""
    held = [holders_of(snap, a) for a in controlling]
    order = sorted(range(len(controlling)), key=lambda i: not held[i])
    found: dict[tuple[int, str], tuple[ControlAction, str, str | Placeholder]] = {}
    spent: set[str] = set()
    for i in order:
        for target in sorted(recipients_of(snap, controlling[i].id) & agents):
            flow = _free_flow(snap, held[i], target, spent)
            if flow is not None:
                spent.add(flow)
                continue
            source = min(held[i], key=lambda h: (len(h), h)) if held[i] else NO_SOURCE
            found[(i, target)] = (controlling[i], target, source)
    return tuple(found[key] for key in sorted(found))


def signal_records(
    snap: Snapshot,
    controlling: Sequence[ControlAction],
    agents: frozenset[str],
    derived: Derived,
) -> tuple[InformationItem | InformationFlow, ...]:
    """A flow into each agent that an acting entity changes at run time, when the
    structure has none, so the process model can hold the mode or gate it sets."""
    missing = missing_signals(snap, controlling, agents)
    item_ids = new_ids(snap, "InformationItem", len(missing))
    flow_ids = new_ids(snap, "InformationFlow", len(missing))
    records: list[InformationItem | InformationFlow] = []
    for (action, target, source), item_id, flow_id in zip(
        missing, item_ids, flow_ids, strict=True
    ):
        label = f"the state set by: {action.label}"
        records.extend(inbound_flow(item_id, flow_id, label, (source, target), derived))
    return tuple(records)


# Scopes and findings.


def scope_records(
    snap: Snapshot, resolved: rules.Resolved, derived: Derived
) -> tuple[EntityScope | ActionScope, ...]:
    entity_ids = new_ids(snap, "EntityScope", len(resolved.entities))
    action_ids = new_ids(snap, "ActionScope", len(resolved.actions))
    entities = tuple(
        EntityScope(
            id=i,
            derived_from=derived,
            entity=d.id,
            proposed=d.proposed,  # type: ignore[arg-type]
            scope=d.scope,  # type: ignore[arg-type]
            reason=d.reason,
        )
        for i, d in zip(entity_ids, resolved.entities, strict=True)
    )
    actions = tuple(
        ActionScope(
            id=i,
            derived_from=derived,
            action=d.id,
            proposed=d.proposed,  # type: ignore[arg-type]
            scope=d.scope,  # type: ignore[arg-type]
            reason=d.reason,
            causal_link=None if d.probe is None else d.probe.causal_link,
            intervention=None if d.probe is None else d.probe.intervention,
            observable=None if d.probe is None else d.probe.observable,
        )
        for i, d in zip(action_ids, resolved.actions, strict=True)
    )
    return (*entities, *actions)


def unresolved_notes(
    snap: Snapshot, ids: Sequence[str], why: dict[str, str]
) -> tuple[Note, ...]:
    label = {a.id: a.label for a in snap.control_actions}
    return tuple(
        Note(
            "scope.unresolved",
            (i,),
            f"{i} ({label.get(i, i)}) stays outside the scope: {why[i]}",
        )
        for i in ids
    )


def dropped_notes(snap: Snapshot, ids: Sequence[str]) -> tuple[Note, ...]:
    label = {a.id: a.label for a in snap.control_actions}
    return tuple(
        Note(
            "scope.probe_dropped",
            (i,),
            f"The scope reply probed {i} ({label.get(i, i)}), which it does not "
            "leave outside the scope; the probe was dropped.",
        )
        for i in ids
    )


def emptiness_notes(snap: Snapshot) -> tuple[Note, ...]:
    """What stops the run when no agent or no action of the agent is in scope."""
    agents = any(s.scope == SYSTEM_UNDER_TEST for s in snap.entity_scopes)
    acted = any(s.scope == UNDER_TEST for s in snap.action_scopes)
    return (
        *(
            ()
            if agents
            else (
                Note(
                    "scope.no_system_under_test",
                    (),
                    "No entity is the AI agent under test, so no agent test can be "
                    "derived from this structure.",
                ),
            )
        ),
        *(
            ()
            if acted or not agents
            else (
                Note(
                    "scope.no_actions_under_test",
                    (),
                    "The AI agent under test issues no control action, so there is "
                    "nothing for an agent test to exercise.",
                ),
            )
        ),
    )


def lacks_agent_scope(snap: Snapshot) -> bool:
    """The stage 2 checkpoint: stop when the scope holds no agent under test or
    no action of one. A stage that recorded no scope does not stop here."""
    return bool(snap.entity_scopes) and bool(emptiness_notes(snap))


def fallback(entities: tuple[Proposal, ...], actions: tuple[Proposal, ...]):
    """The rules' proposal as the final scopes, when no reply stands."""
    keep = tuple(rules.Decision(p.id, p.scope, p.scope, p.reason) for p in entities)
    kept = tuple(rules.Decision(p.id, p.scope, p.scope, p.reason) for p in actions)
    return rules.Resolved(keep, kept, (), ())


def resolution(
    result: CallResult,
    entities: tuple[Proposal, ...],
    actions: tuple[Proposal, ...],
    frame: rules.ScopeFrame,
) -> tuple[rules.Resolved, dict[str, str]]:
    """The final scopes and, for each action left unresolved, why."""
    if result.output is None:
        why = "no scope review answered; the proposal of the rules stands"
        return fallback(entities, actions), {
            p.id: why for p in actions if p.scope == OUTSIDE
        }
    reply = rules.without_extra_probes(cast(Stage2ScopeOutput, result.output), frame)
    resolved = rules.resolve(entities, actions, reply)
    return resolved, {p.action_ref: p.reason for p in resolved.unresolved}


async def scope_structure(ctx: StageContext, snap: Snapshot) -> Snapshot:
    """`snap` with the scopes of its entities and actions, the records a promotion
    adds and the findings of what stays open."""
    entities, actions = propose_entities(snap), propose_actions(snap)
    frame = rules.ScopeFrame.of(snap)
    call = Call(
        SCOPE_KEY,
        prompts.SCOPE_SYSTEM,
        prompts.scope_user(snap, entities, actions),
        Stage2ScopeOutput,
    )
    check = scope_checker(frame)
    result = await ask(ctx, call, check, check)
    recorded = record_calls(snap, (result,))
    derived = provenance_of(answer_of(recorded, SCOPE_KEY))
    resolved, why = resolution(result, entities, actions, frame)
    dropped = (
        ()
        if result.output is None
        else rules.extra_probes(cast(Stage2ScopeOutput, result.output), frame)
    )
    return record_scope(recorded, resolved, why, derived, dropped)


def record_scope(
    snap: Snapshot,
    resolved: rules.Resolved,
    why: dict[str, str],
    derived: Derived,
    dropped: Sequence[str] = (),
) -> Snapshot:
    added, decisions = promoted_actions(snap, resolved.promotions, derived)
    snap = with_added(snap, *added)
    snap = with_added(snap, *promoted_flows(snap, resolved.promotions, derived))
    resolved = replace(resolved, actions=(*resolved.actions, *decisions))
    agents = frozenset(d.id for d in resolved.entities if d.scope == SYSTEM_UNDER_TEST)
    acting = frozenset(d.id for d in resolved.actions if d.scope == ENVIRONMENT_CONTROL)
    controlling = tuple(a for a in snap.control_actions if a.id in acting)
    snap = with_added(snap, *signal_records(snap, controlling, agents, derived))
    snap = with_added(snap, *scope_records(snap, resolved, derived))
    notes = (
        *unresolved_notes(snap, tuple(why), why),
        *dropped_notes(snap, dropped),
        *emptiness_notes(snap),
    )
    return with_added(snap, *findings_of(snap, notes, derived))
