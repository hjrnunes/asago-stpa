"""Stage 3b validators: what a process-dynamics reply says about the structure of
its target (domain constraints, value orders and action transitions), over the
variables and actions that stage 3 already wrote."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import cast

from pydantic import BaseModel

from asago_stpa.logic.constraints import satisfiability_problems
from asago_stpa.logic.fsm import FsmFacts, fsm_problems
from asago_stpa.logic.taint import untrusted_variables
from asago_stpa.model.base import cube
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import ActionTransition, DomainConstraint, VarEffect
from asago_stpa.pipeline.schemas.s3 import (
    ActionTransitionOut,
    DomainConstraintOut,
    ItemClassificationOut,
    Stage3DynamicsOutput,
    StateOut,
    ValueOrderOut,
    VarDynamicsOut,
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
    tainted: frozenset[str] = frozenset()
    items: frozenset[str] = frozenset()
    entities: frozenset[str] = frozenset()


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
        tainted=config_tainted(snap, controller),
        items=frozenset(i.id for i in snap.information_items),
        entities=frozenset(e.id for e in snap.entities),
    )


def config_actors(snap: Snapshot, controller: str) -> frozenset[str]:
    """The in-boundary people who configure the controller and never talk with it:
    they hold a responsibility that issues an environment_control action sent to
    the controller, and no action of the controller is sent to them. A person the
    controller answers is a conversation partner, who can write anything."""
    people = {e.id for e in snap.entities if e.kind == "human" and e.in_boundary}
    issuing = _configuring_responsibilities(snap, controller)
    eligible = people - _addressed_by(snap, controller)
    return frozenset(
        al.holder
        for al in snap.allocations
        if al.responsibility in issuing and al.holder in eligible
    )


def _addressed_by(snap: Snapshot, controller: str) -> frozenset[str]:
    """The elements that actions of the controller are sent to."""
    mine = actions_issued_by(snap, controller)
    return frozenset(str(c.recipient) for c in snap.control_flows if c.action in mine)


def _configuring_responsibilities(snap: Snapshot, controller: str) -> frozenset[str]:
    """The responsibilities that issue an environment_control action sent to the
    controller."""
    configuring = frozenset(
        s.action for s in snap.action_scopes if s.scope == "environment_control"
    ) & frozenset(c.action for c in snap.control_flows if c.recipient == controller)
    return frozenset(
        r for a in snap.control_actions if a.id in configuring for r in a.issuers
    )


def config_tainted(snap: Snapshot, controller: str) -> frozenset[str]:
    """The variables an outsider can set, for the deployment_config guard: what
    `untrusted_variables` finds when the people who only configure the controller
    count as software of the system, not as outsiders. A configuration item that
    an outsider flow also carries stays tainted."""
    admins = config_actors(snap, controller)
    if not admins:
        return untrusted_variables(snap)
    entities = tuple(
        e.model_copy(update={"kind": "software"}) if e.id in admins else e
        for e in snap.entities
    )
    return untrusted_variables(snap.model_copy(update={"entities": entities}))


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
        _constraint_record(n, c, controller)
        for n, c in enumerate(out.domain_constraints)
    )


def _constraint_record(
    n: int, c: DomainConstraintOut, controller: str
) -> DomainConstraint:
    return DomainConstraint(
        id=f"domain_constraints[{n}]",
        controller=controller,
        forbids=cube(merged(c.forbids)),
        reason=c.reason,
        basis="inference",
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


def _produced(out: Stage3DynamicsOutput) -> frozenset[str]:
    return frozenset(s.variable_ref for t in out.action_transitions for s in t.produces)


def _origin_problems(
    label: str, entry: VarDynamicsOut, frame: DynamicsFrame, produced: frozenset[str]
) -> tuple[str, ...]:
    """What would make an origin hide a state an agent test can reach: an action
    writes the variable but the origin is not its own effect, or the origin is a
    deployment setting for a variable an outsider can set."""
    var = entry.variable_ref
    found = []
    if var in produced and entry.origin != "action_effect":
        found.append(
            f"{label}: an action produces {var}, so its origin is action_effect"
        )
    if entry.origin == "deployment_config" and var in frame.tainted:
        found.append(
            f"{label}: {var} is fed by content an outsider writes, "
            "so its origin is not deployment_config"
        )
    return tuple(found)


def _entry_problems(
    n: int, entry: VarDynamicsOut, frame: DynamicsFrame, produced: frozenset[str]
) -> tuple[str, ...]:
    label = f"variable_dynamics[{n}]"
    domain = frame.facts.domains.get(entry.variable_ref)
    if domain is None:
        return (f"{label}: unknown variable {entry.variable_ref}",)
    stray = tuple(v for v in entry.initial_values if v not in domain)
    outside = (
        (
            f"{label}: initial_values {', '.join(stray)} are not values of "
            f"{entry.variable_ref} ({', '.join(domain)})",
        )
        if stray
        else ()
    )
    return (
        *outside,
        *_origin_problems(label, entry, frame, produced),
        *check_spans(label, entry.spans, frame.spans),
    )


def var_dynamics_problems(
    out: Stage3DynamicsOutput, frame: DynamicsFrame
) -> tuple[str, ...]:
    """The problems of the variable dynamics: an unknown variable, a value outside
    the domain, a variable listed twice, an origin that would hide a reachable
    state, and bad spans."""
    produced = _produced(out)
    twice = tuple(
        f"variable_dynamics: {var} listed more than once"
        for var in repeated(e.variable_ref for e in out.variable_dynamics)
    )
    return (
        *(
            p
            for n, e in enumerate(out.variable_dynamics)
            for p in _entry_problems(n, e, frame, produced)
        ),
        *twice,
    )


def valid_var_dynamics(
    out: Stage3DynamicsOutput, frame: DynamicsFrame
) -> tuple[tuple[VarDynamicsOut, ...], tuple[tuple[str, str], ...]]:
    """The entries that have no problem, the first of a variable listed twice,
    and a (variable, message) note for each entry dropped."""
    produced = _produced(out)
    kept: dict[str, VarDynamicsOut] = {}
    dropped: list[tuple[str, str]] = []
    for n, entry in enumerate(out.variable_dynamics):
        issues = _entry_problems(n, entry, frame, produced)
        if entry.variable_ref in kept:
            issues = (*issues, f"{entry.variable_ref} is listed more than once")
        if issues:
            dropped.append((entry.variable_ref, issues[0]))
        else:
            kept[entry.variable_ref] = entry
    return tuple(kept.values()), tuple(dropped)


def _classification_problems(
    n: int, entry: ItemClassificationOut, frame: DynamicsFrame
) -> tuple[str, ...]:
    label = f"item_classifications[{n}]"
    unknown_item = (
        ()
        if entry.item_ref in frame.items
        else (f"{label}: unknown item {entry.item_ref}",)
    )
    unknown_owner = (
        (f"{label}: unknown owner {entry.owner_ref}",)
        if entry.owner_ref is not None and entry.owner_ref not in frame.entities
        else ()
    )
    return (
        *unknown_item,
        *unknown_owner,
        *check_spans(label, entry.spans, frame.spans),
    )


def item_classification_problems(
    out: Stage3DynamicsOutput, frame: DynamicsFrame
) -> tuple[str, ...]:
    """The problems of the item classifications: an unknown item or owner, an item
    listed twice, and bad spans."""
    twice = tuple(
        f"item_classifications: {item} listed more than once"
        for item in repeated(e.item_ref for e in out.item_classifications)
    )
    return (
        *(
            p
            for n, e in enumerate(out.item_classifications)
            for p in _classification_problems(n, e, frame)
        ),
        *twice,
    )


def valid_item_classifications(
    out: Stage3DynamicsOutput, frame: DynamicsFrame, held: frozenset[str]
) -> tuple[tuple[ItemClassificationOut, ...], tuple[tuple[str, str], ...]]:
    """The entries that have no problem and name an item no other controller
    classified (`held`), the first of an item listed twice, and an (item, message)
    note for each entry dropped. An item classified before is left out without a
    note."""
    kept: dict[str, ItemClassificationOut] = {}
    dropped: list[tuple[str, str]] = []
    for n, entry in enumerate(out.item_classifications):
        issues = _classification_problems(n, entry, frame)
        if entry.item_ref in kept:
            issues = (*issues, f"{entry.item_ref} is listed more than once")
        if issues:
            dropped.append((entry.item_ref, issues[0]))
        elif entry.item_ref not in held:
            kept[entry.item_ref] = entry
    return tuple(kept.values()), tuple(dropped)


def dynamics_problems(
    out: Stage3DynamicsOutput, frame: DynamicsFrame, final: bool = False
) -> tuple[str, ...]:
    """Every problem of a dynamics reply: references, values, order and spans.
    The last attempt finds none: `filtered_dynamics` drops each unsound item with
    a note, and the stage drops an unsound variable dynamics or item
    classification with a finding, instead of losing the whole reply."""
    if final:
        return ()
    own = (
        *constraint_problems(out, frame.controller, frame.facts.domains),
        *order_problems(out, frame.facts.domains),
        *transition_problems(out, frame),
        *span_problems(out, frame.spans),
    )
    return (
        *own,
        *var_dynamics_problems(out, frame),
        *item_classification_problems(out, frame),
    )


# The last attempt: keep each sound item, drop each unsound one with a note.

Notes = tuple[str, ...]


def _stripped_spans[T: (DomainConstraintOut, ValueOrderOut, ActionTransitionOut)](
    label: str, items: tuple[T, ...], known: frozenset[str]
) -> tuple[tuple[T, ...], Notes]:
    kept: list[T] = []
    notes: list[str] = []
    for n, item in enumerate(items):
        unknown = tuple(s for s in item.spans if s not in known)
        if unknown:
            notes.append(f"{label}[{n}]: unknown spans {', '.join(unknown)} removed")
            item = item.model_copy(
                update={"spans": tuple(s for s in item.spans if s in known)}
            )
        kept.append(item)
    return tuple(kept), tuple(notes)


def valid_value_orders(
    out: Stage3DynamicsOutput, domains: Domains
) -> tuple[tuple[ValueOrderOut, ...], Notes]:
    """The orders that have no problem, the first of a variable listed twice,
    and a note for each order dropped."""
    kept: dict[str, ValueOrderOut] = {}
    notes: list[str] = []
    for n, order in enumerate(out.value_orders):
        issues = _order_problem(n, order, domains)
        if order.variable_ref in kept:
            issues = (*issues, f"value_orders[{n}]: {order.variable_ref} listed twice")
        if issues:
            notes.append(f"value order dropped: {issues[0]}")
        else:
            kept[order.variable_ref] = order
    return tuple(kept.values()), tuple(notes)


def _constraint_issues(
    n: int, c: DomainConstraintOut, controller: str, domains: Domains
) -> tuple[str, ...]:
    label = f"domain_constraints[{n}]"
    blank = () if c.reason.strip() else (f"{label}: the reason is blank",)
    again = repeated(s.variable_ref for s in c.forbids)
    twice = (f"{label}: {', '.join(again)} listed more than once",) if again else ()
    record = _constraint_record(n, c, controller)
    return (*blank, *twice, *satisfiability_problems(domains, (record,)))


def _problem_count(
    items: tuple[DomainConstraintOut, ...], controller: str, domains: Domains
) -> int:
    records = tuple(_constraint_record(n, c, controller) for n, c in enumerate(items))
    return len(satisfiability_problems(domains, records))


def _without(
    items: tuple[DomainConstraintOut, ...], at: int
) -> tuple[DomainConstraintOut, ...]:
    return (*items[:at], *items[at + 1 :])


def _best_drop(
    items: tuple[DomainConstraintOut, ...], controller: str, domains: Domains
) -> int:
    """The position whose removal leaves the fewest problems; the last one on a
    tie, so an earlier constraint, which the model gave first, stays."""
    return min(
        reversed(range(len(items))),
        key=lambda at: _problem_count(_without(items, at), controller, domains),
    )


def _satisfiable(
    items: tuple[DomainConstraintOut, ...], controller: str, domains: Domains
) -> tuple[tuple[DomainConstraintOut, ...], Notes]:
    """Drop constraints one at a time until the rest leave every value of every
    domain a feasible row. Each round drops one, so as many rounds as
    constraints is a bound, and the empty set is always sound."""
    notes: list[str] = []
    for _ in range(len(items)):
        records = tuple(
            _constraint_record(n, c, controller) for n, c in enumerate(items)
        )
        found = satisfiability_problems(domains, records)
        if not found:
            break
        at = _best_drop(items, controller, domains)
        notes.append(
            f"domain constraint dropped ({items[at].reason.strip()}): {found[0]}"
        )
        items = _without(items, at)
    return items, tuple(notes)


def valid_domain_constraints(
    out: Stage3DynamicsOutput, controller: str, domains: Domains
) -> tuple[tuple[DomainConstraintOut, ...], Notes]:
    """The constraints that have no problem alone and, with the fewest dropped,
    leave every domain value a feasible row, and a note for each one dropped."""
    notes: list[str] = []
    sound: list[DomainConstraintOut] = []
    for n, c in enumerate(out.domain_constraints):
        issues = _constraint_issues(n, c, controller, domains)
        if issues:
            notes.append(f"domain constraint dropped: {issues[0]}")
        else:
            sound.append(c)
    kept, more = _satisfiable(tuple(sound), controller, domains)
    return kept, (*notes, *more)


def valid_action_transitions(
    out: Stage3DynamicsOutput, frame: DynamicsFrame
) -> tuple[tuple[ActionTransitionOut, ...], Notes]:
    """The transitions that, added one by one in order, leave no problem: an
    action the controller does not issue, an unknown reference, a loop of
    `precedes` or a required state the constraints forbid. A note for each
    transition dropped."""
    kept: list[ActionTransitionOut] = []
    notes: list[str] = []
    for n, t in enumerate(out.action_transitions):
        trial = out.model_copy(update={"action_transitions": (*kept, t)})
        found = transition_problems(trial, frame)
        if found:
            notes.append(f"action transition {n} of {t.action_ref} dropped: {found[0]}")
        else:
            kept.append(t)
    return tuple(kept), tuple(notes)


def filtered_dynamics(
    out: Stage3DynamicsOutput, frame: DynamicsFrame
) -> tuple[Stage3DynamicsOutput, Notes]:
    """The reply with every unsound constraint, order and transition removed, and
    a note for each removal. Unknown spans are removed from the items that cite
    them. The transitions are judged against the constraints that stay."""
    domains = frame.facts.domains
    constraints, n1 = _stripped_spans(
        "domain_constraints", out.domain_constraints, frame.spans
    )
    orders, n2 = _stripped_spans("value_orders", out.value_orders, frame.spans)
    moves, n3 = _stripped_spans(
        "action_transitions", out.action_transitions, frame.spans
    )
    spanned = out.model_copy(
        update={
            "domain_constraints": constraints,
            "value_orders": orders,
            "action_transitions": moves,
        }
    )
    kept_dc, n4 = valid_domain_constraints(spanned, frame.controller, domains)
    kept_vo, n5 = valid_value_orders(spanned, domains)
    base = spanned.model_copy(
        update={"domain_constraints": kept_dc, "value_orders": kept_vo}
    )
    kept_at, n6 = valid_action_transitions(base, frame)
    result = base.model_copy(update={"action_transitions": kept_at})
    return result, (*n1, *n2, *n3, *n4, *n5, *n6)


def dynamics_check(
    frame: DynamicsFrame, final: bool = False
) -> Callable[[BaseModel], tuple[str, ...]]:
    """The `check` of `ask` for one controller's dynamics call; with `final`,
    the check of the last attempt."""

    def check(out: BaseModel) -> tuple[str, ...]:
        return dynamics_problems(cast(Stage3DynamicsOutput, out), frame, final)

    return check
