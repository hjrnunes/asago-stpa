"""Producer eligibility: which loss scenarios and requirements the handoff
offers, and what blocks the rest.

A loss scenario or requirement is eligible when nothing it depends on is
unavailable. The closure of an item is everything it reaches through the
dependency edges, so an open conflict that sits anywhere behind a scenario
withholds it, with or without recorded provenance.
"""

import re
from collections.abc import Iterable
from itertools import chain
from operator import attrgetter
from typing import Literal

from asago_stpa.logic.availability import (
    Edges,
    dependency_edges,
    reached_conflicts,
    unavailable_ids,
)
from asago_stpa.logic.confidentiality import all_leak_paths
from asago_stpa.logic.current import current_requirements, current_scenarios
from asago_stpa.logic.graph import adjacency, node_count, reach
from asago_stpa.model.base import Frozen, Placeholder, Record
from asago_stpa.model.bundle import (
    Adequacy,
    Fingerprint,
    Handoff,
    HandoffStatus,
    Ineligible,
    ProtectedSurface,
    ScenarioFacts,
    SeedFact,
)
from asago_stpa.model.findings import PROCESS_MODEL_RULE
from asago_stpa.model.ledger import TERMINAL, Question, RunStatus
from asago_stpa.model.requirements import Requirement
from asago_stpa.model.scenarios import CausalFactor, LossScenario, ScenarioSeed
from asago_stpa.model.snapshot import Snapshot, find, get

Kind = Literal["loss_scenario", "requirement"]


class ScenarioSplit(Frozen):
    """The loss scenarios of a snapshot, sorted into the handoff's groups."""

    agent_testable: tuple[str, ...]
    downstream_fault: tuple[str, ...]
    bypass: tuple[str, ...]
    open: tuple[str, ...]
    not_applicable: tuple[str, ...]
    ineligible: tuple[Ineligible, ...]


def reachable(edges: Edges, item_id: str) -> frozenset[str]:
    """`item_id` and everything it reaches along `edges`."""
    return reach({item_id}, adjacency(edges), node_count(edges, (item_id,)))


def closure(snap: Snapshot, item_id: str) -> frozenset[str]:
    """`item_id` and every id it depends on, through references, claims,
    conflicts and provenance."""
    return reachable(dependency_edges(snap), item_id)


def lacks_process_model(snap: Snapshot) -> bool:
    """Whether stage 3 recorded an agent under test whose process model it did
    not obtain."""
    return any(f.rule == PROCESS_MODEL_RULE for f in snap.findings)


def adequacy_of(snap: Snapshot, offered: int) -> Adequacy:
    """What stops the run from being of use to an agent test, else `adequate`:
    no entity under test, no action of one, an agent with no process model, or
    no loss scenario to offer."""
    if not any(s.scope == "system_under_test" for s in snap.entity_scopes):
        return "no_system_under_test"
    if not any(s.scope == "under_test" for s in snap.action_scopes):
        return "no_actions_under_test"
    if lacks_process_model(snap):
        return "process_model_missing"
    return "adequate" if offered > 0 else "no_scenarios"


def snapshot_adequacy(snap: Snapshot) -> Adequacy:
    """The adequacy of `snap`, counting the loss scenarios it would offer."""
    split = split_scenarios(snap, unavailable_ids(snap))
    return adequacy_of(snap, len(split.agent_testable))


def handoff_status(run: RunStatus, offered: int, adequacy: Adequacy) -> HandoffStatus:
    """An inadequate run hands off nothing. A closed one hands off completely and
    an incomplete one hands off what it can."""
    if adequacy != "adequate":
        return "blocked"
    if run != "incomplete":
        return "complete"
    return "partial" if offered > 0 else "blocked"


# Why an item is withheld.


def questions_in(snap: Snapshot, reached: frozenset[str]) -> tuple[Question, ...]:
    """The questions whose answer or subjects lie among `reached`."""
    return tuple(
        row
        for row in snap.questions
        if row.answer in reached or not reached.isdisjoint(row.subjects)
    )


def stale_texts(questions: Iterable[Question]) -> tuple[str, ...]:
    """The sorted keys of the stale questions."""
    return tuple(sorted(row.key.text() for row in questions if row.status == "stale"))


def open_texts(questions: Iterable[Question]) -> tuple[str, ...]:
    """The sorted keys of the questions that still need work and are not stale."""
    return tuple(
        sorted(
            row.key.text()
            for row in questions
            if row.status != "stale" and row.status not in TERMINAL
        )
    )


def withheld(
    snap: Snapshot,
    item_id: str,
    kind: Kind,
    unavailable: frozenset[str],
    missing: frozenset[str],
) -> Ineligible | None:
    """Why `item_id` is withheld, or None when nothing blocks it.

    The item is withheld when it or anything in its closure is unavailable, or
    when it names a `missing` record. The dependencies listed are the
    unavailable records it names directly, plus the missing ones.
    """
    edges = dependency_edges(snap)
    reached = reachable(edges, item_id)
    if reached.isdisjoint(unavailable) and not missing:
        return None
    asked = questions_in(snap, reached)
    named = frozenset(target for source, target in edges if source == item_id)
    return Ineligible(
        id=item_id,
        kind=kind,
        conflicts=reached_conflicts(snap, reached),
        stale_questions=stale_texts(asked),
        open_questions=open_texts(asked),
        ineligible_dependencies=tuple(sorted((named & unavailable) | missing)),
    )


def scenario_ineligibility(
    snap: Snapshot, ls_id: str, unavailable: frozenset[str]
) -> Ineligible | None:
    """Why the loss scenario is withheld, or None when it is free."""
    return withheld(snap, ls_id, "loss_scenario", unavailable, frozenset())


def requirement_ineligibility(
    snap: Snapshot, req_id: str, offered: frozenset[str], unavailable: frozenset[str]
) -> Ineligible | None:
    """Why the requirement is withheld, or None when it is free.

    A requirement is free when nothing in its closure is unavailable, which
    covers its own observability assessments, and every loss scenario it
    covers is in `offered`.
    """
    covered: Requirement = get(snap, req_id)
    missing = frozenset(covered.loss_scenarios) - offered
    return withheld(snap, req_id, "requirement", unavailable, missing)


# Splitting and facts.


def route_of(snap: Snapshot, ls_id: str) -> Literal["agent", "downstream", "bypass"]:
    """Where a refined scenario goes. One seed that keeps the UCA makes it testable
    on the agent. A scenario whose seeds all invert the UCA is a downstream fault,
    unless every cause is an adversary acting on the control path or the process
    itself: that attack bypasses the agent and tests the backend, not the agent."""
    scenario: LossScenario = get(snap, ls_id)
    seeds = records_of(snap, scenario.seeds, ScenarioSeed)
    if any(seed.uca_occurs for seed in seeds):
        return "agent"
    factors = (*scenario.requires, *chain.from_iterable(scenario.alternatives))
    origins = {f.origin for f in records_of(snap, factors, CausalFactor)}
    return "bypass" if origins == {"adversarial"} else "downstream"


def ids_with_status(scenarios: Iterable[LossScenario], status: str) -> tuple[str, ...]:
    """The sorted ids of the scenarios with `status`."""
    return tuple(sorted(item.id for item in scenarios if item.status == status))


def split_scenarios(snap: Snapshot, unavailable: frozenset[str]) -> ScenarioSplit:
    """Route each loss scenario that stands to `agent_testable`,
    `downstream_fault`, `bypass`, `open`, `not_applicable` or `ineligible`; an
    unavailable scenario is withheld whatever its status. A scenario in history is
    routed nowhere."""
    checked = tuple(
        (item, scenario_ineligibility(snap, item.id, unavailable))
        for item in current_scenarios(snap)
    )
    free = tuple(item for item, reason in checked if reason is None)
    blocked = (reason for _, reason in checked if reason is not None)
    refined = ids_with_status(free, "refined")
    routes = {item: route_of(snap, item) for item in refined}

    def routed(name: str) -> tuple[str, ...]:
        return tuple(i for i in refined if routes[i] == name)

    return ScenarioSplit(
        agent_testable=routed("agent"),
        downstream_fault=routed("downstream"),
        bypass=routed("bypass"),
        open=ids_with_status(free, "open"),
        not_applicable=ids_with_status(free, "not_applicable"),
        ineligible=tuple(sorted(blocked, key=attrgetter("id"))),
    )


def records_of[T: Record](
    snap: Snapshot, ids: Iterable[str], kind: type[T]
) -> tuple[T, ...]:
    """The records among `ids` that exist and have type `kind`."""
    found = (find(snap, item) for item in ids)
    return tuple(record for record in found if isinstance(record, kind))


def seed_fact(seed: ScenarioSeed) -> SeedFact:
    """What one seed contributes to a scenario."""
    return SeedFact(
        seed=seed.id,
        uca=seed.derived_from_uca,
        uca_type=seed.uca_type,
        uca_occurs=seed.uca_occurs,
        causal_category=seed.causal_category,
    )


def seed_placeholders(seed: ScenarioSeed) -> tuple[str, ...]:
    """What the seed's flows and path leave open."""
    return tuple(
        part.missing
        for part in (seed.flows, seed.path)
        if isinstance(part, Placeholder)
    )


def tested_risks(snap: Snapshot, factors: Iterable[CausalFactor]) -> tuple[str, ...]:
    """The input risks that a verdict says one of `factors` tests, sorted."""
    ids = {f.id for f in factors}
    return tuple(
        sorted(
            {
                a.risk
                for a in snap.risk_attributions
                if a.verdict == "tests" and a.factor in ids
            }
        )
    )


def label_key(label: str) -> str:
    """The label in lower case, with punctuation and repeated spaces removed."""
    return " ".join(re.sub(r"[^\w\s]", " ", label.lower()).split())


def fingerprint(snap: Snapshot, factor: CausalFactor) -> Fingerprint:
    """The structure of one factor: its action, UCA type, category, locus kind
    and origin, with no id of the run."""
    seed = get(snap, factor.seed)
    uca = get(snap, seed.derived_from_uca)
    action = get(snap, uca.action)
    return Fingerprint(
        action_label=label_key(action.label),
        uca_type=seed.uca_type,
        causal_category=factor.causal_category,
        locus_kind=type(get(snap, factor.locus)).__name__,
        origin=factor.origin,
    )


def fingerprints(
    snap: Snapshot, factors: Iterable[CausalFactor]
) -> tuple[Fingerprint, ...]:
    """The distinct fingerprints of `factors`, in sorted order."""
    found = {fingerprint(snap, f) for f in factors}
    return tuple(sorted(found, key=lambda p: tuple(p.model_dump().values())))


def scenario_facts(snap: Snapshot, ls_id: str) -> ScenarioFacts:
    """The facts a test designer needs about one loss scenario.

    Seeds come in id order. `origins` covers the required and the alternative
    factors, and `placeholders` lists each open link of the seeds once, sorted.
    """
    scenario: LossScenario = get(snap, ls_id)
    seeds = sorted(records_of(snap, scenario.seeds, ScenarioSeed), key=attrgetter("id"))
    factors = (*scenario.requires, *chain.from_iterable(scenario.alternatives))
    origins = frozenset(f.origin for f in records_of(snap, factors, CausalFactor))
    open_links = {text for seed in seeds for text in seed_placeholders(seed)}
    members = records_of(snap, factors, CausalFactor)
    return ScenarioFacts(
        loss_scenario=ls_id,
        seeds=tuple(seed_fact(seed) for seed in seeds),
        origins=origins,
        adversarial="adversarial" in origins,
        placeholders=tuple(sorted(open_links)),
        tested_risks=tested_risks(snap, members),
        fingerprints=fingerprints(snap, members),
    )


def protected_surfaces(snap: Snapshot) -> tuple[ProtectedSurface, ...]:
    """The leak paths of the snapshot as handoff entries: one per source, item,
    action and recipient, sorted."""
    surfaces = {
        ProtectedSurface(
            source_entity=p.source_entity,
            item_id=p.item_id,
            item_label=p.item_label,
            sensitivity=p.sensitivity,
            scope=p.scope,
            sink_action=p.sink_action,
            sink_recipient=p.sink_recipient,
            violation_kind=p.violation_kind,
        )
        for p in all_leak_paths(snap)
    }
    return tuple(sorted(surfaces, key=lambda s: tuple(s.model_dump().values())))


def build_handoff(snap: Snapshot, run: RunStatus) -> Handoff:
    """What the analysis offers the test designer, and what it withholds.

    Every tuple is sorted by id, and `scenario_facts` holds one entry per
    offered loss scenario. A loss scenario or requirement in history is neither
    offered nor withheld.
    """
    unavailable = unavailable_ids(snap)
    split = split_scenarios(snap, unavailable)
    offered = frozenset((*split.agent_testable, *split.downstream_fault))
    ordered = sorted(current_requirements(snap), key=attrgetter("id"))
    checked = tuple(
        (item.id, requirement_ineligibility(snap, item.id, offered, unavailable))
        for item in ordered
    )
    return Handoff(
        status=handoff_status(
            run,
            len(split.agent_testable),
            adequacy_of(snap, len(split.agent_testable)),
        ),
        agent_testable_scenarios=split.agent_testable,
        downstream_fault_scenarios=split.downstream_fault,
        bypass_scenarios=split.bypass,
        open=split.open,
        not_applicable=split.not_applicable,
        requirements=tuple(item for item, reason in checked if reason is None),
        scenario_facts=tuple(scenario_facts(snap, item) for item in sorted(offered)),
        ineligible=(*split.ineligible, *(r for _, r in checked if r is not None)),
        protected_surfaces=protected_surfaces(snap),
    )
