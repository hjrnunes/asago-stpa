"""Builders for the resolution tests: a snapshot with a blocking conflict."""

from contract.builders import payments_blocked
from logic.logic_helpers import effect_claim, finding_record, key, question_row

from asago_stpa.model.base import ProvenanceRef, QuestionDeps
from asago_stpa.model.claims import ClaimConflict, ClaimScope
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import Question
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced

# The subject and attribute of the conflict `CCF-1` of the payments snapshot.
PAIR = "IF-1|freshness"

# The pair of the second conflict that `with_effect_conflict` adds.
EFFECT_PAIR = "CF-1|effect"

CONFLICT_RULE = "claims.conflicting"


def _row(action: str, subject: str, status: str, claims: tuple[str, ...]) -> Question:
    return question_row(
        key(action, subject, "claims"),
        QuestionDeps(claims=frozenset(claims)),
        status=status,
        subjects=(subject,),
    )


def _conflict_finding(finding_id: str, pair: str) -> Finding:
    return finding_record(
        finding_id, "open", QuestionDeps(claims=frozenset({pair})), CONFLICT_RULE
    )


def blocked_snapshot() -> Snapshot:
    """The payments snapshot whose open conflict `CCF-1` blocks a question.

    `assess_context_knowledge` on `UCA-1|X-1` waits on the conflict, and
    `assess_authority` on `IF-1` holds an answer that read the same claims
    before the blocks were refreshed. The open finding `FND-1` reports the
    conflict. The other questions of the snapshot read no claims.
    """
    snap = payments_blocked().snapshot
    waiting = _row(
        "assess_context_knowledge", "UCA-1|X-1", "blocked_conflict", (PAIR,)
    ).model_copy(update={"blocked_by": ("CCF-1",)})
    answered = _row("assess_authority", "IF-1", "answered", (PAIR,))
    snap = with_added(snap, _conflict_finding("FND-1", PAIR))
    return snap.model_copy(update={"questions": (*snap.questions, waiting, answered)})


# The answer that made the conflicting claims of `producer_snapshot`.
PRODUCER_ANSWER = "ANS-1"


def producer_snapshot(attempts: int = 1) -> Snapshot:
    """`blocked_snapshot` where the blocked question made the conflicting claims.

    `CL-1` and `CL-2` cite the answer `ANS-1`, which `assess_context_knowledge`
    on `UCA-1|X-1` holds as its answer while it waits on `CCF-1`.
    """
    snap = blocked_snapshot()
    cited = (ProvenanceRef(kind="answer", ref=PRODUCER_ANSWER, rev=0),)
    claims = tuple(
        c.model_copy(update={"derived_from": cited}) if c.id in ("CL-1", "CL-2") else c
        for c in snap.claims
    )
    questions = tuple(
        q.model_copy(update={"answer": PRODUCER_ANSWER, "attempts": attempts})
        if q.status == "blocked_conflict"
        else q
        for q in snap.questions
    )
    return snap.model_copy(update={"claims": claims, "questions": questions})


def claim_revised(snap: Snapshot) -> Snapshot:
    """`snap` with `CL-1` one revision later than its conflict records."""
    claim = get(snap, "CL-1")
    return with_replaced(snap, claim.model_copy(update={"rev": claim.rev + 1}))


def with_effect_conflict(snap: Snapshot) -> Snapshot:
    """`snap` with a second open conflict, `CCF-2`, on the effect of `CF-1`.

    One answered question reads only that pair, `assess_both` waits on both
    conflicts and the open finding `FND-2` reports the new conflict.
    """
    conflict = ClaimConflict(
        id="CCF-2",
        subject="CF-1",
        attribute="effect",
        claims=(("CL-3", 0), ("CL-4", 0)),
        overlap=ClaimScope(items=frozenset({"CF-1"})),
        rule="single_valued",
    )
    both = _row(
        "assess_both", "CF-1", "blocked_conflict", (PAIR, EFFECT_PAIR)
    ).model_copy(update={"blocked_by": ("CCF-1", "CCF-2")})
    effect = _row("assess_effect", "CF-1", "answered", (EFFECT_PAIR,))
    snap = with_added(
        snap,
        effect_claim("CL-3", "refund"),
        effect_claim("CL-4", "charge"),
        conflict,
        _conflict_finding("FND-2", EFFECT_PAIR),
    )
    return snap.model_copy(update={"questions": (*snap.questions, both, effect)})
