"""What stage 4 reads from the frozen snapshot of stages 1 to 3.

The functions are pure reads: the control actions to analyse, the controller of
an action, the context variables it may use and their value domains, and the
ids a reply may cite.
"""

from asago_stpa.logic.claim_state import active_claims
from asago_stpa.logic.constraints import feasible_row_count
from asago_stpa.logic.context_table import ROW_SEPARATOR
from asago_stpa.logic.fsm import reachability
from asago_stpa.logic.taint import direct_flow_ids
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import (
    Belief,
    ControlAction,
    DomainConstraint,
    Entity,
    ResponsibilityAllocation,
    ValueOrder,
    Variable,
)
from asago_stpa.pipeline.schemas.common import MAX_VALUES

Domains = tuple[tuple[str, tuple[str, ...]], ...]
MIN_VALUES = 2


def actions_of(snap: Snapshot) -> tuple[ControlAction, ...]:
    """The confirmed control actions that are under test, sorted by id. An
    action scoped as environment control, environment state or outside the scope
    gets no judgement, since a test never has the agent issue it."""
    tested = {s.action for s in snap.action_scopes if s.scope == "under_test"}
    return tuple(
        sorted(
            (a for a in snap.control_actions if a.confirmed and a.id in tested), key=_id
        )
    )


def _id(record: ControlAction) -> str:
    return record.id


def allocation_of(
    snap: Snapshot, responsibility: str | None
) -> ResponsibilityAllocation | None:
    """The last allocation of the responsibility, None when nobody holds it."""
    held = [a for a in snap.allocations if a.responsibility == responsibility]
    return held[-1] if held else None


def controller_of(snap: Snapshot, action: ControlAction) -> Entity | None:
    """The entity that holds the first issuing responsibility that has a holder."""
    found = (allocation_of(snap, issuer) for issuer in action.issuers)
    allocation = next((a for a in found if a is not None), None)
    if allocation is None:
        return None
    return next((e for e in snap.entities if e.id == allocation.holder), None)


def constraints_of(
    snap: Snapshot, action: ControlAction
) -> tuple[DomainConstraint, ...]:
    """The domain constraints of the controller of `action`."""
    controller = controller_of(snap, action)
    if controller is None:
        return ()
    return tuple(c for c in snap.domain_constraints if c.controller == controller.id)


def table_constraints(
    snap: Snapshot, action: ControlAction, columns: Domains
) -> tuple[DomainConstraint, ...]:
    """The constraints that prune the table of `action` over `columns`: the
    controller's own, plus the combinations that no run of actions reaches. The
    reached ones are left out when they would leave the table no row."""
    own = constraints_of(snap, action)
    inferred = reachability(snap).inferred_constraints
    both = (*own, *inferred)
    if not inferred or feasible_row_count(columns, both) == 0:
        return own
    return both


def orders_of(snap: Snapshot, columns: Domains) -> tuple[ValueOrder, ...]:
    """The value orders of the variables that are columns of a table."""
    named = {var for var, _ in columns}
    return tuple(o for o in snap.value_orders if o.variable in named)


def issuer_beliefs(snap: Snapshot, action: ControlAction) -> tuple[Belief, ...]:
    """The beliefs the issuing responsibilities hold."""
    return tuple(b for b in snap.beliefs if b.holder in action.issuers)


def domain_of(snap: Snapshot, variable: str) -> tuple[str, ...]:
    """The sorted values the active domain claims of `variable` assert."""
    claims = (
        c
        for c in active_claims(snap, variable, "domain")
        if c.polarity == "asserts" and c.status == "known"
    )
    return tuple(sorted({v for c in claims for v in c.scope.items}))


def _represented(snap: Snapshot, action: ControlAction) -> tuple[Variable, ...]:
    held = {v.id: v for v in snap.variables}
    return tuple(
        held[var]
        for b in issuer_beliefs(snap, action)
        for var in b.represents
        if var in held
    )


def _own(snap: Snapshot, action: ControlAction) -> tuple[Variable, ...]:
    controller = controller_of(snap, action)
    if controller is None:
        return ()
    return tuple(v for v in snap.variables if v.subject == controller.id)


def variables_of(snap: Snapshot, action: ControlAction) -> tuple[Variable, ...]:
    """The variables the controller's beliefs represent, then those that describe
    the controller, each once, in snapshot order within each group."""
    both = (*_represented(snap, action), *_own(snap, action))
    return tuple({v.id: v for v in both}.values())


def usable(domain: tuple[str, ...]) -> bool:
    """Whether a domain gives a column of a context table."""
    return MIN_VALUES <= len(domain) <= MAX_VALUES and not any(
        ROW_SEPARATOR in value for value in domain
    )


def candidates(snap: Snapshot, action: ControlAction) -> Domains:
    """The variables a context table may use, each with its domain."""
    graded = ((v.id, domain_of(snap, v.id)) for v in variables_of(snap, action))
    return tuple((var, domain) for var, domain in graded if usable(domain))


def left_out(snap: Snapshot, action: ControlAction) -> tuple[tuple[str, str], ...]:
    """The (variable, reason) pairs for the variables no column can use."""
    graded = ((v.id, domain_of(snap, v.id)) for v in variables_of(snap, action))
    return tuple(
        (var, why_unusable(domain)) for var, domain in graded if not usable(domain)
    )


def why_unusable(domain: tuple[str, ...]) -> str:
    """Why a domain gives no column."""
    if not domain:
        return "no source states its domain"
    if any(ROW_SEPARATOR in value for value in domain):
        return f"a value holds {ROW_SEPARATOR!r}"
    return f"it has {len(domain)} values; a column holds {MIN_VALUES} to {MAX_VALUES}"


def inbound_events(snap: Snapshot, action: ControlAction) -> frozenset[str]:
    """The information items that flow to the controller of `action`."""
    controller = controller_of(snap, action)
    if controller is None:
        return frozenset()
    return frozenset(f.item for f in snap.information_flows if f.sink == controller.id)


def inbound_triggers(snap: Snapshot, action: ControlAction) -> frozenset[str]:
    """The inbound items that only a person (or software relaying a person's
    message, such as a chat widget) sends to the controller of `action`: the
    requests and messages that start a turn. An item that any
    other source (a tool, a store, an internal component, an unknown origin) also
    delivers to the controller is feedback and not a trigger."""
    controller = controller_of(snap, action)
    if controller is None:
        return frozenset()
    direct = direct_flow_ids(snap)
    inbound = [f for f in snap.information_flows if f.sink == controller.id]
    sent = frozenset(f.item for f in inbound if f.id in direct)
    heard = frozenset(f.item for f in inbound if f.id not in direct)
    return sent - heard


def event_ids(snap: Snapshot) -> tuple[str, ...]:
    """The ids a timing or duration may name as its reference event."""
    return (
        *(a.id for a in snap.control_actions),
        *(v.id for v in snap.variables),
        *(i.id for i in snap.information_items),
    )
