"""Tests that the beliefs of a run stay bounded and that their update questions
are asked once.

A model that names several beliefs about overlapping variables in each category
made a belief for every mention: the same holder believed the same variable many
times, and each belief got a question of its own. Each answer to such a question
made a flow that the questions of the beliefs on the same variables read, so they
were asked again as well, until the budget was spent.
"""

import asyncio
from collections import Counter

import pytest
from answer_helpers import answered

from asago_stpa.acquire.protocol import RenderedRequest, Submission
from asago_stpa.method.structure_sources import candidate_flows
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot, get, with_replaced
from asago_stpa.runner import resume
from asago_stpa.testing.scripted import ScriptedAcquirer, ScriptEntry

BUDGET = 80
CATEGORIES = (
    "current_states_and_modes",
    "previous_states",
    "other_processes",
    "predictions",
    "capabilities",
    "other_controllers",
    "dynamic_behaviour",
    "previous_actions",
)
# What each responsibility is about: `X-2` is a part of `X-1`.
OF = {"R-1": ("X-1", "X-2", "X-3"), "R-2": ("X-3", "X-4")}


class Counting(ScriptedAcquirer):
    """A scripted acquirer that counts the asks of each question and keeps the
    text of the update questions it was asked."""

    def __init__(self, entries: tuple[ScriptEntry, ...]) -> None:
        super().__init__(entries)
        self.asked: Counter[str] = Counter()
        self.updates: list[str] = []

    async def acquire(self, request: RenderedRequest) -> Submission:
        for info in request.child_info:
            self.asked[info.key.text()] += 1
        if request.family == "identify_beliefs_and_updates" and any(
            info.key.action == "identify_belief_updates" for info in request.child_info
        ):
            self.updates.append(request.user)
        return await super().acquire(request)


def tracing(snap: Snapshot) -> Snapshot:
    """`snap` where each responsibility traces to a constraint whose vulnerability
    is about the variables of `OF`."""

    def next_of(item_id: str, **fields):
        record = get(snap, item_id)
        return record.model_copy(update={"rev": record.rev + 1, **fields})

    return with_replaced(
        snap,
        next_of("R-1", traces_to=("SC-1a",)),
        next_of("R-2", traces_to=("SC-5a",)),
        next_of("V-1", about=("X-1", "X-3")),
        next_of("V-5", about=("X-3", "X-4")),
    )


def mentions(held: tuple[str, ...]) -> list[dict]:
    """Beliefs that overlap, as a model that restates a variable in each."""
    sets = (held[:1], held[:2], held[1:], held[:1], held[-1:], held)
    return [
        {"handle": f"n{number}", "represents": list(each), "values": ["a", "b"]}
        for number, each in enumerate(sets, 1)
    ]


def scripted(snap: Snapshot) -> tuple[ScriptEntry, ...]:
    sentence = get(snap, "SP-4").text[:60]
    beliefs = tuple(
        ScriptEntry(
            action="identify_beliefs",
            subject_label=get(snap, holder).statement[:20],
            scope=f"category={category}",
            answer={"kind": "answer", "beliefs": mentions(held)},
        )
        for category in CATEGORIES
        for holder, held in OF.items()
    )
    update = ScriptEntry(
        action="identify_belief_updates",
        subject_label="",
        answer={
            "kind": "answer",
            "status": "evidenced",
            "source": None,
            "item": "what updates the belief",
            "sink": "E-2",
            "spans": [f"$alias({sentence})"],
        },
    )
    return (*beliefs, update)


@pytest.fixture
def churn(pay_snapshot_beliefs, no_roots):
    """The run of a model that names six overlapping beliefs in every category of
    both holders, and gives each belief an update."""
    snap = tracing(pay_snapshot_beliefs)
    acquirer = Counting(scripted(snap))
    final = asyncio.run(resume(snap, acquirer, Budgets(max_requests=BUDGET))).snapshot
    return final, acquirer


def test_a_holder_has_one_belief_about_each_variable(churn):
    final, _ = churn
    pairs = [(b.holder, v) for b in final.beliefs for v in b.represents]
    assert len(pairs) == len(set(pairs))
    assert set(pairs) == {(h, v) for h, held in OF.items() for v in held}


def test_the_beliefs_do_not_grow_with_the_categories(churn):
    final, _ = churn
    assert len(final.beliefs) == 5


def test_each_belief_update_is_asked_once_and_makes_one_flow(churn):
    final, acquirer = churn
    asked = {k: n for k, n in acquirer.asked.items() if "identify_belief_updates" in k}
    assert set(asked.values()) == {1}
    assert len(asked) == len(final.beliefs)
    assert len(final.information_flows) == len(final.belief_updates) == 5
    assert not final.budget_exhausted


def test_an_update_question_lists_the_belief_and_its_variables_only(churn):
    _, acquirer = churn
    (request, *_) = acquirer.updates
    first = request.split("## Question c2:")[0]
    assert "ref: B-1;" in first
    assert "ref: B-2;" not in first
    assert "Control actions of the responsibility" not in first
    assert "Beliefs of the responsibility" not in first
    assert first.count("- ref: X-") == 1


# The records of one answer to a belief question.


def believed(snap: Snapshot, holder: str) -> set[str]:
    return {v for b in snap.beliefs if b.holder == holder for v in b.represents}


def named(*sets: tuple[str, ...]) -> list[dict]:
    return [
        {"handle": f"n{n}", "represents": list(each), "values": ["a"]}
        for n, each in enumerate(sets, 1)
    ]


def ask(snap: Snapshot, category: str, *sets: tuple[str, ...]) -> Snapshot:
    return answered(
        snap,
        "identify_beliefs",
        "R-1",
        f"category={category}",
        beliefs=named(*sets),
    )


def test_a_variable_another_category_covers_is_left_out(pay_snapshot_beliefs):
    snap = ask(tracing(pay_snapshot_beliefs), "previous_states", ("X-1", "X-2"))
    snap = ask(snap, "capabilities", ("X-2", "X-3"), ("X-1",))
    assert [(b.category, b.represents) for b in snap.beliefs] == [
        ("previous_states", ("X-1", "X-2")),
        ("capabilities", ("X-3",)),
    ]


def test_a_belief_with_every_variable_covered_is_not_made(pay_snapshot_beliefs):
    snap = ask(tracing(pay_snapshot_beliefs), "previous_states", ("X-1", "X-2", "X-3"))
    snap = ask(snap, "capabilities", ("X-2",), ("X-1", "X-3"))
    assert [b.category for b in snap.beliefs] == ["previous_states"]


def test_a_variable_named_twice_in_one_reply_is_believed_once(pay_snapshot_beliefs):
    snap = ask(
        tracing(pay_snapshot_beliefs), "previous_states", ("X-1",), ("X-1", "X-3")
    )
    assert [b.represents for b in snap.beliefs] == [("X-1",), ("X-3",)]


def test_a_question_asked_again_is_not_held_back_by_its_own_answer(
    pay_snapshot_beliefs,
):
    snap = ask(tracing(pay_snapshot_beliefs), "previous_states", ("X-1",))
    again = ask(snap, "previous_states", ("X-1", "X-2"))
    newest = [b for b in again.beliefs if b.represents == ("X-1", "X-2")]
    assert len(newest) == 1


# The flows an update question reads.


def test_a_flow_an_update_answer_made_is_no_candidate_of_another_belief(
    pay_snapshot_held_beliefs,
):
    snap = answered(
        pay_snapshot_held_beliefs,
        "identify_belief_updates",
        "B-1",
        status="evidenced",
        source=None,
        item="what updates the belief",
        sink="E-2",
        spans=["SP-4"],
    )
    shared = get(snap, "B-1").model_copy(update={"id": "B-9"})
    assert snap.information_flows
    assert candidate_flows(snap, shared) == ()


def test_a_flow_another_action_made_is_a_candidate(pay_snapshot_updates):
    shared = get(pay_snapshot_updates, "B-1").model_copy(update={"id": "B-9"})
    assert [f.id for f in candidate_flows(pay_snapshot_updates, shared)] == ["IF-1"]
