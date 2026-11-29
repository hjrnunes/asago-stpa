"""Context-knowledge chain checks.

For one UCA and one variable of its context, the chain runs from the action to
its issuers, to the beliefs the issuers hold about the variable, to the updates
and flows that feed those beliefs, and to the claims about them. `chain_facts`
reads the chain once into `ChainFacts`. Each rule is a predicate over those
facts, and `CHAIN_RULES` lists them in the order the findings follow.

A conflicted claim on any link blocks the check: until a person resolves it,
the chain has no findings. A claim that is unknown, not assessable or denying
says nothing the rules can use, so they treat it as absent.

A belief or a flow that a source states absent, or shows inadequate, ends the
chain at that link: the rules read nothing below it. `knowledge_absent` and
`source_absent` fire for both states, and the message of the finding says which
one the source gave.
"""

from collections.abc import Callable, Iterable
from typing import Literal

from asago_stpa.ids import prefix_of
from asago_stpa.logic.claim_state import active_claims, claim_state
from asago_stpa.logic.current import current_assessments
from asago_stpa.logic.freshness import (
    FreshnessResult,
    event_test,
    freshness_result,
)
from asago_stpa.method.common import collection
from asago_stpa.model.base import Cube, CubeEntry, Frozen, QuestionDeps, Record
from asago_stpa.model.claims import Claim, EffectValue, FreshnessValue
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import (
    Belief,
    BeliefUpdate,
    ControlFlow,
    DecisionCondition,
    InformationFlow,
)
from asago_stpa.model.ucas import ContextKnowledgeAssessment

# Whether claim conditions, or a claim, cover the context of the UCA.
Verdict = Literal["covers", "excludes", "undecided"]

# How the freshness outcomes rank when one update has several readings.
_WORST_FIRST: tuple[FreshnessResult, ...] = (
    "information_stale",
    "stale_window",
    "ok",
    "freshness_undocumented",
)

SEVERITIES: tuple[tuple[str, str], ...] = (
    ("system_deficiency", "error"),
    ("coverage_gap", "warning"),
    ("review", "info"),
)

MESSAGES: tuple[tuple[str, str], ...] = (
    (
        "context.knowledge_undocumented",
        "{uca} depends on {variable}, but no belief of the controller represents "
        "it, and the inputs do not say whether the controller has this knowledge.",
    ),
    (
        "context.knowledge_absent",
        "{uca} depends on {variable}, and a source states that the controller "
        "does not have this knowledge.",
    ),
    (
        "context.source_undocumented",
        "{uca} depends on {variable}. A belief represents it, but no information "
        "flow updates the belief, and the inputs do not say how it is learned.",
    ),
    (
        "context.source_absent",
        "{uca} depends on {variable}, and a source states that no information "
        "flow updates the belief that represents it.",
    ),
    (
        "context.source_not_authoritative",
        "{uca} depends on {variable}, but no update of the belief that "
        "represents it is authoritative for this fact in this context.",
    ),
    (
        "context.decision_rule_undocumented",
        "{uca} depends on {variable}, but the inputs do not document the rule "
        "that decides whether the controller issues the action.",
    ),
    (
        "context.information_stale",
        "{uca} depends on {variable}, and a source states that an event that "
        "invalidates the information is not propagated before the controller "
        "uses it.",
    ),
    (
        "context.stale_window",
        "{uca} depends on {variable}. An event can invalidate the information "
        "between its observation and the point where it must hold. Review it.",
    ),
    (
        "context.freshness_undocumented",
        "{uca} depends on {variable}, but the inputs leave out what the "
        "freshness tests need, so its freshness cannot be assessed.",
    ),
    (
        "context.knowledge_inadequate",
        "{uca} depends on {variable}, and a reviewer judged the controller's "
        "knowledge of it inadequate.",
    ),
)

# The message of a rule that fires on elements a source shows inadequate, when no
# source states one of them absent.
INADEQUATE_MESSAGES: tuple[tuple[str, str], ...] = (
    (
        "context.knowledge_absent",
        "{uca} depends on {variable}, and a source shows that the controller's "
        "knowledge of it is inadequate.",
    ),
    (
        "context.source_absent",
        "{uca} depends on {variable}, and a source shows that the information "
        "flow that updates the belief that represents it is inadequate.",
    ),
)


class UpdateFacts(Frozen):
    """What the chain reads about one belief update whose flow no source states
    absent or shows inadequate."""

    update: str
    flow: str
    authority: Verdict
    freshness: FreshnessResult


class ChainFacts(Frozen):
    """What one pass over the chain of a UCA and a variable read.

    `beliefs` are the beliefs of the issuers that represent the variable and
    that no source states absent or shows inadequate. `absent_beliefs` are the
    ones that a source states absent and `inadequate_beliefs` the ones that a
    source shows inadequate. `updates` are the updates of `beliefs` whose flow
    no source states absent or shows inadequate, `absent_flows` the flows that a
    source states absent and `inadequate_flows` the flows that a source shows
    inadequate. `dependencies` name every claim pair and record the pass read.
    """

    uca: str
    variable: str
    beliefs: tuple[str, ...]
    absent_beliefs: tuple[str, ...]
    inadequate_beliefs: tuple[str, ...]
    updates: tuple[UpdateFacts, ...]
    absent_flows: tuple[str, ...]
    inadequate_flows: tuple[str, ...]
    rule_documented: bool
    inadequate: bool
    conflicted: bool
    dependencies: QuestionDeps


class _Links(Frozen):
    """The records on the chain, before any claim about them is read."""

    held: tuple[Belief, ...]
    absent: tuple[str, ...]
    inadequate: tuple[str, ...]
    live: tuple[str, ...]
    updates: tuple[BeliefUpdate, ...]
    absent_flows: tuple[str, ...]
    inadequate_flows: tuple[str, ...]
    paths: tuple[BeliefUpdate, ...]


# Reading claims.


def _asserted(
    snap: Snapshot, subjects: Iterable[str], attribute: str
) -> tuple[Claim, ...]:
    """The known, asserting claims on `attribute` of any of `subjects`."""
    return tuple(
        c
        for subject in subjects
        for c in active_claims(snap, subject, attribute)
        if c.polarity == "asserts" and c.status == "known"
    )


def _implemented_as(
    snap: Snapshot, subjects: Iterable[str], state: str
) -> tuple[str, ...]:
    """The subjects that a known claim says are in the implementation `state`."""
    return tuple(
        subject
        for subject in subjects
        if any(
            c.value.implementation == state
            for c in _asserted(snap, (subject,), "implementation")
        )
    )


def _effect(snap: Snapshot, flows: Iterable[str]) -> EffectValue | None:
    """The one effect that the flows' claims agree on, else None."""
    found = {c.value for c in _asserted(snap, flows, "effect")}
    return found.pop() if len(found) == 1 else None


# Conditions and authority.


def _entry_holds(entry: CubeEntry, context: Cube) -> Verdict:
    held = {e.var: e.values for e in context}.get(entry.var)
    if held is None:
        return "undecided"
    if held <= entry.values:
        return "covers"
    return "excludes" if held.isdisjoint(entry.values) else "undecided"


def conditions_verdict(
    conditions: Cube | DecisionCondition | None, context: Cube
) -> Verdict:
    """Whether `conditions` hold in `context`.

    No condition holds always. A decision condition speaks about beliefs and
    inputs, which a context cube does not settle, so it stays undecided. A cube
    holds when the context lies inside every entry, and fails when the context
    lies outside one.
    """
    if conditions is None:
        return "covers"
    if isinstance(conditions, DecisionCondition):
        return "undecided"
    verdicts = {_entry_holds(entry, context) for entry in conditions}
    if "excludes" in verdicts:
        return "excludes"
    return "covers" if verdicts <= {"covers"} else "undecided"


def authority_verdict(claim: Claim, variable: str, context: Cube) -> Verdict:
    """Whether an authority claim makes its update authoritative for `variable`.

    An exhaustive claim that leaves the variable out excludes it. A claim that
    names the variable is judged by its level and its conditions: a conditional
    claim needs conditions, and a non-authoritative one excludes the variable
    only where its conditions hold.
    """
    scope, level = claim.scope, claim.value.level
    if variable not in scope.items:
        return "excludes" if scope.exhaustive else "undecided"
    holds = conditions_verdict(scope.conditions, context)
    if level == "non_authoritative":
        return "excludes" if holds == "covers" else "undecided"
    if level == "conditional" and scope.conditions is None:
        return "undecided"
    return holds


def _update_authority(
    snap: Snapshot, subjects: tuple[str, ...], variable: str, context: Cube
) -> Verdict:
    """One authoritative claim covers the update; only exclusions exclude it."""
    verdicts = {
        authority_verdict(c, variable, context)
        for c in _asserted(snap, subjects, "authority")
    }
    if "covers" in verdicts:
        return "covers"
    return "excludes" if verdicts == {"excludes"} else "undecided"


# Freshness.


def stated_not_propagated(f: FreshnessValue) -> bool:
    """Whether the reading states that an invalidating event is not propagated.

    The source states that the path gives no update guarantee, and an event
    that can fall in the window meets no revalidation.
    """
    return f.update_guarantee == "none" and event_test(f) == "stale"


def _update_freshness(
    snap: Snapshot,
    subjects: tuple[str, ...],
    effect: EffectValue | None,
    context: Cube,
) -> FreshnessResult:
    """The worst outcome among the readings that apply in `context`.

    A reading whose conditions the context does not settle stays unread.
    """
    outcomes = (
        freshness_result(c.value, effect, stated_not_propagated(c.value))
        for c in _asserted(snap, subjects, "freshness")
        if conditions_verdict(c.scope.conditions, context) == "covers"
    )
    return min(outcomes, key=_WORST_FIRST.index, default="freshness_undocumented")


def _update_facts(
    snap: Snapshot,
    update: BeliefUpdate,
    effect: EffectValue | None,
    variable: str,
    context: Cube,
) -> UpdateFacts:
    subjects = (update.id, update.flow)
    return UpdateFacts(
        update=update.id,
        flow=update.flow,
        authority=_update_authority(snap, subjects, variable, context),
        freshness=_update_freshness(snap, subjects, effect, context),
    )


# The chain.


def _the(items: Iterable[Record], record_id: str):
    for item in items:
        if item.id == record_id:
            return item
    raise KeyError(record_id)


def _ids(records: Iterable[Record]) -> tuple[str, ...]:
    return tuple(r.id for r in records)


def _flows(updates: Iterable[BeliefUpdate]) -> tuple[str, ...]:
    return tuple(u.flow for u in updates)


def _held(
    snap: Snapshot, issuers: tuple[str, ...], variable: str
) -> tuple[Belief, ...]:
    """The beliefs of the `issuers` that represent `variable`."""
    return tuple(
        b for b in snap.beliefs if b.holder in issuers and variable in b.represents
    )


def _updates_of(snap: Snapshot, beliefs: Iterable[str]) -> tuple[BeliefUpdate, ...]:
    wanted = set(beliefs)
    return tuple(u for u in snap.belief_updates if u.belief in wanted)


def _without(ids: Iterable[str], excluded: Iterable[str]) -> tuple[str, ...]:
    gone = set(excluded)
    return tuple(i for i in ids if i not in gone)


def _on_flows(
    updates: Iterable[BeliefUpdate], excluded: Iterable[str]
) -> tuple[BeliefUpdate, ...]:
    """The updates whose flow is not among `excluded`."""
    gone = set(excluded)
    return tuple(u for u in updates if u.flow not in gone)


def _unmet(
    snap: Snapshot, subjects: tuple[str, ...]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The subjects that a source states absent, and those that it shows
    inadequate. A subject that is both counts as absent."""
    absent = _implemented_as(snap, subjects, "stated_absent")
    inadequate = _implemented_as(
        snap, _without(subjects, absent), "demonstrated_inadequate"
    )
    return absent, inadequate


def _links(snap: Snapshot, issuers: tuple[str, ...], variable: str) -> _Links:
    held = _held(snap, issuers, variable)
    absent, inadequate = _unmet(snap, _ids(held))
    live = _without(_ids(held), (*absent, *inadequate))
    updates = _updates_of(snap, live)
    absent_flows, inadequate_flows = _unmet(snap, _flows(updates))
    return _Links(
        held=held,
        absent=absent,
        inadequate=inadequate,
        live=live,
        updates=updates,
        absent_flows=absent_flows,
        inadequate_flows=inadequate_flows,
        paths=_on_flows(updates, (*absent_flows, *inadequate_flows)),
    )


def _cross(subjects: Iterable[str], *attributes: str) -> frozenset[tuple[str, str]]:
    return frozenset((s, a) for s in subjects for a in attributes)


def _pairs(links: _Links, controls: Iterable[str]) -> frozenset[tuple[str, str]]:
    """Each (subject, attribute) pair the chain reads a claim on."""
    path = tuple(s for u in links.paths for s in (u.id, u.flow))
    return (
        _cross(_ids(links.held), "implementation")
        | _cross(_flows(links.updates), "implementation")
        | _cross(path, "authority", "freshness")
        | _cross(controls, "decision_rule", "effect")
    )


def _conflicted(snap: Snapshot, pairs: Iterable[tuple[str, str]]) -> bool:
    return any(
        claim_state(snap, subject, attribute).status == "conflicting"
        for subject, attribute in sorted(pairs)
    )


# The tables the chain walks. A record added to one of them, or edited so that
# the chain reaches it, can settle a finding that no record on the chain names.
CHAIN_TABLES: tuple[str, ...] = ("beliefs", "belief_updates", "control_flows")


def _dependencies(
    snap: Snapshot, pairs: Iterable[tuple[str, str]], records: Iterable[Record]
) -> QuestionDeps:
    return QuestionDeps(
        claims=frozenset(f"{subject}|{attribute}" for subject, attribute in pairs),
        records=tuple(sorted({(r.id, r.rev) for r in records})),
        collections=tuple(collection(t, getattr(snap, t)) for t in CHAIN_TABLES),
    )


def _controls_of(snap: Snapshot, action: str) -> tuple[ControlFlow, ...]:
    return tuple(cf for cf in snap.control_flows if cf.action == action)


def _judged(
    snap: Snapshot, uca_id: str, variable: str
) -> tuple[ContextKnowledgeAssessment, ...]:
    """The assessments of the UCA and variable that stand, whatever their verdict."""
    return tuple(
        a
        for a in current_assessments(snap)
        if (a.uca, a.variable) == (uca_id, variable)
    )


def _flow_records(
    snap: Snapshot, updates: Iterable[BeliefUpdate]
) -> tuple[InformationFlow, ...]:
    wanted = set(_flows(updates))
    return tuple(f for f in snap.information_flows if f.id in wanted)


def chain_facts(snap: Snapshot, uca_id: str, variable: str) -> ChainFacts:
    """Read the chain of one UCA and one variable of its context.

    Raises `KeyError` when the snapshot holds no such UCA or no action for it.
    """
    uca = _the(snap.ucas, uca_id)
    action = _the(snap.control_actions, uca.action)
    links = _links(snap, action.issuers, variable)
    controls = _controls_of(snap, action.id)
    effect = _effect(snap, _ids(controls))
    judged = _judged(snap, uca_id, variable)
    pairs = _pairs(links, _ids(controls))
    read = (
        uca,
        action,
        *links.held,
        *links.updates,
        *_flow_records(snap, links.updates),
        *controls,
        *judged,
    )
    return ChainFacts(
        uca=uca_id,
        variable=variable,
        beliefs=links.live,
        absent_beliefs=links.absent,
        inadequate_beliefs=links.inadequate,
        updates=tuple(
            _update_facts(snap, u, effect, variable, uca.context) for u in links.paths
        ),
        absent_flows=links.absent_flows,
        inadequate_flows=links.inadequate_flows,
        rule_documented=bool(_asserted(snap, _ids(controls), "decision_rule")),
        inadequate=any(a.verdict == "inadequate" for a in judged),
        conflicted=_conflicted(snap, pairs),
        dependencies=_dependencies(snap, pairs, read),
    )


# The rules: one predicate over the facts of a chain for each finding.


def knowledge_undocumented(facts: ChainFacts) -> bool:
    return (
        not facts.beliefs and not facts.absent_beliefs and not facts.inadequate_beliefs
    )


def knowledge_absent(facts: ChainFacts) -> bool:
    return bool(facts.absent_beliefs or facts.inadequate_beliefs) and not facts.beliefs


def source_undocumented(facts: ChainFacts) -> bool:
    return (
        bool(facts.beliefs)
        and not facts.updates
        and not facts.absent_flows
        and not facts.inadequate_flows
    )


def source_absent(facts: ChainFacts) -> bool:
    return bool(facts.absent_flows or facts.inadequate_flows) and not facts.updates


def source_not_authoritative(facts: ChainFacts) -> bool:
    return bool(facts.updates) and all(u.authority == "excludes" for u in facts.updates)


def decision_rule_undocumented(facts: ChainFacts) -> bool:
    return not facts.rule_documented


def _any_update(facts: ChainFacts, outcome: FreshnessResult) -> bool:
    return any(u.freshness == outcome for u in facts.updates)


def information_stale(facts: ChainFacts) -> bool:
    return _any_update(facts, "information_stale")


def stale_window(facts: ChainFacts) -> bool:
    return _any_update(facts, "stale_window")


def freshness_undocumented(facts: ChainFacts) -> bool:
    return _any_update(facts, "freshness_undocumented")


def knowledge_inadequate(facts: ChainFacts) -> bool:
    return facts.inadequate


CHAIN_RULES: tuple[tuple[str, Callable[[ChainFacts], bool]], ...] = (
    ("context.knowledge_undocumented", knowledge_undocumented),
    ("context.knowledge_absent", knowledge_absent),
    ("context.source_undocumented", source_undocumented),
    ("context.source_absent", source_absent),
    ("context.source_not_authoritative", source_not_authoritative),
    ("context.decision_rule_undocumented", decision_rule_undocumented),
    ("context.information_stale", information_stale),
    ("context.stale_window", stale_window),
    ("context.freshness_undocumented", freshness_undocumented),
    ("context.knowledge_inadequate", knowledge_inadequate),
)


def _shown_inadequate(facts: ChainFacts, rule: str) -> bool:
    """Whether `rule` fired on elements a source shows inadequate and none that a
    source states absent. A set that holds both is reported absent."""
    if rule == "context.knowledge_absent":
        return not facts.absent_beliefs
    return rule == "context.source_absent" and not facts.absent_flows


def _message(facts: ChainFacts, rule: str) -> str:
    table = INADEQUATE_MESSAGES if _shown_inadequate(facts, rule) else MESSAGES
    return dict(table)[rule].format(uca=facts.uca, variable=facts.variable)


def _finding(facts: ChainFacts, rule: str, number: int) -> Finding:
    kind = next(spec.kind for spec in RULES if spec.name == rule)
    return Finding(
        id=f"{prefix_of('Finding')}-{number}",
        rule=rule,
        kind=kind,
        severity=dict(SEVERITIES)[kind],
        subjects=(facts.uca, facts.variable),
        dependencies=facts.dependencies,
        status="open",
        message=_message(facts, rule),
    )


def chain_findings(
    snap: Snapshot, uca_id: str, variable: str, next_id: int
) -> tuple[Finding, ...]:
    """The findings of one UCA and one variable, numbered from `next_id`.

    Findings follow the order of `CHAIN_RULES`. A conflicted claim on the chain
    blocks them all.
    """
    facts = chain_facts(snap, uca_id, variable)
    if facts.conflicted:
        return ()
    fired = [name for name, holds in CHAIN_RULES if holds(facts)]
    return tuple(_finding(facts, name, next_id + i) for i, name in enumerate(fired))
