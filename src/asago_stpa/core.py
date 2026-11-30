"""Compile a model's reply into a candidate delta, and apply a delta to a snapshot.

A request goes out with a prepared set of children, one per question. The reply
comes back as text. `compile_submission` reads each child on its own, so one bad
child never costs the others: a valid child becomes an answer and the delta its
action's consequence returns, an invalid one reopens its question with a
correction. The deltas of the children merge into one delta whose new elements
hold handles that never collide. `check` and `split_rejected` test that delta
on a trial snapshot before `apply` accepts it.

Handles. A consequence numbers the new elements it makes `n1`, `n2`, ... and cites
the answer that made them as `n0`. Two children of one request both start at
`n1`, so the merge renumbers each child past the handles the children before it
use and replaces its `n0` with the handle of its own answer. `allocate_handles`
then gives every handle a canonical id.

`apply` is the only way a delta reaches a snapshot. It takes the steps one by one,
each a function of its own: allocate the ids, work out what changed, mark what
read it stale, add the output, bind the answers to their questions, record the
claim conflicts the new claims make, and move to the next revision.

The consequences of the children run in order, each on the snapshot as the
children before it left it. A consequence that takes a canonical id at once, such
as a new actor, therefore sees the actors the children before it made and neither
repeats nor duplicates them.

Deterministic work follows the same rules. `run_deterministic` runs the subjects
of one work item in order, each on the snapshot as the subjects before it left it,
and merges their deltas the way the children of a request merge: each subject
cites its own run, and each run is the one the consequence returns or the one
`recorded_run` builds from what the consequence made. `pending_work` says what to
do next: deterministic work first, else the questions to ask, in batches.
`prepare` turns one judgement item into the request that asks its questions.
"""

import hashlib
import json
import re
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from functools import partial
from itertools import chain
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ValidationError

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest, Submission
from asago_stpa.aliasing import (
    AliasTable,
    ViewRefs,
    _order,
    _record_label,
    build_alias_table,
    is_handle,
    table_digest,
)
from asago_stpa.delta import CandidateDelta, Edit, NewRecord, QuestionUpdate
from asago_stpa.ids import highest_number, id_prefix, next_ids, prefix_of
from asago_stpa.ledger.generate import (
    due_deterministic,
    key_of,
    progress,
)
from asago_stpa.logic.checks import SEVERITIES, check_structure
from asago_stpa.logic.claim_state import find_conflicts
from asago_stpa.logic.current import live_snapshot
from asago_stpa.logic.judgements import canonical, with_handles
from asago_stpa.logic.ledger_state import (
    Change,
    CurrentDeps,
    collection_readers,
    mark_stale,
    refresh_blocks,
)
from asago_stpa.method.common import ANSWER_REF
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.identify_ucas import (
    CONTRADICTORY_ACTION,
    KEY_JOINER,
    contradiction_consequence,
)
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.method.replies import (
    MissingContext,
    NotApplicable,
    NotAssessable,
    Unknown,
)
from asago_stpa.method.roots import ROOT_ACTIONS
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.method.structure_sources import (
    BELIEF_UPDATES_ACTION,
    CITE_SPANS,
    NOT_ASSESSABLE_REPLY,
    with_reaching_flows,
)
from asago_stpa.model.base import (
    Frozen,
    Placeholder,
    ProvenanceRef,
    QuestionDeps,
    Record,
    SortedSet,
    deps_digest,
)
from asago_stpa.model.claims import Claim, ClaimConflict
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.ledger import (
    INVALID_AFTER_CORRECTIONS,
    TERMINAL,
    Answer,
    Budgets,
    DeterministicRun,
    Question,
    QuestionKey,
    RequestRecord,
)
from asago_stpa.model.purpose import SystemConstraint
from asago_stpa.model.requirements import Requirement
from asago_stpa.model.scenarios import ScenarioSeed
from asago_stpa.model.snapshot import (
    TABLES,
    Snapshot,
    all_records,
    find,
    with_added,
    with_recited,
    with_replaced,
)
from asago_stpa.model.structure import Belief, BeliefUpdate, ControlAction, Variable
from asago_stpa.model.ucas import UCA
from asago_stpa.prompts.render import (
    has_view,
    offered_extensions,
    remaining_extensions,
    render_request,
)
from asago_stpa.replies.compile import (
    CAUSE_PROBLEMS,
    DecodeFailure,
    PlaceholderError,
    as_context_request,
    decode,
    names_context,
    resolve_child,
    restore_branch,
)
from asago_stpa.replies.placeholders import (
    WAY_OUT_KINDS,
    WAY_OUT_STATUS,
    is_placeholder,
    non_answer_way_out,
)
from asago_stpa.replies.schema import reply_schema
from asago_stpa.reuse import kept_answer, recites, reused, without_restated
from asago_stpa.rewrite import renamed_delta, swap
from asago_stpa.views.facts import view_facts
from asago_stpa.views.project import project_live, view_ids_live

# A reply child that the reply does not hold.
_ABSENT = object()
# The request outcomes after which the same reply again is no news.
_FAILED_OUTCOMES = ("partial", "decode_failed")
# The reason a question carries after its model asked for more context.
MISSING_CONTEXT = "missing_context:"
# The correction of a reply that ends a question not applicable when the question
# always applies.
_NOT_OFFERED = (
    "not_applicable is not offered for this question; answer it from the view, "
    "or give unknown with a note or not_assessable with missing_input."
)
# The correction of the first non-answer to a root question.
_RECHECK_TEXT = (
    "The view holds {facts}. Answer the question from it. If something this "
    "question names is truly absent from the view, say exactly which: in "
    "missing_input for not_assessable, in note for unknown."
)
# The sentence that ends a correction about a field of another branch.
_STRAY_FIELD_HINT = (
    "Leave out every field that the kind you chose does not use, "
    "or set it to null, not to an empty string."
)
_VALUE_LIMIT = 40
_PLACEHOLDER = "{path}: the reply has {shown}, which has no words"
_FRAGMENT = (
    "{path}: the reply has {shown}, which stops before it says what the system must do"
)
_WRONG_ITEM = (
    "{path} is {value}, not an item. Every item of this list is an object with "
    "the fields that the schema gives; write each value inside an item, not "
    "beside the items"
)
_SPAN_ALIAS = re.compile(r"S[1-9][0-9]*")
_SPAN_KEY_HINT = (
    '{key} is a span id, not a field; write spans: ["{key}"] '
    "in the item and leave the key {key} out"
)
# The kinds that are not an answer, and the fields they own.
_NON_ANSWER_KINDS = frozenset(
    ("not_applicable", "unknown", "not_assessable", "missing_context")
)
# What a correction says of a non-answer kind: its fields, and the way out for a
# reply that meant to answer. A sample of a model that kept writing missing_context
# without needs gave an answer far more often when the text offered that way out
# than when it gave an example reply.
_KIND_SHAPE = {
    "not_applicable": (
        "A reply of kind not_applicable has only these fields: kind, reason. If the "
        "question applies to its subject, answer it."
    ),
    "unknown": (
        "A reply of kind unknown has only these fields: kind, note. If the sources "
        "settle the answer, give kind answer with it."
    ),
    "not_assessable": (
        "A reply of kind not_assessable has only these fields: kind, missing_input. "
        "If the view holds what the question needs, answer it."
    ),
    "missing_context": (
        "A reply of kind missing_context has only these fields: kind, needs (a kind "
        "of context that the request offers) and missing_input (what the view "
        'lacks), for example {"kind": "missing_context", "needs": "<a kind the '
        'request lists>", "missing_input": "<what the view lacks>"}. Fields of '
        "the answer, such as regions, belong only in a reply of kind answer. If "
        "you cannot name both, answer the question or give not_assessable with "
        'missing_input, for example {"kind": "not_assessable", "missing_input": '
        '"<what the view lacks>"}.'
    ),
}
_NEEDS_LOC = ("missing_context", "needs")
_NEEDS_HINT = "write one of the kinds of context that the request lists"
_ENVELOPE_FIELDS = frozenset(("reason", "note", "missing_input", "needs"))
# The kinds a reply may carry a whole answer under by slip.
_SLIP_KINDS = frozenset(("unknown", "not_assessable", "missing_context"))
RELABELLED_RULE = "reply.kind_relabelled"
_RELABELLED_TEXT = (
    "the reply to {key} was labelled {kind}; its complete answer was accepted as "
    "an answer"
)
_EXPLAINED_TEXT = (
    "the reply to {key} was kind {kind} with its text in explanation; the "
    "explanation was read as the text of the kind, and these fields of the answer "
    "were left out: {left}"
)
_LAST_CHANCE_TEXT = (
    "the reply to {key} was kind {kind} and no correction was left, so the question "
    "was closed as {status} with the text of that kind; these fields of the reply "
    "were left out: {left}"
)
# The kind that a non-answer reply with its text in explanation is read as.
_CARRIED_AS = {
    "not_applicable": "not_applicable",
    "unknown": "unknown",
    "not_assessable": "not_assessable",
    "missing_context": "not_assessable",
}
_CONTENT_HINT = (
    "You wrote kind {kind} and filled the answer fields; if this is your answer, "
    "write kind answer; if not, {decline}."
)
# How a reply that is no answer declines, by the way out of its action.
_DECLINE = {
    WAY_OUT_STATUS: "keep kind answer and write not_assessable in status",
    WAY_OUT_KINDS: "reply with one of the non-answer kinds that the request lists "
    "and leave the answer fields out",
}
_DECLINE_NOT_APPLICABLE = (
    "keep kind not_applicable and write only the fields kind and reason, with the "
    "reason in reason"
)
_ANSWER_FIELD_HINT = (
    "{path}: you chose kind {kind}, which has no field {field}. If {field} is "
    "your answer, give kind answer with it; otherwise leave {field} out"
)
# The field of each non-answer that says why.
_REASON_FIELD = {
    "not_applicable": "reason",
    "unknown": "note",
    "not_assessable": "missing_input",
}
# The error types of a list or tuple field that got something else.
_LIST_TYPES = ("tuple_type", "list_type", "set_type", "frozen_set_type")
# A list field that got one value. The error names no item type, so the text
# does not say which fields an item has; for an object it shows the keys the
# reply wrote.
_NOT_A_LIST = (
    "{path}: the reply has {shown}, but this field takes a list; when there is "
    "one item, write a one-item list, such as {example}"
)
_NOT_A_LIST_OBJECT = (
    "{path}: the reply has {shown}, but this field takes a list of objects; when "
    "there is one item, write a one-item list with the object inside it, "
    "such as {example}"
)
# What to write in a text field that got null, by field name.
_NULL_TEXT = {
    "missing_input": "write text that names what the view lacks, not null",
    "": "write text, not null",
}
_BLOCKING = frozenset(rule.name for rule in RULES if rule.blocking)
CONFLICT_RULE = "claims.conflicting"
# What one request of each family covers, by the name of the family.
_FAN_OUT: dict[str | None, str] = {f.name: f.fan_out for f in FAMILIES}


class StaleBase(ValueError):
    """A delta prepared on another revision than the snapshot it meets."""


class PreparedChild(Frozen):
    """One question of a request, read on a snapshot: what the harness knows
    about it, the action that asks it and the subject the snapshot enumerates
    for it. `subject` is None when the snapshot no longer enumerates one."""

    info: ChildInfo
    spec: ActionSpec
    subject: Subject | None


class PreparedRequest(Frozen):
    """A request as the engine prepared it, with what the engine needs to read
    the reply: the questions it asks (`children`, with `child_info` holding what
    the harness knows of each, in the same order), the aliases, and the
    extensions its views were widened with. The kinds of context a reply may ask
    for are those that the action of each child offers. `rendered` is the part an
    acquirer sees.

    The action and the subject of a question follow from its key, so the request
    holds neither.
    """

    request_id: str
    family: str
    children: tuple[QuestionKey, ...]
    child_info: tuple[ChildInfo, ...]
    extensions: SortedSet
    system: str
    user: str
    reply_schema: dict[str, Any]
    aliases: AliasTable
    base_rev: int
    prompt_hash: str
    attempt: int

    def rendered(self) -> RenderedRequest:
        """The request an acquirer carries to a model. Its schema hash is the
        digest of the reply schema in canonical form."""
        return RenderedRequest(
            request_id=self.request_id,
            family=self.family,
            children=tuple(key.text() for key in self.children),
            child_info=self.child_info,
            alias_labels=tuple((e.alias, e.label) for e in self.aliases.entries),
            system=self.system,
            user=self.user,
            reply_schema=self.reply_schema,
            prompt_hash=self.prompt_hash,
            schema_hash=_digest(canonical(self.reply_schema)),
            alias_hash=table_digest(self.aliases),
            base_rev=self.base_rev,
            attempt=self.attempt,
        )


class CheckReport(Frozen):
    """What a delta would add to the structure findings: every new finding, and
    those that block the delta. The findings carry handles `n1`, `n2`, ... and
    name the new elements of the delta by their handles."""

    blocking: tuple[Finding, ...]
    findings: tuple[Finding, ...]


class Round(Frozen):
    """What every child of one reply shares: the request, the correction bound
    and whether the reply repeats a failed one."""

    prepared: PreparedRequest
    max_corrections: int
    repeated: bool


class ChildOutcome(Frozen):
    """What one child of a reply comes to.

    `update` is the child's own question update. `delta` holds what its
    consequence made, with handles renumbered into the request. `handles` is
    how many handles the child uses, and `failed` says the reply was no valid
    answer. `after` is the trial snapshot with the child's output, None when it
    has none.
    """

    key: QuestionKey
    update: QuestionUpdate
    delta: CandidateDelta = CandidateDelta()
    handles: int = 0
    failed: bool = False
    after: Snapshot | None = None


# Canonical ids.


def _made(delta: CandidateDelta) -> tuple[Record, ...]:
    """The records a delta adds besides its answers."""
    return (
        *(n.record for n in delta.new),
        *delta.claims,
        *delta.findings,
        *delta.runs,
    )


def _held(delta: CandidateDelta) -> tuple[Record, ...]:
    """The records a delta adds, in the order they take ids."""
    return (*_made(delta), *delta.answers)


def _handles_of(delta: CandidateDelta) -> tuple[str, ...]:
    """The handles of the delta's records, in numeric order."""
    found = {record.id for record in _held(delta) if is_handle(record.id)}
    return tuple(sorted(found, key=lambda handle: int(handle[1:])))


def _canonical_ids(snap: Snapshot, delta: CandidateDelta) -> dict[str, str]:
    """The canonical id of each record that holds a handle, by that handle.

    A record whose id is canonical keeps it, and the new ids skip it. Records of
    one type number in the order the delta holds them. A handle that names two
    records raises `ValueError`.
    """
    records = _held(delta)
    taken = [record.id for record in all_records(snap)]
    taken.extend(r.id for r in records if not is_handle(r.id))
    mapping: dict[str, str] = {}
    highest: dict[str, int] = {}
    for record in records:
        if not is_handle(record.id):
            continue
        if record.id in mapping:
            raise ValueError(f"the handle {record.id} names two records")
        prefix = prefix_of(type(record).__name__)
        if prefix not in highest:
            highest[prefix] = highest_number(taken, prefix)
        highest[prefix] += 1
        mapping[record.id] = f"{prefix}-{highest[prefix]}"
    return mapping


def _sole(delta: CandidateDelta, mapping: Mapping[str, str]) -> dict[str, str]:
    """What the pending reference `n0` stands for: the answer or the run of the
    delta, when it holds exactly one."""
    sole = (("answer", delta.answers), ("deterministic", delta.runs))
    return {
        kind: mapping.get(items[0].id, items[0].id)
        for kind, items in sole
        if len(items) == 1
    }


def _allocated(
    snap: Snapshot, delta: CandidateDelta, mapping: Mapping[str, str]
) -> CandidateDelta:
    return renamed_delta(snap, delta, swap(mapping), _sole(delta, mapping))


def allocate_handles(snap: Snapshot, delta: CandidateDelta) -> CandidateDelta:
    """The delta with a canonical id for every handle.

    The new id follows the highest id of its prefix that the snapshot or the
    delta holds. Every reference to a handle follows it: reference fields, claim
    scopes, the outputs of runs, provenance and the values of edits. The pending
    reference `n0` becomes the id of the delta's only answer, or of its only run.
    Raises `ValueError` when `n0` is cited and the delta holds no such single
    answer or run.
    """
    return _allocated(snap, delta, _canonical_ids(snap, delta))


# Adding the output of a delta.


def _fresh(records: Iterable[Record]) -> None:
    for record in records:
        if record.rev != 0:
            raise ValueError(f"{record.id} is new, so it starts at revision 0")


def _revised(snap: Snapshot, edit: Edit) -> Record:
    record = find(snap, edit.id)
    if record is None:
        raise ValueError(f"{edit.id} is not a record of the snapshot")
    if record.rev != edit.rev:
        raise ValueError(f"{edit.id} is at revision {record.rev}, not {edit.rev}")
    data = json.loads(record.model_dump_json())
    data.update({name: json.loads(value) for name, value in edit.fields})
    data["rev"] = record.rev if recites(edit) else record.rev + 1
    return type(record).model_validate(data)


def add_outputs(snap: Snapshot, delta: CandidateDelta) -> Snapshot:
    """The snapshot with the records, claims, findings, runs and answers of an
    allocated delta, its edits applied and its request recorded.

    A new record starts at revision 0. An edit names the revision it changes: it
    gives the record the new field values and the next revision. An edit that only
    cites the record again changes nothing a reader sees, so the record keeps its
    revision and what rests on that revision stays. Raises
    `ValueError` for a record that is not new, an id the snapshot holds, an edit
    of a record that is missing or at another revision.
    """
    records = _held(delta)
    _fresh(records)
    snap = with_added(snap, *records)
    for edit in delta.edits:
        edited = _revised(snap, edit)
        snap = (
            with_recited(snap, edited) if recites(edit) else with_replaced(snap, edited)
        )
    if delta.request is None:
        return snap
    return snap.model_copy(update={"requests": (*snap.requests, delta.request)})


def _advanced(snap: Snapshot, delta: CandidateDelta) -> Snapshot:
    return add_outputs(snap, allocate_handles(snap, delta))


# The checks of a delta.


def _signature(finding: Finding) -> tuple[str, tuple[str, ...], str]:
    return finding.rule, finding.subjects, finding.message


# The statuses of a finding that a run does not report again.
_HELD = frozenset({"open", "accepted"})


def _unheld(snap: Snapshot, raw: CandidateDelta) -> CandidateDelta:
    """The delta without the findings `snap` already holds, and without a finding
    the delta holds twice.

    An open or an accepted finding of `snap` holds each finding of the delta that
    has its rule, subjects and message, so a check that runs again reports a cause
    once, and a finding a person accepted stays accepted. A stale or a resolved
    finding holds none: its cause is still there, so the run reports it again as
    a fresh open finding. Of several findings of the delta that share a rule,
    subjects and message, the first stays. A run that reports nothing new is
    recorded as `no_output`.
    """
    seen = {_signature(f) for f in snap.findings if f.status in _HELD}
    kept: list[Finding] = []
    for finding in raw.findings:
        if _signature(finding) not in seen:
            seen.add(_signature(finding))
            kept.append(finding)
    return raw.model_copy(update={"findings": tuple(kept)})


def check(snap: Snapshot, delta: CandidateDelta) -> CheckReport:
    """The structure findings that adding the delta to `snap` would add.

    The delta goes on a trial snapshot, which `snap` itself never becomes. The
    report holds the findings the trial has and `snap` has not, numbered `n1`,
    `n2`, ..., and those whose rule blocks. Their subjects name the new elements
    of the delta by the handles the delta holds. They read nothing: what the trial
    holds, its ids and revisions, no snapshot ever holds.
    """
    mapping = _canonical_ids(snap, delta)
    trial = add_outputs(snap, _allocated(snap, delta, mapping))
    held = {_signature(f) for f in check_structure(snap)}
    new = tuple(f for f in check_structure(trial) if _signature(f) not in held)
    back = {new_id: handle for handle, new_id in mapping.items()}
    named = tuple(
        f.model_copy(
            update={
                "subjects": tuple(back.get(s, s) for s in f.subjects),
                "dependencies": QuestionDeps(),
            }
        )
        for f in with_handles(new)
    )
    return CheckReport(
        blocking=tuple(f for f in named if f.rule in _BLOCKING), findings=named
    )


def _maker(record: Record, answers: frozenset[str]) -> str | None:
    """The answer that a record cites as the one that made it."""
    cited = (p.ref for p in record.derived_from if p.kind == "answer")
    return next((ref for ref in cited if ref in answers), None)


def _cited_answer(edit: Edit, answers: frozenset[str]) -> str | None:
    """The answer that the new provenance of an edit cites, or None. An edit that
    only cites a record again names no revision of its answer, so its provenance
    says whose it is."""
    cited = json.loads(dict(edit.fields).get("derived_from", "[]"))
    return next(
        (
            ref["ref"]
            for ref in cited
            if ref["kind"] == "answer" and ref["ref"] in answers
        ),
        None,
    )


def _owners(delta: CandidateDelta) -> dict[str, str]:
    """The answer that made each record, by the id of the record; an answer
    makes itself. An edit belongs to the answer that names the edited record
    and revision."""
    answers = frozenset(answer.id for answer in delta.answers)
    owners = {answer: answer for answer in answers}
    made = ((record.id, _maker(record, answers)) for record in _made(delta))
    owners.update({record: owner for record, owner in made if owner is not None})
    for answer in delta.answers:
        for ref in answer.derived_from:
            owners.setdefault(ref.ref, answer.id)
    for edit in delta.edits:
        cited = _cited_answer(edit, answers)
        if cited is not None:
            owners.setdefault(edit.id, cited)
    return owners


def _without[R: Record](
    records: Iterable[R], owners: Mapping[str, str], rejected: frozenset[str]
) -> tuple[R, ...]:
    return tuple(r for r in records if owners.get(r.id) not in rejected)


def corrected(
    attempts: int,
    max_corrections: int,
    key: QuestionKey,
    problem: str,
    reason: str | None = None,
) -> QuestionUpdate:
    """The update of a question whose reply is no valid answer: it reopens with
    the problem as its correction until it has had `max_corrections` of them,
    then it ends unknown."""
    if attempts >= correction_limit(attempts, max_corrections):
        reason = f"{INVALID_AFTER_CORRECTIONS}: {problem}"
        return QuestionUpdate(key=key, status="unknown", reason=reason)
    return QuestionUpdate(key=key, status="open", reason=reason, correction=problem)


def _reopened(
    snap: Snapshot,
    max_corrections: int,
    update: QuestionUpdate,
    reasons: Mapping[str, str],
) -> QuestionUpdate:
    if update.answer not in reasons:
        return update
    attempts = _attempts(snap, update.key)
    return corrected(attempts, max_corrections, update.key, reasons[update.answer])


def _corrections(owners: Mapping[str, str], report: CheckReport) -> dict[str, str]:
    """The messages of the blocking findings, joined, for each answer whose
    output they name."""
    reasons: dict[str, list[str]] = {}
    for finding in report.blocking:
        for subject in finding.subjects:
            if subject in owners:
                reasons.setdefault(owners[subject], []).append(finding.message)
    return {
        answer: "; ".join(dict.fromkeys(texts)) for answer, texts in reasons.items()
    }


def split_rejected(
    snap: Snapshot,
    delta: CandidateDelta,
    report: CheckReport,
    max_corrections: int = Budgets().max_corrections,
) -> CandidateDelta:
    """The delta without the children whose output a blocking finding names.

    Each such child loses its answer, records, claims, findings and edits. Its
    question reopens with the messages of the findings as the correction, until
    it has had `max_corrections` of them; then it ends unknown. The other
    children stay.
    """
    owners = _owners(delta)
    joined = _corrections(owners, report)
    if not joined:
        return delta
    rejected = frozenset(joined)
    return delta.model_copy(
        update={
            "answers": _without(delta.answers, owners, rejected),
            "new": tuple(
                n for n in delta.new if owners.get(n.record.id) not in rejected
            ),
            "claims": _without(delta.claims, owners, rejected),
            "findings": _without(delta.findings, owners, rejected),
            "runs": _without(delta.runs, owners, rejected),
            "edits": tuple(e for e in delta.edits if owners.get(e.id) not in rejected),
            "question_updates": tuple(
                _reopened(snap, max_corrections, u, joined)
                for u in delta.question_updates
            ),
            "request": _partial(delta.request),
        }
    )


def _partial(record: RequestRecord | None) -> RequestRecord | None:
    if record is None or record.outcome != "applied":
        return record
    return record.model_copy(update={"outcome": "partial"})


# Compiling a reply.


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _question_of(snap: Snapshot, key: QuestionKey) -> Question | None:
    return next((q for q in snap.questions if q.key == key), None)


def _attempts(snap: Snapshot, key: QuestionKey) -> int:
    question = _question_of(snap, key)
    return 0 if question is None else question.attempts


def _item_text(item: Any, spans_missing: frozenset[tuple] = frozenset()) -> str:
    """One validation error as `path: message`. A null where the answer needs a
    list or a text says what to write instead: the wire schema lets those fields
    be null, so the model's own message would not tell it what is wrong."""
    path = ".".join(str(step) for step in item["loc"])
    if (named := _named_text(path, item)) is not None:
        return named
    if _is_span_key(item):
        key = item["loc"][-1]
        if tuple(item["loc"][:-1]) in spans_missing:
            return f"{path}: " + _SPAN_KEY_HINT.format(key=key)
        return (
            f"{path}: {key} is a span id, not a field; write it inside a list of spans"
        )
    if item["input"] is not None:
        return _given_text(path, item)
    if item["type"] in _LIST_TYPES:
        return (
            f"{path}: write a list, with [] when it has no items; null is not allowed"
        )
    if item["type"] == "string_type":
        return f"{path}: {_NULL_TEXT.get(item['loc'][-1], _NULL_TEXT[''])}"
    return f"{path}: {item['msg']}"


def _named_text(path: str, item: Any) -> str | None:
    """The text of an error that has its own wording, or None."""
    if _is_answer_field(item):
        kind, field = item["loc"]
        return _ANSWER_FIELD_HINT.format(path=path, kind=kind, field=field)
    if item["type"] == "missing" and tuple(item["loc"]) == _NEEDS_LOC:
        return f"{path}: Field required ({_NEEDS_HINT})"
    if _is_wrong_item(item):
        return _WRONG_ITEM.format(path=path, value=_quoted(item["input"]))
    return None


def _given_text(path: str, item: Any) -> str:
    """A non-null value that failed: a list field that got a single value says
    to write a one-item list, with the value inside it; any other error keeps the
    message of the model."""
    if item["type"] not in _LIST_TYPES:
        return f"{path}: {item['msg']}"
    value = item["input"]
    if isinstance(value, dict):
        return _NOT_A_LIST_OBJECT.format(
            path=path, shown="an object", example=_object_example(value)
        )
    example = json.dumps(_cut(value) if isinstance(value, str) else value)
    return _NOT_A_LIST.format(path=path, shown=_quoted(value), example=f"[{example}]")


def _object_example(value: dict) -> str:
    """A one-item list that holds an object with the keys of `value`."""
    fields = ", ".join(f"{json.dumps(str(key))}: ..." for key in value)
    return "[{" + fields + "}]"


def _problem(error: ValueError, bare: bool = False) -> str:
    """The text of an error, as one line the model can act on. A `bare` reply
    says in one sentence what to write instead (see `_with_clash`), so the
    field errors and the hints about its stray fields would pull the other way
    and are left out."""
    if isinstance(error, PlaceholderError):
        return _placeholder_text(error)
    if not isinstance(error, ValidationError):
        return str(error)
    if bare:
        return ""
    items = error.errors()
    missing = frozenset(
        tuple(i["loc"][:-1])
        for i in items
        if i["type"] == "missing" and i["loc"][-1:] == ("spans",)
    )
    text = "; ".join(_item_text(i, missing) for i in items)
    hints = _hints(items)
    return f"{text}. {' '.join(hints)}" if hints else text


def _placeholder_text(error: PlaceholderError) -> str:
    """One clause for each field that holds a placeholder, then the way out."""
    clauses = [
        _PLACEHOLDER.format(path=path, shown=_quoted(text))
        for path, text in error.found
    ] + [
        _FRAGMENT.format(path=path, shown=_quoted(text))
        for path, text in error.fragments
    ]
    return "; ".join((*clauses, error.way_out))


def _hints(items: list[Any]) -> list[str]:
    """The sentences that follow the errors: the general hint for a field of
    another branch, and for each non-answer kind that has a field it does not use
    or lacks one it needs, the exact shape of that kind."""
    strays = any(_is_stray(i) and not _is_answer_field(i) for i in items)
    hints = [_STRAY_FIELD_HINT] if strays else []
    return hints + _shapes(items)


def _shapes(items: list[Any]) -> list[str]:
    """One sentence for each non-answer kind whose reply has a field it does not
    use or lacks one it needs: the fields of the kind and the way out."""
    kinds = dict.fromkeys(
        i["loc"][0]
        for i in items
        if len(i["loc"]) == 2
        and i["loc"][0] in _NON_ANSWER_KINDS
        and i["type"] in ("extra_forbidden", "missing")
    )
    return [_KIND_SHAPE[kind] for kind in kinds]


def _is_wrong_item(item: Any) -> bool:
    """Whether the error item is a list item that is not an object, where the
    list holds objects."""
    return (
        item["type"] in ("model_type", "dict_type")
        and isinstance(item["loc"][-1], int)
        and not isinstance(item["input"], dict | None)
    )


def _cut(text: str) -> str:
    return text if len(text) <= _VALUE_LIMIT else text[:_VALUE_LIMIT] + "..."


def _quoted(value: Any) -> str:
    """The offending value, named by its type and cut to a short text."""
    if isinstance(value, str):
        return f'the string "{_cut(value)}"'
    if isinstance(value, bool | int | float):
        return f"the value {value}"
    return "a list" if isinstance(value, list) else f"a {type(value).__name__}"


def _is_span_key(item: Any) -> bool:
    """Whether the error item is a key that is a span alias, such as S11, where
    the item has the field spans."""
    key = item["loc"][-1] if item["loc"] else None
    return (
        item["type"] == "extra_forbidden"
        and isinstance(key, str)
        and _SPAN_ALIAS.fullmatch(key) is not None
    )


def _is_answer_field(item: Any) -> bool:
    """Whether the error item is a field of the answer on a non-answer: the
    model chose a kind that has no such field, so it may have meant to answer."""
    return (
        _is_stray(item)
        and item["loc"][0] in _NON_ANSWER_KINDS
        and item["loc"][1] not in _ENVELOPE_FIELDS
    )


def _is_stray(item: Any) -> bool:
    """Whether the error item is a field of another branch: a branch tag and a
    field name that the branch does not allow."""
    return item["type"] == "extra_forbidden" and len(item["loc"]) == 2


def _check_info(prepared: PreparedRequest) -> None:
    """Raises `ValueError` unless the children of the request and their info
    name the same questions in the same order."""
    if tuple(info.key for info in prepared.child_info) != prepared.children:
        raise ValueError(
            f"the children and the child_info of {prepared.request_id} "
            "name different questions"
        )


def _children(snap: Snapshot, prepared: PreparedRequest) -> tuple[PreparedChild, ...]:
    """The children of the request as `snap` has them: each with its action and
    the subject that action enumerates for the question.

    A child whose question `snap` no longer asks has no subject. Raises
    `ValueError` when the children and their info disagree, and `KeyError` for
    an action no method defines.
    """
    _check_info(prepared)
    found = _enumerated(snap, prepared.children)
    return tuple(
        PreparedChild(
            info=info, spec=by_name(info.key.action), subject=found.get(info.key)
        )
        for info in prepared.child_info
    )


def _repeats(snap: Snapshot, prepared: PreparedRequest, digest: str) -> bool:
    """Whether the reply is the one that the last request for these children got,
    and that request did not settle them."""
    previous = next(
        (r for r in reversed(snap.requests) if r.children == prepared.children), None
    )
    return (
        previous is not None
        and previous.reply_digest == digest
        and previous.outcome in _FAILED_OUTCOMES
    )


def identical_failure(key: QuestionKey) -> ChildOutcome:
    """The outcome of a child whose reply fails the way the last one did: the
    question ends unknown, because asking again gets the same reply."""
    update = QuestionUpdate(key=key, status="unknown", reason="identical_failure")
    return ChildOutcome(key=key, update=update, failed=True)


def correction_limit(attempts: int, max_corrections: int) -> int:
    """The attempts at which a question that fails again ends unknown. A question
    with at most `max_corrections` attempts is in its first chain and ends at
    `max_corrections`. One above that is in the chain of its fresh ask, which the
    ledger marks by setting attempts to `max_corrections + 1` (see
    `ledger.generate.reopen_for_fresh_ask`), and it ends once it has had
    `max_corrections` corrections of its own."""
    if attempts <= max_corrections:
        return max_corrections
    return 2 * max_corrections + 1


def invalid_outcome(
    snap: Snapshot,
    rnd: Round,
    key: QuestionKey,
    problem: str,
    reason: str | None = None,
) -> ChildOutcome:
    """The outcome of a child whose reply is no valid answer.

    The question reopens with the problem as its correction, until it has had
    `max_corrections` of them (see `correction_limit`: its fresh ask has its own
    chain); then it ends unknown. A reply that repeats a
    failed one ends it unknown at once. The reopened question keeps `reason`, so
    that a view widened by an earlier ask stays widened.
    """
    if rnd.repeated:
        return identical_failure(key)
    attempts = _attempts(snap, key)
    update = corrected(attempts, rnd.max_corrections, key, problem, reason)
    return ChildOutcome(key=key, update=update, failed=True)


class RepeatedAsk(ValueError):
    """A reply that asks for context after the view already holds what an earlier
    ask brought. `kept` is the reason that leaves the view widened."""

    def __init__(self, held: str) -> None:
        super().__init__(
            f"The view already holds the context you asked for ({held}). Answer "
            "the question from the view. If the view still lacks something, end "
            "the question with not_assessable and name in missing_input what is "
            "missing, or with unknown and say in the note what the sources leave "
            "open."
        )
        self.kept = f"{MISSING_CONTEXT}{held}"


def missing_context_outcome(
    rnd: Round, child: PreparedChild, content: MissingContext
) -> ChildOutcome:
    """The outcome of a child whose reply asks for more context.

    The first ask reopens the question, which the next request answers with the
    context. Raises `ValueError` for context the action of the child does not
    offer (the kinds are those of its reply schema, whatever the request was
    widened with), and `RepeatedAsk` for an ask from a child whose view was
    already widened. An ask that names no missing input is read as it stands.
    """
    key, needs = child.info.key, content.needs
    offered = offered_extensions(rnd.prepared.family, child.spec)
    if needs not in offered:
        options = ", ".join(sorted(offered)) or "none"
        raise ValueError(f"needs {needs!r} is not offered; the options are: {options}")
    if child.info.widened:
        raise RepeatedAsk(child.info.widened[0])
    reason = f"{MISSING_CONTEXT}{needs}"
    update = QuestionUpdate(key=key, status="open", reason=reason)
    return ChildOutcome(key=key, update=update)


def _payload(content: BaseModel) -> str:
    return canonical(json.loads(content.model_dump_json()))


def _answer_record(
    rnd: Round,
    key: QuestionKey,
    content: BaseModel,
    handle: str,
    derived: tuple[ProvenanceRef, ...] = (),
) -> Answer:
    payload = _payload(content)
    return Answer(
        id=handle,
        question=key,
        request_id=rnd.prepared.request_id,
        content_digest=_digest(payload),
        payload_json=payload,
        premises=QuestionDeps(),
        derived_from=derived,
    )


def non_answer_outcome(
    rnd: Round, child: PreparedChild, content: BaseModel, used: int
) -> ChildOutcome:
    """The outcome of a child that is not applicable, unknown or not assessable.

    The question takes that status with the reason the reply gives, and the
    reply is kept as an answer. No consequence runs.
    """
    key, handle = child.info.key, f"n{used + 1}"
    status = content.kind  # type: ignore[attr-defined]
    reason = getattr(content, _REASON_FIELD[status])
    update = QuestionUpdate(key=key, status=status, answer=handle, reason=reason)
    delta = CandidateDelta(answers=(_answer_record(rnd, key, content, handle),))
    return ChildOutcome(key=key, update=update, delta=delta, handles=1)


def _canonical_choices(
    content: BaseModel,
    restrictions: tuple[tuple[str, tuple[str, ...]], ...],
    aliases: AliasTable,
) -> BaseModel:
    """The content with each restricted field that holds a tool alias holding
    the tool's id. Another value, such as `none_bound`, stays as it is."""
    tools = frozenset(aliases.enum("tool"))
    held = ((field, getattr(content, field, None)) for field, _ in restrictions)
    changes = {
        field: aliases.resolve(value, "tool")
        for field, value in held
        if isinstance(value, str) and value in tools
    }
    return content.model_copy(update=changes)


def _edit_refs(edits: Iterable[Edit]) -> tuple[ProvenanceRef, ...]:
    """The records an answer revised, at the revisions its edits make. The
    answer rests on those revisions: it stays available until another step moves
    the record on, and never goes stale through its own edit.

    A record the answer only cites again is not one it revised: that edit leaves
    the revision as it is, and the answer names none.
    """
    return tuple(
        ProvenanceRef(kind="record", ref=e.id, rev=e.rev + 1)
        for e in edits
        if not recites(e)
    )


def _moved_on(ref: ProvenanceRef, revised: Mapping[str, int]) -> ProvenanceRef:
    """The reference at the revision an edit makes, when it names a record at the
    revision the edit changes."""
    if ref.kind == "record" and revised.get(ref.ref) == ref.rev:
        return ref.model_copy(update={"rev": ref.rev + 1})
    return ref


def _edit_moved(edit: Edit, revised: Mapping[str, int]) -> Edit:
    """The edit, when it only cites a record again, with the references of its new
    provenance at the revisions the delta makes."""
    if not recites(edit):
        return edit
    fields = tuple(
        (name, canonical([_moved_json(ref, revised) for ref in json.loads(value)]))
        for name, value in edit.fields
    )
    return edit.model_copy(update={"fields": fields})


def _moved_json(ref: Any, revised: Mapping[str, int]) -> Any:
    return _moved_on(ProvenanceRef.model_validate(ref), revised).model_dump(mode="json")


def _cites_edits(delta: CandidateDelta) -> CandidateDelta:
    """The delta whose records cite each record it edits at the revision the edit
    makes.

    A consequence cites the records it read, and an edit moves one of them on. A
    record that kept the revision before the edit would be stale on arrival, and
    everything that rests on it unavailable. An edit that only cites a record again
    moves the references of its provenance the same way.
    """
    revised = {edit.id: edit.rev for edit in delta.edits if not recites(edit)}

    def moved[R: Record](record: R) -> R:
        refs = tuple(_moved_on(ref, revised) for ref in record.derived_from)
        return record.model_copy(update={"derived_from": refs})

    return delta.model_copy(
        update={
            "edits": tuple(_edit_moved(e, revised) for e in delta.edits),
            "new": tuple(
                NewRecord(handle=n.handle, record=moved(n.record)) for n in delta.new
            ),
            "claims": tuple(map(moved, delta.claims)),
            "findings": tuple(map(moved, delta.findings)),
            "runs": tuple(map(moved, delta.runs)),
        }
    )


def _shifted(
    snap: Snapshot, raw: CandidateDelta, used: int
) -> tuple[CandidateDelta, str]:
    """The delta with its handles moved past the `used` handles of the children
    before, and the handle of its answer, which the pending reference becomes."""
    handles = _handles_of(raw)
    mapping = {handle: f"n{used + n}" for n, handle in enumerate(handles, 1)}
    answer = f"n{used + len(handles) + 1}"
    renamed = renamed_delta(snap, raw, swap(mapping), {"answer": answer})
    return _cites_edits(renamed), answer


def _kept_outcome(
    snap: Snapshot, key: QuestionKey, kept: Answer, raw: CandidateDelta
) -> ChildOutcome:
    """The outcome of a child whose question keeps `kept`, the answer it has: no
    answer and no handle, and the records it states again cite `kept`."""
    renamed = renamed_delta(snap, raw, swap({}), {"answer": kept.id})
    delta = without_restated(snap, _cites_edits(renamed))
    return ChildOutcome(
        key=key,
        update=QuestionUpdate(key=key, status="answered", answer=kept.id),
        delta=delta,
        handles=0,
        after=_advanced(snap, delta),
    )


def _relabel_finding(
    key: QuestionKey, message: str, raw: CandidateDelta, subjects: tuple[str, ...]
) -> Finding:
    """The review finding of a reply that was read other than as it was labelled.
    It reads nothing, so it stays open, and it has a handle past those of `raw`."""
    handles = _handles_of(raw)
    last = int(handles[-1][1:]) if handles else 0
    spec = {rule.name: rule.kind for rule in RULES}
    return Finding(
        id=f"n{last + 1}",
        rule=RELABELLED_RULE,
        kind=spec[RELABELLED_RULE],  # type: ignore[arg-type]
        severity=dict(SEVERITIES)[spec[RELABELLED_RULE]],  # type: ignore[arg-type]
        subjects=subjects,
        dependencies=QuestionDeps(),
        status="open",
        message=message,
        derived_from=(ANSWER_REF,),
    )


def _held_subjects(snap: Snapshot, child: PreparedChild) -> tuple[str, ...]:
    """The elements the question of `child` is about that `snap` holds."""
    subject = child.subject
    held = () if subject is None else subject.subjects
    return tuple(s for s in held if find(snap, s) is not None)


def answer_outcome(
    snap: Snapshot,
    rnd: Round,
    child: PreparedChild,
    content: BaseModel,
    used: int,
    relabelled: str | None = None,
) -> ChildOutcome:
    """The outcome of a child that answers: the answer, and what the consequence
    of the action makes of it, on `snap` as the children before left it.

    `used` handles belong to those children. A finding the consequence reports
    that `snap` already holds is not reported again, as in a check that runs
    again, and neither is a record that the newest earlier answer to the question
    made (see `reused`). A question that its current answer already answers keeps
    it when the reply says the same and nothing else is new (see `kept_answer`).
    Raises `ValueError` when the consequence refuses the answer or its output does
    not fit `snap`. `relabelled` is the kind the reply gave, when this answer was
    read from a reply of that kind: the outcome then holds a review finding.
    """
    key = child.info.key
    bound = _canonical_choices(content, child.info.restrictions, rnd.prepared.aliases)
    made = _unheld(snap, child.spec.consequence(snap, child.subject, bound))
    if relabelled is not None:
        text = _RELABELLED_TEXT.format(
            key=f"{key.action} {key.subject}", kind=relabelled
        )
        found = (
            *made.findings,
            _relabel_finding(key, text, made, _held_subjects(snap, child)),
        )
        made = made.model_copy(update={"findings": found})
    raw = reused(snap, key, made) if child.spec.dedupes else made
    kept = (
        kept_answer(snap, key, _digest(_payload(bound)), raw)
        if child.spec.dedupes
        else None
    )
    if kept is not None:
        return _kept_outcome(snap, key, kept, raw)
    shifted, handle = _shifted(snap, raw, used)
    answer = _answer_record(rnd, key, bound, handle, _edit_refs(shifted.edits))
    delta = shifted.model_copy(update={"answers": (answer,)})
    return ChildOutcome(
        key=key,
        update=QuestionUpdate(key=key, status="answered", answer=handle),
        delta=delta,
        handles=len(_handles_of(raw)) + 1,
        after=_advanced(snap, delta),
    )


def _as_asked(
    rnd: Round, child: PreparedChild, payload: dict[str, Any]
) -> dict[str, Any]:
    """The child, read as a request for context when a non-answer names a kind
    of context its action offers and its view lacks. A family without a view
    offers nothing, so its non-answer stays a non-answer."""
    if not names_context(payload) or not has_view(rnd.prepared.family):
        return payload
    offered = offered_extensions(rnd.prepared.family, child.spec)
    return as_context_request(payload, offered, child.info.widened)


def _content_of(rnd: Round, child: PreparedChild, payload: Any) -> BaseModel:
    """The typed content of one child, with its aliases resolved.

    Raises `ValueError` (an `AliasError`, a `RestrictionError`, a
    `PlaceholderError` or a pydantic `ValidationError` among them) when the child
    is no valid reply.
    """
    if payload is _ABSENT:
        raise ValueError(f"the reply holds no child {child.info.child!r}")
    if not isinstance(payload, dict):
        raise ValueError(f"the child {child.info.child!r} is not a JSON object")
    answer = child.spec.answer
    if answer is None:
        raise ValueError(f"{child.spec.name} is deterministic and takes no reply")
    restored = restore_branch(_as_asked(rnd, child, payload), answer)
    content = resolve_child(
        answer, restored, rnd.prepared.aliases, child.info.restrictions
    )
    if isinstance(content, NotApplicable) and not child.spec.not_applicable:
        raise ValueError(_NOT_OFFERED)
    return content


class SecondChance(ValueError):
    """A non-answer to a root question that has had no second chance. The message
    says what the view holds, and `kept` is the reason the question already
    carries, so that a view widened by an earlier ask stays widened."""

    def __init__(self, message: str, kept: str | None) -> None:
        super().__init__(message)
        self.kept = kept


def _chance_left(snap: Snapshot, rnd: Round, key: QuestionKey) -> bool:
    """Whether the root question still has its second chance: it is the
    question's first correction, and the `max_corrections` bound allows one. It
    counts corrections and not a mark in the reason, since a reply for more
    context replaces the reason and would give the chance again."""
    held = _question_of(snap, key)
    return held is not None and held.attempts == 0 and rnd.max_corrections >= 1


def _second_chance(
    snap: Snapshot, rnd: Round, child: PreparedChild, content: BaseModel
) -> None:
    """Raises `SecondChance` when `content` is the first non-answer to a root
    question and the view of the question holds something to name. The question
    then reopens with that message as its correction (see `invalid_outcome`)."""
    key = child.info.key
    if (
        not isinstance(content, Unknown | NotAssessable)
        or key.action not in ROOT_ACTIONS
    ):
        return
    if not _chance_left(snap, rnd, key):
        return
    refs = view_ids_live(
        live_snapshot(snap), rnd.prepared.family, key, frozenset(child.info.widened)
    )
    facts = view_facts(refs, rnd.prepared.aliases)
    if facts is not None:
        held = _question_of(snap, key)
        raise SecondChance(_RECHECK_TEXT.format(facts=facts), held.reason)


def _outcome_of(
    snap: Snapshot, rnd: Round, child: PreparedChild, content: BaseModel, used: int
) -> ChildOutcome:
    if isinstance(content, MissingContext):
        return missing_context_outcome(rnd, child, content)
    if isinstance(content, child.spec.answer.content):  # type: ignore[union-attr]
        return answer_outcome(snap, rnd, child, content, used)
    _second_chance(snap, rnd, child, content)
    return non_answer_outcome(rnd, child, content, used)


def _no_longer_asked(key: QuestionKey) -> str:
    return f"{key.action} no longer asks about {key.subject!r} (scope {key.scope!r})"


def child_outcome(
    snap: Snapshot, rnd: Round, child: PreparedChild, payload: Any, used: int
) -> ChildOutcome:
    """The outcome of one child of the reply, whatever it holds.

    `payload` is the child as the reply has it, or an absent value. A child that
    cannot be read, whose consequence raises a `ValueError` or whose subject
    `snap` no longer enumerates is invalid and reopens its question; nothing the
    child does reaches the others.
    """
    try:
        if child.subject is None:
            raise ValueError(_no_longer_asked(child.info.key))
        if (read := _explained_outcome(snap, rnd, child, payload, used)) is not None:
            return read
        if (read := _relabelled_outcome(snap, rnd, child, payload, used)) is not None:
            return read
        content = _content_of(rnd, child, payload)
        return _outcome_of(snap, rnd, child, content, used)
    except ValueError as error:
        kept = error.kept if isinstance(error, RepeatedAsk | SecondChance) else None
        action = child.info.key.action
        bare = _is_bare_clash(payload, action)
        problem = _with_offer(snap, rnd, child, _problem(error, bare))
        if action == BELIEF_UPDATES_ACTION:
            problem = with_reaching_flows(snap, child.info.key.subject, problem)
        problem = _with_clash(problem, payload, action)
        problem = _with_content_hint(problem, payload, child)
        return _closed_outcome(snap, rnd, child, payload, used, (problem, kept))


def _closed_outcome(
    snap: Snapshot,
    rnd: Round,
    child: PreparedChild,
    payload: Any,
    used: int,
    invalid: tuple[str, str | None],
) -> ChildOutcome:
    """The outcome of a child whose reply is no valid answer (see
    `invalid_outcome`; `invalid` is its problem and kept reason). When that
    reply would end the question unknown, because no correction is left or the
    reply repeats a failed one, and the reply is a non-answer with valid text of
    its own kind, the question ends with that non-answer instead."""
    key = child.info.key
    attempts = _attempts(snap, key)
    last = rnd.repeated or attempts >= correction_limit(attempts, rnd.max_corrections)
    if last and (read := _declined_outcome(snap, rnd, child, payload, used)):
        return read
    return invalid_outcome(snap, rnd, key, *invalid)


def _is_bare_clash(payload: Any, action: str | None) -> bool:
    """Whether the reply to a belief update writes a non-answer kind with status
    not_assessable, a reply that should be the bare answer."""
    return (
        action == BELIEF_UPDATES_ACTION
        and isinstance(payload, dict)
        and payload.get("kind") in _NON_ANSWER_KINDS
        and payload.get("status") == "not_assessable"
    )


def _kind_words(payload: Any) -> dict[str, str]:
    """The fields of a reply of a non-answer kind that hold a word of a kind, or
    are the status: the kind copied into a field of the answer."""
    if not isinstance(payload, dict) or payload.get("kind") not in _NON_ANSWER_KINDS:
        return {}
    fields = {k: v for k, v in payload.items() if k != "kind"}
    return {k: v for k, v in fields.items() if _holds_kind_word(k, v)}


def _holds_kind_word(field: str, value: Any) -> bool:
    """Whether a field of the answer holds a word of a kind, or is the status."""
    if field in _ENVELOPE_FIELDS or not isinstance(value, str):
        return False
    return field == "status" or value in _NON_ANSWER_KINDS


def _filled_content(payload: dict[str, Any]) -> bool:
    """Whether a reply fills a field of the answer: a field that is neither the
    kind nor of the envelope, and holds something."""
    return any(
        value not in (None, "", [], {})
        for field, value in payload.items()
        if field != "kind" and field not in _ENVELOPE_FIELDS
    )


def _slipped(payload: Any) -> bool:
    """Whether the reply gives one of the kinds a slip can carry, and fills the
    answer fields, and no text of the envelope and no kind word."""
    return (
        isinstance(payload, dict)
        and payload.get("kind") in _SLIP_KINDS
        and _filled_content(payload)
        and not any(payload.get(field) for field in _ENVELOPE_FIELDS)
        and not _kind_words(payload)
    )


def _relabelled_outcome(
    snap: Snapshot, rnd: Round, child: PreparedChild, payload: Any, used: int
) -> ChildOutcome | None:
    """The outcome of a reply that holds a whole answer under a non-answer kind
    and says nothing else, read as that answer; None when the reply is no such
    slip or its answer fails (the content model, the restrictions of the child or
    the consequence). The outcome holds a review finding."""
    if not _slipped(payload) or _explains(child):
        return None
    try:
        content = _content_of(rnd, child, {**payload, "kind": "answer"})
        return answer_outcome(snap, rnd, child, content, used, payload["kind"])
    except ValueError:
        return None


def _explains(child: PreparedChild) -> bool:
    """Whether the answer of the child has an `explanation` field. A reply to it
    that declines writes its reason there, so a non-answer kind keeps its label
    and its explanation is the text of that kind."""
    answer = child.spec.answer
    return answer is not None and "explanation" in answer.content.model_fields


def _carries(payload: Any, child: PreparedChild) -> bool:
    """Whether `payload` is a non-answer reply of a kind that its action offers,
    to an action with an explanation field, with no text in the envelope."""
    return (
        isinstance(payload, dict)
        and payload.get("kind") in _CARRIED_AS
        and _explains(child)
        and (payload["kind"] != "not_applicable" or bool(child.spec.not_applicable))
        and not any(payload.get(field) for field in _ENVELOPE_FIELDS)
    )


def _carried(payload: Any, child: PreparedChild) -> tuple[str, str] | None:
    """The kind that a non-answer reply with its text in `explanation` is read
    as, and that text; None when the reply is no such reply: it gives another
    kind, an action that does not offer not_applicable or has no explanation
    field, a text of the envelope, or an explanation that holds no words. A reply
    of kind missing_context names no context, so it is read as not_assessable."""
    if not _carries(payload, child):
        return None
    text = payload.get("explanation")
    ok = isinstance(text, str) and text.strip() and not is_placeholder(text)
    return (_CARRIED_AS[payload["kind"]], text) if ok else None


def _left_out(payload: dict[str, Any], used: str = "explanation") -> tuple[str, ...]:
    """The fields that the reply fills besides its kind and the field `used`, the
    one whose text the question takes."""
    return tuple(
        field
        for field, value in payload.items()
        if field not in ("kind", used) and value not in (None, "", [], {})
    )


def _explained_outcome(
    snap: Snapshot, rnd: Round, child: PreparedChild, payload: Any, used: int
) -> ChildOutcome | None:
    """The outcome of a non-answer reply that writes its text in the explanation
    field: the question takes the status of the kind with that text as its note,
    reason or missing input, and a review finding names the fields of the answer
    left out. None when the reply is no such reply or the text is not valid."""
    if (carried := _carried(payload, child)) is None:
        return None
    status, reason = carried
    how = (_EXPLAINED_TEXT, "explanation")
    return _read_as(snap, rnd, child, payload, used, (status, reason), how)


def _declined_outcome(
    snap: Snapshot, rnd: Round, child: PreparedChild, payload: Any, used: int
) -> ChildOutcome | None:
    """The outcome of a reply that ends its question on invalid replies, when the
    reply is a non-answer with the text of its own kind and also fills fields of
    the answer: the question ends with that kind and text, and a review finding
    names the fields left out. None when the reply is no such reply."""
    if (declined := _declined(payload)) is None:
        return None
    how = (_LAST_CHANCE_TEXT, _REASON_FIELD[declined[0]])
    return _read_as(snap, rnd, child, payload, used, declined, how)


def _declined(payload: Any) -> tuple[str, str] | None:
    """The kind and text of a non-answer reply that gives the text of its kind
    (a note for unknown, a missing input for not_assessable and for
    missing_context, which names no context, and a reason for not_applicable)
    with words in it, and also fills a field of the answer; None for any other
    reply."""
    if (
        not isinstance(payload, dict)
        or payload.get("kind") not in _CARRIED_AS
        or not _filled_content(payload)
    ):
        return None
    status = _CARRIED_AS[payload["kind"]]
    text = payload.get(_REASON_FIELD[status])
    ok = isinstance(text, str) and text.strip() and not is_placeholder(text)
    return (status, text) if ok else None


def _read_as(
    snap: Snapshot,
    rnd: Round,
    child: PreparedChild,
    payload: dict[str, Any],
    used: int,
    carried: tuple[str, str],
    how: tuple[str, str],
) -> ChildOutcome | None:
    """The outcome of the non-answer of kind `status` with the text `reason`
    that the reply holds, and the finding of the fields left out; None when that
    non-answer is not valid for the child."""
    status, reason = carried
    template, field = how
    try:
        read = {"kind": status, _REASON_FIELD[status]: reason}
        content = _content_of(rnd, child, read)
    except ValueError:
        return None
    key = child.info.key
    left = ", ".join(_left_out(payload, field)) or "none"
    text = template.format(
        key=f"{key.action} {key.subject}",
        kind=payload["kind"],
        status=status,
        left=left,
    )
    raw = CandidateDelta()
    finding = _relabel_finding(key, text, raw, _held_subjects(snap, child))
    shifted, handle = _shifted(
        snap, raw.model_copy(update={"findings": (finding,)}), used
    )
    answer = _answer_record(rnd, key, content, handle)
    delta = shifted.model_copy(update={"answers": (answer,)})
    update = QuestionUpdate(key=key, status=status, answer=handle, reason=reason)
    return ChildOutcome(key=key, update=update, delta=delta, handles=2)


def _with_content_hint(problem: str, payload: Any, child: PreparedChild) -> str:
    """`problem` and, when the reply gives a non-answer kind and fills the answer
    fields, the sentence that says to write kind answer, or to decline the way
    the action of the child declines (see `non_answer_way_out`)."""
    if (
        isinstance(payload, dict)
        and payload.get("kind") in _NON_ANSWER_KINDS
        and _filled_content(payload)
        and not _kind_words(payload)
    ):
        way = non_answer_way_out(child.spec.answer.content)  # type: ignore[union-attr]
        decline = _DECLINE[way]
        if payload["kind"] == "not_applicable" and way == WAY_OUT_KINDS:
            decline = _DECLINE_NOT_APPLICABLE
        text = _CONTENT_HINT.format(kind=payload["kind"], decline=decline)
        return f"{problem}. {text}" if problem else text
    return problem


def _with_clash(problem: str, payload: Any, action: str | None = None) -> str:
    """`problem` and, when the reply gives a non-answer kind and also a status or
    a field that holds a word of a kind, the sentence that says the word goes in
    that field and the kind is answer. A model that copies the status into kind
    ends each of these questions unknown, since the kind and the status share
    their words (not_assessable). A belief update that is not assessable gets
    one sentence with the simplest valid reply, in place of the hints about its
    stray fields."""
    if _is_bare_clash(payload, action):
        lead = f"{problem}. " if problem else ""
        return (
            f"{lead}You wrote kind {payload['kind']}; kind is answer here, and the "
            "word not_assessable goes in status: write kind answer, with "
            f"not_assessable in status; the simplest reply is {NOT_ASSESSABLE_REPLY}"
        )
    return _with_word_clash(problem, payload)


def _with_word_clash(problem: str, payload: Any) -> str:
    """`problem` and the sentence for a field of a non-answer reply that holds a
    word of a kind or a status."""
    if not isinstance(payload, dict) or payload.get("kind") not in _NON_ANSWER_KINDS:
        return problem
    words = _kind_words(payload)
    if not words:
        return problem
    field, value = next(iter(words.items()))
    return (
        f"{problem}. You wrote kind {payload['kind']}; kind is answer here, and the "
        f"word {value} goes in {field}: write kind answer with {field} {value}"
    )


def _with_offer(snap: Snapshot, rnd: Round, child: PreparedChild, problem: str) -> str:
    """`problem` and, when it asks for sentences, the ones the view holds."""
    if CITE_SPANS not in problem:
        return problem
    refs = view_ids_live(
        live_snapshot(snap),
        rnd.prepared.family,
        child.info.key,
        frozenset(child.info.widened),
    )
    facts = view_facts(refs, rnd.prepared.aliases)
    return problem if facts is None else f"{problem} The view holds {facts}."


def _outcomes(
    snap: Snapshot, rnd: Round, children: Mapping[str, Any]
) -> tuple[ChildOutcome, ...]:
    """The outcome of each child in request order. Each child's consequence runs
    on the snapshot with the output of the children before it."""
    trial, used, found = snap, 0, []
    for child in _children(snap, rnd.prepared):
        payload = children.get(child.info.child, _ABSENT)
        outcome = child_outcome(trial, rnd, child, payload, used)
        trial = trial if outcome.after is None else outcome.after
        used += outcome.handles
        found.append(outcome)
    return tuple(found)


# One answer for the questions of a seed whose path the sources leave open.


def _open_seed(snap: Snapshot, subject: str) -> bool:
    seed = find(snap, subject)
    return isinstance(seed, ScenarioSeed) and any(
        isinstance(part, Placeholder) for part in (seed.flows, seed.path)
    )


def _same_gap(members: list[ChildOutcome]) -> bool:
    return (
        all(o.update.status == "not_assessable" for o in members)
        and len({o.update.reason for o in members}) == 1
    )


def _discharged(outcome: ChildOutcome, kept: QuestionKey) -> ChildOutcome:
    update = QuestionUpdate(
        key=outcome.key, status="answered", discharged_by=kept.text()
    )
    return ChildOutcome(key=outcome.key, update=update)


def _collapsed(
    snap: Snapshot, outcomes: tuple[ChildOutcome, ...]
) -> tuple[ChildOutcome, ...]:
    """The outcomes, with the children of an open seed that all lack the same
    input answered once.

    The first child keeps its answer. The others end answered and name its
    question as what discharged them. Children that differ in what they lack, or
    any child that says more, stay as they are.
    """
    groups: dict[tuple[str, str], list[ChildOutcome]] = {}
    for outcome in outcomes:
        groups.setdefault((outcome.key.action, outcome.key.subject), []).append(outcome)
    kept = {
        group: members[0].key
        for group, members in groups.items()
        if _open_seed(snap, group[1]) and _same_gap(members)
    }

    def collapse(outcome: ChildOutcome) -> ChildOutcome:
        first = kept.get((outcome.key.action, outcome.key.subject))
        if first is None or first == outcome.key:
            return outcome
        return _discharged(outcome, first)

    return tuple(collapse(outcome) for outcome in outcomes)


# Merging the outcomes.


def _union(changes: Iterable[Change]) -> Change:
    held = tuple(changes)
    return Change(
        **{
            name: frozenset().union(*(getattr(change, name) for change in held))
            for name in Change.model_fields
        }
    )


def _joined(parts: tuple[CandidateDelta, ...], name: str) -> tuple[Any, ...]:
    return tuple(chain.from_iterable(getattr(part, name) for part in parts))


def outcomes_delta(
    prepared: PreparedRequest,
    outcomes: tuple[ChildOutcome, ...],
    record: RequestRecord,
) -> CandidateDelta:
    """One delta for the outcomes of a request, in request order, with the
    request recorded. The handles of the children do not collide."""
    parts = tuple(outcome.delta for outcome in outcomes)
    updates = chain.from_iterable(
        (o.update, *o.delta.question_updates) for o in outcomes
    )
    return CandidateDelta(
        request_id=prepared.request_id,
        content_digest=record.reply_digest,
        base_rev=prepared.base_rev,
        answers=_joined(parts, "answers"),
        new=_joined(parts, "new"),
        claims=_joined(parts, "claims"),
        edits=_joined(parts, "edits"),
        question_updates=tuple(updates),
        findings=_joined(parts, "findings"),
        runs=_joined(parts, "runs"),
        request=record,
        change=_union(part.change for part in parts),
    )


def _record(
    prepared: PreparedRequest,
    submission: Submission,
    outcome: str,
    unknown: tuple[str, ...] = (),
) -> RequestRecord:
    return RequestRecord(
        request_id=prepared.request_id,
        family=prepared.family,
        children=prepared.children,
        attempt=prepared.attempt,
        acquirer=submission.acquirer,
        model_profile=submission.model_profile,
        input_tokens=submission.usage.input_tokens,
        output_tokens=submission.usage.output_tokens,
        transport_retries=submission.transport_retries,
        outcome=outcome,  # type: ignore[arg-type]
        reply_digest=_digest(submission.content),
        unknown_children=unknown,
    )


def _round(
    snap: Snapshot,
    prepared: PreparedRequest,
    submission: Submission,
    max_corrections: int,
) -> Round:
    _check_info(prepared)
    if submission.request_id != prepared.request_id:
        raise ValueError(
            f"the submission answers {submission.request_id}, not {prepared.request_id}"
        )
    digest = _digest(submission.content)
    return Round(
        prepared=prepared,
        max_corrections=max_corrections,
        repeated=_repeats(snap, prepared, digest),
    )


def compile_submission(
    snap: Snapshot,
    prepared: PreparedRequest,
    submission: Submission,
    max_corrections: int = Budgets().max_corrections,
) -> CandidateDelta | DecodeFailure:
    """The delta of a reply, or the failure that says the reply holds no children.

    Each expected child is read on its own (see `child_outcome`), so the valid
    children apply while the invalid ones reopen their questions. A child the
    request did not ask for touches no question; the record lists its name. The
    request is `applied` when every child was valid and `partial` otherwise.
    Raises `ValueError` when the submission answers another request.
    """
    rnd = _round(snap, prepared, submission, max_corrections)
    names = tuple(info.child for info in prepared.child_info)
    reply = decode(submission.content, names, prepared.request_id, submission.detail)
    if isinstance(reply, DecodeFailure):
        return reply
    children = reply["children"]
    outcomes = _collapsed(snap, _outcomes(snap, rnd, children))
    unknown = tuple(sorted(set(children) - set(names)))
    verdict = "partial" if any(o.failed for o in outcomes) else "applied"
    record = _record(prepared, submission, verdict, unknown)
    return outcomes_delta(prepared, outcomes, record)


def failure_delta(
    snap: Snapshot,
    prepared: PreparedRequest,
    failure: DecodeFailure,
    submission: Submission,
    max_corrections: int = Budgets().max_corrections,
) -> CandidateDelta:
    """The delta of a reply that holds no children: every question reopens with
    the problem as its correction, or ends unknown when it has had its
    corrections or the reply repeats the failed one. It changes nothing else."""
    rnd = _round(snap, prepared, submission, max_corrections)
    generic = (
        f"the reply was not valid JSON for the schema: {'; '.join(failure.problems)}"
    )
    problem = CAUSE_PROBLEMS[failure.cause] if failure.cause else generic
    outcomes = tuple(
        invalid_outcome(snap, rnd, key, problem) for key in prepared.children
    )
    verdict = "identical_failure" if rnd.repeated else "decode_failed"
    return outcomes_delta(prepared, outcomes, _record(prepared, submission, verdict))


# Applying a delta.


def _identity(delta: CandidateDelta) -> str | None:
    """What marks the submission of a delta as applied, or None for a delta that
    names no request: such a delta never counts as applied twice."""
    if not delta.request_id:
        return None
    return f"{delta.request_id}|{delta.content_digest}"


def already_applied(snap: Snapshot, delta: CandidateDelta) -> bool:
    """Whether the snapshot holds the submission of the delta already."""
    identity = _identity(delta)
    return identity is not None and identity in snap.applied_submissions


def _edited(snap: Snapshot, delta: CandidateDelta) -> tuple[Record, ...]:
    """The records the delta edits, as the snapshot holds them."""
    found = (find(snap, edit.id) for edit in delta.edits)
    return tuple(record for record in found if record is not None)


def _tables(records: Iterable[Record]) -> frozenset[str]:
    """The names of the snapshot tables that hold `records`."""
    return frozenset(name for r in records for name, kind in TABLES if type(r) is kind)


def _changed(snap: Snapshot, delta: CandidateDelta) -> tuple[Record, ...]:
    """The records the delta edits in more than their provenance.

    An edit that only cites the records again alters nothing a reader sees, so
    it moves no table and no claim pair.
    """
    edits = tuple(
        edit
        for edit in delta.edits
        if any(name != "derived_from" for name, _ in edit.fields)
    )
    return _edited(snap, delta.model_copy(update={"edits": edits}))


def change_of(snap: Snapshot, delta: CandidateDelta) -> Change:
    """What an allocated delta changes, in the terms a question's dependencies
    use: the new and edited records, the subject and attribute of each new or
    edited claim, and the tables they sit in. It adds what the delta itself
    says it changes.

    An edit that only changes the provenance of a record names the record but
    neither its table nor its claim pair, so a question that read the table
    stays settled when its siblings cite what they made again.
    """
    made = tuple(new.record for new in delta.new)
    edited = _edited(snap, delta)
    altered = _changed(snap, delta)
    claims = (*delta.claims, *(r for r in altered if isinstance(r, Claim)))
    return _union(
        (
            Change(
                records=frozenset(r.id for r in (*made, *edited)),
                claim_pairs=frozenset(f"{c.subject}|{c.attribute}" for c in claims),
                collections=_tables((*made, *claims, *altered)),
            ),
            delta.change,
        )
    )


def _enumerated(
    snap: Snapshot, keys: Iterable[QuestionKey]
) -> dict[QuestionKey, Subject]:
    """What each action of `keys` enumerates on `snap`, by question."""
    return _enumerated_on(live_snapshot(snap), keys)


def _enumerated_on(
    live: Snapshot, keys: Iterable[QuestionKey]
) -> dict[QuestionKey, Subject]:
    """What each action of `keys` enumerates on `live`, the live snapshot of
    the snapshot the questions are asked on."""
    found: dict[QuestionKey, Subject] = {}
    for action in dict.fromkeys(key.action for key in keys):
        for subject in by_name(action).enumerate(live):
            key = QuestionKey(action=action, subject=subject.key, scope=subject.scope)
            found[key] = subject
    return found


def _attempts_after(question: Question, update: QuestionUpdate, orphaned: bool) -> int:
    """The attempts of the question once the update applies: none for a question
    that goes stale from another status, one more for a correction, else the
    same."""
    if orphaned and question.status != "stale":
        return 0
    return question.attempts + (update.correction is not None)


def _rebound(
    question: Question, update: QuestionUpdate, subject: Subject | None
) -> Question:
    """The question as the update leaves it.

    A question that ends settled reads what its subject reads now, or goes
    stale when no action enumerates the subject any more. A correction counts
    as one more attempt. A question that goes stale from another status has its
    attempts back at none.
    """
    settled = update.status in TERMINAL
    orphaned = settled and subject is None
    changes: dict[str, Any] = {
        "status": "stale" if orphaned else update.status,
        "answer": update.answer,
        "reason": update.reason,
        "correction": update.correction,
        "discharged_by": update.discharged_by,
        "attempts": _attempts_after(question, update, orphaned),
    }
    if settled and subject is not None:
        changes["deps"] = subject.deps
    return question.model_copy(update=changes)


def _questions_after(
    snap: Snapshot,
    updates: Iterable[QuestionUpdate],
    subjects: Mapping[QuestionKey, Subject],
) -> tuple[Question, ...]:
    held = {question.key: question for question in snap.questions}
    for update in updates:
        if update.key not in held:
            raise ValueError(f"the ledger holds no question {update.key.text()}")
        held[update.key] = _rebound(held[update.key], update, subjects.get(update.key))
    return tuple(held.values())


def _bound(answer: Answer, deps: QuestionDeps, new: bool) -> Answer:
    """The answer resting on `deps`.

    A question that keeps its answer rests it on what the question reads now. The
    answer's `derived_from` cites the revisions of the records it was made from,
    and later steps have moved those records on: a citation of a revision that is
    gone reads as stale, which would make the answer, and every record that cites
    it, unavailable although the reply and what the question reads are as they
    were. A new reply of the same words would cite no revision that its own
    records revised, so the kept answer cites none."""
    held = {"premises": deps}
    return answer.model_copy(update=held if new else {**held, "derived_from": ()})


def _answers_after(
    snap: Snapshot, delta: CandidateDelta, subjects: Mapping[QuestionKey, Subject]
) -> tuple[Answer, ...]:
    premises = {
        u.answer: subjects[u.key].deps
        for u in delta.question_updates
        if u.answer is not None and u.key in subjects
    }
    new = {answer.id for answer in delta.answers}
    return tuple(
        _bound(a, premises[a.id], a.id in new) if a.id in premises else a
        for a in snap.answers
    )


def bind_answers(snap: Snapshot, delta: CandidateDelta) -> Snapshot:
    """The snapshot with each question updated and the answer it names bound.

    `snap` already holds the output of the delta. Each action the updates name
    enumerates its subjects on `snap`, so an answer's premises and its
    question's dependencies are what the subject reads after the delta, and an
    answer is no staler for its own revisions. A question that keeps its answer
    binds that answer again, and the answer cites no revision. Raises
    `ValueError` when an update names a question the ledger does not hold.
    """
    subjects = _enumerated(snap, (u.key for u in delta.question_updates))
    return snap.model_copy(
        update={
            "questions": _questions_after(snap, delta.question_updates, subjects),
            "answers": _answers_after(snap, delta, subjects),
        }
    )


def _conflict_finding(handle: str, conflict: ClaimConflict) -> Finding:
    kind = {rule.name: rule.kind for rule in RULES}[CONFLICT_RULE]
    claims = ", ".join(claim_id for claim_id, _ in conflict.claims)
    pair = f"{conflict.subject}|{conflict.attribute}"
    return Finding(
        id=handle,
        rule=CONFLICT_RULE,
        kind=kind,
        severity=dict(SEVERITIES)[kind],  # type: ignore[arg-type]
        subjects=(conflict.subject,),
        dependencies=QuestionDeps(claims=frozenset({pair})),
        status="open",
        message=f"{conflict.id}: the claims {claims} on the {conflict.attribute} "
        f"of {conflict.subject} cannot all hold together.",
    )


def record_conflicts(snap: Snapshot) -> Snapshot:
    """The snapshot with each claim conflict that no open conflict records yet,
    and one blocking finding for each."""
    found = find_conflicts(snap)
    ids = next_ids((f.id for f in snap.findings), prefix_of("Finding"), len(found))
    findings = tuple(map(_conflict_finding, ids, found))
    return with_added(snap, *found, *findings)


def finish(snap: Snapshot, delta: CandidateDelta) -> Snapshot:
    """The snapshot at the next revision, with the submission of the delta
    marked as applied."""
    identity = _identity(delta)
    applied = snap.applied_submissions
    return snap.model_copy(
        update={
            "rev": snap.rev + 1,
            "applied_submissions": applied
            if identity is None
            else applied | {identity},
        }
    )


def _answered(delta: CandidateDelta) -> frozenset[QuestionKey]:
    """The questions the delta answers, which its own change must not stale."""
    kept = (u.key for u in delta.question_updates if u.answer is not None)
    return frozenset((*(answer.question for answer in delta.answers), *kept))


def _current_deps(
    snap: Snapshot,
    change: Change,
    exclude: frozenset[QuestionKey],
    delta: CandidateDelta,
) -> CurrentDeps:
    """What the questions that `change` touches through a collection name alone
    read once `delta` is in, by question.

    Only the actions of those questions enumerate their subjects, on the
    snapshot the delta leaves: the output added, the answers bound and the
    claim conflicts recorded. A question whose subject no action enumerates
    any more has no entry.
    """
    keys = collection_readers(snap, change, exclude)
    if not keys:
        return {}
    after = record_conflicts(bind_answers(add_outputs(snap, delta), delta))
    return {key: subject.deps for key, subject in _enumerated(after, keys).items()}


def _applied(snap: Snapshot, delta: CandidateDelta) -> Snapshot:
    """The steps of `apply` after the checks, in order."""
    allocated = allocate_handles(snap, delta)
    change, exclude = change_of(snap, allocated), _answered(allocated)
    current = _current_deps(snap, change, exclude, allocated)
    marked = mark_stale(snap, change, exclude, current)
    bound = bind_answers(add_outputs(marked, allocated), allocated)
    return finish(refresh_blocks(record_conflicts(bound)), allocated)


def apply(snap: Snapshot, delta: CandidateDelta) -> Snapshot:
    """The snapshot with the delta applied.

    A delta whose submission the snapshot holds changes nothing, so applying
    one twice is safe. Otherwise the delta must be prepared on the revision of
    `snap`, or this raises `StaleBase`: a delta from an older revision may name
    questions and records that have moved, and one from a later revision cannot
    belong to this snapshot. The steps then run in order: allocate the ids
    (`allocate_handles`), mark the questions that read what the delta changes
    stale (`change_of`; a question that reads a collection goes stale only when
    its dependencies after the delta differ in digest), add the output
    (`add_outputs`), bind the answers (`bind_answers`), record the new claim
    conflicts (`record_conflicts`), block the questions that wait on a conflict
    and move to the next revision (`finish`).
    """
    if already_applied(snap, delta):
        return snap
    if delta.base_rev != snap.rev:
        raise StaleBase(
            f"the delta was prepared on revision {delta.base_rev}, "
            f"but the snapshot is at revision {snap.rev}"
        )
    return _applied(snap, delta)


# Deterministic work.


class WorkItem(Frozen):
    """One unit of work for the runner.

    A deterministic item names the `action` and the subjects to run, as keys. A
    judgement item names the `family` whose request carries its children; the
    children may belong to several actions of that family, so `action` is None.
    """

    kind: Literal["judgement", "deterministic"]
    action: str | None
    family: str | None
    children: tuple[QuestionKey, ...]


def _free_handle(raw: CandidateDelta) -> str:
    """A handle that no record of the delta holds."""
    handles = _handles_of(raw)
    return f"n{int(handles[-1][1:]) + 1}" if handles else "n1"


def _outputs(raw: CandidateDelta) -> tuple[str, ...]:
    """What the delta adds or revises besides findings: records, claims, then
    the records it edits."""
    return (
        *(n.record.id for n in raw.new),
        *(c.id for c in raw.claims),
        *(e.id for e in raw.edits),
    )


def _after_edits(deps: QuestionDeps, edits: Iterable[Edit]) -> QuestionDeps:
    """The reads of a run with each record at the revision its own edits make, so
    the run rests on the records it revised and never goes stale through its own
    edit, as an answer does not (`_edit_refs`)."""
    revised = {edit.id: edit.rev for edit in edits if not recites(edit)}
    moved = tuple(
        (item, rev + 1 if revised.get(item) == rev else rev)
        for item, rev in deps.records
    )
    return deps.model_copy(update={"records": moved})


def recorded_run(
    spec: ActionSpec, subject: Subject, raw: CandidateDelta
) -> DeterministicRun:
    """The run that records `spec` on `subject`, whose consequence returned
    `raw`: a free handle, what the subject read, and `produced` with the ids of
    its output when the consequence added or revised anything, `no_output`
    when it added nothing. A revision of a record counts as output. The run
    rests on the records it read at the revision its own edits make; its input
    digest is the digest of what it read, so the run that comes after an edit
    reads the record again."""
    outputs = _outputs(raw)
    findings = tuple(f.id for f in raw.findings)
    return DeterministicRun(
        id=_free_handle(raw),
        action=spec.name,
        subject=subject.key,
        scope=subject.scope,
        deps=_after_edits(subject.deps, raw.edits),
        input_digest=deps_digest(subject.deps),
        outcome="produced" if outputs or findings else "no_output",
        outputs=outputs,
        findings=findings,
    )


def _with_run(
    spec: ActionSpec, subject: Subject, raw: CandidateDelta
) -> CandidateDelta:
    """The delta with the run of its subject: the runs the consequence returns,
    else the one `recorded_run` builds."""
    if raw.runs:
        return raw
    return raw.model_copy(update={"runs": (recorded_run(spec, subject, raw),)})


def _subject_of(snap: Snapshot, spec: ActionSpec, key: QuestionKey) -> Subject:
    live = live_snapshot(snap)
    if spec.locate is not None:
        subject = spec.locate(live, key.subject)
        if subject is not None and subject.scope == key.scope:
            return subject
    found = (
        s for s in spec.enumerate(live) if (s.key, s.scope) == (key.subject, key.scope)
    )
    subject = next(found, None)
    if subject is None:
        raise ValueError(f"{key.text()} is no subject of {spec.name} on this snapshot")
    return subject


def _stepped(
    snap: Snapshot, spec: ActionSpec, subject: Subject, used: int
) -> tuple[CandidateDelta, int]:
    """The delta of one subject on `snap`, its handles moved past the `used`
    handles of the subjects before and its pending reference `n0` made the
    handle of its own run, and the number of handles it holds."""
    raw = _with_run(spec, subject, _unheld(snap, spec.consequence(snap, subject)))
    handles = _handles_of(raw)
    mapping = {handle: f"n{used + n}" for n, handle in enumerate(handles, 1)}
    shifted = renamed_delta(snap, raw, swap(mapping), _sole(raw, mapping))
    return shifted, len(handles)


def _run_all(
    snap: Snapshot, spec: ActionSpec, keys: tuple[QuestionKey, ...]
) -> tuple[tuple[Subject, ...], tuple[CandidateDelta, ...]]:
    """The subjects the keys name and their deltas. Each consequence runs on the
    snapshot with the output of the subjects before it."""
    trial, used = snap, 0
    subjects: list[Subject] = []
    deltas: list[CandidateDelta] = []
    for key in keys:
        subject = _subject_of(trial, spec, key)
        delta, count = _stepped(trial, spec, subject, used)
        trial = _advanced(trial, delta)
        used += count
        subjects.append(subject)
        deltas.append(delta)
    return tuple(subjects), tuple(deltas)


def _fingerprint(parts: list[str]) -> str:
    return _digest(json.dumps(parts))


def _answered_rows(
    snap: Snapshot, keys: tuple[QuestionKey, ...]
) -> tuple[QuestionUpdate, ...]:
    """The update that settles each key the ledger holds a row for."""
    held = {question.key for question in snap.questions}
    return tuple(QuestionUpdate(key=k, status="answered") for k in keys if k in held)


def _deterministic_spec(item: WorkItem) -> ActionSpec:
    if item.kind != "deterministic" or item.action is None:
        raise ValueError("only a deterministic item that names an action runs")
    spec = by_name(item.action)
    if spec.kind != "deterministic":
        raise ValueError(f"{spec.name} is a judgement action, not a deterministic one")
    return spec


def _bounded(spec: ActionSpec, max_corrections: int) -> ActionSpec:
    """The spec, with the check that reopens a question for a correction told how
    many corrections a question may have."""
    if spec.name != CONTRADICTORY_ACTION:
        return spec
    bound = partial(contradiction_consequence, max_corrections=max_corrections)
    return spec.model_copy(update={"consequence": bound})


def run_deterministic(
    snap: Snapshot,
    item: WorkItem,
    *,
    max_corrections: int = Budgets().max_corrections,
) -> CandidateDelta:
    """The delta of a deterministic item: the output and the run of each subject.

    The consequences run in order, each on the snapshot as the subjects before it
    left it, so a subject that numbers its records after the ones that exist sees
    the ones the subjects before it made. Every subject has one run: the one its
    consequence returns, else the one built from its output. The delta names its
    request after the subjects, whose keys name the action, and its content after
    what each subject reads, so applying it again changes nothing. A ledger row of
    a subject's key is answered. The check of contradictory judgements reopens a
    question for at most `max_corrections` corrections. Raises `ValueError` for an
    item that is not deterministic or names a subject the snapshot does not
    enumerate.
    """
    spec = _bounded(_deterministic_spec(item), max_corrections)
    subjects, deltas = _run_all(snap, spec, item.children)
    texts = [key.text() for key in item.children]
    return CandidateDelta(
        request_id="det-" + _fingerprint(texts)[:16],
        content_digest=_fingerprint([deps_digest(s.deps) for s in subjects]),
        base_rev=snap.rev,
        new=_joined(deltas, "new"),
        claims=_joined(deltas, "claims"),
        edits=_joined(deltas, "edits"),
        question_updates=(
            *_answered_rows(snap, item.children),
            *_joined(deltas, "question_updates"),
        ),
        findings=_joined(deltas, "findings"),
        runs=_joined(deltas, "runs"),
        change=_union(d.change for d in deltas),
    )


# What to do next.


def deterministic_items(snap: Snapshot) -> tuple[WorkItem, ...]:
    """One item for each deterministic action with a subject due, in method
    order, naming the due subjects."""
    due = due_deterministic(snap)
    return tuple(
        WorkItem(
            kind="deterministic",
            action=name,
            family=None,
            children=tuple(key_of(s, subject) for s, subject in due if s.name == name),
        )
        for name in dict.fromkeys(spec.name for spec, _ in due)
    )


def _asking_order(
    question: Question, place: Mapping[str, int]
) -> tuple[int, tuple[tuple[str | int, ...], str]]:
    """The sort key of an askable question: its action in method order, then the
    question answered longest ago first.

    A question is as recent as its answer id read as a number, so `ANS-2` comes
    before `ANS-10`, and a question that has no answer comes before any answer,
    so an `open` question that was never answered goes ahead of a stale one. The
    rule keeps a question that goes stale after every answer, as a re-asked one
    can, from holding the front of its action while the others wait.
    """
    answered = "" if question.answer is None else question.answer
    return place[question.key.action], _order(answered)


def askable(snap: Snapshot) -> tuple[Question, ...]:
    """The `open` and `stale` questions of the judgement actions whose
    requirements are complete, in method order, and within an action by
    `_asking_order`. A question that waits on a conflict, is scheduled or is
    deferred is not askable, and neither is one whose subject no action
    enumerates now: it stays stale until an edit makes the subject appear
    again."""
    enumerated = progress(snap).enumerated
    place = {spec.name: number for number, spec in enumerate(ACTION_SPECS)}
    found = (
        q
        for q in snap.questions
        if q.status in ("open", "stale") and q.key in enumerated
    )
    return tuple(sorted(found, key=lambda q: _asking_order(q, place)))


def _head(question: Question) -> str:
    """The record a question is about: the part of its subject key before the
    first joiner, which is the whole key when no joiner is there."""
    return question.key.subject.split(KEY_JOINER)[0]


def _smallest(ids: Iterable[str], default: str) -> str:
    """The id that sorts first when each run of digits counts as a number, so
    `V-9` comes before `V-10`; `default` when there is no id."""
    return min(ids, key=_order, default=default)


def _vulnerability_group(snap: Snapshot, head: str) -> str:
    match find(snap, head):
        case SystemConstraint(vulnerabilities=named):
            return _smallest(named, head)
        case Variable():
            about = (v.id for v in snap.vulnerabilities if head in v.about)
            return _smallest(about, head)
        case _:
            return head


def _holder(snap: Snapshot, belief: str, default: str) -> str:
    """The responsibility that holds the belief; `default` when no belief has the
    id."""
    match find(snap, belief):
        case Belief(holder=holder):
            return holder
        case _:
            return default


def _responsibility(snap: Snapshot, head: str) -> str:
    match find(snap, head):
        case Belief(holder=holder):
            return holder
        case ControlAction(issuers=(first, *_)):
            # The request is grouped by one responsibility; the first issuer
            # stands for the group and no question reads it as the only one.
            return first
        case BeliefUpdate(belief=belief):
            return _holder(snap, belief, head)
        case _:
            return head


def _control_action(snap: Snapshot, head: str) -> str:
    match find(snap, head):
        case UCA(action=action):
            return action
        case _:
            return head


def _uca(snap: Snapshot, head: str) -> str:
    match find(snap, head):
        case ScenarioSeed(derived_from_uca=uca):
            return uca
        case _:
            return head


def _originating_ucas(snap: Snapshot, scenarios: Iterable[str]) -> set[str]:
    """The unsafe control actions that the seeds of the loss scenarios derive
    from."""
    named = frozenset(scenarios)
    seeds = {s for ls in snap.loss_scenarios if ls.id in named for s in ls.seeds}
    return {seed.derived_from_uca for seed in snap.seeds if seed.id in seeds}


def _requirement_cluster(snap: Snapshot, head: str) -> str:
    match find(snap, head):
        case Requirement(loss_scenarios=scenarios):
            return _smallest(_originating_ucas(snap, scenarios), head)
        case _:
            return head


def _itself(snap: Snapshot, head: str) -> str:
    return head


# The entity that one request of each fan-out covers, found from the record a
# question is about. The fan-outs `one`, `per_span_batch` and `per_subject_batch`
# have no entity.
_ENTITY_OF: dict[str | None, Callable[[Snapshot, str], str]] = {
    "per_vulnerability_group": _vulnerability_group,
    "per_responsibility": _responsibility,
    "per_controller": _itself,
    "per_control_action": _control_action,
    "per_class1_seed": _itself,
    "per_class2_seed": _itself,
    "per_uca": _uca,
    "per_requirement_cluster": _requirement_cluster,
}


def fan_out_key(snap: Snapshot, question: Question) -> str | None:
    """The id of the entity that the request holding the question covers, or None
    when its family has none and its questions fill batches in turn.

    A family says what one request covers (`fan_out`). The entity comes from the
    record the subject key starts with, the part before the joiner:

    - `per_vulnerability_group`: a vulnerability is its own group. A system
      constraint takes its vulnerability, and a variable takes the vulnerability
      that is about it.
    - `per_responsibility`: a responsibility is its own entity. A belief takes its
      holder, a control action its first issuer and a belief update the holder of its
      belief.
    - `per_controller`, `per_class1_seed` and `per_class2_seed`: the entity or the
      seed itself.
    - `per_control_action`: a control action is its own entity, and an unsafe
      control action takes its action.
    - `per_uca`: an unsafe control action is its own entity, and a seed takes the
      one it derives from.
    - `per_requirement_cluster`: an unsafe control action is its own entity, and a
      requirement takes the one its loss scenarios trace to.

    Three readings fill what no record defines:

    1. No record defines a vulnerability group or a requirement cluster. A group
       is one vulnerability, the one a subject names or is about. A cluster is the
       unsafe control action a requirement originates from, which the seeds of its
       loss scenarios give.
    2. When a subject has several candidates, such as a constraint of two
       vulnerabilities, the smallest id counts, reading each run of digits as a
       number, so `V-9` comes before `V-10`.
    3. When a subject has no candidate, such as a variable no vulnerability is
       about, a requirement that traces to no unsafe control action, or a record
       the snapshot lacks, it forms a group of its own, keyed by the part of its
       subject key before the joiner.
    """
    entity_of = _ENTITY_OF.get(_FAN_OUT.get(by_name(question.key.action).family))
    return None if entity_of is None else entity_of(snap, _head(question))


def batch_group(snap: Snapshot, question: Question) -> Hashable:
    """What one request can share with the question: its family and fan-out
    entity, the key `batches` groups by. A question whose family has no entity
    fills batches in turn with its neighbours and forms a group of its own."""
    entity = fan_out_key(snap, question)
    if entity is None:
        return question.key
    return (by_name(question.key.action).family, entity)


def batches(
    snap: Snapshot, questions: Sequence[Question], cap: int
) -> tuple[WorkItem, ...]:
    """The questions as judgement items: one request family and fan-out entity
    each (see `fan_out_key`), at most `cap` children each. The groups come in the
    order of their first question, and each keeps the order of its questions.
    Raises `ValueError` for a cap below one."""
    if cap < 1:
        raise ValueError(f"the batch cap is {cap}; it must be at least 1")
    groups: dict[tuple[str | None, str | None], list[QuestionKey]] = {}
    for question in questions:
        family = by_name(question.key.action).family
        group = (family, fan_out_key(snap, question))
        groups.setdefault(group, []).append(question.key)
    return tuple(
        WorkItem(
            kind="judgement",
            action=None,
            family=family,
            children=tuple(keys[start : start + cap]),
        )
        for (family, _), keys in groups.items()
        for start in range(0, len(keys), cap)
    )


def pending_work(snap: Snapshot, budgets: Budgets) -> tuple[WorkItem, ...]:
    """The work to do next. Deterministic work due comes first, and alone: its
    output changes what the questions ask. With none due, the askable questions
    follow in batches of at most `budgets.batch_child_cap`, one per family and
    fan-out entity."""
    return deterministic_items(snap) or batches(
        snap, askable(snap), budgets.batch_child_cap
    )


# Preparing a request.

# The fields an action narrows for a subject, each with the values it may take.
Restrictions = tuple[tuple[str, tuple[str, ...]], ...]
# The hex digits of a request id.
_ID_DIGITS = 16
# The id prefix of a tool.
_TOOL_PREFIX = prefix_of("ToolElement")
# The kind of context a missing-context reason names.
_CONTEXT_KIND = re.compile(r"[a-z_]+")


class _Asked(NamedTuple):
    """One question of a work item as the snapshot holds it: its reply key, its
    row, its action, the subject the action enumerates for it, the kinds of
    context it may still ask for and the kinds its model asked for."""

    name: str
    question: Question
    spec: ActionSpec
    subject: Subject | None
    offered: tuple[str, ...]
    widened: frozenset[str]


def _judgement_family(item: WorkItem) -> str:
    """The family of a judgement item. Raises `ValueError` for deterministic
    work, which has no request, and for an item with no family or no question."""
    if item.kind != "judgement":
        raise ValueError(
            f"only a judgement item becomes a request, not {item.kind} work"
        )
    if item.family is None or not item.children:
        raise ValueError("a judgement item names a family and a question")
    return item.family


def _context_kinds(question: Question, offered: Iterable[str]) -> frozenset[str]:
    """The kind of context that the reason of the question says its model asked
    for, when the view of its action can show it."""
    reason = question.reason
    if reason is None or not reason.startswith(MISSING_CONTEXT):
        return frozenset()
    named = _CONTEXT_KIND.match(reason, len(MISSING_CONTEXT))
    asked = frozenset({named.group()}) if named else frozenset()
    return asked & frozenset(offered)


def _asked_child(
    snap: Snapshot,
    family: str,
    name: str,
    key: QuestionKey,
    found: Mapping[QuestionKey, Subject],
) -> _Asked:
    """The question of `key` in a request of `family`. Raises `ValueError` when
    the action belongs to another family or the snapshot holds no row for the
    question, and `KeyError` for an action no method defines."""
    spec = by_name(key.action)
    if spec.family != family:
        raise ValueError(
            f"{key.text()} belongs to the family {spec.family}, not {family}"
        )
    question = _question_of(snap, key)
    if question is None:
        raise ValueError(f"the snapshot holds no question {key.text()}")
    kinds = _context_kinds(question, offered_extensions(family, spec))
    offered = remaining_extensions(family, spec, kinds)
    return _Asked(name, question, spec, found.get(key), offered, kinds)


def _choices(snap: Snapshot, asked: _Asked) -> Restrictions:
    """What the action of the question narrows for its subject, naming each tool
    by its id. An action without the hook, or a subject the snapshot no longer
    enumerates, narrows nothing."""
    if asked.spec.choices is None or asked.subject is None:
        return ()
    return asked.spec.choices(snap, asked.subject)


def _merged(refs: Iterable[ViewRefs]) -> ViewRefs:
    """The ids of all `refs`, by namespace."""
    held = tuple(refs)
    return ViewRefs(
        **{
            name: frozenset().union(*(getattr(r, name) for r in held))
            for name in ViewRefs.model_fields
        }
    )


def _view_refs(live: Snapshot, family: str, asked: Sequence[_Asked]) -> ViewRefs:
    """The ids that the views of the children show, projected from `live`."""
    return _merged(
        view_ids_live(live, family, c.question.key, c.widened) for c in asked
    )


def _aliased(field: str, value: str, alias: Mapping[str, str]) -> str:
    """The alias of the tool `value`, or `value` when it is no tool id. Raises
    `ValueError` for a tool with no alias, so that no tool id reaches a request."""
    if value in alias:
        return alias[value]
    if id_prefix(value) == _TOOL_PREFIX:
        raise ValueError(
            f"the choices of {field!r} name the tool {value}, which has no alias"
        )
    return value


def _in_aliases(pairs: Restrictions, aliases: AliasTable) -> Restrictions:
    """`pairs` with each tool id replaced by its alias. Another value, such as
    `none_bound`, stays as it is. Raises `ValueError` for a tool the table lacks."""
    alias = {e.target: e.alias for e in aliases.entries if e.namespace == "tool"}
    return tuple(
        (field, tuple(_aliased(field, value, alias) for value in values))
        for field, values in pairs
    )


def _label(snap: Snapshot, item_id: str) -> str:
    """The name of an input risk, or the name, label or statement of a record,
    for the harness to show. The id itself when there is none."""
    risks = {card.risk_id: card.name for card in snap.input.risks}
    return risks.get(item_id) or _record_label(snap, item_id) or item_id


def _labels(snap: Snapshot, question: Question) -> tuple[str, ...]:
    """The labels of what the question is about, or of its subject key when it
    cites no record."""
    return tuple(_label(snap, i) for i in question.subjects or (question.key.subject,))


def _render(
    live: Snapshot, family: str, asked: Sequence[_Asked], aliases: AliasTable
) -> tuple[str, str]:
    """The system prompt and the user prompt of the request, with the views
    projected from `live`. Each view shows the kinds of context its own question
    asked for, and each correction shows with its own question."""
    children = tuple(
        (
            c.question.key,
            c.spec,
            project_live(live, family, c.question.key, aliases, c.widened),
        )
        for c in asked
    )
    fixes = {
        c.question.key: c.question.correction for c in asked if c.question.correction
    }
    shown = {c.question.key: c.widened for c in asked}
    held = next(f for f in FAMILIES if f.name == family)
    return render_request(held, children, aliases, fixes, shown)


def _wire_schema(
    asked: Sequence[_Asked],
    aliases: AliasTable,
    restrictions: Mapping[str, Restrictions],
) -> dict[str, Any]:
    """The reply schema: each child under its reply key, offering the kinds of
    context its action may ask for and narrowed by its restrictions."""
    return reply_schema(
        [(c.name, c.spec) for c in asked],
        aliases,
        tuple((c.name, c.offered) for c in asked),
        tuple((name, pairs) for name, pairs in restrictions.items() if pairs),
    )


def _child_info(
    snap: Snapshot,
    asked: Sequence[_Asked],
    restrictions: Mapping[str, Restrictions],
) -> tuple[ChildInfo, ...]:
    """What the harness knows of each child: its reply key, question, the labels
    of its subject, the restrictions on its reply and the kinds of context its
    view was widened with."""
    return tuple(
        ChildInfo(
            child=c.name,
            key=c.question.key,
            subject_labels=_labels(snap, c.question),
            restrictions=restrictions[c.name],
            widened=tuple(sorted(c.widened)),
        )
        for c in asked
    )


def _request_id(
    family: str,
    keys: Sequence[QuestionKey],
    extensions: Iterable[str],
    attempt: int,
    base_rev: int,
) -> str:
    """The first 16 hex digits of the sha256 of the canonical JSON of the family,
    the keys of the children, the extensions, the attempt and the base revision."""
    parts = {
        "family": family,
        "children": [key.text() for key in keys],
        "extensions": sorted(extensions),
        "attempt": attempt,
        "base_rev": base_rev,
    }
    return _digest(canonical(parts))[:_ID_DIGITS]


def prepare(snap: Snapshot, item: WorkItem) -> PreparedRequest:
    """The request that asks the questions of a judgement item.

    The children keep the order of the item, and `prepare` never regroups them.
    One alias table covers the views of all of them. Each view is widened with
    the kind of context that the reason of its own question asks for, when its
    action offers that kind; `extensions` holds every kind a view was widened
    with. The reply schema keys the children `c1`, `c2`, ... and offers each the
    kinds its action may ask for. An action with the `choices` hook narrows the
    fields of its child for its subject, and the child carries those values, with
    the tools by alias, in its `ChildInfo`. The attempt is the largest among the
    questions. The labels in `child_info` and `aliases` are harness metadata: the
    prompts and their hashes never hold them.

    Raises `ValueError` for an item that is no judgement item, has no family or no
    question, holds a question of another family or a question the snapshot has no
    row for, and `KeyError` for an action no method defines.
    """
    family = _judgement_family(item)
    live = live_snapshot(snap)
    found = _enumerated_on(live, item.children)
    asked = tuple(
        _asked_child(snap, family, f"c{number}", key, found)
        for number, key in enumerate(item.children, 1)
    )
    aliases = build_alias_table(snap, _view_refs(live, family, asked))
    restrictions = {c.name: _in_aliases(_choices(snap, c), aliases) for c in asked}
    system, user = _render(live, family, asked, aliases)
    extensions = frozenset().union(*(c.widened for c in asked))
    attempt = max(c.question.attempts for c in asked)
    return PreparedRequest(
        request_id=_request_id(family, item.children, extensions, attempt, snap.rev),
        family=family,
        children=item.children,
        child_info=_child_info(snap, asked, restrictions),
        extensions=extensions,
        system=system,
        user=user,
        reply_schema=_wire_schema(asked, aliases, restrictions),
        aliases=aliases,
        base_rev=snap.rev,
        prompt_hash=_digest(canonical([system, user])),
        attempt=attempt,
    )
