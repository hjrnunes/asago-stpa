"""Stage 3b validators: what a process-dynamics reply says about the structure of
its target (domain constraints, value orders and action transitions), over the
variables and actions that stage 3 already wrote."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import cast

from pydantic import BaseModel

from asago_stpa.logic.constraints import satisfiability_problems
from asago_stpa.logic.fsm import FsmFacts, fsm_problems
from asago_stpa.model.base import cube
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import ActionTransition, DomainConstraint, VarEffect
from asago_stpa.pipeline.schemas.s3 import (
    ActionTransitionOut,
    Stage3DynamicsOutput,
    StateOut,
    ValueOrderOut,
)
from asago_stpa.pipeline.validators.common import (
    blank_problems,
    check_spans,
    repeated,
)
from asago_stpa.pipeline.validators.s3 import actions_issued_by

Domains = Mapping[str, tuple[str, ...]]


@dataclass(frozen=True)
class DynamicsFrame:
    """What one controller's dynamics reply may refer to: its own actions, the
    domains of its variables, every action and event, and the source spans."""

    controller: str
    own_actions: frozenset[str]
    facts: FsmFacts
    spans: frozenset[str]


def domains_of(snap: Snapshot, controller: str) -> dict[str, tuple[str, ...]]:
    """The domain of each variable of `controller` that lists two or more values,
    in variable order, its values sorted."""
    stated = {c.subject: c.scope.items for c in snap.claims if c.attribute == "domain"}
    return {
        v.id: tuple(sorted(stated[v.id]))
        for v in snap.variables
        if v.subject == controller and len(stated.get(v.id, ())) >= 2
    }


def needs_dynamics(snap: Snapshot, controller: str) -> bool:
    """Whether the dynamics call is made: the controller issues an action, or has
    two variables with a domain to relate."""
    return (
        bool(actions_issued_by(snap, controller))
        or len(domains_of(snap, controller)) >= 2
    )


def dynamics_frame_of(snap: Snapshot, controller: str) -> DynamicsFrame:
    actions = frozenset(a.id for a in snap.control_actions)
    events = (
        actions
        | frozenset(i.id for i in snap.information_items)
        | frozenset(v.id for v in snap.variables)
    )
    facts = FsmFacts(actions, domains_of(snap, controller), events)
    return DynamicsFrame(
        controller=controller,
        own_actions=actions_issued_by(snap, controller),
        facts=facts,
        spans=frozenset(s.id for s in snap.spans),
    )


def merged(states: Iterable[StateOut]) -> dict[str, frozenset[str]]:
    """The values of each variable the states name, a variable named twice
    holding the union."""
    found: dict[str, set[str]] = {}
    for s in states:
        found.setdefault(s.variable_ref, set()).update(s.values)
    return {var: frozenset(values) for var, values in found.items()}


def constraint_records(
    out: Stage3DynamicsOutput, controller: str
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


def transition_records(out: Stage3DynamicsOutput) -> tuple[ActionTransition, ...]:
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
    out: Stage3DynamicsOutput, controller: str, domains: Domains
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
    records = constraint_records(out, controller)
    return (*reasons, *twice, *satisfiability_problems(domains, records))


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


def order_problems(out: Stage3DynamicsOutput, domains: Domains) -> tuple[str, ...]:
    return tuple(
        p for n, o in enumerate(out.value_orders) for p in _order_problem(n, o, domains)
    )


def transition_problems(
    out: Stage3DynamicsOutput, frame: DynamicsFrame
) -> tuple[str, ...]:
    """The problems of the transitions: an action the controller does not issue,
    and everything `fsm_problems` finds."""
    foreign = tuple(
        f"action_transitions[{n}]: {t.action_ref} is not an action of "
        f"{frame.controller}"
        for n, t in enumerate(out.action_transitions)
        if t.action_ref not in frame.own_actions
    )
    found = fsm_problems(
        transition_records(out),
        frame.facts,
        constraint_records(out, frame.controller),
    )
    return (*foreign, *found)


def span_problems(out: Stage3DynamicsOutput, known: frozenset[str]) -> tuple[str, ...]:
    """The problems of the spans each constraint, order and transition cites."""
    return tuple(
        p
        for label, items in (
            ("domain_constraints", out.domain_constraints),
            ("value_orders", out.value_orders),
            ("action_transitions", out.action_transitions),
        )
        for n, item in enumerate(items)
        for p in check_spans(f"{label}[{n}]", item.spans, known)
    )


def dynamics_problems(
    out: Stage3DynamicsOutput, frame: DynamicsFrame
) -> tuple[str, ...]:
    """Every problem of a dynamics reply: references, values, order and spans."""
    return (
        *constraint_problems(out, frame.controller, frame.facts.domains),
        *order_problems(out, frame.facts.domains),
        *transition_problems(out, frame),
        *span_problems(out, frame.spans),
    )


def dynamics_check(frame: DynamicsFrame) -> Callable[[BaseModel], tuple[str, ...]]:
    """The `check` of `ask` for one controller's dynamics call."""

    def check(out: BaseModel) -> tuple[str, ...]:
        return dynamics_problems(cast(Stage3DynamicsOutput, out), frame)

    return check
