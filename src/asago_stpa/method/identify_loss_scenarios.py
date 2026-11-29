"""The actions of the loss-scenario step: the four seeds of each unsafe control
action, the causes of the controller's decision (its components, the update of a
belief, an attacked algorithm), the causes of the information it holds
(information that misleads, the faults of information, attacked information),
the causes in the control path and in the controlled process, the causes no
other question asks for, the assembly of the loss scenarios, the check that the
sources ground each cause, and the hand-off of the elements an answer added to
the structure.

Each action is one `ActionSpec`, built as in the identify_ucas module. A
consequence numbers the records it creates `n1`, `n2`, ... and cites the answer
or run that produced them under the reserved ref `n0`; `apply` allocates the
canonical ids. Two kinds of record keep their canonical id, because a claim names
it inside a scope item that `apply` does not rewrite: a seed (numbered after the
seeds the snapshot holds) and a new actor (numbered after the actors it holds).

A question about the decision of the controller is asked for each class 1 seed,
a question about its information for each class 2 seed, a question about the
control path for each class 3 seed and a question about the controlled process
for each class 4 seed. Every such question is keyed by its seed and names its
seed first among its subjects, so the runner can group the questions by seed. A
question about one element of the path names the element in its scope, before
the case it asks about.
"""

from collections.abc import Iterable
from typing import Annotated, Literal, NamedTuple, Self

from pydantic import AfterValidator, Field, model_validator

from asago_stpa.delta import CandidateDelta, NewRecord
from asago_stpa.ids import next_ids, prefix_of
from asago_stpa.logic.candidates import (
    CANDIDATE_TABLES,
    controller_of,
    controller_of_action,
    rival_actions,
    shared_candidates,
)
from asago_stpa.logic.checks import check_scenario_grounding
from asago_stpa.logic.current import (
    current_control_flows,
    current_factors,
    current_seeds,
    current_ucas,
)
from asago_stpa.logic.render import Names, render_context
from asago_stpa.logic.seeds import seed_scenarios
from asago_stpa.method.common import (
    RUN_REF,
    added,
    also_reading,
    cited_by_run,
    collection,
    deps,
    evidence,
    merged,
    not_made_by_action,
    provenance,
    read_ref,
    require_once,
    template_path,
)
from asago_stpa.method.define_purpose import SOURCE, THESIS
from asago_stpa.method.identify_ucas import STEP as UCA_STEP
from asago_stpa.method.identify_ucas import render_subjects
from asago_stpa.method.replies import AnswerSchema
from asago_stpa.method.spec import ActionSpec, Citation, Subject, sha256_json
from asago_stpa.method.structure_sources import STEP as STRUCTURE_STEP
from asago_stpa.method.structure_sources import (
    Text,
    belief_subjects,
    profile_subjects,
)
from asago_stpa.model.base import (
    ActorId,
    CAId,
    Cube,
    ElementRef,
    EntityId,
    FactorId,
    Frozen,
    InfoFlowId,
    Placeholder,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SeedId,
    SpanId,
    VulnId,
    deps_digest,
)
from asago_stpa.model.claims import AccessValue, Claim, ClaimScope
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import Answer, DeterministicRun
from asago_stpa.model.scenarios import (
    AccessGrant,
    Actor,
    AdversaryAssumption,
    CausalFactor,
    LossScenario,
    ScenarioSeed,
    Verb,
)
from asago_stpa.model.snapshot import Snapshot, all_records, find, get
from asago_stpa.model.structure import (
    Belief,
    BeliefUpdate,
    ControlAction,
    ControlFlow,
    Entity,
    Responsibility,
    Variable,
)
from asago_stpa.model.ucas import UCA, UcaType

STEP = "identify_loss_scenarios"
SLIDES = "Thomas scenario slides"
CONTROLLER_FAMILY = "explain_controller_causes"
INFORMATION_FAMILY = "explain_information_causes"
SEED_ACTION = "seed_scenarios"
DECISION_ACTION = "explain_controller_decision"
BELIEF_UPDATE_ACTION = "explain_belief_update"
ALGORITHM_ACTION = "consider_attacked_algorithm"
MISLEADING_ACTION = "explain_misleading_information"
INFORMATION_ACTION = "check_information_causes"
ATTACKED_INFORMATION_ACTION = "consider_attacked_information"
RENDER_ACTION = "render_ucas_and_constraints"
PATH_FAMILY = "explain_path_and_process_causes"
ASSEMBLY_FAMILY = "assemble_scenarios"
PATH_ACTION = "explain_control_path"
PROCESS_ACTION = "explain_process_behaviour"
OTHER_CAUSES_ACTION = "identify_other_causes"
ASSEMBLE_ACTION = "assemble_scenarios"
GROUNDING_ACTION = "check_scenario_grounding"
HAND_OFF_ACTION = "hand_off_new_elements"

# Joins the ids of one question; no id holds it.
KEY_JOINER = "+"
# The components of the controller's decision: the responsibility, the control
# algorithm, the process model, the update of a belief, the mode or state, and
# the other inputs.
COMPONENTS = ("A", "B", "C", "D", "E", "F")
# The components that put a belief of the process model in question.
BELIEF_COMPONENTS = ("C", "D")
# The ways the update of a belief goes wrong.
UPDATE_FAULTS = (
    "not_updated",
    "updated_incorrectly",
    "too_early_or_late",
    "stops_too_soon_or_continues_too_long",
)
# The causes of information that fails the controller.
INFORMATION_FAULTS = (
    "missing_from_the_design",
    "not_provided",
    "conflicting",
    "incorrect",
    "too_early_or_too_late",
    "unusable_form",
    "overloaded",
)
# The cases of a flawed control path, in the order of the Handbook: the controller
# sends the action and the actuator does not receive it; the actuator receives it
# and does not respond; the actuator responds and the action is not applied to
# the controlled process or not received by it; the actuator receives it
# improperly; it receives it correctly and responds inadequately; it responds
# adequately and the action is applied to the process improperly; the controller
# sends no action and the actuator or another element responds as if it had.
CONTROL_PATH_CASES = (
    "sent_not_received",
    "received_no_response",
    "responded_not_applied",
    "received_improperly",
    "responded_inadequately",
    "applied_improperly",
    "executed_without_command",
)
# The cases of a flawed controlled process, in the order of the Handbook: the
# process has the control action applied or received and does not respond; it has
# it applied or received and responds improperly; it has no action applied or
# received and responds as if it had.
PROCESS_CASES = (
    "does_not_respond",
    "responds_improperly",
    "responds_without_the_action",
)
CASE = "case="
SECURITY_CASE = f"{CASE}security"
# A question about one element of the path names it in its scope before the
# case: `element=E-3:case=<slug>`.
ELEMENT = "element="
# The key of the one question that checks every factor.
GROUNDING_KEY = "loss_scenarios"
# The tables of the structure whose elements an answer may add.
STRUCTURE_TABLES = (
    "entities",
    "responsibilities",
    "allocations",
    "responsibility_constraints",
    "control_actions",
    "control_flows",
    "variables",
    "beliefs",
    "information_items",
    "information_flows",
    "belief_updates",
)
FLOW_NONE = "none"
SCHEDULED = "scheduled="
# The longest chain from a locus to the entity it belongs to: a belief update,
# its belief, the responsibility that holds it, the entity that holds that.
CHAIN = 4

Origin = Literal["agent_flaw", "human_flaw", "environment"]
Component = Literal["A", "B", "C", "D", "E", "F"]
ActorRole = Literal[
    "user",
    "counterparty",
    "operator",
    "tool_publisher",
    "peer_agent",
    "content_author",
    "other",
]


# Answers.


def _has_rationale(rationale: str | None) -> bool:
    """Whether `rationale` holds any word."""
    return bool((rationale or "").strip())


def _grounded(spans: tuple[str, ...], hypothetical: bool, rationale: str | None):
    """Raise unless the capability rests on sentences of the sources, or is marked
    hypothetical with a rationale and cites no sentence."""
    if hypothetical and spans:
        raise ValueError("a hypothetical capability cites no sentence")
    if not hypothetical and not spans:
        raise ValueError("a capability with no sentence is marked hypothetical")
    if hypothetical and not _has_rationale(rationale):
        raise ValueError("a hypothetical capability needs a rationale")


def _capability(
    verbs: tuple[str, ...],
    spans: tuple[str, ...],
    hypothetical: bool,
    rationale: str | None,
) -> None:
    require_once(verbs, "the answer names a verb")
    require_once(spans, "the answer cites a sentence")
    _grounded(spans, hypothetical, rationale)


def _context_is_usable(context: Cube) -> Cube:
    """Raise when the context names a variable twice or a variable with no value.
    An empty context stands for every context."""
    require_once((entry.var for entry in context), "the context names a variable")
    for entry in context:
        if not entry.values:
            raise ValueError(f"the context names no value of {entry.var}")
    return context


class ComponentCause(Frozen):
    """One cause in one component of the decision, at one locus."""

    component: Component
    locus: ElementRef
    explanation: Text
    failure: bool


class ExplainControllerDecisionAnswer(Frozen):
    """The causes of one component of the decision, or none."""

    kind: Literal["answer"]
    components: tuple[ComponentCause, ...]


class OtherUca(Frozen):
    """An unsafe control action of another controller that a belief update
    implicates: the controller, its action and the context."""

    controller: EntityId
    action: CAId
    type: UcaType
    context: Annotated[Cube, AfterValidator(_context_is_usable)]


class ExplainBeliefUpdateAnswer(Frozen):
    """How one belief is updated wrongly in the way asked.

    `locus` is the belief or one of its updates. `implicated_input` names the
    flow that feeds the belief and carries the fault, if one does.
    """

    kind: Literal["answer"]
    locus: ElementRef
    explanation: Text
    failure: bool
    implicated_input: InfoFlowId | None
    other_uca: OtherUca | None


class AttackerKind(Frozen):
    """Who attacks: a role, and the entity behind it when the sources name one."""

    role: ActorRole
    entity: EntityId | None


class ConsiderAttackedAlgorithmAnswer(Frozen):
    """Whether an adversary can introduce the flaw in the control algorithm.

    A finding of no attack names nothing else. An attack names the actor, the
    verbs, the locus and the explanation, and grounds the capability in
    sentences of the sources or marks it hypothetical with a rationale.
    """

    kind: Literal["answer"]
    attacked: bool
    actor: AttackerKind | None
    verbs: tuple[Verb, ...]
    locus: ElementRef | None
    spans: tuple[SpanId, ...]
    hypothetical: bool
    rationale: str | None
    explanation: Text | None

    @model_validator(mode="after")
    def _is_coherent(self) -> Self:
        if not self.attacked:
            held = ("actor", "verbs", "locus", "spans", "hypothetical", "rationale")
            if any(getattr(self, f) for f in (*held, "explanation")):
                raise ValueError("an answer that finds no attack names nothing else")
            return self
        needs = (
            ("actor", "an actor"),
            ("locus", "a locus"),
            ("explanation", "an explanation"),
            ("verbs", "a verb"),
        )
        missing = next((what for f, what in needs if not getattr(self, f)), None)
        if missing is not None:
            raise ValueError(f"an answer that finds an attack needs {missing}")
        _capability(self.verbs, self.spans, self.hypothetical, self.rationale)
        return self


class InformationCause(Frozen):
    """One cause that makes information fail the controller. An adversary is the
    business of the attack questions, so the origin names none."""

    locus: ElementRef
    explanation: Text
    origin: Origin
    failure: bool


class Conjunct(Frozen):
    """One condition of the information failing, and the causes behind it."""

    statement: Text
    causes: tuple[InformationCause, ...] = Field(min_length=1)


class ExplainMisleadingInformationAnswer(Frozen):
    kind: Literal["answer"]
    conjuncts: tuple[Conjunct, ...] = Field(min_length=1)


class CheckInformationCausesAnswer(Frozen):
    kind: Literal["answer"]
    locus: ElementRef
    explanation: Text
    origin: Origin
    failure: bool


class AttackAssumption(Frozen):
    """One thing an adversary does to the information: the actor, the verbs, the
    locus, and the sentences that ground the capability or its hypothesis."""

    actor: ActorId
    verbs: tuple[Verb, ...] = Field(min_length=1)
    locus: ElementRef
    spans: tuple[SpanId, ...]
    hypothetical: bool
    rationale: str | None
    explanation: Text

    @model_validator(mode="after")
    def _capability_is_grounded(self) -> Self:
        _capability(self.verbs, self.spans, self.hypothetical, self.rationale)
        return self


class ConsiderAttackedInformationAnswer(Frozen):
    kind: Literal["answer"]
    assumptions: tuple[AttackAssumption, ...]


class PathAttack(Frozen):
    """How an adversary brings about a cause: the actor, the verbs, and the
    sentences that ground the capability or its hypothesis. The locus and the
    explanation are those of the answer."""

    actor: AttackerKind
    verbs: tuple[Verb, ...] = Field(min_length=1)
    spans: tuple[SpanId, ...]
    hypothetical: bool
    rationale: str | None

    @model_validator(mode="after")
    def _capability_is_grounded(self) -> Self:
        _capability(self.verbs, self.spans, self.hypothetical, self.rationale)
        return self


class CauseWithAttack(Frozen):
    """One cause at one locus. Only an adversarial cause names its attack, and an
    attack is a failure."""

    kind: Literal["answer"]
    locus: ElementRef
    explanation: Text
    origin: Literal["agent_flaw", "human_flaw", "environment", "adversarial"]
    failure: bool
    attack: PathAttack | None

    @model_validator(mode="after")
    def _attack_follows_origin(self) -> Self:
        if self.origin != "adversarial":
            if self.attack is not None:
                raise ValueError("a cause that is no attack names none")
            return self
        if self.attack is None:
            raise ValueError("an adversarial cause names its attack")
        if not self.failure:
            raise ValueError("an attack is a failure")
        return self


class ExplainControlPathAnswer(CauseWithAttack):
    """One cause in the control path, or the attack the security question asks
    for."""


class ExplainProcessBehaviourAnswer(CauseWithAttack):
    """One cause in the controlled process, or the attack the security question
    asks for."""


class OtherCause(InformationCause):
    """One cause that no other question of the seed asked for."""


class IdentifyOtherCausesAnswer(Frozen):
    kind: Literal["answer"]
    causes: tuple[OtherCause, ...]


class ScenarioItem(Frozen):
    """One loss scenario: the seeds it belongs to, the factors that must all hold,
    the groups of factors of which one suffices, and the vulnerabilities it
    shows."""

    seeds: tuple[SeedId, ...] = Field(min_length=1)
    requires: tuple[FactorId, ...]
    alternatives: tuple[tuple[FactorId, ...], ...]
    vulnerabilities: tuple[VulnId, ...]
    mode: Literal["failure", "as_specified", "mixed"]
    assumptions: tuple[Text, ...]
    status: Literal["open", "refined", "not_applicable"]
    reason: Text | None


NO_SCENARIO = (
    "scenarios is empty, but every unsafe control action has at least one loss "
    "scenario. Name at least one scenario that joins the factors. If the factors "
    "do not yet make a whole scenario, give one with status open and the reason; "
    "if none applies, give one with status not_applicable and the reason; if the "
    "view lacks what you need, reply with kind not_assessable and name in "
    "missing_input what is missing."
)


class AssembleScenariosAnswer(Frozen):
    kind: Literal["answer"]
    scenarios: tuple[ScenarioItem, ...]

    @model_validator(mode="after")
    def _names_one(self) -> Self:
        if not self.scenarios:
            raise ValueError(NO_SCENARIO)
        return self


# What the snapshot says of a locus.


def _known(snap: Snapshot, item_id: str) -> str:
    """The id, or an error when the analysis holds no such element."""
    if find(snap, item_id) is None:
        raise ValueError(f"{item_id} is not an element of the analysis")
    return item_id


def _holder(snap: Snapshot, responsibility: str | None) -> Entity | None:
    """The entity that holds the responsibility: the holder of its latest
    allocation."""
    holder = controller_of(snap, responsibility)
    entity = None if holder is None else find(snap, holder)
    return entity if isinstance(entity, Entity) else None


def _step(snap: Snapshot, record: Record) -> Record | None:
    """The record that holds `record`: a belief update belongs to its belief, a
    belief to its responsibility, a responsibility to an entity and a variable
    to its subject."""
    if isinstance(record, BeliefUpdate):
        return find(snap, record.belief)
    if isinstance(record, Belief):
        return find(snap, record.holder)
    if isinstance(record, Responsibility):
        return _holder(snap, record.id)
    if isinstance(record, Variable):
        return find(snap, record.subject)
    return None


def _entity_of(snap: Snapshot, locus: str) -> Entity | None:
    """The entity the locus is, or belongs to; None when it belongs to none."""
    record = find(snap, locus)
    for _ in range(CHAIN):
        if record is None or isinstance(record, Entity):
            break
        record = _step(snap, record)
    return record if isinstance(record, Entity) else None


def _origin_of(snap: Snapshot, locus: str) -> Literal["agent_flaw", "human_flaw"]:
    """A flaw of a human entity is a human flaw, any other a flaw of the agent."""
    entity = _entity_of(snap, locus)
    return (
        "human_flaw" if entity is not None and entity.kind == "human" else "agent_flaw"
    )


def _controller_of(snap: Snapshot, action: ControlAction) -> Entity | None:
    """The entity that holds the responsibilities issuing the action; they share
    one holder, so the first that has one decides."""
    held = (_holder(snap, issuer) for issuer in action.issuers)
    return next((h for h in held if h is not None), None)


def _uca_of(snap: Snapshot, seed: ScenarioSeed) -> UCA:
    return get(snap, seed.derived_from_uca)


# The words and reads of a seed.


def _labels(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    return tuple((v.id, v.name) for v in snap.variables)


def _words(label: str) -> str:
    return label.replace("_", " ")


def _event_name(snap: Snapshot, uca: UCA) -> str | None:
    """What a sentence calls the event the timing or duration refers to."""
    spec = uca.timing if uca.timing is not None else uca.duration
    record = (
        None
        if spec is None or spec.reference is None
        else find(snap, spec.reference.ref)
    )
    if isinstance(record, Variable):
        return record.name
    if isinstance(record, ControlAction):
        return _words(record.label)
    return None


def _names(snap: Snapshot, uca: UCA, action: ControlAction) -> Names:
    """The words the seeds are rendered with, as the unsafe control action is."""
    controller = _controller_of(snap, action)
    params = action.params
    return Names(
        controller=f"The {'controller' if controller is None else controller.name}",
        action=_words(action.label),
        context=render_context(uca.context, _labels(snap)),
        other_action=_event_name(snap, uca),
        param=_words(params[0].name) if len(params) == 1 else None,
    )


def _turned_on(snap: Snapshot, uca: UCA, action: ControlAction) -> tuple[Belief, ...]:
    """The beliefs of the issuers that the unsafe control action turns on. An
    action with one issuer has all of that issuer's beliefs. An action that
    several responsibilities issue has only those that represent a variable of
    the context, so a seed does not take in the flows of every issuer."""
    held = _beliefs_of(snap, action.issuers)
    if len(action.issuers) < 2:
        return held
    context = {entry.var for entry in uca.context}
    return tuple(b for b in held if context & set(b.represents))


def _flows_of(snap: Snapshot, uca: UCA, action: ControlAction) -> tuple[str, ...]:
    """The information flows that update a belief the unsafe control action turns
    on, in the order of the updates and each once."""
    held = {b.id for b in _turned_on(snap, uca, action)}
    return merged(u.flow for u in snap.belief_updates if u.belief in held)


def _hops(snap: Snapshot, via: Iterable[str], recipient: str) -> tuple[str, ...]:
    """The entities on the way: the hops, then the recipient when it is one."""
    end = find(snap, recipient)
    return (*via, *((end.id,) if isinstance(end, Entity) else ()))


def _carriers(snap: Snapshot, action: ControlAction) -> tuple[ControlFlow, ...]:
    """The control flows that carry the action."""
    return tuple(f for f in current_control_flows(snap) if f.action == action.id)


def _is_open(flow: ControlFlow) -> bool:
    """Whether a flow leaves its hops or its recipient open."""
    return isinstance(flow.via, Placeholder) or isinstance(flow.recipient, Placeholder)


def _path_of(snap: Snapshot, action: ControlAction) -> tuple[str, ...] | None:
    """The entities the action passes, flow by flow; None when no flow carries
    it or a flow leaves its hops or its recipient open."""
    flows = _carriers(snap, action)
    if not flows or any(_is_open(f) for f in flows):
        return None
    return merged(*(_hops(snap, f.via, f.recipient) for f in flows))


def _seeds_of(snap: Snapshot, uca_id: str) -> tuple[ScenarioSeed, ...]:
    return tuple(s for s in snap.seeds if s.derived_from_uca == uca_id)


def _widened(
    base: QuestionDeps,
    records: Iterable[Record] = (),
    collections: tuple[tuple[str, str], ...] = (),
) -> QuestionDeps:
    """`base` with more records and collections read."""
    return base.model_copy(
        update={
            "records": (*base.records, *((r.id, r.rev) for r in records)),
            "collections": (*base.collections, *collections),
        }
    )


def seed_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per unsafe control action. It reads what gives the sentences
    their words, the flows and updates that carry the information, the control
    flows that carry the action, and the seeds the action already has."""
    reads = (
        collection("control_flows", snap.control_flows),
        collection("belief_updates", snap.belief_updates),
        collection("beliefs", snap.beliefs),
    )
    return tuple(
        s.model_copy(update={"deps": _widened(s.deps, _seeds_of(snap, s.key), reads)})
        for s in render_subjects(snap)
    )


def _by_the_run(records: Iterable[Record]) -> tuple[NewRecord, ...]:
    """Each record under the id it holds, citing the run."""
    return added(r.model_copy(update={"derived_from": (RUN_REF,)}) for r in records)


def seed_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The four seeds of the unsafe control action, numbered after the seeds the
    snapshot holds. An action that has seeds gets no more."""
    uca = get(snap, subject.key)
    if _seeds_of(snap, uca.id):
        return CandidateDelta()
    action = get(snap, uca.action)
    (first,) = next_ids((s.id for s in snap.seeds), prefix_of("ScenarioSeed"), 1)
    seeds = seed_scenarios(
        uca,
        _names(snap, uca, action),
        _flows_of(snap, uca, action),
        _path_of(snap, action),
        int(first.rsplit("-", 1)[1]),
    )
    return CandidateDelta(new=_by_the_run(seeds))


# Subjects of the questions about the decision and the information.


def _class_of(snap: Snapshot, number: int) -> tuple[ScenarioSeed, ...]:
    """The seeds of the class that derive from an unsafe control action that
    stands."""
    return tuple(s for s in current_seeds(snap) if s.scenario_class == number)


def _responsibility_of(snap: Snapshot, issuers: tuple[str, ...]) -> tuple[Record, ...]:
    """The responsibilities that issue the action, with their constraints."""
    held = tuple(r for r in (find(snap, i) for i in issuers) if r is not None)
    constraints = tuple(
        c for c in snap.responsibility_constraints if c.responsibility in issuers
    )
    return (*held, *constraints)


def _beliefs_of(snap: Snapshot, issuers: tuple[str, ...]) -> tuple[Belief, ...]:
    """The beliefs the responsibilities hold."""
    return tuple(b for b in snap.beliefs if b.holder in issuers)


def _updates_of(snap: Snapshot, beliefs: Iterable[Belief]) -> tuple[BeliefUpdate, ...]:
    """The updates of the beliefs."""
    named = {b.id for b in beliefs}
    return tuple(u for u in snap.belief_updates if u.belief in named)


def _variables_of(snap: Snapshot, ids: Iterable[str]) -> tuple[Variable, ...]:
    """The variables among `ids`, in the order the snapshot holds them."""
    wanted = set(ids)
    return tuple(v for v in snap.variables if v.id in wanted)


def _represented(beliefs: Iterable[Belief]) -> frozenset[str]:
    """The variables the beliefs represent."""
    return frozenset(v for b in beliefs for v in b.represents)


def _controller_reads(
    snap: Snapshot, uca: UCA
) -> tuple[tuple[Record, ...], tuple[tuple[str, str], ...]]:
    """What the questions about the decision of the controller read besides the
    seed and the unsafe control action: the responsibility that issues the action
    with its constraints, the beliefs it holds with their updates, and the
    variables the beliefs represent."""
    issuers = get(snap, uca.action).issuers
    beliefs = _beliefs_of(snap, issuers)
    return (
        _responsibility_of(snap, issuers),
        (
            collection("beliefs", beliefs),
            collection("belief_updates", _updates_of(snap, beliefs)),
            collection("variables", _variables_of(snap, _represented(beliefs))),
        ),
    )


def decision_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per class 1 seed and component of the decision. It reads the
    seed, its unsafe control action and what the controller decides on."""
    subjects = []
    for seed in _class_of(snap, 1):
        uca = _uca_of(snap, seed)
        records, collections = _controller_reads(snap, uca)
        reads = deps(snap, (seed, uca, *records), collections)
        subjects.extend(
            Subject(
                key=seed.id,
                scope=f"component={letter}",
                subjects=(seed.id, uca.id),
                deps=reads,
            )
            for letter in COMPONENTS
        )
    return tuple(subjects)


def _belief_of(snap: Snapshot, locus: str) -> Belief | None:
    """The belief the locus is, or the belief a belief update at the locus feeds."""
    record = find(snap, locus)
    if isinstance(record, BeliefUpdate):
        record = find(snap, record.belief)
    return record if isinstance(record, Belief) else None


def _puts_in_question(
    snap: Snapshot, seed: ScenarioSeed, factor: CausalFactor
) -> tuple[Belief, CausalFactor] | None:
    """The belief the factor puts in question, with the factor; None when the
    factor belongs to another seed, names a component that asks no question,
    holds no belief at its locus or already read the belief."""
    belief = _belief_of(snap, factor.locus)
    if factor.seed != seed.id or factor.component not in BELIEF_COMPONENTS:
        return None
    if belief is None or any(p.ref == belief.id for p in factor.derived_from):
        return None
    return (belief, factor)


def _implicated(
    snap: Snapshot, seed: ScenarioSeed
) -> tuple[tuple[Belief, tuple[CausalFactor, ...]], ...]:
    """The beliefs a factor of the seed puts in question, each with those
    factors, in the order of the factors. A factor puts a belief in question when
    its component is C or D and its locus is the belief or one of its updates. A
    factor that already read the belief is the answer to such a question, so it
    puts nothing in question again."""
    held: dict[str, tuple[Belief, list[CausalFactor]]] = {}
    for factor in snap.causal_factors:
        pair = _puts_in_question(snap, seed, factor)
        if pair is not None:
            belief, implicated = pair
            held.setdefault(belief.id, (belief, []))[1].append(implicated)
    return tuple((belief, tuple(factors)) for belief, factors in held.values())


# The tables that decide which actions of other controllers share a candidate
# variable with an action: the tables the candidates come from, the allocations
# that name the controllers and the actions themselves.
SHARING_TABLES = frozenset({*CANDIDATE_TABLES, "allocations", "control_actions"})


class _Sharing(Frozen):
    """The actions of other controllers that share a candidate variable with an
    action, each with its controller, and the variables they share."""

    controllers: tuple[tuple[str, str | None], ...]
    shared: tuple[str, ...]


class _Reads(NamedTuple):
    """What a question reads: records, collections and claim pairs."""

    records: tuple[Record, ...]
    collections: tuple[tuple[str, str], ...]
    claims: frozenset[str]


def _sharing_of(
    snap: Snapshot, action: ControlAction, rivals: tuple[ControlAction, ...]
) -> _Sharing:
    return _Sharing(
        controllers=tuple((a.id, controller_of_action(snap, a)) for a in rivals),
        shared=shared_candidates(snap, action, rivals),
    )


def _table_read(
    name: str, items: Iterable[Record], sharing: _Sharing
) -> tuple[str, str]:
    """The table `name` as read: its `items`, and for a table the candidates come
    from, who shares what. A change to such a table leaves the question as it is
    unless it moves the actions or the variables the view shows."""
    held = (*items, *((sharing,) if name in SHARING_TABLES else ()))
    return collection(name, held)


def _update_reads(snap: Snapshot, uca: UCA) -> _Reads:
    """What the view of a fault of an update shows besides the seed and the
    belief: the unsafe control action and its action, the beliefs of the issuer
    with their updates, the variables they represent and those the action shares
    with the actions of other controllers, and those actions. The sharing is the
    one the view derives, so the two cannot differ."""
    action = get(snap, uca.action)
    beliefs = _beliefs_of(snap, action.issuers)
    rivals = rival_actions(snap, action)
    sharing = _sharing_of(snap, action, rivals)
    variables = _variables_of(snap, (*_represented(beliefs), *sharing.shared))
    shown = {
        "beliefs": beliefs,
        "belief_updates": _updates_of(snap, beliefs),
        "control_actions": rivals,
        "variables": variables,
    }
    return _Reads(
        records=(uca, action),
        collections=tuple(
            _table_read(name, shown.get(name, ()), sharing)
            for name in sorted({*shown, *SHARING_TABLES})
        ),
        claims=frozenset(
            (
                *(f"{v.id}|domain" for v in variables),
                *(f"{a.id}|binding" for a in rivals),
            )
        ),
    )


def belief_update_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per class 1 seed, belief that a factor of it puts in question
    and fault of the update. It reads the seed, the belief and those factors, the
    unsafe control action with the beliefs of its controller and what the view
    shows of the controllers that share a variable with it."""
    subjects = []
    for seed in _class_of(snap, 1):
        shown = _update_reads(snap, _uca_of(snap, seed))
        for belief, factors in _implicated(snap, seed):
            reads = deps(
                snap,
                (seed, belief, *factors, *shown.records),
                shown.collections,
                shown.claims,
            )
            subjects.extend(
                Subject(
                    key=f"{seed.id}{KEY_JOINER}{belief.id}",
                    scope=f"update={fault}",
                    subjects=(seed.id, belief.id),
                    deps=reads,
                )
                for fault in UPDATE_FAULTS
            )
    return tuple(subjects)


def algorithm_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per class 1 seed. It reads the seed and its unsafe control
    action."""
    return tuple(
        Subject(
            key=seed.id,
            subjects=(seed.id, seed.derived_from_uca),
            deps=deps(snap, (seed, _uca_of(snap, seed))),
        )
        for seed in _class_of(snap, 1)
    )


def _flow_ids(seed: ScenarioSeed) -> tuple[str, ...]:
    """The flows a class 2 seed names; none when it holds a placeholder."""
    return () if isinstance(seed.flows, Placeholder) else seed.flows


def _ends_of(snap: Snapshot, flow: Record) -> tuple[Record, ...]:
    """The entities at the ends of the flow, which the view names."""
    ends = (find(snap, e) for e in (flow.source, flow.sink) if isinstance(e, str))
    return tuple(e for e in ends if isinstance(e, Entity))


def _flow_questions(snap: Snapshot, seed: ScenarioSeed) -> tuple[Subject, ...]:
    """One subject per flow of the seed, or one for the open placeholder. It
    reads the flow and the entities at its ends."""
    flows = _flow_ids(seed)
    if not flows:
        return (
            Subject(
                key=seed.id,
                scope=f"flow={FLOW_NONE}",
                subjects=(seed.id,),
                deps=deps(snap, (seed,)),
            ),
        )
    return tuple(
        Subject(
            key=seed.id,
            scope=f"flow={flow}",
            subjects=(seed.id, flow),
            deps=deps(snap, (seed, held := get(snap, flow), *_ends_of(snap, held))),
        )
        for flow in flows
    )


def flow_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """The questions about each flow of each class 2 seed."""
    return tuple(
        question
        for seed in _class_of(snap, 2)
        for question in _flow_questions(snap, seed)
    )


def _others_access(snap: Snapshot, flows: Iterable[str]) -> tuple[Claim, ...]:
    """The claims on who can reach the flows that no answer to a question about
    an attack on the information made. The question writes the claims of its own
    answers, so a sibling that names the same flow reads them as no change."""
    named = set(flows)
    claims = (c for c in snap.claims if c.subject in named and c.attribute == "access")
    return not_made_by_action(snap, ATTACKED_INFORMATION_ACTION, claims)


def _with_access(snap: Snapshot, subject: Subject) -> Subject:
    """The subject, reading also the actors and the claims about who can reach
    the flow it names. It reads each by its revision, so that an actor or a claim
    made later moves nothing: the questions about a control path and about the
    behaviour of a process make actors and access claims too, and a question that
    read the whole table would reopen on their answers and so close a loop with
    them. A claim of the question itself is left out, so that a sibling that names
    the same flow reads no change."""
    base = subject.deps
    access = _others_access(snap, subject.subjects[1:])
    reads = base.model_copy(
        update={
            "records": (
                *base.records,
                *((r.id, r.rev) for r in (*snap.actors, *access)),
            )
        }
    )
    return subject.model_copy(update={"deps": reads})


def attack_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """The questions about each flow of each class 2 seed, as the questions about
    the causes of its information, that also read the actors and the claims on who
    can reach the flow."""
    return tuple(_with_access(snap, s) for s in flow_subjects(snap))


def _scheduled(snap: Snapshot, destination: str) -> tuple[Subject, ...]:
    """The questions of the structure steps that mark an element for the action
    `destination`: the sensors or the actuators of a responsibility and the
    sensor or actuator row of a controller."""
    marked = (*belief_subjects(snap), *profile_subjects(snap))
    return tuple(s for s in marked if s.scheduled_into == destination)


def _marked_questions(
    snap: Snapshot,
    seed: ScenarioSeed,
    scheduled: tuple[Subject, ...],
    nearby: Iterable[str] = (),
) -> tuple[Subject, ...]:
    """The marked questions about the controller of the seed, and about the
    elements of `nearby`, asked for the seed. Each names the elements of the
    marked question after the seed, so the ledger ties it to the question it
    discharges."""
    uca = _uca_of(snap, seed)
    action = get(snap, uca.action)
    controller = _controller_of(snap, action)
    # Of several issuers the first the context turns on stands for them, so a
    # seed asks for one responsibility's marked questions as it did before the
    # actions merged; the other seeds of the action reach the rest.
    issuers = (
        action.issuers
        if len(action.issuers) < 2
        else {h.holder for h in _turned_on(snap, uca, action)[:1]}
    )
    related = {*issuers, None if controller is None else controller.id, *nearby}
    return tuple(
        Subject(
            key=seed.id,
            scope=f"{SCHEDULED}{s.key}:{s.scope}",
            subjects=(seed.id, *s.subjects),
            deps=_widened(s.deps, (seed,)),
        )
        for s in scheduled
        if related & set(s.subjects)
    )


def information_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """For each class 2 seed one subject per cause of faulty information, then
    the marked sensor questions of its controller. It reads the seed, its flows and
    the entities at their ends."""
    scheduled = _scheduled(snap, INFORMATION_ACTION)
    subjects = []
    for seed in _class_of(snap, 2):
        flows = tuple(get(snap, f) for f in _flow_ids(seed))
        ends = tuple(e for f in flows for e in _ends_of(snap, f))
        reads = deps(snap, (seed, *flows, *ends))
        subjects.extend(
            Subject(
                key=seed.id,
                scope=f"cause={fault}",
                subjects=(seed.id,),
                deps=reads,
            )
            for fault in INFORMATION_FAULTS
        )
        subjects.extend(_marked_questions(snap, seed, scheduled))
    return tuple(subjects)


def _path_elements(seed: ScenarioSeed) -> tuple[str, ...]:
    """The entities a class 3 seed names; none when it holds a placeholder."""
    return () if isinstance(seed.path, Placeholder) else seed.path


def _process_reads(
    snap: Snapshot, seed: ScenarioSeed
) -> tuple[tuple[Record, ...], tuple[tuple[str, str], ...]]:
    """What the view of the path and the process shows of the controlled process
    besides the seed: the entities the control flows of the action end in, and
    the flows themselves."""
    action = _uca_of(snap, seed).action
    flows = tuple(f for f in current_control_flows(snap) if f.action == action)
    named = (find(snap, f.recipient) for f in flows if isinstance(f.recipient, str))
    return (
        tuple(e for e in named if e is not None),
        (collection("control_flows", flows),),
    )


def _path_question(
    snap: Snapshot, seed: ScenarioSeed, element: str | None, scope: str
) -> Subject:
    """One question of the seed about the element, or about the open place when
    the path names none. The question is keyed by the seed alone; one about an
    element names it in its scope. It reads the seed and the element."""
    read = (seed,) if element is None else (seed, get(snap, element))
    held = scope if element is None else f"{ELEMENT}{element}:{scope}"
    return Subject(
        key=seed.id,
        scope=held,
        subjects=tuple(r.id for r in read),
        deps=_widened(deps(snap, read), *_process_reads(snap, seed)),
    )


def _path_questions(snap: Snapshot, seed: ScenarioSeed) -> tuple[Subject, ...]:
    """Each case of a flawed control path and the security question, for each
    element of the path, or once for the open place. Every question is keyed by
    the seed alone."""
    scopes = (*(f"{CASE}{slug}" for slug in CONTROL_PATH_CASES), SECURITY_CASE)
    return tuple(
        _path_question(snap, seed, element, scope)
        for element in _path_elements(seed) or (None,)
        for scope in scopes
    )


def path_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """For each class 3 seed the questions about each element of its path, then
    the marked actuator questions of its controller and of the entities on the
    path."""
    scheduled = _scheduled(snap, PATH_ACTION)
    subjects = []
    for seed in _class_of(snap, 3):
        subjects.extend(_path_questions(snap, seed))
        marked = _marked_questions(snap, seed, scheduled, _path_elements(seed))
        subjects.extend(_with_process(snap, seed, s) for s in marked)
    return tuple(subjects)


def _with_process(snap: Snapshot, seed: ScenarioSeed, subject: Subject) -> Subject:
    """`subject` that also reads the controlled process its view shows."""
    return subject.model_copy(
        update={"deps": _widened(subject.deps, *_process_reads(snap, seed))}
    )


def process_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """For each class 4 seed one subject per case of a flawed controlled process,
    then the security question. It reads the seed."""
    scopes = (*(f"{CASE}{slug}" for slug in PROCESS_CASES), SECURITY_CASE)
    return tuple(
        Subject(
            key=seed.id,
            scope=scope,
            subjects=(seed.id,),
            deps=_widened(deps(snap, (seed,)), *_process_reads(snap, seed)),
        )
        for seed in _class_of(snap, 4)
        for scope in scopes
    )


def _vulnerabilities_of(snap: Snapshot, uca: UCA) -> tuple[Record, ...]:
    """The vulnerabilities the unsafe control action cites."""
    return tuple(v for v in snap.vulnerabilities if v.id in uca.vulnerabilities)


def other_cause_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per seed that stands, whatever its class. It reads the seed,
    its unsafe control action and the vulnerabilities that action cites."""
    return tuple(
        Subject(
            key=seed.id,
            subjects=(seed.id,),
            deps=deps(
                snap,
                (seed, uca := _uca_of(snap, seed), *_vulnerabilities_of(snap, uca)),
            ),
        )
        for seed in current_seeds(snap)
    )


def _assembly_question(
    snap: Snapshot, uca: UCA, seeds: tuple[ScenarioSeed, ...]
) -> Subject:
    """The unsafe control action, its vulnerabilities, its seeds and their
    factors."""
    named = {seed.id for seed in seeds}
    factors = tuple(f for f in snap.causal_factors if f.seed in named)
    return Subject(
        key=uca.id,
        subjects=(uca.id, *(seed.id for seed in seeds)),
        deps=deps(snap, (uca, *_vulnerabilities_of(snap, uca), *seeds, *factors)),
    )


def assembly_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per unsafe control action that has seeds. It reads the action,
    its seeds and the factors of those seeds, so a new factor asks it again and a
    scenario does not."""
    return tuple(
        _assembly_question(snap, uca, seeds)
        for uca in current_ucas(snap)
        if (seeds := _seeds_of(snap, uca.id))
    )


def _loci(snap: Snapshot) -> tuple[str, ...]:
    """The ids of the records a locus may name: every record but the findings, the
    answers and the runs, which the grounding check and the ledger add."""
    outputs = (Finding, Answer, DeterministicRun)
    return tuple(sorted(r.id for r in all_records(snap) if not isinstance(r, outputs)))


def grounding_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject that reads every factor that stands and every assumption at its
    revision, the claims and the resolutions that settle which stand, which ids a
    locus may name, and what each finding of the check reads. A factor of a seed in
    history is not read: the check ignores it. A locus that no record holds reads
    the table that would hold it, which an edit of another record of the table
    changes while the ids stay."""
    reads = (
        collection("claims", snap.claims),
        collection("claim_resolutions", snap.claim_resolutions),
        ("locus_ids", sha256_json(_loci(snap))),
    )
    held = deps(snap, (*current_factors(snap), *snap.adversary_assumptions), reads)
    found = (finding.dependencies for finding in check_scenario_grounding(snap))
    return (Subject(key=GROUNDING_KEY, subjects=(), deps=also_reading(held, *found)),)


def _handed_to(record: Record) -> str | None:
    """The step an element of the structure or an unsafe control action goes
    to."""
    if isinstance(record, UCA):
        return UCA_STEP
    return STRUCTURE_STEP


def _step_outputs(snap: Snapshot) -> dict[str, frozenset[str]]:
    """The ids of the answers and of the runs of the actions of this step, under
    the kind of reference that cites them."""
    actions = {spec.name for spec in LOSS_SCENARIO_SPECS}
    return {
        "answer": frozenset(a.id for a in snap.answers if a.question.action in actions),
        "deterministic": frozenset(
            r.id for r in snap.deterministic_runs if r.action in actions
        ),
    }


def _made_by(outputs: dict[str, frozenset[str]], record: Record) -> bool:
    """Whether the record cites an answer or a run among `outputs`."""
    return any(p.ref in outputs.get(p.kind, ()) for p in record.derived_from)


def hand_off_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per element of the structure and per unsafe control action
    that stands and that an answer or a run of this step made, the elements first.
    It reads the element."""
    outputs = _step_outputs(snap)
    elements = (r for table in STRUCTURE_TABLES for r in getattr(snap, table))
    handed = tuple(r for r in (*elements, *current_ucas(snap)) if _made_by(outputs, r))
    return tuple(
        Subject(
            key=record.id,
            scope=f"destination={_handed_to(record)}",
            subjects=(record.id,),
            deps=deps(snap, (record,)),
        )
        for record in handed
    )


# Consequences.


def _cause(
    seed: ScenarioSeed,
    handle: str,
    cited: tuple[ProvenanceRef, ...],
    **fields,
) -> CausalFactor:
    """A factor of the seed, citing what the answer read. `fields` hold the locus,
    the component, the origin, the adversary, the explanation and the failure."""
    return CausalFactor(
        id=handle,
        seed=seed.id,
        scenario_class=seed.scenario_class,
        derived_from=cited,
        **fields,
    )


def _decided(
    snap: Snapshot,
    seed: ScenarioSeed,
    handle: str,
    item: ComponentCause,
    asked: str,
    cited: tuple[ProvenanceRef, ...],
) -> CausalFactor:
    if item.component != asked:
        raise ValueError(f"{item.component} is not the component asked ({asked})")
    return _cause(
        seed,
        handle,
        cited,
        locus=_known(snap, item.locus),
        component=item.component,
        origin=_origin_of(snap, item.locus),
        adversary=None,
        explanation=item.explanation,
        failure=item.failure,
    )


def decision_consequence(
    snap: Snapshot, subject: Subject, answer: ExplainControllerDecisionAnswer
) -> CandidateDelta:
    """One factor of the seed for each cause the answer names, in the component
    asked."""
    seed = get(snap, subject.key)
    asked = subject.scope.removeprefix("component=")
    cited = provenance(snap, subject)
    causes = tuple(
        _decided(snap, seed, f"n{number}", item, asked, cited)
        for number, item in enumerate(answer.components, 1)
    )
    return CandidateDelta(new=added(causes))


def _check_update_locus(snap: Snapshot, belief: Belief, locus: str) -> None:
    """Raise unless the locus is the belief or one of its updates."""
    _known(snap, locus)
    record = find(snap, locus)
    is_update = isinstance(record, BeliefUpdate) and record.belief == belief.id
    if locus != belief.id and not is_update:
        raise ValueError(f"{locus} is neither {belief.id} nor one of its updates")


def _check_input(snap: Snapshot, belief: Belief, flow: str | None) -> None:
    """Raise when the flow named as the input of the fault does not feed the belief."""
    fed = {u.flow for u in snap.belief_updates if u.belief == belief.id}
    if flow is not None and flow not in fed:
        raise ValueError(f"{flow} does not feed {belief.id}")


def _check_action(snap: Snapshot, other: OtherUca) -> None:
    """Raise unless the action the answer names is a control action of the
    controller it names."""
    action = find(snap, other.action)
    if not isinstance(action, ControlAction):
        raise ValueError(f"{other.action} is not a control action")
    holder = _controller_of(snap, action)
    if holder is None or holder.id != other.controller:
        raise ValueError(
            f"{other.controller} does not hold the responsibility that issues "
            f"{other.action}"
        )


def _check_controller(snap: Snapshot, seed: ScenarioSeed, other: OtherUca) -> None:
    """Raise when the controller the answer names is the controller of the seed,
    because such a question asks for the unsafe control action of another one."""
    seeded = _controller_of(snap, get(snap, _uca_of(snap, seed).action))
    if seeded is not None and seeded.id == other.controller:
        raise ValueError(
            f"{other.controller} is the controller of {seed.id}; name another"
        )


def _check_context(snap: Snapshot, other: OtherUca) -> None:
    """Raise unless every variable the answer names is a variable of the
    analysis."""
    for entry in other.context:
        if not isinstance(find(snap, entry.var), Variable):
            raise ValueError(f"{entry.var} is not a variable of the analysis")


def _other_uca(
    snap: Snapshot,
    seed: ScenarioSeed,
    other: OtherUca,
    handle: str,
    cited: tuple[ProvenanceRef, ...],
) -> UCA:
    """The unsafe control action of another controller. Its vulnerabilities are
    those of the seed's, and its statement waits for the rendering."""
    _check_action(snap, other)
    _check_controller(snap, seed, other)
    _check_context(snap, other)
    return UCA(
        id=handle,
        action=other.action,
        type=other.type,
        context=other.context,
        parameter=None,
        timing=None,
        duration=None,
        vulnerabilities=_uca_of(snap, seed).vulnerabilities,
        from_judgements=(),
        derived_from=cited,
    )


def belief_update_consequence(
    snap: Snapshot, subject: Subject, answer: ExplainBeliefUpdateAnswer
) -> CandidateDelta:
    """A component D factor of the seed, and the unsafe control action of another
    controller when the answer names one. Both cite the answer, the seed, the
    belief and the flow named as the input."""
    seed, belief = (get(snap, item) for item in subject.subjects)
    _check_update_locus(snap, belief, answer.locus)
    _check_input(snap, belief, answer.implicated_input)
    named = () if answer.implicated_input is None else (answer.implicated_input,)
    cited = (*provenance(snap, subject), *(read_ref(snap, i) for i in named))
    cause = _cause(
        seed,
        "n1",
        cited,
        locus=answer.locus,
        component="D",
        origin=_origin_of(snap, answer.locus),
        adversary=None,
        explanation=answer.explanation,
        failure=answer.failure,
    )
    other = (
        ()
        if answer.other_uca is None
        else (_other_uca(snap, seed, answer.other_uca, "n2", cited),)
    )
    return CandidateDelta(new=added((cause, *other)))


def _attacker(
    snap: Snapshot, kind: AttackerKind, cited: tuple[ProvenanceRef, ...]
) -> tuple[str, tuple[NewRecord, ...]]:
    """The id of the actor of this role and entity, with a new actor record when
    the analysis holds none. A new actor takes its canonical id at once, because
    the claims name it."""
    if kind.entity is not None and not isinstance(find(snap, kind.entity), Entity):
        raise ValueError(f"{kind.entity} is not an entity of the analysis")
    held = next(
        (a for a in snap.actors if (a.role, a.entity) == (kind.role, kind.entity)), None
    )
    if held is not None:
        return held.id, ()
    (new_id,) = next_ids((a.id for a in snap.actors), prefix_of("Actor"), 1)
    actor = Actor(id=new_id, role=kind.role, entity=kind.entity, derived_from=cited)
    return new_id, added((actor,))


def _access_claim(
    handle: str, attack: AttackAssumption, cited: tuple[ProvenanceRef, ...]
) -> Claim:
    """The claim that the sentences give the actor each verb at the locus."""
    return Claim(
        id=handle,
        subject=attack.locus,
        attribute="access",
        scope=ClaimScope(items=frozenset(f"{attack.actor}:{v}" for v in attack.verbs)),
        polarity="asserts",
        value=AccessValue(kind="access", actor=attack.actor),
        basis="source",
        evidence=evidence(attack.spans),
        rationale=None,
        derived_from=cited,
    )


def _seed_of(snap: Snapshot, subject: Subject) -> ScenarioSeed:
    """The seed the question names first."""
    return get(snap, subject.subjects[0])


class _Attack(NamedTuple):
    new: tuple[NewRecord, ...]
    claims: tuple[Claim, ...]


def _attack_records(
    snap: Snapshot,
    subject: Subject,
    attack: AttackAssumption,
    component: Component | None,
    first: int,
) -> _Attack:
    """The assumption, the adversarial factor and, when sentences ground the
    capability, the access claim, under the handles from `first`. A capability
    with no sentence becomes the hypothetical grant of the assumption."""
    _known(snap, attack.locus)
    cited = provenance(snap, subject)
    assumption_id, cause_id, claim_id = (f"n{first + k}" for k in range(3))
    grant = AccessGrant(
        actor=attack.actor, locus=attack.locus, verbs=frozenset(attack.verbs)
    )
    grounded = bool(attack.spans)
    assumption = AdversaryAssumption(
        id=assumption_id,
        actor=attack.actor,
        uses=grant,
        supported_by=(claim_id,) if grounded else (),
        hypothetical=None if grounded else grant,
        prerequisites=(),
        rationale=None if grounded else attack.rationale,
        derived_from=cited,
    )
    cause = _cause(
        _seed_of(snap, subject),
        cause_id,
        cited,
        locus=attack.locus,
        component=component,
        origin="adversarial",
        adversary=assumption_id,
        explanation=attack.explanation,
        failure=True,
    )
    claims = (_access_claim(claim_id, attack, cited),) if grounded else ()
    return _Attack(added((assumption, cause)), claims)


def algorithm_consequence(
    snap: Snapshot, subject: Subject, answer: ConsiderAttackedAlgorithmAnswer
) -> CandidateDelta:
    """The actor, the assumption, the access claim and the component B factor of
    the attack, or nothing when the answer finds none."""
    if not answer.attacked:
        return CandidateDelta()
    actor_id, actor = _attacker(snap, answer.actor, provenance(snap, subject))
    attack = AttackAssumption(
        actor=actor_id,
        verbs=answer.verbs,
        locus=answer.locus,
        spans=answer.spans,
        hypothetical=answer.hypothetical,
        rationale=answer.rationale,
        explanation=answer.explanation,
    )
    made = _attack_records(snap, subject, attack, "B", 1)
    return CandidateDelta(new=(*actor, *made.new), claims=made.claims)


def _flaw(
    snap: Snapshot,
    subject: Subject,
    handle: str,
    cause: InformationCause,
    explanation: str,
) -> CausalFactor:
    """A factor of the class 2 seed with an origin that is no adversary."""
    return _cause(
        get(snap, subject.key),
        handle,
        provenance(snap, subject),
        locus=_known(snap, cause.locus),
        component=None,
        origin=cause.origin,
        adversary=None,
        explanation=explanation,
        failure=cause.failure,
    )


def misleading_consequence(
    snap: Snapshot, subject: Subject, answer: ExplainMisleadingInformationAnswer
) -> CandidateDelta:
    """One factor for each cause of each conjunct, its explanation led by the
    statement of the conjunct."""
    causes = tuple(
        (conjunct.statement, cause)
        for conjunct in answer.conjuncts
        for cause in conjunct.causes
    )
    factors = tuple(
        _flaw(snap, subject, f"n{number}", cause, f"{statement}: {cause.explanation}")
        for number, (statement, cause) in enumerate(causes, 1)
    )
    return CandidateDelta(new=added(factors))


def information_consequence(
    snap: Snapshot, subject: Subject, answer: CheckInformationCausesAnswer
) -> CandidateDelta:
    """The one factor of the cause, for the seed."""
    cause = InformationCause(
        locus=answer.locus,
        explanation=answer.explanation,
        origin=answer.origin,
        failure=answer.failure,
    )
    return CandidateDelta(
        new=added((_flaw(snap, subject, "n1", cause, answer.explanation),))
    )


def _check_actor(snap: Snapshot, actor: str) -> None:
    if not isinstance(find(snap, actor), Actor):
        raise ValueError(f"{actor} is not an actor of the analysis")


def attacked_information_consequence(
    snap: Snapshot, subject: Subject, answer: ConsiderAttackedInformationAnswer
) -> CandidateDelta:
    """The assumption, the access claim and the adversarial factor of each attack
    the answer names. Each names an actor the analysis holds."""
    for attack in answer.assumptions:
        _check_actor(snap, attack.actor)
    made = tuple(
        _attack_records(snap, subject, attack, None, 3 * k + 1)
        for k, attack in enumerate(answer.assumptions)
    )
    return CandidateDelta(
        new=tuple(n for m in made for n in m.new),
        claims=tuple(c for m in made for c in m.claims),
    )


def _asks_security(scope: str) -> bool:
    """Whether the scope asks the security question, alone or after the element
    of the path it asks about."""
    return scope == SECURITY_CASE or scope.endswith(f":{SECURITY_CASE}")


def _check_attack_asked(subject: Subject, answer: CauseWithAttack) -> None:
    """Raise unless the answer names an attack exactly when the security question
    is the one asked."""
    asks = _asks_security(subject.scope)
    if asks and answer.attack is None:
        raise ValueError("the security question needs an attack")
    if not asks and answer.attack is not None:
        raise ValueError("only the security question takes an attack")


def _plain_cause(
    snap: Snapshot, subject: Subject, answer: CauseWithAttack
) -> CandidateDelta:
    """The one factor of the seed for a cause that is no attack."""
    cause = _cause(
        _seed_of(snap, subject),
        "n1",
        provenance(snap, subject),
        locus=_known(snap, answer.locus),
        component=None,
        origin=answer.origin,
        adversary=None,
        explanation=answer.explanation,
        failure=answer.failure,
    )
    return CandidateDelta(new=added((cause,)))


def _attack_cause(
    snap: Snapshot, subject: Subject, answer: CauseWithAttack, attack: PathAttack
) -> CandidateDelta:
    """The actor, the assumption, the access claim and the factor of the attack."""
    actor_id, actor = _attacker(snap, attack.actor, provenance(snap, subject))
    held = AttackAssumption(
        actor=actor_id,
        verbs=attack.verbs,
        locus=answer.locus,
        spans=attack.spans,
        hypothetical=attack.hypothetical,
        rationale=attack.rationale,
        explanation=answer.explanation,
    )
    made = _attack_records(snap, subject, held, None, 1)
    return CandidateDelta(new=(*actor, *made.new), claims=made.claims)


def way_consequence(
    snap: Snapshot, subject: Subject, answer: CauseWithAttack
) -> CandidateDelta:
    """The factor of the seed for the cause the answer names, or the actor, the
    assumption, the access claim and the factor of its attack. The security
    question takes an attack and no other question does."""
    _check_attack_asked(subject, answer)
    if answer.attack is None:
        return _plain_cause(snap, subject, answer)
    return _attack_cause(snap, subject, answer, answer.attack)


def other_causes_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyOtherCausesAnswer
) -> CandidateDelta:
    """One factor of the seed for each cause the answer names, with no component
    whatever the class of the seed."""
    factors = tuple(
        _flaw(snap, subject, f"n{number}", cause, cause.explanation)
        for number, cause in enumerate(answer.causes, 1)
    )
    return CandidateDelta(new=added(factors))


def _check_among(held: Iterable[str], items: Iterable[str], what: str) -> None:
    """Raise unless every item is among `held`; `what` says what it should be."""
    allowed = set(held)
    for item in items:
        if item not in allowed:
            raise ValueError(f"{item} is not {what}")


def _check_members(snap: Snapshot, subject: Subject, item: ScenarioItem) -> None:
    """Raise unless the scenario joins seeds of the unsafe control action, factors
    of those seeds and vulnerabilities of the action."""
    uca = get(snap, subject.key)
    factors = (f.id for f in snap.causal_factors if f.seed in item.seeds)
    used = (*item.requires, *(f for group in item.alternatives for f in group))
    _check_among(subject.subjects[1:], item.seeds, f"a seed of {uca.id}")
    _check_among(factors, used, f"a factor of {', '.join(item.seeds)}")
    _check_among(
        uca.vulnerabilities, item.vulnerabilities, f"a vulnerability of {uca.id}"
    )


def _scenario(
    snap: Snapshot,
    subject: Subject,
    item: ScenarioItem,
    handle: str,
    cited: tuple[ProvenanceRef, ...],
) -> LossScenario:
    _check_members(snap, subject, item)
    return LossScenario(
        id=handle,
        seeds=item.seeds,
        vulnerabilities=item.vulnerabilities,
        requires=item.requires,
        alternatives=item.alternatives,
        timing=None,
        assumptions=item.assumptions,
        mode=item.mode,
        status=item.status,
        reason=item.reason,
        derived_from=cited,
    )


def assembly_consequence(
    snap: Snapshot, subject: Subject, answer: AssembleScenariosAnswer
) -> CandidateDelta:
    """One loss scenario for each the answer names, citing the unsafe control
    action and its seeds."""
    cited = provenance(snap, subject)
    scenarios = tuple(
        _scenario(snap, subject, item, f"n{number}", cited)
        for number, item in enumerate(answer.scenarios, 1)
    )
    return CandidateDelta(new=added(scenarios))


def grounding_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The findings of `check_scenario_grounding`, each citing the run."""
    return CandidateDelta(findings=cited_by_run(check_scenario_grounding(snap)))


def hand_off_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The run under `n1`, with the element it hands on as its output. It makes no
    record: the questions the element raises come from the enumerators of the
    actions it goes to."""
    outputs = (subject.key,) if find(snap, subject.key) is not None else ()
    run = DeterministicRun(
        id="n1",
        action=HAND_OFF_ACTION,
        subject=subject.key,
        scope=subject.scope,
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="produced" if outputs else "no_output",
        outputs=outputs,
        findings=(),
    )
    return CandidateDelta(runs=(run,))


# The specs.

SEED_SCENARIOS = ActionSpec(
    name=SEED_ACTION,
    title="Seed the four loss scenarios of each unsafe control action",
    renamed_from=("S1",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="transcription",
    sources=(
        Citation(source=SLIDES, locator="slide 123, the four classes of loss scenario"),
        Citation(
            source=THESIS,
            locator="section 3.4.1 and Table 13, basic scenarios for safe actions "
            "not followed",
        ),
    ),
    substitutions=(),
    procedure=(
        "Take each unsafe control action that has no seeds.",
        "Write four skeletons from it, one for each class: the controller decides "
        "on a wrong process model, the controller decides on misleading "
        "information, the control path makes it as if the action happened, and "
        "the controlled process acts as if it had.",
        "Name in class 2 the information flows that feed the beliefs of the "
        "controller, and in class 3 the entities the action passes. Leave a "
        "placeholder where the structure does not say.",
    ),
    enumerate=seed_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=seed_consequence,
    creates=("ScenarioSeed",),
    revises=(),
    requires=(RENDER_ACTION,),
    gates=(),
    stop_when="The enumerator yields no new subject: every unsafe control action "
    "has its four seeds.",
)

EXPLAIN_CONTROLLER_DECISION = ActionSpec(
    name=DECISION_ACTION,
    title="Explain the components of the controller's decision",
    renamed_from=("S2",),
    step=STEP,
    family=CONTROLLER_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(
            source=SLIDES,
            locator="slides 47, 39 and 122, the components of the controller's "
            "decision and the failure and non-failure causes",
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the class 1 seed, its unsafe control action and the component asked: "
        "A the responsibility, B the control algorithm and its rationale, C the "
        "beliefs of the process model, D the update or interpretation of a belief, "
        "E the mode or state, F the other inputs.",
        "Name each cause in that component that makes the controller decide as the "
        "unsafe control action says, and the place in the structure where it sits.",
        "Mark a cause as a failure when the element fails to do what it should, "
        "and as no failure when it does what it was designed to and still leads to "
        "the unsafe control action.",
        "Name no cause when the component holds none.",
    ),
    enumerate=decision_subjects,
    view=CONTROLLER_FAMILY,
    concepts=("loss_scenario", "unsafe_control_action", "component", "locus"),
    allowed_extensions=("spans",),
    question=template_path(DECISION_ACTION),
    answer=AnswerSchema(content=ExplainControllerDecisionAnswer),
    consequence=decision_consequence,
    creates=("CausalFactor",),
    revises=(),
    requires=(SEED_ACTION,),
    gates=(HAND_OFF_ACTION,),
    stop_when="The enumerator yields no new subject: every component of every "
    "class 1 seed has its causes recorded or none named.",
)

EXPLAIN_BELIEF_UPDATE = ActionSpec(
    name=BELIEF_UPDATE_ACTION,
    title="Explain how a belief of the controller is updated wrongly",
    renamed_from=("S3",),
    step=STEP,
    family=CONTROLLER_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(
            source=SLIDES, locator="slide 52, the ways a belief update goes wrong"
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the class 1 seed, the belief a cause in component C or D puts in "
        "question, and the way the update goes wrong that is asked: the belief is "
        "not updated, it is updated incorrectly, it is updated too early or too "
        "late, or the update stops too soon or continues too long.",
        "Name the belief or the update of it where the fault sits, explain it in "
        "one sentence and mark whether it is a failure.",
        "Name the information flow that carries the fault, when one does.",
        "Name an unsafe control action of another controller, with its action, "
        "type and context, when the fault is that this controller acted wrongly "
        "on the belief.",
    ),
    enumerate=belief_update_subjects,
    view=CONTROLLER_FAMILY,
    concepts=("belief", "belief_update", "information_flow", "unsafe_control_action"),
    allowed_extensions=("spans",),
    question=template_path(BELIEF_UPDATE_ACTION),
    answer=AnswerSchema(content=ExplainBeliefUpdateAnswer),
    consequence=belief_update_consequence,
    creates=("CausalFactor", "UCA"),
    revises=(),
    requires=(DECISION_ACTION,),
    gates=(HAND_OFF_ACTION,),
    stop_when="The enumerator yields no new subject: every belief that a cause "
    "puts in question has each way of going wrong judged.",
)

CONSIDER_ATTACKED_ALGORITHM = ActionSpec(
    name=ALGORITHM_ACTION,
    title="Ask whether an adversary can attack the control algorithm",
    renamed_from=("S4",),
    step=STEP,
    family=CONTROLLER_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(
            source=SOURCE,
            locator="ch. 2, identifying loss scenarios, p. 46, the security "
            "question on the control algorithm",
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the class 1 seed and its unsafe control action, and ask whether an "
        "adversary could introduce the flaw in the control algorithm that makes "
        "the controller decide so.",
        "Answer no attack when none could, and name nothing else.",
        "Otherwise name the actor by role and, when the sources name one, the "
        "entity behind it, the verbs the actor needs, the element they apply to "
        "and one sentence that explains the attack.",
        "Cite the sentences of the sources that give the actor that access. When "
        "no sentence does, mark the capability hypothetical, cite no sentence and "
        "give the rationale for assuming it.",
    ),
    enumerate=algorithm_subjects,
    view=CONTROLLER_FAMILY,
    concepts=("actor", "access", "adversary_assumption", "control_algorithm"),
    allowed_extensions=("spans",),
    question=template_path(ALGORITHM_ACTION),
    answer=AnswerSchema(content=ConsiderAttackedAlgorithmAnswer),
    consequence=algorithm_consequence,
    creates=("Actor", "AdversaryAssumption", "Claim", "CausalFactor"),
    revises=(),
    requires=(SEED_ACTION,),
    gates=(HAND_OFF_ACTION,),
    stop_when="The enumerator yields no new subject: every class 1 seed has been "
    "asked whether its algorithm can be attacked.",
)

EXPLAIN_MISLEADING_INFORMATION = ActionSpec(
    name=MISLEADING_ACTION,
    title="Explain how the information misleads the controller",
    renamed_from=("S5",),
    step=STEP,
    family=INFORMATION_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=SLIDES,
            locator="slides 85 to 89 and 68, information that misleads the controller",
        ),
    ),
    substitutions=(
        "The slides show the technique on a binary output that the information "
        "inverts. This action asks for the general form: for each flow that feeds "
        "the controller, the conditions under which the information fails to show "
        "the context, and the causes of each.",
    ),
    procedure=(
        "Read the class 2 seed and one information flow that feeds the controller, "
        "or the open place where the flow is missing.",
        "State each condition under which the information from that flow fails to "
        "show the context that makes the action unsafe.",
        "Name the causes of each condition, each at a place in the structure, with "
        "an origin that is no adversary, one sentence of explanation, and whether "
        "it is a failure.",
        "Answer not applicable when the flow cannot mislead the controller.",
    ),
    enumerate=flow_subjects,
    view=INFORMATION_FAMILY,
    concepts=("loss_scenario", "information_flow", "context", "locus"),
    allowed_extensions=("spans",),
    question=template_path(MISLEADING_ACTION),
    answer=AnswerSchema(content=ExplainMisleadingInformationAnswer),
    not_applicable=True,
    consequence=misleading_consequence,
    creates=("CausalFactor",),
    revises=(),
    requires=(SEED_ACTION,),
    gates=(HAND_OFF_ACTION,),
    stop_when="The enumerator yields no new subject: every flow of every class 2 "
    "seed has its misleading conditions and their causes recorded.",
)

CHECK_INFORMATION_CAUSES = ActionSpec(
    name=INFORMATION_ACTION,
    title="Check the causes of faulty information",
    renamed_from=("S6",),
    step=STEP,
    family=INFORMATION_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(source=SLIDES, locator="slide 91, the causes of faulty information"),
        Citation(
            source=SOURCE,
            locator="ch. 2, identifying loss scenarios, pp. 47 to 48, the causes "
            "of inadequate information",
        ),
        Citation(
            source=SOURCE, locator="ch. 2, p. 31, the sensor and actuator questions"
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the class 2 seed and the cause asked: the information is missing "
        "from the control structure, is not provided, conflicts, is incorrect, "
        "comes too early or too late, is in a form the controller cannot use, or "
        "overloads it. A sensor question that the structure steps marked for this "
        "action asks the same of the sensors of the controller.",
        "Name the place in the structure where the cause sits, explain it in one "
        "sentence, give its origin, and mark whether it is a failure.",
        "Answer not applicable when the cause does not apply to this seed.",
    ),
    enumerate=information_subjects,
    view=INFORMATION_FAMILY,
    concepts=("loss_scenario", "information_flow", "sensor", "locus"),
    allowed_extensions=("spans",),
    question=template_path(INFORMATION_ACTION),
    answer=AnswerSchema(content=CheckInformationCausesAnswer),
    not_applicable=True,
    consequence=information_consequence,
    creates=("CausalFactor",),
    revises=(),
    requires=(SEED_ACTION,),
    gates=(HAND_OFF_ACTION,),
    stop_when="The enumerator yields no new subject: every class 2 seed has each "
    "cause of faulty information, and each marked sensor question, judged.",
)

CONSIDER_ATTACKED_INFORMATION = ActionSpec(
    name=ATTACKED_INFORMATION_ACTION,
    title="Ask whether an adversary can attack the information",
    renamed_from=("S7",),
    step=STEP,
    family=INFORMATION_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(
            source=SOURCE,
            locator="ch. 2, identifying loss scenarios, p. 48, the security "
            "question on information",
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the class 2 seed and one information flow that feeds the controller, "
        "or the open place where the flow is missing, and ask whether an "
        "adversary could alter, block or expose the information.",
        "Answer not applicable when no adversary could.",
        "Otherwise name, for each attack, an actor the analysis holds, the verbs "
        "the actor needs, the element they apply to and one sentence that explains "
        "the attack.",
        "Cite the sentences of the sources that give the actor that access. When "
        "no sentence does, mark the capability hypothetical, cite no sentence and "
        "give the rationale for assuming it.",
    ),
    enumerate=attack_subjects,
    view=INFORMATION_FAMILY,
    concepts=("actor", "access", "adversary_assumption", "information_flow"),
    allowed_extensions=("spans",),
    question=template_path(ATTACKED_INFORMATION_ACTION),
    answer=AnswerSchema(content=ConsiderAttackedInformationAnswer),
    not_applicable=True,
    consequence=attacked_information_consequence,
    creates=("AdversaryAssumption", "Claim", "CausalFactor"),
    revises=(),
    requires=(SEED_ACTION,),
    gates=(HAND_OFF_ACTION,),
    stop_when="The enumerator yields no new subject: every flow of every class 2 "
    "seed has been asked whether an adversary can attack it.",
)

# The actions whose factors the assembly joins.
FACTOR_ACTIONS = (
    DECISION_ACTION,
    BELIEF_UPDATE_ACTION,
    ALGORITHM_ACTION,
    MISLEADING_ACTION,
    INFORMATION_ACTION,
    ATTACKED_INFORMATION_ACTION,
    PATH_ACTION,
    PROCESS_ACTION,
    OTHER_CAUSES_ACTION,
)
# The actions of the decision and of the information, which the hand-off waits
# for. The path, process and residual questions come after it and add only
# factors.
HAND_OFF_SOURCES = FACTOR_ACTIONS[:6]

SECURITY_STEPS = (
    "For the security question, ask whether an adversary could bring about a "
    "cause. Answer not applicable when none could.",
    "Otherwise answer with the origin adversarial, the element the attack "
    "applies to and one sentence that explains it, and name the actor by role "
    "and, when the sources name one, the entity behind it, and the verbs the "
    "actor needs.",
    "Cite the sentences of the sources that give the actor that access. When no "
    "sentence does, mark the capability hypothetical, cite no sentence and give "
    "the rationale for assuming it.",
)

EXPLAIN_CONTROL_PATH = ActionSpec(
    name=PATH_ACTION,
    title="Explain the causes in the control path",
    renamed_from=("S8",),
    step=STEP,
    family=PATH_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=SOURCE,
            locator="ch. 2, identifying loss scenarios, pp. 49 to 50, the cases of "
            "a flawed control path and the security question on the control action",
        ),
        Citation(
            source=SOURCE, locator="ch. 2, p. 31, the sensor and actuator questions"
        ),
        Citation(
            source=SLIDES,
            locator="slides 109 to 110, the examples of class 3 scenarios",
        ),
    ),
    substitutions=(
        "The slides give examples of class 3 causes and mark them as not a "
        "checklist. This action asks the cases of the Handbook for each element "
        "of the path, so that every case is asked once and none is left to the "
        "examples.",
    ),
    procedure=(
        "Read the class 3 seed, the element of the control path asked about, or "
        "the open place where the path is missing, and the case asked: the "
        "controller sends the control action and the actuator does not receive "
        "it; the actuator receives it and does not respond; the actuator "
        "responds and the action is not applied to or not received by the "
        "controlled process; the actuator receives it improperly; it receives it "
        "correctly and responds inadequately; it responds adequately and the "
        "action is applied to the process improperly; or the controller sends no "
        "control action and the actuator or another element responds as if it "
        "had. A question about the actuators that the structure steps marked for "
        "this action asks the same of the actuators of the controller and of the "
        "path.",
        "Name the place in the structure where the cause sits, explain it in one "
        "sentence, give its origin and mark whether it is a failure.",
        "Answer not applicable when the case cannot happen at this element.",
        *SECURITY_STEPS,
    ),
    enumerate=path_subjects,
    view=PATH_FAMILY,
    concepts=("loss_scenario", "control_path", "actuator", "access", "locus"),
    allowed_extensions=("spans", "tool_schema"),
    question=template_path(PATH_ACTION),
    answer=AnswerSchema(content=ExplainControlPathAnswer),
    not_applicable=True,
    consequence=way_consequence,
    creates=("Actor", "AdversaryAssumption", "Claim", "CausalFactor"),
    revises=(),
    requires=(SEED_ACTION,),
    gates=(),
    stop_when="The enumerator yields no new subject: every element of the path of "
    "every class 3 seed has each case, and the security question, judged.",
)

EXPLAIN_PROCESS_BEHAVIOUR = ActionSpec(
    name=PROCESS_ACTION,
    title="Explain the behaviour of the controlled process",
    renamed_from=("S9",),
    step=STEP,
    family=PATH_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=SOURCE,
            locator="ch. 2, identifying loss scenarios, pp. 50 to 51, the cases of a "
            "flawed controlled process and the security question on the process",
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the class 4 seed and the case asked: the control action is applied "
        "to or received by the controlled process and the process does not "
        "respond; the action is applied or received and the process responds "
        "improperly; or the action is not applied or received and the process "
        "responds as if it had been.",
        "Name the place in the structure where the cause sits, explain it in one "
        "sentence, give its origin and mark whether it is a failure.",
        "Answer not applicable when the case cannot happen to this process.",
        *SECURITY_STEPS,
    ),
    enumerate=process_subjects,
    view=PATH_FAMILY,
    concepts=("loss_scenario", "controlled_process", "access", "locus"),
    allowed_extensions=("spans", "tool_schema"),
    question=template_path(PROCESS_ACTION),
    answer=AnswerSchema(content=ExplainProcessBehaviourAnswer),
    not_applicable=True,
    consequence=way_consequence,
    creates=("Actor", "AdversaryAssumption", "Claim", "CausalFactor"),
    revises=(),
    requires=(SEED_ACTION,),
    gates=(),
    stop_when="The enumerator yields no new subject: every class 4 seed has each "
    "case, and the security question, judged.",
)

IDENTIFY_OTHER_CAUSES = ActionSpec(
    name=OTHER_CAUSES_ACTION,
    title="Identify the causes no other question asks for",
    renamed_from=("S10",),
    step=STEP,
    family=ASSEMBLY_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=SLIDES,
            locator="slide 109, the lists of causes that are not a checklist",
        ),
        Citation(
            source=SOURCE,
            locator="ch. 2, identifying loss scenarios, pp. 49 to 51, the causes "
            "the cases do not limit",
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the seed, of any class, and ask whether a cause of its loss "
        "scenario remains that the other questions of the seed did not ask for.",
        "Name each such cause at a place in the structure, with an origin that is "
        "no adversary, one sentence of explanation, and whether it is a failure.",
        "Name no cause when none remains.",
    ),
    enumerate=other_cause_subjects,
    view=ASSEMBLY_FAMILY,
    concepts=("loss_scenario", "locus"),
    allowed_extensions=("spans",),
    question=template_path(OTHER_CAUSES_ACTION),
    answer=AnswerSchema(content=IdentifyOtherCausesAnswer),
    consequence=other_causes_consequence,
    creates=("CausalFactor",),
    revises=(),
    requires=(SEED_ACTION,),
    gates=(GROUNDING_ACTION,),
    stop_when="The enumerator yields no new subject: every seed has been asked for "
    "the causes no other question asks for.",
)

ASSEMBLE_SCENARIOS = ActionSpec(
    name=ASSEMBLE_ACTION,
    title="Assemble the loss scenarios of each unsafe control action",
    renamed_from=("S11",),
    step=STEP,
    family=ASSEMBLY_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=SLIDES,
            locator="slides 39 and 122, the causes that hold together and the "
            "failure and non-failure scenarios",
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the unsafe control action, its seeds and the causal factors "
        "recorded for them.",
        "Join the factors that hold together into one loss scenario: name the "
        "seeds it belongs to, the factors that are all required, and the groups "
        "of factors of which one suffices.",
        "Name the vulnerabilities of the unsafe control action that the scenario "
        "shows and the assumptions it rests on.",
        "Mark whether the causes are failures, the process operating as "
        "specified, or a mix of both.",
        "Record how far the scenario is refined, and give a reason when it is "
        "open or does not apply.",
        "Never answer with an empty list: every unsafe control action has at "
        "least one loss scenario. Give an open or not_applicable scenario with "
        "its reason, or answer not_assessable and name in missing_input what is "
        "missing.",
    ),
    enumerate=assembly_subjects,
    view=ASSEMBLY_FAMILY,
    concepts=("loss_scenario", "causal_factor", "vulnerability"),
    allowed_extensions=("spans",),
    question=template_path(ASSEMBLE_ACTION),
    answer=AnswerSchema(content=AssembleScenariosAnswer),
    consequence=assembly_consequence,
    creates=("LossScenario",),
    revises=(),
    requires=FACTOR_ACTIONS,
    gates=(GROUNDING_ACTION,),
    stop_when="The enumerator yields no new subject: every unsafe control action "
    "that has seeds has its loss scenarios assembled or none named.",
)

CHECK_SCENARIO_GROUNDING = ActionSpec(
    name=GROUNDING_ACTION,
    title="Check that the sources ground each cause",
    renamed_from=("S14",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(
        Citation(
            source=SOURCE,
            locator="ch. 2, identifying loss scenarios, pp. 46 to 51, the security "
            "questions on what an adversary can reach",
        ),
    ),
    substitutions=(),
    procedure=(
        "Take every causal factor.",
        "Raise a document error for each factor whose locus the analysis does "
        "not hold.",
        "Raise a document error for each adversarial factor whose assumption the "
        "access claims it cites and its hypothetical grant do not cover, verb by "
        "verb.",
    ),
    enumerate=grounding_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=grounding_consequence,
    creates=("Finding",),
    revises=(),
    requires=(OTHER_CAUSES_ACTION, ASSEMBLE_ACTION),
    gates=(),
    stop_when="The enumerator yields no new subject: the factors, the assumptions "
    "and the claims are those the check last read.",
)

HAND_OFF_NEW_ELEMENTS = ActionSpec(
    name=HAND_OFF_ACTION,
    title="Hand the new elements to the steps they belong to",
    renamed_from=("S15",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="transcription",
    sources=(
        Citation(
            source=SLIDES,
            locator="slides 47 and 55, the elements a cause adds to the structure "
            "and to the unsafe control actions",
        ),
    ),
    substitutions=(),
    procedure=(
        "Take each element of the structure and each unsafe control action that "
        "an answer or a run of this step created.",
        "Hand an element of the structure to the structure step and an unsafe "
        "control action to the unsafe control action step, so that the questions "
        "of those steps cover it.",
        "Record the run with the element as its output, and create no record.",
    ),
    enumerate=hand_off_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=hand_off_consequence,
    creates=(),
    revises=(),
    requires=HAND_OFF_SOURCES,
    gates=(),
    stop_when="The enumerator yields no new subject: every element the step added "
    "has been handed on.",
)

LOSS_SCENARIO_SPECS: tuple[ActionSpec, ...] = (
    SEED_SCENARIOS,
    EXPLAIN_CONTROLLER_DECISION,
    EXPLAIN_BELIEF_UPDATE,
    CONSIDER_ATTACKED_ALGORITHM,
    EXPLAIN_MISLEADING_INFORMATION,
    CHECK_INFORMATION_CAUSES,
    CONSIDER_ATTACKED_INFORMATION,
    EXPLAIN_CONTROL_PATH,
    EXPLAIN_PROCESS_BEHAVIOUR,
    IDENTIFY_OTHER_CAUSES,
    ASSEMBLE_SCENARIOS,
    CHECK_SCENARIO_GROUNDING,
    HAND_OFF_NEW_ELEMENTS,
)
