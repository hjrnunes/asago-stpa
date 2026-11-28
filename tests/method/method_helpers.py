"""Helpers for the method tests: run one consequence and settle its handles, and
build the claims that fixtures and tests add to a snapshot.

Nothing here uses the engine. `settle` stands in for the part of `apply` that
gives new records canonical ids, so a test can add a delta to a snapshot and read
the result.
"""

import json
from collections import Counter
from collections.abc import Iterable
from typing import NamedTuple

from pydantic import BaseModel, TypeAdapter, ValidationError

from asago_stpa.aliasing import ViewRefs, build_alias_table
from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.ids import next_ids, prefix_of
from asago_stpa.method.registry import by_name
from asago_stpa.method.replies import Handle
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.model.base import QuestionDeps, Record, deps_digest
from asago_stpa.model.claims import Claim, ClaimScope, DecisionRuleValue
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.snapshot import (
    Snapshot,
    all_records,
    get,
    with_added,
    with_recited,
    with_replaced,
)
from asago_stpa.replies.schema import reply_schema


class Applied(NamedTuple):
    """One consequence applied to a snapshot.

    `records` are the delta's new records, claims, findings and runs with
    canonical ids, in that order; `created` counts them by type name. Edits are
    not applied: read them from `delta`.
    """

    spec: ActionSpec
    subject: Subject
    delta: CandidateDelta
    before: Snapshot
    after: Snapshot
    records: tuple[Record, ...]
    created: dict[str, int]


def rule_claim(claim_id: str, subject: str, outcome: str) -> Claim:
    """The claim that the decision on the flow `subject` is `outcome`."""
    return Claim(
        id=claim_id,
        subject=subject,
        attribute="decision_rule",
        scope=ClaimScope(items=frozenset({subject})),
        polarity="asserts",
        value=DecisionRuleValue(kind="decision_rule", outcome=outcome),
        basis="assumption",
        evidence=(),
        rationale="Judged for the test.",
    )


def consequence_of(
    spec: ActionSpec,
    snap: Snapshot,
    sample: dict | None = None,
    subject: Subject | None = None,
) -> CandidateDelta:
    """The delta of `spec` for `subject` (the first one it enumerates) on `snap`.

    A judgement action reads `sample` as the reply payload; a deterministic one
    ignores it.
    """
    chosen = spec.enumerate(snap)[0] if subject is None else subject
    if spec.answer is None:
        return spec.consequence(snap, chosen)
    return spec.consequence(snap, chosen, spec.answer.validate(sample))


_HANDLE = TypeAdapter(Handle)


# The fields in which a record says something a reader sees, in the order tried.
_TEXT_FIELDS = ("statement", "label", "name", "condition", "rationale", "explanation")
_CHOICE_FIELDS = {"basis": "assumption", "role": "proposed"}


def restated(record: Record) -> dict[str, object]:
    """The change to `record` that alters what a reader sees of it: its first
    field of text made longer, else a choice that it makes set to another. A
    record with neither stays as it is, and a test names the change itself.

    A revision that changes nothing but its number and its provenance reopens no
    question, so a test of a reopening revises the record this way.
    """
    fields = type(record).model_fields
    for name in _TEXT_FIELDS:
        if name in fields and isinstance(getattr(record, name), str):
            return {name: f"{getattr(record, name)} (revised)"}
    for name, other in _CHOICE_FIELDS.items():
        if name in fields and getattr(record, name) != other:
            return {name: other}
    return {}


def _is_handle(item_id: str) -> bool:
    try:
        _HANDLE.validate_python(item_id)
    except ValidationError:
        return False
    return True


def _allocate(snap: Snapshot, records: tuple[Record, ...]) -> dict[str, str]:
    """The canonical id of each record that holds a handle, by that handle.

    A record whose id is already canonical keeps it, and the new ids skip it.
    """
    held = [record.id for record in all_records(snap)]
    held.extend(r.id for r in records if not _is_handle(r.id))
    mapping: dict[str, str] = {}
    for record in records:
        if _is_handle(record.id):
            (new_id,) = next_ids(held, prefix_of(type(record).__name__), 1)
            held.append(new_id)
            mapping[record.id] = new_id
    return mapping


def _swap(value: object, mapping: dict[str, str]) -> object:
    """`value` with every handle string replaced, at any depth of models, tuples
    and sets. Each container keeps its type."""
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, BaseModel):
        return _settled(value, mapping)
    if isinstance(value, tuple | frozenset | set):
        return type(value)(_swap(item, mapping) for item in value)
    return value


def _settled[M: BaseModel](model: M, mapping: dict[str, str]) -> M:
    fields = {
        name: _swap(getattr(model, name), mapping) for name in type(model).model_fields
    }
    return model.model_copy(update=fields)


def settle(
    snap: Snapshot, delta: CandidateDelta
) -> tuple[Snapshot, tuple[Record, ...]]:
    """`snap` with the delta's records added under canonical ids, and those records."""
    held = (*(n.record for n in delta.new), *delta.claims, *delta.findings, *delta.runs)
    mapping = _allocate(snap, held)
    records = tuple(_settled(record, mapping) for record in held)
    return with_added(snap, *records), records


def apply_edits(snap: Snapshot, edits: Iterable[Edit]) -> Snapshot:
    """`snap` with each edit applied: the record takes the new field values and the
    next revision. An edit that names another revision than the record holds
    raises `ValueError`; an id the snapshot lacks raises `KeyError`."""
    for edit in edits:
        record = get(snap, edit.id)
        if record.rev != edit.rev:
            raise ValueError(f"{edit.id} is at revision {record.rev}, not {edit.rev}")
        data = record.model_dump(mode="json")
        data.update({name: json.loads(value) for name, value in edit.fields})
        if any(name != "derived_from" for name, _ in edit.fields):
            data["rev"] = record.rev + 1
            snap = with_replaced(snap, type(record).model_validate(data))
        else:
            snap = with_recited(snap, type(record).model_validate(data))
    return snap


def apply_one(spec: ActionSpec, snap: Snapshot, case) -> Applied:
    """Enumerate, take the first subject, run the sample answer or the check
    through `consequence`, then add the result to the snapshot."""
    subject = spec.enumerate(snap)[0]
    delta = consequence_of(spec, snap, case.sample, subject)
    after, records = settle(snap, delta)
    created = dict(Counter(type(record).__name__ for record in records))
    return Applied(spec, subject, delta, snap, after, records, created)


def _run_record(
    snap: Snapshot, spec: ActionSpec, subject: Subject, records: tuple[Record, ...]
) -> DeterministicRun:
    """The run that records one deterministic subject, with canonical ids."""
    findings = tuple(r.id for r in records if isinstance(r, Finding))
    outputs = tuple(r.id for r in records if not isinstance(r, Finding))
    (run_id,) = next_ids((r.id for r in all_records(snap)), "DR", 1)
    return DeterministicRun(
        id=run_id,
        action=spec.name,
        subject=subject.key,
        scope=subject.scope,
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="produced" if records else "no_output",
        outputs=outputs,
        findings=findings,
    )


def _settle_subject(snap: Snapshot, spec: ActionSpec, subject: Subject) -> Snapshot:
    """`snap` after `spec` ran on `subject`, edits included. The runs the
    consequence returns are recorded under canonical ids; a consequence that
    returns none gets the run built from what it created."""
    delta = spec.consequence(snap, subject)
    snap, records = settle(snap, delta)
    snap = apply_edits(snap, delta.edits)
    if delta.runs:
        return snap
    return with_added(snap, _run_record(snap, spec, subject, records))


def settle_deterministic_for_tests(snap: Snapshot, names: Iterable[str]) -> Snapshot:
    """`snap` after each named deterministic action ran on every subject it
    enumerates, with the records, claims and findings it returned and one
    `DeterministicRun` per subject: the runs the consequence returns, or one
    built from its records when it returns none."""
    for name in names:
        spec = by_name(name)
        for subject in spec.enumerate(snap):
            snap = _settle_subject(snap, spec, subject)
    return snap


def binding_property(snap: Snapshot, action_id: str) -> dict:
    """The `binding` property of the reply schema of the path question about
    `action_id`.

    The choices hook returns canonical tool ids, but a reply names a tool by its
    alias. The restriction that reaches `reply_schema` therefore holds the alias
    of each tool id; `none_bound`, `unknown` and `not_assessable` stay as they are.
    """
    spec = by_name("trace_control_paths")
    subject = Subject(key=action_id, subjects=(action_id,), deps=QuestionDeps())
    ((field, allowed),) = spec.choices(snap, subject)
    tools = {e.id for e in snap.tool_elements if e.kind == "tool"}
    table = build_alias_table(snap, ViewRefs(tools=tools))
    alias = {e.target: e.alias for e in table.entries}
    restrictions = (("c1", ((field, tuple(alias.get(v, v) for v in allowed)),)),)
    schema = reply_schema(
        [("c1", spec)], table, (("c1", spec.allowed_extensions),), restrictions
    )
    return schema["properties"]["children"]["properties"]["c1"]["properties"][field]


def binding_choices(snap: Snapshot, action_id: str) -> tuple[str, ...]:
    """The values the `binding` field of one path question takes, without null."""
    return tuple(v for v in binding_property(snap, action_id)["enum"] if v is not None)
