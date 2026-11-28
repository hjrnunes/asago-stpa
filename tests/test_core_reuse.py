"""A question asked again states what its earlier answer made without making it twice.

A record that the newest earlier answer to a question made, and that the new answer
states again, stays: it keeps its id and its revision and is cited again for the new
answer. A record that the answer states in other words, or that only an older answer
made, is new. A question whose reply says the same and makes nothing new keeps the
answer it has. These tests put the replies through the engine, as a run does.
"""

import json

import pytest
from core_helpers import (
    case_three,
    flat_of,
    relate_reply,
    submission,
    three_replies,
)

from asago_stpa.core import (
    Round,
    _children,
    apply,
    child_outcome,
    compile_submission,
)
from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.logic.availability import answer_ref_satisfied, unavailable_ids
from asago_stpa.logic.ledger_state import staled
from asago_stpa.model.base import ProvenanceRef, QuestionDeps, deps_digest
from asago_stpa.model.snapshot import get, with_added


def _prepared_again(snap, prepared, n):
    """The request of `prepared` asked again as request `n`, on `snap` with each of
    its questions stale and still holding its answer."""
    keys = set(prepared.children)
    rows = tuple(staled(q) if q.key in keys else q for q in snap.questions)
    again = prepared.model_copy(update={"request_id": f"req-{n}", "base_rev": snap.rev})
    return snap.model_copy(update={"questions": rows}), again


def _asked_again(snap, prepared, n, replies):
    """`snap` after `replies` answer the request again, and the delta."""
    stale, again = _prepared_again(snap, prepared, n)
    delta = compile_submission(stale, again, submission(again, **replies))
    return apply(stale, delta), delta


@pytest.fixture(scope="module")
def first():
    """The case of three children, answered once: `(snap, prepared, replies)`."""
    snap, prepared = case_three()
    replies = three_replies(prepared)
    delta = compile_submission(snap, prepared, submission(prepared, **replies))
    return apply(snap, delta), prepared, replies


def _losses(snap):
    return [(loss.id, loss.rev, loss.statement) for loss in snap.losses]


def _answers(snap, action):
    return [a.id for a in snap.answers if a.question.action == action]


def test_a_reply_that_says_the_same_makes_nothing_and_adds_no_answer(first):
    snap, prepared, replies = first
    again, delta = _asked_again(snap, prepared, 2, replies)
    assert (delta.new, delta.claims, delta.edits, delta.answers) == ((), (), (), ())
    assert again.losses == snap.losses
    assert again.risk_dispositions == snap.risk_dispositions
    assert again.answers == snap.answers
    assert len(again.answers) == 3


def test_a_question_that_keeps_its_answer_names_it_and_is_answered(first):
    snap, prepared, replies = first
    again, delta = _asked_again(snap, prepared, 2, replies)
    held = {q.key: q for q in again.questions}
    before = {q.key: q for q in snap.questions}
    for key in prepared.children:
        assert held[key].status == "answered"
        assert held[key].answer == before[key].answer
    assert [u.answer for u in delta.question_updates] == ["ANS-1", "ANS-2", "ANS-3"]


def test_a_kept_answer_rests_on_what_its_question_reads_now(first):
    snap, prepared, replies = first
    key = prepared.children[0]
    other = QuestionDeps(spec_digest="elsewhere")
    moved = snap.model_copy(
        update={
            "questions": tuple(
                q.model_copy(update={"deps": other}) if q.key == key else q
                for q in snap.questions
            )
        }
    )
    again, _ = _asked_again(moved, prepared, 2, replies)
    (row,) = (q for q in again.questions if q.key == key)
    (answer,) = (a for a in again.answers if a.id == row.answer)
    assert deps_digest(row.deps) != deps_digest(other)
    assert deps_digest(answer.premises) == deps_digest(row.deps)
    current = ProvenanceRef(kind="answer", ref=answer.id, rev=0)
    assert answer_ref_satisfied(again, current)


def test_a_kept_answer_cites_no_revision_it_made(first):
    snap, prepared, replies = first
    answer = snap.answers[0].model_copy(
        update={"derived_from": (ProvenanceRef(kind="record", ref="L-1", rev=0),)}
    )
    held = snap.model_copy(update={"answers": (answer, *snap.answers[1:])})
    again, _ = _asked_again(held, prepared, 2, replies)
    assert again.answers[0].derived_from == ()
    assert again.answers[1:] == snap.answers[1:]


def _renamed_stakeholder(snap):
    """`snap` after a later step edited a stakeholder that no question reads."""
    (stakeholder, *_) = snap.stakeholders
    edit = Edit(
        id=stakeholder.id,
        rev=stakeholder.rev,
        fields=(("name", json.dumps("the owner of the shop")),),
    )
    return apply(snap, CandidateDelta(base_rev=snap.rev, edits=(edit,)))


def test_a_kept_answer_and_its_records_stay_available_after_a_later_edit(first):
    """The answer before cited a revision that its question does not read. The
    kept answer cites none, so the edit that moves the record on, by a later step
    that the question has no part in, makes neither the answer nor the records
    that cite it unavailable. The answer that kept its citation would be."""
    snap, prepared, replies = first
    (stakeholder, *_) = snap.stakeholders
    cited = ProvenanceRef(kind="record", ref=stakeholder.id, rev=stakeholder.rev)
    held = snap.model_copy(
        update={
            "answers": (
                snap.answers[0].model_copy(update={"derived_from": (cited,)}),
                *snap.answers[1:],
            )
        }
    )
    ref = ProvenanceRef(kind="answer", ref="ANS-1", rev=0)
    citing = {
        r.id for r in (*held.losses, *held.risk_dispositions) if ref in r.derived_from
    }
    assert citing
    assert "ANS-1" in unavailable_ids(_renamed_stakeholder(held))

    again, _ = _asked_again(held, prepared, 2, replies)
    later = _renamed_stakeholder(again)
    assert answer_ref_satisfied(later, ref)
    assert unavailable_ids(later) == frozenset()
    assert citing.isdisjoint(unavailable_ids(later))


def test_the_delta_of_a_kept_answer_applies_once(first):
    snap, prepared, replies = first
    stale, again = _prepared_again(snap, prepared, 2)
    delta = compile_submission(stale, again, submission(again, **replies))
    done = apply(stale, delta)
    assert apply(done, delta) is done


def test_a_changed_reply_makes_its_record_and_leaves_the_others(first):
    snap, prepared, replies = first
    one, two, three = prepared.children
    changed = {**replies, "c2": relate_reply(two, "Another second loss.")}
    again, delta = _asked_again(snap, prepared, 2, changed)
    assert _losses(again) == [*_losses(snap), ("L-4", 0, "Another second loss.")]
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert [a.id for a in delta.answers] == ["n3"]
    assert [u.answer for u in delta.question_updates] == ["ANS-1", "n3", "ANS-3"]
    assert _answers(again, two.action) == ["ANS-1", "ANS-2", "ANS-4"]


def test_the_children_after_a_kept_one_number_from_the_handles_before_it(first):
    snap, prepared, replies = first
    one, two, three = prepared.children
    changed = {
        "c1": relate_reply(one, "New first."),
        "c2": replies["c2"],
        "c3": flat_of(three, kind="answer", losses=[{"statement": "New third."}]),
    }
    again, delta = _asked_again(snap, prepared, 2, changed)
    assert [n.handle for n in delta.new] == ["n1", "n2", "n4"]
    assert [a.id for a in delta.answers] == ["n3", "n5"]
    assert [u.answer for u in delta.question_updates] == ["n3", "ANS-2", "n5"]
    assert _losses(again)[-2:] == [(("L-4"), 0, "New first."), ("L-5", 0, "New third.")]


def test_a_child_that_keeps_its_answer_uses_no_handle(first):
    snap, prepared, replies = first
    stale, again = _prepared_again(snap, prepared, 2)
    rnd = Round(prepared=again, max_corrections=2, repeated=False)
    kept, changed = (
        _children(stale, again)[0],
        _children(stale, again)[2],
    )
    same = child_outcome(stale, rnd, kept, replies["c1"], 4)
    assert (same.handles, same.delta.new, same.delta.answers) == (0, (), ())
    other = flat_of(changed.info.key, kind="answer", losses=[{"statement": "More."}])
    made = child_outcome(stale, rnd, changed, other, 4)
    assert made.handles == 2
    assert [n.handle for n in made.delta.new] == ["n5"]
    assert [a.id for a in made.delta.answers] == ["n6"]


def test_a_reply_then_another_then_the_first_again_makes_the_first_again(first):
    snap, prepared, replies = first
    one = prepared.children[0]
    other = {**replies, "c1": relate_reply(one, "A different first loss.")}
    second, _ = _asked_again(snap, prepared, 2, other)
    third, delta = _asked_again(second, prepared, 3, replies)
    assert [
        n.record.statement for n in delta.new if hasattr(n.record, "statement")
    ] == ["A first loss."]
    assert [loss.statement for loss in third.losses] == [
        "A first loss.",
        "A second loss.",
        "A third loss.",
        "A different first loss.",
        "A first loss.",
    ]
    assert len({loss.id for loss in third.losses}) == 5


def test_a_record_the_reply_states_again_is_cited_for_the_new_answer(first):
    snap, prepared, replies = first
    three = prepared.children[2]
    both = flat_of(
        three,
        kind="answer",
        losses=[{"statement": "A third loss."}, {"statement": "B"}],
    )
    held, _ = _asked_again(snap, prepared, 2, {**replies, "c3": both})
    dependent = get(held, "L-3").model_copy(
        update={
            "id": "L-9",
            "derived_from": (ProvenanceRef(kind="record", ref="L-3", rev=0),),
        }
    )
    held = with_added(held, dependent)
    shown = {"c1": replies["c1"], "c2": replies["c2"], "c3": both}
    again, _ = _asked_again(held, prepared, 3, {**shown, "c3": {**both}})
    third = get(again, "L-3")
    assert third.rev == 0
    assert third.derived_from[0] == ProvenanceRef(kind="answer", ref="ANS-4", rev=0)
    assert "L-9" not in unavailable_ids(again)
    assert "L-3" not in unavailable_ids(again)


def test_an_answer_that_restates_a_record_and_adds_one_makes_only_the_new_one(first):
    snap, prepared, replies = first
    three = prepared.children[2]
    more = flat_of(
        three,
        kind="answer",
        losses=[{"statement": "A third loss."}, {"statement": "A fourth loss."}],
    )
    again, delta = _asked_again(snap, prepared, 2, {**replies, "c3": more})
    assert [(n.handle, n.record.statement) for n in delta.new] == [
        ("n1", "A fourth loss.")
    ]
    assert _losses(again) == [*_losses(snap), ("L-4", 0, "A fourth loss.")]
    assert get(again, "L-3").derived_from[0].ref == "ANS-4"
    assert get(again, "L-3").rev == 0
    assert get(again, "L-1").derived_from[0].ref == "ANS-1"
