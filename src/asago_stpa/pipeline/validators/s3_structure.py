"""Stage 3 validators for what a process-model reply says about the structure of
its target: domain constraints, value orders and action transitions."""

from collections.abc import Iterable, Mapping, Sequence

from asago_stpa.logic.constraints import satisfiability_problems
from asago_stpa.logic.fsm import FsmFacts, fsm_problems
from asago_stpa.model.base import cube
from asago_stpa.model.structure import ActionTransition, DomainConstraint, VarEffect
from asago_stpa.pipeline.schemas.s3 import (
    ActionTransitionOut,
    Stage3ProcessModelOutput,
    StateOut,
    ValueOrderOut,
)
from asago_stpa.pipeline.validators.common import blank_problems, repeated

Domains = Mapping[str, tuple[str, ...]]


def domains_of(out: Stage3ProcessModelOutput) -> dict[str, tuple[str, ...]]:
    """The domain of each variable of the reply, by temp id."""
    return {v.temp_id: tuple(v.domain_values) for v in out.variables}


def merged(states: Iterable[StateOut]) -> dict[str, frozenset[str]]:
    """The values of each variable the states name, a variable named twice
    holding the union."""
    found: dict[str, set[str]] = {}
    for s in states:
        found.setdefault(s.variable_ref, set()).update(s.values)
    return {var: frozenset(values) for var, values in found.items()}


def constraint_records(
    out: Stage3ProcessModelOutput, controller: str
) -> tuple[DomainConstraint, ...]:
    """The constraints of the reply as records, labelled by their position."""
    return tuple(
        DomainConstraint(
            id=f"domain_constraints[{n}]",
            controller=controller,
            forbids=cube(merged(c.forbids)),
            reason=c.reason,
            basis="inference",
        )
        for n, c in enumerate(out.domain_constraints)
    )


def transition_records(out: Stage3ProcessModelOutput) -> tuple[ActionTransition, ...]:
    """The transitions of the reply as records, labelled by their position."""
    return tuple(_transition(n, t) for n, t in enumerate(out.action_transitions))


def _transition(n: int, t: ActionTransitionOut) -> ActionTransition:
    return ActionTransition(
        id=f"action_transitions[{n}]",
        action=t.action_ref,
        requires_state=cube(merged(t.requires_state)),
        produces=tuple(
            VarEffect(variable=var, values=values)
            for var, values in sorted(merged(t.produces).items())
        ),
        precedes=tuple(dict.fromkeys(t.precedes)),
        terminal=t.terminal,
        deadline_after=tuple(dict.fromkeys(t.deadline_after)),
        basis="inference",
    )


def constraint_problems(
    out: Stage3ProcessModelOutput, controller: str
) -> tuple[str, ...]:
    reasons = blank_problems(
        "domain_constraints.reason",
        ((f"[{n}]", c.reason) for n, c in enumerate(out.domain_constraints)),
    )
    twice = tuple(
        f"domain_constraints[{n}]: {', '.join(again)} listed more than once"
        for n, c in enumerate(out.domain_constraints)
        if (again := repeated(s.variable_ref for s in c.forbids))
    )
    return (
        *reasons,
        *twice,
        *satisfiability_problems(domains_of(out), constraint_records(out, controller)),
    )


def _order_problem(n: int, order: ValueOrderOut, domains: Domains) -> tuple[str, ...]:
    label = f"value_orders[{n}]"
    domain = domains.get(order.variable_ref)
    if domain is None:
        return (f"{label}: unknown variable {order.variable_ref}",)
    values = tuple(dict.fromkeys(order.ordered_values))
    problems = []
    if len(values) < 2 or len(values) != len(order.ordered_values):
        problems.append(f"{label}: give at least two different ordered_values")
    if not set(values) <= set(domain):
        problems.append(
            f"{label}: ordered_values must be values of {order.variable_ref} "
            f"({', '.join(domain)})"
        )
    if not order.scale.strip():
        problems.append(f"{label}: name the scale the values are ordered on")
    return tuple(problems)


def order_problems(out: Stage3ProcessModelOutput) -> tuple[str, ...]:
    domains = domains_of(out)
    return tuple(
        p for n, o in enumerate(out.value_orders) for p in _order_problem(n, o, domains)
    )


def transition_problems(
    out: Stage3ProcessModelOutput,
    controller: str,
    own: frozenset[str],
    facts: FsmFacts,
) -> tuple[str, ...]:
    """The problems of the transitions: an action the controller does not issue,
    and everything `fsm_problems` finds."""
    foreign = tuple(
        f"action_transitions[{n}]: {t.action_ref} is not an action of {controller}"
        for n, t in enumerate(out.action_transitions)
        if t.action_ref not in own
    )
    found = fsm_problems(
        transition_records(out),
        facts,
        constraint_records(out, controller),
    )
    return (*foreign, *found)


def structure_problems(
    out: Stage3ProcessModelOutput,
    controller: str,
    own: frozenset[str],
    known: Sequence[frozenset[str]],
) -> tuple[str, ...]:
    """Every problem of the three structure tables of a reply. `known` holds the
    control actions and the events a deadline may name."""
    facts = FsmFacts(actions=known[0], domains=domains_of(out), events=known[1])
    return (
        *constraint_problems(out, controller),
        *order_problems(out),
        *transition_problems(out, controller, own, facts),
    )


def without_structure(out: Stage3ProcessModelOutput) -> Stage3ProcessModelOutput:
    """The reply with no constraint, order or transition."""
    return out.model_copy(
        update={"domain_constraints": (), "value_orders": (), "action_transitions": ()}
    )


def _renamed(state: StateOut, remap: Mapping[str, str]) -> StateOut:
    ref = state.variable_ref
    return state.model_copy(update={"variable_ref": remap.get(ref, ref)})


def _transition_renamed(
    t: ActionTransitionOut, remap: Mapping[str, str]
) -> ActionTransitionOut:
    return t.model_copy(
        update={
            "requires_state": tuple(_renamed(s, remap) for s in t.requires_state),
            "produces": tuple(_renamed(s, remap) for s in t.produces),
        }
    )


def remapped(
    out: Stage3ProcessModelOutput, remap: Mapping[str, str]
) -> Stage3ProcessModelOutput:
    """The reply with each variable ref renamed by `remap`, after variables merge."""
    constraints = tuple(
        c.model_copy(update={"forbids": tuple(_renamed(s, remap) for s in c.forbids)})
        for c in out.domain_constraints
    )
    orders = tuple(
        o.model_copy(update={"variable_ref": remap.get(o.variable_ref, o.variable_ref)})
        for o in out.value_orders
    )
    return out.model_copy(
        update={
            "domain_constraints": constraints,
            "value_orders": orders,
            "action_transitions": tuple(
                _transition_renamed(t, remap) for t in out.action_transitions
            ),
        }
    )
