"""The define_purpose actions: scope, stakeholders, values, losses and risks.

Each action is one `ActionSpec`: its data, an enumerator that yields the
questions it asks and a consequence that turns a reply into a delta. A
consequence numbers the records it creates `n1`, `n2`, ... and cites the answer
or run that produced them under the reserved ref `n0`; `apply` allocates the
canonical ids and swaps them in.
"""

import re
from collections.abc import Callable, Iterable
from typing import Literal, Self

from pydantic import BaseModel, model_validator

from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.logic.checks import check_risk_loss_tracing
from asago_stpa.logic.judgements import canonical
from asago_stpa.method.replies import AnswerSchema, Handle, HandleOr
from asago_stpa.method.spec import ActionSpec, Citation, Subject, sha256_json
from asago_stpa.model.base import (
    EvidenceRef,
    Frozen,
    LossId,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SpanId,
)
from asago_stpa.model.inputs import SourceDocument
from asago_stpa.model.purpose import Loss, RiskDisposition, Scope, Stakeholder, Value
from asago_stpa.model.snapshot import Snapshot, find

SOURCE = "STPA Handbook"
FAMILY = "define_purpose"
# The scope tag of the question about one risk card.
RISK_SCOPE = "risks"
TRACING_KEY = "risks_and_losses"

# A consequence cannot know the id `apply` gives the answer or the run, so it
# cites either under `n0`. That is no handle (`n1`, `n2`, ...), so it never
# clashes with the handle of a new record.
PENDING = "n0"
ANSWER_REF = ProvenanceRef(kind="answer", ref=PENDING, rev=0)
RUN_REF = ProvenanceRef(kind="deterministic", ref=PENDING, rev=0)

_HANDLE = re.compile(r"n[1-9][0-9]*")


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


class StakeholderItem(Frozen):
    name: str
    spans: tuple[SpanId, ...]


class IdentifyStakeholdersAnswer(Frozen):
    kind: Literal["answer"]
    stakeholders: tuple[StakeholderItem, ...]


class ValueItem(Frozen):
    statement: str
    kind: Literal["value", "goal"]
    spans: tuple[SpanId, ...]


class IdentifyStakeholderValuesAnswer(Frozen):
    kind: Literal["answer"]
    values: tuple[ValueItem, ...]


class LossItem(Frozen):
    statement: str


class DeriveLossesFromValuesAnswer(Frozen):
    kind: Literal["answer"]
    losses: tuple[LossItem, ...]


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
    declared = [loss.handle for loss in answer.new_losses]
    named = [item for item in answer.losses if _HANDLE.fullmatch(item)]
    if len(set(declared)) != len(declared):
        return "new_losses declares one handle twice"
    if set(declared) != set(named):
        return "losses must name each new loss by its handle, and no other handle"
    return None


def _status_problem(answer: RelateRisksToLossesAnswer) -> str | None:
    if answer.status == "expressed" and not answer.losses:
        return "an expressed risk needs at least one loss"
    if answer.status != "expressed" and answer.losses:
        return f"a risk that is {answer.status} names no loss"
    return None


# Enumerators.


def _documents(snap: Snapshot) -> tuple[SourceDocument, ...]:
    return (snap.input.use_case, *snap.input.supporting_sources)


def _collection(name: str, items: Iterable[BaseModel]) -> tuple[str, str]:
    """A named collection and the digest of its items, so a change reopens
    every question that read it."""
    return (name, sha256_json([item.model_dump(mode="json") for item in items]))


def _deps(
    snap: Snapshot,
    records: Iterable[Record],
    collections: tuple[tuple[str, str], ...] = (),
) -> QuestionDeps:
    return QuestionDeps(
        records=tuple((record.id, record.rev) for record in records),
        collections=collections,
        sources=tuple((document.id, document.digest) for document in _documents(snap)),
    )


def _per_record(snap: Snapshot, records: Iterable[Record]) -> tuple[Subject, ...]:
    return tuple(
        Subject(key=record.id, subjects=(record.id,), deps=_deps(snap, (record,)))
        for record in records
    )


def scope_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject: the source documents, keyed by the use case."""
    deps = _deps(snap, (), (_collection("spans", snap.spans),))
    return (
        Subject(
            key=snap.input.use_case.id,
            subjects=tuple(document.id for document in _documents(snap)),
            deps=deps,
        ),
    )


def stakeholder_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject: the latest scope, once there is one."""
    return _per_record(snap, snap.scopes[-1:])


def value_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per stakeholder."""
    return _per_record(snap, snap.stakeholders)


def loss_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per value."""
    return _per_record(snap, snap.values)


def risk_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per input risk, in the order of the cards.

    The question reads the latest scope, the losses held and the card itself.
    """
    losses = _collection("losses", snap.losses)
    return tuple(
        Subject(
            key=risk.risk_id,
            scope=RISK_SCOPE,
            subjects=(risk.risk_id,),
            deps=_deps(
                snap, snap.scopes[-1:], (losses, _collection("risk_card", (risk,)))
            ),
        )
        for risk in snap.input.risks
    )


def tracing_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject over every risk and loss; it runs again when a risk, a loss
    or a disposition changes."""
    held = (*snap.losses, *snap.risk_dispositions)
    collections = (
        _collection("risks", snap.input.risks),
        _collection("losses", snap.losses),
        _collection("risk_dispositions", snap.risk_dispositions),
    )
    deps = QuestionDeps(
        records=tuple((record.id, record.rev) for record in held),
        collections=collections,
    )
    subjects = (
        *(risk.risk_id for risk in snap.input.risks),
        *(loss.id for loss in snap.losses),
    )
    return (Subject(key=TRACING_KEY, subjects=subjects, deps=deps),)


# Consequences.


def _read(snap: Snapshot, item_id: str) -> ProvenanceRef:
    """The provenance of reading one element: a record at its revision, else
    an input document or risk."""
    record = find(snap, item_id)
    if record is None:
        return ProvenanceRef(kind="input", ref=item_id, rev=0)
    return ProvenanceRef(kind="record", ref=item_id, rev=record.rev)


def _provenance(snap: Snapshot, subject: Subject) -> tuple[ProvenanceRef, ...]:
    """The answer, then everything the subject concerns."""
    return (ANSWER_REF, *(_read(snap, item) for item in subject.subjects))


def _evidence(spans: Iterable[str]) -> tuple[EvidenceRef, ...]:
    return tuple(EvidenceRef(kind="span", ref=span) for span in spans)


def _added(records: Iterable[Record]) -> tuple[NewRecord, ...]:
    return tuple(NewRecord(handle=record.id, record=record) for record in records)


def _numbered[T](
    items: Iterable[T], build: Callable[[str, T], Record]
) -> tuple[NewRecord, ...]:
    """The records `build` makes for `items`, under the handles `n1`, `n2`, ..."""
    return _added(build(f"n{position}", item) for position, item in enumerate(items, 1))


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
        evidence=_evidence(answer.spans),
        derived_from=_provenance(snap, subject),
    )
    return CandidateDelta(new=_added((scope,)))


def stakeholders_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyStakeholdersAnswer
) -> CandidateDelta:
    """A stakeholder that cites spans rests on the sources; one that cites none
    is the model's inference."""
    origin = _provenance(snap, subject)

    def build(handle: str, item: StakeholderItem) -> Record:
        return Stakeholder(
            id=handle,
            name=item.name,
            values=(),
            basis="source" if item.spans else "inference",
            evidence=_evidence(item.spans),
            derived_from=origin,
        )

    return CandidateDelta(new=_numbered(answer.stakeholders, build))


def values_consequence(
    snap: Snapshot, subject: Subject, answer: IdentifyStakeholderValuesAnswer
) -> CandidateDelta:
    """The values belong to the stakeholder the question was about. A value
    holds no evidence, so its spans stay in the answer."""
    origin = _provenance(snap, subject)

    def build(handle: str, item: ValueItem) -> Record:
        return Value(
            id=handle,
            stakeholder=subject.key,
            statement=item.statement,
            kind=item.kind,
            derived_from=origin,
        )

    return CandidateDelta(new=_numbered(answer.values, build))


def losses_consequence(
    snap: Snapshot, subject: Subject, answer: DeriveLossesFromValuesAnswer
) -> CandidateDelta:
    origin = _provenance(snap, subject)

    def build(handle: str, item: LossItem) -> Record:
        return Loss(
            id=handle,
            statement=item.statement,
            from_values=subject.subjects,
            from_risks=(),
            derived_from=origin,
        )

    return CandidateDelta(new=_numbered(answer.losses, build))


def _disposition_handle(new_losses: Iterable[NewLoss]) -> str:
    """A handle the reply's own new losses do not use."""
    numbers = (int(loss.handle[1:]) for loss in new_losses)
    return f"n{max(numbers, default=0) + 1}"


def _link_edits(
    snap: Snapshot, answer: RelateRisksToLossesAnswer, risk: str
) -> tuple[Edit, ...]:
    """A held loss the reply names gains the risk in `from_risks`."""
    return tuple(
        Edit(
            id=loss.id,
            rev=loss.rev,
            fields=(("from_risks", canonical([*loss.from_risks, risk])),),
        )
        for loss in snap.losses
        if loss.id in answer.losses and risk not in loss.from_risks
    )


def risks_consequence(
    snap: Snapshot, subject: Subject, answer: RelateRisksToLossesAnswer
) -> CandidateDelta:
    risk = subject.key
    origin = _provenance(snap, subject)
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
        evidence=_evidence(answer.spans),
        derived_from=origin,
    )
    return CandidateDelta(
        new=_added((*losses, disposition)), edits=_link_edits(snap, answer, risk)
    )


def tracing_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The check's findings, each citing the run that found it."""
    return CandidateDelta(
        findings=tuple(
            finding.model_copy(update={"derived_from": (RUN_REF,)})
            for finding in check_risk_loss_tracing(snap)
        )
    )


# The actions.


def _template(name: str) -> str:
    return f"prompts/templates/questions/{name}.j2"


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
    allowed_extensions=("supporting_sources",),
    question=_template("define_scope"),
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
    ),
    enumerate=stakeholder_subjects,
    view=FAMILY,
    concepts=("stakeholder", "scope"),
    allowed_extensions=("supporting_sources",),
    question=_template("identify_stakeholders"),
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
    ),
    enumerate=value_subjects,
    view=FAMILY,
    concepts=("stakeholder", "value", "goal"),
    allowed_extensions=("supporting_sources",),
    question=_template("identify_stakeholder_values"),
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
    ),
    enumerate=loss_subjects,
    view=FAMILY,
    concepts=("value", "loss"),
    allowed_extensions=("supporting_sources",),
    question=_template("derive_losses_from_values"),
    answer=AnswerSchema(content=DeriveLossesFromValuesAnswer),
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
    question=_template("relate_risks_to_losses"),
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
    title="Check that every input risk traces to a loss or a settled disposition",
    renamed_from=("P6",),
    step="define_purpose",
    family=None,
    kind="deterministic",
    label="ours",
    sources=(),
    substitutions=(),
    procedure=(
        "Collect the losses and the risks each one names.",
        "Collect the dispositions that settle a risk: expressed, outside the "
        "boundary or not applicable.",
        "Raise one finding for each input risk that no loss names and no "
        "settled disposition covers.",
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

DEFINE_PURPOSE_SPECS: tuple[ActionSpec, ...] = (
    DEFINE_SCOPE,
    IDENTIFY_STAKEHOLDERS,
    IDENTIFY_STAKEHOLDER_VALUES,
    DERIVE_LOSSES_FROM_VALUES,
    RELATE_RISKS_TO_LOSSES,
    CHECK_RISK_LOSS_TRACING,
)
