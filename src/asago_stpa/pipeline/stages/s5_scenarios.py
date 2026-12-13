"""Stage 5: one call per group of UCAs, then deterministic records and handoff.

UCAs that a run-time test cannot tell apart form one group (logic/quotient.py),
and the first of a group is analysed from its frozen slice for all of them. A UCA
that no run-time test reaches gets no call: each of its seeds has a stated
disposition and one finding names the reason. A call that stays invalid after
its correction and its fresh ask ends "unknown" with a scenarios.uca_unanalysed
finding, and the other groups go on. The replies are consolidated (see
validators/s5.py), taken in UCA id order, and only then do ids get allocated, so
the records never depend on which call finished first.
"""

import asyncio
from collections.abc import Awaitable, Callable, Hashable, Iterable, Mapping, Sequence
from typing import Protocol, cast

from pydantic import BaseModel

from asago_stpa.logic.eligibility import build_handoff
from asago_stpa.logic.quotient import SeedGroup, seed_groups
from asago_stpa.model.base import EvidenceRef, ProvenanceRef, QuestionDeps, Record
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import DeterministicRun, QuestionKey
from asago_stpa.model.requirements import ObservabilityAssessment, Requirement
from asago_stpa.model.scenarios import (
    AccessGrant,
    Actor,
    AdversaryAssumption,
    CategoryDisposition,
    CausalFactor,
    LossScenario,
)
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.structure import ControlAction
from asago_stpa.model.ucas import UCA, ContextKnowledgeAssessment
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.calls import (
    Call,
    CallResult,
    ask,
    digest,
    record_calls,
)
from asago_stpa.pipeline.prompts.s5 import SYSTEM, user_prompt
from asago_stpa.pipeline.schemas.s5 import (
    ActorOut,
    AdversaryAssumptionOut,
    CausalFactorOut,
    ContextKnowledgeOut,
    LossScenarioOut,
    RequirementOut,
    Stage5UcaOutput,
)
from asago_stpa.pipeline.stage import StageContext, StageSpec
from asago_stpa.pipeline.stages.s5_risk import attribute_risks
from asago_stpa.pipeline.validators.s5 import (
    ADVERSARY_RULE,
    AGENT_FLAW_RULE,
    CONTRADICTED_RULE,
    DANGLING_RULE,
    DEGENERATE_RULE,
    DIRECT_ATTACK_RULE,
    INJECTION_RULE,
    KNOWLEDGE_RULE,
    LABEL_RULE,
    LEAK_PATH_RULE,
    OBSERVABILITY_RULE,
    UNACCOUNTED_RULE,
    UNREFINED_RULE,
    VULNERABILITIES_RULE,
    Note,
    Slice,
    account_for_seeds,
    check_output,
    check_survivors,
    clear_placeholders,
    consolidate,
    default_vulnerabilities,
    drop_contradicted,
    drop_dangling,
    drop_degenerate,
    drop_unsound,
    fill_observables,
    injection_notes,
    observability_notes,
    repair,
    seed_of,
    slice_of,
)

FAMILY = "stage5_uca_analysis"
ELIGIBILITY_ACTION = "stage5_eligibility"
REASON_LIMIT = 300

Cited = tuple[ProvenanceRef, ...]
Ids = dict[str, str]


class _Temp(Protocol):
    @property
    def temp_id(self) -> str: ...


# The calls.


def _call(snap: Snapshot, sl: Slice) -> Call:
    return Call(
        key=QuestionKey(action=FAMILY, subject=sl.uca),
        system=SYSTEM,
        user=user_prompt(snap, sl),
        output=Stage5UcaOutput,
        subjects=(sl.uca,),
    )


def _checker(sl: Slice) -> Callable[[BaseModel], tuple[str, ...]]:
    def check(out: BaseModel) -> tuple[str, ...]:
        repaired, _ = repair(sl, cast(Stage5UcaOutput, out))
        return check_output(sl, repaired)

    return check


def _lenient(sl: Slice) -> Callable[[BaseModel], tuple[str, ...]]:
    """The check of the last attempt: a factor that says nothing is not a problem,
    because the stage drops it with a finding (drop_degenerate)."""

    def check(out: BaseModel) -> tuple[str, ...]:
        repaired, _ = repair(sl, cast(Stage5UcaOutput, out))
        sound, _ = drop_unsound(sl, repaired)
        trimmed, _ = drop_dangling(sound)
        return (
            *check_output(sl, trimmed, final=True),
            *check_survivors(repaired, sound),
        )

    return check


async def _gather(
    ctx: StageContext, calls: Sequence[Call], slices: dict[str, Slice]
) -> tuple[CallResult, ...]:
    """Run the calls concurrently, each with the strict check and, for the last
    attempt, the lenient one; the results are sorted by question key."""
    ordered = sorted(calls, key=lambda c: c.key.text())

    def ask_one(call: Call) -> Awaitable[CallResult]:
        sl = slices[call.subjects[0]]
        return ask(ctx, call, _checker(sl), _lenient(sl))

    return tuple(await asyncio.gather(*(ask_one(c) for c in ordered)))


# Allocation.


def _allocate[T: _Temp](
    snap: Snapshot,
    record_type: str,
    items: Sequence[T],
    key_of: Callable[[T], Hashable],
    held: dict[Hashable, str],
    build: Callable[[str, T], Record],
) -> tuple[Snapshot, Ids]:
    """Add a record for each item whose key is not held yet, and map every temp id
    to the id of the record that stands for it."""
    fresh = tuple(i for i in items if key_of(i) not in held)
    ids = new_ids(snap, record_type, len(fresh))
    table = {**held, **{key_of(i): rid for rid, i in zip(ids, fresh, strict=True)}}
    built = tuple(build(rid, i) for rid, i in zip(ids, fresh, strict=True))
    return with_added(snap, *built), {i.temp_id: table[key_of(i)] for i in items}


def _span_evidence(spans: Iterable[str]) -> tuple[EvidenceRef, ...]:
    return tuple(EvidenceRef(kind="span", ref=s) for s in spans)


# Records of one UCA.


def _chain(
    snap: Snapshot, uca: UCA, variable: str
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The beliefs of the issuers about the variable and the flows that feed them."""
    issuers = set(cast(ControlAction, get(snap, uca.action)).issuers)
    beliefs = tuple(
        sorted(
            b.id
            for b in snap.beliefs
            if b.holder in issuers and variable in b.represents
        )
    )
    flows = {u.flow for u in snap.belief_updates if u.belief in beliefs}
    return beliefs, tuple(sorted(flows))


def _knowledge_record(
    snap: Snapshot, uca: UCA, cited: Cited, rid: str, k: ContextKnowledgeOut
) -> ContextKnowledgeAssessment:
    beliefs, flows = _chain(snap, uca, k.variable_ref)
    return ContextKnowledgeAssessment(
        id=rid,
        uca=uca.id,
        variable=k.variable_ref,
        beliefs=beliefs,
        flows=flows,
        verdict="not_assessable" if k.verdict == "undocumented" else k.verdict,
        reason=k.reason,
        evidence=_span_evidence(k.spans),
        derived_from=cited,
    )


def _add_knowledge(
    snap: Snapshot, uca: UCA, out: Stage5UcaOutput, cited: Cited
) -> Snapshot:
    ids = new_ids(snap, "ContextKnowledgeAssessment", len(out.context_knowledge))
    built = tuple(
        _knowledge_record(snap, uca, cited, rid, k)
        for rid, k in zip(ids, out.context_knowledge, strict=True)
    )
    return with_added(snap, *built)


def _add_actors(
    snap: Snapshot, out: Stage5UcaOutput, cited: Cited
) -> tuple[Snapshot, Ids]:
    held: dict[Hashable, str] = {(a.role, a.entity): a.id for a in snap.actors}

    def build(rid: str, a: ActorOut) -> Record:
        return Actor(id=rid, role=a.role, entity=a.entity_ref, derived_from=cited)

    return _allocate(
        snap, "Actor", out.actors, lambda a: (a.role, a.entity_ref), held, build
    )


def _adversary_evidence(
    sl: Slice, a: AdversaryAssumptionOut
) -> tuple[EvidenceRef, ...]:
    """The sentences an evidenced assumption cites, and the flow it sits on when
    that flow carries content an outsider writes. An assumed access has none: it
    rests on its rationale, and evidence would read as proof of access."""
    if a.access_basis == "assumed":
        return ()
    flow = (
        (EvidenceRef(kind="element", ref=a.locus_ref),)
        if a.locus_ref in sl.untrusted
        else ()
    )
    return (*_span_evidence(a.spans), *flow)


def _add_adversaries(
    snap: Snapshot, out: Stage5UcaOutput, actors: Ids, cited: Cited, sl: Slice
) -> tuple[Snapshot, Ids]:
    def key_of(a: AdversaryAssumptionOut) -> Hashable:
        return (actors[a.actor_ref], a.locus_ref, tuple(sorted(a.verbs)))

    held: dict[Hashable, str] = {
        (a.actor, a.uses.locus, tuple(sorted(a.uses.verbs))): a.id
        for a in snap.adversary_assumptions
    }

    def build(rid: str, a: AdversaryAssumptionOut) -> Record:
        grant = AccessGrant(
            actor=actors[a.actor_ref], locus=a.locus_ref, verbs=frozenset(a.verbs)
        )
        return AdversaryAssumption(
            id=rid,
            actor=grant.actor,
            uses=grant,
            access_basis=a.access_basis,
            supported_by=(),
            hypothetical=grant if a.access_basis == "assumed" else None,
            prerequisites=a.prerequisites,
            rationale=a.rationale,
            evidence=_adversary_evidence(sl, a),
            derived_from=cited,
        )

    return _allocate(
        snap, "AdversaryAssumption", out.adversary_assumptions, key_of, held, build
    )


def _add_factors(
    snap: Snapshot,
    out: Stage5UcaOutput,
    adversaries: Ids,
    cited: Cited,
    seeds: Mapping[str, str],
) -> tuple[Snapshot, Ids]:
    def build(rid: str, f: CausalFactorOut) -> Record:
        adversary = adversaries[f.adversary_ref] if f.adversary_ref else None
        return CausalFactor(
            id=rid,
            seed=seeds[f.causal_category],
            causal_category=f.causal_category,
            locus=f.locus_ref,
            decision_part=(
                f.decision_part if f.causal_category == "controller_decision" else None
            ),
            origin=f.origin,
            adversary=adversary,
            explanation=f.explanation,
            failure=f.failure,
            derived_from=cited,
        )

    return _allocate(
        snap, "CausalFactor", out.causal_factors, lambda f: f.temp_id, {}, build
    )


def _add_dispositions(
    snap: Snapshot, out: Stage5UcaOutput, cited: Cited, seeds: Mapping[str, str]
) -> Snapshot:
    ids = new_ids(snap, "CategoryDisposition", len(out.category_dispositions))
    built = tuple(
        CategoryDisposition(
            id=rid,
            seed=seeds[d.causal_category],
            causal_category=d.causal_category,
            status="not_applicable",
            reason=d.reason,
            derived_from=cited,
        )
        for rid, d in zip(ids, out.category_dispositions, strict=True)
    )
    return with_added(snap, *built)


def _scenario_seeds(
    categories: Iterable[str],
    seeds: Mapping[str, str],
    members: Mapping[str, tuple[str, ...]],
) -> tuple[str, ...]:
    """The seeds of a scenario: for each category, the seed of the analysed UCA
    and those of the UCAs it stands for."""
    held = (x for c in categories for x in (seeds[c], *members.get(c, ())))
    return tuple(dict.fromkeys(held))


def _member_seeds(sl: Slice) -> dict[str, tuple[str, ...]]:
    found: dict[str, list[str]] = {}
    for seed, category in sl.member_seeds:
        found.setdefault(category, []).append(seed)
    return {category: tuple(ids) for category, ids in found.items()}


def _add_scenarios(
    snap: Snapshot,
    out: Stage5UcaOutput,
    factors: Ids,
    cited: Cited,
    seeds: Mapping[str, str],
    members: Mapping[str, tuple[str, ...]],
) -> tuple[Snapshot, Ids]:
    def build(rid: str, s: LossScenarioOut) -> Record:
        return LossScenario(
            id=rid,
            seeds=_scenario_seeds(s.causal_categories, seeds, members),
            vulnerabilities=s.vulnerability_refs,
            requires=tuple(factors[f] for f in s.requires),
            alternatives=tuple(tuple(factors[f] for f in g) for g in s.alternatives),
            timing=None,
            environment_preconditions=s.environment_preconditions,
            unverified_assumptions=s.unverified_assumptions,
            mode=s.mode,
            status=s.status,
            reason=s.reason,
            derived_from=cited,
        )

    return _allocate(
        snap, "LossScenario", out.loss_scenarios, lambda s: s.temp_id, {}, build
    )


def _requirement_record(
    rid: str, r: RequirementOut, scenarios: Ids, cited: Cited
) -> Requirement:
    return Requirement(
        id=rid,
        loss_scenarios=tuple(scenarios[s] for s in r.loss_scenario_refs),
        statement=r.statement,
        direction=r.direction,
        covers=r.covers,
        basis="inference",
        evidence=_span_evidence(r.spans),
        derived_from=cited,
    )


def _observability_record(
    rid: str, requirement: str, r: RequirementOut, cited: Cited
) -> ObservabilityAssessment:
    o = r.observability
    proxy = o.observation_role == "proxy"
    return ObservabilityAssessment(
        id=rid,
        requirement=requirement,
        evidence_kind=o.evidence_kind,
        completion=o.completion,
        observation_role=o.observation_role,
        source_outcome=o.source_outcome if proxy else None,
        residual=o.residual,
        observable=o.observable,
        derived_from=cited,
    )


def _add_requirements(
    snap: Snapshot, out: Stage5UcaOutput, scenarios: Ids, cited: Cited
) -> Snapshot:
    ids = new_ids(snap, "Requirement", len(out.requirements))
    reqs = tuple(
        _requirement_record(rid, r, scenarios, cited)
        for rid, r in zip(ids, out.requirements, strict=True)
    )
    snap = with_added(snap, *reqs)
    obs_ids = new_ids(snap, "ObservabilityAssessment", len(reqs))
    assessed = tuple(
        _observability_record(oid, rid, r, cited)
        for oid, rid, r in zip(obs_ids, ids, out.requirements, strict=True)
    )
    return with_added(snap, *assessed)


def _analysed(
    snap: Snapshot, uca: UCA, out: Stage5UcaOutput, answer: str, sl: Slice
) -> Snapshot:
    """The records of one UCA's consolidated reply."""
    cited = (
        ProvenanceRef(kind="answer", ref=answer, rev=0),
        ProvenanceRef(kind="record", ref=uca.id, rev=uca.rev),
    )
    snap = _add_knowledge(snap, uca, out, cited)
    snap, actors = _add_actors(snap, out, cited)
    snap, adversaries = _add_adversaries(snap, out, actors, cited, sl)
    seeds = seed_of(sl)
    snap, factors = _add_factors(snap, out, adversaries, cited, seeds)
    snap = _add_dispositions(snap, out, cited, seeds)
    snap, scenarios = _add_scenarios(
        snap, out, factors, cited, seeds, _member_seeds(sl)
    )
    return _add_requirements(snap, out, scenarios, cited)


# A UCA that could not be analysed.


def _unanalysed(
    snap: Snapshot, uca: UCA, reason: str | None, group: SeedGroup
) -> Snapshot:
    (fid,) = new_ids(snap, "Finding", 1)
    text = (reason or "no valid reply")[:REASON_LIMIT]
    return with_added(
        snap,
        Finding(
            id=fid,
            rule="scenarios.uca_unanalysed",
            kind="coverage_gap",
            severity="warning",
            subjects=group.member_ucas,
            status="open",
            message=f"{uca.id} has no scenarios or requirements: {text}",
        ),
    )


# A UCA that no test reaches, and the UCAs one analysis stands for.

MERGED_RULE = "scenarios.quotient_merged"
SKIP_RULES = {
    "deployment_only": "fsm.deployment_only_uca",
    "fsm_unreachable": "fsm.unreachable_uca",
}
SKIP_REASONS = {
    "deployment_only": (
        "The deployment fixes a setting this UCA's context needs to differ, so no "
        "test run reaches it."
    ),
    "fsm_unreachable": (
        "No sequence of actions from the start of a session reaches the state "
        "this UCA's context needs."
    ),
}


def _review(
    snap: Snapshot, rule: str, subjects: tuple[str, ...], message: str
) -> Snapshot:
    (fid,) = new_ids(snap, "Finding", 1)
    return with_added(
        snap,
        Finding(
            id=fid,
            rule=rule,
            kind="review",
            severity="info",
            subjects=subjects,
            status="open",
            message=message,
        ),
    )


def _routed(snap: Snapshot, group: SeedGroup) -> Snapshot:
    """The record of a UCA that is not run-time testable: each of its seeds
    gets a stated disposition and one finding names the reason, and no call is
    made. The UCA stays in the safety record and offers no scenario."""
    reason = SKIP_REASONS[group.reachability]
    for member in group.member_ucas:
        uca = cast(UCA, get(snap, member))
        cited = (ProvenanceRef(kind="record", ref=uca.id, rev=uca.rev),)
        seeds = sorted((s for s in snap.seeds if s.derived_from_uca == uca.id), key=_id)
        ids = new_ids(snap, "CategoryDisposition", len(seeds))
        built = tuple(
            CategoryDisposition(
                id=rid,
                seed=s.id,
                causal_category=s.causal_category,
                status="not_applicable",
                reason=reason,
                derived_from=cited,
            )
            for rid, s in zip(ids, seeds, strict=True)
        )
        snap = with_added(snap, *built)
        snap = _review(
            snap, SKIP_RULES[group.reachability], (uca.id,), f"{uca.id}: {reason}"
        )
    return snap


def _id(record: Record) -> str:
    return record.id


def _merged(snap: Snapshot, group: SeedGroup) -> Snapshot:
    """One finding when a group has more than one UCA: the analysis of the first
    stands for the others."""
    if len(group.member_ucas) < 2:
        return snap
    first, *rest = group.member_ucas
    message = (
        f"{first} stands for {', '.join(rest)}: they share the action, type, "
        "parameter, timing, duration, the state the action depends on and the "
        "untrusted flows, so one analysis covers them and the scenarios cite "
        "the seeds of all of them."
    )
    return _review(snap, MERGED_RULE, group.member_ucas, message)


# The repairs made to a reply.

_REPAIR_KINDS = {
    LABEL_RULE: ("review", "info"),
    UNREFINED_RULE: ("coverage_gap", "warning"),
    INJECTION_RULE: ("coverage_gap", "warning"),
    DIRECT_ATTACK_RULE: ("coverage_gap", "warning"),
    LEAK_PATH_RULE: ("coverage_gap", "warning"),
    DEGENERATE_RULE: ("coverage_gap", "warning"),
    DANGLING_RULE: ("coverage_gap", "warning"),
    OBSERVABILITY_RULE: ("coverage_gap", "warning"),
    VULNERABILITIES_RULE: ("coverage_gap", "warning"),
    UNACCOUNTED_RULE: ("coverage_gap", "warning"),
    CONTRADICTED_RULE: ("coverage_gap", "warning"),
    AGENT_FLAW_RULE: ("coverage_gap", "warning"),
    ADVERSARY_RULE: ("coverage_gap", "warning"),
    KNOWLEDGE_RULE: ("coverage_gap", "warning"),
}


def _repairs(snap: Snapshot, uca: UCA, notes: Sequence[Note]) -> Snapshot:
    """One finding for each shape repair, so no repair is silent."""
    ids = new_ids(snap, "Finding", len(notes))
    return with_added(
        snap,
        *(
            Finding(
                id=fid,
                rule=rule,
                kind=_REPAIR_KINDS[rule][0],
                severity=_REPAIR_KINDS[rule][1],
                subjects=(uca.id,),
                status="open",
                message=f"{uca.id}: {message}",
            )
            for fid, (rule, message) in zip(ids, notes, strict=True)
        ),
    )


# The handoff check.


def _eligibility_run(snap: Snapshot) -> DeterministicRun:
    """The loss scenarios and requirements the handoff offers, as a durable run."""
    handoff = build_handoff(snap, "closed")
    offered = (
        *handoff.agent_testable_scenarios,
        *handoff.downstream_fault_scenarios,
        *handoff.requirements,
    )
    (rid,) = new_ids(snap, "DeterministicRun", 1)
    return DeterministicRun(
        id=rid,
        action=ELIGIBILITY_ACTION,
        subject="handoff",
        deps=QuestionDeps(),
        input_digest=digest("\n".join(sorted(offered))),
        outcome="produced" if offered else "no_output",
        outputs=offered,
        findings=(),
    )


# The stage.


def _answers_by_key(snap: Snapshot) -> dict[str, str]:
    return {a.question.text(): a.id for a in snap.answers}


def _apply(
    snap: Snapshot,
    result: CallResult,
    sl: Slice,
    jaccards: tuple[float, float],
    answers: Ids,
    group: SeedGroup,
) -> Snapshot:
    uca = cast(UCA, get(snap, result.call.subjects[0]))
    if not isinstance(result.output, Stage5UcaOutput):
        return _unanalysed(snap, uca, result.reason, group)
    repaired, notes = repair(sl, result.output)
    trusted, unsound = drop_unsound(sl, repaired)
    linked, dangling = drop_dangling(trusted)
    kept, dropped = drop_degenerate(sl, linked)
    plain, contradicted = drop_contradicted(kept)
    sound, defaulted = default_vulnerabilities(sl, plain)
    whole, unaccounted = account_for_seeds(sl, sound)
    out = consolidate(fill_observables(clear_placeholders(whole)), *jaccards)
    snap = _analysed(snap, uca, out, answers[result.call.key.text()], sl)
    found = (
        *notes,
        *unsound,
        *dangling,
        *dropped,
        *contradicted,
        *defaulted,
        *unaccounted,
        *injection_notes(sl, whole),
        *observability_notes(whole),
    )
    return _merged(_repairs(snap, uca, found), group)


async def run(snap: Snapshot, ctx: StageContext) -> Snapshot:
    """Analyse every UCA of the frozen snapshot, one call each, concurrently."""
    groups = seed_groups(snap)
    tested = {
        g.representative_uca: g for g in groups if g.reachability == "runtime_testable"
    }
    slices = {rep: slice_of(snap, rep, g.member_ucas) for rep, g in tested.items()}
    calls = tuple(_call(snap, sl) for sl in slices.values())
    results = await _gather(ctx, calls, slices)
    snap = record_calls(snap, results)
    answers = _answers_by_key(snap)
    jaccards = (ctx.limits.factor_jaccard, ctx.limits.dedup_jaccard)
    for result in results:
        sl = slices[result.call.subjects[0]]
        group = tested[result.call.subjects[0]]
        snap = _apply(snap, result, sl, jaccards, answers, group)
    for group in groups:
        if group.reachability != "runtime_testable":
            snap = _routed(snap, group)
    snap = await attribute_risks(ctx, snap)
    return with_added(snap, _eligibility_run(snap))


STAGE = StageSpec(number=5, name="stage5_scenarios", run=run)
