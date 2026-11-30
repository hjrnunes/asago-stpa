"""The order in which the cap on new subjects per pass admits questions: the
questions of one group, the unit that one request can share, open in the same
pass whenever the cap allows."""

import pytest
from ledger import ledger_helpers as h

from asago_stpa.ledger.generate import (
    BUDGET_REASON,
    admit,
    reopen_deferred,
    sync_ledger,
)
from asago_stpa.model.ledger import Budgets, Question
from asago_stpa.model.snapshot import Snapshot

ACTION = "classify_source_spans"


def group_of(question: Question) -> str:
    """The group of a subject named `g<group>-<n>`."""
    return question.key.subject.split("-")[0]


def deferred(subject: str) -> Question:
    return h.with_status(h.question(ACTION, subject), "deferred", reason=BUDGET_REASON)


def held(subjects: list[str]) -> Snapshot:
    return h.with_rows(h.start(), *(deferred(s) for s in subjects))


def opened(snap: Snapshot) -> list[str]:
    """The subjects that are open, in ledger order."""
    return [q.key.subject for q in snap.questions if q.status == "open"]


# Interleaved in the ledger: g1 comes first, then g2 and g3.
INTERLEAVED = ["g1-1", "g2-1", "g1-2", "g3-1", "g2-2", "g1-3", "g3-2", "g2-3"]


def test_the_siblings_of_a_group_open_together_even_when_the_ledger_splits_them():
    after = reopen_deferred(held(INTERLEAVED), 6, group_of)
    assert opened(after) == ["g1-1", "g2-1", "g1-2", "g2-2", "g1-3", "g2-3"]


def test_without_a_group_the_first_questions_open_as_before():
    after = reopen_deferred(held(INTERLEAVED), 3)
    assert opened(after) == ["g1-1", "g2-1", "g1-2"]


def test_a_group_that_does_not_fit_is_skipped_for_a_later_one_that_does():
    subjects = [f"g1-{n}" for n in range(5)] + [f"g2-{n}" for n in range(5)]
    subjects += ["g3-0", "g3-1"]
    after = reopen_deferred(held(subjects), 6, group_of)
    assert opened(after) == [f"g1-{n}" for n in range(5)]
    again = reopen_deferred(held(subjects[5:]), 6, group_of)
    assert opened(again) == [f"g2-{n}" for n in range(5)]


def test_a_skipped_group_leaves_room_for_the_groups_after_it():
    subjects = [f"g1-{n}" for n in range(4)] + [f"g2-{n}" for n in range(4)]
    subjects += ["g3-0", "g4-0", "g4-1"]
    after = reopen_deferred(held(subjects), 6, group_of)
    assert opened(after) == ["g1-0", "g1-1", "g1-2", "g1-3", "g3-0"]


def test_a_group_larger_than_the_cap_opens_in_pieces_of_the_cap_when_nothing_fits():
    subjects = [f"g1-{n}" for n in range(5)]
    first = reopen_deferred(held(subjects), 2, group_of)
    assert opened(first) == ["g1-0", "g1-1"]


def test_a_group_larger_than_the_cap_waits_for_the_groups_that_fit():
    subjects = [f"g1-{n}" for n in range(5)] + ["g2-0", "g2-1"]
    first = reopen_deferred(held(subjects), 3, group_of)
    assert opened(first) == ["g2-0", "g2-1"]


def test_questions_that_are_not_deferred_stay_as_they_are():
    answered = h.question("define_scope", "doc-use-case", "answered")
    snap = h.with_rows(h.start(), answered, *(deferred(s) for s in INTERLEAVED))
    after = reopen_deferred(snap, 4, group_of)
    assert after.questions[0] == answered
    assert [q.key for q in after.questions] == [q.key for q in snap.questions]
    assert {q.reason for q in after.questions if q.status == "open"} == {None}


def test_a_ledger_with_nothing_deferred_comes_back_the_same():
    snap = h.with_rows(
        h.start(), h.question(ACTION, "g1-1"), h.question(ACTION, "g2-1")
    )
    assert reopen_deferred(snap, 3, group_of) == snap


def test_the_same_ledger_gives_the_same_order():
    snap = held(INTERLEAVED)
    assert reopen_deferred(snap, 5, group_of) == reopen_deferred(snap, 5, group_of)


def test_admit_keeps_the_groups_of_new_questions_whole():
    new = tuple(h.question(ACTION, s) for s in INTERLEAVED)
    admitted = admit(new, 6, group_of)
    assert [q.status for q in admitted] == [
        "open",
        "open",
        "open",
        "deferred",
        "open",
        "open",
        "deferred",
        "open",
    ]
    assert [q.key for q in admitted] == [q.key for q in new]
    deferred_reasons = {q.reason for q in admitted if q.status == "deferred"}
    assert deferred_reasons == {BUDGET_REASON}


def test_admit_does_not_count_a_scheduled_question_against_a_group():
    scheduled = h.question("identify_beliefs", "g1-9", "scheduled")
    new = (h.question(ACTION, "g1-1"), scheduled, h.question(ACTION, "g1-2"))
    assert [q.status for q in admit(new, 2, group_of)] == ["open", "scheduled", "open"]


def test_admit_defers_a_group_that_does_not_fit_when_it_cannot_split():
    new = tuple(h.question(ACTION, f"g1-{n}") for n in range(4))
    assert [q.status for q in admit(new, 3, group_of, split=False)] == ["deferred"] * 4
    assert [q.status for q in admit(new, 3, group_of)] == ["open"] * 3 + ["deferred"]


@pytest.mark.parametrize("cap", [1, 2, 3, 5, 8, 13])
@pytest.mark.parametrize("sizes", [(4, 4, 4, 4), (7, 1, 3, 9, 2), (1,) * 6, (13, 2)])
def test_the_cap_holds_and_every_deferred_question_opens_in_the_end(cap, sizes):
    subjects = [f"g{g}-{n}" for g, size in enumerate(sizes) for n in range(size)]
    subjects.sort(key=lambda s: int(s.split("-")[1]))
    snap = held(subjects)
    seen: set[str] = set()
    for _ in range(len(subjects)):
        now = [q for q in snap.questions if q.status == "deferred"]
        if not now:
            break
        after = reopen_deferred(snap, cap, group_of)
        fresh = {q.key.subject for q in after.questions if q.status == "open"}
        assert 1 <= len(fresh) <= cap
        seen |= fresh
        snap = h.with_rows(
            h.start(),
            *(q for q in after.questions if q.status == "deferred"),
        )
    assert seen == set(subjects)
    assert not [q for q in snap.questions if q.status == "deferred"]


def test_a_group_opens_in_one_pass_when_the_cap_holds_it():
    sizes = (6, 5, 4, 7, 3, 6)
    subjects = [
        f"g{g}-{n}" for n in range(7) for g, size in enumerate(sizes) if n < size
    ]
    snap = held(subjects)
    passes: dict[str, set[int]] = {}
    for number in range(len(subjects)):
        if not [q for q in snap.questions if q.status == "deferred"]:
            break
        after = reopen_deferred(snap, 10, group_of)
        for subject in opened(after):
            passes.setdefault(group_of(h.question(ACTION, subject)), set()).add(number)
        snap = h.with_rows(
            h.start(), *(q for q in after.questions if q.status == "deferred")
        )
    assert all(len(numbers) == 1 for numbers in passes.values())


# Through the ledger sync.


def span_group(snap: Snapshot, question: Question) -> int:
    return (int(question.key.subject.split("-")[-1]) - 1) // 4


def spans(snap: Snapshot) -> list[Question]:
    return [q for q in snap.questions if q.key.action == ACTION]


def test_sync_ledger_opens_the_new_groups_whole_and_defers_the_rest():
    snap = h.with_spans(20)
    assert len(spans(snap)) == 0
    after = sync_ledger(snap, Budgets(max_new_subjects_per_pass=10), span_group)
    reads = spans(after)
    assert len(reads) == 20
    assert [q.status for q in reads] == ["open"] * 8 + ["deferred"] * 12
    second = sync_ledger(after, Budgets(max_new_subjects_per_pass=10), span_group)
    assert [q.status for q in spans(second)] == ["open"] * 16 + ["deferred"] * 4


def test_sync_ledger_without_a_group_function_keeps_the_ledger_order():
    snap = h.with_spans(20)
    after = sync_ledger(snap, Budgets(max_new_subjects_per_pass=7))
    statuses = [q.status for q in after.questions if q.key.action == ACTION]
    assert statuses == ["open"] * 7 + ["deferred"] * 13
