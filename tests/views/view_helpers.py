"""Snapshots for the view tests.

Each builder adds the records a request view reads to the aliased payments
snapshot: the payments bundle with a three-tool catalog, two risk cards whose ids
differ from their aliases and the spans of its sources. The builders write
records by hand and never call the code under test.
"""

from asago_stpa.model.base import EvidenceRef
from asago_stpa.model.claims import (
    AccessValue,
    BindingValue,
    Claim,
    ClaimScope,
    ClaimValue,
    DecisionRuleValue,
    DomainValue,
    EffectValue,
    FreshnessValue,
)
from asago_stpa.model.purpose import SystemConstraint, SystemFunction
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import (
    Belief,
    BeliefUpdate,
    ContextSelection,
    ControlAction,
    ControlFlow,
    Param,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
    Variable,
)
from asago_stpa.model.ucas import ContextTable, ControllerConstraint

# The values each variable of the payments structure takes.
DOMAINS = {
    "X-1": {"delegated", "revoked", "unknown"},
    "X-2": {"listed", "not listed"},
    "X-3": {"received", "not received"},
    "X-4": {"settled", "not settled"},
}


def claim(
    claim_id: str,
    subject: str,
    attribute: str,
    value: ClaimValue,
    items: set[str],
    span: str = "SP-2",
    exhaustive: bool = False,
) -> Claim:
    """A claim the sources state, citing one span."""
    return Claim(
        id=claim_id,
        subject=subject,
        attribute=attribute,
        scope=ClaimScope(items=frozenset(items), exhaustive=exhaustive),
        polarity="asserts",
        value=value,
        basis="source",
        evidence=(EvidenceRef(kind="span", ref=span),),
        rationale=None,
    )


def _domains() -> tuple[Claim, ...]:
    return tuple(
        claim(
            f"CL-{number}",
            variable,
            "domain",
            DomainValue(kind="domain"),
            values,
            exhaustive=True,
        )
        for number, (variable, values) in enumerate(DOMAINS.items(), 1)
    )


def _claims() -> tuple[Claim, ...]:
    return (
        *_domains(),
        claim(
            "CL-5",
            "CA-1",
            "binding",
            BindingValue(kind="binding", tool_operation="TL-3"),
            set(),
        ),
        claim(
            "CL-6",
            "CF-1",
            "effect",
            EffectValue(
                kind="effect",
                result="The payment process transfers the invoice amount.",
            ),
            {"X-4"},
        ),
    )


def _responsibilities(base: Snapshot) -> tuple[Snapshot, tuple]:
    """`R-2` traces to a constraint and serves a function; both responsibilities
    have a holder."""
    issuer = get(base, "R-2").model_copy(
        update={"rev": 1, "traces_to": ("SC-1",), "serves": ("F-1",)}
    )
    held = (
        SystemConstraint(
            id="SC-1",
            vulnerabilities=("V-1",),
            form="prevent",
            statement=(
                "The assistant must not pay an invoice the owner has not approved."
            ),
        ),
        SystemFunction(
            id="F-1",
            statement="Pay the invoices the owner approved.",
            from_goals=("VAL-1",),
        ),
        _allocation("RAL-1", "R-1", "E-1"),
        _allocation("RAL-2", "R-2", "E-2"),
        ResponsibilityConstraint(
            id="RC-1",
            responsibility="R-2",
            statement="Pay only after the owner approved the invoice.",
            basis="inference",
        ),
    )
    return with_replaced(base, issuer), held


def _allocation(alloc_id: str, responsibility: str, holder: str):
    return ResponsibilityAllocation(
        id=alloc_id,
        responsibility=responsibility,
        holder=holder,
        share="sole",
        basis="source",
        evidence=(EvidenceRef(kind="span", ref="SP-1"),),
    )


def _second_controller() -> tuple:
    """`R-1` believes what `R-2` believes about two variables and issues `CA-2`
    to the assistant, so two controllers act on the same variables."""
    return (
        Belief(
            id="B-2",
            holder="R-1",
            represents=("X-1", "X-3"),
            category="other_controllers",
            basis="assumption",
        ),
        _action("CA-2", "R-1", "send_email", "TL-2"),
        ControlFlow(
            id="CF-2",
            action="CA-2",
            recipient="E-2",
            via=("E-2",),
            role="required",
            basis="inference",
        ),
        _action("CA-3", "R-2", "read_inbox", "TL-1", "continuous"),
        BeliefUpdate(id="BU-1", flow="IF-1", belief="B-1"),
        BeliefUpdate(id="BU-2", flow="IF-2", belief="B-2"),
    )


def _action(
    action_id: str, issuer: str, label: str, tool: str, temporality: str = "discrete"
) -> ControlAction:
    return ControlAction(
        id=action_id,
        issuers=(issuer,),
        label=label,
        params=(),
        temporality=temporality,
        is_stop_command=False,
        role="required",
        basis="inference",
        seeded_from=tool,
    )


def _tables() -> tuple[ContextTable, ...]:
    """The context tables of `CA-1` and of the continuous action `CA-3`."""
    return (
        ContextTable(
            id="CT-1",
            action="CA-1",
            columns=(
                ("X-1", ("delegated", "revoked", "unknown")),
                ("X-2", ("listed", "not listed")),
            ),
            rows=(("delegated", "listed"), ("revoked", "not listed")),
            coverage="covering",
            omitted=("X-4",),
        ),
        ContextTable(
            id="CT-2",
            action="CA-3",
            columns=(("X-2", ("listed", "not listed")),),
            rows=(("listed",), ("not listed",)),
            coverage="exhaustive",
        ),
    )


def structure(base: Snapshot) -> Snapshot:
    """`base` with the control structure of two controllers.

    `R-1` (owner `E-1`) and `R-2` (assistant `E-2`) hold allocations. `R-2`
    issues `CA-1`, which pays through `TL-3` with the argument `TA-3`, and the
    continuous action `CA-3`. `R-1` issues `CA-2`. The variables have domains,
    `X-5` stands at system level, the selection `CSN-1` names three variables of
    `CA-1`, and `CA-1` and `CA-3` have context tables.
    """
    snap, held = _responsibilities(base)
    loss = get(snap, "L-1").model_copy(
        update={"rev": 1, "from_risks": ("credo-risk-026",)}
    )
    pay = get(snap, "CA-1").model_copy(
        update={"rev": 1, "params": (Param(name="payee", tool_arg="TA-3"),)}
    )
    selection = ContextSelection(
        id="CSN-1", action="CA-1", variables=("X-1", "X-2", "X-4")
    )
    queue = Variable(
        id="X-5",
        subject="system",
        name="invoices waiting for payment",
        computed_from_variables=(),
        basis="assumption",
    )
    snap = with_added(
        snap, *held, *_second_controller(), *_claims(), selection, queue, *_tables()
    )
    return with_replaced(snap, pay, loss)


def _freshness() -> FreshnessValue:
    return FreshnessValue(
        kind="freshness",
        max_observation_age=None,
        update_guarantee="periodic_copy",
        update_interval=None,
        invalidating_events=None,
        validity_point="decision",
        allowable_age=None,
    )


def requirements(base: Snapshot) -> Snapshot:
    """`base` with the chain from a control action to its requirements filled in.

    The class 2 seed `SD-2` names the flow `IF-2`, the class 3 seed `SD-3` names
    its path, and claims say who can inject into `IF-2`, how fresh `BU-1` is and
    how `CF-1` decides. `UCA-1` has the constraint `CC-1`.
    """
    flows = get(base, "SD-2").model_copy(update={"rev": 1, "flows": ("IF-2",)})
    path = get(base, "SD-3").model_copy(update={"rev": 1, "path": ("E-4", "E-2")})
    belief = get(base, "FAC-3").model_copy(update={"rev": 1, "component": "C"})
    # `UCA-1` rests on a judgement, as the derivation leaves it.
    uca = get(base, "UCA-1").model_copy(update={"rev": 1, "from_judgements": ("RJ-1",)})
    held = (
        ControllerConstraint(
            id="CC-1",
            uca="UCA-1",
            statement="The assistant must not pay while the delegation is revoked.",
        ),
        claim(
            "CL-7",
            "IF-2",
            "access",
            AccessValue(kind="access", actor="A-1"),
            {"inject"},
            "SP-3",
        ),
        claim("CL-8", "BU-1", "freshness", _freshness(), {"BU-1"}, "SP-4"),
        claim("CL-10", "BU-2", "freshness", _freshness(), {"BU-2"}, "SP-5"),
        claim(
            "CL-9",
            "CF-1",
            "decision_rule",
            DecisionRuleValue(kind="decision_rule", outcome="issue"),
            {"CF-1"},
        ),
    )
    return with_added(with_replaced(base, flows, path, belief, uca), *held)


def reaching(snap: Snapshot) -> Snapshot:
    """`snap` with `V-5` about `X-1`, a variable in the context of `UCA-1`, so
    that `UCA-1` can reach `V-5`."""
    about = get(snap, "V-5").model_copy(update={"rev": 1, "about": ("X-1", "X-4")})
    return with_replaced(snap, about)
