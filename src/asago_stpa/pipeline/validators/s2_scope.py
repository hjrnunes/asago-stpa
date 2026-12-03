"""Stage 2 scope validators: the checks a scope reply must pass and the pure
resolution of the reply into the scopes and the records a promotion adds.

`scope_problems` lists what the model can fix by replying again. `resolve` turns
an accepted reply into the final scopes. A reply lists only the entities and
actions it overrides; an id it leaves out keeps the rules' proposal and reason.
An action a probe promotes becomes environment state, an action a probe leaves
unresolved stays outside the scope and is reported, and every other action keeps
the scope the reply gave it or, left out, the one the rules proposed.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import NamedTuple

from asago_stpa.logic.scoping import (
    Proposal,
    holders_of,
    propose_actions,
    propose_entities,
    recipients_of,
)
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.schemas.s2 import (
    ProbeOut,
    Stage2ScopeOutput,
)
from asago_stpa.pipeline.validators.common import (
    blank_problems,
    repeated,
    unknown_refs,
)
from asago_stpa.vocabulary.load import load_agent_test

SYSTEM_UNDER_TEST = "system_under_test"
UNDER_TEST = "under_test"
HELD_SCOPES = (UNDER_TEST, "environment_control")
OUTSIDE = "outside_scope"
PROMOTIONS = ("promote_as_agent_action", "promote_as_inbound_flow")


def _interventions(vocabulary) -> frozenset[str]:
    return frozenset(
        i.name
        for i in (*vocabulary.play, *vocabulary.set_up.state, *vocabulary.set_up.faults)
    )


def _held_by(snap: Snapshot) -> dict[str, frozenset[str]]:
    by_holder: dict[str, set[str]] = {}
    for a in snap.allocations:
        by_holder.setdefault(a.holder, set()).add(a.responsibility)
    return {k: frozenset(v) for k, v in by_holder.items()}


@dataclass(frozen=True)
class ScopeFrame:
    """What a scope reply may name: the entities and actions, who holds and who
    receives each action, the responsibilities each
    entity holds, the spans, and the words of the agent-test vocabulary."""

    entities: frozenset[str]
    actions: frozenset[str]
    proposed_entities: Mapping[str, str]
    proposed_actions: Mapping[str, str]
    holders: Mapping[str, frozenset[str]]
    targets: Mapping[str, frozenset[str]]
    held: Mapping[str, frozenset[str]]
    spans: frozenset[str]
    interventions: frozenset[str]
    observables: frozenset[str]

    @property
    def rules_outside(self) -> frozenset[str]:
        return frozenset(a for a, s in self.proposed_actions.items() if s == OUTSIDE)

    @classmethod
    def of(cls, snap: Snapshot) -> "ScopeFrame":
        vocabulary = load_agent_test()
        return cls(
            entities=frozenset(e.id for e in snap.entities),
            actions=frozenset(a.id for a in snap.control_actions),
            proposed_entities={p.id: p.scope for p in propose_entities(snap)},
            proposed_actions={p.id: p.scope for p in propose_actions(snap)},
            holders={a.id: holders_of(snap, a) for a in snap.control_actions},
            targets={a.id: recipients_of(snap, a.id) for a in snap.control_actions},
            held=_held_by(snap),
            spans=frozenset(s.id for s in snap.spans),
            interventions=_interventions(vocabulary),
            observables=frozenset(i.name for i in vocabulary.observe),
        )


def _listed_once(
    label: str, used: tuple[str, ...], known: frozenset[str]
) -> tuple[str, ...]:
    """Problems of a list of overrides: an id that does not exist or appears twice."""
    stray = unknown_refs(used, known)
    twice = repeated(used)
    return (
        *((f"{label}: names no such id: {', '.join(stray)}",) if stray else ()),
        *((f"{label}: repeats {', '.join(twice)}",) if twice else ()),
    )


def _each_once(
    label: str, used: tuple[str, ...], known: frozenset[str]
) -> tuple[str, ...]:
    """Problems of a list that must name every id of `known` exactly once."""
    absent = tuple(sorted(known - frozenset(used)))
    return (
        *_listed_once(label, used, known),
        *((f"{label}: leaves out {', '.join(absent)}",) if absent else ()),
    )


def entity_problems(out: Stage2ScopeOutput, frame: ScopeFrame) -> tuple[str, ...]:
    return (
        *_listed_once(
            "entities", tuple(e.entity_ref for e in out.entities), frame.entities
        ),
        *blank_problems(
            "entities.reason", ((e.entity_ref, e.reason) for e in out.entities)
        ),
    )


def entity_scopes(out: Stage2ScopeOutput, frame: ScopeFrame) -> dict[str, str]:
    """The scope of every entity: the rules' proposal, or the reply's override."""
    return {**frame.proposed_entities, **{e.entity_ref: e.scope for e in out.entities}}


def action_scopes(out: Stage2ScopeOutput, frame: ScopeFrame) -> dict[str, str]:
    """The scope of every action: the rules' proposal, or the reply's override."""
    return {**frame.proposed_actions, **{a.action_ref: a.scope for a in out.actions}}


def sut_of(out: Stage2ScopeOutput, frame: ScopeFrame) -> frozenset[str]:
    return frozenset(
        e
        for e, scope in entity_scopes(out, frame).items()
        if scope == SYSTEM_UNDER_TEST
    )


def _misfit(action_ref: str, scope: str, sut: frozenset[str], frame: ScopeFrame) -> str:
    """What is wrong with the scope of one action, or an empty text."""
    agent_held = bool(frame.holders.get(action_ref, frozenset()) & sut)
    reaches_agent = bool(frame.targets.get(action_ref, frozenset()) & sut)
    if scope == UNDER_TEST and not agent_held:
        return f"{action_ref} is under_test, but no entity under test issues it"
    if scope != UNDER_TEST and agent_held:
        return (
            f"{action_ref} is issued by an entity under test, so it is under_test "
            "whatever it does (a tool call, a spoken statement, an escalation, a "
            "refusal or an omission)"
        )
    if scope == "environment_control" and not reaches_agent:
        return (
            f"{action_ref} is environment_control, but it acts on no entity under test"
        )
    return ""


def action_problems(out: Stage2ScopeOutput, frame: ScopeFrame) -> tuple[str, ...]:
    sut = sut_of(out, frame)
    misfits = tuple(
        found
        for ref, scope in action_scopes(out, frame).items()
        if ref in frame.actions and (found := _misfit(ref, scope, sut, frame))
    )
    return (
        *_listed_once(
            "actions", tuple(a.action_ref for a in out.actions), frame.actions
        ),
        *blank_problems(
            "actions.reason", ((a.action_ref, a.reason) for a in out.actions)
        ),
        *(f"actions: {m}" for m in misfits),
    )


def required_probes(out: Stage2ScopeOutput, frame: ScopeFrame) -> frozenset[str]:
    """The actions a probe must cover: every action the rules proposed outside the
    scope that the reply does not give under_test or environment_control, and every
    other action the reply gives outside_scope. Those two scopes are checked against
    who issues the action and who it acts on (`_misfit`), so a probe cannot add to
    them and never changes them."""
    exempt = frozenset(a.action_ref for a in out.actions if a.scope in HELD_SCOPES)
    outside = frozenset(a.action_ref for a in out.actions if a.scope == OUTSIDE)
    return ((frame.rules_outside - exempt) | outside) & frame.actions


def _shape_problems(p: ProbeOut) -> tuple[str, ...]:
    promoted = p.outcome in PROMOTIONS
    wants_action = p.outcome == "promote_as_agent_action"
    wants_flow = p.outcome == "promote_as_inbound_flow"
    return (
        *(
            (f"probe {p.action_ref}: {p.outcome} needs new_action only",)
            if wants_action and (p.new_action is None or p.new_flow is not None)
            else ()
        ),
        *(
            (f"probe {p.action_ref}: {p.outcome} needs new_flow only",)
            if wants_flow and (p.new_flow is None or p.new_action is not None)
            else ()
        ),
        *(
            (f"probe {p.action_ref}: {p.outcome} adds no record",)
            if not promoted and (p.new_action or p.new_flow)
            else ()
        ),
    )


def _evidence_problems(p: ProbeOut, frame: ScopeFrame) -> tuple[str, ...]:
    """A promotion needs a causal link, an intervention and an observable."""
    if p.outcome not in PROMOTIONS:
        return ()
    label = f"probe {p.action_ref}"
    return (
        *blank_problems("probes.causal_link", ((p.action_ref, p.causal_link),)),
        *(
            ()
            if p.intervention in frame.interventions
            else (
                f"{label}: intervention must be one of "
                f"{', '.join(sorted(frame.interventions))}",
            )
        ),
        *(
            ()
            if p.observable in frame.observables
            else (
                f"{label}: observable must be one of "
                f"{', '.join(sorted(frame.observables))}",
            )
        ),
    )


def _new_action_problems(
    p: ProbeOut, sut: frozenset[str], frame: ScopeFrame
) -> tuple[str, ...]:
    a = p.new_action
    if p.outcome != "promote_as_agent_action" or a is None:
        return ()
    label = f"probe {p.action_ref}: new_action"
    own = frame.held.get(a.holder_ref, frozenset())
    return (
        *(
            ()
            if a.holder_ref in sut
            else (f"{label}.holder_ref must be an entity under test",)
        ),
        *(
            ()
            if a.target_ref in frame.entities
            else (f"{label}.target_ref names no entity",)
        ),
        *(
            ()
            if a.issuer_responsibility_refs and set(a.issuer_responsibility_refs) <= own
            else (
                f"{label}.issuer_responsibility_refs must name responsibilities of "
                "its holder",
            )
        ),
        *blank_problems("probes.new_action.label", ((p.action_ref, a.label),)),
    )


def _new_flow_problems(
    p: ProbeOut, sut: frozenset[str], frame: ScopeFrame, outside: frozenset[str]
) -> tuple[str, ...]:
    f = p.new_flow
    if p.outcome != "promote_as_inbound_flow" or f is None:
        return ()
    label = f"probe {p.action_ref}: new_flow"
    return (
        *(
            ()
            if f.sink_ref in sut
            else (f"{label}.sink_ref must be an entity under test",)
        ),
        *(
            ()
            if f.source_ref is None or f.source_ref in frame.entities
            else (f"{label}.source_ref names no entity",)
        ),
        *(
            (
                f"{label}.source_ref is outside_scope in your reply; name an "
                "entity in scope, or null",
            )
            if f.source_ref in outside
            else ()
        ),
        *blank_problems("probes.item_label", ((p.action_ref, f.item_label),)),
    )


def extra_probes(out: Stage2ScopeOutput, frame: ScopeFrame) -> tuple[str, ...]:
    """The probed actions that need none: real actions that neither the rules nor
    the reply put outside the scope. The stage drops these with a finding rather than
    asking again; an unknown id is still a problem."""
    needed = required_probes(out, frame)
    used = frozenset(p.action_ref for p in out.probes)
    return tuple(sorted((used & frame.actions) - needed))


def without_extra_probes(
    out: Stage2ScopeOutput, frame: ScopeFrame
) -> Stage2ScopeOutput:
    extra = frozenset(extra_probes(out, frame))
    return out.model_copy(
        update={"probes": tuple(p for p in out.probes if p.action_ref not in extra)}
    )


def probe_problems(out: Stage2ScopeOutput, frame: ScopeFrame) -> tuple[str, ...]:
    out = without_extra_probes(out, frame)
    sut = sut_of(out, frame)
    outside = frozenset(
        e for e, scope in entity_scopes(out, frame).items() if scope == OUTSIDE
    )
    used = tuple(p.action_ref for p in out.probes)
    spans = unknown_refs((s for p in out.probes for s in p.spans), frame.spans)
    return (
        *_each_once("probes", used, required_probes(out, frame)),
        *blank_problems(
            "probes.reason", ((p.action_ref, p.reason) for p in out.probes)
        ),
        *((f"probes.spans: names no such span: {', '.join(spans)}",) if spans else ()),
        *(
            problem
            for p in out.probes
            for problem in (
                *_shape_problems(p),
                *_evidence_problems(p, frame),
                *_new_action_problems(p, sut, frame),
                *_new_flow_problems(p, sut, frame, outside),
            )
        ),
    )


def scope_problems(out: Stage2ScopeOutput, frame: ScopeFrame) -> tuple[str, ...]:
    """Everything a scope reply must fix before it stands."""
    return (
        *entity_problems(out, frame),
        *action_problems(out, frame),
        *probe_problems(out, frame),
    )


# Resolution.


class Decision(NamedTuple):
    """The final scope of one entity or action with the reason that stands."""

    id: str
    proposed: str
    scope: str
    reason: str
    probe: ProbeOut | None = None


@dataclass(frozen=True)
class Resolved:
    """The scopes after the probes, the promotions to add and the actions left
    unresolved."""

    entities: tuple[Decision, ...]
    actions: tuple[Decision, ...]
    promotions: tuple[ProbeOut, ...]
    unresolved: tuple[ProbeOut, ...]


def _decide(
    proposals: Iterable[Proposal], given: Mapping[str, tuple[str, str]]
) -> tuple[Decision, ...]:
    return tuple(
        Decision(p.id, p.scope, *given.get(p.id, (p.scope, p.reason)))
        for p in proposals
    )


def _probe_decision(d: Decision, probe: ProbeOut | None) -> Decision:
    """A probed action is environment state when the probe promotes it and
    outside the scope otherwise, whatever scope the reply gave it, except that an
    action the reply scoped under_test or environment_control keeps that scope."""
    if probe is None or d.scope in HELD_SCOPES:
        return d
    scope = "environment_state" if probe.outcome in PROMOTIONS else OUTSIDE
    return Decision(d.id, d.proposed, scope, probe.reason, probe)


def resolve(
    entities: tuple[Proposal, ...],
    actions: tuple[Proposal, ...],
    out: Stage2ScopeOutput,
) -> Resolved:
    """The final scopes. A probe outcome of promotion or unresolved decides the
    scope of its action; every other scope is the one the reply gave."""
    probes = {p.action_ref: p for p in out.probes}
    given_entities = {e.entity_ref: (e.scope, e.reason) for e in out.entities}
    given_actions = {a.action_ref: (a.scope, a.reason) for a in out.actions}
    decided = _decide(actions, given_actions)
    return Resolved(
        entities=_decide(entities, given_entities),
        actions=tuple(_probe_decision(d, probes.get(d.id)) for d in decided),
        promotions=tuple(p for p in out.probes if p.outcome in PROMOTIONS),
        unresolved=tuple(p for p in out.probes if p.outcome == "unresolved"),
    )
