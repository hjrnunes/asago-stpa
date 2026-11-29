"""Tests for the portable reply schemas."""

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from reply_helpers import (
    Binding,
    Both,
    CitesRisk,
    Either,
    Kin,
    Named,
    Pair,
    Plain,
    Plan,
    Reasoned,
    Shaped,
    Tree,
    answer_of,
    flat,
    lean,
    step,
)

from asago_stpa.aliasing import AliasTable, is_handle
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.replies.schema import (
    XGRAMMAR_REJECTED,
    portable_problems,
    reply_schema,
    wire_schema,
)

URI = "https://json-schema.org/draft/2020-12/schema"
HANDLE = "^n[1-9][0-9]*$"
JUDGEMENT = tuple(spec for spec in ACTION_SPECS if spec.kind == "judgement")
NULL = {"type": "null"}
STRING_OR_NULL = {"anyOf": [{"type": "string"}, NULL]}
KINDS = ["answer", "not_applicable", "unknown", "not_assessable"]
WIRE_ORDER = ["reason", "note", "missing_input", "needs"]

# The walk below reads schema keywords only: it never looks at a property name.
MAPS = ("properties", "$defs", "dependentSchemas")
LISTS = ("anyOf", "oneOf", "allOf", "prefixItems")
SINGLE = ("items", "additionalProperties", "not", "if", "then", "else", "contains")


def nodes(node: Any) -> Iterator[dict]:
    """Every schema node under `node`, `node` included."""
    if not isinstance(node, dict):
        return
    yield node
    for key, value in node.items():
        if key in MAPS:
            for sub in value.values():
                yield from nodes(sub)
        elif key in LISTS:
            for sub in value:
                yield from nodes(sub)
        elif key in SINGLE:
            yield from nodes(value)


def is_object(branch: dict) -> bool:
    return branch.get("type") == "object" or "properties" in branch


def child_of(schema: dict, key: str = "c1") -> dict:
    return schema["properties"]["children"]["properties"][key]


def one_child(spec, aliases, restrictions=()) -> dict:
    """The reply schema of a request that holds `spec` as child `c1`."""
    return reply_schema(
        [("c1", spec)],
        aliases,
        (("c1", spec.allowed_extensions),),
        restrictions,
    )


def accepts(schema: dict, value: Any) -> bool:
    return Draft202012Validator(schema).is_valid(value)


# The judgement actions.


def test_there_are_45_judgement_specs():
    assert len(JUDGEMENT) == 45


def test_every_judgement_reply_schema_is_portable(pay_aliases):
    checked = 0
    for spec in (s for s in ACTION_SPECS if s.kind == "judgement"):
        schema = reply_schema(
            [("c1", spec)], pay_aliases, (("c1", spec.allowed_extensions),)
        )
        assert portable_problems(schema) == (), spec.name
        Draft202012Validator.check_schema(schema)
        checked += 1
    assert checked == 45


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda spec: spec.name)
def test_a_judgement_reply_schema_is_strict_and_portable(spec, pay_aliases):
    schema = one_child(spec, pay_aliases)
    assert schema["$schema"] == URI
    assert portable_problems(schema) == ()
    Draft202012Validator.check_schema(schema)
    for node in nodes(schema):
        assert not set(XGRAMMAR_REJECTED) & set(node), spec.name
        assert not ("pattern" in node and {"minLength", "maxLength"} & set(node))
        for union in ("anyOf", "oneOf"):
            objects = [b for b in node.get(union, ()) if is_object(b)]
            assert len(objects) < 2, spec.name
        assert "$ref" not in node and "$defs" not in node


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda spec: spec.name)
def test_a_judgement_child_requires_the_kind_and_the_content_fields_only(
    spec, pay_aliases
):
    child = child_of(one_child(spec, pay_aliases))
    content = set(spec.answer.content.model_fields)
    assert child["additionalProperties"] is False
    assert child["type"] == "object"
    assert len(child["required"]) == len(set(child["required"]))
    assert child["required"][0] == "kind"
    assert set(child["required"]) == content
    assert set(child["properties"]) == content | set(WIRE_ORDER)
    assert (
        set(child["properties"]) - set(child["required"]) == set(WIRE_ORDER) - content
    )


def test_some_judgement_actions_name_a_content_field_like_an_envelope_field():
    shared = {
        spec.name: set(spec.answer.content.model_fields) & set(WIRE_ORDER)
        for spec in JUDGEMENT
    }
    assert {name for name, fields in shared.items() if fields} == {
        "relate_risks_to_losses",
        "assess_constraint_enforcement",
        "assess_coordination",
        "assess_context_knowledge",
        "explain_uncited_vulnerabilities",
    }
    assert all(fields <= {"reason"} for fields in shared.values())


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda spec: spec.name)
def test_missing_context_is_offered_only_for_allowed_extensions(spec, pay_aliases):
    props = child_of(one_child(spec, pay_aliases))["properties"]
    offered = "missing_context" in props["kind"]["enum"]
    assert offered == bool(spec.allowed_extensions)
    needs = {value for value in props["needs"]["enum"] if value is not None}
    assert needs == set(spec.allowed_extensions)


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda spec: spec.name)
def test_every_reference_position_is_an_alias_enum(spec, pay_aliases):
    child = child_of(one_child(spec, pay_aliases))
    spaces = ("risk", "span", "tool", "tool_arg", "element")
    lists = [list(pay_aliases.enum(space)) for space in spaces]
    assert all(lists[:5])
    found = [
        [v for v in node["enum"] if v is not None]
        for node in nodes(child)
        if "enum" in node
    ]
    assert len([values for values in found if values in lists]) == len(
        spec.answer.references()
    )


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda spec: spec.name)
def test_a_judgement_schema_takes_a_reply_and_refuses_a_stray_kind(spec, pay_aliases):
    schema = one_child(spec, pay_aliases)
    unknown = flat(spec.answer, kind="unknown", note="not enough")
    assert accepts(schema, {"children": {"c1": unknown}})
    assert not accepts(schema, {"children": {"c1": {**unknown, "kind": "bogus"}}})
    assert not accepts(schema, {"children": {"c1": {**unknown, "extra": 1}}})
    assert not accepts(schema, {"children": {}})
    assert not accepts(schema, {"children": {"c1": unknown, "c2": unknown}})


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda spec: spec.name)
def test_a_judgement_schema_stays_portable_when_nothing_is_shown(spec, empty_aliases):
    schema = one_child(spec, empty_aliases)
    assert portable_problems(schema) == ()
    Draft202012Validator.check_schema(schema)
    unknown = flat(spec.answer, kind="unknown", note="nothing to cite")
    assert accepts(schema, {"children": {"c1": unknown}})


def test_the_registry_holds_reference_positions_of_three_namespaces():
    spaces = {ref.namespace for spec in JUDGEMENT for ref in spec.answer.references()}
    assert {"element", "span", "tool"} <= spaces


# Aliases.


def test_reply_schema_uses_aliases(one_risk_aliases):
    spec = answer_of(CitesRisk)
    child = wire_schema(spec, one_risk_aliases, ())
    text = json.dumps(child)
    assert "R1" in text and "credo-risk-026" not in text
    assert child["properties"]["risk"] == {"enum": ["R1", None]}


def test_a_real_action_cites_spans_by_alias(pay_aliases):
    spec = by_name("relate_risks_to_losses")
    schema = one_child(spec, pay_aliases)
    spans = child_of(schema)["properties"]["spans"]["anyOf"][0]["items"]
    assert spans == {"enum": list(pay_aliases.enum("span"))}
    assert spans["enum"][:2] == ["S1", "S2"]
    assert "SP-1" not in json.dumps(schema)


def test_a_real_schema_never_holds_a_canonical_risk_id(one_risk_aliases, pay_aliases):
    for aliases in (one_risk_aliases, pay_aliases):
        for spec in JUDGEMENT:
            text = json.dumps(one_child(spec, aliases))
            assert "credo-risk-026" not in text and "atlas-hallucination" not in text


def test_spans_tools_and_arguments_are_cited_by_alias(pay_aliases):
    spec = answer_of(Plan)
    text = json.dumps(wire_schema(spec, pay_aliases, ()))
    for canonical in ("SP-1", "TL-1", "TA-1"):
        assert canonical not in text
    assert "T2.a1" in text and "T3" in text
    spans = wire_schema(answer_of(CitesRisk), pay_aliases, ())["properties"]["spans"]
    items = spans["anyOf"][0]["items"]
    assert items == {"enum": list(pay_aliases.enum("span"))}
    assert "SP-1" not in json.dumps(spans) and items["enum"][0] == "S1"


# wire_schema: the flat object.


def test_a_plain_answer_has_one_flat_object(empty_aliases):
    assert wire_schema(answer_of(Plain), empty_aliases, ()) == {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": KINDS},
            "score": {"anyOf": [{"type": "integer"}, NULL]},
            "reason": STRING_OR_NULL,
            "note": STRING_OR_NULL,
            "missing_input": STRING_OR_NULL,
            "needs": {"enum": [None]},
        },
        "required": ["kind", "score"],
        "additionalProperties": False,
    }


def test_the_kind_comes_first_and_the_wire_fields_follow_the_content(pay_aliases):
    props = wire_schema(answer_of(Plan), pay_aliases, ())["properties"]
    content = ["kind", "steps", "losses", "owner", "grid", "text"]
    assert list(props) == [*content, *WIRE_ORDER]


def test_missing_context_is_a_kind_only_when_extensions_exist(empty_aliases):
    answer = answer_of(Plain)
    without = wire_schema(answer, empty_aliases, ())["properties"]
    assert without["kind"]["enum"] == KINDS
    assert without["needs"] == {"enum": [None]}
    held = wire_schema(answer, empty_aliases, ("spans", "tool_schema"))["properties"]
    assert held["kind"]["enum"] == [*KINDS, "missing_context"]
    assert held["needs"] == {"enum": ["spans", "tool_schema", None]}


def test_every_field_but_the_kind_is_nullable(pay_aliases):
    child = wire_schema(answer_of(Plan), pay_aliases, ("spans",))
    for name, schema in child["properties"].items():
        assert accepts(schema, None) == (name != "kind"), name


def test_the_content_fields_are_required_and_the_envelope_is_optional(pay_aliases):
    child = wire_schema(answer_of(Plan), pay_aliases, ("spans",))
    assert child["required"] == ["kind", "steps", "losses", "owner", "grid", "text"]
    assert list(child["properties"])[-4:] == WIRE_ORDER


@pytest.mark.parametrize("extensions", [(), ("spans",), ("spans", "tool_schema")])
def test_the_envelope_fields_are_optional_with_or_without_extensions(
    extensions, empty_aliases
):
    child = wire_schema(answer_of(Plain), empty_aliases, extensions)
    assert child["required"] == ["kind", "score"]
    assert set(WIRE_ORDER) <= set(child["properties"])
    assert not set(WIRE_ORDER) & set(child["required"])
    assert child["properties"]["needs"] == {"enum": [*extensions, None]}


def test_a_child_that_leaves_out_every_envelope_field_is_accepted(empty_aliases):
    answer = answer_of(Plain)
    child = wire_schema(answer, empty_aliases, ("spans",))
    assert accepts(child, {"kind": "answer", "score": 3})
    assert accepts(child, {"kind": "unknown", "score": None, "note": "x"})
    assert accepts(child, {"kind": "missing_context", "score": None, "needs": "spans"})
    assert accepts(child, lean(answer, kind="not_assessable", missing_input="x"))


@pytest.mark.parametrize("name", ["kind", "score"])
def test_a_child_that_leaves_out_a_required_field_is_refused(name, empty_aliases):
    child = wire_schema(answer_of(Plain), empty_aliases, ())
    ok = {"kind": "answer", "score": 3}
    assert accepts(child, ok)
    assert not accepts(child, {k: v for k, v in ok.items() if k != name})


@pytest.mark.parametrize("name", WIRE_ORDER)
def test_an_envelope_field_that_a_child_does_write_keeps_its_schema(
    name, empty_aliases
):
    child = wire_schema(answer_of(Plain), empty_aliases, ())
    ok = {"kind": "answer", "score": 3}
    assert accepts(child, {**ok, name: None})
    assert accepts(child, {**ok, name: "x"}) == (name != "needs")
    assert not accepts(child, {**ok, name: 5})


def test_every_object_forbids_extra_properties(pay_aliases):
    child = wire_schema(answer_of(Plan), pay_aliases, ())
    objects = [node for node in nodes(child) if is_object(node)]
    assert len(objects) == 2
    assert all(node["additionalProperties"] is False for node in objects)


def test_a_nested_object_lists_every_property_and_nulls_only_the_optional_ones(
    pay_aliases,
):
    props = wire_schema(answer_of(Plan), pay_aliases, ())["properties"]
    nested = props["steps"]["anyOf"][0]["items"]
    assert nested["required"] == ["action", "tool", "args", "label"]
    assert accepts(nested["properties"]["tool"], None)
    assert accepts(nested["properties"]["args"], None)
    assert accepts(nested["properties"]["label"], None)
    assert not accepts(nested["properties"]["action"], None)


def test_nested_models_are_inlined(pay_aliases):
    text = json.dumps(wire_schema(answer_of(Plan), pay_aliases, ()))
    assert "$ref" not in text and "$defs" not in text
    assert "title" not in text and "default" not in text


def test_a_reply_that_fills_the_flat_object_is_accepted(pay_aliases):
    answer = answer_of(Plan)
    child = wire_schema(answer, pay_aliases, ())
    reply = flat(
        answer,
        kind="answer",
        steps=[step(tool="T2", args=["T2.a1"])],
        losses=["L-1", "n2"],
        owner="n1",
        grid=[["X-1", "X-2"], []],
        text="mentions R1 and T1",
    )
    assert accepts(child, reply)


@pytest.mark.parametrize(
    "change",
    [
        {"steps": [step(action="CA-99")]},
        {"steps": [step(action="SP-1")]},
        {"steps": [step(action=None)]},
        {"steps": [step(tool="TL-1")]},
        {"steps": [step(tool="T9")]},
        {"steps": [step(args=["T1.a9"])]},
        {"steps": [step(args=["TA-1"])]},
        {"steps": [step(args=[None])]},
        {"steps": [{**step(), "unknown": 1}]},
        {"steps": [{"action": "CA-1"}]},
        {"steps": [{"tool": "T1", "args": [], "label": None}]},
        {"losses": ["nope"]},
        {"losses": ["n0"]},
        {"losses": ["n1x"]},
        {"owner": "R1"},
        {"grid": [["X-99"]]},
        {"kind": "missing_context"},
        {"text": 5},
    ],
)
def test_a_reply_that_cites_outside_the_request_is_refused(change, pay_aliases):
    answer = answer_of(Plan)
    child = wire_schema(answer, pay_aliases, ())
    ok = flat(answer, kind="answer", steps=[], losses=[], grid=[], text="")
    assert accepts(child, ok)
    assert not accepts(child, {**ok, **change})


def test_a_reply_with_a_missing_content_property_is_refused(pay_aliases):
    answer = answer_of(Plan)
    child = wire_schema(answer, pay_aliases, ())
    ok = flat(answer, kind="unknown", note="x")
    assert accepts(child, ok)
    for name in ok:
        without = {k: v for k, v in ok.items() if k != name}
        assert accepts(child, without) == (name in WIRE_ORDER), name


# wire_schema: reference fields.


def test_a_reference_field_is_an_enum_of_its_aliases(pay_aliases):
    props = wire_schema(answer_of(Plan), pay_aliases, ())["properties"]
    elements = list(pay_aliases.enum("element"))
    assert props["steps"] == {
        "anyOf": [
            {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {"enum": elements},
                        "tool": {"enum": [*pay_aliases.enum("tool"), None]},
                        "args": {
                            "anyOf": [
                                {
                                    "type": "array",
                                    "items": {
                                        "enum": list(pay_aliases.enum("tool_arg"))
                                    },
                                },
                                NULL,
                            ]
                        },
                        "label": STRING_OR_NULL,
                    },
                    "required": ["action", "tool", "args", "label"],
                    "additionalProperties": False,
                },
            },
            NULL,
        ]
    }
    assert props["grid"] == {
        "anyOf": [
            {
                "type": "array",
                "items": {"type": "array", "items": {"enum": elements}},
            },
            NULL,
        ]
    }


def test_a_handle_field_adds_the_handle_pattern_to_the_alias_enum(pay_aliases):
    props = wire_schema(answer_of(Plan), pay_aliases, ())["properties"]
    elements = list(pay_aliases.enum("element"))
    handle = {"type": "string", "pattern": HANDLE}
    assert props["losses"] == {
        "anyOf": [
            {"type": "array", "items": {"anyOf": [{"enum": elements}, handle]}},
            NULL,
        ]
    }
    assert props["owner"] == {"anyOf": [{"enum": elements}, handle, NULL]}


def test_the_handle_pattern_never_sits_beside_a_length(pay_aliases, empty_aliases):
    for aliases in (pay_aliases, empty_aliases):
        for spec in JUDGEMENT:
            for node in nodes(one_child(spec, aliases)):
                if node.get("pattern") == HANDLE:
                    assert not {"minLength", "maxLength"} & set(node), spec.name


def test_an_empty_namespace_is_an_enum_of_null(empty_aliases):
    props = wire_schema(answer_of(Plan), empty_aliases, ())["properties"]
    handle = {"type": "string", "pattern": HANDLE}
    steps = props["steps"]["anyOf"][0]["items"]["properties"]
    assert steps["action"] == {"enum": [None]}
    assert steps["tool"] == {"enum": [None]}
    assert steps["args"] == {
        "anyOf": [{"type": "array", "items": {"enum": [None]}}, NULL]
    }
    assert props["losses"]["anyOf"][0]["items"] == handle
    assert props["owner"] == {"anyOf": [handle, NULL]}
    assert props["grid"]["anyOf"][0]["items"]["items"] == {"enum": [None]}


def test_a_schema_over_empty_namespaces_is_valid_and_portable(empty_aliases):
    answer = answer_of(Plan)
    child = wire_schema(answer, empty_aliases, ())
    Draft202012Validator.check_schema(child)
    assert portable_problems(child) == ()
    ok = flat(answer, kind="answer", steps=[], losses=["n1"], owner="n2", grid=[])
    assert accepts(child, ok)
    assert not accepts(child, {**ok, "losses": ["L-1"]})
    assert not accepts(child, {**ok, "steps": [{"action": "CA-1"}]})


def test_a_field_the_content_names_like_a_wire_field_keeps_its_own_schema(
    empty_aliases,
):
    props = wire_schema(answer_of(Reasoned), empty_aliases, ())["properties"]
    assert list(props) == ["kind", "reason", "score", "note", "missing_input", "needs"]
    assert props["reason"] == {"anyOf": [{"type": "string", "minLength": 1}, NULL]}
    assert props["note"] == STRING_OR_NULL


def test_a_field_the_content_names_like_a_wire_field_stays_required(empty_aliases):
    child = wire_schema(answer_of(Reasoned), empty_aliases, ())
    assert child["required"] == ["kind", "reason", "score"]
    assert accepts(child, {"kind": "answer", "reason": "x", "score": 1})
    assert not accepts(child, {"kind": "answer", "score": 1})
    assert portable_problems(child) == ()
    Draft202012Validator.check_schema(child)


def test_a_restricted_shared_field_stays_required(empty_aliases):
    child = wire_schema(answer_of(Reasoned), empty_aliases, (), (("reason", ("a",)),))
    assert child["required"] == ["kind", "reason", "score"]


# wire_schema: portable keywords.


def test_keywords_an_endpoint_rejects_are_removed(empty_aliases):
    props = wire_schema(answer_of(Shaped), empty_aliases, ())["properties"]
    assert props["tags"] == {
        "anyOf": [{"type": "array", "items": {"type": "string"}}, NULL]
    }
    assert props["day"] == STRING_OR_NULL
    assert props["code"] == {"anyOf": [{"type": "string", "pattern": "^[a-z]+$"}, NULL]}
    assert props["limited"] == {
        "anyOf": [{"type": "string", "pattern": "^[0-9]+$"}, NULL]
    }


def test_a_property_named_like_a_keyword_is_kept(empty_aliases):
    child = wire_schema(answer_of(Shaped), empty_aliases, ())
    assert {"title", "format"} <= set(child["properties"])
    assert child["properties"]["title"] == STRING_OR_NULL
    assert portable_problems(child) == ()


def test_a_model_with_no_portable_schema_is_refused(empty_aliases):
    with pytest.raises(ValueError) as error:
        wire_schema(answer_of(Either), empty_aliases, ())
    assert str(error.value) == (
        "Either has no portable reply schema: /properties/choice/anyOf"
    )


def test_a_recursive_model_is_refused(empty_aliases):
    with pytest.raises(ValueError) as error:
        wire_schema(answer_of(Tree), empty_aliases, ())
    assert str(error.value) == "Node refers to itself, so it has no flat reply schema"


def test_a_fixed_length_tuple_of_references_is_refused(pay_aliases):
    with pytest.raises(ValueError) as error:
        wire_schema(answer_of(Pair), pay_aliases, ())
    assert str(error.value) == "pair[0] is a fixed position, which a reply cannot cite"


def test_one_field_of_two_namespaces_is_refused(pay_aliases):
    with pytest.raises(ValueError) as error:
        wire_schema(answer_of(Both), pay_aliases, ())
    assert str(error.value) == "where holds ids of two namespaces: span, tool"


def test_two_prefixes_of_one_namespace_make_one_element_field(pay_aliases):
    props = wire_schema(answer_of(Kin), pay_aliases, ())["properties"]
    assert props["who"] == {"enum": [*pay_aliases.enum("element"), None]}


def test_the_handle_pattern_matches_the_handle_test():
    pattern = Named.model_json_schema()["properties"]["handle"]["pattern"]
    assert pattern == HANDLE
    for text in ("n1", "n9", "n10", "n0", "n", "N1", "n01", "n1a", "", "x1"):
        assert bool(re.fullmatch(HANDLE, text)) == is_handle(text), text


# wire_schema: restrictions.


def test_a_restriction_replaces_the_field_with_an_enum_and_null(pay_aliases):
    answer = answer_of(Binding)
    allowed = ("T1", "T2", "none_bound", "unknown")
    child = wire_schema(answer, pay_aliases, (), (("binding", allowed),))
    assert child["properties"]["binding"] == {"enum": [*allowed, None]}
    assert (
        child["properties"]["spans"]
        == wire_schema(answer, pay_aliases, ())["properties"]["spans"]
    )
    assert child["required"] == ["kind", "binding", "summary", "spans"]


def test_a_restricted_field_takes_only_its_values_and_null(pay_aliases):
    answer = answer_of(Binding)
    child = wire_schema(answer, pay_aliases, (), (("binding", ("T1", "none_bound")),))
    ok = flat(answer, kind="answer", binding="T1", spans=[])
    assert accepts(child, ok)
    assert accepts(child, {**ok, "binding": "none_bound"})
    assert accepts(child, {**ok, "binding": None})
    assert not accepts(child, {**ok, "binding": "T2"})
    assert not accepts(child, {**ok, "binding": "unknown"})


def test_a_restriction_without_values_leaves_only_null(pay_aliases):
    child = wire_schema(answer_of(Binding), pay_aliases, (), (("binding", ()),))
    assert child["properties"]["binding"] == {"enum": [None]}
    Draft202012Validator.check_schema(child)


def test_a_restriction_can_name_a_field_the_wire_format_shares(empty_aliases):
    child = wire_schema(answer_of(Reasoned), empty_aliases, (), (("reason", ("a",)),))
    assert child["properties"]["reason"] == {"enum": ["a", None]}


@pytest.mark.parametrize("name", ["kind", "nope", "note", "needs"])
def test_a_restriction_must_name_a_field_of_the_content(name, pay_aliases):
    with pytest.raises(ValueError) as error:
        wire_schema(answer_of(Binding), pay_aliases, (), ((name, ("a",)),))
    assert (
        str(error.value)
        == f"{name} is not a field of Binding that a restriction can narrow"
    )


def test_without_restrictions_the_field_stays_free(pay_aliases):
    child = wire_schema(answer_of(Binding), pay_aliases, ())
    assert child["properties"]["binding"] == STRING_OR_NULL
    assert wire_schema(answer_of(Binding), pay_aliases, (), ()) == child


# reply_schema.


def test_a_reply_schema_holds_one_strict_object_per_child(pay_aliases):
    first, second = by_name("define_scope"), by_name("identify_stakeholders")
    schema = reply_schema([("c1", first), ("c2", second)], pay_aliases, ())
    assert list(schema) == [
        "$schema",
        "type",
        "properties",
        "required",
        "additionalProperties",
    ]
    assert schema["$schema"] == URI and schema["type"] == "object"
    assert schema["required"] == ["children"]
    assert schema["additionalProperties"] is False
    assert list(schema["properties"]) == ["children"]
    children = schema["properties"]["children"]
    assert children["type"] == "object"
    assert children["required"] == ["c1", "c2"]
    assert children["additionalProperties"] is False
    assert list(children["properties"]) == ["c1", "c2"]
    assert children["properties"]["c1"] == wire_schema(
        first.answer, pay_aliases, (), not_applicable=False
    )
    assert children["properties"]["c2"] == wire_schema(
        second.answer, pay_aliases, (), not_applicable=False
    )


def test_a_reply_schema_is_plain_json(pay_aliases):
    schema = reply_schema([("c1", by_name("define_scope"))], pay_aliases, ())
    assert json.loads(json.dumps(schema)) == schema


def test_extensions_are_kept_per_child(pay_aliases):
    spec = by_name("identify_stakeholders")
    schema = reply_schema(
        [("c1", spec), ("c2", spec)], pay_aliases, (("c2", ("spans", "risk_cards")),)
    )
    first, second = child_of(schema, "c1"), child_of(schema, "c2")
    assert "missing_context" not in first["properties"]["kind"]["enum"]
    assert second["properties"]["kind"]["enum"] == [
        *(k for k in KINDS if k != "not_applicable"),
        "missing_context",
    ]
    assert second["properties"]["needs"] == {"enum": ["spans", "risk_cards", None]}


def test_restrictions_narrow_only_the_child_they_name(pay_aliases):
    spec = by_name("trace_control_paths")
    other = by_name("define_scope")
    allowed = ("TL-1", "none_bound")
    schema = reply_schema(
        [("c1", spec), ("c2", spec), ("c3", other)],
        pay_aliases,
        (),
        (("c1", (("binding", allowed),)),),
    )
    narrowed = child_of(schema, "c1")["properties"]["binding"]
    assert narrowed == {"enum": [*allowed, None]}
    assert child_of(schema, "c2")["properties"]["binding"] == STRING_OR_NULL
    assert child_of(schema, "c3") == wire_schema(
        other.answer, pay_aliases, (), not_applicable=False
    )
    assert (
        child_of(schema, "c1")["properties"]["spans"]
        == (child_of(schema, "c2")["properties"]["spans"])
    )


def test_a_reply_schema_takes_three_or_four_arguments(pay_aliases):
    spec = by_name("trace_control_paths")
    three = reply_schema([("c1", spec)], pay_aliases, (("c1", ()),))
    four = reply_schema([("c1", spec)], pay_aliases, (("c1", ()),), ())
    assert three == four


def test_a_reply_schema_never_calls_the_choices_hook(pay_aliases):
    def refuse(snapshot, subject):
        raise AssertionError("reply_schema must not ask for choices")

    spec = by_name("trace_control_paths")
    assert spec.choices is not None
    hooked = spec.model_copy(update={"choices": refuse})
    schema = reply_schema([("c1", hooked)], pay_aliases, (("c1", ()),))
    assert child_of(schema)["properties"]["binding"] == STRING_OR_NULL


def test_a_deterministic_action_has_no_reply_schema(pay_aliases):
    spec = by_name("segment_sources")
    with pytest.raises(ValueError) as error:
        reply_schema([("c1", spec)], pay_aliases, ())
    assert (
        str(error.value) == "segment_sources is deterministic and has no reply schema"
    )


def test_a_key_that_names_no_child_changes_nothing(pay_aliases):
    spec = by_name("trace_control_paths")
    plain = reply_schema([("c1", spec)], pay_aliases, ())
    stray = reply_schema(
        [("c1", spec)],
        pay_aliases,
        (("c9", ("spans",)),),
        (("c9", (("binding", ("T1",)),)),),
    )
    assert stray == plain


# The keywords an endpoint rejects.


def test_the_rejected_keywords_are_the_ones_the_endpoints_refuse():
    assert XGRAMMAR_REJECTED == (
        "uniqueItems",
        "contains",
        "minContains",
        "maxContains",
        "format",
        "multipleOf",
        "minProperties",
        "maxProperties",
        "propertyNames",
        "patternProperties",
    )


def test_a_portable_schema_has_no_problem():
    schema = {
        "type": "object",
        "properties": {
            "a": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "b": {"anyOf": [{"type": "object", "properties": {}}, {"type": "null"}]},
            "c": {"type": "string", "pattern": "^x$"},
            "d": {"type": "string", "minLength": 1, "maxLength": 3},
        },
    }
    assert portable_problems(schema) == ()
    assert portable_problems({}) == ()


def test_three_problems_give_three_pointers():
    schema = {
        "type": "object",
        "properties": {
            "choice": {
                "anyOf": [
                    {"type": "object", "properties": {"a": {"type": "string"}}},
                    {"type": "object", "properties": {"b": {"type": "string"}}},
                ]
            },
            "tags": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
            "code": {"type": "string", "pattern": "^a$", "minLength": 1},
        },
    }
    assert portable_problems(schema) == (
        "/properties/choice/anyOf",
        "/properties/tags/uniqueItems",
        "/properties/code/pattern",
    )


@pytest.mark.parametrize("keyword", XGRAMMAR_REJECTED)
def test_each_rejected_keyword_is_reported(keyword):
    schema = {"properties": {"x": {"type": "string", keyword: 1}}}
    assert portable_problems(schema) == (f"/properties/x/{keyword}",)


@pytest.mark.parametrize("length", ["minLength", "maxLength"])
def test_a_pattern_beside_either_length_is_reported(length):
    schema = {"type": "string", "pattern": "^a$", length: 2}
    assert portable_problems(schema) == ("/pattern",)


def test_a_union_of_two_objects_is_reported_under_either_keyword():
    branches = [{"type": "object"}, {"properties": {"x": {}}}]
    assert portable_problems({"oneOf": branches}) == ("/oneOf",)
    assert portable_problems({"anyOf": branches}) == ("/anyOf",)
    assert portable_problems({"anyOf": branches[:1] + [{"type": "string"}]}) == ()
    assert portable_problems({"allOf": branches}) == ()
    assert portable_problems({"anyOf": [{"type": ["object", "null"]}] * 2}) == (
        "/anyOf",
    )


def test_a_branch_that_is_no_schema_counts_as_no_object():
    objects = [{"type": "object"}, {"type": "object"}]
    assert portable_problems({"anyOf": [True, *objects]}) == ("/anyOf",)
    assert portable_problems({"anyOf": [True, objects[0]]}) == ()
    assert portable_problems({"anyOf": "not a list"}) == ()
    assert portable_problems({"anyOf": [{"type": "string"}] * 2}) == ()


def test_a_union_of_referenced_objects_is_reported():
    schema = {
        "$defs": {
            "A": {"type": "object"},
            "B": {"properties": {}},
            "S": {"type": "string"},
        },
        "properties": {
            "both": {"anyOf": [{"$ref": "#/$defs/A"}, {"$ref": "#/$defs/B"}]},
            "mixed": {"anyOf": [{"$ref": "#/$defs/A"}, {"$ref": "#/$defs/S"}]},
            "lost": {"anyOf": [{"$ref": "#/$defs/Z"}, {"$ref": "#/$defs/A"}]},
            "remote": {"anyOf": [{"$ref": "other.json"}, {"$ref": "#/$defs/A"}]},
        },
    }
    assert portable_problems(schema) == ("/properties/both/anyOf",)


def test_problems_are_found_at_any_depth():
    union = {"anyOf": [{"type": "object"}, {"type": "object"}]}
    schema = {
        "$defs": {"D": {"format": "date"}},
        "properties": {"a": {"items": {"properties": {"b": union}}}},
        "allOf": [{"minProperties": 1}],
        "anyOf": [{"propertyNames": {}}, {"type": "null"}],
        "prefixItems": [{"contains": {}}],
        "additionalProperties": {"multipleOf": 2},
        "not": {"uniqueItems": True},
        "if": {"maxProperties": 1},
        "then": {"minContains": 1},
        "else": {"maxContains": 1},
        "dependentSchemas": {"k": {"patternProperties": {}}},
    }
    assert portable_problems(schema) == (
        "/$defs/D/format",
        "/properties/a/items/properties/b/anyOf",
        "/allOf/0/minProperties",
        "/anyOf/0/propertyNames",
        "/prefixItems/0/contains",
        "/additionalProperties/multipleOf",
        "/not/uniqueItems",
        "/if/maxProperties",
        "/then/minContains",
        "/else/maxContains",
        "/dependentSchemas/k/patternProperties",
    )


def test_a_keyword_in_a_value_or_a_name_is_not_a_problem():
    schema = {
        "properties": {
            "uniqueItems": {"type": "string"},
            "format": {"enum": ["format", "uniqueItems"]},
            "pattern": {"const": "minLength"},
        },
        "required": ["format"],
        "default": {"uniqueItems": True},
        "enum": [{"format": "x"}],
        "examples": [{"anyOf": [{"type": "object"}, {"type": "object"}]}],
    }
    assert portable_problems(schema) == ()


def test_a_pointer_escapes_slashes_and_tildes():
    schema = {
        "properties": {
            "a/b": {"uniqueItems": True},
            "c~d": {"format": "x"},
            "e~/f": {"multipleOf": 1},
        }
    }
    assert portable_problems(schema) == (
        "/properties/a~1b/uniqueItems",
        "/properties/c~0d/format",
        "/properties/e~0~1f/multipleOf",
    )


def test_problems_come_in_document_order():
    schema = {
        "properties": {"z": {"format": "x"}, "a": {"multipleOf": 1}},
        "uniqueItems": True,
    }
    assert portable_problems(schema) == (
        "/uniqueItems",
        "/properties/z/format",
        "/properties/a/multipleOf",
    )


def test_a_boolean_subschema_is_not_a_problem():
    schema = {"additionalProperties": False, "items": True, "not": False}
    assert portable_problems(schema) == ()


def test_a_raw_model_schema_with_a_union_is_reported():
    assert portable_problems(Either.model_json_schema()) == (
        "/properties/choice/anyOf",
    )


def test_a_stray_keyword_added_to_a_portable_schema_is_reported(pay_aliases):
    for spec in JUDGEMENT:
        schema = one_child(spec, pay_aliases)
        assert portable_problems(schema) == ()
        bad = {**schema, "uniqueItems": True}
        assert portable_problems(bad) == ("/uniqueItems",)


def test_the_raw_model_schemas_are_not_portable_but_the_reply_schemas_are():
    raw = [spec.answer.content.model_json_schema() for spec in JUDGEMENT]
    assert sum(1 for schema in raw if portable_problems(schema)) > 0


def test_a_table_for_a_missing_namespace_gives_the_null_enum(pay_aliases):
    table = AliasTable(
        entries=tuple(e for e in pay_aliases.entries if e.namespace != "span")
    )
    child = wire_schema(answer_of(Binding), table, ())
    assert child["properties"]["spans"]["anyOf"][0]["items"] == {"enum": [None]}
