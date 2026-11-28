"""Tests for staleness, blocking, scheduled discharge and the run status."""

from typing import get_args

import pytest
from contract.builders import (
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)
from hypothesis import given
from hypothesis import strategies as st
from logic_helpers import (
    finding_record,
    finding_status,
    key,
    question_changed,
    question_row,
    resolution,
    row_of,
    status_of,
    with_questions,
)
from resolve_helpers import with_effect_conflict

from asago_stpa.logic import availability
from asago_stpa.logic.availability import blocking_conflicts, reference_edges
from asago_stpa.logic.claim_state import (
    apply_resolution,
    find_conflicts,
    open_conflicts,
)
from asago_stpa.logic.ledger_state import (
    DESTINATION_STEPS,
    INCOMPLETE_STATUSES,
    INVALID_REPLY_PREFIX,
    Change,
    collection_readers,
    deps_touched,
    destination_done,
    discharge_scheduled,
    discharger,
    ended_on_invalid_replies,
    finding_touched,
    has_incomplete_work,
    has_unknowns,
    mark_stale,
    question_touched,
    reblocked,
    refresh_blocks,
    run_status,
    staled,
)
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.ledger import (
    IDENTICAL_FAILURE,
    INVALID_AFTER_CORRECTIONS,
    TERMINAL,
    QuestionKey,
    QuestionStatus,
)
from asago_stpa.model.snapshot import get, with_added

ALL_STATUSES = get_args(QuestionStatus)
BUILDERS = (payments_complete, payments_partial, payments_blocked, empty_complete)
NO_QUESTION = "no question generated for this element"

# Run status.

STATUS_TO_RUN = {
    "answered": "closed",
    "not_applicable": "closed",
    "unknown": "closed_with_unknowns",
    "not_assessable": "closed_with_unknowns",
    "open": "incomplete",
    "stale": "incomplete",
    "blocked_conflict": "incomplete",
    "deferred": "incomplete",
    "scheduled": "incomplete",
}


def discharged(snap):
    """`snap` with every scheduled question discharged."""
    return with_questions(
        snap,
        *(
            q.model_copy(update={"discharged_by": "act|S-1|x"})
            if q.status == "scheduled"
            else q
            for q in snap.questions
        ),
    )


def test_statuses_are_mutually_exclusive(ledger_snap):
    assert (
        run_status(ledger_snap(["answered", "not_applicable"]), held=False) == "closed"
    )
    assert (
        run_status(ledger_snap(["answered", "unknown"]), held=False)
        == "closed_with_unknowns"
    )
    assert run_status(ledger_snap(["answered", "deferred"]), held=False) == "incomplete"


def test_the_status_table_names_every_question_status():
    assert set(STATUS_TO_RUN) == set(ALL_STATUSES)


@pytest.mark.parametrize("status", ALL_STATUSES)
def test_each_question_status_gives_one_run_status(ledger_snap, status):
    assert run_status(ledger_snap([status]), held=False) == STATUS_TO_RUN[status]


@pytest.mark.parametrize(
    "statuses,expected",
    [
        ([], "closed"),
        (["answered", "not_applicable", "answered"], "closed"),
        (["unknown", "answered", "not_assessable"], "closed_with_unknowns"),
        (["unknown", "open"], "incomplete"),
        (["not_assessable", "stale"], "incomplete"),
        (["unknown", "blocked_conflict"], "incomplete"),
        (["unknown", "deferred"], "incomplete"),
        (["unknown", "scheduled"], "incomplete"),
        (["answered", "answered", "scheduled"], "incomplete"),
    ],
)
def test_incomplete_work_beats_unknowns_and_unknowns_beat_closed(
    ledger_snap, statuses, expected
):
    assert run_status(ledger_snap(statuses), held=False) == expected


def test_incomplete_statuses_are_the_four_that_need_work():
    assert INCOMPLETE_STATUSES == {"open", "stale", "blocked_conflict", "deferred"}


def test_discharged_scheduled_question_counts_as_done(ledger_snap):
    assert (
        run_status(discharged(ledger_snap(["answered", "scheduled"])), held=False)
        == "closed"
    )
    assert (
        run_status(discharged(ledger_snap(["unknown", "scheduled"])), held=False)
        == "closed_with_unknowns"
    )


def test_one_undischarged_scheduled_question_keeps_the_run_incomplete(ledger_snap):
    snap = ledger_snap(["scheduled", "scheduled"])
    one = question_changed(snap, key("act_1", "S-1"), discharged_by="act|S-1|x")
    assert run_status(one, held=False) == "incomplete"
    both = question_changed(one, key("act_2", "S-2"), discharged_by="act|S-2|x")
    assert run_status(both, held=False) == "closed"


@pytest.mark.parametrize("statuses", [[], ["answered"], ["unknown"]])
def test_budget_exhaustion_makes_the_run_incomplete(ledger_snap, statuses):
    snap = ledger_snap(statuses)
    assert run_status(snap, held=False) != "incomplete"
    assert run_status(
        snap.model_copy(update={"budget_exhausted": True}), held=False
    ) == ("incomplete")


def test_open_conflict_alone_makes_run_incomplete(ledger_snap, open_conflict):
    assert (
        run_status(with_added(ledger_snap(["answered"]), open_conflict), held=False)
        == "incomplete"
    )


def test_open_conflict_beats_unknowns(ledger_snap, open_conflict):
    snap = with_added(ledger_snap(["unknown"]), open_conflict)
    assert run_status(snap, held=False) == "incomplete"


def test_a_conflict_that_is_not_open_leaves_the_run_closed(ledger_snap, open_conflict):
    recorded = with_added(ledger_snap(["answered"]), open_conflict)
    assert run_status(recorded, held=False) == "incomplete"
    resolved = with_added(recorded, resolution(recorded, "keep", keep=["CL-1"]))
    assert not open_conflicts(resolved)
    assert run_status(resolved, held=False) == "closed"
    moved = open_conflict.model_copy(update={"claims": (("CL-1", 1), ("CL-2", 1))})
    historical = with_added(ledger_snap(["answered"]), moved)
    assert not open_conflicts(historical)
    assert run_status(historical, held=False) == "closed"


def test_undischarged_scheduled_is_incomplete_then_discharged(sched_snap):
    assert run_status(sched_snap, held=False) == "incomplete"
    done = discharge_scheduled(sched_snap, frozenset({"identify_loss_scenarios"}))
    assert run_status(done, held=False) == "closed"


def test_has_incomplete_work_and_has_unknowns_read_the_ledger(ledger_snap):
    assert has_incomplete_work(ledger_snap(["open"]), held=False)
    assert not has_incomplete_work(ledger_snap(["unknown", "answered"]), held=False)
    assert has_unknowns(ledger_snap(["answered", "not_assessable"]))
    assert not has_unknowns(ledger_snap(["answered", "deferred"]))


# A question that ended on invalid replies.

INVALID_REASONS = [
    ("identical_failure", True),
    ("invalid_after_corrections: the reply names no loss", True),
    ("invalid_after_corrections: ", True),
    ("invalid_after_corrections:", True),
    (None, False),
    ("", False),
    ("no basis", False),
    ("missing_context: spans (asked twice)", False),
    ("identical_failure2", False),
    ("identical_failure: x", False),
    ("identical_failure ", False),
    (" identical_failure", False),
    ("xidentical_failure", False),
    ("Identical_failure", False),
    ("invalid_after_corrections", False),
    ("invalid_after_corrections x", False),
    ("xinvalid_after_corrections: x", False),
    ("note: invalid_after_corrections: x", False),
    (" invalid_after_corrections: x", False),
    ("INVALID_AFTER_CORRECTIONS: x", False),
]


def with_reason(status, reason):
    held = question_row(key("act_1", "S-1"), QuestionDeps(), status=status)
    return held.model_copy(update={"reason": reason})


def test_the_reasons_are_the_ones_core_writes():
    assert IDENTICAL_FAILURE == "identical_failure"
    assert INVALID_AFTER_CORRECTIONS == "invalid_after_corrections"
    assert INVALID_REPLY_PREFIX == "invalid_after_corrections:"


@pytest.mark.parametrize(("reason", "ended"), INVALID_REASONS)
def test_an_unknown_ends_on_invalid_replies_only_for_the_two_reasons(reason, ended):
    assert ended_on_invalid_replies(with_reason("unknown", reason)) is ended


@pytest.mark.parametrize("status", [s for s in ALL_STATUSES if s != "unknown"])
@pytest.mark.parametrize(
    "reason", ["identical_failure", "invalid_after_corrections: x"]
)
def test_a_status_other_than_unknown_never_ends_on_invalid_replies(status, reason):
    assert not ended_on_invalid_replies(with_reason(status, reason))


@pytest.mark.parametrize(
    "statuses", [[], ["answered"], ["unknown"], ["not_assessable"]]
)
def test_a_held_question_makes_the_run_incomplete_over_every_other_status(
    ledger_snap, statuses
):
    snap = ledger_snap(statuses)
    assert has_incomplete_work(snap, held=True)
    assert run_status(snap, held=True) == "incomplete"


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([], "closed"),
        (["answered"], "closed"),
        (["unknown"], "closed_with_unknowns"),
        (["not_assessable"], "closed_with_unknowns"),
        (["answered", "open"], "incomplete"),
    ],
)
def test_without_a_held_question_the_status_is_the_one_the_ledger_gives(
    ledger_snap, statuses, expected
):
    snap = ledger_snap(statuses)
    assert run_status(snap, held=False) == expected
    assert has_incomplete_work(snap, held=False) is (expected == "incomplete")


def test_a_held_question_is_incomplete_work_without_a_budget_or_conflict(ledger_snap):
    snap = ledger_snap(["unknown"])
    assert not snap.budget_exhausted and not open_conflicts(snap)
    assert has_incomplete_work(snap, held=True)
    assert not has_incomplete_work(snap, held=False)


@pytest.mark.parametrize("build", BUILDERS)
def test_run_status_matches_the_published_bundles(build):
    bundle = build()
    assert run_status(bundle.snapshot, held=False) == bundle.run.status


@pytest.mark.parametrize(
    "status,expected",
    [
        ("deferred", "incomplete"),
        ("unknown", "closed_with_unknowns"),
        ("not_assessable", "closed_with_unknowns"),
        ("scheduled", "incomplete"),
        ("answered", "closed"),
    ],
)
def test_one_edited_question_moves_a_closed_run(status, expected):
    snap = empty_complete().snapshot
    assert run_status(snap, held=False) == "closed"
    first = snap.questions[0].model_copy(update={"status": status})
    edited = with_questions(snap, first, *snap.questions[1:])
    assert run_status(edited, held=False) == expected


def test_scheduled_with_no_destination_question_closes_when_its_step_is_done():
    snap = empty_complete().snapshot
    first = snap.questions[0].model_copy(
        update={"status": "scheduled", "scheduled_into": "explain_control_path"}
    )
    edited = with_questions(snap, first, *snap.questions[1:])
    assert run_status(edited, held=False) == "incomplete"
    done = discharge_scheduled(edited, frozenset({"explain_control_path"}))
    assert done.questions[0].discharged_by == NO_QUESTION
    assert run_status(done, held=False) == "closed"


# Staleness.

NAME = "X"
READS = {
    "records": QuestionDeps(records=((NAME, 3),)),
    "claim_pairs": QuestionDeps(claims=frozenset({NAME})),
    "collections": QuestionDeps(collections=((NAME, "digest"),)),
    "sources": QuestionDeps(sources=((NAME, "digest"),)),
    "spec_digests": QuestionDeps(spec_digest=NAME),
}


def reading_each(ledger_snap):
    """A snapshot with one answered question per kind of dependency in READS.

    Every dependency holds the same name, so a change that names it touches the
    one question that reads that kind and no other.
    """
    return with_questions(
        ledger_snap([]),
        *(
            question_row(key(f"reads_{field}", "S-1"), deps, subjects=("S-1",))
            for field, deps in READS.items()
        ),
    )


def statuses_by_action(snap):
    return {q.key.action: q.status for q in snap.questions}


def test_new_vulnerability_reopens_collection_dependents(answered_snap):
    snap = mark_stale(
        answered_snap, Change(collections=frozenset({"vulnerabilities_of:R-1"}))
    )
    assert status_of(snap, "judge_providing", "CA-1") == "stale"
    assert status_of(snap, "identify_stakeholders", "") == "answered"
    assert finding_status(snap, "uca.functional_conflict") == "stale"


@pytest.mark.parametrize("field", tuple(READS))
def test_each_change_field_touches_only_the_dependency_it_names(ledger_snap, field):
    snap = reading_each(ledger_snap)
    stale = mark_stale(snap, Change(**{field: frozenset({NAME})}))
    assert statuses_by_action(stale) == {
        f"reads_{other}": "stale" if other == field else "answered" for other in READS
    }


@pytest.mark.parametrize("field", tuple(READS))
def test_the_touched_helpers_read_each_change_field(field):
    change = Change(**{field: frozenset({NAME})})
    other = Change(**{field: frozenset({"Y"})})
    reading = question_row(key("ask", "S-1"), READS[field], subjects=())
    assert question_touched(reading, change)
    assert not question_touched(reading, other)
    assert not question_touched(reading, Change())
    found = finding_record("FND-1", "open", READS[field])
    assert finding_touched(found, change)
    assert not finding_touched(found, other)
    assert not finding_touched(found, Change())


def test_an_empty_change_touches_nothing(ledger_snap):
    snap = reading_each(ledger_snap)
    assert mark_stale(snap, Change()) == snap


@pytest.mark.parametrize(
    "change",
    [
        Change(records=frozenset({"3"})),
        Change(collections=frozenset({"digest"})),
        Change(sources=frozenset({"digest"})),
    ],
)
def test_a_change_never_matches_the_revision_or_digest_of_a_dependency(
    ledger_snap, change
):
    snap = reading_each(ledger_snap)
    assert mark_stale(snap, change) == snap


def test_a_dependency_is_touched_by_any_of_its_entries(ledger_snap):
    reads = QuestionDeps(
        records=(("A", 0), ("B", 1)),
        collections=(("c1", "d1"), ("c2", "d2")),
        sources=(("s1", "d1"), ("s2", "d2")),
        claims=frozenset({"A|x", "B|y"}),
    )
    snap = with_questions(ledger_snap([]), question_row(key("ask", "S-1"), reads))
    for change in (
        Change(records=frozenset({"B"})),
        Change(collections=frozenset({"c2"})),
        Change(sources=frozenset({"s2"})),
        Change(claim_pairs=frozenset({"B|y"})),
        Change(records=frozenset({"B", "Z"})),
    ):
        assert status_of(mark_stale(snap, change), "ask", "S-1") == "stale"


@pytest.mark.parametrize("status", ALL_STATUSES)
def test_only_terminal_questions_become_stale(ledger_snap, status):
    reads = READS["records"]
    snap = with_questions(
        ledger_snap([]), question_row(key("ask", "S-1"), reads, status=status)
    )
    changed = mark_stale(snap, Change(records=frozenset({NAME})))
    assert status_of(changed, "ask", "S-1") == (
        "stale" if status in TERMINAL else status
    )


def test_blocked_questions_stay_blocked_and_keep_their_conflicts(ledger_snap):
    blocked = question_row(
        key("ask", "S-1"), READS["records"], status="blocked_conflict"
    ).model_copy(update={"blocked_by": ("CCF-1",)})
    snap = with_questions(ledger_snap([]), blocked)
    changed = mark_stale(snap, Change(records=frozenset({NAME})))
    assert row_of(changed, "ask", "S-1") == blocked


def test_marking_stale_keeps_the_rest_of_the_question(ledger_snap):
    answered = question_row(
        key("ask", "S-1"), READS["records"], answer="ANS-1"
    ).model_copy(update={"attempts": 2, "reason": "because"})
    snap = with_questions(ledger_snap([]), answered)
    changed = row_of(mark_stale(snap, Change(records=frozenset({NAME}))), "ask", "S-1")
    assert changed == answered.model_copy(update={"status": "stale", "attempts": 0})


@pytest.mark.parametrize("attempts", [0, 1, 2, 3])
@pytest.mark.parametrize("status", TERMINAL)
def test_a_question_that_goes_stale_has_its_corrections_again(
    ledger_snap, status, attempts
):
    spent = question_row(
        key("ask", "S-1"), READS["records"], status=status, answer="ANS-1"
    ).model_copy(update={"attempts": attempts, "reason": "why", "correction": "fix"})
    snap = with_questions(ledger_snap([]), spent)
    changed = row_of(mark_stale(snap, Change(records=frozenset({NAME}))), "ask", "S-1")
    assert changed == spent.model_copy(update={"status": "stale", "attempts": 0})


def test_a_question_the_change_does_not_stale_keeps_its_attempts(ledger_snap):
    reading = question_row(key("ask", "S-1"), READS["records"])
    other = question_row(key("ask", "S-2"), READS["sources"], status="open")
    kept = tuple(q.model_copy(update={"attempts": 2}) for q in (reading, other))
    snap = with_questions(ledger_snap([]), *kept)
    changed = mark_stale(snap, Change(records=frozenset({NAME})))
    assert [(q.status, q.attempts) for q in changed.questions] == [
        ("stale", 0),
        ("open", 2),
    ]


@pytest.mark.parametrize("status", [s for s in ALL_STATUSES if s not in TERMINAL])
def test_a_question_without_an_outcome_keeps_its_attempts_when_touched(
    ledger_snap, status
):
    held = question_row(key("ask", "S-1"), READS["records"], status=status)
    spent = held.model_copy(update={"attempts": 2})
    changed = mark_stale(
        with_questions(ledger_snap([]), spent), Change(records=frozenset({NAME}))
    )
    assert row_of(changed, "ask", "S-1") == spent


def test_an_excluded_question_keeps_its_attempts(ledger_snap):
    spent = question_row(key("ask", "S-1"), READS["records"]).model_copy(
        update={"attempts": 2}
    )
    changed = mark_stale(
        with_questions(ledger_snap([]), spent),
        Change(records=frozenset({NAME})),
        exclude=frozenset({spent.key}),
    )
    assert row_of(changed, "ask", "S-1") == spent


@pytest.mark.parametrize("attempts", [0, 1, 2, 3])
def test_a_stale_question_stays_as_it_is(attempts):
    held = question_row(key("ask", "S-1"), READS["records"], status="stale")
    held = held.model_copy(update={"attempts": attempts, "correction": "fix"})
    assert staled(held) is held


@pytest.mark.parametrize("status", [s for s in ALL_STATUSES if s != "stale"])
def test_staled_resets_the_attempts_of_a_question_in_any_other_status(status):
    held = question_row(key("ask", "S-1"), READS["records"], status=status)
    held = held.model_copy(update={"attempts": 2, "reason": "why", "answer": "ANS-1"})
    assert staled(held) == held.model_copy(update={"status": "stale", "attempts": 0})


def test_marking_stale_twice_changes_nothing_the_second_time(ledger_snap):
    spent = question_row(key("ask", "S-1"), READS["records"]).model_copy(
        update={"attempts": 2}
    )
    change = Change(records=frozenset({NAME}))
    once = mark_stale(with_questions(ledger_snap([]), spent), change)
    assert mark_stale(once, change) == once


def test_excluded_keys_stay_as_they_are(ledger_snap):
    snap = with_questions(
        ledger_snap([]),
        question_row(key("ask", "S-1", "x"), READS["records"]),
        question_row(key("ask", "S-2", "x"), READS["records"]),
    )
    changed = mark_stale(
        snap,
        Change(records=frozenset({NAME})),
        exclude=frozenset({key("ask", "S-1", "x")}),
    )
    assert status_of(changed, "ask", "S-1") == "answered"
    assert status_of(changed, "ask", "S-2") == "stale"


def test_a_key_is_excluded_only_when_every_part_of_it_matches(ledger_snap):
    keys = {
        "same": key("ask", "S-1", "x"),
        "action": key("other", "S-1", "x"),
        "subject": key("ask", "S-2", "x"),
        "scope": key("ask", "S-1", "y"),
    }
    snap = with_questions(
        ledger_snap([]),
        *(question_row(k, READS["records"]) for k in keys.values()),
    )
    changed = mark_stale(
        snap, Change(records=frozenset({NAME})), exclude=frozenset({keys["same"]})
    )
    by_key = {q.key: q.status for q in changed.questions}
    assert by_key == {
        keys["same"]: "answered",
        keys["action"]: "stale",
        keys["subject"]: "stale",
        keys["scope"]: "stale",
    }


@pytest.mark.parametrize(
    "status,expected",
    [
        ("open", "stale"),
        ("stale", "stale"),
        ("resolved", "resolved"),
        ("accepted", "accepted"),
    ],
)
def test_only_open_findings_become_stale(ledger_snap, status, expected):
    snap = with_added(
        ledger_snap([]), finding_record("FND-1", status, READS["records"])
    )
    changed = mark_stale(snap, Change(records=frozenset({NAME})))
    assert finding_status(changed, "uca.functional_conflict") == expected


def test_a_finding_that_reads_nothing_changed_stays_open(ledger_snap):
    snap = with_added(
        ledger_snap([]),
        finding_record("FND-1", "open", READS["records"]),
        finding_record("FND-2", "open", READS["sources"], "uca.control_conflict"),
    )
    changed = mark_stale(snap, Change(records=frozenset({NAME})))
    assert finding_status(changed, "uca.functional_conflict") == "stale"
    assert finding_status(changed, "uca.control_conflict") == "open"


def test_a_retired_record_stales_the_findings_that_read_it_and_no_question(
    ledger_snap,
):
    snap = with_added(
        with_questions(
            ledger_snap([]), question_row(key("ask", "S-1"), READS["records"])
        ),
        finding_record("FND-1", "open", READS["records"]),
    )
    changed = mark_stale(snap, Change(retired=frozenset({NAME})))
    assert finding_status(changed, "uca.functional_conflict") == "stale"
    assert status_of(changed, "ask", "S-1") == "answered"


def test_the_touched_helpers_read_a_retired_record_in_the_findings_alone():
    reading = READS["records"]
    change = Change(retired=frozenset({NAME}))
    assert finding_touched(finding_record("FND-1", "open", reading), change)
    assert not finding_touched(
        finding_record("FND-1", "open", reading), Change(retired=frozenset({"Y"}))
    )
    assert not finding_touched(finding_record("FND-1", "open", reading), Change())
    assert not question_touched(question_row(key("ask", "S-1"), reading), change)


@pytest.mark.parametrize(
    "field", ("claim_pairs", "collections", "sources", "spec_digests")
)
def test_a_retired_record_touches_no_dependency_but_a_record(field):
    change = Change(retired=frozenset({NAME}))
    found = finding_record("FND-1", "open", READS[field])
    assert not finding_touched(found, change)


def test_a_stale_finding_keeps_its_revision_and_text(ledger_snap):
    found = finding_record("FND-1", "open", READS["records"])
    snap = with_added(ledger_snap([]), found)
    changed = get(mark_stale(snap, Change(records=frozenset({NAME}))), "FND-1")
    assert changed == found.model_copy(update={"status": "stale"})


def test_mark_stale_is_selective_and_idempotent_on_a_published_snapshot():
    snap = payments_complete().snapshot
    reads = QuestionDeps(records=(("L-1", 0),))
    elsewhere = QuestionDeps(records=(("V-1", 0),))
    rows = (
        question_row(key("qa", "S-1"), reads),
        question_row(key("qb", "S-2"), reads, status="blocked_conflict"),
        question_row(key("qc", "S-3"), reads, status="unknown"),
        question_row(key("qd", "S-4"), elsewhere),
    )
    start = with_added(
        with_questions(snap, *rows), finding_record("FND-90", "open", reads)
    )
    change = Change(records=frozenset({"L-1"}))
    once = mark_stale(start, change)
    assert statuses_by_action(once) == {
        "qa": "stale",
        "qb": "blocked_conflict",
        "qc": "stale",
        "qd": "answered",
    }
    assert finding_status(once, "uca.functional_conflict") == "stale"
    assert len(once.questions) == len(start.questions)
    assert mark_stale(once, change).model_dump_json() == once.model_dump_json()
    kept = mark_stale(start, change, exclude=frozenset({rows[0].key}))
    assert statuses_by_action(kept)["qa"] == "answered"


def test_mark_stale_leaves_its_input_and_the_revision_alone(ledger_snap):
    snap = reading_each(ledger_snap)
    before = snap.model_dump_json()
    changed = mark_stale(snap, Change(records=frozenset({NAME})))
    assert snap.model_dump_json() == before
    assert changed.rev == snap.rev


# Staleness by the digest of a collection.

VIEW = "view"
SEEN = QuestionDeps(collections=((VIEW, "digest-1"),))
VIEW_NAMED = Change(collections=frozenset({VIEW}))
ASKED = key("ask", "S-1")


def now_reading(digest, name=VIEW):
    """What the question reads after the change, as `mark_stale` is given it."""
    return {ASKED: QuestionDeps(collections=((name, digest),))}


def reading_view(ledger_snap, deps=SEEN, **fields):
    return with_questions(ledger_snap([]), question_row(ASKED, deps, **fields))


def test_a_collection_with_the_same_digest_leaves_the_question_answered(ledger_snap):
    snap = reading_view(ledger_snap)
    changed = mark_stale(snap, VIEW_NAMED, current_deps=now_reading("digest-1"))
    assert changed == snap


def test_a_collection_with_another_digest_stales_the_question(ledger_snap):
    snap = reading_view(ledger_snap)
    changed = mark_stale(snap, VIEW_NAMED, current_deps=now_reading("digest-2"))
    assert status_of(changed, "ask", "S-1") == "stale"


def test_another_collection_name_leaves_the_question_answered_whatever_the_digest(
    ledger_snap,
):
    snap = reading_view(ledger_snap)
    other = Change(collections=frozenset({"other"}))
    changed = mark_stale(snap, other, current_deps=now_reading("digest-2"))
    assert changed == snap


@pytest.mark.parametrize(
    "current",
    [None, {}, {key("ask", "S-2"): SEEN}],
    ids=["omitted", "empty", "another-question"],
)
def test_a_question_with_no_current_dependencies_goes_stale_on_the_name(
    ledger_snap, current
):
    snap = reading_view(ledger_snap)
    changed = mark_stale(snap, VIEW_NAMED, current_deps=current)
    assert status_of(changed, "ask", "S-1") == "stale"


def test_the_lookup_matches_the_whole_key_of_the_question(ledger_snap):
    snap = reading_view(ledger_snap)
    keys = (key("other", "S-1"), key("ask", "S-2"), key("ask", "S-1", "other"))
    current = {k: SEEN for k in keys}
    changed = mark_stale(snap, VIEW_NAMED, current_deps=current)
    assert status_of(changed, "ask", "S-1") == "stale"


@pytest.mark.parametrize("field", ["records", "claim_pairs", "sources", "spec_digests"])
def test_any_other_kind_of_read_stales_the_question_whatever_the_digest(
    ledger_snap, field
):
    reads = READS[field].model_copy(update={"collections": SEEN.collections})
    snap = with_questions(ledger_snap([]), question_row(ASKED, reads))
    change = Change(**{field: frozenset({NAME})})
    changed = mark_stale(snap, change, current_deps={ASKED: reads})
    assert status_of(changed, "ask", "S-1") == "stale"


def test_a_digest_that_differs_in_what_the_change_does_not_name_still_stales(
    ledger_snap,
):
    reads = QuestionDeps(collections=((VIEW, "digest-1"), ("other", "digest-1")))
    now = QuestionDeps(collections=((VIEW, "digest-1"), ("other", "digest-2")))
    snap = reading_view(ledger_snap, reads)
    changed = mark_stale(snap, VIEW_NAMED, current_deps={ASKED: now})
    assert status_of(changed, "ask", "S-1") == "stale"


def test_a_question_whose_dependencies_are_equal_after_a_change_keeps_its_attempts(
    ledger_snap,
):
    snap = reading_view(ledger_snap)
    spent = snap.questions[0].model_copy(update={"attempts": 2})
    changed = mark_stale(
        with_questions(snap, spent), VIEW_NAMED, current_deps=now_reading("digest-1")
    )
    assert row_of(changed, "ask", "S-1") == spent


def test_a_changed_digest_stales_the_question_with_its_corrections_again(ledger_snap):
    snap = reading_view(ledger_snap)
    spent = snap.questions[0].model_copy(update={"attempts": 2})
    changed = mark_stale(
        with_questions(snap, spent), VIEW_NAMED, current_deps=now_reading("digest-2")
    )
    assert row_of(changed, "ask", "S-1") == spent.model_copy(
        update={"status": "stale", "attempts": 0}
    )


def test_an_excluded_question_stays_answered_though_its_digest_changed(ledger_snap):
    snap = reading_view(ledger_snap)
    changed = mark_stale(
        snap,
        VIEW_NAMED,
        exclude=frozenset({ASKED}),
        current_deps=now_reading("digest-2"),
    )
    assert changed == snap


@pytest.mark.parametrize("status", [s for s in ALL_STATUSES if s not in TERMINAL])
def test_a_question_without_an_outcome_is_not_staled_by_a_changed_digest(
    ledger_snap, status
):
    snap = reading_view(ledger_snap, status=status)
    changed = mark_stale(snap, VIEW_NAMED, current_deps=now_reading("digest-2"))
    assert changed == snap


def test_a_finding_goes_stale_on_the_collection_name_whatever_the_lookup(ledger_snap):
    snap = with_added(ledger_snap([]), finding_record("FND-1", "open", SEEN))
    changed = mark_stale(snap, VIEW_NAMED, current_deps=now_reading("digest-1"))
    assert finding_status(changed, "uca.functional_conflict") == "stale"


def test_the_touched_helpers_read_the_digest_of_a_collection():
    reading = question_row(ASKED, SEEN)
    assert question_touched(reading, VIEW_NAMED)
    assert question_touched(reading, VIEW_NAMED, now_reading("digest-2"))
    assert not question_touched(reading, VIEW_NAMED, now_reading("digest-1"))
    assert not question_touched(reading, Change(), now_reading("digest-2"))
    other = Change(collections=frozenset({"other"}))
    assert not question_touched(reading, other, now_reading("digest-2"))
    assert deps_touched(SEEN, VIEW_NAMED)
    assert not deps_touched(SEEN, other)


@given(st.text(max_size=4), st.text(max_size=4))
def test_a_named_collection_stales_a_question_exactly_when_its_digest_moved(
    held, current
):
    reading = question_row(ASKED, QuestionDeps(collections=((VIEW, held),)))
    assert question_touched(reading, VIEW_NAMED, now_reading(current)) == (
        held != current
    )


def test_collection_readers_are_the_unexcluded_outcomes_a_name_alone_touches():
    both = QuestionDeps(records=((NAME, 3),), collections=SEEN.collections)
    rows = {
        "alone": question_row(key("a", "S-1"), SEEN),
        "unknown": question_row(key("b", "S-1"), SEEN, status="unknown"),
        "excluded": question_row(key("c", "S-1"), SEEN),
        "open": question_row(key("d", "S-1"), SEEN, status="open"),
        "also_record": question_row(key("e", "S-1"), both),
        "other_name": question_row(
            key("f", "S-1"), QuestionDeps(collections=(("other", "d"),))
        ),
        "nothing": question_row(key("g", "S-1"), QuestionDeps()),
    }
    snap = with_questions(payments_complete().snapshot, *rows.values())
    change = Change(collections=frozenset({VIEW}), records=frozenset({NAME}))
    found = collection_readers(snap, change, frozenset({rows["excluded"].key}))
    assert found == (rows["alone"].key, rows["unknown"].key)
    assert collection_readers(snap, Change()) == ()


# Blocking.

READS_FRESHNESS = QuestionDeps(claims=frozenset({"BU-1|freshness"}))
READS_NOTHING_CONFLICTED = QuestionDeps(claims=frozenset({"IF-1|freshness"}))


def asked(action, subject, status="answered", deps=READS_FRESHNESS):
    return question_row(
        key(action, subject, "context"), deps, status=status, subjects=(subject,)
    )


def test_resolved_block_becomes_stale(blocked_then_resolved):
    assert not open_conflicts(blocked_then_resolved)
    assert (
        status_of(
            refresh_blocks(blocked_then_resolved),
            "assess_context_knowledge",
            "UCA-1|X-1",
        )
        == "stale"
    )


def test_an_unblocked_question_loses_its_blocked_by_and_keeps_the_rest(
    blocked_then_resolved,
):
    before = row_of(blocked_then_resolved, "assess_context_knowledge", "UCA-1|X-1")
    after = row_of(
        refresh_blocks(blocked_then_resolved), "assess_context_knowledge", "UCA-1|X-1"
    )
    assert before.blocked_by == ("CCF-1",)
    assert after == before.model_copy(update={"status": "stale", "blocked_by": ()})


@pytest.mark.parametrize("attempts", [0, 1, 2, 3])
def test_an_unblocked_question_has_its_corrections_again(
    blocked_then_resolved, attempts
):
    name = ("assess_context_knowledge", "UCA-1|X-1")
    spent = row_of(blocked_then_resolved, *name).model_copy(
        update={"attempts": attempts}
    )
    snap = with_questions(
        blocked_then_resolved,
        *(spent if q.key == spent.key else q for q in blocked_then_resolved.questions),
    )
    after = row_of(refresh_blocks(snap), *name)
    assert (after.status, after.attempts) == ("stale", 0)
    assert after == spent.model_copy(
        update={"status": "stale", "blocked_by": (), "attempts": 0}
    )


@pytest.mark.parametrize("status", ["answered", "open", "stale", "unknown"])
def test_a_question_that_is_not_unblocked_keeps_its_attempts(conflicted, status):
    reading = asked("ask", "S-1", status).model_copy(update={"attempts": 2})
    other = asked("ask", "S-2", status, READS_NOTHING_CONFLICTED).model_copy(
        update={"attempts": 2}
    )
    after = refresh_blocks(with_questions(conflicted, reading, other))
    assert row_of(after, "ask", "S-1").attempts == 2
    assert row_of(after, "ask", "S-2").attempts == 2


@pytest.mark.parametrize(
    "status", [s for s in ALL_STATUSES if s not in ("scheduled", "deferred")]
)
def test_an_open_conflict_blocks_every_question_that_reads_it(conflicted, status):
    reading = asked("ask", "S-1", status).model_copy(
        update={"answer": "ANS-1", "attempts": 2}
    )
    snap = with_questions(conflicted, reading)
    refreshed = row_of(refresh_blocks(snap), "ask", "S-1")
    assert refreshed == reading.model_copy(
        update={"status": "blocked_conflict", "blocked_by": ("CCF-1",)}
    )
    assert "CCF-1" in blocking_conflicts(snap, refreshed.key)


@pytest.mark.parametrize("status", ["scheduled", "deferred"])
def test_a_scheduled_or_deferred_question_is_never_blocked(conflicted, status):
    reading = asked("ask", "S-1", status)
    snap = with_questions(conflicted, reading)
    assert row_of(refresh_blocks(snap), "ask", "S-1") == reading


@pytest.mark.parametrize("status", ["answered", "open", "stale", "unknown"])
@pytest.mark.parametrize("deps", [QuestionDeps(), READS_NOTHING_CONFLICTED])
def test_a_question_that_reads_no_open_conflict_is_left_alone(conflicted, status, deps):
    reading = asked("ask", "S-1", status, deps)
    snap = with_questions(conflicted, reading)
    assert row_of(refresh_blocks(snap), "ask", "S-1") == reading


def test_blocked_by_lists_every_conflict_the_question_reaches(
    snap_two_attributes_conflicted,
):
    both = QuestionDeps(claims=frozenset({"BU-1|freshness", "CF-1|effect"}))
    only_effect = QuestionDeps(claims=frozenset({"CF-1|effect"}))
    snap = with_questions(
        snap_two_attributes_conflicted,
        asked("both", "S-1", deps=both),
        asked("effect", "S-2", deps=only_effect),
    )
    refreshed = refresh_blocks(snap)
    assert row_of(refreshed, "both", "S-1").blocked_by == ("CCF-1", "CCF-2")
    assert row_of(refreshed, "effect", "S-2").blocked_by == ("CCF-2",)


def test_a_partly_resolved_block_stays_blocked_by_the_rest(
    snap_two_attributes_conflicted,
):
    both = QuestionDeps(claims=frozenset({"BU-1|freshness", "CF-1|effect"}))
    blocked = asked("both", "S-1", "blocked_conflict", both).model_copy(
        update={"blocked_by": ("CCF-1", "CCF-2")}
    )
    snap = with_questions(snap_two_attributes_conflicted, blocked)
    snap = with_added(snap, resolution(snap, "keep", keep=["CL-3"], conflict="CCF-2"))
    refreshed = row_of(refresh_blocks(snap), "both", "S-1")
    assert (refreshed.status, refreshed.blocked_by) == ("blocked_conflict", ("CCF-1",))


def test_refresh_blocks_keeps_every_question(conflicted):
    rows = tuple(asked(f"ask_{s}", "S-1", s) for s in ALL_STATUSES)
    snap = with_questions(conflicted, *rows)
    refreshed = refresh_blocks(snap)
    assert [q.key for q in refreshed.questions] == [q.key for q in snap.questions]


def test_refresh_blocks_is_idempotent(conflicted, blocked_then_resolved):
    snap = with_questions(conflicted, asked("ask", "S-1"), asked("hold", "S-2"))
    for start in (snap, blocked_then_resolved):
        once = refresh_blocks(start)
        assert refresh_blocks(once).model_dump_json() == once.model_dump_json()


def test_refresh_blocks_leaves_its_input_alone(conflicted):
    snap = with_questions(conflicted, asked("ask", "S-1"))
    before = snap.model_dump_json()
    refresh_blocks(snap)
    assert snap.model_dump_json() == before


def test_conflict_blocks_and_resolution_unblocks_on_the_partial_run():
    partial = payments_partial().snapshot
    added = question_row(
        QuestionKey(action="assess_context_knowledge", subject="UCA-1|X-1"),
        QuestionDeps(claims=frozenset({"IF-1|freshness"})),
        subjects=("UCA-1",),
    )
    start = with_questions(partial, *partial.questions, added)
    blocked = refresh_blocks(start)
    assert row_of(blocked, "assess_context_knowledge", "UCA-1|X-1").blocked_by == (
        "CCF-1",
    )
    stuck = [q for q in blocked.questions if q.status == "blocked_conflict"]
    assert [q.key for q in stuck] == [added.key]
    assert all("CCF-1" in blocking_conflicts(start, q.key) for q in stuck)
    assert run_status(blocked, held=False) == "incomplete"

    resolved = apply_resolution(blocked, resolution(blocked, "keep", keep=["CL-1"]))
    after = refresh_blocks(resolved)
    assert not open_conflicts(after)
    freed = row_of(after, "assess_context_knowledge", "UCA-1|X-1")
    assert (freed.status, freed.blocked_by) == ("stale", ())
    assert [q.key for q in after.questions] == [q.key for q in start.questions]
    others = [q for q in after.questions if q.key != added.key]
    assert others == [q for q in start.questions if q.key != added.key]
    assert refresh_blocks(after).model_dump_json() == after.model_dump_json()


# One dependency graph for every question.


@pytest.fixture
def domain_conflicted(snap_domain_exhaustive_vs_inclusive):
    """The exhaustive and the inclusive domain of `X-1`, with the conflict they
    form recorded."""
    snap = snap_domain_exhaustive_vs_inclusive
    return with_added(snap, *find_conflicts(snap))


@pytest.fixture
def blocked_by_two(blocked_snap):
    """`blocked_snap` with a second open conflict on `CF-1`."""
    return with_effect_conflict(blocked_snap)


def reading_rows(pairs, record):
    """One ledger entry for each way to read `pairs` and `record`, in each status.

    The ways are: nothing, each pair alone, every pair together, and the record
    at revision 0.
    """
    reads = (
        QuestionDeps(),
        *(QuestionDeps(claims=frozenset({pair})) for pair in pairs),
        QuestionDeps(claims=frozenset(pairs)),
        QuestionDeps(records=((record, 0),)),
    )
    return tuple(
        question_row(
            key(f"read_{status}", f"S-{number}", "claims"),
            deps,
            status=status,
            subjects=(f"S-{number}",),
        )
        for status in ALL_STATUSES
        for number, deps in enumerate(reads)
    )


def reblocked_per_question(snap):
    """`snap` as `refresh_blocks` made it while each question built the
    dependency graph again."""
    return snap.model_copy(
        update={"questions": tuple(reblocked(snap, q) for q in snap.questions)}
    )


SHARED_GRAPH_CASES = (
    ("conflicted", ("BU-1|freshness",), "CL-1"),
    ("blocked_then_resolved", ("BU-1|freshness",), "CL-1"),
    ("snap_three_conflicted", ("BU-1|freshness",), "CL-3"),
    ("snap_two_attributes_conflicted", ("BU-1|freshness", "CF-1|effect"), "CL-3"),
    ("snap_factor_in_conflict_without_provenance", ("IF-1|freshness",), "FAC-4"),
    ("domain_conflicted", ("X-1|domain",), "CL-2"),
    ("blocked_snap", ("IF-1|freshness",), "CL-1"),
    ("blocked_by_two", ("IF-1|freshness", "CF-1|effect"), "CL-4"),
)


@pytest.mark.parametrize(("fixture", "pairs", "record"), SHARED_GRAPH_CASES)
def test_refresh_blocks_matches_the_per_question_graph(request, fixture, pairs, record):
    base = request.getfixturevalue(fixture)
    snap = with_questions(base, *base.questions, *reading_rows(pairs, record))
    refreshed = refresh_blocks(snap)
    assert refreshed == reblocked_per_question(snap)
    assert refreshed.model_dump_json() == reblocked_per_question(snap).model_dump_json()
    blocked = [q for q in refreshed.questions if q.status == "blocked_conflict"]
    assert bool(blocked) == bool(open_conflicts(snap))
    assert all(q.blocked_by == blocking_conflicts(snap, q.key) for q in blocked)
    assert any(q.status == "stale" for q in refreshed.questions)


def test_refresh_blocks_builds_the_dependency_graph_once(blocked_snap, monkeypatch):
    rows = reading_rows(("IF-1|freshness",), "CL-1")
    snap = with_questions(blocked_snap, *blocked_snap.questions, *rows)
    assert (
        len([q for q in snap.questions if q.status not in ("scheduled", "deferred")])
        > 10
    )
    built = []

    def counting(held):
        built.append(held.rev)
        return reference_edges(held)

    monkeypatch.setattr(availability, "reference_edges", counting)
    refresh_blocks(snap)
    assert built == [snap.rev]


# Scheduled discharge.

INTO = "explain_control_path"


def scheduled_row(subject="EL-1", subjects=("EL-1",), into=INTO):
    return question_row(
        key("identify_beliefs", subject, "actuators"),
        QuestionDeps(),
        status="scheduled",
        subjects=subjects,
    ).model_copy(update={"scheduled_into": into})


def destination_row(status, subject="EL-1", action=INTO, scope="path", subjects=None):
    return question_row(
        key(action, subject, scope),
        QuestionDeps(),
        status=status,
        subjects=(subject,) if subjects is None else subjects,
    )


def discharge_of(snap, steps=frozenset(), subject="EL-1"):
    return row_of(
        discharge_scheduled(snap, steps), "identify_beliefs", subject
    ).discharged_by


def holding(ledger_snap, *rows):
    return with_questions(ledger_snap([]), *rows)


def test_an_answered_destination_question_discharges_the_scheduled_one(ledger_snap):
    snap = holding(ledger_snap, scheduled_row(), destination_row("answered"))
    out = discharge_scheduled(snap, frozenset())
    assert row_of(out, "identify_beliefs", "EL-1").discharged_by == (
        "explain_control_path|EL-1|path"
    )
    assert row_of(out, INTO, "EL-1") == destination_row("answered")
    assert run_status(out, held=False) == "closed"


@pytest.mark.parametrize("status", TERMINAL)
def test_a_destination_that_has_an_answer_of_any_terminal_kind_discharges(
    ledger_snap, status
):
    snap = holding(ledger_snap, scheduled_row(), destination_row(status))
    assert discharge_of(snap) == "explain_control_path|EL-1|path"


@pytest.mark.parametrize("status", [s for s in ALL_STATUSES if s not in TERMINAL])
def test_a_destination_still_at_work_does_not_discharge(ledger_snap, status):
    snap = holding(ledger_snap, scheduled_row(), destination_row(status))
    assert discharge_of(snap) is None
    assert discharge_of(snap, frozenset({INTO})) is None


def test_the_destination_must_be_the_scheduled_into_action(ledger_snap):
    snap = holding(
        ledger_snap, scheduled_row(), destination_row("answered", action="other")
    )
    assert discharge_of(snap) is None


def test_the_destination_must_share_an_element_with_the_scheduled_question(
    ledger_snap,
):
    snap = holding(
        ledger_snap,
        scheduled_row(),
        destination_row("answered", subject="EL-2"),
    )
    assert discharge_of(snap) is None


def test_one_shared_element_among_several_is_enough(ledger_snap):
    snap = holding(
        ledger_snap,
        scheduled_row(subjects=("EL-1", "EL-3")),
        destination_row("answered", subject="EL-9", subjects=("EL-2", "EL-3")),
    )
    assert discharge_of(snap) == "explain_control_path|EL-9|path"


def test_a_completed_step_discharges_when_the_destination_made_no_question(
    sched_snap,
):
    assert discharge_of(sched_snap, frozenset({INTO}), "R-2") == NO_QUESTION
    assert discharge_of(sched_snap, frozenset({"other"}), "R-2") is None
    assert discharge_of(sched_snap, frozenset(), "R-2") is None


@pytest.mark.parametrize("destination", ("check_information_causes", INTO))
def test_the_step_of_each_destination_discharges_it(ledger_snap, destination):
    snap = holding(ledger_snap, scheduled_row(into=destination))
    assert discharge_of(snap, frozenset({"identify_loss_scenarios"})) == NO_QUESTION


def test_destination_steps_names_each_destination_and_its_step():
    assert DESTINATION_STEPS == (
        ("check_information_causes", "identify_loss_scenarios"),
        ("explain_control_path", "identify_loss_scenarios"),
    )


@pytest.mark.parametrize(
    "into,steps,expected",
    [
        ("explain_control_path", frozenset({"identify_loss_scenarios"}), True),
        ("check_information_causes", frozenset({"identify_loss_scenarios"}), True),
        ("explain_control_path", frozenset({"explain_control_path"}), True),
        ("check_information_causes", frozenset({"check_information_causes"}), True),
        ("explain_control_path", frozenset({"identify_ucas"}), False),
        ("explain_control_path", frozenset(), False),
        ("other_action", frozenset({"identify_loss_scenarios"}), False),
        ("other_action", frozenset({"other_action"}), True),
    ],
)
def test_destination_done_matches_the_step_or_the_action(into, steps, expected):
    assert destination_done(scheduled_row(into=into), steps) is expected


@pytest.mark.parametrize("destination", ("check_information_causes", INTO))
def test_each_destination_discharges_by_its_own_action_name(ledger_snap, destination):
    snap = holding(ledger_snap, scheduled_row(into=destination))
    assert discharge_of(snap, frozenset({destination})) == NO_QUESTION


def test_a_completed_step_no_destination_belongs_to_does_not_discharge(ledger_snap):
    snap = holding(ledger_snap, scheduled_row())
    assert discharge_of(snap, frozenset({"identify_ucas"})) is None


def test_an_action_the_table_does_not_name_matches_only_by_its_own_name(ledger_snap):
    snap = holding(ledger_snap, scheduled_row(into="other_action"))
    assert discharge_of(snap, frozenset({"identify_loss_scenarios"})) is None
    assert discharge_of(snap, frozenset({"other_action"})) == NO_QUESTION


def test_a_question_for_another_element_is_not_a_question_for_this_one(ledger_snap):
    snap = holding(
        ledger_snap,
        scheduled_row(),
        destination_row("answered", subject="EL-2"),
    )
    assert discharge_of(snap, frozenset({INTO})) == NO_QUESTION


def test_an_answered_destination_wins_over_a_completed_step(ledger_snap):
    snap = holding(ledger_snap, scheduled_row(), destination_row("answered"))
    assert discharge_of(snap, frozenset({INTO})) == "explain_control_path|EL-1|path"


def test_the_first_answered_destination_in_ledger_order_discharges(ledger_snap):
    first = destination_row("open", scope="a")
    second = destination_row("answered", scope="b")
    third = destination_row("answered", scope="c")
    snap = holding(ledger_snap, scheduled_row(), first, second, third)
    assert discharge_of(snap) == "explain_control_path|EL-1|b"


def test_each_scheduled_question_is_discharged_on_its_own(ledger_snap):
    snap = holding(
        ledger_snap,
        scheduled_row("EL-1", ("EL-1",)),
        scheduled_row("EL-2", ("EL-2",)),
        scheduled_row("EL-3", ("EL-3",)),
        destination_row("answered", subject="EL-2"),
    )
    steps = frozenset({INTO})
    assert discharge_of(snap, subject="EL-1") is None
    assert discharge_of(snap, subject="EL-2") == "explain_control_path|EL-2|path"
    assert discharge_of(snap, subject="EL-3") is None
    assert discharge_of(snap, steps, "EL-1") == NO_QUESTION
    assert discharge_of(snap, steps, "EL-2") == "explain_control_path|EL-2|path"
    assert discharge_of(snap, steps, "EL-3") == NO_QUESTION


def test_a_discharge_once_made_is_kept(ledger_snap):
    earlier = scheduled_row().model_copy(update={"discharged_by": "earlier"})
    snap = holding(ledger_snap, earlier, destination_row("answered"))
    assert discharge_of(snap, frozenset({INTO})) == "earlier"


@pytest.mark.parametrize("status", [s for s in ALL_STATUSES if s != "scheduled"])
def test_only_scheduled_questions_are_discharged(ledger_snap, status):
    other = scheduled_row().model_copy(update={"status": status})
    snap = holding(ledger_snap, other, destination_row("answered"))
    assert discharge_of(snap, frozenset({INTO})) is None


def test_a_scheduled_question_with_no_destination_is_never_discharged(ledger_snap):
    snap = holding(ledger_snap, scheduled_row(into=None), destination_row("answered"))
    assert discharge_of(snap, frozenset({INTO, "x"})) is None


def test_discharge_scheduled_is_idempotent_and_leaves_its_input_alone(ledger_snap):
    snap = holding(ledger_snap, scheduled_row(), destination_row("answered"))
    before = snap.model_dump_json()
    once = discharge_scheduled(snap, frozenset({INTO}))
    assert snap.model_dump_json() == before
    assert discharge_scheduled(once, frozenset({INTO})) == once


def test_discharge_scheduled_changes_only_discharged_by(ledger_snap):
    rows = (
        scheduled_row(),
        destination_row("answered"),
        destination_row("open", "EL-4"),
    )
    snap = holding(ledger_snap, *rows)
    out = discharge_scheduled(snap, frozenset())
    assert out.questions[1:] == rows[1:]
    assert out.questions[0] == rows[0].model_copy(
        update={"discharged_by": "explain_control_path|EL-1|path"}
    )
    assert out.model_copy(update={"questions": snap.questions}) == snap


def test_discharger_names_the_answer_or_the_reason_or_nothing(ledger_snap):
    snap = holding(ledger_snap, scheduled_row(), destination_row("answered"))
    assert discharger(snap, scheduled_row(), frozenset()) == (
        "explain_control_path|EL-1|path"
    )
    bare = holding(ledger_snap, scheduled_row())
    assert discharger(bare, scheduled_row(), frozenset({INTO})) == NO_QUESTION
    assert discharger(bare, scheduled_row(), frozenset()) is None
