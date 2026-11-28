"""Tests that the subjects of an action, and so the dependencies of its questions,
are read from the live snapshot: a variable that a replaced answer made takes no part
in what a question that lists the variables reads.
"""

from logic.logic_helpers import answer_record, deps_v, ref

from asago_stpa.core import _enumerated, _subject_of
from asago_stpa.ledger.generate import questions_for
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced

ACTION = "identify_vulnerability_variables"
ASKED = QuestionKey(action="decompose_variables", subject="V-1")


def _spent(snap: Snapshot, variable: str, answer: str) -> Snapshot:
    """`ANS-1` is replaced by `ANS-2` for one question, and `variable` cites
    `answer`."""
    answers = (
        answer_record("ANS-1", ASKED, deps_v(1)),
        answer_record("ANS-2", ASKED, deps_v(1)),
    )
    held = get(snap, variable)
    cited = held.model_copy(
        update={"rev": held.rev + 1, "derived_from": (ref("answer", answer),)}
    )
    return with_replaced(with_added(snap, *answers), cited)


def _without(snap: Snapshot, variable: str) -> Snapshot:
    kept = tuple(v for v in snap.variables if v.id != variable)
    return snap.model_copy(update={"variables": kept})


def _reads(subjects, key: str = "V-1"):
    (found,) = (s for s in subjects if s.key == key)
    return found.deps.collections


def _enumerated_subjects(snap: Snapshot):
    """What the engine enumerates for the action on `snap`."""
    keys = tuple(
        QuestionKey(action=ACTION, subject=s.key, scope=s.scope)
        for s in by_name(ACTION).enumerate(snap)
    )
    return tuple(_enumerated(snap, keys).values())


def test_a_subject_reads_the_variables_of_the_latest_answers_only(
    pay_snapshot_variables,
):
    spec = by_name(ACTION)
    snap = _spent(pay_snapshot_variables, "X-3", "ANS-1")
    held = _reads(spec.enumerate(snap))
    gone = _reads(spec.enumerate(_without(snap, "X-3")))
    assert held != gone
    assert _reads(_enumerated_subjects(snap)) == gone


def test_a_variable_of_the_latest_answer_is_read(pay_snapshot_variables):
    spec = by_name(ACTION)
    snap = _spent(pay_snapshot_variables, "X-3", "ANS-2")
    assert _reads(_enumerated_subjects(snap)) == _reads(spec.enumerate(snap))


def test_a_snapshot_without_history_gives_the_subjects_of_enumerate(
    pay_snapshot_variables,
):
    spec = by_name(ACTION)
    assert _enumerated_subjects(pay_snapshot_variables) == spec.enumerate(
        pay_snapshot_variables
    )


def test_the_question_of_a_subject_holds_the_digest_of_the_live_variables(
    pay_snapshot_variables,
):
    spec = by_name(ACTION)
    snap = _spent(pay_snapshot_variables, "X-3", "ANS-1")
    (held,) = (q for q in questions_for(snap, spec) if q.key.subject == "V-1")
    assert held.deps.collections == _reads(spec.enumerate(_without(snap, "X-3")))


def test_the_engine_enumerates_the_subjects_on_the_live_snapshot(
    pay_snapshot_variables,
):
    spec = by_name(ACTION)
    snap = _spent(pay_snapshot_variables, "X-3", "ANS-1")
    key = QuestionKey(action=ACTION, subject="V-1", scope="")
    gone = _reads(spec.enumerate(_without(snap, "X-3")))
    assert _enumerated(snap, (key,))[key].deps.collections == gone
    assert _subject_of(snap, spec, key).deps.collections == gone
