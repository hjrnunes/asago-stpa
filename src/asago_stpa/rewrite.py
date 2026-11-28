"""Rewrite the ids a delta holds.

A consequence names the records it makes by handles (`n1`, `n2`, ...) and cites the
answer or the run that made them as `n0`. These functions rename every id in a
delta through one function of ids: the reference fields of its records, the items
of a claim scope, the outputs of a run, the values of its edits and its
provenance, where `pending` says what `n0` stands for.
"""

import json
import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from pydantic import BaseModel

from asago_stpa.delta import CandidateDelta, Edit, NewRecord, QuestionUpdate
from asago_stpa.logic.judgements import canonical
from asago_stpa.method.common import PENDING
from asago_stpa.model.base import (
    ProvenanceRef,
    Record,
    reference_fields,
    references,
)
from asago_stpa.model.claims import ClaimScope
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.snapshot import Snapshot, find

_STEP = re.compile(r"\[[0-9]*\]|[^.\[\]]+")


def swap(mapping: Mapping[str, str]) -> Callable[[str], str]:
    return lambda text: mapping.get(text, text)


def _steps(path: str) -> tuple[str, ...]:
    return tuple(_STEP.findall(path))


def _map_at(value: Any, steps: tuple[str, ...], fn: Callable[[str], str]) -> Any:
    """`value` with `fn` applied to each text that `steps` reach.

    A step is a field name, `[]` for each item of a tuple or `[1]` for one
    position of it. A value that lacks the shape the steps expect stays as it is.
    """
    if not steps:
        return fn(value) if isinstance(value, str) else value
    head, rest = steps[0], steps[1:]
    if head == "[]":
        return _map_items(value, rest, fn)
    if head.startswith("["):
        return _map_position(value, int(head[1:-1]), rest, fn)
    return _map_field(value, head, rest, fn)


def _map_items(value: Any, rest: tuple[str, ...], fn: Callable[[str], str]) -> Any:
    if not isinstance(value, tuple | list):
        return value
    return tuple(_map_at(item, rest, fn) for item in value)


def _map_position(
    value: Any, index: int, rest: tuple[str, ...], fn: Callable[[str], str]
) -> Any:
    if not isinstance(value, tuple | list) or index >= len(value):
        return value
    return (*value[:index], _map_at(value[index], rest, fn), *value[index + 1 :])


def _map_field(
    value: Any, name: str, rest: tuple[str, ...], fn: Callable[[str], str]
) -> Any:
    if isinstance(value, BaseModel):
        return value.model_copy(update={name: _map_at(getattr(value, name), rest, fn)})
    if isinstance(value, dict) and name in value:
        return {**value, name: _map_at(value[name], rest, fn)}
    return value


def _rename_refs[M: BaseModel](model: M, fn: Callable[[str], str]) -> M:
    """`model` with `fn` applied to every id of its reference fields."""
    for path in dict.fromkeys(path for path, _ in references(model)):
        model = _map_at(model, _steps(path), fn)
    return model


def _rename_provenance(
    ref: ProvenanceRef, fn: Callable[[str], str], pending: Mapping[str, str]
) -> ProvenanceRef:
    if ref.ref != PENDING:
        return ref.model_copy(update={"ref": fn(ref.ref)})
    if ref.kind not in pending:
        raise ValueError(f"a record cites {PENDING}, but the delta holds no {ref.kind}")
    return ref.model_copy(update={"ref": pending[ref.kind]})


def _untyped_ids[V](value: V, fn: Callable[[str], str]) -> V:
    """`value` with `fn` applied to the ids that only this value holds and no
    reference field types: the outputs of a run and the items of a claim scope."""
    if isinstance(value, DeterministicRun):
        return value.model_copy(
            update={
                "outputs": tuple(fn(item) for item in value.outputs),
                "findings": tuple(fn(item) for item in value.findings),
            }
        )
    if isinstance(value, ClaimScope):
        return value.model_copy(update={"items": frozenset(map(fn, value.items))})
    return value


def _rename_extras(
    value: Any, fn: Callable[[str], str], pending: Mapping[str, str]
) -> Any:
    """`value` with `fn` applied to the ids that no reference field types and to
    each provenance reference, where `pending` names what the pending reference
    `n0` stands for."""
    if isinstance(value, ProvenanceRef):
        return _rename_provenance(value, fn, pending)
    value = _untyped_ids(value, fn)
    if isinstance(value, BaseModel):
        names = type(value).model_fields
        return value.model_copy(
            update={n: _rename_extras(getattr(value, n), fn, pending) for n in names}
        )
    if isinstance(value, tuple):
        return tuple(_rename_extras(item, fn, pending) for item in value)
    return value


def renamed_record[R: Record](
    record: R, fn: Callable[[str], str], pending: Mapping[str, str]
) -> R:
    renamed = _rename_extras(record, fn, pending)
    return _rename_refs(renamed.model_copy(update={"id": fn(record.id)}), fn)


def _renamed_edit(
    snap: Snapshot, edit: Edit, fn: Callable[[str], str], pending: Mapping[str, str]
) -> Edit:
    """The edit with `fn` applied to the ids inside its new field values, which
    the reference fields of the edited record type locate, and with each
    provenance reference of a new `derived_from` renamed as in a record."""
    record = find(snap, edit.id)
    if record is None:
        return edit
    paths = tuple(_steps(ref.path) for ref in reference_fields(type(record)))
    fields = tuple(
        (name, _renamed_value(value, name, paths, fn, pending))
        for name, value in edit.fields
    )
    return edit.model_copy(update={"fields": fields})


def _renamed_value(
    text: str,
    name: str,
    paths: Iterable[tuple[str, ...]],
    fn: Callable[[str], str],
    pending: Mapping[str, str],
) -> str:
    value = json.loads(text)
    for steps in paths:
        if steps[0] == name:
            value = _map_at(value, steps[1:], fn)
    if name == "derived_from":
        value = [_renamed_ref_json(ref, fn, pending) for ref in value]
    return canonical(value)


def _renamed_ref_json(
    ref: Any, fn: Callable[[str], str], pending: Mapping[str, str]
) -> Any:
    renamed = _rename_provenance(ProvenanceRef.model_validate(ref), fn, pending)
    return renamed.model_dump()


def _renamed_update(update: QuestionUpdate, fn: Callable[[str], str]) -> QuestionUpdate:
    if update.answer is None:
        return update
    return update.model_copy(update={"answer": fn(update.answer)})


def renamed_delta(
    snap: Snapshot,
    delta: CandidateDelta,
    fn: Callable[[str], str],
    pending: Mapping[str, str],
) -> CandidateDelta:
    """The delta with `fn` applied to every id it holds and each pending
    reference replaced. `snap` types the records the edits change."""
    made = tuple(renamed_record(n.record, fn, pending) for n in delta.new)
    return delta.model_copy(
        update={
            "answers": tuple(renamed_record(a, fn, pending) for a in delta.answers),
            "new": tuple(NewRecord(handle=r.id, record=r) for r in made),
            "claims": tuple(renamed_record(c, fn, pending) for c in delta.claims),
            "findings": tuple(renamed_record(f, fn, pending) for f in delta.findings),
            "runs": tuple(renamed_record(r, fn, pending) for r in delta.runs),
            "edits": tuple(_renamed_edit(snap, e, fn, pending) for e in delta.edits),
            "question_updates": tuple(
                _renamed_update(u, fn) for u in delta.question_updates
            ),
        }
    )
