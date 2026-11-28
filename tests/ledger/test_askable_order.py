"""Tests of the order in which askable questions come: the action first, then
within one action the question answered longest ago, so an open question that was
never answered comes before a stale one."""

import pytest
from ledger import ledger_helpers as h

from asago_stpa.core import askable, pending_work
from asago_stpa.model.ledger import Budgets, QuestionKey, QuestionStatus
from asago_stpa.model.purpose import SystemConstraint
from asago_stpa.model.snapshot import Snapshot, with_added

REVIEW = "review_vulnerability_wording"
FUNCTIONS = "identify_system_functions"
VARIABLES = "identify_vulnerability_variables"


@pytest.fixture(scope="module")
def settled() -> Snapshot:
    """Every record of the payments analysis, with every action settled."""
    return h.settled(h.bundle())


def with_constraints(snap: Snapshot) -> Snapshot:
    """`snap` where each vulnerability has a preventing constraint, so that the
    variables of each are asked."""
    return with_added(
        snap,
        *(
            SystemConstraint(
                id=f"SC-{number}a",
                vulnerabilities=(f"V-{number}",),
                form="prevent",
                statement="The assistant must pay only invoices the owner approved.",
            )
            for number in (1, 5)
        ),
    )


def reviews(snap: Snapshot) -> tuple[QuestionKey, ...]:
    """The keys of the review questions, in ledger order."""
    return tuple(row.key for row in h.rows(snap, REVIEW))


def asked(
    snap: Snapshot, held: dict[QuestionKey, tuple[QuestionStatus, str | None]]
) -> Snapshot:
    """`snap` where each question of `held` has the status and the answer it names."""
    questions = tuple(
        h.with_status(q, held[q.key][0], answer=held[q.key][1]) if q.key in held else q
        for q in snap.questions
    )
    return snap.model_copy(update={"questions": questions})


def order(snap: Snapshot) -> list[QuestionKey]:
    return [q.key for q in askable(snap)]


def test_the_review_has_questions_about_two_vulnerabilities(settled):
    keys = reviews(settled)
    assert [k.subject for k in keys] == ["V-1"] * 4 + ["V-5"] * 4


def test_an_open_question_comes_before_a_stale_one_of_the_same_action(settled):
    keys = reviews(settled)
    snap = asked(
        settled,
        {
            keys[0]: ("stale", "ANS-1"),
            keys[1]: ("stale", "ANS-2"),
            keys[6]: ("open", None),
        },
    )
    assert order(snap) == [keys[6], keys[0], keys[1]]


def test_the_question_answered_longest_ago_comes_first(settled):
    keys = reviews(settled)
    snap = asked(
        settled,
        {
            keys[0]: ("stale", "ANS-10"),
            keys[1]: ("stale", "ANS-2"),
            keys[2]: ("stale", "ANS-7"),
        },
    )
    assert order(snap) == [keys[1], keys[2], keys[0]]


def test_a_stale_question_with_no_answer_comes_before_one_with_an_answer(settled):
    keys = reviews(settled)
    snap = asked(
        settled,
        {keys[0]: ("stale", "ANS-2"), keys[1]: ("stale", None)},
    )
    assert order(snap) == [keys[1], keys[0]]


def test_the_ledger_order_decides_between_questions_that_rank_alike(settled):
    keys = reviews(settled)
    open_ones = {key: ("open", None) for key in keys[1:4]}
    snap = asked(settled, open_ones)
    assert order(snap) == list(keys[1:4])
    backwards = snap.model_copy(update={"questions": snap.questions[::-1]})
    assert order(backwards) == list(keys[1:4][::-1])


def test_the_action_comes_before_the_state_of_the_question(settled):
    review = reviews(settled)[0]
    later = next(q.key for q in h.rows(settled, FUNCTIONS))
    snap = asked(settled, {review: ("stale", "ANS-99"), later: ("open", None)})
    assert order(snap) == [review, later]


def test_a_batch_of_one_request_keeps_the_open_question_first(settled):
    keys = reviews(settled)
    stale = {key: ("stale", f"ANS-{n}") for n, key in enumerate(keys[:4], 1)}
    snap = asked(settled, {**stale, keys[7]: ("open", None)})
    (item,) = pending_work(snap, Budgets())
    assert item.children == (keys[7], *keys[:4])


def test_the_group_of_an_open_question_comes_first_among_the_groups_of_its_action(
    settled,
):
    """The variables of a vulnerability go out one request each. The question
    about V-1 is stale and stands first in the ledger; the one about V-5 was never
    asked, so its request comes first."""
    held = h.settled(with_constraints(h.bundle()))
    first, fifth = (q.key for q in h.rows(held, VARIABLES))
    assert (first.subject, fifth.subject) == ("V-1", "V-5")
    snap = asked(held, {first: ("stale", "ANS-3"), fifth: ("open", None)})
    one, two = pending_work(snap, Budgets())
    assert (one.children, two.children) == ((fifth,), (first,))


def test_every_question_is_asked_though_the_first_one_goes_stale_after_each_answer(
    settled,
):
    """A loop that answers the first askable question and stales it again, as the
    variables action does to the review, must reach all of them."""
    keys = reviews(settled)
    held = {key: ("stale", f"ANS-{n}") for n, key in enumerate(keys[:7], 1)}
    snap = asked(settled, {**held, keys[7]: ("open", None)})
    seen = []
    for number in range(len(keys) * 2):
        (key, *_) = order(snap)
        seen.append(key)
        snap = asked(snap, {key: ("stale", f"ANS-{100 + number}")})
    assert seen[0] == keys[7]
    assert seen[: len(keys)] == [keys[7], *keys[:7]]
    assert seen[len(keys) :] == seen[: len(keys)]
