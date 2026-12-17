"""The guarded process-model FSM of a target: what each control action needs,
produces and precedes.

`fsm_problems` checks what a model proposes. `envelope_of` reads the recorded
transitions of a snapshot and says which events come before an action, which
come after it, and which are deadlines. A snapshot with no transition that
touches the action has no FSM for it: the envelope says so and lists nothing,
and a caller falls back to what it did without the FSM.
"""

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from asago_stpa.logic.constraints import feasible_row_count
from asago_stpa.logic.graph import adjacency, node_count, reach
from asago_stpa.logic.taint import direct_untrusted_flows, indirect_untrusted_flows
from asago_stpa.model.base import CAId, CubeEntry, VarId
from asago_stpa.model.snapshot import Snapshot, find, get
from asago_stpa.model.structure import ActionTransition, DomainConstraint
from asago_stpa.model.ucas import UCA

Domains = Mapping[str, tuple[str, ...]]
Edge = tuple[str, str]
Stated = tuple[tuple[str, frozenset[str]], ...]


@dataclass(frozen=True)
class FsmFacts:
    """What a transition may name: control actions, the domains of the process
    model's variables, and the events a deadline may count from."""

    actions: frozenset[str]
    domains: Domains
    events: frozenset[str]


def _state_problems(
    label: str, what: str, stated: Stated, domains: Domains
) -> tuple[str, ...]:
    found: list[str] = []
    for var, values in stated:
        domain = domains.get(var)
        if domain is None:
            found.append(f"{label}: {what} names {var}, which is not a variable")
        elif not values or not values <= set(domain):
            found.append(
                f"{label}: {what} lists values outside the domain of {var} "
                f"({', '.join(domain)})"
            )
    return tuple(found)


def _unknown(
    label: str, what: str, refs: Iterable[str], known: Collection[str]
) -> tuple[str, ...]:
    stray = tuple(dict.fromkeys(r for r in refs if r not in known))
    return (f"{label}: {what} {', '.join(stray)} is not known",) if stray else ()


def _required(t: ActionTransition) -> Stated:
    return tuple((e.var, e.values) for e in t.requires_state)


def _produced(t: ActionTransition) -> Stated:
    return tuple((e.variable, e.values) for e in t.produces)


def _transition_problems(t: ActionTransition, facts: FsmFacts) -> tuple[str, ...]:
    loop = (
        (f"{t.id}: {t.action} cannot precede itself",) if t.action in t.precedes else ()
    )
    return (
        *_unknown(t.id, "action", (t.action,), facts.actions),
        *_unknown(t.id, "precedes", t.precedes, facts.actions),
        *_unknown(t.id, "deadline_after", t.deadline_after, facts.events),
        *_state_problems(t.id, "requires_state", _required(t), facts.domains),
        *_state_problems(t.id, "produces", _produced(t), facts.domains),
        *loop,
    )


def _repeated(transitions: Sequence[ActionTransition]) -> tuple[str, ...]:
    counts = Counter(t.action for t in transitions)
    return tuple(
        f"{action} has {n} transitions; give each action one"
        for action, n in sorted(counts.items())
        if n > 1
    )


def _edges(transitions: Sequence[ActionTransition]) -> tuple[Edge, ...]:
    return tuple(
        (t.action, p) for t in transitions for p in t.precedes if p != t.action
    )


def cyclic(edges: Sequence[Edge]) -> tuple[str, ...]:
    """The nodes that lie on a cycle of `edges`, sorted."""
    adj = adjacency(edges)
    bound = node_count(edges)
    return tuple(n for n in sorted(adj) if n in reach(adj[n], adj, bound))


def _cycle_problems(transitions: Sequence[ActionTransition]) -> tuple[str, ...]:
    found = cyclic(_edges(transitions))
    if not found:
        return ()
    return (f"precedes forms a cycle through {', '.join(found)}; order must not loop",)


def _reachable(t: ActionTransition, facts: FsmFacts, constraints) -> bool:
    """Whether some feasible state satisfies the transition's requires_state. A
    state the constraints leave no row is one the controller never meets."""
    narrowed = {
        var: tuple(v for v in facts.domains[var] if v in values)
        for var, values in _required(t)
    }
    columns = tuple(
        (var, narrowed.get(var, domain)) for var, domain in facts.domains.items()
    )
    return feasible_row_count(columns, constraints) > 0


def _unreachable_problems(
    transitions: Sequence[ActionTransition],
    facts: FsmFacts,
    constraints: Sequence[DomainConstraint],
) -> tuple[str, ...]:
    if not constraints:
        return ()
    return tuple(
        f"{t.id}: requires_state {t.action} needs is forbidden by the domain "
        "constraints, so the action can never run"
        for t in transitions
        if t.requires_state and not _reachable(t, facts, constraints)
    )


def fsm_problems(
    transitions: Sequence[ActionTransition],
    facts: FsmFacts,
    constraints: Sequence[DomainConstraint] = (),
) -> tuple[str, ...]:
    """What is wrong with proposed transitions: an unknown action, variable,
    value or event, an action that precedes itself, two transitions for one
    action, an order that loops, or a required state that the domain constraints
    forbid."""
    local = tuple(p for t in transitions for p in _transition_problems(t, facts))
    structure = (*_repeated(transitions), *_cycle_problems(transitions))
    if local:
        return (*local, *structure)
    return (*structure, *_unreachable_problems(transitions, facts, constraints))


# What a snapshot knows about the order around one action.


@dataclass(frozen=True)
class TimingEnvelope:
    """The events around one control action, from its transitions.

    `upstream_prereqs` come before it: actions that write what it requires or
    precede it, and the information items that describe what it requires.
    `downstream_forbidden` are the actions that follow it. `deadlines` are the
    events its deadline counts from and the terminal actions after it.
    `has_fsm` is false when no transition touches the action.
    """

    upstream_prereqs: frozenset[str] = frozenset()
    downstream_forbidden: frozenset[str] = frozenset()
    deadlines: frozenset[str] = frozenset()
    has_fsm: bool = False


def _transition_of(snap: Snapshot, action: str) -> ActionTransition | None:
    return next((t for t in snap.action_transitions if t.action == action), None)


def _required_vars(own: ActionTransition | None) -> frozenset[str]:
    return frozenset(e.var for e in own.requires_state) if own else frozenset()


def _writers(snap: Snapshot, variables: frozenset[str]) -> frozenset[str]:
    return frozenset(
        t.action
        for t in snap.action_transitions
        if variables & {e.variable for e in t.produces}
    )


def touches(snap: Snapshot, action: str) -> bool:
    """Whether some transition names the action, follows it or writes a variable
    it requires."""
    own = _transition_of(snap, action)
    named = any(
        t.action == action or action in t.precedes for t in snap.action_transitions
    )
    return named or bool(_writers(snap, _required_vars(own)))


def _chain(snap: Snapshot, action: str, reverse: bool) -> frozenset[str]:
    """The actions after `action` through `precedes` (before it, with `reverse`),
    `action` excluded."""
    edges = _edges(snap.action_transitions)
    adj = adjacency(edges, reverse=reverse)
    bound = node_count(edges, (action,))
    return reach(adj.get(action, ()), adj, bound) - {action}


def _feeding_items(snap: Snapshot, variables: frozenset[str]) -> frozenset[str]:
    return frozenset(
        i.id for i in snap.information_items if variables & set(i.describes)
    )


def envelope_of(snap: Snapshot, action: str) -> TimingEnvelope:
    """The timing envelope of `action` in the snapshot."""
    if not touches(snap, action):
        return TimingEnvelope()
    own = _transition_of(snap, action)
    required = _required_vars(own)
    after = _chain(snap, action, reverse=False)
    stated = frozenset(own.deadline_after) if own else frozenset()
    ended = frozenset(
        t.action for t in snap.action_transitions if t.terminal and t.action in after
    )
    return TimingEnvelope(
        upstream_prereqs=(
            (_writers(snap, required) | _chain(snap, action, reverse=True)) - {action}
            | _feeding_items(snap, required)
        ),
        downstream_forbidden=after,
        deadlines=stated | ended,
        has_fsm=True,
    )


# Which earlier action may have written the state a UCA needs.


@dataclass(frozen=True, slots=True)
class CausalChainHint:
    """One earlier action that writes a variable the UCA's context or its own
    required state names: a two-step cause, advisory only."""

    writer_action: CAId
    writer_label: str
    writer_scope: str
    variable: VarId
    variable_name: str
    written_values: tuple[str, ...]
    reader_action: CAId
    taint_channels: tuple[str, ...]


def _targets(snap: Snapshot, uca: UCA) -> dict[str, frozenset[str]]:
    """The values of each variable the UCA turns on: its context and the state
    its own transition requires, joined by variable."""
    own = _transition_of(snap, uca.action)
    entries = (*uca.context, *(own.requires_state if own else ()))
    merged: dict[str, frozenset[str]] = {}
    for entry in entries:
        merged[entry.var] = merged.get(entry.var, frozenset()) | entry.values
    return merged


def _hits(t: ActionTransition, targets: Mapping[str, frozenset[str]]) -> Stated:
    """What `t` produces that meets a target value: (variable, shared values)."""
    none: frozenset[str] = frozenset()
    shared = (
        (e.variable, e.values & targets.get(e.variable, none)) for e in t.produces
    )
    return tuple((var, values) for var, values in shared if values)


def _scope_of(snap: Snapshot, action: str) -> str:
    return next((s.scope for s in snap.action_scopes if s.action == action), "unscoped")


def _held_outside(snap: Snapshot, action: str) -> bool:
    """Whether an entity outside the boundary holds a duty that issues the action."""
    issuers = set(get(snap, action).issuers)
    outside = {e.id for e in snap.entities if not e.in_boundary}
    return any(
        a.holder in outside for a in snap.allocations if a.responsibility in issuers
    )


def _writer_probe(uca: UCA, t: ActionTransition, var: str) -> UCA:
    """A stand-in UCA of the writer, whose context is the state the writer reads
    and writes, so the taint helpers find the flows that feed its beliefs."""
    names = sorted({var, *(e.var for e in t.requires_state)})
    context = tuple(CubeEntry(var=n, values=frozenset()) for n in names)
    return uca.model_copy(update={"action": t.action, "context": context})


def _channels(
    snap: Snapshot, uca: UCA, t: ActionTransition, var: str, scope: str
) -> tuple[str, ...]:
    probe = _writer_probe(uca, t, var)
    found = {
        "external_actor": scope == "environment_state" or _held_outside(snap, t.action),
        "direct": bool(direct_untrusted_flows(snap, probe)),
        "indirect": bool(indirect_untrusted_flows(snap, probe)),
    }
    return tuple(sorted(k for k, on in found.items() if on))


def _name(snap: Snapshot, ref: str, field: str) -> str:
    return getattr(find(snap, ref), field, None) or ref


def _hint(
    snap: Snapshot, uca: UCA, t: ActionTransition, var: str, values: frozenset[str]
) -> CausalChainHint:
    scope = _scope_of(snap, t.action)
    return CausalChainHint(
        writer_action=t.action,
        writer_label=_name(snap, t.action, "label"),
        writer_scope=scope,
        variable=var,
        variable_name=_name(snap, var, "name"),
        written_values=tuple(sorted(values)),
        reader_action=uca.action,
        taint_channels=_channels(snap, uca, t, var, scope),
    )


def backward_causal_chains(snap: Snapshot, uca: UCA) -> tuple[CausalChainHint, ...]:
    """The actions, one step back, that write a state the UCA's action needs or
    its context names, sorted by writer then variable. A snapshot without
    transitions gives none."""
    targets = _targets(snap, uca)
    hints = {
        (t.action, var): _hint(snap, uca, t, var, values)
        for t in snap.action_transitions
        if t.action != uca.action
        for var, values in _hits(t, targets)
    }
    return tuple(hints[key] for key in sorted(hints))
