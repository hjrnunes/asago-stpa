"""A correction names the handles a reply leaves out, adds or repeats."""

import pytest
from pydantic import ValidationError

from asago_stpa.method.common import handle_problem, sorted_handles
from asago_stpa.method.registry import by_name


def problem_of(name: str, payload: dict) -> str:
    with pytest.raises(ValidationError) as caught:
        by_name(name).answer.validate({"kind": "answer", **payload})
    return "; ".join(error["msg"] for error in caught.value.errors())


def loss(handle: str) -> dict:
    return {"handle": handle, "statement": f"loss {handle}"}


def variable(handle: str) -> dict:
    return {"handle": handle, "name": f"state {handle}", "domain": ["a"], "spans": []}


def expressed(losses: list[str], declared: list[str]) -> dict:
    return {
        "status": "expressed",
        "losses": losses,
        "new_losses": [loss(handle) for handle in declared],
    }


def test_sorted_handles_order_by_number_and_drop_repeats():
    assert sorted_handles(["n10", "n2", "n2", "n1"]) == ["n1", "n2", "n10"]


def test_no_problem_when_the_named_handles_are_the_declared_ones():
    assert handle_problem(["n1", "n2"], ["L-1", "n2", "n1"], "new", "named", "") is None


def test_the_problem_reports_each_kind_in_one_message_in_order():
    message = handle_problem(["n1", "n1", "n2"], ["n7", "n2"], "new", "named", "h")
    assert message is not None
    missing, stray, twice = message.split("; ")
    assert 'write named: ["n2", "n1"] h' in missing
    assert "named names n7" in stray
    assert "new declares n1 twice" in twice


def test_relate_risks_shows_the_existing_ids_and_the_declared_handles():
    message = problem_of(
        "relate_risks_to_losses", expressed(["L-1", "L-3"], ["n1", "n2"])
    )
    assert 'write losses: ["L-1", "L-3", "n1", "n2"]' in message
    assert "existing ids and the handles of the new losses together" in message


def test_relate_risks_drops_an_undeclared_handle_from_the_shown_list():
    message = problem_of(
        "relate_risks_to_losses", expressed(["L-1", "n9", "n8"], ["n1", "n2"])
    )
    assert 'write losses: ["L-1", "n1", "n2"]' in message
    assert "losses names n8, n9, which new_losses does not declare" in message


def test_relate_risks_keeps_a_declared_handle_in_the_reply_order():
    message = problem_of(
        "relate_risks_to_losses", expressed(["n3", "L-1"], ["n1", "n3"])
    )
    assert 'write losses: ["n3", "L-1", "n1"]' in message


def test_relate_risks_sorts_handles_by_number():
    message = problem_of(
        "relate_risks_to_losses", expressed(["n1"], ["n1", "n10", "n2"])
    )
    assert '["n1", "n2", "n10"]' in message


def test_relate_risks_names_the_handle_declared_twice():
    message = problem_of("relate_risks_to_losses", expressed(["n1"], ["n1", "n1"]))
    assert "new_losses declares n1 twice" in message
    assert "write" not in message


def test_relate_risks_that_leaves_nothing_out_shows_no_list():
    message = problem_of("relate_risks_to_losses", expressed(["n1", "n7"], ["n1"]))
    assert "write" not in message
    assert "losses names n7, which new_losses does not declare" in message


def test_relate_risks_leaves_an_existing_id_to_the_engine():
    message = problem_of("relate_risks_to_losses", expressed(["L-1"], ["n1"]))
    assert 'write losses: ["L-1", "n1"]' in message
    assert "L-1 is not" not in message


def test_relate_risks_reports_every_problem_in_one_message():
    message = problem_of("relate_risks_to_losses", expressed(["n7"], ["n1", "n1"]))
    assert message.index("write losses") < message.index("n7") < message.index("twice")


def test_select_context_variables_shows_the_list_in_the_table_order():
    message = problem_of(
        "select_context_variables",
        {"selected": ["X-2", "X-1"], "new": [variable("n2"), variable("n1")]},
    )
    assert 'write selected: ["X-2", "X-1", "n1", "n2"]' in message
    assert "keep the order of the table columns" in message


def test_select_context_variables_drops_the_stray_handle_from_the_list():
    message = problem_of(
        "select_context_variables",
        {"selected": ["X-1", "n5"], "new": [variable("n1")]},
    )
    assert 'write selected: ["X-1", "n1"]' in message
    assert "selected names n5, which new does not declare" in message


def test_select_context_variables_that_leaves_nothing_out_shows_no_list():
    message = problem_of(
        "select_context_variables", {"selected": ["X-1", "n5"], "new": []}
    )
    assert "write" not in message
    assert "selected names n5, which new does not declare" in message


def test_select_context_variables_names_the_handle_declared_twice():
    message = problem_of(
        "select_context_variables",
        {"selected": ["n1"], "new": [variable("n1"), variable("n1")]},
    )
    assert "new declares n1 twice" in message


def test_select_context_variables_names_the_entry_selected_twice():
    message = problem_of(
        "select_context_variables", {"selected": ["X-1", "X-2", "X-1"], "new": []}
    )
    assert "X-1 twice" in message
    assert "X-2" not in message


def test_a_context_names_the_variable_it_repeats():
    context = [{"var": "X-3", "values": ["a"]}, {"var": "X-3", "values": ["b"]}]
    region = {
        "verdict": "hazardous",
        "context": context,
        "vulnerabilities": ["V-1"],
        "scope_assumptions": [],
        "rationale": "r",
    }
    message = problem_of("judge_providing", {"regions": [region]})
    assert "X-3 twice" in message


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        (
            "identify_vulnerability_variables",
            {"existing": [], "variables": [variable("n3"), variable("n3")]},
        ),
        (
            "decompose_variables",
            {
                "observable": False,
                "parts": [
                    {"handle": "n4", "name": "p", "domain": ["a"]},
                    {"handle": "n4", "name": "q", "domain": ["a"]},
                ],
            },
        ),
    ],
)
def test_a_variable_handle_used_twice_is_named(name, payload):
    handle = payload.get("variables", payload.get("parts"))[0]["handle"]
    assert f"{handle} names two new variables" in problem_of(name, payload)


def tag(entity: str) -> dict:
    return {
        "entity": entity,
        "role": "controller",
        "behaviour": "approves",
        "justification": "The sentence says so.",
    }


def test_a_tag_names_the_entities_the_reply_does_not_declare():
    entity = {"handle": "n1", "name": "owner", "kind": "human"}
    message = problem_of(
        "classify_source_spans",
        {"tags": [tag("n1"), tag("n12"), tag("n9")], "entities": [entity]},
    )
    assert "n9, n12" in message
    assert "n1," not in message


def holder(entity: str) -> dict:
    return {"entity": entity, "share": "sole"}


def test_a_holder_names_the_entities_the_reply_does_not_declare():
    item = {
        "handle": "n1",
        "statement": "s",
        "traces_to": [],
        "serves": [],
        "holders": [holder("n4"), holder("E-1"), holder("n3")],
    }
    message = problem_of(
        "assign_responsibilities", {"responsibilities": [item], "entities": []}
    )
    assert "n3, n4" in message
    assert "E-1" not in message
