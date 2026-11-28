"""The matching of a delta against what the newest earlier answer made, the answer a
question keeps, and the change that a match leaves."""

import pytest
from core_helpers import FIRST_RISK, SECOND_RISK, before_losses
from logic.logic_helpers import answer_record, question_row

import asago_stpa.reuse as reuse
from asago_stpa.core import _cites_edits
from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.invariants import InvariantError
from asago_stpa.logic.ledger_state import Change
from asago_stpa.method.common import ANSWER_REF, recited
from asago_stpa.model.base import ProvenanceRef, QuestionDeps
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.purpose import Loss, RiskDisposition
from asago_stpa.model.snapshot import with_added
from asago_stpa.reuse import (
    kept_answer,
    newest_answer,
    recites,
    reused,
    without_restated,
)

KEY = QuestionKey(action="relate_risks_to_losses", subject=FIRST_RISK, scope="risks")
OTHER = QuestionKey(action="relate_risks_to_losses", subject=SECOND_RISK, scope="risks")
READ = ProvenanceRef(kind="record", ref="VAL-1", rev=0)


def cite(answer: str) -> ProvenanceRef:
    return ProvenanceRef(kind="answer", ref=answer, rev=0)


def loss(loss_id: str, statement: str = "A loss.", *origin, rev: int = 0) -> Loss:
    return Loss(
        id=loss_id,
        rev=rev,
        statement=statement,
        from_values=(),
        from_risks=(),
        derived_from=origin,
    )


def delta_of(*records, **fields) -> CandidateDelta:
    return CandidateDelta(
        new=tuple(NewRecord(handle=r.id, record=r) for r in records), **fields
    )


def held(*records, answers: tuple[Answer, ...] = ()):
    """The payments analysis without losses, with the question `KEY` answered by
    `answers` and holding `records`."""
    row = question_row(KEY, QuestionDeps(), answer=answers[-1].id if answers else None)
    snap = before_losses().model_copy(update={"questions": (row,)})
    return with_added(snap, *answers, *records)


def ans(answer_id: str, key: QuestionKey = KEY, digest: str = "digest") -> Answer:
    made = answer_record(answer_id, key, QuestionDeps())
    return made.model_copy(update={"content_digest": digest})


# What an answer made and what it made again.


def test_the_newest_answer_is_the_last_one_of_the_question():
    snap = held(answers=(ans("ANS-1"), ans("ANS-2", OTHER), ans("ANS-3")))
    assert newest_answer(snap, KEY).id == "ANS-3"
    assert newest_answer(snap, OTHER).id == "ANS-2"
    assert newest_answer(snap, QuestionKey(action="define_scope", subject="x")) is None


def test_a_record_that_the_newest_answer_made_again_is_dropped_and_cited_again():
    snap = held(loss("L-1", "A loss.", cite("ANS-1"), READ), answers=(ans("ANS-1"),))
    raw = delta_of(loss("n1", "A loss.", ANSWER_REF, READ))
    got = reused(snap, KEY, raw)
    assert got.new == ()
    (edit,) = got.edits
    assert (edit.id, edit.rev) == ("L-1", 0)
    assert [name for name, _ in edit.fields] == ["derived_from"]
    assert edit == recited(snap.losses[0], (ANSWER_REF, READ))


def test_what_the_answer_says_apart_from_id_revision_and_provenance_decides():
    snap = held(
        loss("L-1", "A loss.", cite("ANS-1"), rev=3),
        loss("L-2", "Another loss.", cite("ANS-1")),
        answers=(ans("ANS-1"),),
    )
    raw = delta_of(
        loss("n1", "A loss.", ANSWER_REF), loss("n2", "A third.", ANSWER_REF)
    )
    got = reused(snap, KEY, raw)
    assert [n.handle for n in got.new] == ["n2"]
    (edit,) = got.edits
    assert (edit.id, edit.rev) == ("L-1", 3)


def test_a_record_that_an_older_answer_made_is_new():
    snap = held(
        loss("L-1", "A loss.", cite("ANS-1")),
        answers=(ans("ANS-1"), ans("ANS-2")),
    )
    raw = delta_of(loss("n1", "A loss.", ANSWER_REF))
    assert reused(snap, KEY, raw) is raw


@pytest.mark.parametrize(
    "origin", [(), (cite("ANS-9"),), (READ,)], ids=["none", "other-answer", "a-read"]
)
def test_a_record_that_no_answer_of_the_question_made_is_new(origin):
    snap = held(
        loss("L-1", "A loss.", *origin),
        answers=(ans("ANS-1"), ans("ANS-9", OTHER)),
    )
    raw = delta_of(loss("n1", "A loss.", ANSWER_REF))
    assert reused(snap, KEY, raw) is raw


def test_a_question_with_no_answer_has_nothing_to_state_again():
    snap = held(loss("L-1", "A loss.", cite("ANS-1")))
    raw = delta_of(loss("n1", "A loss.", ANSWER_REF))
    assert reused(snap, KEY, raw) is raw


def test_a_delta_that_makes_nothing_comes_back_as_it_is():
    snap = held(loss("L-1", "A loss.", cite("ANS-1")), answers=(ans("ANS-1"),))
    raw = CandidateDelta()
    assert reused(snap, KEY, raw) is raw


def test_a_record_the_delta_edits_is_not_matched():
    snap = held(loss("L-1", "A loss.", cite("ANS-1")), answers=(ans("ANS-1"),))
    edit = Edit(id="L-1", rev=0, fields=(("statement", '"Changed."'),))
    raw = delta_of(loss("n1", "A loss.", ANSWER_REF), edits=(edit,))
    assert reused(snap, KEY, raw) is raw


def test_a_record_matches_one_record_at_most():
    snap = held(
        loss("L-1", "A loss.", cite("ANS-1")),
        answers=(ans("ANS-1"),),
    )
    raw = delta_of(loss("n1", "A loss.", ANSWER_REF), loss("n2", "A loss.", ANSWER_REF))
    got = reused(snap, KEY, raw)
    assert [n.handle for n in got.new] == ["n2"]
    assert [e.id for e in got.edits] == ["L-1"]


def test_two_equal_records_match_two_equal_records():
    snap = held(
        loss("L-1", "A loss.", cite("ANS-1")),
        loss("L-2", "A loss.", cite("ANS-1")),
        answers=(ans("ANS-1"),),
    )
    raw = delta_of(loss("n1", "A loss.", ANSWER_REF), loss("n2", "A loss.", ANSWER_REF))
    got = reused(snap, KEY, raw)
    assert got.new == ()
    assert sorted(e.id for e in got.edits) == ["L-1", "L-2"]


def disposition(record_id: str, losses: tuple[str, ...], *origin) -> RiskDisposition:
    return RiskDisposition(
        id=record_id,
        risk=FIRST_RISK,
        status="expressed",
        losses=losses,
        reason=None,
        derived_from=origin,
    )


def test_a_record_that_names_a_record_matches_once_that_one_does():
    snap = held(
        loss("L-1", "A loss.", cite("ANS-1")),
        disposition("RD-1", ("L-1",), cite("ANS-1")),
        answers=(ans("ANS-1"),),
    )
    raw = delta_of(
        disposition("n1", ("n2",), ANSWER_REF), loss("n2", "A loss.", ANSWER_REF)
    )
    got = reused(snap, KEY, raw)
    assert got.new == ()
    assert sorted(e.id for e in got.edits) == ["L-1", "RD-1"]


def test_a_record_that_names_a_record_that_is_new_is_new():
    snap = held(
        loss("L-1", "A loss.", cite("ANS-1")),
        disposition("RD-1", ("L-1",), cite("ANS-1")),
        answers=(ans("ANS-1"),),
    )
    raw = delta_of(
        disposition("n1", ("n2",), ANSWER_REF), loss("n2", "Another.", ANSWER_REF)
    )
    got = reused(snap, KEY, raw)
    assert [n.handle for n in got.new] == ["n1", "n2"]
    assert got.edits == ()


def test_a_reference_to_a_dropped_handle_names_the_record_that_is_there():
    snap = held(loss("L-1", "A loss.", cite("ANS-1")), answers=(ans("ANS-1"),))
    raw = delta_of(
        loss("n1", "A loss.", ANSWER_REF),
        disposition("n2", ("n1",), ANSWER_REF),
    )
    got = reused(snap, KEY, raw)
    (made,) = got.new
    assert made.handle == "n2"
    assert made.record.losses == ("L-1",)


def test_the_matching_that_never_ends_raises(monkeypatch):
    snap = held(loss("L-1", "A loss.", cite("ANS-1")), answers=(ans("ANS-1"),))
    raw = delta_of(
        loss("n1", "A loss.", ANSWER_REF), loss("n2", "Another.", ANSWER_REF)
    )
    counter = iter(range(100))
    monkeypatch.setattr(reuse, "_round", lambda *a: {f"h{next(counter)}": "L-1"})
    with pytest.raises(InvariantError):
        reused(snap, KEY, raw)


def test_the_matching_ends_within_as_many_rounds_as_there_are_records(monkeypatch):
    snap = held(loss("L-1", "A loss.", cite("ANS-1")), answers=(ans("ANS-1"),))
    raw = delta_of(loss("n1", "A loss.", ANSWER_REF))
    calls = []
    real = reuse._round

    def counting(*args):
        calls.append(1)
        return real(*args)

    monkeypatch.setattr(reuse, "_round", counting)
    reused(snap, KEY, raw)
    assert len(calls) == 2


# What a delta replaces.


def test_a_record_that_stays_is_not_replaced(monkeypatch):
    monkeypatch.setattr(
        reuse, "retired_by", lambda snap, ids: frozenset(f"T-{i}" for i in ids)
    )
    snap = held(loss("L-1", "A loss.", cite("ANS-1")), answers=(ans("ANS-1"),))
    change = Change(
        records=frozenset({"L-1", "L-2"}), retired=frozenset({"T-L-1", "T-L-2"})
    )
    got = reuse._survivors(snap, change, frozenset({"L-1"}))
    assert got.records == frozenset({"L-2"})
    assert got.retired == frozenset({"T-L-2"})


def test_a_retirement_that_does_not_follow_the_replaced_records_stays(monkeypatch):
    monkeypatch.setattr(reuse, "retired_by", lambda snap, ids: frozenset())
    snap = held(loss("L-1", "A loss.", cite("ANS-1")), answers=(ans("ANS-1"),))
    change = Change(records=frozenset({"L-1"}), retired=frozenset({"X-1"}))
    got = reuse._survivors(snap, change, frozenset({"L-1"}))
    assert got.records == frozenset()
    assert got.retired == frozenset({"X-1"})


def test_the_change_of_a_delta_that_states_a_record_again_leaves_it_out():
    snap = held(loss("L-1", "A loss.", cite("ANS-1")), answers=(ans("ANS-1"),))
    raw = delta_of(
        loss("n1", "A loss.", ANSWER_REF), change=Change(records=frozenset({"L-1"}))
    )
    assert reused(snap, KEY, raw).change.records == frozenset()


# The answer a question keeps.


def keeping(raw: CandidateDelta, digest: str = "digest", answered: str = "ANS-1"):
    snap = held(answers=(ans("ANS-1"),))
    row = snap.questions[0].model_copy(update={"answer": answered})
    snap = snap.model_copy(update={"questions": (row,)})
    return kept_answer(snap, KEY, digest, raw)


def test_a_question_keeps_the_answer_when_the_reply_says_the_same():
    assert keeping(CandidateDelta()).id == "ANS-1"


def test_a_question_keeps_the_answer_when_the_delta_only_cites_again():
    again = recited(loss("L-1"), (ANSWER_REF,))
    assert keeping(CandidateDelta(edits=(again,))).id == "ANS-1"


def test_a_reply_that_says_another_thing_keeps_no_answer():
    assert keeping(CandidateDelta(), digest="other") is None


def test_a_question_whose_answer_is_another_keeps_none():
    assert keeping(CandidateDelta(), answered="ANS-7") is None


@pytest.mark.parametrize(
    "fields",
    [
        {"new": (NewRecord(handle="n1", record=loss("n1")),)},
        {"edits": (Edit(id="L-1", rev=0, fields=(("statement", '"x"'),)),)},
        {
            "edits": (
                recited(loss("L-1"), (ANSWER_REF,)),
                Edit(id="L-2", rev=0, fields=(("statement", '"x"'),)),
            )
        },
    ],
    ids=["new", "edit", "edit-and-recite"],
)
def test_a_reply_that_adds_or_changes_something_keeps_no_answer(fields):
    assert keeping(CandidateDelta(**fields)) is None


def test_a_question_without_an_answer_or_a_row_keeps_none():
    none = held()
    assert kept_answer(none, KEY, "digest", CandidateDelta()) is None
    snap = held(answers=(ans("ANS-1"),)).model_copy(update={"questions": ()})
    assert kept_answer(snap, KEY, "digest", CandidateDelta()) is None


def test_an_edit_that_sets_only_the_provenance_cites_again():
    assert recites(recited(loss("L-1"), (ANSWER_REF,)))
    assert not recites(Edit(id="L-1", rev=0, fields=(("statement", '"x"'),)))
    assert not recites(
        Edit(id="L-1", rev=0, fields=(("statement", '"x"'), ("derived_from", "[]")))
    )
    assert not recites(Edit(id="L-1", rev=0, fields=()))


def test_an_edit_that_cites_a_record_as_it_is_cited_already_is_dropped():
    held_loss = loss("L-1", "A loss.", cite("ANS-1"), READ)
    snap = held(held_loss, answers=(ans("ANS-1"),))
    same = recited(held_loss, (cite("ANS-1"), READ))
    other = recited(held_loss, (cite("ANS-2"), READ))
    got = without_restated(snap, CandidateDelta(edits=(same, other)))
    assert got.edits == (other,)


def test_an_edit_of_a_record_the_snapshot_lacks_is_not_dropped():
    snap = held()
    edit = recited(loss("L-9"), (ANSWER_REF,))
    assert without_restated(snap, CandidateDelta(edits=(edit,))).edits == (edit,)


# An edit that cites a record again follows the revision the delta makes.


def test_an_edit_that_cites_again_cites_what_the_delta_revises_at_its_new_revision():
    read = ProvenanceRef(kind="record", ref="L-2", rev=0)
    other = ProvenanceRef(kind="record", ref="L-3", rev=0)
    again = Edit(
        id="L-1",
        rev=0,
        fields=(
            (
                "derived_from",
                '[{"kind":"answer","ref":"n1","rev":0},'
                '{"kind":"record","ref":"L-2","rev":0},'
                '{"kind":"record","ref":"L-3","rev":0}]',
            ),
        ),
    )
    revise = Edit(id="L-2", rev=0, fields=(("statement", '"x"'),))
    got = _cites_edits(CandidateDelta(edits=(again, revise)))
    assert got.edits[1] == revise
    assert got.edits[0] == recited(
        loss("L-1"), (cite("n1"), read.model_copy(update={"rev": 1}), other)
    )


def test_an_edit_that_changes_more_than_the_provenance_is_left_as_it_is():
    mixed = Edit(
        id="L-1",
        rev=0,
        fields=(
            ("statement", '"x"'),
            ("derived_from", '[{"kind":"record","ref":"L-2","rev":0}]'),
        ),
    )
    revise = Edit(id="L-2", rev=0, fields=(("statement", '"y"'),))
    got = _cites_edits(CandidateDelta(edits=(mixed, revise)))
    assert got.edits == (mixed, revise)
