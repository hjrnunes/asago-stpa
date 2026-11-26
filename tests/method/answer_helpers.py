"""Helpers that put a model answer through the engine as a run does.

A test that checks what an answer changes in the ledger must not write the
records of the answer by hand: `answered` compiles the reply to the question with
the request machinery and applies the delta, so the answer, its provenance and
the staleness it causes are the engine's own.
"""

from typing import Any

from core_helpers import case_of, child_of, delta_of, flat_of
from ledger import ledger_helpers as h

from asago_stpa.aliasing import AliasTable, build_alias_table
from asago_stpa.core import apply
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import Question, QuestionKey
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.views.project import view_ids


def answered(
    snap: Snapshot, name: str, subject: str, scope: str = "", **reply: Any
) -> Snapshot:
    """`snap` after the engine compiled and applied `reply` to the question of the
    action `name` about `subject`, in `scope` when the action asks one question
    for each.

    A question the ledger already holds keeps its entry, with its attempts, and
    one it lacks is opened. `reply` names the ids of `snap`; the call turns them
    into the aliases the request showed. Each call is a new request.
    """
    key = QuestionKey(action=name, subject=subject, scope=scope)
    held = {q.key: q for q in snap.questions}
    opened = snap if key in held else h.open_rows(snap, name)
    child = child_of(opened, name, subject, scope)
    names = _names(opened, key)
    request = f"req-{len(snap.answers) + 1}"
    case = case_of(opened, (child,), aliases=names, request_id=request)
    kept = tuple(held.get(q.key, q) for q in case.snap.questions)
    ledger = case.snap.model_copy(update={"questions": kept})
    wire = reply_of(opened, name, subject, scope, **reply)
    return apply(ledger, delta_of(case._replace(snap=ledger), {child.child: wire}))


def reply_of(
    snap: Snapshot, name: str, subject: str, scope: str = "", **reply: Any
) -> dict[str, Any]:
    """The flat child that answers the question of the action `name` about
    `subject` in `scope` as a model writes it: `reply` names the ids of `snap`,
    the child the aliases the request shows."""
    key = QuestionKey(action=name, subject=subject, scope=scope)
    wire = _aliased(reply, _aliases(_names(snap, key)))
    return flat_of(key, kind="answer", **wire)


def question_of(snap: Snapshot, name: str, subject: str) -> Question:
    """The ledger entry of the question of the action `name` about `subject`."""
    key = QuestionKey(action=name, subject=subject)
    (entry,) = (q for q in snap.questions if q.key == key)
    return entry


def _names(snap: Snapshot, key: QuestionKey) -> AliasTable:
    """The aliases of the request: the ids its view names, and the vulnerabilities,
    which a judging reply cites although its view does not list them."""
    refs = view_ids(snap, by_name(key.action).family, key)
    wide = refs.model_copy(
        update={"elements": refs.elements | {v.id for v in snap.vulnerabilities}}
    )
    return build_alias_table(snap, wide)


def _aliases(names: AliasTable) -> dict[str, str]:
    return {entry.target: entry.alias for entry in names.entries}


def _aliased(value: Any, names: dict[str, str]) -> Any:
    """`value` with every id that has an alias replaced by it."""
    if isinstance(value, str):
        return names.get(value, value)
    if isinstance(value, list):
        return [_aliased(item, names) for item in value]
    if isinstance(value, dict):
        return {key: _aliased(item, names) for key, item in value.items()}
    return value


def region(
    verdict: str,
    values: list[str],
    vulnerabilities: tuple[str, ...] = ("V-1",),
    variable: str = "X-1",
) -> dict[str, Any]:
    """One region of a judging reply: `variable` takes `values`."""
    return {
        "verdict": verdict,
        "context": [{"var": variable, "values": values}],
        "vulnerabilities": list(vulnerabilities),
        "scope_assumptions": [],
        "rationale": "Judged for the test.",
    }
