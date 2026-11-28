"""A reply that restarts its handles in each list is accepted: the entities are
filed apart from the responsibilities in the consequence."""

import asyncio
import json

import pytest
from ledger import ledger_helpers as h
from method_helpers import consequence_of, settle
from pydantic import ValidationError

from asago_stpa.acquire.protocol import Submission, Usage
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import Budgets
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import Entity, Responsibility, ResponsibilityAllocation
from asago_stpa.runner import resume

FAMILY = "assign_responsibilities"
ASSISTANT = "invoice-payment assistant"


def responsibility(handle: str, *holders: str) -> dict:
    return {
        "handle": handle,
        "statement": f"Responsibility {handle}.",
        "traces_to": [],
        "serves": [],
        "holders": [{"entity": holder, "share": "sole"} for holder in holders],
    }


def entity(handle: str, name: str = ASSISTANT) -> dict:
    return {"handle": handle, "name": name, "kind": "llm_agent", "in_boundary": True}


def reply(responsibilities: list[dict], entities: list[dict]) -> dict:
    return {
        "kind": "answer",
        "responsibilities": responsibilities,
        "entities": entities,
    }


def clashing(name: str = ASSISTANT) -> dict:
    """The shape of the live reply: one responsibility and one entity, both n1."""
    return reply([responsibility("n1", "n1")], [entity("n1", name)])


def delta_of(snap: Snapshot, payload: dict):
    return consequence_of(by_name(FAMILY), snap, payload)


def settled(snap: Snapshot, payload: dict):
    after, records = settle(snap, delta_of(snap, payload))
    return (
        after,
        [r for r in records if isinstance(r, Responsibility)],
        [r for r in records if isinstance(r, Entity)],
        [r for r in records if isinstance(r, ResponsibilityAllocation)],
    )


def validate(payload: dict):
    return by_name(FAMILY).answer.validate(payload)


def test_one_handle_in_both_lists_is_a_valid_reply():
    answer = validate(clashing())
    assert answer.responsibilities[0].handle == answer.entities[0].handle == "n1"


def test_a_handle_twice_in_one_list_names_the_handle():
    twice_r = reply([responsibility("n1"), responsibility("n1")], [])
    with pytest.raises(
        ValidationError, match="responsibility handle n1 is declared twice"
    ):
        validate(twice_r)
    twice_e = reply([], [entity("n2"), entity("n2", "other")])
    with pytest.raises(ValidationError, match="entity handle n2 is declared twice"):
        validate(twice_e)


def test_a_holder_of_a_clashing_handle_still_names_a_declared_entity():
    stray = reply([responsibility("n1", "n2")], [entity("n1")])
    with pytest.raises(ValidationError, match="declare"):
        validate(stray)


def test_an_entity_that_shares_a_responsibility_handle_is_held_apart(
    pay_snapshot_candidates,
):
    _, responsibilities, entities, allocations = settled(
        pay_snapshot_candidates, clashing()
    )
    (made,) = responsibilities
    (added,) = entities
    (allocation,) = allocations
    assert made.id != added.id
    assert (allocation.responsibility, allocation.holder) == (made.id, added.id)
    assert added.name == ASSISTANT


def test_several_overlapping_handles_and_a_listed_holder(pay_snapshot_candidates):
    payload = reply(
        [responsibility("n1", "n1", "E-1"), responsibility("n2", "n2", "n1")],
        [entity("n1", "bookkeeper"), entity("n2", "auditor"), entity("n7", "clerk")],
    )
    snap, responsibilities, entities, allocations = settled(
        pay_snapshot_candidates, payload
    )
    by_name_ = {e.name: e.id for e in entities}
    assert len(by_name_) == 3
    ids = [r.id for r in (*responsibilities, *entities, *allocations)]
    assert len(set(ids)) == len(ids)
    held = {(a.responsibility, a.holder) for a in allocations}
    first, second = (r.id for r in responsibilities)
    assert held == {
        (first, by_name_["bookkeeper"]),
        (first, "E-1"),
        (second, by_name_["auditor"]),
        (second, by_name_["bookkeeper"]),
    }
    assert len({e.id for e in snap.entities}) == len(snap.entities)


def test_a_reply_without_a_clash_is_unchanged(pay_snapshot_candidates):
    payload = reply(
        [responsibility("n1", "n3", "E-1")],
        [entity("n3", "bookkeeper")],
    )
    delta = delta_of(pay_snapshot_candidates, payload)
    assert [n.handle for n in delta.new] == ["n3", "n1", "n4", "n5"]
    assert [
        (a.responsibility, a.holder)
        for a in (n.record for n in delta.new)
        if isinstance(a, ResponsibilityAllocation)
    ] == [("n1", "n3"), ("n1", "E-1")]


def test_the_allocations_follow_the_highest_handle(pay_snapshot_candidates):
    delta = delta_of(pay_snapshot_candidates, clashing())
    handles = [n.handle for n in delta.new]
    assert len(set(handles)) == len(handles) == 3
    assert handles[-1] == "n3"


class Clashing:
    """Answers each assignment child in the clashing shape, naming its entity by
    the words of its list position, and every other child unknown."""

    def __init__(self, names: tuple[str, ...]) -> None:
        self.names = names
        self.asked = 0

    async def acquire(self, request) -> Submission:
        children = {}
        for info in request.child_info:
            if info.key.action == FAMILY:
                children[info.child] = clashing(
                    self.names[self.asked % len(self.names)]
                )
                self.asked += 1
            else:
                children[info.child] = {"kind": "unknown", "note": "unscripted"}
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer="clashing",
            model_profile=None,
            usage=Usage(),
        )


@pytest.fixture
def ran(pay_snapshot_candidates) -> tuple[Clashing, Snapshot]:
    model = Clashing((ASSISTANT, ASSISTANT.title(), "bookkeeper", ASSISTANT))
    start = h.settled_before(pay_snapshot_candidates, FAMILY)
    final = asyncio.run(resume(start, model, Budgets(max_requests=1))).snapshot
    return model, final


def test_every_child_with_the_clashing_shape_is_applied(ran):
    model, snap = ran
    assert model.asked == 4
    states = {q.status for q in snap.questions if q.key.action == FAMILY}
    assert states == {"answered"}
    assert len(snap.responsibilities) == 4
    assert len(snap.allocations) == 4


def test_children_that_declare_one_entity_by_name_share_it(
    ran, pay_snapshot_candidates
):
    _, snap = ran
    before = {e.id for e in pay_snapshot_candidates.entities}
    added = [e for e in snap.entities if e.id not in before]
    assert sorted(e.name for e in added) == ["bookkeeper", ASSISTANT]
    holder_of = {a.responsibility: a.holder for a in snap.allocations}
    assistant = next(e.id for e in added if e.name == ASSISTANT)
    assert sorted(holder_of.values()).count(assistant) == 3
