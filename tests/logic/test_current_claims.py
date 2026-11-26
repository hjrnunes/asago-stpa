"""Tests for the claims that stand when a question is answered again.

A new answer to a question does not edit what the answer before it made: the older
claims stay in the snapshot as history. The latest answer of a question defines
the claims that stand. A history claim holds nothing up or down, forms no conflict
and is no claim of its pair. A claim whose answer is lost for another reason, such
as a question that waits to be asked again, still makes its subject unavailable.
"""

import pytest
from logic_helpers import (
    answer_record,
    claim,
    deps_v,
    derived_from_answer,
    freshness_claim,
    freshness_conflict,
    impl,
    key,
    question_row,
    ref,
    resolution,
)

from asago_stpa.logic.availability import (
    blocking_conflicts,
    claim_edges,
    claim_ref_satisfied,
    directly_unavailable,
    question_nodes,
    unavailable_ids,
)
from asago_stpa.logic.claim_state import (
    active_claims,
    claim_state,
    conflict_state,
    find_conflicts,
    open_conflicts,
    standings,
)
from asago_stpa.logic.current import history_answers, history_claims
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.snapshot import Snapshot, get, with_added

ASKED = key("identify_belief_updates", "B-1", "")
OTHER = key("identify_belief_updates", "B-2", "")
SUBJECT = "IF-1"


def _evidenced(claim_id: str, answer_id: str):
    """An implementation claim on `IF-1` that cites the answer that made it."""
    plain = claim(
        SUBJECT,
        "implementation",
        items={SUBJECT},
        value=impl("evidenced"),
        claim_id=claim_id,
    )
    return derived_from_answer(plain, answer_id)


def _fresh(claim_id: str, unit: str, answer_id: str):
    """A freshness claim on `IF-1` that cites the answer that made it."""
    return derived_from_answer(
        freshness_claim(claim_id, 1, unit, subject=SUBJECT), answer_id
    )


def _asked(snap: Snapshot, *answers: str, question=ASKED, status="answered"):
    """`snap` with the answers to `question` in order and its ledger entry, which
    names the last of them and holds what that answer was bound against."""
    held = tuple(
        answer_record(answer_id, question, deps_v(number))
        for number, answer_id in enumerate(answers, 1)
    )
    row = question_row(
        question, deps_v(len(answers)), status=status, answer=answers[-1]
    )
    return with_added(snap, *held).model_copy(
        update={"questions": (*snap.questions, row)}
    )


@pytest.fixture
def asked_three_times(complete_snapshot: Snapshot) -> Snapshot:
    """Three answers made the same claim about `IF-1`: `CL-1`, `CL-2`, `CL-3`."""
    snap = with_added(
        complete_snapshot,
        _evidenced("CL-1", "ANS-1"),
        _evidenced("CL-2", "ANS-2"),
        _evidenced("CL-3", "ANS-3"),
    )
    return _asked(snap, "ANS-1", "ANS-2", "ANS-3")


@pytest.fixture
def asked_again_with_other_values(complete_snapshot: Snapshot) -> Snapshot:
    """`ANS-1` read the freshness of `IF-1` as a month, `ANS-2` as a day."""
    snap = with_added(
        complete_snapshot,
        _fresh("CL-1", "month", "ANS-1"),
        _fresh("CL-2", "day", "ANS-2"),
    )
    return _asked(snap, "ANS-1", "ANS-2")


# What stands.


def test_the_answers_a_later_answer_replaced_are_history(asked_three_times):
    assert history_answers(asked_three_times) == {"ANS-1", "ANS-2"}


def test_the_claims_of_those_answers_are_history(asked_three_times):
    assert history_claims(asked_three_times) == {"CL-1", "CL-2"}


def test_a_claim_with_no_answer_stands(complete_snapshot):
    plain = claim(SUBJECT, "implementation", items={SUBJECT}, value=impl("evidenced"))
    assert history_claims(with_added(complete_snapshot, plain)) == frozenset()


def test_a_claim_of_an_answer_the_snapshot_lacks_stands(complete_snapshot):
    snap = with_added(complete_snapshot, _evidenced("CL-1", "ANS-9"))
    assert history_claims(snap) == frozenset()


def test_the_answers_of_two_questions_do_not_replace_each_other(complete_snapshot):
    snap = with_added(
        complete_snapshot, _evidenced("CL-1", "ANS-1"), _evidenced("CL-2", "ANS-2")
    )
    snap = _asked(snap, "ANS-1")
    snap = _asked(snap, "ANS-2", question=OTHER)
    assert history_claims(snap) == frozenset()


def test_a_claim_that_cites_the_latest_answer_among_others_stands(complete_snapshot):
    held = _evidenced("CL-1", "ANS-1")
    both = held.model_copy(
        update={"derived_from": (*held.derived_from, ref("answer", "ANS-2"))}
    )
    snap = _asked(with_added(complete_snapshot, both), "ANS-1", "ANS-2")
    assert history_claims(snap) == {"CL-1"}


def test_a_history_claim_is_superseded_and_the_rest_are_active(asked_three_times):
    assert dict(standings(asked_three_times)) == {
        "CL-1": "superseded",
        "CL-2": "superseded",
        "CL-3": "active",
    }


def test_a_resolution_outcome_wins_over_history(asked_again_with_other_values):
    both = with_added(
        asked_again_with_other_values,
        _fresh("CL-3", "hour", "ANS-1"),
        freshness_conflict("CCF-1", "CL-1", "CL-3", subject=SUBJECT),
    )
    withdrawn = with_added(both, resolution(both, "withdraw"))
    assert dict(standings(withdrawn)) == {
        "CL-1": "withdrawn",
        "CL-2": "active",
        "CL-3": "withdrawn",
    }


# Availability.


def test_the_claims_of_older_answers_do_not_hold_the_subject_up(asked_three_times):
    gone = unavailable_ids(asked_three_times)
    assert gone == {"ANS-1", "ANS-2", "CL-1", "CL-2"}
    assert directly_unavailable(asked_three_times) == gone


def test_only_the_latest_claim_is_an_edge_of_its_subject(asked_three_times):
    assert [e for e in claim_edges(asked_three_times) if e[0] == SUBJECT] == [
        (SUBJECT, "CL-3")
    ]


def test_a_history_claim_is_not_satisfied_as_provenance(asked_three_times):
    assert not claim_ref_satisfied(asked_three_times, ref("claim", "CL-1"))
    assert claim_ref_satisfied(asked_three_times, ref("claim", "CL-3"))


@pytest.mark.parametrize("status", ["stale", "open", "scheduled", "blocked_conflict"])
def test_the_claim_of_a_question_waiting_to_be_asked_again_holds_its_subject(
    complete_snapshot, status
):
    snap = _asked(
        with_added(complete_snapshot, _evidenced("CL-1", "ANS-1")),
        "ANS-1",
        status=status,
    )
    assert history_claims(snap) == frozenset()
    assert {"ANS-1", "CL-1", SUBJECT} <= unavailable_ids(snap)


def test_the_claim_of_the_latest_answer_holds_the_subject_when_it_is_lost(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot,
        _evidenced("CL-1", "ANS-1"),
        _evidenced("CL-2", "ANS-2"),
    )
    gone = unavailable_ids(_asked(snap, "ANS-1", "ANS-2", status="stale"))
    assert {"ANS-2", "CL-2", SUBJECT} <= gone


# Conflicts.


def test_claims_of_successive_answers_form_no_conflict(asked_again_with_other_values):
    snap = asked_again_with_other_values
    assert find_conflicts(snap) == ()
    assert [c.id for c in active_claims(snap, SUBJECT, "freshness")] == ["CL-2"]


def test_the_claims_of_one_answer_still_conflict(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        _fresh("CL-1", "month", "ANS-1"),
        _fresh("CL-2", "day", "ANS-1"),
    )
    (found,) = find_conflicts(_asked(snap, "ANS-1"))
    assert [c for c, _ in found.claims] == ["CL-1", "CL-2"]


def test_the_claims_of_two_questions_still_conflict(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        _fresh("CL-1", "month", "ANS-1"),
        _fresh("CL-2", "day", "ANS-2"),
    )
    snap = _asked(_asked(snap, "ANS-1"), "ANS-2", question=OTHER)
    assert len(find_conflicts(snap)) == 1


def test_a_current_claim_conflicts_with_one_of_another_question_not_with_history(
    asked_again_with_other_values,
):
    snap = with_added(asked_again_with_other_values, _fresh("CL-3", "hour", "ANS-3"))
    snap = _asked(snap, "ANS-3", question=OTHER)
    (found,) = find_conflicts(snap)
    assert [c for c, _ in found.claims] == ["CL-2", "CL-3"]


def test_a_conflict_whose_claims_became_history_is_historical(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        _fresh("CL-1", "month", "ANS-1"),
        _fresh("CL-2", "day", "ANS-1"),
        freshness_conflict("CCF-1", "CL-1", "CL-2", subject=SUBJECT),
    )
    asked = _asked(snap, "ANS-1")
    assert conflict_state(asked, get(asked, "CCF-1")) == "open"
    again = with_added(
        asked, _evidenced("CL-3", "ANS-2"), answer_record("ANS-2", ASKED, deps_v(2))
    )
    assert conflict_state(again, get(again, "CCF-1")) == "historical"
    assert open_conflicts(again) == ()
    assert find_conflicts(again) == ()


def test_the_state_of_a_pair_lists_history_claims_as_history(
    asked_again_with_other_values,
):
    state = claim_state(asked_again_with_other_values, SUBJECT, "freshness")
    assert (state.status, state.claims, state.history, state.conflicts) == (
        "known",
        ("CL-2",),
        ("CL-1",),
        (),
    )


# What a question reads.


def test_a_question_reads_the_current_claims_of_a_pair(asked_again_with_other_values):
    deps = QuestionDeps(claims=frozenset({f"{SUBJECT}|freshness"}))
    assert question_nodes(asked_again_with_other_values, deps) == {"CL-2"}


def test_a_history_claim_in_a_conflict_blocks_no_question(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        _fresh("CL-1", "month", "ANS-1"),
        _fresh("CL-2", "day", "ANS-1"),
        freshness_conflict("CCF-1", "CL-1", "CL-2", subject=SUBJECT),
    )
    reader = key("assess_belief_updates", SUBJECT, "")
    deps = QuestionDeps(claims=frozenset({f"{SUBJECT}|freshness"}))
    snap = _asked(snap, "ANS-1")
    snap = snap.model_copy(
        update={
            "questions": (*snap.questions, question_row(reader, deps, status="open"))
        }
    )
    assert blocking_conflicts(snap, reader) == ("CCF-1",)
    again = with_added(
        snap, _evidenced("CL-3", "ANS-2"), answer_record("ANS-2", ASKED, deps_v(2))
    )
    assert blocking_conflicts(again, reader) == ()
