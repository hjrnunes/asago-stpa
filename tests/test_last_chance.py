"""A reply that is a decline with its own text and stray answer fields ends its
question as that decline when no correction is left.

Final DeepSeek run, continuation: explain_misleading_information SD-10 flow=none.
Six replies of kind not_assessable or missing_context, each with a text of its own
kind and a filled `conjuncts`, ended the question unknown after its corrections,
which holds assemble_scenarios. Before the last chance the question is corrected.
"""

import pytest
from core_helpers import case_of, child_of, flat_of, payments_complete

import asago_stpa.core as engine
from asago_stpa.aliasing import ViewRefs, build_alias_table
from asago_stpa.core import Round, _children, child_outcome

ACTION = "explain_misleading_information"
CAUSE = {
    "locus": "CA-1",
    "explanation": "The view shows no flow, so nothing can be established.",
    "origin": "environment",
    "failure": False,
}
CONJUNCTS = [
    {"statement": "The information does not reach the assistant.", "causes": [CAUSE]}
]


def six():
    """The six recorded shapes: kind, missing_input, needs."""
    return (
        ("not_assessable", "spans", None),
        ("missing_context", "spans", None),
        ("missing_context", "spans", "spans"),
        ("missing_context", "spans", "spans"),
        ("not_assessable", "The view shows no flows; slide spans are needed.", None),
        ("missing_context", "spans", None),
    )


def reply(key, kind, text, needs, conjuncts=None):
    return flat_of(
        key,
        kind=kind,
        conjuncts=conjuncts or CONJUNCTS,
        missing_input=text,
        needs=needs,
    )


UNREAL = [{"statement": "x", "causes": [{**CAUSE, "locus": "ZZ-1"}]}]


def asked(attempts=0, repeated=False):
    snap = payments_complete().snapshot
    children = (child_of(snap, ACTION, "SD-2", "flow=none", "c1"),)
    aliases = build_alias_table(snap, ViewRefs(elements={"CA-1"}))
    case = case_of(snap, children, aliases=aliases)
    held = tuple(
        q.model_copy(update={"attempts": attempts}) if q.key.action == ACTION else q
        for q in case.snap.questions
    )
    snap = case.snap.model_copy(update={"questions": held})
    rnd = Round(prepared=case.prepared, max_corrections=2, repeated=repeated)
    return snap, rnd, _children(snap, case.prepared)[0]


@pytest.mark.parametrize("shape", six())
def test_the_reply_as_the_last_attempt_ends_not_assessable(shape):
    snap, rnd, child = asked(attempts=2)
    made = child_outcome(snap, rnd, child, reply(child.info.key, *shape), 0)
    assert made.update.status == "not_assessable"
    assert made.update.reason == shape[1]
    (found,) = made.delta.findings
    assert found.rule == engine.RELABELLED_RULE
    assert "no correction was left" in found.message
    assert "conjuncts" in found.message
    assert ("needs" in found.message) == (shape[2] is not None)
    assert [a.id for a in made.delta.answers] == [made.update.answer]


@pytest.mark.parametrize("shape", six())
def test_the_reply_as_the_first_attempt_is_corrected(shape):
    snap, rnd, child = asked(attempts=0)
    made = child_outcome(snap, rnd, child, reply(child.info.key, *shape), 0)
    assert made.update.status == "open"
    assert made.update.correction


def test_an_identical_failure_ends_with_the_decline_too():
    snap, rnd, child = asked(attempts=0, repeated=True)
    shape = six()[0]
    made = child_outcome(snap, rnd, child, reply(child.info.key, *shape), 0)
    assert made.update.status == "not_assessable"


def test_a_text_without_words_ends_unknown_as_before():
    snap, rnd, child = asked(attempts=2)
    for text in ("...", "  ", None):
        shape = ("not_assessable", text, None)
        made = child_outcome(snap, rnd, child, reply(child.info.key, *shape, UNREAL), 0)
        assert made.update.status == "unknown"
        assert made.update.reason.startswith("invalid_after_corrections")


def test_a_reply_without_a_text_of_its_kind_ends_unknown_as_before():
    snap, rnd, child = asked(attempts=2)
    for kind in ("answer", "unknown"):
        made = child_outcome(
            snap, rnd, child, reply(child.info.key, kind, "x", None, UNREAL), 0
        )
        assert made.update.status == "unknown"


def test_a_question_that_recovers_on_a_correction_is_untouched():
    snap, rnd, child = asked(attempts=2)
    key = child.info.key
    clean = {"kind": "not_assessable", "missing_input": "The flows are not shown."}
    made = child_outcome(snap, rnd, child, flat_of(key, **clean), 0)
    assert made.update.status == "not_assessable"
    assert not made.delta.findings
    good = flat_of(key, kind="answer", conjuncts=CONJUNCTS)
    made = child_outcome(snap, rnd, child, good, 0)
    assert made.update.status == "answered"
    assert not [f for f in made.delta.findings if "no correction" in f.message]


def test_the_texts_of_the_kinds_are_the_note_and_the_missing_input():
    more = {"conjuncts": CONJUNCTS}
    assert engine._declined({"kind": "unknown", "note": "x", **more}) == (
        "unknown",
        "x",
    )
    miss = {"kind": "missing_context", "missing_input": "y", **more}
    assert engine._declined(miss) == ("not_assessable", "y")
    na = {"kind": "not_applicable", "reason": "z", **more}
    assert engine._declined(na) == ("not_applicable", "z")
    assert engine._declined({"kind": "answer", "note": "x", **more}) is None
    assert engine._declined("text") is None


def test_a_decline_with_no_answer_field_is_not_read_here():
    assert engine._declined({"kind": "unknown", "note": "x"}) is None
    assert engine._declined({"kind": "missing_context", "missing_input": "y"}) is None
    snap, rnd, child = asked(attempts=2)
    key = child.info.key
    made = child_outcome(
        snap, rnd, child, flat_of(key, kind="missing_context", missing_input="y"), 0
    )
    assert made.update.status == "unknown"
