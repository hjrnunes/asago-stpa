"""Tests for the acquirer that varies its answers to a question asked again."""

from typing import Any

from asago_stpa.acquire.protocol import ChildInfo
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
    assert [len(a["variables"]) for a in (first, second, third, fourth)] == [3, 4, 4, 3]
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
