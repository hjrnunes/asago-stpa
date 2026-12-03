"""Traces from the input risks to the requirements, and from the requirements
to the conflicts they touch.

The trace graph has one edge type per step of the analysis: a risk to the losses
that name it, a loss to its vulnerabilities, a vulnerability to the constraints
that prevent it and to the unsafe control actions (UCAs) that cite it, a UCA to
its seeds, a seed to the loss scenarios built from it, and a scenario to the
requirements that cover it. A scenario continues a branch only through a
vulnerability it names. A seed of any causal category takes part, so a scenario
from a control_path or controlled_process seed is a scenario branch like any other.

Reachability never stands for coverage: a factor the graph offers a risk is
"motivated by" it, and only a verdict says that it tests it. `risk_branches`
reports every maximal path with the stage it reached and its status, and a
reader judges coverage from those, branch by branch.
"""

from collections.abc import Callable, Iterable, Iterator
from itertools import chain
from operator import attrgetter
from typing import Literal

from asago_stpa.logic.availability import unavailable_ids
from asago_stpa.logic.cubes import intersects
from asago_stpa.logic.current import (
    current_conflicts,
    current_dispositions,
    current_requirements,
    current_scenarios,
    current_ucas,
)
from asago_stpa.model.base import Frozen, Record
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.ucas import UCA


class RiskBranch(Frozen):
    """One path of the trace graph: how one input risk reaches the analysis."""

    risk_id: str
    path: tuple[str, ...]
    stage: Literal[
        "risk",
        "loss",
        "vulnerability",
        "constraint",
        "uca",
        "seed",
        "loss_scenario",
        "requirement",
    ]
    status: Literal["refined", "open", "unresolved", "blocked", "not_applicable"]


# A node of the graph: its stage, then its id. A walk is a path of nodes.
Node = tuple[str, str]
Walk = tuple[Node, ...]
Links = dict[Node, list[Node]]

# The stages where a branch is complete without more work.
COMPLETE_STAGES = frozenset({"constraint", "requirement"})
# When several statuses apply to one branch, the first of these wins; a branch
# with none of them is `refined`.
STATUS_ORDER = ("blocked", "not_applicable", "unresolved", "open")

_DISPOSITION_STATUS = {
    "outside_boundary": "not_applicable",
    "not_applicable": "not_applicable",
    "unresolved": "unresolved",
}


def _fan(
    parent_stage: str,
    child_stage: str,
    records: Iterable[Record],
    parents: Callable[[Record], Iterable[str]],
) -> Iterator[tuple[Node, Node]]:
    """The edges from each parent that a record names to the record."""
    for record in records:
        for parent in parents(record):
            yield (parent_stage, parent), (child_stage, record.id)


def _dispositions(snap: Snapshot) -> Iterator[tuple[Node, Node]]:
    """The edges from a risk to the losses its current disposition lists."""
    for disposition in current_dispositions(snap):
        for loss_id in disposition.losses:
            yield ("risk", disposition.risk), ("loss", loss_id)


def _edges(snap: Snapshot) -> Iterator[tuple[Node, Node]]:
    """The edges of the trace graph, each kind in the order of its child
    records."""
    return chain(
        _fan("risk", "loss", snap.losses, attrgetter("from_risks")),
        _dispositions(snap),
        _fan("loss", "vulnerability", snap.vulnerabilities, attrgetter("losses")),
        _fan(
            "vulnerability",
            "constraint",
            snap.system_constraints,
            attrgetter("vulnerabilities"),
        ),
        _fan("vulnerability", "uca", current_ucas(snap), attrgetter("vulnerabilities")),
        _fan("uca", "seed", snap.seeds, lambda seed: (seed.derived_from_uca,)),
        _fan("seed", "loss_scenario", current_scenarios(snap), attrgetter("seeds")),
        _fan(
            "loss_scenario",
            "requirement",
            current_requirements(snap),
            attrgetter("loss_scenarios"),
        ),
    )


def _links(snap: Snapshot) -> Links:
    links: Links = {}
    for parent, child in dict.fromkeys(_edges(snap)):
        links.setdefault(parent, []).append(child)
    return links


def _scenario_vulnerabilities(snap: Snapshot) -> dict[str, tuple[str, ...]]:
    return {s.id: s.vulnerabilities for s in snap.loss_scenarios}


def _continues(walk: Walk, child: Node, named: dict[str, tuple[str, ...]]) -> bool:
    """Whether `child` follows `walk`. A scenario follows only when it names the
    vulnerability the walk passed through."""
    stage, child_id = child
    if stage != "loss_scenario":
        return True
    vulnerability = next(node_id for kind, node_id in walk if kind == "vulnerability")
    return vulnerability in named.get(child_id, ())


def _walks(
    links: Links, named: dict[str, tuple[str, ...]], walk: Walk
) -> Iterator[Walk]:
    """Every maximal walk that extends `walk`, depth first.

    The stages only advance, so no walk repeats a node and the recursion is at
    most as deep as the number of stages.
    """
    children = [c for c in links.get(walk[-1], ()) if _continues(walk, c, named)]
    if not children:
        yield walk
    for child in children:
        yield from _walks(links, named, (*walk, child))


def _marks(snap: Snapshot) -> dict[Node, str]:
    """The status a risk or a scenario puts on every branch through it."""
    marks: dict[Node, str] = {
        ("risk", d.risk): _DISPOSITION_STATUS[d.status]
        for d in current_dispositions(snap)
        if d.status in _DISPOSITION_STATUS
    }
    for scenario in snap.loss_scenarios:
        if scenario.status != "refined":
            marks[("loss_scenario", scenario.id)] = scenario.status
    return marks


def _flags(walk: Walk, unavailable: frozenset[str]) -> set[str]:
    """The statuses that follow from the path itself: blocked when a record on
    it is unavailable, open when it stops before its end."""
    blocked = any(stage != "risk" and node_id in unavailable for stage, node_id in walk)
    stopped = walk[-1][0] not in COMPLETE_STAGES
    return {name for name, on in (("blocked", blocked), ("open", stopped)) if on}


def _status(walk: Walk, marks: dict[Node, str], unavailable: frozenset[str]) -> str:
    """The status of a branch.

    A branch is blocked when any record on it is unavailable. Otherwise the
    recorded marks apply, and a branch that stops before its end is open. A
    branch with none of these is refined.
    """
    found = {marks[node] for node in walk if node in marks}
    found |= _flags(walk, unavailable)
    return next((s for s in STATUS_ORDER if s in found), "refined")


def risk_branches(snap: Snapshot) -> tuple[RiskBranch, ...]:
    """Every maximal path from each input risk, with its stage and status.

    A path ends where the trace graph stops, and the stage is that of its last
    node. The status follows `STATUS_ORDER`: blocked when a record on the path
    is unavailable, then not applicable or unresolved as the risk's disposition
    or the scenario's status says, then open when the path stops before a
    constraint or a requirement. Branches come risk by risk, depth first, in
    the order of the snapshot's records.
    """
    links, named = _links(snap), _scenario_vulnerabilities(snap)
    marks, unavailable = _marks(snap), unavailable_ids(snap)
    return tuple(
        RiskBranch(
            risk_id=walk[0][1],
            path=tuple(node_id for _, node_id in walk),
            stage=walk[-1][0],
            status=_status(walk, marks, unavailable),
        )
        for risk in snap.input.risks
        for walk in _walks(links, named, (("risk", risk.risk_id),))
    )


# Requirements and the conflicts they touch.


def _seeds_of(snap: Snapshot, loss_scenarios: tuple[str, ...]) -> set[str]:
    return {
        s for ls in snap.loss_scenarios if ls.id in loss_scenarios for s in ls.seeds
    }


def _requirement_ucas(snap: Snapshot, loss_scenarios: tuple[str, ...]) -> list[UCA]:
    """The UCAs behind the loss scenarios, through their seeds."""
    seeds = _seeds_of(snap, loss_scenarios)
    ucas = {seed.derived_from_uca for seed in snap.seeds if seed.id in seeds}
    return [u for u in current_ucas(snap) if u.id in ucas]


def _touches(uca: UCA, conflict) -> bool:
    """Whether the conflict is on the UCA's action, in a context the UCA covers,
    over a vulnerability the UCA cites."""
    return (
        uca.action == conflict.action
        and intersects(uca.context, conflict.context)
        and not set(uca.vulnerabilities).isdisjoint(conflict.vulnerabilities)
    )


def trace_requirements(snap: Snapshot) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Each requirement with the control and functional conflicts it touches.

    A requirement touches a conflict when a UCA behind its loss scenarios and
    the conflict are on one action, share a context and cite one vulnerability.
    Requirements come in snapshot order, and a requirement with no conflict
    lists none. A requirement that covers a loss scenario in history is not traced.
    Nothing here compares the statements of two requirements.
    """
    return tuple(
        (
            requirement.id,
            tuple(
                sorted(
                    c.id
                    for c in current_conflicts(snap)
                    if any(
                        _touches(u, c)
                        for u in _requirement_ucas(snap, requirement.loss_scenarios)
                    )
                )
            ),
        )
        for requirement in current_requirements(snap)
    )
