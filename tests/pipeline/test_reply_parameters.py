"""Declared content parameters of a non-tool reply action in stage 2."""

import pytest
from helpers import FakeAcquirer
from s2_helpers import action, good_build, replies, run2

from asago_stpa.pipeline.validators import s2 as validators
from asago_stpa.pipeline.validators import s2_checks as checks


def with_parameters(a, *names):
    return a.model_copy(update={"parameters": names})


def test_a_reply_left_without_the_field_reads_as_no_parameters():
    assert action("CA9", "E1", "E2", None, "answer customer", "R1").parameters == ()


def test_the_reply_schema_asks_for_the_field():
    from asago_stpa.pipeline.schemas.common import wire_schema
    from asago_stpa.pipeline.schemas.s2 import ControlActionOut

    assert "parameters" in wire_schema(ControlActionOut)["required"]


@pytest.mark.parametrize(
    "names",
    [(), ("reply_content",), ("commitments", "disclosures", "credential_requests")],
)
def test_a_non_tool_action_may_declare_snake_case_facets(names):
    a = with_parameters(
        action("CA9", "E1", "E2", None, "answer customer", "R1"), *names
    )
    assert checks.parameter_problems((a,)) == ()


@pytest.mark.parametrize(
    ("names", "why"),
    [
        (("Commitments",), "is not a snake_case name"),
        (("",), "is not a snake_case name"),
        (("1st",), "is not a snake_case name"),
        (("a_b", "a_b"), "it repeats a name"),
        (("a", "b", "c", "d", "e", "f"), "it names more than 5 parameters"),
    ],
)
def test_a_bad_facet_list_is_a_problem_the_model_can_fix(names, why):
    a = with_parameters(
        action("CA9", "E1", "E2", None, "answer customer", "R1"), *names
    )
    (problem,) = checks.parameter_problems((a,))
    assert problem.startswith("Control action CA9 has invalid parameters: ")
    assert why in problem


def test_five_facets_is_the_most_allowed():
    names = ("a", "b", "c", "d", "e")
    a = with_parameters(
        action("CA9", "E1", "E2", None, "answer customer", "R1"), *names
    )
    assert checks.parameter_problems((a,)) == ()


def test_a_tool_backed_action_takes_its_parameters_from_the_catalog():
    a = with_parameters(action("CA9", "E1", "E2", "TL-3", "pay_invoice", "R1"), "x")
    (problem,) = checks.parameter_problems((a,))
    assert "tool catalog supplies its parameters" in problem
    plain = action("CA9", "E1", "E2", "TL-3", "pay_invoice", "R1")
    assert checks.parameter_problems((plain,)) == ()


def test_the_build_reply_check_reports_a_bad_facet_list():
    build = good_build()
    bad = tuple(
        with_parameters(a, "Bad Name") if a.temp_id == "CA4" else a
        for a in build.control_actions
    )
    out = build.model_copy(update={"control_actions": bad})
    assert any("invalid parameters" in p for p in validators.build_text_problems(out))


def test_merged_actions_keep_the_union_of_their_facets():
    one = with_parameters(action("CA8", "E1", "E2", None, "answer customer", "R1"), "a")
    two = with_parameters(
        action("CA9", "E1", "E2", None, "answer customer", "R1"), "a", "b"
    )
    assert validators.combine_actions((one, two)).parameters == ("a", "b")


def test_the_stage_writes_declared_facets_as_params_without_a_tool_arg():
    build = good_build()
    declared = tuple(
        with_parameters(a, "commitments", "disclosures") if a.temp_id == "CA4" else a
        for a in build.control_actions
    )
    out = build.model_copy(update={"control_actions": declared})
    snap = run2(FakeAcquirer(replies(build=out))).snapshot
    by_label = {c.label: c for c in snap.control_actions}
    reply = by_label["approve payment"]
    assert [(p.name, p.tool_arg) for p in reply.params] == [
        ("commitments", None),
        ("disclosures", None),
    ]
    assert [p.name for p in by_label["pay_invoice"].params] == ["payee", "amount"]
