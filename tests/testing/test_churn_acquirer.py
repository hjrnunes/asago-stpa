"""Tests for the acquirer that varies its answers to a question asked again."""

import asyncio
from typing import Any

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.testing.churn import WORDINGS, VaryingAcquirer
from asago_stpa.testing.scripted import ScriptEntry

VARIABLES = "identify_vulnerability_variables"
THREE = [
    {"handle": "n1", "name": "The first state", "domain": ["a", "b"], "spans": []},
    {"handle": "n2", "name": "The second state", "domain": ["c"], "spans": []},
    {"handle": "n3", "name": "The third state", "domain": ["d"], "spans": []},
]
ENTRY = ScriptEntry(
    action=VARIABLES,
    subject_label="V-1",
    answer={
        "kind": "answer",
        "existing": ["X-1", "X-2", "X-3", "X-4"],
        "variables": THREE,
    },
)


def asked(action: str, subject: str, label: str) -> ChildInfo:
    return ChildInfo(
        child="c1",
        key=QuestionKey(action=action, subject=subject),
        subject_labels=(label,),
    )


def answers(model: VaryingAcquirer, info: ChildInfo, times: int) -> list[Any]:
    return [model._answer(info, {}) for _ in range(times)]


def test_the_first_answer_is_the_scripted_one():
    info = asked(VARIABLES, "V-1", "V-1")
    first = answers(VaryingAcquirer((ENTRY,)), info, 1)[0]
    assert first == ENTRY.answer


def test_a_question_asked_again_gets_a_variation_that_adds_a_variable():
    info = asked(VARIABLES, "V-1", "V-1")
    first, second, third, fourth = answers(VaryingAcquirer((ENTRY,)), info, 4)
    assert [len(a["variables"]) for a in (first, second, third, fourth)] == [3, 5, 4, 3]
    assert sorted(second["existing"]) == sorted(first["existing"])
    assert {v["name"] for v in second["variables"]} >= {v["name"] for v in THREE}


def test_the_variation_is_the_same_for_the_same_seed_and_another_for_another():
    info = asked(VARIABLES, "V-1", "V-1")
    one = answers(VaryingAcquirer((ENTRY,), seed=1), info, 4)
    again = answers(VaryingAcquirer((ENTRY,), seed=1), info, 4)
    other = answers(VaryingAcquirer((ENTRY,), seed=2), info, 4)
    assert one == again
    assert one != other


def test_variable_names_change_only_when_asked_to_reword():
    info = asked(VARIABLES, "V-1", "V-1")
    steady = answers(VaryingAcquirer((ENTRY,)), info, 3)
    worded = answers(VaryingAcquirer((ENTRY,), reword=True), info, 3)
    assert {v["name"] for v in steady[2]["variables"]} >= {v["name"] for v in THREE}
    assert any(v["name"].endswith(WORDINGS[2]) for v in worded[2]["variables"])


def test_a_variable_with_an_even_label_is_decomposed_and_its_parts_are_reworded():
    model = VaryingAcquirer(())
    decomposed = [
        label
        for label in ("A", "B", "C", "D", "E", "F")
        if not answers(model, asked("decompose_variables", label, label), 1)[0][
            "observable"
        ]
    ]
    assert decomposed != []
    info = asked("decompose_variables", decomposed[0], decomposed[0])
    parts = [{p["name"] for p in a["parts"]} for a in answers(model, info, 3)[1:]]
    assert parts[0] != parts[1]
    assert all(a["parts"] for a in answers(model, info, 1))


def test_a_reply_that_is_no_answer_is_not_varied_and_does_not_count_as_one():
    info = asked("assign_responsibilities", "SC-1a", "SC-1a")
    model = VaryingAcquirer(())
    flat = answers(model, info, 3)
    assert flat[0] == flat[1] == flat[2]
    assert flat[0]["kind"] == "unknown"


ACTIONS = "identify_control_actions"
SEEDED = {
    "handle": "n1",
    "label": "pay_invoice",
    "temporality": "discrete",
    "is_stop_command": False,
    "confirms": "$alias(pay_invoice)",
    "spans": ["S1"],
}
ACTIONS_ENTRY = ScriptEntry(
    action=ACTIONS,
    subject_label="R-1",
    answer={"kind": "answer", "actions": [SEEDED]},
)


def listed(times: int, reword: bool = False) -> list[list[dict[str, Any]]]:
    info = asked(ACTIONS, "R-1", "R-1")
    model = VaryingAcquirer((ACTIONS_ENTRY,), reword=reword)
    return [model._answer(info, {"pay_invoice": "T3"})["actions"] for _ in range(times)]


def test_every_list_of_items_grows_and_not_only_the_variables():
    first, second, third, fourth = listed(4)
    assert [len(a) for a in (first, second, third, fourth)] == [1, 3, 2, 1]
    assert first == [{**SEEDED, "confirms": "T3"}]


def test_the_second_answer_declares_the_first_item_again_as_it_stands():
    _, second, _, _ = listed(4)
    (again,) = (
        a for a in second if a["label"] == "pay_invoice" and a["handle"] != "n1"
    )
    assert {**again, "handle": "n1"} == {**SEEDED, "confirms": "T3"}
    assert len({a["handle"] for a in second}) == len(second)


def test_the_second_answer_invents_an_item_and_the_third_repeats_one_in_other_words():
    _, second, third, _ = listed(4)
    (invented,) = (a for a in second if a["label"].startswith("A further item"))
    assert invented["confirms"] is None
    assert invented["spans"] == []
    assert invented["handle"] != "n1"
    (again,) = (a for a in third if a["label"] != "pay_invoice")
    assert again["label"].startswith("pay_invoice, restated")
    assert again["confirms"] == "T3"
    assert again["handle"] != "n1"


def test_a_reworded_item_keeps_its_confirmation():
    answers = listed(3, reword=True)
    assert {
        a["confirms"] for a in answers[2] if a["label"].startswith("pay_invoice")
    } == {"T3"}
    assert any(a["label"].endswith(WORDINGS[2]) for a in answers[2])


def test_a_list_of_strings_is_left_as_it_is():
    entry = ScriptEntry(
        action="define_scope",
        subject_label="doc",
        answer={"kind": "answer", "inside": ["the assistant"]},
    )
    model = VaryingAcquirer((entry,))
    info = asked("define_scope", "doc", "doc")
    answers_given = [model._answer(info, {}) for _ in range(3)]
    assert all(a["inside"] == ["the assistant"] for a in answers_given)


def request(family: str, user: str, children: int) -> RenderedRequest:
    return RenderedRequest(
        request_id="r",
        family=family,
        children=tuple(f"k{i}" for i in range(children)),
        child_info=(),
        alias_labels=(),
        system="",
        user=user,
        reply_schema={},
        prompt_hash="",
        schema_hash="",
        alias_hash="",
        base_rev=0,
        attempt=1,
    )


def test_the_acquirer_keeps_the_widest_view_a_child_carried_by_family():
    model = VaryingAcquirer(())
    for family, size, children in (("a", 1000, 10), ("a", 900, 3), ("b", 50, 1)):
        asyncio.run(model.acquire(request(family, "x" * size, children)))
    assert model.widest == {"a": 300, "b": 50}
