"""Helpers for the ledger tests: snapshots whose ledger holds real questions and
runs, built from the records of the payments bundle.

A fixture here never calls the code under test to build its ledger. It reads each
action's own enumerator and writes the entries and the deterministic runs by
hand, so a test starts from a ledger that a correct run could have left.
"""

from collections.abc import Iterable

from contract.builders import payments_complete
from method.structure_inputs import catalog_of

from asago_stpa.core import WorkItem
from asago_stpa.delta import CandidateDelta, NewRecord
from asago_stpa.export.bundle import build_bundle
from asago_stpa.ids import next_ids
from asago_stpa.inputs.spans import segment
from asago_stpa.ledger.generate import questions_for
from asago_stpa.method.common import documents
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.method.spec import ActionSpec, Subject, spec_digest
from asago_stpa.model.base import QuestionDeps, deps_digest
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.claims import Claim, ClaimScope, DomainValue
from asago_stpa.model.inputs import SourceDocument
from asago_stpa.model.ledger import (
    Budgets,
    DeterministicRun,
    Question,
    QuestionKey,
    QuestionStatus,
)
from asago_stpa.model.purpose import RiskDisposition
from asago_stpa.model.snapshot import Snapshot, all_records, get, with_added
from asago_stpa.model.structure import ContextSelection
from asago_stpa.runner import RunResult

# The statuses of the entries that pending work never returns.
WITHHELD = ("blocked_conflict", "scheduled", "deferred")

# Dependencies that read nothing, for entries that stand for no real subject.
ANY_DEPS = QuestionDeps()

# The actions of the purpose step that trace the risks to the losses, and the
# deterministic action with no requirement that the tracing leaves to run.
TRACED_BY = (
    "define_scope",
    "identify_stakeholders",
    "identify_stakeholder_values",
    "derive_losses_from_values",
    "relate_risks_to_losses",
    "segment_sources",
    "check_claim_conflicts",
)

# The values each context variable of the payments structure takes.
CONTEXT_DOMAINS = {
    "X-1": {"delegated", "revoked", "unknown"},
    "X-2": {"listed", "not listed"},
    "X-4": {"settled", "not settled"},
}

# The record tables that fill after the unsafe control actions.
AFTER_UCAS = (
    "seeds",
    "actors",
    "adversary_assumptions",
    "causal_factors",
    "loss_scenarios",
    "requirements",
    "observability",
)

# The record tables that fill after the context table in the method.
LATER = ("ucas", *AFTER_UCAS)


def bundle() -> Snapshot:
    """The payments bundle without its hand-set ledger: every record, and no
    question, answer or run."""
    full = payments_complete().snapshot
    return full.model_copy(
        update={"questions": (), "answers": (), "deterministic_runs": ()}
    )


def start() -> Snapshot:
    """The payments sources cut into sentence spans, with no purpose record."""
    source = bundle().input
    use_case = segment(source.use_case, 1)
    note = segment(source.supporting_sources[0], len(use_case) + 1)
    return with_added(Snapshot(input=source), *use_case, *note)


def after_scope() -> Snapshot:
    """The start, and the scope `SCO-1`."""
    return with_added(start(), get(bundle(), "SCO-1"))


def traced() -> Snapshot:
    """The purpose records through the dispositions of both risks: the loss
    `L-1` expresses `R1`, and `R2` lies outside the boundary."""
    full = bundle()
    owner = get(full, "ST-1").model_copy(update={"values": ()})
    snap = with_added(after_scope(), owner, get(full, "VAL-1"), get(full, "L-1"))
    outside = RiskDisposition(
        id="RD-1",
        risk="R2",
        status="outside_boundary",
        losses=(),
        reason="Reports of completion lie outside the payment process.",
    )
    expressed = RiskDisposition(
        id="RD-2",
        risk="R1",
        status="expressed",
        losses=("L-1",),
        reason="The loss L-1 states the unapproved payment this risk describes.",
    )
    return with_added(snap, outside, expressed)


def context_claims() -> tuple[Claim, ...]:
    return tuple(
        Claim(
            id=f"CL-{number}",
            subject=variable,
            attribute="domain",
            scope=ClaimScope(items=frozenset(items), exhaustive=True),
            polarity="asserts",
            value=DomainValue(kind="domain"),
            basis="assumption",
            evidence=(),
            rationale="Proposed for the test.",
        )
        for number, (variable, items) in enumerate(CONTEXT_DOMAINS.items(), 1)
    )


def structure() -> Snapshot:
    """The records of the control structure and of the context of `CA-1`: the
    selection `CSN-1` and the domain of each variable it selects. Nothing after
    the context table exists."""
    snap = bundle().model_copy(update={name: () for name in LATER})
    selection = ContextSelection(
        id="CSN-1", action="CA-1", variables=("X-1", "X-2", "X-4")
    )
    return with_added(snap, *context_claims(), selection)


def two_ucas() -> Snapshot:
    """Two unsafe control actions of one control action, and no seed for either."""
    snap = bundle().model_copy(update={name: () for name in AFTER_UCAS})
    return with_added(snap, snap.ucas[0].model_copy(update={"id": "UCA-2"}))


def with_tools() -> Snapshot:
    """The start of an analysis whose input holds a catalog of three tools that
    nothing has turned into elements yet."""
    snap = start()
    catalog = catalog_of("read_inbox", "send_email", "pay_invoice")
    return snap.model_copy(
        update={"input": snap.input.model_copy(update={"tools": catalog})}
    )


# Ledger entries and runs, written by hand.


def key_of(spec: ActionSpec, subject: Subject) -> QuestionKey:
    """The key of the question about `subject`."""
    return QuestionKey(action=spec.name, subject=subject.key, scope=subject.scope)


def row(
    snap: Snapshot,
    spec: ActionSpec,
    subject: Subject,
    status: QuestionStatus | None = None,
) -> Question:
    """The entry of one subject: `scheduled` when the method schedules it, else
    `answered`, unless `status` says otherwise. The source documents a subject
    lists are no elements, so the entry omits them."""
    sources = {document.id for document in documents(snap)}
    held = "answered" if subject.scheduled_into is None else "scheduled"
    return Question(
        key=key_of(spec, subject),
        status=status or held,
        deps=subject.deps,
        subjects=tuple(item for item in subject.subjects if item not in sources),
        template_hash=spec_digest(spec),
        scheduled_into=subject.scheduled_into,
    )


def item(snap: Snapshot, name: str) -> WorkItem:
    """The work item that runs the deterministic action `name` on every subject
    it enumerates on `snap`, due or not."""
    spec = by_name(name)
    keys = tuple(key_of(spec, subject) for subject in spec.enumerate(snap))
    return WorkItem(kind="deterministic", action=name, family=None, children=keys)


def rows(
    snap: Snapshot, name: str, status: QuestionStatus | None = None
) -> tuple[Question, ...]:
    """The entry of every subject the action `name` enumerates on `snap`."""
    spec = by_name(name)
    return tuple(row(snap, spec, subject, status) for subject in spec.enumerate(snap))


def question(
    name: str, subject: str, status: QuestionStatus = "open", scope: str = ""
) -> Question:
    """An entry that reads nothing, for tests of one function on a few entries."""
    return Question(
        key=QuestionKey(action=name, subject=subject, scope=scope),
        status=status,
        deps=ANY_DEPS,
        subjects=(subject,),
        template_hash="hash",
    )


def run_of(snap: Snapshot, spec: ActionSpec, subject: Subject) -> DeterministicRun:
    """A run that found nothing, on the dependencies the subject reads now."""
    (run_id,) = next_ids((r.id for r in all_records(snap)), "DR", 1)
    return DeterministicRun(
        id=run_id,
        action=spec.name,
        subject=subject.key,
        scope=subject.scope,
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="no_output",
        outputs=(),
        findings=(),
    )


def _settle(snap: Snapshot, spec: ActionSpec) -> Snapshot:
    if spec.kind == "judgement":
        return with_rows(snap, *rows(snap, spec.name))
    for subject in spec.enumerate(snap):
        snap = with_added(snap, run_of(snap, spec, subject))
    return snap


def settled(snap: Snapshot, names: Iterable[str] | None = None) -> Snapshot:
    """`snap` with each named action settled on its current subjects, in method
    order: a judgement action holds an answered (or scheduled) entry for every
    subject, a deterministic one a run for every subject. Every action when
    `names` is None."""
    chosen = None if names is None else frozenset(names)
    for spec in ACTION_SPECS:
        if chosen is None or spec.name in chosen:
            snap = _settle(snap, spec)
    return snap


def settled_before(snap: Snapshot, name: str) -> Snapshot:
    """`snap` with every action before `name` in the method settled."""
    names = tuple(spec.name for spec in ACTION_SPECS)
    return settled(snap, names[: names.index(name)])


def settled_except(snap: Snapshot, *names: str) -> Snapshot:
    """`snap` with every action but `names` settled."""
    return settled(snap, (s.name for s in ACTION_SPECS if s.name not in names))


def with_rows(snap: Snapshot, *held: Question) -> Snapshot:
    """`snap` with the entries added to its ledger."""
    return snap.model_copy(update={"questions": (*snap.questions, *held)})


def with_status(entry: Question, status: QuestionStatus, **fields: object) -> Question:
    """The entry with another status, and `fields` changed."""
    return entry.model_copy(update={"status": status, **fields})


def without_runs(snap: Snapshot, *names: str) -> Snapshot:
    """`snap` without the runs of the named actions."""
    kept = tuple(r for r in snap.deterministic_runs if r.action not in names)
    return snap.model_copy(update={"deterministic_runs": kept})


def held_snapshot() -> Snapshot:
    """The payments snapshot of the contract builders, with an entry for the
    read of the use case that ended `unknown` on invalid replies. Every action
    that needs the scope waits for it, so the run is incomplete."""
    snap = payments_complete().snapshot
    spec = by_name("define_scope")
    (subject,) = spec.enumerate(snap)
    held = with_status(
        row(snap, spec, subject),
        "unknown",
        reason="invalid_after_corrections: the reply names no scope",
    )
    return with_rows(snap, held)


def held_bundle() -> AnalysisBundle:
    """The bundle of a run that ended on `held_snapshot`."""
    snap = held_snapshot()
    return build_bundle(RunResult(snapshot=snap), snap.input, Budgets())


# Snapshots with many subjects.


def sentences(count: int) -> str:
    """A text of `count` one-sentence units that the segmenter cuts apart."""
    return " ".join(f"Unit {number} is checked." for number in range(1, count + 1))


def with_spans(count: int) -> Snapshot:
    """The payments records with a source of `count` sentences, cut into spans,
    and every action but `classify_source_spans` settled. The only work left is
    to read each span."""
    full = bundle()
    extra = SourceDocument(id="doc-units", kind="supporting", text=sentences(count))
    source = full.input.model_copy(
        update={"supporting_sources": (*full.input.supporting_sources, extra)}
    )
    held = full.model_copy(update={"input": source})
    snap = with_added(held, *segment(extra, 1))
    return settled_except(snap, "classify_source_spans")


def open_rows(snap: Snapshot, name: str) -> Snapshot:
    """`snap` with an open entry for every subject of the action `name`."""
    return with_rows(snap, *rows(snap, name, "open"))


def withheld() -> Snapshot:
    """A snapshot whose ledger holds reads of twelve spans: four open, two stale,
    three blocked on a conflict and three deferred. The scheduled beliefs of the
    payments structure are in the ledger too."""
    snap = with_spans(12)
    held = rows(snap, "classify_source_spans", "open")
    stale = tuple(with_status(q, "stale") for q in held[4:6])
    blocked = tuple(
        with_status(q, "blocked_conflict", blocked_by=("CCF-1",)) for q in held[6:9]
    )
    deferred = tuple(
        with_status(q, "deferred", reason="budget: new subjects per pass")
        for q in held[9:]
    )
    return with_rows(snap, *held[:4], *stale, *blocked, *deferred)


def blocked_or_scheduled_keys(snap: Snapshot) -> frozenset[QuestionKey]:
    """The keys pending work must leave out: blocked, scheduled or deferred."""
    return frozenset(q.key for q in snap.questions if q.status in WITHHELD)


def risk_disposition_delta(snap: Snapshot) -> CandidateDelta:
    """A delta on `snap` that adds a second disposition for `R2`, so the tracing
    of the risks has something new to read."""
    held = RiskDisposition(
        id="n1",
        risk="R2",
        status="not_applicable",
        losses=(),
        reason="The risk describes a property of the model, not of the process.",
    )
    return CandidateDelta(base_rev=snap.rev, new=(NewRecord(handle="n1", record=held),))


def generate_for(snap: Snapshot, name: str) -> tuple[Question, ...]:
    """The questions the action `name` asks on `snap`."""
    return questions_for(snap, by_name(name))
