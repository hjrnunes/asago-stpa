"""The build prompt asks for every operation the sources state, one per action, and
for no action that rests on a concern, a risk, an interest or a wish."""

import re

from asago_stpa.pipeline.prompts import s2


def item(number: int) -> str:
    text = s2.BUILD_SYSTEM
    return re.split(rf"(?m)^{number}\. ", text, maxsplit=1)[1].split("\n")[0]


def test_the_control_action_item_asks_for_one_action_per_stated_operation():
    five = item(5)
    assert "Go through every source sentence" in five
    assert "a separate action for each operation it states" in five
    assert "one verb on one target" in five
    assert "Every other action is atomic" in five
    assert "one such action per holder and tool" in five


def test_the_enumeration_names_the_easily_missed_operations():
    five = item(5)
    assert "operations of customers and other requesters" in five
    assert "take over from or check an automated controller" in five
    assert "each check a controller makes before it acts" in five


def test_a_label_names_a_verb_and_an_entity():
    assert "never a bare verb" in item(5)


def test_an_action_must_rest_on_a_span_that_states_the_operation():
    five = item(5)
    assert "the spans you cite must state the operation itself" in five
    for ground in ("a concern", "a risk", "a stakeholder interest", "a wish"):
        assert ground in five
    assert "go through the sources and the system constraints" not in five


def test_the_size_item_gives_a_role_actions_only_for_stated_operations():
    eight = item(8)
    assert "only for operations the sources say it performs" in eight
    assert "merge" not in eight
    assert "keep the structure small" not in eight.lower()


def test_the_granularity_text_names_no_record_and_no_case():
    for number in (5, 8):
        assert not re.search(r"\d", item(number).replace("TL-n", ""))
