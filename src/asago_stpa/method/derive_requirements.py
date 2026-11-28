"""The actions of the requirements step and the check of claim conflicts: the
requirements that prevent the loss scenarios of each unsafe control action, what
would show that each requirement holds, the trace of the requirements to the
conflicts they touch, and the conflicts among the claims of one subject and
attribute.

Each action is one `ActionSpec`, built as in the loss-scenario module. A
consequence numbers the records it creates `n1`, `n2`, ... and cites the answer
or run that produced them under the reserved ref `n0`; `apply` allocates the
canonical ids. A conflict between claims keeps its canonical id, because
`find_conflicts` numbers it after the conflicts the snapshot already holds.

A question about the requirements is asked for each unsafe control action whose
loss scenarios are refined, keyed by the action and naming it first among its
subjects, then the refined scenarios it covers. A question about how a
requirement can be observed is keyed by the requirement and names its loss
scenarios after it. A question of the claim check is keyed by one pair, written
`<subject>|<attribute>`, as in the dependencies of a question.
"""

from collections.abc import Iterable
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from asago_stpa.delta import CandidateDelta
from asago_stpa.logic.checks import SEVERITIES
from asago_stpa.logic.claim_state import find_conflicts, standings
from asago_stpa.logic.current import (
    current_conflicts,
    current_control_flows,
    current_requirements,
    current_scenarios,
    current_seeds,
    current_ucas,
)
from asago_stpa.logic.trace import trace_requirements
from asago_stpa.method.common import (
    RUN_REF,
    added,
    cited_by_run,
    collection,
    deps,
    merged,
    numbered,
    provenance,
    template_path,
)
from asago_stpa.method.define_purpose import SOURCE, THESIS
from asago_stpa.method.replies import AnswerSchema
from asago_stpa.method.spec import ActionSpec, Citation, Subject
from asago_stpa.method.structure_sources import POH, Text
from asago_stpa.model.base import (
    Frozen,
    LsId,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SpanId,
    deps_digest,
)
from asago_stpa.model.claims import Claim, ClaimConflict
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.requirements import ObservabilityAssessment, Requirement
from asago_stpa.model.scenarios import LossScenario
from asago_stpa.model.snapshot import Snapshot, get
from asago_stpa.model.structure import BeliefUpdate, ControlAction
from asago_stpa.model.ucas import UCA

STEP = "derive_requirements"
FAMILY = "derive_requirements"
DERIVE_ACTION = "derive_requirements_for_ucas"
OBSERVABILITY_ACTION = "assess_requirement_observability"
TRACE_ACTION = "trace_requirements"
CLAIM_CONFLICT_ACTION = "check_claim_conflicts"
ASSEMBLE_ACTION = "assemble_scenarios"
CONFLICT_RULE = "claims.conflicting"

# The key of the one question that traces every requirement.
TRACE_KEY = "requirements"
# Joins the subject and the attribute of one claim pair, as in `QuestionDeps`.
PAIR_JOINER = "|"
EXTENSIONS = ("spans", "tool_schema")

EvidenceKind = Literal["attempt", "outcome", "reply", "state", "result", "unknown"]


# Answers.


def _distinct(items: Iterable[str], what: str) -> None:
    """Raise when two of `items` are the same."""
    held = list(items)
    if len(set(held)) != len(held):
        raise ValueError(f"{what} twice")


class RequirementItem(Frozen):
    """One requirement: what it states, whether the system must or must not do it,
    where it is checked, and the loss scenarios it prevents."""

    statement: Text
    direction: Literal["required", "forbidden"]
    covers: Literal["at_issue", "issue_to_effect"]
    loss_scenarios: tuple[LsId, ...] = Field(min_length=1)

    @field_validator("loss_scenarios")
    @classmethod
    def _scenarios_once(cls, scenarios: tuple[str, ...]) -> tuple[str, ...]:
        _distinct(scenarios, "the requirement names a loss scenario")
        return scenarios


class DeriveRequirementsAnswer(Frozen):
    kind: Literal["answer"]
    requirements: tuple[RequirementItem, ...]


class AssessRequirementObservabilityAnswer(Frozen):
    """What evidence would show one requirement holds, and what it leaves out."""

    kind: Literal["answer"]
    evidence_kind: EvidenceKind
    completion: Text | None
    observation_role: Literal["source", "proxy"] | None
    source_outcome: Text | None
    residual: Text | None
    spans: tuple[SpanId, ...]

    @field_validator("spans")
    @classmethod
    def _spans_once(cls, spans: tuple[str, ...]) -> tuple[str, ...]:
        _distinct(spans, "the answer cites a sentence")
        return spans

    @model_validator(mode="after")
    def _source_outcome_iff_proxy(self) -> Self:
        proxy = self.observation_role == "proxy"
        if proxy and self.source_outcome is None:
            raise ValueError(
                "a proxy observation stands in for an outcome and names it at its "
                "source"
            )
        if not proxy and self.source_outcome is not None:
            raise ValueError("only a proxy observation names a source outcome")
        return self


# What the snapshot says of the scenarios of one requirement.


def _unique[R: Record](records: Iterable[R]) -> tuple[R, ...]:
    """The records, each once, in the order first seen."""
    return tuple({record.id: record for record in records}.values())


def _with_claims(base: QuestionDeps, pairs: Iterable[str]) -> QuestionDeps:
    """`base` with the claim pairs `<subject>|<attribute>` read as well."""
    return base.model_copy(update={"claims": frozenset(pairs)})


def _pair(subject: str, attribute: str) -> str:
    return f"{subject}{PAIR_JOINER}{attribute}"


def _factors_of(scenario: LossScenario) -> tuple[str, ...]:
    """The factors a scenario names, the required ones first."""
    return (*scenario.requires, *(f for group in scenario.alternatives for f in group))


def _effects_of(snap: Snapshot, action: str) -> tuple[str, ...]:
    """The claim pairs that state what a control action does once it is issued."""
    return tuple(
        _pair(f.id, "effect") for f in current_control_flows(snap) if f.action == action
    )


def _cluster(snap: Snapshot, uca: UCA) -> tuple[LossScenario, ...]:
    """The refined loss scenarios that stand and join a seed derived from the unsafe
    control action."""
    seeds = {s.id for s in snap.seeds if s.derived_from_uca == uca.id}
    return tuple(
        s
        for s in current_scenarios(snap)
        if s.status == "refined" and not seeds.isdisjoint(s.seeds)
    )


def _ucas_of(snap: Snapshot, scenarios: Iterable[LossScenario]) -> tuple[UCA, ...]:
    """The unsafe control actions the seeds of the scenarios derive from."""
    seeds = {seed for scenario in scenarios for seed in scenario.seeds}
    derived = merged(s.derived_from_uca for s in snap.seeds if s.id in seeds)
    return tuple(u for u in current_ucas(snap) if u.id in derived)


def _issued_updates(snap: Snapshot, action: ControlAction) -> tuple[BeliefUpdate, ...]:
    """The belief updates of the beliefs held by the responsibility that issues
    the action: the feedback the controller decides on."""
    held = {b.id for b in snap.beliefs if b.holder == action.issuer}
    return tuple(u for u in snap.belief_updates if u.belief in held)


def _observed_pairs(snap: Snapshot, action: ControlAction) -> tuple[str, ...]:
    """The claim pairs on what the action does, how it is bound and how fresh its
    feedback is."""
    return (
        *_effects_of(snap, action.id),
        _pair(action.id, "binding"),
        *(_pair(u.id, "freshness") for u in _issued_updates(snap, action)),
    )


# Questions.


def _named(snap: Snapshot, ids: Iterable[str]) -> tuple[Record, ...]:
    """The records the ids name, each once."""
    return tuple(get(snap, item) for item in merged(ids))


def _derive_records(
    snap: Snapshot, uca: UCA, cluster: tuple[LossScenario, ...]
) -> tuple[Record, ...]:
    """What the requirements of a cluster rest on."""
    seeds = _named(snap, (s for scenario in cluster for s in scenario.seeds))
    factors = _named(snap, (f for scenario in cluster for f in _factors_of(scenario)))
    constraints = (c for c in snap.controller_constraints if c.uca == uca.id)
    return _unique((uca, *seeds, *cluster, *factors, *constraints))


def _derive_question(
    snap: Snapshot, uca: UCA, cluster: tuple[LossScenario, ...]
) -> Subject:
    records = _derive_records(snap, uca, cluster)
    return Subject(
        key=uca.id,
        subjects=(uca.id, *(s.id for s in cluster)),
        deps=_with_claims(deps(snap, records), _effects_of(snap, uca.action)),
    )


def derive_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per unsafe control action that has refined loss scenarios. It
    reads the action, the seeds and scenarios of its cluster, their factors, the
    controller constraints of the action and the claims on its effect."""
    return tuple(
        _derive_question(snap, uca, cluster)
        for uca in current_ucas(snap)
        if (cluster := _cluster(snap, uca))
    )


def _feedback(snap: Snapshot, actions: Iterable[ControlAction]) -> tuple[Record, ...]:
    """The belief updates that feed the controllers of the actions, and the
    information flows they carry."""
    updates = _unique(u for a in actions for u in _issued_updates(snap, a))
    return (*updates, *(get(snap, u.flow) for u in updates))


def _observability_question(snap: Snapshot, requirement: Requirement) -> Subject:
    scenarios = _named(snap, requirement.loss_scenarios)
    ucas = _ucas_of(snap, scenarios)
    actions = _named(snap, (u.action for u in ucas))
    records = _unique(
        (requirement, *scenarios, *ucas, *actions, *_feedback(snap, actions))
    )
    pairs = merged(p for a in actions for p in _observed_pairs(snap, a))
    return Subject(
        key=requirement.id,
        subjects=(requirement.id, *requirement.loss_scenarios),
        deps=_with_claims(deps(snap, records), pairs),
    )


def observability_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per requirement that stands. It reads the requirement, its loss
    scenarios, their unsafe control actions and control actions, the feedback to the
    controller, and the claims on what the actions do, how they are bound and how
    fresh the feedback is."""
    return tuple(_observability_question(snap, r) for r in current_requirements(snap))


def trace_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject that reads every requirement that stands and the chain behind it,
    and the conflicts it can touch."""
    chain = (
        *current_requirements(snap),
        *current_scenarios(snap),
        *current_seeds(snap),
        *current_ucas(snap),
    )
    reads = (
        collection("control_conflicts", current_conflicts(snap)),
        collection("claim_conflicts", snap.claim_conflicts),
    )
    return (Subject(key=TRACE_KEY, subjects=(), deps=deps(snap, chain, reads)),)


def _active(snap: Snapshot) -> tuple[Claim, ...]:
    standing = dict(standings(snap))
    return tuple(c for c in snap.claims if standing[c.id] == "active")


def claim_pair_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per pair of subject and attribute that has active claims, in
    the order of the pairs. It reads those claims and the pair."""
    groups: dict[tuple[str, str], list[Claim]] = {}
    for claim in _active(snap):
        groups.setdefault((claim.subject, claim.attribute), []).append(claim)
    return tuple(
        Subject(
            key=_pair(*pair),
            subjects=(pair[0],),
            deps=_with_claims(deps(snap, groups[pair]), (_pair(*pair),)),
        )
        for pair in sorted(groups)
    )


# Consequences.


def _check_cluster(subject: Subject, item: RequirementItem) -> None:
    """Raise unless the requirement names refined loss scenarios of the cluster."""
    for scenario in item.loss_scenarios:
        if scenario not in subject.subjects[1:]:
            raise ValueError(
                f"{scenario} is not a refined loss scenario of {subject.key}"
            )


def _requirement(
    handle: str, item: RequirementItem, cited: tuple[ProvenanceRef, ...]
) -> Requirement:
    return Requirement(
        id=handle,
        loss_scenarios=item.loss_scenarios,
        statement=item.statement,
        direction=item.direction,
        covers=item.covers,
        basis="inference",
        evidence=(),
        derived_from=cited,
    )


def derive_consequence(
    snap: Snapshot, subject: Subject, answer: DeriveRequirementsAnswer
) -> CandidateDelta:
    """One requirement for each the answer states, citing the unsafe control
    action and the scenarios of its cluster."""
    for item in answer.requirements:
        _check_cluster(subject, item)
    cited = provenance(snap, subject)
    return CandidateDelta(
        new=numbered(answer.requirements, lambda h, item: _requirement(h, item, cited))
    )


def observability_consequence(
    snap: Snapshot, subject: Subject, answer: AssessRequirementObservabilityAnswer
) -> CandidateDelta:
    """One assessment of the requirement. The sentences the answer cites stay in
    the answer: the record has no field for them."""
    made = ObservabilityAssessment(
        id="n1",
        requirement=subject.key,
        evidence_kind=answer.evidence_kind,
        completion=answer.completion,
        observation_role=answer.observation_role,
        source_outcome=answer.source_outcome,
        residual=answer.residual,
        derived_from=provenance(snap, subject),
    )
    return CandidateDelta(new=added((made,)))


def trace_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The run under `n1`, with the requirements it traced as its output. It makes
    no record: the conflicts a requirement touches follow from the records."""
    outputs = tuple(requirement for requirement, _ in trace_requirements(snap))
    run = DeterministicRun(
        id="n1",
        action=TRACE_ACTION,
        subject=subject.key,
        scope=subject.scope,
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="produced" if outputs else "no_output",
        outputs=outputs,
        findings=(),
    )
    return CandidateDelta(runs=(run,))


def _pair_of(subject: Subject) -> tuple[str, str]:
    element, _, attribute = subject.key.partition(PAIR_JOINER)
    return element, attribute


def _conflict_finding(handle: str, conflict: ClaimConflict, deps_read: QuestionDeps):
    kind = next(spec.kind for spec in RULES if spec.name == CONFLICT_RULE)
    claims = ", ".join(claim_id for claim_id, _ in conflict.claims)
    return Finding(
        id=handle,
        rule=CONFLICT_RULE,
        kind=kind,
        severity=dict(SEVERITIES)[kind],
        subjects=(conflict.subject,),
        dependencies=deps_read,
        status="open",
        message=f"{conflict.id}: the claims {claims} on the {conflict.attribute} "
        f"of {conflict.subject} cannot all hold together.",
    )


def claim_conflict_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The conflicts among the claims of the pair that no open conflict records,
    each citing the run, and one finding for each."""
    pair = _pair_of(subject)
    found = tuple(
        c.model_copy(update={"derived_from": (RUN_REF,)})
        for c in find_conflicts(snap)
        if (c.subject, c.attribute) == pair
    )
    findings = (
        _conflict_finding(f"n{number}", c, subject.deps)
        for number, c in enumerate(found, 1)
    )
    return CandidateDelta(new=added(found), findings=cited_by_run(findings))


# The specs.

DERIVE_REQUIREMENTS_FOR_UCAS = ActionSpec(
    name=DERIVE_ACTION,
    title="Derive the requirements that prevent the loss scenarios of each "
    "unsafe control action",
    renamed_from=("R1",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(source=POH, locator="section 3.3.1, the requirements"),
        Citation(source=THESIS, locator="section 4.3, the requirements"),
        Citation(source=SOURCE, locator="p. 41, controller constraints"),
        Citation(source=THESIS, locator="section 3.4.1, issue versus effect"),
    ),
    substitutions=(
        "Clustering the requirements by the unsafe control action they come from "
        "is ours.",
    ),
    procedure=(
        "Read the unsafe control action, the controller constraint that prevents "
        "it and the refined loss scenarios of its cluster, with their factors.",
        "State each requirement that prevents those loss scenarios without naming "
        "a solution, and say whether the system must do something or must not.",
        "Name the loss scenarios each requirement prevents; use only the "
        "scenarios of the cluster.",
        "Ask whether the requirement holds from the moment the action is issued "
        "to the moment it takes effect, allowing for queue delay, revocation and "
        "retry. Mark it as covering the moment of issue only, or as covering "
        "issue to effect.",
    ),
    enumerate=derive_subjects,
    view=FAMILY,
    concepts=("requirement", "loss_scenario", "unsafe_control_action", "causal_factor"),
    allowed_extensions=EXTENSIONS,
    question=template_path(DERIVE_ACTION),
    answer=AnswerSchema(content=DeriveRequirementsAnswer),
    consequence=derive_consequence,
    creates=("Requirement",),
    revises=(),
    requires=(ASSEMBLE_ACTION,),
    gates=(TRACE_ACTION,),
    stop_when="The enumerator yields no new subject: every unsafe control action "
    "with refined loss scenarios has its requirements stated or none named.",
)

ASSESS_REQUIREMENT_OBSERVABILITY = ActionSpec(
    name=OBSERVABILITY_ACTION,
    title="Assess what evidence would show that each requirement holds",
    renamed_from=("R2",),
    step=STEP,
    family=FAMILY,
    kind="judgement",
    label="ours",
    sources=(),
    substitutions=(),
    procedure=(
        "Read the requirement, its loss scenarios, the effect and binding of the "
        "actions involved and the feedback to the controller.",
        "Name the evidence that would show compliance or violation: an attempt, a "
        "completed outcome, a reply, a state change or a result.",
        "State what evidence at the level of the attempt leaves unobserved.",
        "When the evidence is a proxy, name the outcome at its source that it "
        "stands in for; when it is the outcome itself, name none.",
        "State what the evidence leaves uncovered, and cite the sentences the "
        "judgement rests on.",
    ),
    enumerate=observability_subjects,
    view=FAMILY,
    concepts=("requirement", "observability"),
    allowed_extensions=("tool_schema",),
    question=template_path(OBSERVABILITY_ACTION),
    answer=AnswerSchema(content=AssessRequirementObservabilityAnswer),
    consequence=observability_consequence,
    creates=("ObservabilityAssessment",),
    revises=(),
    requires=(DERIVE_ACTION,),
    gates=(TRACE_ACTION,),
    stop_when="The enumerator yields no new subject: every requirement has its "
    "observability assessed.",
)

TRACE_REQUIREMENTS = ActionSpec(
    name=TRACE_ACTION,
    title="Trace the requirements to the conflicts they touch",
    renamed_from=("R3",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(Citation(source=THESIS, locator="equations 3 and 5, control conflicts"),),
    substitutions=(
        "The trace does not compare the statements of two requirements; the "
        "analysts judge whether two requirements contradict each other.",
    ),
    procedure=(
        "Take every requirement in the order the analysis holds them.",
        "Follow each requirement to the unsafe control actions behind its loss "
        "scenarios.",
        "Carry each recorded control conflict to the requirements whose unsafe "
        "control action is on the same action, shares its context and cites one of "
        "its vulnerabilities.",
        "Record the run with the requirements it traced as its output, and create "
        "no record.",
    ),
    enumerate=trace_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=trace_consequence,
    creates=(),
    revises=(),
    requires=(DERIVE_ACTION, OBSERVABILITY_ACTION),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the current "
    "requirements, their chain and the recorded conflicts.",
)

REQUIREMENT_SPECS: tuple[ActionSpec, ...] = (
    DERIVE_REQUIREMENTS_FOR_UCAS,
    ASSESS_REQUIREMENT_OBSERVABILITY,
    TRACE_REQUIREMENTS,
)

CHECK_CLAIM_CONFLICTS = ActionSpec(
    name=CLAIM_CONFLICT_ACTION,
    title="Find the claims of one subject and attribute that cannot all hold",
    renamed_from=(),
    step="all",
    family=None,
    kind="deterministic",
    label="ours",
    sources=(),
    substitutions=(),
    procedure=(
        "Take each pair of subject and attribute that has active claims; claims a "
        "resolution superseded or withdrew do not count.",
        "Find the groups of active claims on the pair whose values cannot all "
        "hold, for the contexts and items they share.",
        "Record each group that no open conflict records as a conflict between "
        "those claims at their revisions.",
        "Report each new conflict as a finding that names the subject, and "
        "choose no value among the claims.",
    ),
    enumerate=claim_pair_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=claim_conflict_consequence,
    creates=("ClaimConflict", "Finding"),
    revises=(),
    requires=(),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the active "
    "claims of every pair.",
)

CLAIM_CONFLICT_SPEC = CHECK_CLAIM_CONFLICTS
