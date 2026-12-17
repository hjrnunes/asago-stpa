"""The guarded process-model FSM of a target: what each control action needs,
produces and precedes.

`fsm_problems` checks what a model proposes. `envelope_of` reads the recorded
transitions of a snapshot and says which events come before an action, which
come after it, and which are deadlines. A snapshot with no transition that
touches the action has no FSM for it: the envelope says so and lists nothing,
and a caller falls back to what it did without the FSM.
"""

import itertools
import math
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from asago_stpa.invariants import InvariantError
from asago_stpa.logic.claim_state import active_claims
from asago_stpa.logic.constraints import feasible_row_count
from asago_stpa.logic.graph import adjacency, node_count, reach
from asago_stpa.logic.taint import direct_untrusted_flows, indirect_untrusted_flows
from asago_stpa.memo import per_object
from asago_stpa.model.base import CAId, Cube, CubeEntry, VarId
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


# Which states a session can reach, and what that says about a UCA.

MAX_STATES = 1024
# A state lists (variable, value) for each tracked variable, sorted by variable.
State = tuple[tuple[str, str], ...]
ReachabilityKind = Literal["runtime_testable", "deployment_only", "fsm_unreachable"]
# The controller of a constraint that holds for every controller.
ANY_CONTROLLER = ""


@dataclass(frozen=True)
class ReachabilityResult:
    """What the transitions let a session reach, over the variables that the
    controller's own actions set and whose start is known.

    `reachable_states` is empty when nothing is known: no such variable, or too
    many states. Every reader treats that as "everything may happen".
    `witnesses` holds, for each reachable state, the shortest sequence of
    actions from the start of a session.
    """

    reachable_states: tuple[State, ...] = ()
    inferred_constraints: tuple[DomainConstraint, ...] = ()
    witnesses: Mapping[State, tuple[CAId, ...]] = field(default_factory=dict)


def tracked_starts(snap: Snapshot) -> dict[str, tuple[str, ...]]:
    """The values each tracked variable holds when a session starts, for the
    variables that an action sets and whose start is stated, sorted by variable."""
    found = {
        d.variable: tuple(sorted(set(d.initial_values)))
        for d in snap.variable_dynamics
        if d.origin == "action_effect" and d.initial_values
    }
    return dict(sorted(found.items()))


def _state(values: Mapping[str, str]) -> State:
    return tuple(sorted(values.items()))


def _ordered_transitions(
    snap: Snapshot, excluded: frozenset[str]
) -> tuple[ActionTransition, ...]:
    return tuple(
        sorted(
            (t for t in snap.action_transitions if t.action not in excluded),
            key=lambda t: (t.action, t.id),
        )
    )


def _enabled(state: Mapping[str, str], t: ActionTransition) -> bool:
    """Whether the state meets what the transition requires of the tracked
    variables; a variable that is not tracked says nothing."""
    return all(state[e.var] in e.values for e in t.requires_state if e.var in state)


def _successors(state: Mapping[str, str], t: ActionTransition) -> tuple[State, ...]:
    """The states after the transition: each tracked variable it produces takes
    any of its values, the others keep theirs."""
    effects = tuple(
        (e.variable, tuple(sorted(e.values))) for e in t.produces if e.variable in state
    )
    names = tuple(var for var, _ in effects)
    options = itertools.product(*(values for _, values in effects))
    return tuple(
        _state({**state, **dict(zip(names, combo, strict=True))}) for combo in options
    )


def _moves(
    state: State, transitions: Sequence[ActionTransition]
) -> tuple[tuple[State, str], ...]:
    held = dict(state)
    return tuple(
        (after, t.action)
        for t in transitions
        if _enabled(held, t)
        for after in _successors(held, t)
    )


def _starts(tracked: Mapping[str, tuple[str, ...]]) -> tuple[State, ...]:
    names = tuple(tracked)
    combos = itertools.product(*tracked.values())
    return tuple(sorted(_state(dict(zip(names, c, strict=True))) for c in combos))


def _grow(
    layer: Sequence[State],
    seen: dict[State, tuple[CAId, ...]],
    transitions: Sequence[ActionTransition],
) -> list[State]:
    """Add to `seen` the states one action after the states of `layer`, each
    with the way that first reached it, and return them."""
    found: list[State] = []
    for state in layer:
        for after, action in _moves(state, transitions):
            if after not in seen:
                seen[after] = (*seen[state], action)
                found.append(after)
    return found


def _explore(
    snap: Snapshot, excluded: frozenset[str], max_states: int
) -> dict[State, tuple[CAId, ...]]:
    """Breadth-first search from the start states, in sorted order, so the first
    way found to a state is a shortest one. Empty when nothing is tracked or the
    states would pass `max_states`."""
    tracked = tracked_starts(snap)
    if not tracked or math.prod(len(v) for v in tracked.values()) > max_states:
        return {}
    transitions = _ordered_transitions(snap, excluded)
    seen: dict[State, tuple[CAId, ...]] = {s: () for s in _starts(tracked)}
    layer = tuple(seen)
    for _ in range(max_states + 1):
        found = _grow(layer, seen, transitions)
        if len(seen) > max_states:
            return {}
        if not found:
            return seen
        layer = tuple(sorted(found))
    raise InvariantError("the state search did not end within its bound")


def _domain(snap: Snapshot, variable: str) -> frozenset[str]:
    claims = (
        c
        for c in active_claims(snap, variable, "domain")
        if c.polarity == "asserts" and c.status == "known"
    )
    return frozenset(v for c in claims for v in c.scope.items)


def _moved_values(t: ActionTransition, variable: str) -> set[str]:
    """The values a transition requires or produces for a variable."""
    produced = (v for e in t.produces if e.variable == variable for v in e.values)
    required = (v for e in t.requires_state if e.var == variable for v in e.values)
    return {*produced, *required}


def _universe(snap: Snapshot, variable: str) -> tuple[str, ...]:
    """The values of a tracked variable: its stated domain and every value a
    transition or start names for it."""
    named = {
        v
        for d in snap.variable_dynamics
        if d.variable == variable
        for v in d.initial_values
    }
    for t in snap.action_transitions:
        named |= _moved_values(t, variable)
    return tuple(sorted(_domain(snap, variable) | named))


def _unseen(
    first: str,
    second: str,
    seen: frozenset[tuple[tuple[str, str], tuple[str, str]]],
    values: Mapping[str, tuple[str, ...]],
) -> tuple[DomainConstraint, ...]:
    """One constraint for each value of `first` with values of `second` that no
    reachable state shows beside it."""
    found = []
    for a in values[first]:
        missing = frozenset(
            b for b in values[second] if ((first, a), (second, b)) not in seen
        )
        if missing:
            found.append((a, missing))
    return tuple(
        DomainConstraint(
            id=f"DC-fsm-{first}-{second}-{n}",
            controller=ANY_CONTROLLER,
            forbids=(
                CubeEntry(var=first, values=frozenset({a})),
                CubeEntry(var=second, values=missing),
            ),
            reason="no sequence of actions from the start of a session reaches "
            "this combination",
            basis="inference",
        )
        for n, (a, missing) in enumerate(found)
    )


def _implied(snap: Snapshot, states: Sequence[State]) -> tuple[DomainConstraint, ...]:
    """The pairs of values of two tracked variables that no reachable state
    shows, as constraints."""
    names = tuple(var for var, _ in states[0])
    values = {var: _universe(snap, var) for var in names}
    seen = frozenset(p for s in states for p in itertools.combinations(s, 2))
    return tuple(
        c
        for first, second in itertools.combinations(names, 2)
        for c in _unseen(first, second, seen, values)
    )


def explore_states(snap: Snapshot, max_states: int = MAX_STATES) -> ReachabilityResult:
    """The reachable states of the tracked variables, with a shortest witness for
    each and the constraints they imply. Nothing is known (the empty result) when
    no variable is tracked or the states pass `max_states`."""
    witnesses = _explore(snap, frozenset(), max_states)
    if not witnesses:
        return ReachabilityResult()
    states = tuple(sorted(witnesses))
    return ReachabilityResult(states, _implied(snap, states), witnesses)


@per_object
def reachability(snap: Snapshot) -> ReachabilityResult:
    """`explore_states` of the snapshot, kept for the last few snapshots."""
    return explore_states(snap)


def _deployment_blocked(snap: Snapshot, uca: UCA) -> bool:
    """Whether the UCA's context needs a setting of the deployment that differs
    from every value the setting holds when a session starts."""
    fixed = {
        d.variable: frozenset(d.initial_values)
        for d in snap.variable_dynamics
        if d.origin == "deployment_config" and d.initial_values
    }
    return any(
        e.var in fixed and fixed[e.var].isdisjoint(e.values) for e in uca.context
    )


def _context_on(uca: UCA, reach_: ReachabilityResult) -> Cube:
    """The entries of the UCA's context that name a tracked variable."""
    if not reach_.reachable_states:
        return ()
    tracked = {var for var, _ in reach_.reachable_states[0]}
    return tuple(e for e in uca.context if e.var in tracked)


def _meets(state: State, entries: Cube) -> bool:
    held = dict(state)
    return all(held[e.var] in e.values for e in entries)


def _matching(uca: UCA, reach_: ReachabilityResult) -> tuple[State, ...]:
    entries = _context_on(uca, reach_)
    return tuple(s for s in reach_.reachable_states if _meets(s, entries))


def uca_reachability(
    snap: Snapshot, uca: UCA, reach: ReachabilityResult
) -> ReachabilityKind:
    """`deployment_only` when the context needs a deployment setting that never
    holds at the start of a session, `fsm_unreachable` when no reachable state
    meets the context, else `runtime_testable`. Missing facts leave a UCA
    testable."""
    if _deployment_blocked(snap, uca):
        return "deployment_only"
    if reach.reachable_states and not _matching(uca, reach):
        return "fsm_unreachable"
    return "runtime_testable"


def witness_for(
    snap: Snapshot, uca: UCA, reach: ReachabilityResult
) -> tuple[CAId, ...]:
    """The shortest sequence of actions from the start of a session to a state
    that meets the UCA's context; empty when the start meets it or nothing is
    known."""
    matching = _matching(uca, reach)
    if not matching:
        return ()
    best = min(matching, key=lambda s: (len(reach.witnesses[s]), s))
    return reach.witnesses[best]


def reachable_without(
    snap: Snapshot,
    action: str,
    excluded_action: str,
    reach: ReachabilityResult,
    max_states: int = MAX_STATES,
) -> bool:
    """Whether `action` can run in some state a session reaches without ever
    running `excluded_action`. True when nothing is known."""
    if not reach.reachable_states:
        return True
    states = _explore(snap, frozenset({excluded_action}), max_states)
    own = _transition_of(snap, action)
    return not states or own is None or any(_enabled(dict(s), own) for s in states)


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
