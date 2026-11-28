"""Tests that a view and a prompt leave out the records that a later answer
superseded, and keep the records that are only stale, that a run made or that a
record which stands still names.

`X-9` is a copy of `X-5` of the payments structure that nothing names. It is
renamed and made to cite an answer. When that answer is the latest of its question
the view lists the variable; when a later answer to the same question replaced it,
the variable is history and no view lists it.
"""

from logic.logic_helpers import answer_record, deps_v, question_row, ref
from prompts.prompt_helpers import build_request

from asago_stpa.logic.availability import unavailable_ids
from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.ledger import DeterministicRun, QuestionDeps, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.prompts.render import render_request
from asago_stpa.views.project import project, view_ids

FAMILY = "identify_variables"
SPENT = "Spent-name-of-the-ninth-variable"
ASKED = QuestionKey(action="identify_vulnerability_variables", subject="V-1")
LISTING = QuestionKey(action="identify_vulnerability_variables", subject="V-1")


def _nine(snap: Snapshot, *refs: ProvenanceRef) -> Snapshot:
    """`snap` with `X-9`, named `SPENT` and derived from `refs`."""
    held = get(snap, "X-5").model_copy(
        update={"id": "X-9", "name": SPENT, "derived_from": refs}
    )
    return with_added(snap, held)


def _answered_twice(snap: Snapshot) -> Snapshot:
    """`ANS-1` is replaced by `ANS-2`, and the ledger holds the latest."""
    answers = (
        answer_record("ANS-1", ASKED, deps_v(1)),
        answer_record("ANS-2", ASKED, deps_v(1)),
    )
    held = question_row(ASKED, deps_v(1), answer="ANS-2", subjects=("V-1",))
    return with_added(snap, *answers).model_copy(
        update={"questions": (*snap.questions, held)}
    )


def _listed(snap: Snapshot, aliases) -> list[str]:
    view = project(snap, FAMILY, LISTING, aliases)
    return [line.ref for line in view.variables]


def test_the_view_lists_a_variable_of_the_latest_answer(
    pay_snap_requirements, pay_aliases
):
    snap = _nine(_answered_twice(pay_snap_requirements), ref("answer", "ANS-2"))
    assert "X-9" in _listed(snap, pay_aliases)


def test_the_view_leaves_out_a_variable_of_a_replaced_answer(
    pay_snap_requirements, pay_aliases
):
    snap = _nine(_answered_twice(pay_snap_requirements), ref("answer", "ANS-1"))
    shown = _listed(snap, pay_aliases)
    assert "X-9" not in shown
    assert shown == _listed(pay_snap_requirements, pay_aliases)


def test_the_view_lists_a_variable_of_a_replaced_answer_that_a_record_names(
    pay_snap_requirements, pay_aliases
):
    """`X-3` is named by the beliefs and the claims of the structure, which stand."""
    held = get(pay_snap_requirements, "X-3")
    snap = with_replaced(
        _answered_twice(pay_snap_requirements),
        held.model_copy(update={"rev": 1, "derived_from": (ref("answer", "ANS-1"),)}),
    )
    assert "X-3" in _listed(snap, pay_aliases)


def test_the_view_ids_leave_out_a_variable_of_a_replaced_answer(
    pay_snap_requirements,
):
    snap = _nine(_answered_twice(pay_snap_requirements), ref("answer", "ANS-2"))
    before = view_ids(snap, FAMILY, LISTING).elements
    after = view_ids(
        _nine(_answered_twice(pay_snap_requirements), ref("answer", "ANS-1")),
        FAMILY,
        LISTING,
    ).elements
    assert "X-9" in before
    assert before - after == {"X-9"}


def test_the_view_lists_a_variable_that_is_stale_and_not_replaced(
    pay_snap_requirements, pay_aliases
):
    """The only answer to the question rests on premises that moved, so the
    variable is unavailable. A later answer has not replaced it, so it stays."""
    snap = _nine(pay_snap_requirements, ref("answer", "ANS-1"))
    snap = with_added(snap, answer_record("ANS-1", ASKED, deps_v(1)))
    snap = snap.model_copy(
        update={
            "questions": (
                *snap.questions,
                question_row(ASKED, deps_v(2), answer="ANS-1", subjects=("V-1",)),
            )
        }
    )
    assert "X-9" in unavailable_ids(snap)
    assert "X-9" in _listed(snap, pay_aliases)


def test_the_view_lists_a_variable_of_a_run_that_a_later_run_replaced(
    pay_snap_requirements, pay_aliases
):
    runs = tuple(
        DeterministicRun(
            id=run_id,
            action="derive_ucas",
            subject="CA-1",
            deps=QuestionDeps(),
            input_digest=run_id,
            outcome="produced",
            outputs=(),
            findings=(),
        )
        for run_id in ("DR-901", "DR-902")
    )
    snap = _nine(
        with_added(pay_snap_requirements, *runs), ref("deterministic", "DR-901")
    )
    assert "X-9" in _listed(snap, pay_aliases)


def test_the_next_prompt_of_a_re_asked_question_leaves_out_what_the_old_answer_made(
    pay_snap_requirements,
):
    base = _answered_twice(pay_snap_requirements)
    kept = _nine(base, ref("answer", "ANS-2"))
    spent = _nine(base, ref("answer", "ANS-1"))
    texts = {
        label: render_request(*build_request(snap, FAMILY, (LISTING,)))[1]
        for label, snap in (("kept", kept), ("spent", spent))
    }
    assert SPENT in texts["kept"]
    assert SPENT not in texts["spent"]
