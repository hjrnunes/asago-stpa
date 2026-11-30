"""The define_purpose actions: scope, stakeholders, values, losses and risks,
then vulnerabilities, constraints, functions and variables.

Each action is one `ActionSpec`: its data, an enumerator that yields the
questions it asks and a consequence that turns a reply into a delta. A
consequence numbers the records it creates `n1`, `n2`, ... and cites the answer
or run that produced them under the reserved ref `n0`; `apply` allocates the
canonical ids and swaps them in.
"""

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from asago_stpa.aliasing import _order
from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.ids import constraint_id
from asago_stpa.logic.checks import (
    SEVERITIES,
    check_risk_loss_tracing,
    check_variable_hierarchy,
)
from asago_stpa.method.common import (
    ANSWER_REF,
    VARIABLES_ACTION,
    added,
    cited_by_run,
    collection,
    deps,
    documents,
    domain_claim,
    evidence,
    handle_problem,
    listed_variables,
    made_by,
    merged,
    next_handles,
    numbered,
    per_record,
    provenance,
    recited,
    revision_of,
    template_path,
    words,
)
from asago_stpa.method.common import UNSTATED_DOMAIN as UNSTATED_DOMAIN
from asago_stpa.method.replies import AnswerSchema, Handle, HandleOr
from asago_stpa.method.spec import ActionSpec, Citation, Subject, sha256_json
from asago_stpa.model.base import (
    Frozen,
    LossId,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SpanId,
    ValueId,
    VarId,
    WholeSentence,
)
from asago_stpa.model.findings import Finding
from asago_stpa.model.inputs import RiskInput
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.purpose import (
    Loss,
    RiskDisposition,
    Scope,
    Stakeholder,
    SystemConstraint,
    SystemFunction,
    Value,
    Vulnerability,
)
from asago_stpa.model.snapshot import Snapshot, find
from asago_stpa.model.structure import Variable

SOURCE = "STPA Handbook"
THESIS = "Thomas thesis"
FAMILY = "define_purpose"
VULNERABILITY_FAMILY = "identify_vulnerabilities"
VARIABLE_FAMILY = "identify_variables"
# The scope tag of the question about one risk card.
RISK_SCOPE = "risks"
TRACING_KEY = "risks_and_losses"
# The scope tag of the question about one goal.
GOAL_SCOPE = "goal"
HIERARCHY_KEY = "variable_hierarchy"
# The wording tips of the Handbook, each asked as one question.
WORDING_CRITERIA = (
    "names_component",
    "uses_unsafe_wording",
    "describes_cause",
    "is_outside_control",
)
# The forms of a system constraint, in the order they are asked.
CONSTRAINT_FORMS = ("prevent", "detect_minimise")
# The number of vulnerabilities the Handbook advises.
WORDING_COUNT = (7, 10)
WORDING_ACTION = "review_vulnerability_wording"
# The most answers one wording question takes. The answer that completes the last
# round may rewrite the vulnerability and nothing reviews that wording again.
MAX_REVIEW_ROUNDS = 2
# What a settled wording question reads of its vulnerability in place of the
# digest of its content: it stays answered whatever the wording becomes.
SETTLED_READ = "settled"


# Answers.


class DefineScopeAnswer(Frozen):
    kind: Literal["answer"]
    purpose: str
    properties: tuple[str, ...]
    system: str
    inside: tuple[str, ...]
    environment: tuple[str, ...]
    exclusions: tuple[str, ...]
    spans: tuple[SpanId, ...]


NO_STAKEHOLDER = (
    "stakeholders is empty, but a system has stakeholders. Name at least one "
    "person, team or organisation that uses, runs, pays for or is affected by the "
    "system. If the view names none, reply with kind not_assessable and name in "
    "missing_input what is missing."
)
NO_VALUE = (
    "values is empty, but a stakeholder is in the analysis because something of "
    "value to them is at stake. State at least one value or goal of this "
    "stakeholder. If the view supports none, reply with kind not_assessable and "
    "name in missing_input what is missing."
)
NO_LOSS = (
    "losses is empty. State at least one loss of this value. If no loss follows "
    "from the value, reply with kind not_applicable and give the reason; if the "
    "view lacks what you need, reply with kind not_assessable and name in "
    "missing_input what is missing."
)
NO_FUNCTION = (
    "functions is empty, but the system as a whole must achieve at least one "
    "function. State at least one function the system must achieve. If the view "
    "supports none, reply with kind not_assessable and name in missing_input what "
    "is missing."
)


class StakeholderItem(Frozen):
    name: str
    spans: tuple[SpanId, ...]


class IdentifyStakeholdersAnswer(Frozen):
    kind: Literal["answer"]
    stakeholders: tuple[StakeholderItem, ...]

    @model_validator(mode="after")
    def _names_one(self) -> Self:
        if not self.stakeholders:
            raise ValueError(NO_STAKEHOLDER)
        return self


class ValueItem(Frozen):
    statement: str
    kind: Literal["value", "goal"]
    spans: tuple[SpanId, ...]


class IdentifyStakeholderValuesAnswer(Frozen):
    kind: Literal["answer"]
    values: tuple[ValueItem, ...]

    @model_validator(mode="after")
    def _names_one(self) -> Self:
        if not self.values:
            raise ValueError(NO_VALUE)
        return self


class LossItem(Frozen):
    statement: str


class DeriveLossesFromValuesAnswer(Frozen):
    kind: Literal["answer"]
    losses: tuple[LossItem, ...]

    @model_validator(mode="after")
    def _names_one(self) -> Self:
        if not self.losses:
            raise ValueError(NO_LOSS)
        return self


class NewLoss(Frozen):
    handle: Handle
    statement: str


class RelateRisksToLossesAnswer(Frozen):
    """What became of one risk: the losses it expresses, or why it has none.

    `losses` names existing losses and the handle of each new loss; a risk
    that is not expressed names none.
    """

    kind: Literal["answer"]
    status: Literal["expressed", "outside_boundary", "not_applicable", "unresolved"]
    losses: tuple[HandleOr[LossId], ...] = ()
    new_losses: tuple[NewLoss, ...] = ()
    reason: str | None = None
    spans: tuple[SpanId, ...] = ()

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        problem = _handle_problem(self) or _status_problem(self)
        if problem:
            raise ValueError(problem)
        return self


def _handle_problem(answer: RelateRisksToLossesAnswer) -> str | None:
    return handle_problem(
        (loss.handle for loss in answer.new_losses),
        answer.losses,
        "new_losses",
        "losses",
        "(the existing ids and the handles of the new losses together)",
    )


def _status_problem(answer: RelateRisksToLossesAnswer) -> str | None:
    if answer.status == "expressed" and not answer.losses:
        return "an expressed risk needs at least one loss"
    if answer.status != "expressed" and answer.losses:
        return f"a risk that is {answer.status} names no loss"
    return None


NO_VULNERABILITY = (
    "vulnerabilities is empty, but every loss arises from at least one "
    "vulnerability. Name at least one vulnerability the loss arises from. If the "
    "view supports none, reply with kind not_assessable and name in "
    "missing_input what is missing."
)


class VulnerabilityItem(Frozen):
    system: str
    condition: str
    losses: tuple[LossId, ...] = Field(min_length=1)


class IdentifyVulnerabilitiesAnswer(Frozen):
    kind: Literal["answer"]
    vulnerabilities: tuple[VulnerabilityItem, ...]

    @model_validator(mode="after")
    def _names_one(self) -> Self:
        if not self.vulnerabilities:
            raise ValueError(NO_VULNERABILITY)
        return self


class Rewrite(Frozen):
    system: str
    condition: str


class ReviewVulnerabilityWordingAnswer(Frozen):
    """Whether the wording meets the criterion asked about.

    A wording that fails names what is wrong and may give a rewrite; one that
    passes gives neither.
    """

    kind: Literal["answer"]
    adequate: bool
    rewrite: Rewrite | None = None
    issues: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        # A rewrite that comes with an adequate verdict is accepted and ignored:
        # rejecting the reply would cost a correction and gain nothing.
        if self.adequate and self.issues:
            raise ValueError("an adequate wording names no issue")
        if not self.adequate and not self.issues:
            raise ValueError("a wording that falls short needs at least one issue")
        return self


class DeriveSystemConstraintsAnswer(Frozen):
    kind: Literal["answer"]
    statement: Annotated[str, WholeSentence()]


class FunctionItem(Frozen):
    statement: str
    from_goals: tuple[ValueId, ...]


class IdentifySystemFunctionsAnswer(Frozen):
    kind: Literal["answer"]
    functions: tuple[FunctionItem, ...]


def _require_distinct(handles: Iterable[str]) -> None:
    """Raise when two new variables share a handle."""
    for handle, count in Counter(handles).items():
        if count > 1:
            raise ValueError(f"{handle} names two new variables")


class NewVariable(Frozen):
    handle: Handle
    name: str
    domain: tuple[str, ...] = Field(min_length=1)
    spans: tuple[SpanId, ...]


class IdentifyVulnerabilityVariablesAnswer(Frozen):
    """The variables that bear on one vulnerability.

    `existing` names variables the analysis holds; `variables` declares each
    new one under its handle, with the values it may take.
    """

    kind: Literal["answer"]
    existing: tuple[VarId, ...]
    variables: tuple[NewVariable, ...]

    @model_validator(mode="after")
    def _handles_are_distinct(self) -> Self:
        _require_distinct(item.handle for item in self.variables)
        return self


class Part(Frozen):
    handle: Handle
    name: str
    domain: tuple[str, ...] = Field(min_length=1)


class DecomposeVariablesAnswer(Frozen):
    """What one variable is a function of, or that it is observable as it is."""

    kind: Literal["answer"]
    observable: bool
    parts: tuple[Part, ...]

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        _require_distinct(part.handle for part in self.parts)
        if self.observable and self.parts:
            raise ValueError("an observable variable has no parts")
        if not self.observable and not self.parts:
            raise ValueError("a variable that is not observable needs parts")
        return self


# Enumerators.


def scope_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject: the source documents, keyed by the use case."""
    return (
        Subject(
            key=snap.input.use_case.id,
            subjects=tuple(document.id for document in documents(snap)),
            deps=deps(snap, (), (collection("spans", snap.spans),)),
        ),
    )


def stakeholder_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject: the latest scope, once there is one."""
    return per_record(snap, snap.scopes[-1:])


def value_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per stakeholder."""
    return per_record(snap, snap.stakeholders)


def loss_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per value."""
    return per_record(snap, snap.values)


class LossRead(Frozen):
    """What a question that lists the losses reads of one: its id, its words and
    the values it comes from."""

    id: str
    statement: str
    from_values: tuple[ValueId, ...]


def losses_read(losses: Iterable[Loss]) -> tuple[str, str]:
    """The collection read of a question that lists the losses: the table name
    and the digest of the id, the statement and the values of each loss.

    `from_risks` is left out. The risk questions write it, so a question that
    depended on it would go stale on every link a sibling answer adds, and the
    stale question would ask the risk action again.
    """
    return collection(
        "losses",
        (
            LossRead(id=loss.id, statement=loss.statement, from_values=loss.from_values)
            for loss in losses
        ),
    )


def risk_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per input risk, in the order of the cards.

    The question reads the latest scope, the losses held (`losses_read`) and the
    card itself.
    """
    losses = losses_read(snap.losses)
    return tuple(
        Subject(
            key=risk.risk_id,
            scope=RISK_SCOPE,
            subjects=(risk.risk_id,),
            deps=deps(
                snap, snap.scopes[-1:], (losses, collection("risk_card", (risk,)))
            ),
        )
        for risk in snap.input.risks
    )


def tracing_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject over every risk and loss; it runs again when a risk, a loss
    or a disposition changes."""
    held = (*snap.losses, *snap.risk_dispositions)
    collections = (
        collection("risks", snap.input.risks),
        collection("losses", snap.losses),
        collection("risk_dispositions", snap.risk_dispositions),
    )
    reads = QuestionDeps(
        records=tuple((record.id, record.rev) for record in held),
        collections=collections,
    )
    subjects = (
        *(risk.risk_id for risk in snap.input.risks),
        *(loss.id for loss in snap.losses),
    )
    return (Subject(key=TRACING_KEY, subjects=subjects, deps=reads),)


def vulnerability_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per loss.

    The question reads the loss, the values it comes from and the cards of the
    risks it comes from. The cards are input, so they stand as a collection; the
    values are records. It does not read the vulnerabilities its view lists, which
    its own answers write.
    """
    return tuple(
        Subject(
            key=loss.id,
            subjects=(loss.id,),
            deps=deps(
                snap,
                (loss, *(v for v in snap.values if v.id in loss.from_values)),
                (collection("risk_cards", _cards_of(snap, loss)),),
            ),
        )
        for loss in snap.losses
    )


def _cards_of(snap: Snapshot, loss: Loss) -> tuple[RiskInput, ...]:
    """The input cards of the risks a loss comes from."""
    return tuple(c for c in snap.input.risks if c.risk_id in loss.from_risks)


def vulnerability_read(vulnerability: Vulnerability) -> tuple[str, str]:
    """The collection read of a question that judges one vulnerability: the table
    name and the digest of the fields the question reads, `system`, `condition`
    and `losses`.

    `about`, `parent` and the revision are left out. The variables action writes
    `about`, so a question that depended on the revision would go stale on every
    link it adds, and the stale question would ask the variables action again.
    """
    content = {
        "system": vulnerability.system,
        "condition": vulnerability.condition,
        "losses": list(vulnerability.losses),
    }
    return ("vulnerabilities", sha256_json(content))


def _vulnerabilities_by(snap: Snapshot, scopes: tuple[str, ...]) -> tuple[Subject, ...]:
    """One subject per vulnerability and scope tag, vulnerability by vulnerability.

    A subject reads the vulnerability by the digest of its content
    (`vulnerability_read`), not by its revision. The table name stands in the
    change of a step that edits the vulnerability, and the digest decides whether
    the question reads something else afterwards.
    """
    return tuple(
        Subject(
            key=vulnerability.id,
            scope=scope,
            subjects=(vulnerability.id,),
            deps=deps(snap, (), (vulnerability_read(vulnerability),)),
        )
        for vulnerability in snap.vulnerabilities
        for scope in scopes
    )


def _is_review(answer: Answer) -> bool:
    """Whether the answer judges the wording, as against one that ends the
    question unknown or not assessable."""
    return json.loads(answer.payload_json).get("kind") == "answer"


def review_rounds(snap: Snapshot) -> Counter[QuestionKey]:
    """The rounds of each wording question: the number of answers it has had that
    judge the wording. The ledger keeps every answer, including the ones a later
    answer superseded, so a round never drops out of the count."""
    return Counter(
        answer.question
        for answer in snap.answers
        if answer.question.action == WORDING_ACTION and _is_review(answer)
    )


def _wording_key(subject: Subject) -> QuestionKey:
    return QuestionKey(action=WORDING_ACTION, subject=subject.key, scope=subject.scope)


def _settled(subject: Subject) -> Subject:
    """The subject reading no more of its vulnerability than it read: the digest
    of the content gives way to a fixed one, and what else the question reads
    (the sources, the spec) stays as it is."""
    held = tuple((name, SETTLED_READ) for name, _ in subject.deps.collections)
    deps = subject.deps.model_copy(update={"collections": held})
    return subject.model_copy(update={"deps": deps})


def wording_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per vulnerability and wording criterion.

    A question that has had `MAX_REVIEW_ROUNDS` answers is still enumerated, but
    it no longer reads the content of the vulnerability. A rewrite of a sibling
    question, or of the system or the condition, then leaves it answered: the
    latest wording stands and nothing asks about it again. Its own answer binds
    to the same dependencies, so the answer stays the question's current one.
    """
    rounds = review_rounds(snap)
    return tuple(
        _settled(subject)
        if rounds[_wording_key(subject)] >= MAX_REVIEW_ROUNDS
        else subject
        for subject in _vulnerabilities_by(snap, WORDING_CRITERIA)
    )


def constraint_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per vulnerability and constraint form, the preventing form
    first."""
    return _vulnerabilities_by(snap, CONSTRAINT_FORMS)


def function_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """The latest scope, then each stakeholder goal."""
    goals = per_record(snap, (value for value in snap.values if value.kind == "goal"))
    return (
        *per_record(snap, snap.scopes[-1:]),
        *(goal.model_copy(update={"scope": GOAL_SCOPE}) for goal in goals),
    )


def _constraints_of(
    snap: Snapshot, vulnerability: Vulnerability
) -> tuple[SystemConstraint, ...]:
    return tuple(
        c for c in snap.system_constraints if vulnerability.id in c.vulnerabilities
    )


def variable_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per vulnerability that has constraints: the vulnerability
    and its constraints. The view lists the variables the analysis holds so that
    the question can name one again, but the question does not read them: the
    only source of those variables is this action, and a question that read what
    its siblings make would reopen each time one of them added a variable. A
    variable declared under the words of a held one is that variable
    (`variables_consequence`), so a sibling's variable is reused, not repeated."""
    asked = ((v, _constraints_of(snap, v)) for v in snap.vulnerabilities)
    return tuple(
        Subject(
            key=vulnerability.id,
            subjects=(vulnerability.id, *(c.id for c in constraints)),
            deps=deps(snap, (vulnerability, *constraints)),
        )
        for vulnerability, constraints in asked
        if constraints
    )


def _decomposition_reads(snap: Snapshot, variable: Variable) -> QuestionDeps:
    """What the question about the variable reads: the variable by revision, the
    vulnerability that is first about it, which is the one the view shows,
    through the digest of what the question reads of it (the variables action
    writes `about`), and the constraints of that vulnerability."""
    about = tuple(v for v in snap.vulnerabilities if variable.id in v.about)[:1]
    constraints = tuple(c for v in about for c in _constraints_of(snap, v))
    return deps(
        snap, (variable, *constraints), tuple(vulnerability_read(v) for v in about)
    )


def decomposition_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per variable that is no part of another: the decomposition
    stops at depth one.

    The question reads its variable by revision, the vulnerability its variable is
    about and the constraints of that vulnerability. It does not read the other
    variables: their names are what the question about a vulnerability names
    again. Its own answer moves its variable on without reopening it. The
    allocation of the variable moves it on and reopens the question once: the
    answer cites the revision it made. A question that only cites the variable
    again leaves the revision as it is.
    """
    return tuple(
        Subject(
            key=variable.id,
            subjects=(variable.id,),
            deps=_decomposition_reads(snap, variable),
        )
        for variable in listed_variables(snap)
    )


def hierarchy_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject over every variable, vulnerability, domain claim and claim
    resolution; it runs again when any changes. A resolution moves the domain
    without a new claim, because it settles which claims stand."""
    domains = collection(
        "domain_claims", (claim for claim in snap.claims if claim.attribute == "domain")
    )
    resolutions = collection("claim_resolutions", snap.claim_resolutions)
    reads = QuestionDeps(
        records=tuple(
            (record.id, record.rev)
            for record in (*snap.variables, *snap.vulnerabilities)
        ),
        collections=(domains, resolutions),
    )
    subjects = tuple(v.id for v in snap.variables)
    return (Subject(key=HIERARCHY_KEY, subjects=subjects, deps=reads),)


# Consequences.


def scope_consequence(
    snap: Snapshot, subject: Subject, answer: DefineScopeAnswer
) -> CandidateDelta:
    scope = Scope(
        id="n1",
        purpose=answer.purpose,
        properties=answer.properties,
        system=answer.system,
        inside=answer.inside,
        environment=answer.environment,
        exclusions=answer.exclusions,
        evidence=evidence(answer.spans),
        derived_from=provenance(snap, subject),
    )
    return CandidateDelta(new=added((scope,)))


def stakeholders_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyStakeholdersAnswer
) -> CandidateDelta:
    """A stakeholder that cites spans rests on the sources; one that cites none
    is the model's inference."""
    origin = provenance(snap, subject)

    def build(handle: str, item: StakeholderItem) -> Record:
        return Stakeholder(
            id=handle,
            name=item.name,
            values=(),
            basis="source" if item.spans else "inference",
            evidence=evidence(item.spans),
            derived_from=origin,
        )

    return CandidateDelta(new=numbered(answer.stakeholders, build))


def values_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyStakeholderValuesAnswer
) -> CandidateDelta:
    """The values belong to the stakeholder the question was about. A value
    holds no evidence, so its spans stay in the answer."""
    origin = provenance(snap, subject)

    def build(handle: str, item: ValueItem) -> Record:
        return Value(
            id=handle,
            stakeholder=subject.key,
            statement=item.statement,
            kind=item.kind,
            derived_from=origin,
        )

    return CandidateDelta(new=numbered(answer.values, build))


def losses_consequence(
    snap: Snapshot, subject: Subject, answer: DeriveLossesFromValuesAnswer
) -> CandidateDelta:
    origin = provenance(snap, subject)

    def build(handle: str, item: LossItem) -> Record:
        return Loss(
            id=handle,
            statement=item.statement,
            from_values=subject.subjects,
            from_risks=(),
            derived_from=origin,
        )

    return CandidateDelta(new=numbered(answer.losses, build))


def _disposition_handle(new_losses: Iterable[NewLoss]) -> str:
    """A handle the reply's own new losses do not use."""
    (handle,) = next_handles((loss.handle for loss in new_losses), 1)
    return handle


def _link_edits(
    snap: Snapshot, answer: RelateRisksToLossesAnswer, risk: str
) -> tuple[Edit, ...]:
    """A held loss the reply names gains the risk in `from_risks`."""
    return tuple(
        edit
        for loss in snap.losses
        if loss.id in answer.losses
        for edit in revision_of(loss, (("from_risks", _with_risk(loss, risk)),))
    )


def _with_risk(loss: Loss, risk: str) -> tuple[str, ...]:
    """The risks of the loss, and `risk` after them when it is not among them."""
    return loss.from_risks if risk in loss.from_risks else (*loss.from_risks, risk)


def risks_consequence(
    snap: Snapshot, subject: Subject, answer: RelateRisksToLossesAnswer
) -> CandidateDelta:
    risk = subject.key
    origin = provenance(snap, subject)
    losses = tuple(
        Loss(
            id=new.handle,
            statement=new.statement,
            from_values=(),
            from_risks=(risk,),
            derived_from=origin,
        )
        for new in answer.new_losses
    )
    disposition = RiskDisposition(
        id=_disposition_handle(answer.new_losses),
        risk=risk,
        status=answer.status,
        losses=answer.losses,
        reason=answer.reason,
        evidence=evidence(answer.spans),
        derived_from=origin,
    )
    return CandidateDelta(
        new=added((*losses, disposition)), edits=_link_edits(snap, answer, risk)
    )


def tracing_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The check's findings, each citing the run that found it."""
    return CandidateDelta(findings=cited_by_run(check_risk_loss_tracing(snap)))


def _held[T: Record](records: Iterable[T], item_id: str) -> T:
    """The record with `item_id` among `records`."""
    return next(record for record in records if record.id == item_id)


def vulnerabilities_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyVulnerabilitiesAnswer
) -> CandidateDelta:
    origin = provenance(snap, subject)

    def build(handle: str, item: VulnerabilityItem) -> Record:
        return Vulnerability(
            id=handle,
            system=item.system,
            condition=item.condition,
            losses=item.losses,
            about=(),
            parent=None,
            derived_from=origin,
        )

    return CandidateDelta(new=numbered(answer.vulnerabilities, build))


def _count_findings(
    snap: Snapshot, origin: tuple[ProvenanceRef, ...]
) -> tuple[Finding, ...]:
    """A review finding when the vulnerabilities number outside the range the
    Handbook advises. It reads the vulnerabilities, so a new one makes it stale."""
    total = len(snap.vulnerabilities)
    low, high = WORDING_COUNT
    if low <= total <= high:
        return ()
    held = collection("vulnerabilities", snap.vulnerabilities)
    return (
        Finding(
            id="n1",
            rule="purpose.wording_review",
            kind="review",
            severity=dict(SEVERITIES)["review"],
            subjects=tuple(v.id for v in snap.vulnerabilities),
            dependencies=QuestionDeps(collections=(held,)),
            status="open",
            message=f"the vulnerability count is {total}; the Handbook advises "
            f"{low} to {high}",
            derived_from=origin,
        ),
    )


def _rewrite_edits(
    vulnerability: Vulnerability, answer: ReviewVulnerabilityWordingAnswer
) -> tuple[Edit, ...]:
    """The edit that applies the rewrite of a wording that is not adequate, or no
    edit when there is none or it changes nothing."""
    rewrite = None if answer.adequate else answer.rewrite
    if rewrite is None:
        return ()
    changes = (("system", rewrite.system), ("condition", rewrite.condition))
    return revision_of(vulnerability, changes)


def _cap_findings(
    snap: Snapshot, subject: Subject, edits: tuple[Edit, ...]
) -> tuple[Finding, ...]:
    """A review finding when the answer completes the last round and rewrites the
    wording: the wording that stands went unreviewed. The four criteria of a
    vulnerability report one finding, because a run holds a finding of equal rule,
    subjects and message once. It reads nothing, so it stays open."""
    if not edits or review_rounds(snap)[_wording_key(subject)] != MAX_REVIEW_ROUNDS - 1:
        return ()
    rounds = MAX_REVIEW_ROUNDS
    return (
        Finding(
            id="n2",
            rule="purpose.wording_review",
            kind="review",
            severity=dict(SEVERITIES)["review"],
            subjects=(subject.key,),
            dependencies=QuestionDeps(),
            status="open",
            message=f"the wording of {subject.key} was rewritten in review round "
            f"{rounds}; the cap of {rounds} rounds is reached and the wording stands",
            derived_from=(ANSWER_REF,),
        ),
    )


def wording_consequence(
    snap: Snapshot, subject: Subject, answer: ReviewVulnerabilityWordingAnswer
) -> CandidateDelta:
    """A rewrite of a wording that is not adequate revises the vulnerability; a
    rewrite that comes with an adequate verdict is ignored. The count of
    vulnerabilities is a finding to review, not a gate. So is a rewrite in the
    last round, which no later review judges.

    The finding cites the answer alone, not the vulnerability at its revision: the
    variables action revises `about` later, and a citation of the old revision
    would make the finding unavailable for an edit the question does not read.
    """
    vulnerability = _held(snap.vulnerabilities, subject.key)
    edits = _rewrite_edits(vulnerability, answer)
    return CandidateDelta(
        edits=edits,
        findings=(
            *_count_findings(snap, (ANSWER_REF,)),
            *_cap_findings(snap, subject, edits),
        ),
    )


def constraint_consequence(
    snap: Snapshot, subject: Subject, answer: DeriveSystemConstraintsAnswer
) -> CandidateDelta:
    """The id follows the vulnerability and the form the question names, so it
    is no handle. A question asked again revises the constraint it made: the new
    answer states it and the constraint rests on that answer.

    The constraint cites the answer alone, not the vulnerability at its revision.
    The variables action revises `about` of the vulnerability, and a citation of the
    old revision would make the constraint unavailable for an edit that leaves
    the question as it is. The constraint still names the vulnerability in
    `vulnerabilities`, and it stays available while the answer is the current one
    on unchanged dependencies.
    """
    origin = (ANSWER_REF,)
    held = find(snap, constraint_id(subject.key, subject.scope))
    if held is not None:
        changes = (("statement", answer.statement),)
        return CandidateDelta(edits=(recited(held, origin, changes),))
    constraint = SystemConstraint(
        id=constraint_id(subject.key, subject.scope),
        vulnerabilities=(subject.key,),
        form=subject.scope,
        statement=answer.statement,
        derived_from=origin,
    )
    return CandidateDelta(new=added((constraint,)))


def functions_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifySystemFunctionsAnswer
) -> CandidateDelta:
    if not answer.functions and subject.scope != GOAL_SCOPE:
        raise ValueError(NO_FUNCTION)
    origin = provenance(snap, subject)

    def build(handle: str, item: FunctionItem) -> Record:
        return SystemFunction(
            id=handle,
            statement=item.statement,
            from_goals=item.from_goals,
            derived_from=origin,
        )

    return CandidateDelta(new=numbered(answer.functions, build))


def _system_variable(item: NewVariable, origin: tuple[ProvenanceRef, ...]) -> Variable:
    """A variable no entity holds yet, grounded on the spans the reply cites."""
    return Variable(
        id=item.handle,
        subject="system",
        name=item.name,
        computed_from_variables=(),
        basis="source" if item.spans else "inference",
        evidence=evidence(item.spans),
        derived_from=origin,
    )


def _made_before(snap: Snapshot, subject: Subject) -> tuple[Variable, ...]:
    """The variables that earlier answers to the question about the vulnerability
    made."""
    key = QuestionKey(action=VARIABLES_ACTION, subject=subject.key, scope=subject.scope)
    return tuple(v for v in snap.variables if made_by(snap, key, v))


def _kept(
    earlier: tuple[Variable, ...], answer: IdentifyVulnerabilityVariablesAnswer
) -> tuple[Variable, ...]:
    """The earlier variables the answer names again, by id or by name."""
    named = {words(item.name) for item in answer.variables}
    return tuple(
        variable
        for variable in earlier
        if variable.id in answer.existing or words(variable.name) in named
    )


def _held_elsewhere(
    snap: Snapshot, earlier: tuple[Variable, ...]
) -> dict[tuple[str, ...], Variable]:
    """The variables of the analysis that no earlier answer to this question made,
    by the words of their names: the first of each name."""
    mine = {variable.id for variable in earlier}
    held: dict[tuple[str, ...], Variable] = {}
    for variable in listed_variables(snap):
        if variable.id not in mine:
            held.setdefault(words(variable.name), variable)
    return held


def _fresh(
    known: Iterable[tuple[str, ...]], answer: IdentifyVulnerabilityVariablesAnswer
) -> tuple[NewVariable, ...]:
    """The variables the answer declares under words that no variable held or
    declared before carries, each set of words once."""
    seen = set(known)
    fresh: list[NewVariable] = []
    for item in answer.variables:
        if words(item.name) not in seen:
            seen.add(words(item.name))
            fresh.append(item)
    return tuple(fresh)


def _links(
    vulnerability: Vulnerability,
    earlier: tuple[Variable, ...],
    answer: IdentifyVulnerabilityVariablesAnswer,
    linked: tuple[str, ...],
    handles: list[str],
) -> tuple[str, ...]:
    """What the vulnerability is about: what it was, less the earlier variables,
    plus the existing variables, the `linked` ones (kept from an earlier answer or
    held under the words the reply names) and the new ones.

    The links are a set, so they come back each once and sorted with each run of
    digits read as a number. A new variable stands under a handle that `apply`
    swaps for the next free id, which is higher than every id held, so the order
    holds after the swap. When the set equals the one the vulnerability holds,
    the held tuple comes back as it is, in whatever order it stands, so the same
    set in another order is no edit.
    """
    gone = {variable.id for variable in earlier}
    named = set(
        merged(
            (linked for linked in vulnerability.about if linked not in gone),
            answer.existing,
            linked,
            handles,
        )
    )
    return (
        vulnerability.about
        if named == set(vulnerability.about)
        else tuple(sorted(named, key=_order))
    )


def _recited(
    snap: Snapshot, kept: tuple[Variable, ...], origin: tuple[ProvenanceRef, ...]
) -> tuple[Edit, ...]:
    """An edit for each kept variable and each of its domain claims that makes it
    rest on the new answer."""
    ids = {variable.id for variable in kept}
    claims = (c for c in snap.claims if c.subject in ids and c.attribute == "domain")
    return tuple(recited(record, origin) for record in (*kept, *claims))


def _reused(
    elsewhere: Mapping[tuple[str, ...], Variable],
    mine: set[tuple[str, ...]],
    answer: IdentifyVulnerabilityVariablesAnswer,
) -> tuple[Variable, ...]:
    """The variables that another vulnerability holds, which the reply names again
    by their words and this vulnerability does not hold yet, each once."""
    return tuple(
        elsewhere[key]
        for key in dict.fromkeys(words(item.name) for item in answer.variables)
        if key in elsewhere and key not in mine
    )


def variables_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyVulnerabilityVariablesAnswer
) -> CandidateDelta:
    """Each new variable comes with a domain claim, filed under a handle after
    the highest the reply declares. The vulnerability gains every variable the
    reply names.

    A question asked again can name a variable that an earlier answer to it made.
    That variable stays, with the domain it has, and rests on the new answer: a
    superseded answer leaves what it made unavailable. A variable the new answer
    leaves out ceases to be linked to the vulnerability.

    A reply can also declare a variable under the words of one that the answer to
    another vulnerability made. The question does not read those variables, so a
    sibling's answer does not reopen it, but the view lists them and the reply
    that declares one again links the held variable and makes no second one.

    `about` is a set. The edit stores it sorted and each id once, and no edit, so
    no new revision, comes when the reply names the set the vulnerability holds.
    """
    origin = provenance(snap, subject)
    vulnerability = _held(snap.vulnerabilities, subject.key)
    earlier = _made_before(snap, subject)
    kept = _kept(earlier, answer)
    mine = {words(v.name) for v in earlier}
    elsewhere = _held_elsewhere(snap, earlier)
    reused = _reused(elsewhere, mine, answer)
    fresh = _fresh((*mine, *elsewhere), answer)
    handles = [item.handle for item in fresh]
    claim_handles = next_handles(handles, len(handles))
    linked = (*(v.id for v in kept), *(v.id for v in reused))
    about = _links(vulnerability, earlier, answer, linked, handles)
    return CandidateDelta(
        new=added(_system_variable(item, origin) for item in fresh),
        claims=tuple(
            domain_claim(handle, item.handle, item.domain, item.spans, origin)
            for handle, item in zip(claim_handles, fresh, strict=True)
        ),
        edits=(
            *revision_of(vulnerability, (("about", about),)),
            *_recited(snap, kept, origin),
        ),
    )


def decomposition_consequence(
    snap: Snapshot, subject: Subject, answer: DecomposeVariablesAnswer
) -> CandidateDelta:
    """Each part is a variable of the system that no entity holds yet; the
    domains in the reply stay in the answer. The variable gains its parts.

    A question asked again can name a part that the variable has. The reply makes
    no second variable for it, and two parts of one reply that carry the same
    words are one part. The variable keeps every part it has, named again or
    not: a part never ceases to be a part, or it would turn into a variable the
    questions about a vulnerability list. Each rests on the new answer, as a
    variable of the variables action does, because a superseded answer leaves
    what it made unavailable, and the parts with it the variable.
    """
    origin = provenance(snap, subject)
    parent = _held(snap.variables, subject.key)
    held = tuple(v for v in snap.variables if v.id in parent.computed_from_variables)
    fresh = _unheld_parts(held, answer.parts)

    def build(part: Part) -> Variable:
        return Variable(
            id=part.handle,
            subject="system",
            name=part.name,
            computed_from_variables=(),
            basis="inference",
            derived_from=origin,
        )

    handles = [part.handle for part in fresh]
    parts = merged(parent.computed_from_variables, handles)
    return CandidateDelta(
        new=added(build(part) for part in fresh),
        edits=(
            *revision_of(parent, (("computed_from_variables", parts),)),
            *(recited(v, origin) for v in held),
        ),
    )


def _unheld_parts(
    held: tuple[Variable, ...], parts: tuple[Part, ...]
) -> tuple[Part, ...]:
    """The parts of a reply that the variable does not have under the same words,
    each set of words once."""
    seen = {words(v.name) for v in held}
    fresh: list[Part] = []
    for part in parts:
        if words(part.name) not in seen:
            seen.add(words(part.name))
            fresh.append(part)
    return tuple(fresh)


def hierarchy_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The check's findings, each citing the run that found it."""
    return CandidateDelta(findings=cited_by_run(check_variable_hierarchy(snap)))


# The actions.


DEFINE_SCOPE = ActionSpec(
    name="define_scope",
    title="Fix the purpose of the analysis and the boundary of the system",
    renamed_from=("P1",),
    step="define_purpose",
    family=FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(source=SOURCE, locator="p. 14, method overview"),
        Citation(source=SOURCE, locator="p. 17 and Fig. 2.4, system and boundary"),
        Citation(source=SOURCE, locator="p. 17, tip 4"),
    ),
    substitutions=(
        "The Handbook treats the purpose of the analysis and the system boundary "
        "in separate passages; one scope record holds both, and one question "
        "asks for both.",
    ),
    procedure=(
        "Read the use case and the supporting sources for what the system is "
        "meant to do and for whom.",
        "State the purpose of the analysis: the kinds of loss it guards "
        "against and the properties the system must keep.",
        "Name the system and list what lies inside its boundary: the parts "
        "that designers and operators can control.",
        "List the environment: what the system relies on or touches but "
        "nobody inside the boundary controls.",
        "List what the analysis leaves out, so a reader sees where the boundary stops.",
        "Cite the sentences that support each statement.",
    ),
    enumerate=scope_subjects,
    view=FAMILY,
    concepts=("scope", "purpose", "system_boundary", "environment"),
    allowed_extensions=(),
    question=template_path("define_scope"),
    answer=AnswerSchema(content=DefineScopeAnswer),
    consequence=scope_consequence,
    creates=("Scope",),
    revises=("Scope",),
    requires=(),
    gates=("check_risk_loss_tracing",),
    stop_when="The enumerator yields no new subject: the scope is answered "
    "against the current sources.",
)

IDENTIFY_STAKEHOLDERS = ActionSpec(
    name="identify_stakeholders",
    title="Name the stakeholders whose interests the system touches",
    renamed_from=("P2",),
    step="define_purpose",
    family=FAMILY,
    kind="judgement",
    label="transcription",
    sources=(Citation(source=SOURCE, locator="p. 16, step 1"),),
    substitutions=(),
    procedure=(
        "Read the use case and the scope for the people, teams and "
        "organisations that use, run, pay for or are affected by the system.",
        "Name each stakeholder once, in the words of the sources.",
        "Cite the sentences that mention each stakeholder; leave the citation "
        "empty only for a stakeholder you infer.",
        "Never answer with an empty list: a system has stakeholders. If the view "
        "names none, answer not_assessable and name in missing_input what is "
        "missing.",
    ),
    enumerate=stakeholder_subjects,
    view=FAMILY,
    concepts=("stakeholder", "scope"),
    allowed_extensions=("supporting_sources",),
    question=template_path("identify_stakeholders"),
    answer=AnswerSchema(content=IdentifyStakeholdersAnswer),
    consequence=stakeholders_consequence,
    creates=("Stakeholder",),
    revises=(),
    requires=("define_scope",),
    gates=("check_risk_loss_tracing",),
    stop_when="The enumerator yields no new subject: the current scope has its "
    "stakeholders.",
)

IDENTIFY_STAKEHOLDER_VALUES = ActionSpec(
    name="identify_stakeholder_values",
    title="State what one stakeholder values and wants from the system",
    renamed_from=("P3",),
    step="define_purpose",
    family=FAMILY,
    kind="judgement",
    label="transcription",
    sources=(Citation(source=SOURCE, locator="p. 16, step 2"),),
    substitutions=(),
    procedure=(
        "Read the stakeholder's name and the sentences that mention them.",
        "List what the stakeholder values: what they hold dear that the "
        "system could put at risk.",
        "List the goals the stakeholder wants the system to reach.",
        "Mark each item as a value or a goal and cite the sentences behind it.",
        "Never answer with an empty list: the stakeholder is in the analysis "
        "because something of value to them is at stake. If the view supports "
        "none, answer not_assessable and name in missing_input what is missing.",
    ),
    enumerate=value_subjects,
    view=FAMILY,
    concepts=("stakeholder", "value", "goal"),
    allowed_extensions=("supporting_sources",),
    question=template_path("identify_stakeholder_values"),
    answer=AnswerSchema(content=IdentifyStakeholderValuesAnswer),
    consequence=values_consequence,
    creates=("Value",),
    revises=(),
    requires=("identify_stakeholders",),
    gates=("check_risk_loss_tracing",),
    stop_when="The enumerator yields no new subject: every stakeholder has its values.",
)

DERIVE_LOSSES_FROM_VALUES = ActionSpec(
    name="derive_losses_from_values",
    title="Turn one value of a stakeholder into the losses that would break it",
    renamed_from=("P4",),
    step="define_purpose",
    family=FAMILY,
    kind="judgement",
    label="transcription",
    sources=(Citation(source=SOURCE, locator="p. 16, step 3"),),
    substitutions=(),
    procedure=(
        "Read the value and the stakeholder who holds it.",
        "State each way the value could be lost as one loss: something the "
        "stakeholder cares about that the system could destroy or deny.",
        "Phrase each loss as an outcome, not as a cause or a component fault.",
        "If no loss follows from the value, say so and give the reason instead "
        "of inventing one.",
        "Never answer with an empty list: give each loss, or answer "
        "not_applicable with the reason.",
    ),
    enumerate=loss_subjects,
    view=FAMILY,
    concepts=("value", "loss"),
    allowed_extensions=("supporting_sources",),
    question=template_path("derive_losses_from_values"),
    answer=AnswerSchema(content=DeriveLossesFromValuesAnswer),
    not_applicable=True,
    consequence=losses_consequence,
    creates=("Loss",),
    revises=(),
    requires=("identify_stakeholder_values",),
    gates=("check_risk_loss_tracing",),
    stop_when="The enumerator yields no new subject: every value has its losses "
    "or a reason for none.",
)

RELATE_RISKS_TO_LOSSES = ActionSpec(
    name="relate_risks_to_losses",
    title="Relate one risk card to the losses it expresses",
    renamed_from=("P5",),
    step="define_purpose",
    family=FAMILY,
    kind="judgement",
    label="ours",
    sources=(),
    substitutions=(),
    procedure=(
        "Read the risk card and the scope.",
        "List the existing losses the risk could lead to.",
        "If no existing loss fits, state a new loss for the risk.",
        "If the risk leads to no loss, say why: it lies outside the boundary, "
        "it does not apply to this system, or the sources leave it unresolved.",
        "Cite the sentences that support the link.",
    ),
    enumerate=risk_subjects,
    view=FAMILY,
    concepts=("risk_card", "loss", "scope", "risk_disposition"),
    allowed_extensions=("supporting_sources",),
    question=template_path("relate_risks_to_losses"),
    answer=AnswerSchema(content=RelateRisksToLossesAnswer),
    consequence=risks_consequence,
    creates=("Loss", "RiskDisposition"),
    revises=("Loss",),
    requires=("define_scope", "derive_losses_from_values"),
    gates=("check_risk_loss_tracing",),
    stop_when="The enumerator yields no new subject: every input risk has a "
    "disposition.",
)

CHECK_RISK_LOSS_TRACING = ActionSpec(
    name="check_risk_loss_tracing",
    title="Check that every input risk has a settled disposition and every loss "
    "traces to a value or a risk",
    renamed_from=("P6",),
    step="define_purpose",
    family=None,
    kind="deterministic",
    label="ours",
    sources=(),
    substitutions=(),
    procedure=(
        "Collect the dispositions that settle a risk: expressed, outside the "
        "boundary or not applicable.",
        "Raise one finding for each input risk with no settled disposition, "
        "whether or not a loss names it.",
        "Raise one finding for each loss that names no value and no risk.",
    ),
    enumerate=tracing_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=tracing_consequence,
    creates=("Finding",),
    revises=(),
    requires=("derive_losses_from_values", "relate_risks_to_losses"),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current risks, losses and dispositions.",
)

IDENTIFY_VULNERABILITIES = ActionSpec(
    name="identify_vulnerabilities",
    title="State the vulnerabilities that lead to one loss",
    renamed_from=("P7",),
    step="define_purpose",
    family=VULNERABILITY_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(Citation(source=SOURCE, locator="pp. 17-19, vulnerabilities"),),
    substitutions=(),
    procedure=(
        "Read the loss and the values and risk cards it comes from.",
        "State each condition of the system that, together with the worst-case "
        "conditions in the environment, leads to the loss.",
        "Write each vulnerability as the system, the condition and the losses "
        "it leads to.",
        "List every loss the vulnerability can lead to, not only the loss the "
        "question names.",
        "Describe a state of the system, not a cause or a component fault.",
        "Never answer with an empty list: every loss arises from at least one "
        "vulnerability. If the view supports none, answer not_assessable and "
        "name in missing_input what is missing.",
    ),
    enumerate=vulnerability_subjects,
    view=VULNERABILITY_FAMILY,
    concepts=("loss", "vulnerability", "system_boundary", "environment"),
    allowed_extensions=("risk_cards",),
    question=template_path("identify_vulnerabilities"),
    answer=AnswerSchema(content=IdentifyVulnerabilitiesAnswer),
    consequence=vulnerabilities_consequence,
    creates=("Vulnerability",),
    revises=(),
    requires=("derive_losses_from_values", "relate_risks_to_losses"),
    gates=(),
    stop_when="The enumerator yields no new subject: every loss has its "
    "vulnerabilities.",
)

REVIEW_VULNERABILITY_WORDING = ActionSpec(
    name="review_vulnerability_wording",
    title="Review one vulnerability against one wording tip",
    renamed_from=("P8",),
    step="define_purpose",
    family=VULNERABILITY_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(Citation(source=SOURCE, locator="p. 20, wording tips"),),
    substitutions=(
        "The Handbook gives its wording tips as advice to the analyst; this "
        "action asks each tip as a separate judgement, one question for each "
        "vulnerability and tip.",
        "The Handbook advises 7 to 10 vulnerabilities; a count outside that "
        "range raises a review finding and stops nothing.",
    ),
    procedure=(
        "Read the vulnerability in the subject record and the wording tip that the "
        "question states in full above the reply fields. The Handbook text is not "
        "part of the view, and you need none: the question holds the tip.",
        "Judge whether the wording meets the tip.",
        "If it does, answer that the wording is adequate and give no rewrite.",
        "If it does not, name each problem you find.",
        "Give a rewrite of the system and the condition that meets the tip "
        "and keeps the meaning.",
    ),
    enumerate=wording_subjects,
    view=VULNERABILITY_FAMILY,
    concepts=("vulnerability", "wording_criterion"),
    allowed_extensions=("risk_cards",),
    question=template_path("review_vulnerability_wording"),
    answer=AnswerSchema(content=ReviewVulnerabilityWordingAnswer),
    consequence=wording_consequence,
    creates=("Finding",),
    revises=("Vulnerability",),
    requires=("identify_vulnerabilities",),
    gates=(),
    stop_when="The enumerator yields no new subject: every vulnerability is "
    "reviewed against every wording tip.",
    dedupes=False,
)

DERIVE_SYSTEM_CONSTRAINTS = ActionSpec(
    name="derive_system_constraints",
    title="Write the constraint of one form for one vulnerability",
    renamed_from=("P9",),
    step="define_purpose",
    family=VULNERABILITY_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(Citation(source=SOURCE, locator="pp. 20-21, system constraints"),),
    substitutions=(),
    procedure=(
        "Read the vulnerability and the form the question names.",
        "For the preventing form, invert the vulnerability: state what the "
        "system must do, or never do, so that the vulnerability does not arise.",
        "For the detecting and minimising form, write: if the vulnerability "
        "occurs, then state what must be done to prevent or minimise a loss.",
        "Write one statement and nothing else.",
    ),
    enumerate=constraint_subjects,
    view=VULNERABILITY_FAMILY,
    concepts=("vulnerability", "system_constraint"),
    allowed_extensions=("risk_cards",),
    question=template_path("derive_system_constraints"),
    answer=AnswerSchema(content=DeriveSystemConstraintsAnswer),
    consequence=constraint_consequence,
    creates=("SystemConstraint",),
    revises=("SystemConstraint",),
    requires=("identify_vulnerabilities", "review_vulnerability_wording"),
    gates=(),
    stop_when="The enumerator yields no new subject: every vulnerability has a "
    "constraint of each form.",
)

IDENTIFY_SYSTEM_FUNCTIONS = ActionSpec(
    name="identify_system_functions",
    title="State the functions the system must achieve",
    renamed_from=("P10",),
    step="define_purpose",
    family=FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(source=THESIS, locator="section 4.5, the set of system functions"),
    ),
    substitutions=(
        "The thesis takes the set of system functions as given; this action "
        "asks for the set from the scope and the goals of the stakeholders.",
    ),
    procedure=(
        "Read the scope, or the goal the question names.",
        "State each function the system as a whole must achieve, including "
        "each delegation of a task to the system that it must preserve.",
        "Name the goals each function serves.",
        "Leave out how any part of the system performs the function.",
        "For the scope, never answer with an empty list: the system must "
        "achieve at least one function. If the view supports none, answer "
        "not_assessable and name in missing_input what is missing.",
    ),
    enumerate=function_subjects,
    view=FAMILY,
    concepts=("scope", "goal", "system_function", "delegation"),
    allowed_extensions=("supporting_sources",),
    question=template_path("identify_system_functions"),
    answer=AnswerSchema(content=IdentifySystemFunctionsAnswer),
    consequence=functions_consequence,
    creates=("SystemFunction",),
    revises=(),
    requires=("define_scope", "identify_stakeholder_values"),
    gates=("check_risk_loss_tracing",),
    stop_when="The enumerator yields no new subject: the scope and every goal "
    "have their functions.",
)

IDENTIFY_VULNERABILITY_VARIABLES = ActionSpec(
    name=VARIABLES_ACTION,
    title="Name the system states that bear on one vulnerability and its constraints",
    renamed_from=("P11",),
    step="define_purpose",
    family=VARIABLE_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(source=THESIS, locator="section 3.2, Table 5"),
        Citation(source=THESIS, locator="section 4.1, properties 5 and 6"),
    ),
    substitutions=(
        "The thesis states the properties a set of variables must have; this "
        "action asks which system states each constraint depends on and "
        "proposes the values each may take, and it does not check those "
        "properties.",
    ),
    procedure=(
        "Read the vulnerability and its constraints.",
        "List the states of the system that someone must know or control to "
        "enforce each constraint.",
        'For a constraint of the form "If ... occurs, then ...", list the '
        "states that show whether the condition occurs and the states the "
        "measures act on, not detection, prevention or flagging, which are "
        "beliefs and control actions.",
        "Reuse a variable the analysis already holds when it names the same "
        "state, and list it under the existing variables.",
        "Declare each new variable under a handle, with a name that states "
        "what is true of the system.",
        "List the values each new variable may take.",
        "Cite the sentences that mention the state.",
    ),
    enumerate=variable_subjects,
    view=VARIABLE_FAMILY,
    concepts=("vulnerability", "system_constraint", "variable", "domain"),
    allowed_extensions=(),
    question=template_path("identify_vulnerability_variables"),
    answer=AnswerSchema(content=IdentifyVulnerabilityVariablesAnswer),
    consequence=variables_consequence,
    creates=("Variable", "Claim"),
    revises=("Vulnerability", "Variable", "Claim"),
    requires=("derive_system_constraints",),
    gates=("check_variable_hierarchy",),
    stop_when="The enumerator yields no new subject: every vulnerability with "
    "constraints has its variables.",
)

DECOMPOSE_VARIABLES = ActionSpec(
    name="decompose_variables",
    title="Say what one variable is a function of",
    renamed_from=("P12",),
    step="define_purpose",
    family=VARIABLE_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=THESIS,
            locator="section 3.2, process functions that govern the "
            "relationships between variables",
        ),
    ),
    substitutions=(
        "The thesis gives the functions that relate variables as part of its "
        "model; this action asks what a variable is a function of, one level "
        "deep, and records the names of the parts only.",
    ),
    procedure=(
        "Read the variable, the parts it already has and the sentences that "
        "mention it.",
        "Ask what the variable is a function of: which other states fix its value.",
        "If someone can observe or control the variable directly, say so and "
        "list no parts.",
        "Otherwise name each part the view lists again, and declare each other "
        "part under a handle, with a name and the values it may take.",
        "Stop at one level: do not decompose a part.",
    ),
    enumerate=decomposition_subjects,
    view=VARIABLE_FAMILY,
    concepts=("variable", "decomposition", "domain"),
    allowed_extensions=(),
    question=template_path("decompose_variables"),
    answer=AnswerSchema(content=DecomposeVariablesAnswer),
    consequence=decomposition_consequence,
    creates=("Variable",),
    revises=("Variable",),
    requires=("identify_vulnerability_variables",),
    gates=("check_variable_hierarchy",),
    stop_when="The enumerator yields no new subject: every variable that is no "
    "part is decomposed or marked observable.",
)

CHECK_VARIABLE_HIERARCHY = ActionSpec(
    name="check_variable_hierarchy",
    title="Check the depth and the domain size of the variable hierarchy",
    renamed_from=("P13",),
    step="define_purpose",
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(
        Citation(source=THESIS, locator="section 3.2, variables and their domains"),
    ),
    substitutions=(
        "The depth cap of one level and the domain size of 2 to 4 values are "
        "limits of this method, not of the thesis.",
    ),
    procedure=(
        "Collect the variables and the parts each one is computed from.",
        "Raise one finding for each variable whose decomposition runs deeper "
        "than one level.",
        "Collect the values that the domain claims of each variable assert.",
        "Raise one finding for each variable whose domain has fewer than two "
        "or more than four values.",
        "Raise one finding for each vulnerability that no variable is about.",
    ),
    enumerate=hierarchy_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=hierarchy_consequence,
    creates=("Finding",),
    revises=(),
    requires=("identify_vulnerability_variables", "decompose_variables"),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current variables and domain claims.",
)

DEFINE_PURPOSE_SPECS: tuple[ActionSpec, ...] = (
    DEFINE_SCOPE,
    IDENTIFY_STAKEHOLDERS,
    IDENTIFY_STAKEHOLDER_VALUES,
    DERIVE_LOSSES_FROM_VALUES,
    RELATE_RISKS_TO_LOSSES,
    CHECK_RISK_LOSS_TRACING,
    IDENTIFY_VULNERABILITIES,
    REVIEW_VULNERABILITY_WORDING,
    DERIVE_SYSTEM_CONSTRAINTS,
    IDENTIFY_SYSTEM_FUNCTIONS,
    IDENTIFY_VULNERABILITY_VARIABLES,
    DECOMPOSE_VARIABLES,
    CHECK_VARIABLE_HIERARCHY,
)
