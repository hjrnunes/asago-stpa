"""The size bound: a request that passes the input room of the profile asks the
first half of its children, and the rest wait for later requests."""

import asyncio
import hashlib

import pytest
from runner_helpers import CountingAcquirer

from asago_stpa.acquire.replay import Recorder
from asago_stpa.diagnostics import TimedAcquirer
from asago_stpa.model.ledger import Budgets, QuestionKey
from asago_stpa.runner import CHARS_PER_TOKEN, children_to_ask, run


def keys(count):
    return tuple(
        QuestionKey(action="a", subject=f"s{n}", scope="") for n in range(count)
    )


# The split decision.


def test_no_room_asks_every_child():
    assert children_to_ask(keys(25), 10**9, None) == keys(25)


def test_a_request_that_reaches_the_room_exactly_is_untouched():
    room = 100
    assert children_to_ask(keys(4), int(room * CHARS_PER_TOKEN), room) == keys(4)


def test_a_request_one_character_past_the_room_asks_the_first_half():
    room = 100
    over = int(room * CHARS_PER_TOKEN) + 1
    assert children_to_ask(keys(4), over, room) == keys(4)[:2]


def test_an_odd_count_rounds_the_first_half_up():
    assert children_to_ask(keys(25), 10**9, 1) == keys(25)[:13]
    assert children_to_ask(keys(3), 10**9, 1) == keys(3)[:2]


def test_an_even_count_halves_exactly():
    assert children_to_ask(keys(24), 10**9, 1) == keys(24)[:12]


def test_one_child_is_asked_as_it_is():
    assert children_to_ask(keys(1), 10**9, 1) == keys(1)


# The runner.


class Roomy(CountingAcquirer):
    def __init__(self, room):
        super().__init__()
        self.input_room_tokens = room


def digests(acquirer):
    return [
        hashlib.sha256((c.system + c.user).encode()).hexdigest() for c in acquirer.calls
    ]


def size(call):
    return len(call.system) + len(call.user)


def test_a_room_that_is_none_or_large_changes_nothing(pay_input):
    plain = CountingAcquirer()
    asyncio.run(run(pay_input, plain, Budgets()))
    for room in (None, 10**9):
        other = Roomy(room)
        asyncio.run(run(pay_input, other, Budgets()))
        assert digests(other) == digests(plain)
        assert [c.children for c in other.calls] == [c.children for c in plain.calls]


def test_a_large_item_is_asked_as_halves_and_every_question_ends_asked(pay_input):
    plain = CountingAcquirer()
    base = asyncio.run(run(pay_input, plain, Budgets()))
    wide = [c for c in plain.calls if len(c.children) == 25]
    assert len(wide) == 2
    room = int(size(wide[0]) / CHARS_PER_TOKEN * 0.7)
    bound = Roomy(room)
    res = asyncio.run(run(pay_input, bound, Budgets()))
    split = [c for c in bound.calls if c.children[0] == wide[0].children[0]]
    assert [len(c.children) for c in split] == [13]
    assert split[0].children == wide[0].children[:13]
    assert len(bound.calls) > len(plain.calls)
    assert all(
        len(c.children) == 1 or size(c) / CHARS_PER_TOKEN <= room for c in bound.calls
    )
    asked = {key for c in bound.calls for key in c.children}
    assert asked == {key for c in plain.calls for key in c.children}
    assert {q.key: q.status for q in res.snapshot.questions} == {
        q.key: q.status for q in base.snapshot.questions
    }


def test_a_room_of_zero_asks_one_child_at_a_time(pay_input):
    bound = Roomy(0)
    asyncio.run(run(pay_input, bound, Budgets(max_requests=400)))
    assert all(len(c.children) == 1 for c in bound.calls)


@pytest.mark.parametrize("cap", [2])
def test_splitting_never_trips_the_pass_bound(pay_input, cap):
    bound = Roomy(0)
    res = asyncio.run(run(pay_input, bound, Budgets(max_requests=cap)))
    assert res.snapshot.budget_exhausted and len(bound.calls) == cap


def test_the_wrappers_pass_the_room_of_the_acquirer_they_wrap(tmp_path):
    assert TimedAcquirer(Roomy(7)).input_room_tokens == 7
    assert Recorder(Roomy(7), tmp_path / "r.jsonl").input_room_tokens == 7
    assert TimedAcquirer(CountingAcquirer()).input_room_tokens is None
