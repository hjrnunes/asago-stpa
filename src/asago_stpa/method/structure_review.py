"""The control-structure actions that assess and review the structure: the four
conditions of each control loop, the enforcement of each system constraint, the
places where parts of the structure can work against each other, the structural
check, the review against the Handbook's tips and the revisions the review asks
for.

Each action is one `ActionSpec`, built as in the structure_sources module. A
consequence numbers the records it creates `n1`, `n2`, ... and cites the answer
or run that produced them under the reserved ref `n0`; `apply` allocates the
canonical ids. A finding takes a handle that no record of the same delta holds.

The review does not edit the structure. Its answer holds the edits it asks for,
as element, field and value, and its delta holds only the notes it raises as
findings. `apply_structure_revisions` reads the latest review answer and turns
each edit into a new revision of the record, at the revision the review read.
An edit already in effect changes nothing. A record that moved on since the
review, or no longer exists, blocks the edit with a finding.

A finding that a reply raises reads what its question read, so it goes stale when
the question does. The finding of a blocked edit reads the record the edit names,
or the table that would hold it. Each reads only ids that the snapshot holds,
because `apply` renames the handle of a finding but no id inside its dependencies.

No change names an answer, so a newer review answer cannot stale what an older
one raised through the records. Each note and each blocked edit therefore also
reads a collection of its own. The delta of the review and of its revisions names
the collections of the open findings that the latest answer no longer gives, and
those findings go stale.
"""

import json
from collections.abc import Callable, Iterable
from typing import Literal, NamedTuple, Self

from pydantic import ValidationError, model_validator

from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.logic.checks import SEVERITIES, check_structure, table_read
from asago_stpa.logic.coordination import (
    CoordinationSubject,
    coordination_subjects,
    effect_pairs,
    effect_pairs_of,
)
from asago_stpa.logic.ledger_state import Change
from asago_stpa.method.common import (
    RUN_REF,
    added,
    also_reading,
    cited_by_run,
    collection,
    deps,
    evidence,
    numbered,
    provenance,
    require_once,
    revision_of,
    structure_variables,
    template_path,
)
from asago_stpa.method.replies import AnswerSchema
from asago_stpa.method.spec import ActionSpec, Citation, Subject, sha256_json
from asago_stpa.method.structure_sources import Text
from asago_stpa.model.base import (
    CAId,
    ElementRef,
    Frozen,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SpanId,
    deps_digest,
)
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.ledger import Answer, DeterministicRun
from asago_stpa.model.purpose import Vulnerability
from asago_stpa.model.snapshot import TABLES, Snapshot, find, get
from asago_stpa.model.structure import (
    ConstraintActionAssessment,
    ControlAction,
    ControlFlow,
    CoordinationAssessment,
    Entity,
    LoopConditionAssessment,
    Responsibility,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
)

SOURCE = "STPA Handbook"
FLEMING = "Fleming thesis"
SILAWI = "Silawi et al. 2024"
STEP = "model_control_structure"
LOOP_FAMILY = "assess_loop_conditions"
COORDINATION_FAMILY = "assess_coordination"
ENUMERATION_ACTION = "enumerate_coordination_subjects"
REVIEW_FAMILY = "review_control_structure"
REVIEW_ACTION = "review_control_structure"
REVISIONS_ACTION = "apply_structure_revisions"
REVIEW_TIPS = "p. 34, tips for reviewing a control structure"

# The keys of the questions that cover the whole structure.
COORDINATION_KEY = "coordination"
STRUCTURE_KEY = "control_structure"
REVISIONS_KEY = "structure_revisions"

# The collections that the findings of a review read besides the tables: one for
# each note and one for each edit that cannot apply. No table has these names.
NOTE_READ = "review_note:"
EDIT_READ = "review_edit:"
NOTE_RULE = "structure.review_note"
BLOCKED_RULE = "structure.dangling_reference"

# The most answers that ask for edits the review of the structure takes. The edits
# apply once, and the questions that read the records they edit ask again once.
# The review itself does not: it reads no record from the answer on, so the edits
# that come from it leave it answered.
MAX_REVIEW_ROUNDS = 1
# What a review that has had its rounds reads of each table, in place of the
# digest of it.
SETTLED_READ = "settled"

# The records a review may revise.
REVISABLE = (
    Entity,
    Responsibility,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
    ControlAction,
    ControlFlow,
)

LoopCondition = Literal["goal", "action", "model", "observability"]
Tip = Literal[
    "functional_labels",
    "no_vague_labels",
    "every_process_controlled",
    "no_conflicts_or_gaps",
    "needed_actions_and_feedback",
]
# The text fields of the revisable records, each named once.
EditableField = Literal["name", "statement", "share", "label", "recipient"]


# Answers.


class ConditionReading(Frozen):
    """What the analysis shows about one condition of the loop.

    A satisfied condition names the elements that satisfy it; any other
    reading names none.
    """

    condition: LoopCondition
    status: Literal["satisfied", "not_satisfied", "not_assessable"]
    satisfied_by: tuple[ElementRef, ...]
    spans: tuple[SpanId, ...] = ()

    @model_validator(mode="after")
    def _names_what_satisfies(self) -> Self:
        if (self.status == "satisfied") != bool(self.satisfied_by):
            raise ValueError(
                "only a satisfied condition names the elements that satisfy it"
            )
        return self


class AssessLoopConditionsAnswer(Frozen):
    """The conditions assessed for the loop of one variable, each at most once."""

    kind: Literal["answer"]
    conditions: tuple[ConditionReading, ...]

    @model_validator(mode="after")
    def _conditions_are_distinct(self) -> Self:
        require_once((c.condition for c in self.conditions), "a condition is read")
        return self


class AssessConstraintEnforcementAnswer(Frozen):
    """Whether a control action enforces one system constraint.

    An enforced constraint names the actions that enforce it; any other status
    names none.
    """

    kind: Literal["answer"]
    status: Literal["enforced", "no_action", "not_assessable"]
    actions: tuple[CAId, ...]
    reason: Text
    spans: tuple[SpanId, ...] = ()

    @model_validator(mode="after")
    def _names_the_enforcing_actions(self) -> Self:
        if (self.status == "enforced") != bool(self.actions):
            raise ValueError(
                "only an enforced constraint names the actions that enforce it"
            )
        return self


class AssessCoordinationAnswer(Frozen):
    kind: Literal["answer"]
    answer: Literal["consistent", "inconsistent", "not_assessable"]
    reason: Text
    spans: tuple[SpanId, ...] = ()


class StructureEdit(Frozen):
    """One field of one record of the structure, set to a new value."""

    element: ElementRef
    field: EditableField
    value: Text


class TipReading(Frozen):
    """The verdict on one tip, the edits that mend it and the note on it."""

    tip: Tip
    ok: bool
    edits: tuple[StructureEdit, ...]
    note: str = ""

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        if self.ok and self.edits:
            raise ValueError("an ok tip makes no edit")
        if not self.ok and not (self.edits or self.note.strip()):
            raise ValueError("a tip that is not ok names an edit or a note")
        return self


class ReviewControlStructureAnswer(Frozen):
    """The verdict on each tip. An element is edited at most once."""

    kind: Literal["answer"]
    tips: tuple[TipReading, ...]

    @model_validator(mode="after")
    def _tips_and_elements_are_distinct(self) -> Self:
        require_once((t.tip for t in self.tips), "a tip is read")
        edits = (e.element for t in self.tips for e in t.edits)
        require_once(edits, "an element is edited")
        return self


REVIEW_ANSWER = AnswerSchema(content=ReviewControlStructureAnswer)


# Subjects.


def _asked(
    snap: Snapshot,
    records: Iterable[Record],
    reads: tuple[tuple[str, str], ...],
    claims: Callable[[Record], Iterable[str]] = lambda _: (),
    shared: Iterable[Record] = (),
) -> tuple[Subject, ...]:
    """One subject per record, keyed by its id; each also reads `reads` and the
    claims `claims` names for the record, and the records of `shared` at their
    revisions."""
    held = tuple(shared)
    return tuple(
        Subject(
            key=r.id, subjects=(r.id,), deps=deps(snap, (r, *held), reads, claims(r))
        )
        for r in records
    )


# The tables a review may revise.
_REVISED = (
    "entities",
    "responsibilities",
    "allocations",
    "responsibility_constraints",
    "control_actions",
    "control_flows",
)


def _structure_records(snap: Snapshot) -> tuple[Record, ...]:
    """The records a review may revise."""
    return tuple(r for table in _REVISED for r in getattr(snap, table))


# The tables of the control structure that the reviewer sees, in the order it
# sees them. The review reads the variables it may not revise, because a note
# about them is wrong once any of them moves. It sees no belief and no
# information: the beliefs come after the review, so a table that they make would
# reopen it. It also reads the system constraints, which the purpose made before
# the structure, and shows the sentences that its records cite.
REVIEWED = (
    "entities",
    "responsibilities",
    "allocations",
    "responsibility_constraints",
    "variables",
    "control_actions",
    "control_flows",
)


def _shown_read(snap: Snapshot, table: str) -> tuple[str, str]:
    """The table as one collection. The variables are those of the structure: a
    context variable of a later step does not reopen the review."""
    if table == "variables":
        return collection(table, structure_variables(snap))
    return collection(table, getattr(snap, table))


def _shown_reads(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    """The tables the reviewer sees and may not revise, each as one collection.
    A clash of claims about one record of them does not hold the review back,
    because the review cannot mend what the claims are about."""
    return (
        *(_shown_read(snap, table) for table in REVIEWED if table not in _REVISED),
        collection("system_constraints", snap.system_constraints),
    )


# The tables a run writes to. A check that read them would run again after every
# run, so the check of the structure leaves them out.
_WRITTEN_BY_RUNS = frozenset({"findings", "answers", "deterministic_runs"})


def _structure_reads(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    """The tables of the structure and the assessments of it, then every other
    table a run does not write, each as one collection. A reference that dangles
    sits in a record of any of them and may name an id of any of them, and a
    finding of the check goes stale when a record of one of them changes."""
    structure = (
        "entities",
        "responsibilities",
        "allocations",
        "responsibility_constraints",
        "variables",
        "beliefs",
        "control_actions",
        "control_flows",
        "information_items",
        "information_flows",
        "belief_updates",
        "loop_assessments",
        "constraint_assessments",
        "coordination_assessments",
    )
    others = (
        name
        for name, _ in TABLES
        if name not in structure and name not in _WRITTEN_BY_RUNS
    )
    return tuple(
        collection(name, getattr(snap, name)) for name in (*structure, *others)
    )


def _vulnerability_variables(snap: Snapshot) -> tuple[Record, ...]:
    """The variables that a vulnerability names, in variable order."""
    named = {item for v in snap.vulnerabilities for item in v.about}
    return tuple(v for v in snap.variables if v.id in named)


def _holders(snap: Snapshot) -> tuple[Record, ...]:
    """The entities that hold a responsibility, which a view shows by name."""
    held = {allocation.holder for allocation in snap.allocations}
    return tuple(e for e in snap.entities if e.id in held)


def _domains_prevented(
    snap: Snapshot, vulnerabilities: Iterable[str]
) -> tuple[str, ...]:
    """The `<variable>|domain` pair of each variable the vulnerabilities are
    about, which the view of a constraint shows with its values."""
    named = set(vulnerabilities)
    return tuple(
        f"{variable}|domain"
        for v in snap.vulnerabilities
        if v.id in named
        for variable in v.about
    )


def loop_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per variable that a vulnerability is about. It reads the
    vulnerabilities, the responsibilities that trace to the constraints that
    prevent them, with their holders, and the actions, flows, beliefs and
    belief updates of the loop, and the domain claim of the variable, so a change
    to any of them reopens it."""
    reads = (
        collection("vulnerabilities", snap.vulnerabilities),
        collection("system_constraints", snap.system_constraints),
        collection("responsibilities", snap.responsibilities),
        collection("allocations", snap.allocations),
        collection("entities", _holders(snap)),
        collection("control_actions", snap.control_actions),
        collection("control_flows", snap.control_flows),
        collection("beliefs", snap.beliefs),
        collection("belief_updates", snap.belief_updates),
        collection("information_items", snap.information_items),
        collection("information_flows", snap.information_flows),
    )
    return _asked(
        snap, _vulnerability_variables(snap), reads, lambda v: (f"{v.id}|domain",)
    )


def enforcement_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per system constraint. It reads the vulnerabilities the
    constraint prevents and the variables they are about, each at its revision, the
    actions, flows and responsibilities that could enforce it, the holders of the
    responsibilities and the domain claims of the variables. A variable that no
    vulnerability is about is no part of the view, so a new one reopens nothing."""
    reads = (
        collection("vulnerabilities", snap.vulnerabilities),
        collection("control_actions", snap.control_actions),
        collection("control_flows", snap.control_flows),
        collection("responsibilities", snap.responsibilities),
        collection("allocations", snap.allocations),
        collection("entities", _holders(snap)),
    )
    return _asked(
        snap,
        snap.system_constraints,
        reads,
        lambda c: _domains_prevented(snap, c.vulnerabilities),
        _vulnerability_variables(snap),
    )


def _coordination_tables(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    """What the coordination subjects come from: the allocations, beliefs,
    actions, flows, responsibilities, vulnerabilities and entities, with the
    resolutions that settle which effect claims stand."""
    return (
        collection("allocations", snap.allocations),
        collection("beliefs", snap.beliefs),
        collection("control_actions", snap.control_actions),
        collection("control_flows", snap.control_flows),
        collection("responsibilities", snap.responsibilities),
        collection("vulnerabilities", snap.vulnerabilities),
        collection("entities", snap.entities),
        collection("claim_resolutions", snap.claim_resolutions),
    )


def _neighbourhood_tables(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    """What a question about one subject reads: the tables the subjects come
    from, and the belief updates and information flows that the view shows of the
    subject's neighbourhood. The variables it shows it reads one by one."""
    return (
        *_coordination_tables(snap),
        collection("belief_updates", snap.belief_updates),
        collection("information_flows", snap.information_flows),
    )


def enumeration_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject that reads everything the coordination subjects come from,
    and the effect claims of every flow, which decide the action subjects. A
    change names a claim pair or a table, never a subset of the claims, so it
    reads them as pairs."""
    return (
        Subject(
            key=COORDINATION_KEY,
            subjects=(),
            deps=deps(snap, (), _coordination_tables(snap), effect_pairs(snap)),
        ),
    )


def _distinct(records: Iterable[Record]) -> tuple[Record, ...]:
    """The records without a repeat of an id, in the order of first sight."""
    return tuple({r.id: r for r in records}.values())


def _shown_variables(snap: Snapshot, found: CoordinationSubject) -> tuple[Record, ...]:
    """The variables the view of a subject shows: the variables it names
    and those its vulnerability is about."""
    named = tuple(find(snap, item) for item in found.subjects)
    about = (x for r in named if isinstance(r, Vulnerability) for x in r.about)
    wanted = {*about, *found.subjects}
    return tuple(v for v in structure_variables(snap) if v.id in wanted)


def _domain_pairs(snap: Snapshot, found: CoordinationSubject) -> frozenset[str]:
    """The `<variable>|domain` pair of each variable the view of a subject
    shows."""
    return frozenset(f"{v.id}|domain" for v in _shown_variables(snap, found))


def _coordination_subject(
    snap: Snapshot, found: CoordinationSubject, tables: tuple[tuple[str, str], ...]
) -> Subject:
    """The question about one coordination subject. Its key joins the ids and
    its scope is the kind, so two kinds never share a question. It reads the
    effect claims its subject depends on, so an effect claim of another action
    leaves it alone, and the domain claims of the variables it shows."""
    named = (find(snap, item) for item in found.subjects)
    return Subject(
        key="+".join(found.subjects),
        scope=found.kind,
        subjects=found.subjects,
        deps=deps(
            snap,
            _distinct(
                (*(r for r in named if r is not None), *_shown_variables(snap, found))
            ),
            tables,
            effect_pairs_of(snap, found) | _domain_pairs(snap, found),
        ),
    )


def coordination_questions(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject per coordination subject of the snapshot. The logic finds the
    subjects, so the questions never depend on a recorded run."""
    tables = _neighbourhood_tables(snap)
    return tuple(
        _coordination_subject(snap, found, tables)
        for found in coordination_subjects(snap)
    )


def check_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject that reads the whole structure and its assessments, and the
    other tables a reference can sit in or name."""
    return (
        Subject(
            key=STRUCTURE_KEY,
            subjects=(),
            deps=deps(snap, (), _structure_reads(snap)),
        ),
    )


def review_rounds(snap: Snapshot) -> int:
    """The rounds of the review: the number of answers it has had that ask for an
    edit. An answer with no edit, or one that ends the question unknown or not
    assessable, revises nothing, so the review it leaves reads on. The ledger keeps
    every answer, so a round never drops out."""
    return sum(
        1
        for answer in snap.answers
        if answer.question.action == REVIEW_ACTION and _answer_edits(answer)
    )


def _settled(reads: QuestionDeps) -> QuestionDeps:
    """`reads` with no record and each table at a fixed digest: the sources and
    the spec stay as they are."""
    held = tuple((name, SETTLED_READ) for name, _ in reads.collections)
    return reads.model_copy(update={"records": (), "collections": held})


def _completes(snap: Snapshot, answer: ReviewControlStructureAnswer) -> bool:
    """Whether `answer` asks for edits and is the last round."""
    edits = any(tip.edits for tip in answer.tips)
    return edits and review_rounds(snap) + 1 >= MAX_REVIEW_ROUNDS


def review_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject that reads the records the review may revise, at their
    revisions, and each table of the others the reviewer sees.

    A review that has had `MAX_REVIEW_ROUNDS` answers is still enumerated, but it
    reads no record: the edits `apply_structure_revisions` makes from its answer,
    and the steps that read those records again, leave it answered. Its own answer
    binds to the same reads, so it stays the current one.
    """
    reads = deps(snap, _structure_records(snap), _shown_reads(snap))
    if review_rounds(snap) >= MAX_REVIEW_ROUNDS:
        reads = _settled(reads)
    return (Subject(key=STRUCTURE_KEY, subjects=(), deps=reads),)


def _latest_review(snap: Snapshot) -> tuple[Answer, ...]:
    """The newest answer to the review, or none."""
    held = tuple(a for a in snap.answers if a.question.action == REVIEW_ACTION)
    return held[-1:]


def _answer_read(snap: Snapshot) -> tuple[str, str]:
    return collection("review_answer", _latest_review(snap))


def _applied(snap: Snapshot) -> bool:
    """Whether a run of `apply_structure_revisions` has applied the latest review
    answer. A run that blocked an edit has not: it runs again when what blocked the
    edit changes."""
    answer_read = _answer_read(snap)
    return any(
        answer_read in run.deps.collections and not run.findings
        for run in snap.deterministic_runs
        if run.action == REVISIONS_ACTION
    )


def revision_subjects(snap: Snapshot) -> tuple[Subject, ...]:
    """One subject that reads the latest review answer, the records the review
    may revise, at their revisions, and what each edit it asks for would read if
    it were blocked: an element outside those records, or a table that would hold
    an element the snapshot lacks.
    """
    reads = (_answer_read(snap),)
    asked = (_blocked_reads(snap, pending.edit.element) for pending in _pending(snap))
    return (
        Subject(
            key=REVISIONS_KEY,
            subjects=(),
            deps=also_reading(deps(snap, _structure_records(snap), reads), *asked),
        ),
    )


# Consequences.


def _finding(
    handle: str,
    rule: str,
    subjects: tuple[str, ...],
    message: str,
    origin: tuple[ProvenanceRef, ...],
    reads: QuestionDeps,
) -> Finding:
    """An open finding of `rule` under `handle` that decided on `reads`."""
    kind = next(spec.kind for spec in RULES if spec.name == rule)
    return Finding(
        id=handle,
        rule=rule,
        kind=kind,
        severity=dict(SEVERITIES)[kind],
        subjects=subjects,
        dependencies=reads,
        status="open",
        message=message,
        derived_from=origin,
    )


def _read_of(prefix: str, key: str, value: object) -> tuple[str, str]:
    """The collection that one note or one blocked edit reads: a name under
    `prefix` made from `key`, and the digest of `value`."""
    return (f"{prefix}{key}", sha256_json(value))


def _also_reading(reads: QuestionDeps, read: tuple[str, str]) -> QuestionDeps:
    """`reads` and the collection `read`."""
    return reads.model_copy(update={"collections": (*reads.collections, read)})


def _signature(finding: Finding) -> tuple[str, tuple[str, ...], str]:
    """What `core` compares to decide that a run reports a finding again."""
    return finding.rule, finding.subjects, finding.message


def _names(findings: Iterable[Finding], prefix: str) -> set[str]:
    """The names under `prefix` that the findings read as collections."""
    return {
        name
        for f in findings
        for name, _ in f.dependencies.collections
        if name.startswith(prefix)
    }


def _open(snap: Snapshot, rule: str) -> tuple[Finding, ...]:
    """The open findings of `rule`."""
    return tuple(f for f in snap.findings if f.status == "open" and f.rule == rule)


def _dropped(
    snap: Snapshot, rule: str, prefix: str, found: Iterable[Finding]
) -> frozenset[str]:
    """The names under `prefix` that the open findings of `rule` read and `found`
    no longer reports.

    A finding `found` reports again stays open, because `core` drops the
    repeat and the first finding must stand. Any other open finding of the rule
    goes stale, and so does one that `found` replaces under the same name.
    """
    again = {_signature(f) for f in found}
    held = _open(snap, rule)
    kept = _names((f for f in held if _signature(f) in again), prefix)
    gone = _names((f for f in held if _signature(f) not in again), prefix)
    return frozenset(gone - kept)


def loop_consequence(
    snap: Snapshot, subject: Subject, answer: AssessLoopConditionsAnswer
) -> CandidateDelta:
    """One assessment for each condition the reply reads."""
    origin = provenance(snap, subject)

    def build(handle: str, reading: ConditionReading) -> Record:
        return LoopConditionAssessment(
            id=handle,
            variable=subject.key,
            condition=reading.condition,
            satisfied_by=reading.satisfied_by,
            status=reading.status,
            evidence=evidence(reading.spans),
            derived_from=origin,
        )

    return CandidateDelta(new=numbered(answer.conditions, build))


def _unenforced(
    subject: Subject,
    answer: AssessConstraintEnforcementAnswer,
    origin: tuple[ProvenanceRef, ...],
) -> tuple[Finding, ...]:
    """A constraint with no enforcing action is a deficiency when a sentence
    shows it and a gap in the documents when none does."""
    if answer.status != "no_action":
        return ()
    if answer.spans:
        rule = "structure.constraint_unenforced"
        message = (
            f"no control action enforces constraint {subject.key}: {answer.reason}"
        )
    else:
        rule = "structure.enforcement_undocumented"
        message = (
            f"the sources do not say how constraint {subject.key} is enforced: "
            f"{answer.reason}"
        )
    return (_finding("n2", rule, (subject.key,), message, origin, subject.deps),)


def enforcement_consequence(
    snap: Snapshot, subject: Subject, answer: AssessConstraintEnforcementAnswer
) -> CandidateDelta:
    """The assessment under `n1`, and the finding under `n2` for a constraint
    that no action enforces."""
    origin = provenance(snap, subject)
    assessment = ConstraintActionAssessment(
        id="n1",
        constraint=subject.key,
        actions=answer.actions,
        status=answer.status,
        reason=answer.reason,
        evidence=evidence(answer.spans),
        derived_from=origin,
    )
    return CandidateDelta(
        new=added((assessment,)), findings=_unenforced(subject, answer, origin)
    )


def enumeration_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The run under `n1`, with the key of each coordination subject as its
    output, in the order the questions come in. It changes no question: they come
    from `coordination_subjects`, so the run only records what it saw."""
    keys = tuple(question.key for question in coordination_questions(snap))
    run = DeterministicRun(
        id="n1",
        action=ENUMERATION_ACTION,
        subject=subject.key,
        scope=subject.scope,
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="produced" if keys else "no_output",
        outputs=keys,
        findings=(),
    )
    return CandidateDelta(runs=(run,))


def coordination_consequence(
    snap: Snapshot, subject: Subject, answer: AssessCoordinationAnswer
) -> CandidateDelta:
    """The assessment under `n1`, and the finding under `n2` when the reply
    finds the subject inconsistent."""
    origin = provenance(snap, subject)
    assessment = CoordinationAssessment(
        id="n1",
        subject_kind=subject.scope,
        subjects=subject.subjects,
        answer=answer.answer,
        reason=answer.reason,
        evidence=evidence(answer.spans),
        derived_from=origin,
    )
    inconsistent = (
        _finding(
            "n2",
            "coordination.models_inconsistent",
            subject.subjects,
            f"{subject.scope} {subject.key} is inconsistent: {answer.reason}",
            origin,
            subject.deps,
        ),
    )
    return CandidateDelta(
        new=added((assessment,)),
        findings=inconsistent if answer.answer == "inconsistent" else (),
    )


def structure_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The findings of `check_structure`, each citing the run."""
    return CandidateDelta(findings=cited_by_run(check_structure(snap)))


def _check(snap: Snapshot, item: StructureEdit) -> None:
    """Raise when the edit names no revisable record, no field of it or a value
    the field refuses."""
    record = find(snap, item.element)
    if not isinstance(record, REVISABLE):
        raise ValueError(f"{item.element} is not a record the review can revise")
    if item.field not in type(record).model_fields:
        raise ValueError(f"{item.element} has no field {item.field}")
    revised = {**record.model_dump(mode="json"), item.field: item.value}
    try:
        type(record).model_validate(revised)
    except ValidationError as error:
        raise ValueError(
            f"{item.value!r} does not fit {item.element}.{item.field}"
        ) from error
    if item.field == "recipient":
        _check_recipient(snap, item)


def _check_recipient(snap: Snapshot, item: StructureEdit) -> None:
    """Raise unless the value is the id of an entity the snapshot holds. A flow
    names its recipient by id: a name, even the one this review gives the entity,
    is no reference and leaves the flow dangling."""
    if isinstance(find(snap, item.value), Entity):
        return
    named = tuple(e.id for e in snap.entities if e.name == item.value)
    hint = f"; {item.value!r} is the name of {named[0]}, give the id" if named else ""
    raise ValueError(
        f"{item.value!r} is no entity of the structure, so it cannot be the "
        f"recipient of {item.element}{hint}"
    )


def _is_note(tip: TipReading) -> bool:
    """A tip that is not ok and mends nothing leaves its note as a finding."""
    return not tip.ok and not tip.edits


def _note(
    handle: str, tip: TipReading, origin: tuple[ProvenanceRef, ...], reads: QuestionDeps
) -> Finding:
    """The finding of the note of one tip. It reads what the review read and a
    collection named by the note, so a later review that gives another note stales
    it."""
    note = tip.note.strip()
    read = _read_of(NOTE_READ, f"{tip.tip}:{sha256_json(note)}", note)
    message = f"{tip.tip}: {note}"
    return _finding(handle, NOTE_RULE, (), message, origin, _also_reading(reads, read))


def review_consequence(
    snap: Snapshot, subject: Subject, answer: ReviewControlStructureAnswer
) -> CandidateDelta:
    """A finding for each note that comes with no edit. The edits stay in the
    answer until `apply_structure_revisions` applies them; a reply that asks for
    an edit the structure cannot take raises `ValueError`.

    The note of the last round reads what the review reads from then on, no record:
    an edit that applies leaves it open, as it leaves the question answered. A
    note of an answer that asks for no edit reads what the question read.
    """
    for tip in answer.tips:
        for item in tip.edits:
            _check(snap, item)
    origin = provenance(snap, subject)
    notes = tuple(tip for tip in answer.tips if _is_note(tip))
    reads = _settled(subject.deps) if _completes(snap, answer) else subject.deps
    found = tuple(
        _note(f"n{number}", tip, origin, reads) for number, tip in enumerate(notes, 1)
    )
    return CandidateDelta(
        findings=found,
        change=Change(collections=_dropped(snap, NOTE_RULE, NOTE_READ, found)),
    )


class _Pending(NamedTuple):
    """An edit the review asked for, and the revision of its element that the
    review read, if the review read one."""

    edit: StructureEdit
    read: int | None


def _answer_edits(answer: Answer) -> tuple[_Pending, ...]:
    content = REVIEW_ANSWER.validate(json.loads(answer.payload_json))
    if not isinstance(content, ReviewControlStructureAnswer):
        return ()
    read = dict(answer.premises.records)
    return tuple(
        _Pending(item, read.get(item.element))
        for tip in content.tips
        for item in tip.edits
    )


def _pending(snap: Snapshot) -> tuple[_Pending, ...]:
    """The edits of the latest review answer."""
    return tuple(p for answer in _latest_review(snap) for p in _answer_edits(answer))


def _problem(snap: Snapshot, pending: _Pending) -> str | None:
    """Why the edit cannot apply, or None. An edit already in effect applies
    as no change, whatever the revision."""
    item = pending.edit
    record = find(snap, item.element)
    if record is None:
        return f"{item.element} is not in the snapshot"
    if getattr(record, item.field, None) == item.value:
        return None
    if item.field == "recipient" and not isinstance(find(snap, item.value), Entity):
        return f"{item.value!r} is no entity of the snapshot"
    if pending.read not in (None, record.rev):
        return (
            f"{item.element} is at revision {record.rev}, and the review read "
            f"revision {pending.read}"
        )
    return None


def _blocked_reads(snap: Snapshot, element: str) -> QuestionDeps:
    """What a blocked edit read of its element: the record at the revision it
    holds, so a later edit of the record makes the finding stale, or, when no
    record holds the id, the table that would hold it.

    The review answer that asked for the edit is no read: a delta that adds an
    answer changes no record or table, so no change could name it.
    """
    record = find(snap, element)
    if record is None:
        return QuestionDeps(collections=table_read(snap, element))
    return QuestionDeps(records=((record.id, record.rev),))


def _blocked(snap: Snapshot, handle: str, item: StructureEdit, why: str) -> Finding:
    """The finding of an edit that cannot apply. It reads the record or table the
    edit names and a collection named by the element and field, so a later review
    that no longer asks for the edit stales it."""
    read = _read_of(EDIT_READ, f"{item.element}.{item.field}", item.value)
    return _finding(
        handle,
        BLOCKED_RULE,
        (item.element,),
        f"the review edit of {item.element}.{item.field} cannot apply: {why}",
        (RUN_REF,),
        _also_reading(_blocked_reads(snap, item.element), read),
    )


def _revised(snap: Snapshot, items: Iterable[StructureEdit]) -> tuple[Edit, ...]:
    """The edit of each item at the current revision of its record. An item that
    changes nothing gives no edit."""
    return tuple(
        edit
        for item in items
        for edit in revision_of(get(snap, item.element), ((item.field, item.value),))
    )


def revisions_consequence(snap: Snapshot, subject: Subject) -> CandidateDelta:
    """The edits of the latest review, each at the current revision of its
    record. An edit that cannot apply raises a blocking finding instead.

    The edits of an answer apply once. A run after the one that applied them, which
    a later change to a record the action reads makes due, does nothing: a step that
    edits the same record again after the review does not send its edit back to the
    value the review gave.
    """
    if _applied(snap):
        return CandidateDelta()
    verdicts = tuple((p.edit, _problem(snap, p)) for p in _pending(snap))
    edits = _revised(snap, (item for item, why in verdicts if why is None))
    blocked = tuple((item, why) for item, why in verdicts if why is not None)
    found = tuple(
        _blocked(snap, f"n{number}", item, why)
        for number, (item, why) in enumerate(blocked, 1)
    )
    return CandidateDelta(
        edits=edits,
        findings=found,
        change=Change(
            records=frozenset(edit.id for edit in edits),
            collections=_dropped(snap, BLOCKED_RULE, EDIT_READ, found),
        ),
    )


# The actions.


ASSESS_LOOP_CONDITIONS = ActionSpec(
    name="assess_loop_conditions",
    title="Assess the four conditions of the loop of one vulnerability variable",
    renamed_from=("C15",),
    step=STEP,
    family=LOOP_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(
        Citation(
            source=FLEMING,
            locator="section 3.3.1, completeness criteria for individual control loops",
        ),
    ),
    substitutions=(
        "The thesis states the four conditions for a loop as a whole. This action "
        "asks them for one variable at a time and records which elements of the "
        "analysis satisfy each condition.",
    ),
    procedure=(
        "Read the variable, the vulnerabilities that name it, the "
        "responsibilities that trace to the constraints that prevent them or "
        "that issue a control action shown, with their holders, and the control "
        "actions, control flows, beliefs, belief updates and information flows "
        "of the analysis.",
        "Take the four conditions of a complete control loop in turn: goal, "
        "action, model and observability.",
        "For the goal, name the responsibility whose holder must keep the "
        "variable within safe values. For the action, name a control action "
        "that can change the variable. For the model, name a belief that "
        "represents the variable. For observability, name the information flow "
        "that updates that belief.",
        "Answer satisfied and list those elements when the analysis holds them. "
        "Answer not_satisfied, with no element, when the analysis lacks them. "
        "Answer not_assessable when the inputs do not let you decide.",
        "Cite the sentences that support each reading; leave the citation empty "
        "only for what you infer.",
        "Leave a condition out of the answer when you assess nothing about it.",
    ),
    enumerate=loop_subjects,
    view=LOOP_FAMILY,
    concepts=(
        "variable",
        "vulnerability",
        "control_action",
        "control_flow",
        "belief",
        "information_flow",
        "loop_condition",
    ),
    allowed_extensions=("spans",),
    question=template_path("assess_loop_conditions"),
    answer=AnswerSchema(content=AssessLoopConditionsAnswer),
    consequence=loop_consequence,
    creates=("LoopConditionAssessment",),
    revises=(),
    requires=(
        "identify_vulnerability_variables",
        "allocate_variables",
        "identify_belief_updates",
        "trace_control_paths",
    ),
    gates=(ENUMERATION_ACTION,),
    stop_when="The enumerator yields no new subject: every vulnerability "
    "variable has the conditions of its loop assessed.",
)

ASSESS_CONSTRAINT_ENFORCEMENT = ActionSpec(
    name="assess_constraint_enforcement",
    title="Say whether a control action enforces one system constraint",
    renamed_from=("C16",),
    step=STEP,
    family=LOOP_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(Citation(source=FLEMING, locator="section 3.3.2, equations 34 and 35"),),
    substitutions=(
        "The thesis requires that every safety constraint has a control action "
        "available to enforce it. This action asks it for one system constraint "
        "at a time and records the actions that enforce it, or the lack of one.",
    ),
    procedure=(
        "Read the system constraint, the vulnerabilities it prevents, the "
        "responsibilities that trace to it with their holders and the control "
        "actions and control flows of the analysis.",
        "Look for a control action whose effect enforces the constraint. Name "
        "each such action and answer enforced.",
        "Answer no_action, with no action, when the analysis shows that no "
        "control action can enforce the constraint. Cite the sentences that "
        "show it; with no sentence, the gap counts only as undocumented.",
        "Answer not_assessable when the inputs do not let you decide.",
        "Give the reason in one sentence.",
    ),
    enumerate=enforcement_subjects,
    view=LOOP_FAMILY,
    concepts=(
        "system_constraint",
        "responsibility",
        "control_action",
        "control_flow",
        "enforcement",
    ),
    allowed_extensions=(),
    question=template_path("assess_constraint_enforcement"),
    answer=AnswerSchema(content=AssessConstraintEnforcementAnswer),
    consequence=enforcement_consequence,
    creates=("ConstraintActionAssessment", "Finding"),
    revises=(),
    requires=(
        "derive_system_constraints",
        "identify_control_actions",
        "trace_control_paths",
        REVISIONS_ACTION,
    ),
    gates=(ENUMERATION_ACTION,),
    stop_when="The enumerator yields no new subject: every system constraint "
    "has its enforcement assessed.",
)

ENUMERATE_COORDINATION_SUBJECTS = ActionSpec(
    name=ENUMERATION_ACTION,
    title="List where parts of the structure can work against each other",
    renamed_from=("C17",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(
        Citation(source=FLEMING, locator="section 3.3.2, equation 35"),
        Citation(source=FLEMING, locator="section 3.3.3, equations 39 and 40"),
    ),
    substitutions=(
        "The thesis states the conditions for coordination and for consistent "
        "models over a whole structure. This action finds the places where they "
        "can fail, as four kinds of subject, and leaves the judging to a later "
        "action.",
    ),
    procedure=(
        "Read the allocations, beliefs, control actions, control flows, "
        "responsibilities, vulnerabilities, entities and effect claims.",
        "Find each control action that serves a system function and changes a "
        "variable that a vulnerability is about.",
        "Find each responsibility that more than one allocation gives away.",
        "Find each variable that beliefs of more than one holder represent.",
        "Find each controller whose actions reach more than one process.",
        "Give each subject, with its kind, to the assessment of coordination.",
    ),
    enumerate=enumeration_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=enumeration_consequence,
    creates=(),
    revises=(),
    requires=("assign_responsibilities", "identify_beliefs", "trace_control_paths"),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current records that the coordination subjects come from.",
)

ASSESS_COORDINATION = ActionSpec(
    name="assess_coordination",
    title="Judge whether one coordination subject is consistent",
    renamed_from=("C18",),
    step=STEP,
    family=COORDINATION_FAMILY,
    kind="judgement",
    label="transcription",
    sources=(
        Citation(source=FLEMING, locator="section 3.3.2, equation 35"),
        Citation(source=FLEMING, locator="section 3.3.3, equations 39 and 40"),
        Citation(
            source=FLEMING, locator="section 3.3.3, controllers of several processes"
        ),
    ),
    substitutions=(),
    procedure=(
        "Read the subject, its kind and the records it names. For an action, "
        "read its effect claims and the variables of the vulnerability. For a "
        "shared responsibility, read its allocations and the entities that hold "
        "it. For a shared variable, read the beliefs that represent it, the "
        "responsibilities that hold them and the updates of those beliefs. For "
        "a controller, read the responsibilities it holds, the actions they "
        "issue, the control flows of those actions and the entities that "
        "receive them.",
        "For an action, a function and a vulnerability, judge whether the action "
        "that serves the function can bring about the vulnerability.",
        "For a shared responsibility, judge whether its holders can act against "
        "each other or leave it undone.",
        "For a variable that several holders believe about, judge whether their "
        "models of it can disagree.",
        "For a controller of several processes, judge whether its actions "
        "toward one process can conflict with its actions toward another.",
        "Answer consistent, inconsistent or not_assessable, and give the reason "
        "in one sentence.",
        "Cite the sentences that support the answer; leave the citation empty "
        "only for what you infer.",
    ),
    enumerate=coordination_questions,
    view=COORDINATION_FAMILY,
    concepts=(
        "coordination_subject",
        "responsibility",
        "belief",
        "control_action",
        "system_function",
        "vulnerability",
    ),
    allowed_extensions=("other_controllers", "spans"),
    question=template_path("assess_coordination"),
    answer=AnswerSchema(content=AssessCoordinationAnswer),
    consequence=coordination_consequence,
    creates=("CoordinationAssessment", "Finding"),
    revises=(),
    requires=(
        "assess_loop_conditions",
        "assess_constraint_enforcement",
        ENUMERATION_ACTION,
    ),
    gates=(),
    stop_when="The enumerator yields no new subject: every coordination "
    "subject is assessed.",
)

CHECK_STRUCTURE = ActionSpec(
    name="check_structure",
    title="Report dangling references and unallocated responsibilities",
    renamed_from=("C19",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(
        Citation(
            source=SILAWI,
            locator="STPA-Sec metamodel, Figure 2 (relations and cardinalities)",
        ),
    ),
    substitutions=(
        "The metamodel marks a missing required element as a validation error. "
        "This action reports an id that no record resolves, a responsibility that "
        "no holder has and a confirmed control action that no responsibility "
        "issues.",
    ),
    procedure=(
        "Read every record of the control structure and the assessments of it.",
        "Report each id that a record names and no record holds.",
        "Report each responsibility that no allocation names.",
        "Report each confirmed control action that names no issuing responsibility.",
        "Report nothing when the structure holds none of these.",
    ),
    enumerate=check_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=structure_consequence,
    creates=("Finding",),
    revises=(),
    requires=(
        "assign_responsibilities",
        "identify_responsibility_constraints",
        "identify_control_actions",
        "trace_control_paths",
    ),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current structure.",
)

REVIEW_CONTROL_STRUCTURE = ActionSpec(
    name="review_control_structure",
    title="Review the control structure against the Handbook's tips and ask for edits",
    renamed_from=("C20",),
    step=STEP,
    family=REVIEW_FAMILY,
    kind="judgement",
    label="operationalisation",
    sources=(Citation(source=SOURCE, locator=REVIEW_TIPS),),
    substitutions=(
        "The Handbook lists its tips as a checklist. This action asks for a "
        "verdict on each tip, the edits that mend what fails as an element, a "
        "field and a value, and a note on what no edit mends.",
    ),
    procedure=(
        "Read the entities, responsibilities, allocations, responsibility "
        "constraints, control actions and control flows, the system constraints "
        "and the sentences that the records cite.",
        "Take each tip in turn: functional labels, no vague labels, every "
        "controlled process controlled, responsibilities free of conflicts and "
        "gaps, and the control actions and feedback the responsibilities need.",
        "Answer ok for a tip the structure meets.",
        "For a tip the structure fails, give each edit that mends it as the "
        "element, the field (name, statement, share, label or recipient) and "
        "the new value. Edit an element once.",
        "When no edit mends the failure, give a note that says what is wrong.",
        "Leave a tip out of the answer when you do not review it.",
    ),
    enumerate=review_subjects,
    view=REVIEW_FAMILY,
    concepts=(
        "entity",
        "responsibility",
        "responsibility_allocation",
        "responsibility_constraint",
        "control_action",
        "control_flow",
        "review_tip",
    ),
    allowed_extensions=(),
    question=template_path("review_control_structure"),
    answer=REVIEW_ANSWER,
    consequence=review_consequence,
    creates=("Finding",),
    revises=(),
    requires=("check_structure",),
    gates=("apply_structure_revisions",),
    stop_when="The enumerator yields no new subject: the review has read the "
    "current structure.",
    dedupes=False,
)

APPLY_STRUCTURE_REVISIONS = ActionSpec(
    name="apply_structure_revisions",
    title="Apply the edits of the review to the records they name",
    renamed_from=("C21",),
    step=STEP,
    family=None,
    kind="deterministic",
    label="operationalisation",
    sources=(Citation(source=SOURCE, locator=REVIEW_TIPS),),
    substitutions=(
        "The Handbook gives no step for applying a review. This action turns "
        "each edit of the latest review into a new revision of its record, and "
        "blocks the edit when the record moved on after the review read it or no "
        "longer exists.",
    ),
    procedure=(
        "Read the latest answer to the review of the control structure.",
        "Take each edit it asks for, with the revision of the record the review read.",
        "Skip an edit whose record already holds the value.",
        "Block an edit whose record is at another revision than the review "
        "read, or is gone, with a finding that names the record.",
        "Apply every other edit to the current revision of its record.",
    ),
    enumerate=revision_subjects,
    view=None,
    concepts=(),
    allowed_extensions=(),
    question=None,
    answer=None,
    consequence=revisions_consequence,
    creates=("Finding",),
    revises=(
        "Entity",
        "Responsibility",
        "ResponsibilityAllocation",
        "ResponsibilityConstraint",
        "ControlAction",
        "ControlFlow",
    ),
    requires=("review_control_structure",),
    gates=(),
    stop_when="The enumerator yields no new subject: the last run saw the "
    "current review answer and the records it edits.",
)

STRUCTURE_CHECK_SPECS: tuple[ActionSpec, ...] = (
    CHECK_STRUCTURE,
    REVIEW_CONTROL_STRUCTURE,
    APPLY_STRUCTURE_REVISIONS,
)
STRUCTURE_ASSESS_SPECS: tuple[ActionSpec, ...] = (
    ASSESS_LOOP_CONDITIONS,
    ASSESS_CONSTRAINT_ENFORCEMENT,
    ENUMERATE_COORDINATION_SUBJECTS,
    ASSESS_COORDINATION,
)
STRUCTURE_REVIEW_SPECS: tuple[ActionSpec, ...] = (
    *STRUCTURE_ASSESS_SPECS,
    *STRUCTURE_CHECK_SPECS,
)
"""The specs of the step's review module; the registry puts the check and the
review before the beliefs and the assessments after them."""
