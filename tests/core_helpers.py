"""Builders for the engine tests: prepared requests built from real actions, the
replies a model would send them and snapshots that hold their questions."""

import json
from typing import Any, Literal, NamedTuple

from contract.builders import payments_complete

from asago_stpa.acquire.protocol import ChildInfo, Submission, Usage
from asago_stpa.aliasing import AliasTable, ViewRefs, build_alias_table
from asago_stpa.core import PreparedChild, PreparedRequest, compile_submission
from asago_stpa.delta import CandidateDelta
from asago_stpa.method.registry import by_name
from asago_stpa.method.replies import AnswerSchema
from asago_stpa.model.base import Duration, Frozen, RiskRef, SpanId
from asago_stpa.model.claims import AccessValue, Claim, ClaimScope, FreshnessValue
from asago_stpa.model.ledger import Question, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced


class RiskAnswer(Frozen):
    """An answer that names a risk and spans, and holds free text."""

    kind: Literal["answer"]
    risk: RiskRef
    summary: str
    spans: tuple[SpanId, ...] = ()


def child_of(
    snap: Snapshot,
    name: str,
    subject: str,
    scope: str = "",
    child: str = "c1",
    restrictions: tuple[tuple[str, tuple[str, ...]], ...] = (),
) -> PreparedChild:
    """The child that asks action `name` about `subject`, as `snap` enumerates it."""
    spec = by_name(name)
    found = next(
        s for s in spec.enumerate(snap) if (s.key, s.scope) == (subject, scope)
    )
    key = QuestionKey(action=spec.name, subject=subject, scope=scope)
    info = ChildInfo(
        child=child, key=key, subject_labels=(subject,), restrictions=restrictions
    )
    return PreparedChild(info=info, spec=spec, subject=found)


def prepare(
    snap: Snapshot, children: tuple[PreparedChild, ...], **fields: Any
) -> PreparedRequest:
    """A request over `children`, prepared on `snap`, with `fields` replacing the
    defaults."""
    values: dict[str, Any] = {
        "request_id": "req-1",
        "family": "fam-alpha",
        "base_rev": snap.rev,
        "attempt": 0,
        "children": children,
        "aliases": AliasTable(entries=()),
        "extensions": (),
        "system": "system text",
        "user": "user text",
        "reply_schema": {"type": "object"},
        "prompt_hash": "p" * 8,
        "schema_hash": "s" * 8,
    }
    return PreparedRequest(**{**values, **fields})


def asked(snap: Snapshot, prepared: PreparedRequest, **fields: Any) -> Snapshot:
    """`snap` with an open question for each child, which replaces any question of
    the same key. `fields` set the other fields of every new question."""
    keys = {c.info.key for c in prepared.children}
    held = tuple(q for q in snap.questions if q.key not in keys)
    new = tuple(
        Question(
            **{
                "key": c.info.key,
                "status": "open",
                "deps": c.subject.deps,
                "subjects": c.subject.subjects,
                "template_hash": "t" * 8,
                **fields,
            }
        )
        for c in prepared.children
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


def flat_of(child: PreparedChild, **fields: Any) -> dict[str, Any]:
    """A flat wire child of `child`: every property null except `fields`."""
    answer = child.spec.answer
    assert answer is not None
    names = (*answer.content.model_fields, "reason", "note", "missing_input", "needs")
    unknown = set(fields) - set(names)
    if unknown:
        raise KeyError(f"not a property of the wire child: {sorted(unknown)}")
    return {name: fields.get(name) for name in names}


def relate_reply(child: PreparedChild, statement: str) -> dict[str, Any]:
    """A reply that expresses the risk of `child` as one new loss, `n1`."""
    return flat_of(
        child,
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


def case_of(snap: Snapshot, children: tuple[PreparedChild, ...], **fields: Any) -> Case:
    prepared = prepare(snap, children, **fields)
    return Case(asked(snap, prepared), prepared)


def case_three() -> Case:
    """Three children on the payments analysis: two risks that each become one
    new loss, and a value that becomes one more. Every child makes records, and
    each consequence numbers its own from `n1`."""
    snap = payments_complete().snapshot
    return case_of(
        snap,
        (
            child_of(snap, "relate_risks_to_losses", "R1", "risks", "c1"),
            child_of(snap, "relate_risks_to_losses", "R2", "risks", "c2"),
            child_of(snap, "derive_losses_from_values", "VAL-1", "", "c3"),
        ),
    )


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
    span. Its consequence makes nothing."""
    snap = payments_complete().snapshot
    base = child_of(snap, "define_scope", "doc-use-case")
    spec = base.spec.model_copy(
        update={
            "answer": AnswerSchema(content=RiskAnswer),
            "consequence": lambda snap, subject, content: CandidateDelta(),
        }
    )
    aliases = build_alias_table(snap, ViewRefs(risks={"R1"}, spans={"SP-1"}))
    child = base.model_copy(update={"spec": spec})
    return case_of(snap, (child,), aliases=aliases)


def case_judge() -> Case:
    """One child of a family that may ask for the loss statements and the tool
    schema."""
    snap = payments_complete().snapshot
    child = child_of(snap, "select_context_variables", "CA-1")
    return case_of(
        snap,
        (child,),
        family="judge_control_actions",
        extensions=("loss_statements", "tool_schema"),
    )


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


def attack_reply(child: PreparedChild, role: str, entity: str | None = None) -> dict:
    """The reply of a security question that finds an attack by `role`."""
    attack = {
        "actor": {"role": role, "entity": entity},
        "verbs": ["modify"],
        "spans": [],
        "hypothetical": True,
        "rationale": "Assumed for the test.",
    }
    return flat_of(
        child,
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
        c.info.child: flat_of(
            c, kind="not_assessable", missing_input=missing[min(n, len(missing) - 1)]
        )
        for n, c in enumerate(prepared.children)
    }


def case_vuln() -> Case:
    """One wording review of `V-1`, whose rewrite edits that vulnerability."""
    snap = payments_complete().snapshot
    child = child_of(snap, "review_vulnerability_wording", "V-1", "names_component")
    return case_of(snap, (child,))


def rewrite_reply(child: PreparedChild) -> dict[str, Any]:
    return flat_of(
        child,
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
    """One child: the risk `R1`, which becomes one new loss."""
    snap = payments_complete().snapshot
    return case_of(snap, (child_of(snap, "relate_risks_to_losses", "R1", "risks"),))


def delta_of(case: Case, replies: dict[str, Any], **options: Any) -> CandidateDelta:
    """The delta that compiling `replies` to the request of `case` gives."""
    sent = submission(case.prepared, **replies)
    delta = compile_submission(case.snap, case.prepared, sent, **options)
    assert isinstance(delta, CandidateDelta)
    return delta
