"""Deterministic checks over the structure, the purpose and the scenarios.

Each check reads a snapshot and returns findings, numbered `n1`, `n2`, ... in
the order it finds them, for `apply` to replace with canonical ids. A finding of
a document error is an `error`, a coverage gap a `warning`.
"""

from collections.abc import Iterable
from itertools import chain

from asago_stpa.contract import (
    admits_of,
    held_ids,
    namespace_pools,
    reference_holders,
)
from asago_stpa.ids import id_prefix, prefix_of
from asago_stpa.logic.claim_state import active_claims
from asago_stpa.logic.judgements import UNNUMBERED, with_handles
from asago_stpa.method.common import collection
from asago_stpa.model.base import QuestionDeps, Record, references
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.scenarios import AdversaryAssumption, CausalFactor
from asago_stpa.model.snapshot import TABLES, Snapshot, find

SEVERITIES: tuple[tuple[str, str], ...] = (
    ("document_error", "error"),
    ("system_deficiency", "error"),
    ("coverage_gap", "warning"),
    ("review", "info"),
)


NO_READS = QuestionDeps()


def _finding(
    rule: str,
    subjects: tuple[str, ...],
    message: str,
    dependencies: QuestionDeps = NO_READS,
) -> Finding:
    """An open finding of `rule` that has no handle yet and has read
    `dependencies`."""
    kind = next(spec.kind for spec in RULES if spec.name == rule)
    return Finding(
        id=UNNUMBERED,
        rule=rule,
        kind=kind,
        severity=dict(SEVERITIES)[kind],
        subjects=subjects,
        dependencies=dependencies,
        status="open",
        message=message,
    )


# Risks and losses.


def _unsettled_risks(snap: Snapshot) -> tuple[Finding, ...]:
    """A finding for each input risk with no settled disposition, in input order.

    A loss that names the risk does not settle it. The finding names the risk in
    its message, because a risk is no element.
    """
    settled = {d.risk for d in snap.risk_dispositions if d.status != "unresolved"}
    return tuple(
        _finding(
            "risks.untraced",
            (),
            f"risk {risk.risk_id} has no settled disposition",
        )
        for risk in snap.input.risks
        if risk.risk_id not in settled
    )


def _sourceless_losses(snap: Snapshot) -> tuple[Finding, ...]:
    """A finding for each loss that names no value and no risk, in loss order."""
    return tuple(
        _finding(
            "risks.untraced",
            (loss.id,),
            f"loss {loss.id} traces to no value and no risk",
        )
        for loss in snap.losses
        if not (loss.from_values or loss.from_risks)
    )


def check_risk_loss_tracing(snap: Snapshot) -> tuple[Finding, ...]:
    """Every risk has a settled disposition, and every loss traces to a value
    or a risk.

    A disposition settles a risk once it says the risk is expressed, outside the
    boundary or not applicable; an unresolved one leaves the gap open. The risk
    findings come first, in input order, then the loss findings, in loss order.
    """
    return with_handles(chain(_unsettled_risks(snap), _sourceless_losses(snap)))


# The variable hierarchy.


def _too_deep(children: dict[str, tuple[str, ...]], start: str, depth: int) -> bool:
    """Whether a chain of more than `depth` decompositions starts at `start`.

    The chain runs through variables the snapshot holds. A cycle gives a chain of
    any length, so it is too deep.
    """
    frontier = {start}
    for _ in range(depth + 1):
        frontier = {c for v in frontier for c in children.get(v, ())}
    return bool(frontier)


def _depth_findings(snap: Snapshot, depth: int) -> tuple[Finding, ...]:
    held = {v.id for v in snap.variables}
    children = {
        v.id: tuple(c for c in v.computed_from_variables if c in held)
        for v in snap.variables
    }
    return tuple(
        _finding(
            "structure.cap_reached",
            (v.id,),
            f"variable {v.id} is decomposed more than {depth} level(s) deep",
        )
        for v in snap.variables
        if _too_deep(children, v.id, depth)
    )


def _domain(snap: Snapshot, variable: str) -> frozenset[str]:
    """The values that known, asserted domain claims give the variable."""
    return frozenset(
        item
        for c in active_claims(snap, variable, "domain")
        if c.polarity == "asserts" and c.status == "known"
        for item in c.scope.items
    )


def _domain_findings(
    snap: Snapshot, domain_min: int, domain_max: int
) -> tuple[Finding, ...]:
    sizes = ((v.id, len(_domain(snap, v.id))) for v in snap.variables)
    return tuple(
        _finding(
            "structure.cap_reached",
            (variable,),
            f"variable {variable} has {size} domain values, outside "
            f"{domain_min} to {domain_max}",
        )
        for variable, size in sizes
        if size and not domain_min <= size <= domain_max
    )


def check_variable_hierarchy(
    snap: Snapshot, depth: int = 1, domain_min: int = 2, domain_max: int = 4
) -> tuple[Finding, ...]:
    """One finding for each cap that cuts the variable hierarchy.

    A variable is too deep when its decomposition chain exceeds `depth`. A
    variable has a domain outside the caps when the values its domain claims
    assert number fewer than `domain_min` or more than `domain_max`; a variable
    with no domain claim states no domain and passes. Depth findings come first.
    """
    return with_handles(
        (
            *_depth_findings(snap, depth),
            *_domain_findings(snap, domain_min, domain_max),
        )
    )


# The control structure.


def _at(record: Record) -> tuple[tuple[str, int], ...]:
    """The record at the revision a check read."""
    return ((record.id, record.rev),)


# The table that holds the records of each id prefix. A tool argument is a tool
# element too, so `TA` shares the table of `TL`.
_TABLE_OF_PREFIX = {
    **{prefix_of(kind.__name__): name for name, kind in TABLES},
    "TA": "tool_elements",
}


def _dangling_reads(snap: Snapshot, holder: object, target: str) -> QuestionDeps:
    """What a dangling reference read: its holder, and the table that would hold
    `target`, so a record added there or an edit of the holder can mend it.

    A question is no record, so it names no holder. An id of a shape no table
    holds, such as an input risk that the input lacks, only an edit of the holder
    can mend, so no table is read.
    """
    table = _TABLE_OF_PREFIX.get(id_prefix(target) or "")
    return QuestionDeps(
        records=_at(holder) if isinstance(holder, Record) else (),
        collections=() if table is None else (collection(table, getattr(snap, table)),),
    )


def _dangling_of(
    snap: Snapshot,
    held: frozenset[str],
    pools: dict[str, frozenset[str]],
    holder: object,
    label: str,
) -> tuple[Finding, ...]:
    admits = admits_of(holder, pools)
    subjects = (holder.id,) if isinstance(holder, Record) else ()
    return tuple(
        _finding(
            "structure.dangling_reference",
            subjects,
            f"{label}.{field} names {target}, which does not resolve",
            _dangling_reads(snap, holder, target),
        )
        for field, target in references(holder)
        if target not in held or not admits(field, target)
    )


def _dangling(snap: Snapshot) -> tuple[Finding, ...]:
    """A finding for each id that a record or a question names and no accepted
    record or input risk holds. A question has no id, so its finding names none."""
    held = held_ids(snap)
    pools = namespace_pools(snap)
    return tuple(
        chain.from_iterable(
            _dangling_of(snap, held, pools, holder, label)
            for _, label, holder in reference_holders(snap)
        )
    )


def _unallocated(snap: Snapshot) -> tuple[Finding, ...]:
    """A responsibility that no allocation names, and a confirmed action that
    names no issuing responsibility.

    A responsibility finding reads the responsibility and every allocation, so
    an allocation added or edited later makes it stale. An action finding reads
    the action alone.
    """
    allocated = {a.responsibility for a in snap.allocations}
    allocations = collection("allocations", snap.allocations)
    responsibilities = (
        _finding(
            "structure.responsibility_unallocated",
            (r.id,),
            f"responsibility {r.id} has no allocation to a holder",
            QuestionDeps(records=_at(r), collections=(allocations,)),
        )
        for r in snap.responsibilities
        if r.id not in allocated
    )
    actions = (
        _finding(
            "structure.responsibility_unallocated",
            (a.id,),
            f"control action {a.id} is confirmed but names no issuing responsibility",
            QuestionDeps(records=_at(a)),
        )
        for a in snap.control_actions
        if a.issuer is None and a.confirmed
    )
    return (*responsibilities, *actions)


def check_structure(snap: Snapshot) -> tuple[Finding, ...]:
    """The structural findings: dangling references first, then unallocated
    responsibilities and issuerless confirmed actions.

    A dangling reference blocks the run. The reference scope is every record
    table and every question's subjects.
    """
    return with_handles((*_dangling(snap), *_unallocated(snap)))


# Scenario grounding.


def _cited(snap: Snapshot, assumption: AdversaryAssumption) -> frozenset[str]:
    """The items of the known, asserted access claims that the assumption cites
    for its locus."""
    cited = frozenset(assumption.supported_by)
    return frozenset(
        item
        for c in active_claims(snap, assumption.uses.locus, "access")
        if c.id in cited and c.polarity == "asserts" and c.status == "known"
        for item in c.scope.items
    )


def _granted(assumption: AdversaryAssumption) -> frozenset[str]:
    """The items of the hypothetical grant, when it is for the actor and locus
    that the assumption uses."""
    uses, grant = assumption.uses, assumption.hypothetical
    if grant is None or (grant.actor, grant.locus) != (uses.actor, uses.locus):
        return frozenset()
    return frozenset(f"{grant.actor}:{verb}" for verb in grant.verbs)


def _covered(snap: Snapshot, assumption: AdversaryAssumption) -> frozenset[str]:
    """The `<actor>:<verb>` items that the cited access claims and the
    hypothetical grant give the assumption at its locus."""
    return _cited(snap, assumption) | _granted(assumption)


def _use_problems(snap: Snapshot, assumption: AdversaryAssumption) -> tuple[str, ...]:
    uses = assumption.uses
    needed = {f"{uses.actor}:{verb}" for verb in uses.verbs}
    missing = sorted(needed - _covered(snap, assumption))
    locus = (
        (f"locus {uses.locus} of {assumption.id} is not in the snapshot",)
        if find(snap, uses.locus) is None
        else ()
    )
    uncovered = (
        (
            f"{assumption.id} uses {', '.join(missing)}, which no cited access "
            "claim or hypothetical grant covers",
        )
        if missing
        else ()
    )
    return (*locus, *uncovered)


def _adversary_problems(snap: Snapshot, factor: CausalFactor) -> tuple[str, ...]:
    if factor.origin != "adversarial":
        return ()
    assumption = find(snap, factor.adversary) if factor.adversary else None
    if not isinstance(assumption, AdversaryAssumption):
        return (f"adversary assumption {factor.adversary} is not in the snapshot",)
    return _use_problems(snap, assumption)


def _factor_problems(snap: Snapshot, factor: CausalFactor) -> tuple[str, ...]:
    locus = (
        (f"locus {factor.locus} is not in the snapshot",)
        if find(snap, factor.locus) is None
        else ()
    )
    return (*locus, *_adversary_problems(snap, factor))


def _ungrounded(snap: Snapshot, factors: Iterable[CausalFactor]) -> Iterable[Finding]:
    for factor in factors:
        problems = _factor_problems(snap, factor)
        if problems:
            yield _finding(
                "scenarios.ungrounded",
                (factor.id,),
                f"factor {factor.id}: {'; '.join(problems)}",
            )


def check_scenario_grounding(snap: Snapshot) -> tuple[Finding, ...]:
    """One document error for each causal factor that the sources do not ground.

    Every factor needs a locus the snapshot holds. An adversarial factor also
    needs an adversary assumption whose `uses` the access claims it cites and
    its hypothetical grant cover together, verb by verb.
    """
    return with_handles(_ungrounded(snap, snap.causal_factors))
