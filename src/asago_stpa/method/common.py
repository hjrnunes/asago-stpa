"""Helpers the step modules share: subjects, dependencies, provenance and
domain claims.

A consequence gives each record it creates a handle: `n1`, `n2`, ... It cites
the answer or run that produced the records as `n0`. `apply` allocates the
canonical ids and replaces both.
"""

import json
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable

from pydantic import BaseModel

from asago_stpa.delta import Edit, NewRecord
from asago_stpa.logic.current import current_ucas
from asago_stpa.logic.judgements import canonical
from asago_stpa.method.spec import Subject, sha256_json
from asago_stpa.model.base import (
    EvidenceRef,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SpanId,
)
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue
from asago_stpa.model.findings import RULES, SEVERITIES, Finding
from asago_stpa.model.inputs import SourceDocument
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.purpose import SystemConstraint, Vulnerability
from asago_stpa.model.snapshot import Snapshot, find
from asago_stpa.model.structure import Entity, Responsibility, Variable
from asago_stpa.model.ucas import UCA

# A consequence cannot know the id `apply` gives the answer or the run, so it
# cites either under `n0`. That is no handle (`n1`, `n2`, ...), so it never
# clashes with the handle of a new record.
PENDING = "n0"
ANSWER_REF = ProvenanceRef(kind="answer", ref=PENDING, rev=0)
RUN_REF = ProvenanceRef(kind="deterministic", ref=PENDING, rev=0)


def documents(snap: Snapshot) -> tuple[SourceDocument, ...]:
    """The use case, then the supporting sources."""
    return (snap.input.use_case, *snap.input.supporting_sources)


# What a record says about where it came from, which no question reads as content.
PROVENANCE_FIELDS = frozenset({"rev", "derived_from"})


def collection(name: str, items: Iterable[BaseModel]) -> tuple[str, str]:
    """A named collection and the digest of its items, so a change reopens
    every question that read it.

    The digest leaves out the revision and the provenance of each item: citing an
    item again changes neither what it says nor what a question sees of it.
    """
    shown = [item.model_dump(mode="json", exclude=PROVENANCE_FIELDS) for item in items]
    return (name, sha256_json(shown))


# The action whose answers name the variables of the analysis, and the action
# after it whose answers add context variables.
VARIABLES_ACTION = "identify_vulnerability_variables"
CONTEXT_ACTION = "select_context_variables"


def decomposition_parts(snap: Snapshot) -> frozenset[str]:
    """The ids of the variables that another variable is computed from."""
    return frozenset(
        part for variable in snap.variables for part in variable.computed_from_variables
    )


def _made_by_answer(variable: Variable, answers: frozenset[str]) -> bool:
    return any(r.kind == "answer" and r.ref in answers for r in variable.derived_from)


def structure_variables(snap: Snapshot) -> tuple[Variable, ...]:
    """The variables that the questions about the control structure list: all
    but the context variables, which a step after them makes.

    A step that reads what the steps after it make reopens each time they make
    more. A part of a variable stays, because a belief may represent one.
    """
    later = frozenset(a.id for a in snap.answers if a.question.action == CONTEXT_ACTION)
    return tuple(v for v in snap.variables if not _made_by_answer(v, later))


def listed_variables(snap: Snapshot) -> tuple[Variable, ...]:
    """The variables that the questions about the variables of a vulnerability
    list: those that are no part of another and no context variable.

    A part is what the decomposition adds below a variable, and a context variable
    comes from a step after these. A step that reads what the steps after it make
    reopens each time they make more, so these questions read neither.
    """
    parts = decomposition_parts(snap)
    later = frozenset(a.id for a in snap.answers if a.question.action == CONTEXT_ACTION)
    return tuple(
        v for v in snap.variables if v.id not in parts and not _made_by_answer(v, later)
    )


def constraints_sharing(
    snap: Snapshot, constraint: SystemConstraint
) -> tuple[SystemConstraint, ...]:
    """The system constraints that address a vulnerability the constraint
    addresses, itself among them, in the order of the table: the ones that a
    responsibility for it may also trace to."""
    shared = set(constraint.vulnerabilities)
    return tuple(
        c for c in snap.system_constraints if not shared.isdisjoint(c.vulnerabilities)
    )


def source_entities(snap: Snapshot) -> tuple[Entity, ...]:
    """The entities that the sources name: the candidates of the classification of
    the sentences, whether or not a later step has confirmed them. An entity that a
    reply declares for itself rests on inference."""
    return tuple(e for e in snap.entities if e.basis == "source")


def entities_read(snap: Snapshot) -> tuple[str, str]:
    """The collection of the source entities, by what a view shows of them: the
    name, the kind and whether the entity lies inside the boundary. Confirming one
    changes none of these."""
    shown = [
        {"id": e.id, "name": e.name, "kind": e.kind, "in_boundary": e.in_boundary}
        for e in source_entities(snap)
    ]
    return ("entities", sha256_json(shown))


def _addressed(snap: Snapshot, constraints: set[str]) -> set[str]:
    """The ids of the vulnerabilities that the given system constraints address."""
    return {
        v
        for c in snap.system_constraints
        if c.id in constraints
        for v in c.vulnerabilities
    }


def _about(snap: Snapshot, vulnerabilities: set[str]) -> set[str]:
    """The ids of the variables that the given vulnerabilities are about."""
    return {
        linked
        for vulnerability in snap.vulnerabilities
        if vulnerability.id in vulnerabilities
        for linked in vulnerability.about
    }


def relevant_variables(
    snap: Snapshot, responsibility: Responsibility
) -> tuple[Variable, ...]:
    """The variables a responsibility depends on: those the vulnerabilities that
    its constraints address are about, and the parts of those. The context
    variables, which a step after the structure makes, are left out."""
    held = structure_variables(snap)
    about = _about(snap, _addressed(snap, set(responsibility.traces_to)))
    parts = {
        part
        for variable in held
        if variable.id in about
        for part in variable.computed_from_variables
    }
    return tuple(v for v in held if v.id in about | parts)


def _cited_spans(variable: Variable) -> list[str]:
    """The sentences the evidence of a variable cites, sorted."""
    return sorted(e.ref for e in variable.evidence if e.kind == "span")


def variables_read(snap: Snapshot) -> tuple[str, str]:
    """The collection of the listed variables, by what a view shows of them: the
    id, the name, the sentences each cites and the claims on its domain.

    The digest leaves out the entity that holds each variable, which a step after
    these allocates, the parts a variable has and what says where each came from,
    so an allocation, a decomposition, or a variable that an answer states again,
    does not change what a question that lists the variables read.
    """
    listed = listed_variables(snap)
    ids = {variable.id for variable in listed}
    domains = (
        claim
        for claim in snap.claims
        if claim.attribute == "domain" and claim.subject in ids
    )
    shown = [{"id": v.id, "name": v.name, "spans": _cited_spans(v)} for v in listed] + [
        claim.model_dump(mode="json", exclude=PROVENANCE_FIELDS) for claim in domains
    ]
    return ("variables", sha256_json(shown))


def judged_ucas(snap: Snapshot) -> tuple[UCA, ...]:
    """The unsafe control actions that stand and that the derivation made from
    judgements. A step after it, which makes an unsafe control action of another
    controller from a seed, adds none of these, so a question that reads only
    these stays as it is while that step works."""
    return tuple(u for u in current_ucas(snap) if u.from_judgements)


def _issued_for(snap: Snapshot, vulnerability: Vulnerability) -> frozenset[str]:
    """The ids of the control actions that a responsibility traces to a system
    constraint of the vulnerability issues."""
    constraints = {
        c.id for c in snap.system_constraints if vulnerability.id in c.vulnerabilities
    }
    traced = {r.id for r in snap.responsibilities if constraints & set(r.traces_to)}
    return frozenset(
        a.id for a in snap.control_actions if traced.intersection(a.issuers)
    )


def related_ucas(snap: Snapshot, vulnerability: Vulnerability) -> tuple[UCA, ...]:
    """The judged unsafe control actions that can reach the vulnerability: those
    whose context holds a variable it is about, and those of an action that a
    responsibility tracing to a constraint of it issues."""
    issued = _issued_for(snap, vulnerability)
    about = set(vulnerability.about)
    return tuple(
        u
        for u in judged_ucas(snap)
        if u.action in issued or about & {entry.var for entry in u.context}
    )


def deps(
    snap: Snapshot,
    records: Iterable[Record],
    collections: tuple[tuple[str, str], ...] = (),
    claims: Iterable[str] = (),
) -> QuestionDeps:
    """What a question reads: `records` at their revisions, the collections,
    the claim pairs `<subject>|<attribute>` and every source document by digest."""
    return QuestionDeps(
        claims=frozenset(claims),
        records=tuple((record.id, record.rev) for record in records),
        collections=collections,
        sources=tuple((document.id, document.digest) for document in documents(snap)),
    )


def also_reading(base: QuestionDeps, *reads: QuestionDeps) -> QuestionDeps:
    """`base` and what `reads` hold besides: the claim pairs, records and
    collections not in `base`, after what `base` holds, in sorted order.

    The subject of a check reads what its findings read: a change stales a finding
    only when it names what the finding read, and only a new run can report a
    cause that stays, so the digest of the subject must move with every one of
    those reads.
    """
    records = {pair for read in reads for pair in read.records} - set(base.records)
    held = {pair for read in reads for pair in read.collections} - set(base.collections)
    return base.model_copy(
        update={
            "claims": base.claims.union(*(read.claims for read in reads)),
            "records": (*base.records, *sorted(records)),
            "collections": (*base.collections, *sorted(held)),
        }
    )


def per_record(snap: Snapshot, records: Iterable[Record]) -> tuple[Subject, ...]:
    """One subject for each record, keyed by its id."""
    return tuple(
        Subject(key=record.id, subjects=(record.id,), deps=deps(snap, (record,)))
        for record in records
    )


def read_ref(snap: Snapshot, item_id: str) -> ProvenanceRef:
    """The provenance of reading one element: a record at its revision, else
    an input document or risk."""
    record = find(snap, item_id)
    if record is None:
        return ProvenanceRef(kind="input", ref=item_id, rev=0)
    return ProvenanceRef(kind="record", ref=item_id, rev=record.rev)


def provenance(snap: Snapshot, subject: Subject) -> tuple[ProvenanceRef, ...]:
    """The answer, then everything the subject concerns."""
    return (ANSWER_REF, *(read_ref(snap, item) for item in subject.subjects))


def evidence(spans: Iterable[str]) -> tuple[EvidenceRef, ...]:
    """One span reference for each span id."""
    return tuple(EvidenceRef(kind="span", ref=span) for span in spans)


# The rationale of a domain claim no source states.
UNSTATED_DOMAIN = "The sources do not state this domain; the model proposed it."


def domain_claim(
    handle: str,
    subject: str,
    domain: Iterable[str],
    spans: Iterable[SpanId],
    origin: tuple[ProvenanceRef, ...],
) -> Claim:
    """The values a new variable may take, as the reply lists them.

    The claim rests on the sources when the reply cites spans, and on the
    analysis as an assumption when it does not.
    """
    return Claim(
        id=handle,
        subject=subject,
        attribute="domain",
        scope=ClaimScope(items=frozenset(domain), exhaustive=True),
        polarity="asserts",
        value=DomainValue(kind="domain"),
        basis="source" if (cited := tuple(spans)) else "assumption",
        evidence=evidence(cited),
        rationale=None if cited else UNSTATED_DOMAIN,
        derived_from=origin,
    )


def added(records: Iterable[Record]) -> tuple[NewRecord, ...]:
    """Each record under the handle it holds as its id."""
    return tuple(NewRecord(handle=record.id, record=record) for record in records)


def numbered[T](
    items: Iterable[T], build: Callable[[str, T], Record]
) -> tuple[NewRecord, ...]:
    """The records `build` makes for `items`, under the handles `n1`, `n2`, ..."""
    return added(build(f"n{position}", item) for position, item in enumerate(items, 1))


_HANDLE = re.compile(r"n[1-9][0-9]*")


def next_handles(taken: Iterable[str], count: int) -> tuple[str, ...]:
    """`count` handles numbered after the highest handle in `taken`."""
    highest = max((int(handle[1:]) for handle in taken), default=0)
    return tuple(f"n{highest + step}" for step in range(1, count + 1))


def sorted_handles(handles: Iterable[str]) -> list[str]:
    """The distinct handles, in numeric order: `n2` before `n10`."""
    return sorted(set(handles), key=lambda handle: int(handle[1:]))


def _listed(handles: Iterable[str]) -> str:
    return ", ".join(sorted_handles(handles))


def stray_problem(
    named: Iterable[str], declared: Iterable[str], by: str, of: str
) -> str:
    """The message that says `by` names handles `of` does not declare, or ""."""
    stray = set(named) - set(declared)
    return f"{by} names {_listed(stray)}, which {of} does not declare" if stray else ""


def _is_handle(entry: str) -> bool:
    return _HANDLE.fullmatch(entry) is not None


def _corrected(entries: Iterable[str], declared: Iterable[str]) -> list[str]:
    """The entries that stand: every non-handle and every declared handle, in
    the reply's order, then the declared handles the entries lack."""
    declared = set(declared)
    kept = [e for e in dict.fromkeys(entries) if not _is_handle(e) or e in declared]
    return kept + sorted_handles(declared - set(kept))


def handle_problem(
    declared: Iterable[str],
    entries: Iterable[str],
    declares: str,
    names: str,
    hint: str,
) -> str | None:
    """One message that names every way the handles among `entries` (the list
    `names`) differ from those `declares` holds: handles left out, handles added
    and handles declared twice. When handles are left out, the message shows the
    list to write, followed by `hint`. None when they agree."""
    declared, entries = list(declared), list(entries)
    named = {entry for entry in entries if _is_handle(entry)}
    left_out = set(declared) - named
    twice = {handle for handle, count in Counter(declared).items() if count > 1}
    shown = json.dumps(_corrected(entries, declared))
    parts = (
        f"{names} must name each handle {declares} declares: "
        f"write {names}: {shown} {hint}"
        if left_out
        else "",
        stray_problem(named, declared, names, declares),
        f"{declares} declares {_listed(twice)} twice" if twice else "",
    )
    return "; ".join(part for part in parts if part) or None


def require_once(items: Iterable[str], what: str) -> None:
    """Raise, naming the entry, when two of `items` are the same."""
    repeated = [item for item, count in Counter(items).items() if count > 1]
    if repeated:
        raise ValueError(f"{what} {', '.join(repeated)} twice")


def merged(*groups: Iterable[str]) -> tuple[str, ...]:
    """The items of every group, each once, in the order first seen."""
    return tuple(dict.fromkeys(item for group in groups for item in group))


def _altered(
    record: Record, changes: Iterable[tuple[str, object]]
) -> tuple[tuple[str, str], ...]:
    """The fields of `changes` whose value differs from `record`'s, as canonical
    JSON."""
    return tuple(
        (name, canonical(value))
        for name, value in changes
        if getattr(record, name) != value
    )


def revision_of(
    record: Record, changes: Iterable[tuple[str, object]]
) -> tuple[Edit, ...]:
    """The one edit that sets each field `changes` alters on `record`, or no
    edit when nothing changes."""
    fields = _altered(record, changes)
    return (Edit(id=record.id, rev=record.rev, fields=fields),) if fields else ()


def recited(
    record: Record,
    origin: tuple[ProvenanceRef, ...],
    changes: Iterable[tuple[str, object]] = (),
) -> Edit:
    """The edit that makes `record` rest on `origin`, the answer that states it
    again and what that answer read, and that sets each field `changes` alters.

    Every new answer to a question supersedes the one before, so a record that
    the earlier answer made goes unavailable until a later answer cites it.
    """
    cited = canonical([ref.model_dump(mode="json") for ref in origin])
    return Edit(
        id=record.id,
        rev=record.rev,
        fields=(*_altered(record, changes), ("derived_from", cited)),
    )


def words(text: str) -> str:
    """The text's words in lower case, so two spellings of a label compare equal."""
    return " ".join(text.split()).casefold()


def cites_answer(record: Record, answers: Collection[str]) -> bool:
    """Whether the record cites one of the answers as its origin."""
    return any(r.kind == "answer" and r.ref in answers for r in record.derived_from)


def made_by(snap: Snapshot, question: QuestionKey, record: Record) -> bool:
    """Whether an answer to `question` made `record`: the record cites one."""
    answers = {answer.id for answer in snap.answers if answer.question == question}
    return cites_answer(record, answers)


def not_made_by_actions[R: Record](
    snap: Snapshot, actions: Collection[str], records: Iterable[R]
) -> tuple[R, ...]:
    """The records that no answer to a question of one of `actions` made."""
    answers = {a.id for a in snap.answers if a.question.action in actions}
    return tuple(r for r in records if not cites_answer(r, answers))


def not_made_by_action[R: Record](
    snap: Snapshot, action: str, records: Iterable[R]
) -> tuple[R, ...]:
    """The records that no answer to a question of `action` made."""
    return not_made_by_actions(snap, (action,), records)


def cited_by_run(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    """The findings, each citing the run that found it."""
    return tuple(
        finding.model_copy(update={"derived_from": (RUN_REF,)}) for finding in findings
    )


def template_path(name: str) -> str:
    """The question template of the action `name`, relative to the package."""
    return f"prompts/templates/questions/{name}.j2"


def open_finding(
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
