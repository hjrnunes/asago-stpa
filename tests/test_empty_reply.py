"""A child whose reply is an empty object reopens its question.

The error of an empty reply is a union with no tag, which the error text reads at
no location; the text must not index into the empty location.
"""

from core_helpers import case_open_path

from asago_stpa.core import Round, _children, child_outcome


def test_an_empty_reply_reopens_its_question_with_a_correction():
    snap, prepared = case_open_path()
    rnd = Round(prepared=prepared, max_corrections=2, repeated=False)
    for child in _children(snap, prepared):
        made = child_outcome(snap, rnd, child, {}, 0)
        assert made.update.status == "open"
        assert made.update.correction
