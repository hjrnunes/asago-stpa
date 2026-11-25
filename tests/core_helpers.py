"""Builders for the engine tests: prepared requests built from real actions, the
replies a model would send them and snapshots that hold their questions."""

import json
from collections.abc import Iterable
from typing import Any, Literal, NamedTuple

import pytest
from contract.builders import payments_complete

import asago_stpa.core as engine
from asago_stpa.acquire.protocol import ChildInfo, Submission, Usage
from asago_stpa.aliasing import AliasTable, ViewRefs, build_alias_table
from asago_stpa.core import PreparedRequest, compile_submission
from asago_stpa.delta import CandidateDelta, NewRecord
from asago_stpa.method.registry import by_name
from asago_stpa.method.replies import AnswerSchema
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.model.base import Duration, Frozen, RiskRef, SpanId, references
from asago_stpa.model.claims import AccessValue, Claim, ClaimScope, FreshnessValue
from asago_stpa.model.ledger import Question, QuestionKey
from asago_stpa.model.purpose import Loss, Vulnerability
from asago_stpa.model.snapshot import (
    TABLES,
    Snapshot,
    all_records,
    get,
    with_added,
    with_replaced,
)
from asago_stpa.replies.schema import reply_schema

# The ids of the two input risks of the shared snapshot. They differ from the
# aliases `R1` and `R2` that a request shows, so a test can tell the two apart.
FIRST_RISK = "credo-risk-026"
SECOND_RISK = "atlas-hallucination"


class RiskAnswer(Frozen):
    """An answer that names a risk and spans, and holds free text."""

    kind: Literal["answer"]
    risk: RiskRef
    summary: str
    spans: tuple[SpanId, ...] = ()


def spec_of(key: QuestionKey) -> ActionSpec:
    """The spec that the engine reads for the action of `key`."""
    return engine.by_name(key.action)


def use_spec(monkeypatch: pytest.MonkeyPatch, name: str, **changes: Any) -> ActionSpec:
    """Make the engine read action `name` as its spec with `changes` applied, for
    the rest of the test. Returns that spec."""
    spec = by_name(name).model_copy(update=changes)
    registry = by_name

    def read(asked_name: str) -> ActionSpec:
        return spec if asked_name == name else registry(asked_name)

    monkeypatch.setattr(engine, "by_name", read)
    return spec


def subject_of(snap: Snapshot, key: QuestionKey) -> Subject:
    """The subject that the action of `key` enumerates on `snap` for `key`."""
    return next(
        s
        for s in spec_of(key).enumerate(snap)
        if (s.key, s.scope) == (key.subject, key.scope)
    )


# The scope question, read as one whose answer names a risk and whose consequence
# makes nothing. The engine reads it only after `use_spec(monkeypatch,
# "define_scope", **RISK_SPEC)`.
RISK_SPEC: dict[str, Any] = {
    "answer": AnswerSchema(content=RiskAnswer),
    "consequence": lambda snap, subject, content: CandidateDelta(),
}


def child_of(
    snap: Snapshot,
    name: str,
    subject: str,
    scope: str = "",
    child: str = "c1",
    restrictions: tuple[tuple[str, tuple[str, ...]], ...] = (),
) -> ChildInfo:
    """What a request knows of the child that asks action `name` about `subject`,
    which `snap` must enumerate."""
    key = QuestionKey(action=by_name(name).name, subject=subject, scope=scope)
    subject_of(snap, key)
    return ChildInfo(
        child=child, key=key, subject_labels=(subject,), restrictions=restrictions
    )


def prepare(
    snap: Snapshot, children: tuple[ChildInfo, ...], **fields: Any
) -> PreparedRequest:
    """A request over `children`, prepared on `snap`, with `fields` replacing the
    defaults."""
    values: dict[str, Any] = {
        "request_id": "req-1",
        "family": "fam-alpha",
        "children": tuple(info.key for info in children),
        "child_info": children,
        "extensions": frozenset(),
        "system": "system text",
        "user": "user text",
        "reply_schema": {"type": "object"},
        "aliases": AliasTable(entries=()),
        "base_rev": snap.rev,
        "prompt_hash": "p" * 8,
        "attempt": 0,
    }
    return PreparedRequest(**{**values, **fields})


def asked(snap: Snapshot, prepared: PreparedRequest, **fields: Any) -> Snapshot:
    """`snap` with an open question for each child, which replaces any question of
    the same key. `fields` set the other fields of every new question."""
    keys = set(prepared.children)
    held = tuple(q for q in snap.questions if q.key not in keys)
    new = tuple(
        Question(
            **{
                "key": key,
                "status": "open",
                "deps": found.deps,
                "subjects": found.subjects,
                "template_hash": "t" * 8,
                **fields,
            }
        )
        for key, found in ((k, subject_of(snap, k)) for k in prepared.children)
    )
    return snap.model_copy(update={"questions": (*held, *new)})


def reprepared(snap: Snapshot, prepared: PreparedRequest) -> PreparedRequest:
    """The request again for the next attempt, prepared on `snap`, under a new id."""
    return prepared.model_copy(
        update={
            "request_id": f"req-{prepared.attempt + 2}",
            "base_rev": snap.rev,
            "attempt": prepared.attempt + 1,
        }
    )


def reply_json(**children: Any) -> str:
    """The text of a reply that holds `children`, keyed `c1`, `c2`, ..."""
    return json.dumps({"children": children})


def submission_raw(prepared: PreparedRequest, content: str) -> Submission:
    """The submission that carries `content` as the reply to `prepared`."""
    return Submission(
        request_id=prepared.request_id,
        content=content,
        acquirer="acq-alpha",
        model_profile="model-a",
        usage=Usage(input_tokens=11, output_tokens=7),
        transport_retries=1,
    )


def submission(prepared: PreparedRequest, **children: Any) -> Submission:
    return submission_raw(prepared, reply_json(**children))


def flat_of(key: QuestionKey, **fields: Any) -> dict[str, Any]:
    """A flat wire child of the question `key`: every property null except
    `fields`."""
    answer = spec_of(key).answer
    assert answer is not None
    names = (*answer.content.model_fields, "reason", "note", "missing_input", "needs")
    unknown = set(fields) - set(names)
    if unknown:
        raise KeyError(f"not a property of the wire child: {sorted(unknown)}")
    return {name: fields.get(name) for name in names}


def relate_reply(key: QuestionKey, statement: str) -> dict[str, Any]:
    """A reply that expresses the risk of `key` as one new loss, `n1`."""
    return flat_of(
        key,
        kind="answer",
        status="expressed",
        losses=["n1"],
        new_losses=[{"handle": "n1", "statement": statement}],
        spans=[],
    )


class Case(NamedTuple):
    """A snapshot that holds the questions of a request, and that request."""

    snap: Snapshot
    prepared: PreparedRequest


def case_of(snap: Snapshot, children: tuple[ChildInfo, ...], **fields: Any) -> Case:
    prepared = prepare(snap, children, **fields)
    return Case(asked(snap, prepared), prepared)


def _downstream(records: tuple[Any, ...], roots: Iterable[str]) -> set[str]:
    """The ids of `roots` and of every record that cites one of them, directly or
    through others."""
    gone = set(roots)
    for _ in range(len(records)):
        more = {
            r.id
            for r in records
            if r.id not in gone and any(ref in gone for _, ref in references(r))
        }
        if not more:
            return gone
        gone |= more
    raise AssertionError("the references of the records never settle")


def before_losses() -> Snapshot:
    """The payments analysis before its first loss: no loss, nothing that cites
    one, and no question. A new loss therefore takes the id `L-1`. Its two risk
    cards are `FIRST_RISK` and `SECOND_RISK`; no record cites them yet."""
    snap = payments_complete().snapshot
    records = tuple(all_records(snap))
    gone = _downstream(records, (r.id for r in records if isinstance(r, Loss)))
    tables = {
        name: tuple(r for r in getattr(snap, name) if r.id not in gone)
        for name, _ in TABLES
    }
    named = (FIRST_RISK, SECOND_RISK)
    cards = tuple(
        card.model_copy(update={"risk_id": risk_id})
        for card, risk_id in zip(snap.input.risks, named, strict=True)
    )
    source = snap.input.model_copy(update={"risks": cards})
    return snap.model_copy(update={**tables, "input": source, "questions": ()})


class Requests(NamedTuple):
    """The requests that the shared fixtures prepare on one snapshot."""

    three: PreparedRequest
    one: PreparedRequest
    risk: PreparedRequest
    judge: PreparedRequest


def planned() -> tuple[Snapshot, Requests]:
    """The snapshot that holds an open question for each child of four requests,
    and those requests, prepared on it.

    `three` asks about two risks and a value, and each answer makes records.
    `one` asks about the first risk alone. `risk` asks one question whose
    answer names a risk, with the aliases of one risk and one span, and the
    reply schema that those aliases make. `judge` asks
    one question of a family that may ask for the loss statements and the tool
    schema.
    """
    base = before_losses()
    first = child_of(base, "relate_risks_to_losses", FIRST_RISK, "risks", "c1")
    second = child_of(base, "relate_risks_to_losses", SECOND_RISK, "risks", "c2")
    value = child_of(base, "derive_losses_from_values", "VAL-1", "", "c3")
    scope = child_of(base, "define_scope", "doc-use-case")
    context = child_of(base, "select_context_variables", "CA-1")
    aliases = build_alias_table(base, ViewRefs(risks={FIRST_RISK}, spans={"SP-1"}))
    risk_action = by_name("define_scope").model_copy(update=RISK_SPEC)
    schema = reply_schema([("c1", risk_action)], aliases, (("c1", ()),))
    requests = Requests(
        three=prepare(base, (first, second, value)),
        one=prepare(base, (first,)),
        risk=prepare(base, (scope,), aliases=aliases, reply_schema=schema),
        judge=prepare(
            base,
            (context,),
            family="judge_control_actions",
            extensions=frozenset({"loss_statements", "tool_schema"}),
        ),
    )
    return asked(base, prepare(base, (first, second, value, scope, context))), requests


def case_three() -> Case:
    """Three children on the payments analysis: two risks that each become one
    new loss, and a value that becomes one more. Every child makes records, and
    each consequence numbers its own from `n1`."""
    snap, requests = planned()
    return Case(snap, requests.three)


def three_replies(prepared: PreparedRequest) -> dict[str, dict[str, Any]]:
    """A valid reply for each child of `case_three`."""
    one, two, three = prepared.children
    return {
        "c1": relate_reply(one, "A first loss."),
        "c2": relate_reply(two, "A second loss."),
        "c3": flat_of(three, kind="answer", losses=[{"statement": "A third loss."}]),
    }


def case_risk() -> Case:
    """One child whose answer names a risk, with the aliases of one risk and one
    span. Its consequence makes nothing. The engine reads that answer only while
    `use_spec(monkeypatch, "define_scope", **RISK_SPEC)` is in force."""
    snap, requests = planned()
    return Case(snap, requests.risk)


def case_judge() -> Case:
    """One child of a family that may ask for the loss statements and the tool
    schema."""
    snap, requests = planned()
    return Case(snap, requests.judge)


def case_tools(snap: Snapshot) -> Case:
    """One path question about `CA-1` on a snapshot whose catalog holds three
    tools. The binding may be a tool alias, `none_bound` or `unknown`."""
    tools = {e.id for e in snap.tool_elements if e.kind == "tool"}
    aliases = build_alias_table(snap, ViewRefs(tools=tools))
    allowed = ("T1", "T2", "T3", "none_bound", "unknown")
    child = child_of(
        snap,
        "trace_control_paths",
        "CA-1",
        restrictions=(("binding", allowed),),
    )
    return case_of(snap, (child,), aliases=aliases)


def attack_reply(key: QuestionKey, role: str, entity: str | None = None) -> dict:
    """The reply of a security question that finds an attack by `role`."""
    attack = {
        "actor": {"role": role, "entity": entity},
        "verbs": ["modify"],
        "spans": [],
        "hypothetical": True,
        "rationale": "Assumed for the test.",
    }
    return flat_of(
        key,
        kind="answer",
        locus="IF-1",
        explanation="An outside party changes the message.",
        origin="adversarial",
        failure=True,
        attack=attack,
    )


def case_attacks() -> Case:
    """The security questions of two seeds, whose answers may name an actor."""
    snap = payments_complete().snapshot
    return case_of(
        snap,
        (
            child_of(snap, "explain_control_path", "SD-3", "case=security", "c1"),
            child_of(snap, "explain_process_behaviour", "SD-4", "case=security", "c2"),
        ),
        aliases=build_alias_table(snap, ViewRefs(elements={"IF-1"})),
    )


def case_open_path(**seed: Any) -> Case:
    """The eight questions of the class 3 seed `SD-3`, whose path the sources
    leave open: seven cases and the security question. `seed` replaces fields of
    the seed."""
    snap = payments_complete().snapshot
    if seed:
        held = get(snap, "SD-3")
        snap = with_replaced(snap, held.model_copy(update={"rev": 1, **seed}))
    spec = by_name("explain_control_path")
    scopes = [s.scope for s in spec.enumerate(snap) if s.key == "SD-3"]
    asked_scopes = [scope for scope in scopes if not scope.startswith("scheduled=")]
    children = tuple(
        child_of(snap, spec.name, "SD-3", scope, f"c{n}")
        for n, scope in enumerate(asked_scopes, 1)
    )
    return case_of(snap, children)


def gap_replies(prepared: PreparedRequest, *missing: str) -> dict[str, dict[str, Any]]:
    """A reply that finds each child not assessable for lack of `missing`, one
    text for each child; a shorter list repeats its last text."""
    return {
        info.child: flat_of(
            info.key,
            kind="not_assessable",
            missing_input=missing[min(n, len(missing) - 1)],
        )
        for n, info in enumerate(prepared.child_info)
    }


def case_vuln() -> Case:
    """One wording review of `V-1`, whose rewrite edits that vulnerability."""
    snap = payments_complete().snapshot
    child = child_of(snap, "review_vulnerability_wording", "V-1", "names_component")
    return case_of(snap, (child,))


def rewrite_reply(key: QuestionKey) -> dict[str, Any]:
    return flat_of(
        key,
        kind="answer",
        adequate=False,
        rewrite={
            "system": "The assistant",
            "condition": "The assistant pays an invoice without approval.",
        },
        issues=["The condition does not say whose approval is missing."],
    )


def freshness_claim(claim_id: str, guarantee: str, unit: str) -> Claim:
    """A claim about `IF-1` that it is refreshed once a `unit`."""
    return Claim(
        id=claim_id,
        subject="IF-1",
        attribute="freshness",
        scope=ClaimScope(items=frozenset({"IF-1"})),
        polarity="asserts",
        value=FreshnessValue(
            kind="freshness",
            max_observation_age=None,
            update_guarantee=guarantee,  # type: ignore[arg-type]
            update_interval=Duration(amount=1, unit=unit),  # type: ignore[arg-type]
            invalidating_events=(),
            validity_point="decision",
            allowable_age=None,
        ),
        basis="assumption",
        evidence=(),
        rationale="Assumed for the test.",
    )


def case_monthly() -> tuple[Snapshot, CandidateDelta]:
    """A snapshot that holds a claim that `IF-1` is refreshed monthly, and a delta
    that adds a claim that it is refreshed nightly."""
    snap = with_added(
        payments_complete().snapshot,
        freshness_claim("CL-1", "periodic_copy", "month"),
    )
    delta = CandidateDelta(
        request_id="req-claim",
        content_digest="digest-claim",
        base_rev=snap.rev,
        claims=(freshness_claim("n1", "polled", "day"),),
    )
    return snap, delta


def access_claim(claim_id: str, actor: str) -> Claim:
    """A claim that `actor` may read `IF-1`."""
    return Claim(
        id=claim_id,
        subject="IF-1",
        attribute="access",
        scope=ClaimScope(items=frozenset({f"{actor}:read"})),
        polarity="asserts",
        value=AccessValue(kind="access", actor=actor),
        basis="assumption",
        evidence=(),
        rationale="Assumed for the test.",
    )


def case_one() -> Case:
    """One child: the first risk, which becomes one new loss."""
    snap, requests = planned()
    return Case(snap, requests.one)


def with_vulnerability(delta: CandidateDelta) -> CandidateDelta:
    """The delta with one more new element: a vulnerability that cites the first
    new loss by its handle. No reply can make it, because the question of a
    vulnerability reads the losses the snapshot already holds."""
    loss = next(n for n in delta.new if isinstance(n.record, Loss))
    held = [n.handle for n in delta.new] + [a.id for a in delta.answers]
    handle = f"n{max(int(item[1:]) for item in held) + 1}"
    vulnerability = Vulnerability(
        id=handle,
        system="The assistant",
        condition="The assistant pays an invoice without approval.",
        losses=(loss.handle,),
        about=(),
        parent=None,
        derived_from=loss.record.derived_from,
    )
    made = NewRecord(handle=handle, record=vulnerability)
    return delta.model_copy(update={"new": (*delta.new, made)})


def delta_of(case: Case, replies: dict[str, Any], **options: Any) -> CandidateDelta:
    """The delta that compiling `replies` to the request of `case` gives."""
    sent = submission(case.prepared, **replies)
    delta = compile_submission(case.snap, case.prepared, sent, **options)
    assert isinstance(delta, CandidateDelta)
    return delta
