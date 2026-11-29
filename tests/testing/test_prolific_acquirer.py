"""`ProlificAcquirer` adds new records to every list of every answer, on every ask."""

from typing import Any

from contract.builders import payments_complete

from asago_stpa.acquire.protocol import ChildInfo
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.testing.prolific import PER_LISTING, ProlificAcquirer, record_counts
from asago_stpa.testing.scripted import ScriptEntry

STATEMENT = "Pay only genuine suppliers"
ANSWER = {
    "kind": "answer",
    "functions": [
        {"statement": STATEMENT, "from_goals": ["G-1"]},
        {"statement": "Ask before paying large invoices", "from_goals": ["G-2"]},
    ],
    "note": "kept",
}
BELIEFS = {
    "kind": "answer",
    "beliefs": [{"handle": "n1", "represents": ["X-1"], "values": ["yes", "no"]}],
}
EMPTY = {"kind": "answer", "functions": [], "note": None}


def entry(action: str, answer: dict[str, Any]) -> ScriptEntry:
    return ScriptEntry(action=action, subject_label="", answer=answer)


def asked(action: str, subject: str = "SC-1") -> ChildInfo:
    return ChildInfo(
        child="c1",
        key=QuestionKey(action=action, subject=subject),
        subject_labels=(subject,),
    )


def model(*entries: ScriptEntry, **options: Any) -> ProlificAcquirer:
    return ProlificAcquirer(entries, **options)


def test_every_ask_adds_new_items_to_every_list_of_the_answer():
    prolific = model(entry("identify_system_functions", ANSWER))
    info = asked("identify_system_functions")
    for ask in (1, 2, 3):
        listed = prolific._answer(info, {})["functions"]
        assert len(listed) == 2 + PER_LISTING, ask


def test_an_added_item_keeps_the_references_and_has_words_of_its_own():
    prolific = model(entry("identify_system_functions", ANSWER))
    listed = prolific._answer(asked("identify_system_functions"), {})["functions"]
    added = listed[2:]
    assert all(item["from_goals"] in (["G-1"], ["G-2"]) for item in added)
    assert all(item["statement"].startswith(STATEMENT[:10]) for item in added[:1])
    assert len({item["statement"] for item in listed}) == len(listed)


def test_no_item_repeats_the_words_of_an_earlier_ask():
    prolific = model(entry("identify_system_functions", ANSWER))
    info = asked("identify_system_functions")
    seen: set[str] = set()
    for _ in range(4):
        added = {i["statement"] for i in prolific._answer(info, {})["functions"][2:]}
        assert len(added) == PER_LISTING and added.isdisjoint(seen)
        seen |= added


def test_added_items_take_free_handles_and_keep_other_fields_of_the_answer():
    prolific = model(entry("identify_beliefs", BELIEFS))
    answer = prolific._answer(asked("identify_beliefs"), {})
    handles = [belief["handle"] for belief in answer["beliefs"]]
    assert len(set(handles)) == len(handles) == 1 + PER_LISTING
    assert all(b["represents"] == ["X-1"] for b in answer["beliefs"])
    values = {tuple(b["values"]) for b in answer["beliefs"]}
    assert len(values) == len(answer["beliefs"])


def test_a_list_the_script_leaves_empty_and_a_non_answer_stay_as_they_are():
    prolific = model(entry("identify_system_functions", EMPTY))
    info = asked("identify_system_functions")
    assert prolific._answer(info, {})["functions"] == []
    assert prolific._answer(asked("derive_losses_from_values"), {})["kind"] == "unknown"


def test_only_limits_the_growth_to_the_named_actions():
    entries = (
        entry("identify_system_functions", ANSWER),
        entry("identify_beliefs", BELIEFS),
    )
    prolific = model(*entries, only=frozenset({"identify_beliefs"}))
    functions = prolific._answer(asked("identify_system_functions"), {})["functions"]
    beliefs = prolific._answer(asked("identify_beliefs"), {})["beliefs"]
    assert len(functions) == 2 and len(beliefs) == 1 + PER_LISTING


def test_the_answer_of_the_script_is_not_changed_in_place():
    script = entry("identify_system_functions", ANSWER)
    prolific = model(script)
    prolific._answer(asked("identify_system_functions"), {})
    assert len(script.answer["functions"]) == 2


def test_two_runs_give_the_same_answers():
    info = asked("identify_system_functions")
    runs = [model(entry("identify_system_functions", ANSWER)) for _ in range(2)]
    first, second = ([m._answer(info, {}) for _ in range(3)] for m in runs)
    assert first == second


def test_record_counts_names_the_types_of_a_snapshot():
    snap = payments_complete().snapshot
    counts = record_counts(snap)
    assert counts["Vulnerability"] == len(snap.vulnerabilities)
    assert list(counts) == sorted(counts)
