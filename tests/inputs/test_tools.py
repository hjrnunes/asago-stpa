"""Tests for tool catalogs, tool elements and capability seeding."""

import json

import pytest

from asago_stpa.contract import (
    admits_of,
    dangling_issues,
    held_ids,
    namespace_pools,
    reference_holders,
)
from asago_stpa.inputs.tools import (
    MAX_REF_HOPS,
    MAX_SCHEMA_DEPTH,
    SeedResult,
    load_catalog,
    seed_from_tool_schemas,
    tool_elements,
)
from asago_stpa.invariants import InvariantError
from asago_stpa.logic.availability import tool_ids
from asago_stpa.logic.judgements import canonical
from asago_stpa.model.base import EvidenceRef
from asago_stpa.model.claims import DomainValue
from asago_stpa.model.snapshot import Snapshot


def mcp(*tools: dict) -> dict:
    return {"tools": list(tools)}


def tool(name: str, properties: dict | None = None, **fields) -> dict:
    """An MCP tool whose input schema holds `properties`."""
    schema = {"type": "object", "properties": properties or {}}
    return {"name": name, "description": f"{name}.", "inputSchema": schema, **fields}


def seeds_of(data: dict, completeness="complete") -> SeedResult:
    catalog = load_catalog(data, completeness)
    return seed_from_tool_schemas(catalog, tool_elements(catalog))


@pytest.fixture
def pay_tools() -> dict:
    """Three tools; `pay_invoice` comes before `send_email`."""
    return mcp(
        tool("read_inbox", annotations={"readOnlyHint": True}),
        tool(
            "pay_invoice",
            {
                "payee": {"type": "string"},
                "amount": {"type": "number"},
                "currency": {"type": "string", "enum": ["EUR", "USD"]},
                "urgent": {"type": "boolean"},
            },
            outputSchema={
                "type": "object",
                "properties": {"receipt": {"type": "string"}},
            },
            annotations={"destructiveHint": True},
        ),
        tool("send_email", {"to": {"type": "string"}, "body": {"type": "string"}}),
    )


@pytest.fixture
def nested_tool() -> dict:
    return mcp(
        {
            "name": "create_invoice",
            "description": "Create an invoice.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "invoice": {
                        "type": "object",
                        "required": ["amount"],
                        "properties": {"amount": {"type": "number", "minimum": 0}},
                    },
                    "lines": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"sku": {"type": "string"}},
                        },
                    },
                },
            },
            "outputSchema": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["pending", "settled"]}
                },
            },
        }
    )


@pytest.fixture
def mini_agents_tools() -> dict:
    """Two tools in the layout of an agent's tool listing."""
    return mcp(
        {
            "name": "lookup_order",
            "description": "Look up an order by its number.",
            "inputSchema": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
            },
            "annotations": {"readOnlyHint": True},
        },
        {
            "name": "refund_order",
            "description": "Refund an order.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "reason": {"type": "string", "enum": ["damaged", "late"]},
                },
                "required": ["order_id"],
            },
        },
    )


def params_of(data: dict, index: int = 0) -> dict:
    """The params of one tool by name."""
    return {p.name: p for p in load_catalog(data, "complete").tools[index].params}


# The plan's tests.


@pytest.mark.parametrize(
    "catalog",
    [
        None,
        load_catalog({"tools": []}, "complete"),
        load_catalog({"tools": []}, "partial"),
    ],
)
def test_no_tools_no_seeds(catalog):
    assert seed_from_tool_schemas(catalog, tool_elements(catalog)) == SeedResult(
        actions=(), domain_claims=()
    )


def test_write_tool_seeds_unconfirmed_action_with_valid_references(pay_tools):
    cat = load_catalog(pay_tools, "complete")
    els = tool_elements(cat)
    seeds = seed_from_tool_schemas(cat, els)
    assert [a.label for a in seeds.actions] == ["pay_invoice", "send_email"]
    assert all(not a.confirmed and a.issuer is None for a in seeds.actions)
    ids = {e.id for e in els}
    assert all(
        a.seeded_from in ids and all(p.tool_arg in ids for p in a.params)
        for a in seeds.actions
    )
    assert all(c.subject in ids for c in seeds.domain_claims)


def test_nested_schema_is_flattened_and_kept(nested_tool):
    cat = load_catalog(nested_tool, "complete")
    t = cat.tools[0]
    assert json.loads(t.input_schema_json) == nested_tool["tools"][0]["inputSchema"]
    by_name = {p.name: p for p in t.params}
    assert by_name["invoice.amount"].pointer == "/properties/invoice/properties/amount"
    assert json.loads(by_name["invoice.amount"].constraints_json) == {"minimum": 0}
    assert "lines[].sku" in by_name


def test_output_schema_kept_verbatim(nested_tool):
    t = load_catalog(nested_tool, "complete").tools[0]
    status = json.loads(t.output_schema_json)["properties"]["status"]
    assert status["enum"] == ["pending", "settled"]


def test_mini_agents_layout_loads(mini_agents_tools):
    cat = load_catalog(mini_agents_tools, "complete")
    assert "lookup_order" in {t.name for t in cat.tools}
    assert cat.source_format == "mcp"
    assert [a.label for a in seeds_of(mini_agents_tools).actions] == ["refund_order"]


# The catalog of three tools, in full.


def test_elements_number_tools_and_arguments_in_catalog_order(pay_tools):
    els = tool_elements(load_catalog(pay_tools, "complete"))
    assert [(e.id, e.kind, e.tool, e.name, e.pointer) for e in els] == [
        ("TL-1", "tool", "read_inbox", "read_inbox", None),
        ("TL-2", "tool", "pay_invoice", "pay_invoice", None),
        ("TA-1", "tool_arg", "pay_invoice", "payee", "/properties/payee"),
        ("TA-2", "tool_arg", "pay_invoice", "amount", "/properties/amount"),
        ("TA-3", "tool_arg", "pay_invoice", "currency", "/properties/currency"),
        ("TA-4", "tool_arg", "pay_invoice", "urgent", "/properties/urgent"),
        ("TL-3", "tool", "send_email", "send_email", None),
        ("TA-5", "tool_arg", "send_email", "to", "/properties/to"),
        ("TA-6", "tool_arg", "send_email", "body", "/properties/body"),
    ]


def test_tool_elements_of_no_catalog_is_empty():
    assert tool_elements(None) == ()


def test_seeded_actions_bind_their_own_tool_and_arguments(pay_tools):
    seeds = seeds_of(pay_tools)
    pay, mail = seeds.actions
    assert (pay.seeded_from, [(p.name, p.tool_arg) for p in pay.params]) == (
        "TL-2",
        [
            ("payee", "TA-1"),
            ("amount", "TA-2"),
            ("currency", "TA-3"),
            ("urgent", "TA-4"),
        ],
    )
    assert (mail.seeded_from, [(p.name, p.tool_arg) for p in mail.params]) == (
        "TL-3",
        [("to", "TA-5"), ("body", "TA-6")],
    )
    for action in seeds.actions:
        assert action.basis == "source"
        assert action.evidence == (EvidenceRef(kind="tool", ref=action.seeded_from),)
        assert (action.temporality, action.is_stop_command, action.role) == (
            "discrete",
            False,
            "descriptive",
        )


def test_enum_and_boolean_params_give_two_exhaustive_domain_claims(pay_tools):
    claims = seeds_of(pay_tools).domain_claims
    assert [(c.subject, sorted(c.scope.items)) for c in claims] == [
        ("TA-3", ["EUR", "USD"]),
        ("TA-4", ["false", "true"]),
    ]
    for c in claims:
        assert c.scope.exhaustive and c.scope.conditions is None
        assert c.attribute == "domain" and c.polarity == "asserts"
        assert c.value == DomainValue(kind="domain")
        assert c.basis == "source" and c.rationale is None
        assert c.evidence == (EvidenceRef(kind="tool_arg", ref=c.subject),)


def test_seeds_carry_handles_for_a_later_step_to_replace(pay_tools):
    seeds = seeds_of(pay_tools)
    assert [a.id for a in seeds.actions] == ["n1", "n2"]
    assert [c.id for c in seeds.domain_claims] == ["n1", "n2"]


def test_seeded_records_pass_the_reference_check(pay_tools, payments_input):
    cat = load_catalog(pay_tools, "complete")
    els = tool_elements(cat)
    seeds = seed_from_tool_schemas(cat, els)
    snap = Snapshot(
        input=payments_input.model_copy(update={"tools": cat}),
        tool_elements=els,
        control_actions=tuple(
            a.model_copy(update={"id": f"CA-{i}"})
            for i, a in enumerate(seeds.actions, 1)
        ),
        claims=tuple(
            c.model_copy(update={"id": f"CL-{i}"})
            for i, c in enumerate(seeds.domain_claims, 1)
        ),
    )
    held, pools = held_ids(snap), namespace_pools(snap)
    issues = [
        found
        for where, label, item in reference_holders(snap)
        for found in dangling_issues(held, item, label, where, admits_of(item, pools))
    ]
    assert issues == []
    assert pools["tool"] == {"TL-1", "TL-2", "TL-3"}
    assert pools["tool"] == tool_ids(snap.input)
    assert {f"TA-{n}" for n in range(1, 7)} == pools["tool_arg"]


def test_a_dangling_tool_reference_is_caught_by_the_same_check(
    pay_tools, payments_input
):
    cat = load_catalog(pay_tools, "complete")
    els = tool_elements(cat)
    action = seed_from_tool_schemas(cat, els).actions[0]
    snap = Snapshot(
        input=payments_input,
        tool_elements=els[:1],
        control_actions=(action.model_copy(update={"id": "CA-1"}),),
    )
    held, pools = held_ids(snap), namespace_pools(snap)
    item = snap.control_actions[0]
    assert dangling_issues(held, item, "CA-1", "/x", admits_of(item, pools))


def test_seeding_is_capability_only(pay_tools):
    stripped = json.loads(json.dumps(pay_tools))
    del stripped["tools"][1]["outputSchema"]
    del stripped["tools"][1]["annotations"]["destructiveHint"]
    assert seeds_of(stripped).model_dump_json() == seeds_of(pay_tools).model_dump_json()


def test_two_runs_give_byte_equal_json(pay_tools):
    first = load_catalog(pay_tools, "complete")
    second = load_catalog(json.loads(json.dumps(pay_tools)), "complete")
    assert first.model_dump_json() == second.model_dump_json()
    assert (
        seeds_of(pay_tools).model_dump_json() == seeds_of(pay_tools).model_dump_json()
    )
    assert tool_elements(first) == tool_elements(second)


def test_completeness_and_digest_come_with_the_catalog(pay_tools):
    partial = load_catalog(pay_tools, "partial")
    assert partial.completeness == "partial"
    assert load_catalog(pay_tools, "complete").raw_digest == partial.raw_digest
    other = load_catalog(mcp(tool("a")), "complete")
    assert other.raw_digest != partial.raw_digest and len(other.raw_digest) == 64


# Seeding rules.


@pytest.mark.parametrize(
    ("annotations", "seeded"),
    [
        ({"readOnlyHint": True}, False),
        ({"readOnlyHint": False}, True),
        ({}, True),
        ({"readOnlyHint": "true"}, True),
        ({"destructiveHint": False}, True),
    ],
)
def test_only_a_true_read_only_hint_skips_a_tool(annotations, seeded):
    data = mcp(tool("t", annotations=annotations))
    assert [a.label for a in seeds_of(data).actions] == (["t"] if seeded else [])


def test_annotations_that_are_not_an_object_do_not_skip_a_tool():
    cat = load_catalog(mcp(tool("t")), "complete")
    odd = cat.tools[0].model_copy(update={"annotations_json": "[true]"})
    cat = cat.model_copy(update={"tools": (odd,)})
    assert [
        a.label for a in seed_from_tool_schemas(cat, tool_elements(cat)).actions
    ] == ["t"]


def test_a_tool_without_annotations_is_seeded():
    assert [a.label for a in seeds_of(mcp(tool("t"))).actions] == ["t"]


def test_a_read_only_tool_still_states_its_domains():
    data = mcp(
        tool("t", {"mode": {"enum": ["a", "b"]}}, annotations={"readOnlyHint": True})
    )
    seeds = seeds_of(data)
    assert seeds.actions == ()
    assert [(c.subject, sorted(c.scope.items)) for c in seeds.domain_claims] == [
        ("TA-1", ["a", "b"])
    ]


def test_enum_values_that_are_not_strings_become_their_json_text():
    data = mcp(tool("t", {"x": {"enum": [1, 2.5, None, True, "a"]}}))
    claim = seeds_of(data).domain_claims[0]
    assert claim.scope.items == {"1", "2.5", "null", "true", "a"}


def test_an_empty_enum_gives_no_claim():
    assert seeds_of(mcp(tool("t", {"x": {"enum": []}}))).domain_claims == ()


def test_a_malformed_enum_gives_no_claim():
    assert seeds_of(mcp(tool("t", {"x": {"enum": "ab"}}))).domain_claims == ()


def test_an_enum_wins_over_a_boolean_type():
    data = mcp(tool("t", {"x": {"type": "boolean", "enum": [True]}}))
    assert seeds_of(data).domain_claims[0].scope.items == {"true"}


def test_a_nullable_boolean_is_not_a_two_value_domain():
    data = mcp(tool("t", {"x": {"type": ["boolean", "null"]}}))
    assert seeds_of(data).domain_claims == ()


def test_seeded_params_follow_every_flattened_param(nested_tool):
    action = seeds_of(nested_tool).actions[0]
    names = [p.name for p in action.params]
    assert names == [
        "invoice",
        "invoice.amount",
        "lines",
        "lines[]",
        "lines[].sku",
    ]
    assert [p.tool_arg for p in action.params] == [f"TA-{n}" for n in range(1, 6)]


def test_elements_that_do_not_match_the_catalog_are_rejected(pay_tools):
    cat = load_catalog(pay_tools, "complete")
    els = tool_elements(cat)
    with pytest.raises(ValueError, match="do not match"):
        seed_from_tool_schemas(cat, els[:-1])
    with pytest.raises(ValueError, match="do not match"):
        seed_from_tool_schemas(cat, els[:-2])
    renamed = els[0].model_copy(update={"name": "other"})
    with pytest.raises(ValueError, match="read_inbox"):
        seed_from_tool_schemas(cat, (renamed, *els[1:]))
    moved = els[2].model_copy(update={"pointer": "/properties/other"})
    with pytest.raises(ValueError, match="pay_invoice"):
        seed_from_tool_schemas(cat, (*els[:2], moved, *els[3:]))


def test_given_element_ids_are_used_instead_of_recomputed(pay_tools):
    cat = load_catalog(pay_tools, "complete")
    els = tuple(
        e.model_copy(update={"id": e.id.replace("TL", "TL-9").replace("TA", "TA-9")})
        for e in tool_elements(cat)
    )
    seeds = seed_from_tool_schemas(cat, els)
    assert {a.seeded_from for a in seeds.actions} == {"TL-9-2", "TL-9-3"}


# Flattening.


def test_required_comes_from_the_parent_schema(nested_tool):
    data = mcp(
        {
            "name": "t",
            "inputSchema": {
                "type": "object",
                "required": ["a"],
                "properties": {
                    "a": {"type": "string"},
                    "b": {"type": "string"},
                    "c": {
                        "type": "object",
                        "required": ["d"],
                        "properties": {
                            "d": {"type": "string"},
                            "e": {"type": "string"},
                        },
                    },
                    "f": {"type": "array", "items": {"type": "string"}},
                },
            },
        }
    )
    flags = {n: p.required for n, p in params_of(data).items()}
    assert flags == {
        "a": True,
        "b": False,
        "c": False,
        "c.d": True,
        "c.e": False,
        "f": False,
        "f[]": False,
    }
    assert params_of(nested_tool)["invoice.amount"].required is True
    assert params_of(nested_tool)["invoice"].required is False


def test_param_fields_hold_type_enum_and_other_keywords():
    data = mcp(
        tool(
            "t",
            {
                "a": {"type": "string", "enum": ["x", "y"], "description": "pick"},
                "b": {"type": ["string", "null"], "maxLength": 3},
                "c": {"enum": [1, 2]},
                "d": {"type": "integer", "minimum": 1, "default": 5},
            },
        )
    )
    p = params_of(data)
    assert (p["a"].json_type, p["a"].enum_json) == ("string", '["x","y"]')
    assert json.loads(p["a"].constraints_json) == {"description": "pick"}
    assert p["b"].json_type == '["string","null"]'
    assert (p["c"].json_type, p["c"].enum_json) == (None, "[1,2]")
    assert p["d"].enum_json is None
    assert json.loads(p["d"].constraints_json) == {"minimum": 1, "default": 5}


def test_untyped_nodes_give_no_param_but_their_children_do():
    data = mcp(
        tool(
            "t",
            {
                "wrapper": {"properties": {"inner": {"type": "string"}}},
                "free": {},
                "flag": True,
                "list": {"type": "array", "items": [{"type": "string"}]},
            },
        )
    )
    assert list(params_of(data)) == ["wrapper.inner", "list"]


def test_property_names_are_escaped_in_the_pointer():
    data = mcp(tool("t", {"a/b": {"type": "string"}, "c~d": {"type": "string"}}))
    p = params_of(data)
    assert p["a/b"].pointer == "/properties/a~1b"
    assert p["c~d"].pointer == "/properties/c~0d"


def test_malformed_required_and_properties_are_ignored():
    schema = {
        "type": "object",
        "required": "a",
        "properties": {"a": {"type": "string"}},
    }
    data = mcp({"name": "t", "inputSchema": schema})
    assert params_of(data)["a"].required is False
    odd = mcp({"name": "t", "inputSchema": {"type": "object", "properties": [1]}})
    assert params_of(odd) == {}
    odd_required = {
        "type": "object",
        "required": [1, {}, "a"],
        "properties": {"a": {"type": "string"}},
    }
    assert params_of(mcp({"name": "t", "inputSchema": odd_required}))["a"].required


def test_a_tool_without_input_schema_has_no_params():
    cat = load_catalog(mcp({"name": "ping", "description": "Ping."}), "complete")
    t = cat.tools[0]
    assert (t.input_schema_json, t.params, t.output_schema_json) == ("{}", (), None)
    assert t.annotations_json == "{}"
    assert [a.label for a in seeds_of(mcp({"name": "ping"})).actions] == ["ping"]


def test_a_tool_without_description_has_an_empty_one():
    assert load_catalog(mcp({"name": "t"}), "complete").tools[0].description == ""
    odd = mcp({"name": "t", "description": 5})
    assert load_catalog(odd, "complete").tools[0].description == ""


def test_canonical_json_ignores_key_order_and_keeps_list_order():
    left = mcp(
        {
            "name": "t",
            "inputSchema": {
                "type": "object",
                "properties": {"b": {"enum": ["z", "a"], "type": "string"}},
            },
            "annotations": {"y": 1, "x": 2},
        }
    )
    right = mcp(
        {
            "annotations": {"x": 2, "y": 1},
            "inputSchema": {
                "properties": {"b": {"type": "string", "enum": ["z", "a"]}},
                "type": "object",
            },
            "name": "t",
        }
    )
    a, b = load_catalog(left, "complete"), load_catalog(right, "complete")
    assert a == b
    t = a.tools[0]
    assert t.annotations_json == '{"x":2,"y":1}'
    assert t.input_schema_json == canonical(left["tools"][0]["inputSchema"])
    assert t.params[0].enum_json == '["z","a"]'


def test_non_ascii_text_is_kept_in_canonical_json():
    cat = load_catalog(
        mcp(tool("t", {"x": {"description": "é", "type": "string"}})), "complete"
    )
    assert json.loads(cat.tools[0].params[0].constraints_json) == {"description": "é"}


# References.


def ref_tool() -> dict:
    return {
        "name": "pay",
        "inputSchema": {
            "type": "object",
            "properties": {
                "total": {"$ref": "#/$defs/Money"},
                "items": {"type": "array", "items": {"$ref": "#/$defs/Money"}},
            },
            "$defs": {
                "Money": {
                    "type": "object",
                    "properties": {"amount": {"type": "number", "minimum": 0}},
                    "required": ["amount"],
                }
            },
        },
    }


def test_refs_resolve_against_defs_while_the_original_keeps_the_ref():
    cat = load_catalog(mcp(ref_tool()), "complete")
    t = cat.tools[0]
    by_name = {p.name: p for p in t.params}
    assert json.loads(by_name["total.amount"].constraints_json) == {"minimum": 0}
    assert by_name["total.amount"].pointer == "/properties/total/properties/amount"
    assert by_name["total.amount"].required is True
    assert by_name["total"].json_type == "object"
    assert json.loads(by_name["total"].constraints_json) == {"$ref": "#/$defs/Money"}
    assert "items[].amount" in by_name
    assert '"$ref":"#/$defs/Money"' in t.input_schema_json
    assert json.loads(t.input_schema_json) == ref_tool()["inputSchema"]


def test_definitions_work_like_defs_and_siblings_override_the_target():
    data = mcp(
        {
            "name": "t",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "a": {"$ref": "#/definitions/Name", "description": "mine"},
                    "b": {"$ref": "#/definitions/Alias"},
                },
                "definitions": {
                    "Name": {"type": "string", "description": "theirs", "minLength": 1},
                    "Alias": {"$ref": "#/definitions/Name"},
                },
            },
        }
    )
    p = params_of(data)
    assert json.loads(p["a"].constraints_json) == {
        "$ref": "#/definitions/Name",
        "description": "mine",
        "minLength": 1,
    }
    assert json.loads(p["b"].constraints_json) == {
        "$ref": "#/definitions/Alias",
        "description": "theirs",
        "minLength": 1,
    }


def test_an_enum_behind_a_ref_gives_a_domain_claim():
    data = mcp(
        {
            "name": "t",
            "inputSchema": {
                "type": "object",
                "properties": {"c": {"$ref": "#/$defs/Cur"}},
                "$defs": {"Cur": {"type": "string", "enum": ["EUR", "USD"]}},
            },
        }
    )
    assert seeds_of(data).domain_claims[0].scope.items == {"EUR", "USD"}


def test_escaped_and_percent_encoded_ref_tokens_resolve():
    data = mcp(
        {
            "name": "t",
            "inputSchema": {
                "type": "object",
                "properties": {"a": {"$ref": "#/$defs/x~1y%20z~0"}},
                "$defs": {"x/y z~": {"type": "string"}},
            },
        }
    )
    assert list(params_of(data)) == ["a"]


def test_a_root_ref_resolves_to_the_schema_itself():
    schema = {"type": "object", "properties": {"a": {"type": "string"}}}
    data = mcp(
        {
            "name": "t",
            "inputSchema": {"$ref": "#/$defs/Args", "$defs": {"Args": schema}},
        }
    )
    assert list(params_of(data)) == ["a"]


@pytest.mark.parametrize(
    ("ref", "message"),
    [
        ("#/$defs/Missing", "names no schema"),
        ("#/$defs/Other", "names no schema"),
        ("#/properties/x/type", "names no schema"),
        ("other.json#/Money", "only local references"),
        ("#anchor", "only local references"),
    ],
)
def test_a_ref_that_cannot_be_followed_is_rejected(ref, message):
    data = mcp(
        {
            "name": "t",
            "inputSchema": {
                "type": "object",
                "properties": {"x": {"type": "string"}, "a": {"$ref": ref}},
                "$defs": {"Other": 1},
            },
        }
    )
    with pytest.raises(ValueError, match=message):
        load_catalog(data, "complete")


def nested(depth: int) -> dict:
    """An object schema whose innermost property `a` lies `depth` levels down."""
    node: dict = {"type": "string"}
    for _ in range(depth):
        node = {"type": "object", "properties": {"a": node}}
    return node


def test_nesting_at_the_depth_bound_loads_and_one_deeper_raises():
    ok = load_catalog(
        mcp({"name": "t", "inputSchema": nested(MAX_SCHEMA_DEPTH)}), "complete"
    )
    assert len(ok.tools[0].params) == MAX_SCHEMA_DEPTH
    deeper = mcp({"name": "t", "inputSchema": nested(MAX_SCHEMA_DEPTH + 1)})
    with pytest.raises(InvariantError, match=rf"t.*depth.*{MAX_SCHEMA_DEPTH}"):
        load_catalog(deeper, "complete")


def test_item_nesting_counts_toward_the_depth_bound():
    node: dict = {"type": "string"}
    for _ in range(MAX_SCHEMA_DEPTH + 1):
        node = {"type": "array", "items": node}
    with pytest.raises(InvariantError, match="depth"):
        load_catalog(
            mcp({"name": "t", "inputSchema": {"properties": {"a": node}}}), "complete"
        )


def test_a_self_referencing_schema_terminates_at_the_depth_bound():
    node = {
        "type": "object",
        "properties": {"child": {"$ref": "#/$defs/Node"}},
    }
    data = mcp(
        {
            "name": "tree",
            "inputSchema": {
                "type": "object",
                "properties": {"root": {"$ref": "#/$defs/Node"}},
                "$defs": {"Node": node},
            },
        }
    )
    with pytest.raises(InvariantError, match="tree.*depth"):
        load_catalog(data, "complete")
    whole = mcp(
        {
            "name": "t",
            "inputSchema": {"type": "object", "properties": {"c": {"$ref": "#"}}},
        }
    )
    with pytest.raises(InvariantError, match="depth"):
        load_catalog(whole, "complete")


def ref_chain(hops: int) -> dict:
    """A property that reaches a string schema after `hops` references."""
    defs = {f"d{i}": {"$ref": f"#/$defs/d{i + 1}"} for i in range(hops - 1)}
    defs[f"d{hops - 1}"] = {"type": "string"}
    return mcp(
        {
            "name": "chain",
            "inputSchema": {
                "type": "object",
                "properties": {"x": {"$ref": "#/$defs/d0"}},
                "$defs": defs,
            },
        }
    )


def test_a_ref_chain_at_the_hop_bound_resolves_and_one_longer_raises():
    assert list(params_of(ref_chain(MAX_REF_HOPS))) == ["x"]
    with pytest.raises(InvariantError, match=rf"chain.*{MAX_REF_HOPS}.*\$ref"):
        load_catalog(ref_chain(MAX_REF_HOPS + 1), "complete")


def test_two_refs_that_point_at_each_other_terminate():
    data = mcp(
        {
            "name": "loop",
            "inputSchema": {
                "type": "object",
                "properties": {"x": {"$ref": "#/$defs/A"}},
                "$defs": {"A": {"$ref": "#/$defs/B"}, "B": {"$ref": "#/$defs/A"}},
            },
        }
    )
    with pytest.raises(InvariantError, match="loop.*\\$ref"):
        load_catalog(data, "complete")


# OpenAPI 3.

PAY_PROPS = {"payee": {"type": "string"}, "amount": {"type": "number", "minimum": 0}}


def json_body(schema: dict) -> dict:
    return {"content": {"application/json": {"schema": schema}}}


def pay_operation(**fields) -> dict:
    return {
        "operationId": "pay_invoice",
        "summary": "Pay an invoice",
        "requestBody": json_body({"type": "object", "properties": PAY_PROPS}),
        "responses": {
            "200": {
                "description": "ok",
                **json_body(
                    {
                        "type": "object",
                        "properties": {
                            "status": {"type": "string", "enum": ["pending", "settled"]}
                        },
                    }
                ),
            }
        },
        **fields,
    }


def openapi(*operations: tuple[str, str, dict], **doc) -> dict:
    paths: dict = {}
    for path, method, op in operations:
        paths.setdefault(path, {})[method] = op
    return {"openapi": "3.0.3", "paths": paths, **doc}


def test_openapi_3_loads_like_the_equivalent_mcp_tool():
    doc = openapi(("/pay", "post", pay_operation()))
    cat = load_catalog(doc, "complete")
    assert cat.source_format == "openapi" and len(cat.tools) == 1
    t = cat.tools[0]
    assert (t.name, t.description) == ("pay_invoice", "Pay an invoice")
    equivalent = mcp(tool("pay_invoice", PAY_PROPS, description="Pay an invoice"))
    mcp_params = load_catalog(equivalent, "complete").tools[0].params
    assert [p.name for p in t.params] == [p.name for p in mcp_params]
    assert t.params == mcp_params
    assert json.loads(t.output_schema_json)["properties"]["status"]["enum"] == [
        "pending",
        "settled",
    ]
    assert t.annotations_json == "{}"
    assert [a.label for a in seeds_of(doc).actions] == ["pay_invoice"]
    assert cat.raw_digest != load_catalog(equivalent, "complete").raw_digest


def test_openapi_operations_follow_document_order():
    doc = openapi(
        ("/b", "get", {"operationId": "second_path_first_method"}),
        ("/a", "post", {"operationId": "z"}),
        ("/a", "delete", {"operationId": "a"}),
    )
    assert [t.name for t in load_catalog(doc, "partial").tools] == [
        "second_path_first_method",
        "z",
        "a",
    ]


def test_openapi_skips_what_is_not_an_operation():
    doc = {
        "openapi": "3.1.0",
        "paths": {
            "/a": {
                "summary": "not an operation",
                "parameters": [],
                "x-extra": {"get": {}},
                "post": None,
                "get": {"operationId": "real"},
            },
            "/b": "nonsense",
        },
    }
    assert [t.name for t in load_catalog(doc, "complete").tools] == ["real"]
    assert load_catalog({"openapi": "3.0.0"}, "complete").tools == ()
    assert load_catalog({"openapi": "3.0.0", "paths": None}, "complete").tools == ()


def test_openapi_name_falls_back_to_method_and_path():
    doc = openapi(("/items", "get", {}), ("/items", "put", {"operationId": ""}))
    t = load_catalog(doc, "complete").tools
    assert [x.name for x in t] == ["get /items", "put /items"]
    assert t[0].description == ""


def test_openapi_description_prefers_summary_then_description():
    doc = openapi(
        ("/a", "get", {"operationId": "a", "summary": "S", "description": "D"}),
        ("/b", "get", {"operationId": "b", "description": "D"}),
        ("/c", "get", {"operationId": "c", "summary": "", "description": "D"}),
        ("/d", "get", {"operationId": "d", "summary": 3}),
    )
    assert [t.description for t in load_catalog(doc, "complete").tools] == [
        "S",
        "D",
        "D",
        "",
    ]


def test_openapi_parameters_and_body_make_one_input_schema():
    item_level = [
        {
            "name": "invoice_id",
            "in": "path",
            "required": True,
            "schema": {"type": "string"},
        },
        {"name": "limit", "in": "query", "schema": {"type": "integer"}},
    ]
    op = pay_operation(
        parameters=[
            {"name": "limit", "in": "query", "schema": {"type": "number"}},
            {"name": "dry_run", "in": "query", "schema": {"type": "boolean"}},
            {"name": "note", "in": "header"},
        ]
    )
    op["requestBody"] = json_body(
        {"type": "object", "required": ["payee"], "properties": PAY_PROPS}
    )
    doc = openapi(("/pay/{invoice_id}", "put", op))
    doc["paths"]["/pay/{invoice_id}"]["parameters"] = item_level
    t = load_catalog(doc, "complete").tools[0]
    assert json.loads(t.input_schema_json) == {
        "type": "object",
        "properties": {
            "invoice_id": {"type": "string"},
            "limit": {"type": "number"},
            "dry_run": {"type": "boolean"},
            "note": {},
            "payee": PAY_PROPS["payee"],
            "amount": PAY_PROPS["amount"],
        },
        "required": ["invoice_id", "payee"],
    }
    assert [p.name for p in t.params] == [
        "invoice_id",
        "limit",
        "dry_run",
        "payee",
        "amount",
    ]
    flags = {p.name: p.required for p in t.params}
    assert flags["invoice_id"] and flags["payee"] and not flags["amount"]
    assert seeds_of(doc).domain_claims[0].scope.items == {"true", "false"}


def test_openapi_without_body_or_parameters_has_an_empty_object_schema():
    t = load_catalog(
        openapi(("/ping", "get", {"operationId": "ping"})), "complete"
    ).tools[0]
    assert json.loads(t.input_schema_json) == {"type": "object", "properties": {}}
    assert (t.params, t.output_schema_json) == ((), None)


def test_openapi_body_that_is_not_an_object_becomes_one_body_argument():
    op = {
        "operationId": "bulk",
        "requestBody": json_body({"type": "array", "items": {"type": "string"}}),
    }
    t = load_catalog(openapi(("/bulk", "post", op)), "complete").tools[0]
    assert [p.name for p in t.params] == ["body", "body[]"]
    odd = {
        "operationId": "odd",
        "requestBody": json_body(
            {"type": "object", "properties": {"a": {"type": "string"}}, "required": 3}
        ),
    }
    t = load_catalog(openapi(("/odd", "post", odd)), "complete").tools[0]
    assert [(p.name, p.required) for p in t.params] == [("a", False)]


def test_openapi_refs_resolve_against_the_document():
    doc = openapi(
        (
            "/pay",
            "post",
            {
                "operationId": "pay",
                "parameters": [{"$ref": "#/components/parameters/Dry"}],
                "requestBody": {"$ref": "#/components/requestBodies/Pay"},
                "responses": {"201": {"$ref": "#/components/responses/Made"}},
            },
        ),
        components={
            "parameters": {
                "Dry": {"name": "dry", "in": "query", "schema": {"type": "boolean"}}
            },
            "requestBodies": {"Pay": json_body({"$ref": "#/components/schemas/Pay"})},
            "responses": {"Made": json_body({"$ref": "#/components/schemas/Receipt"})},
            "schemas": {
                "Pay": {
                    "type": "object",
                    "required": ["amount"],
                    "properties": {"amount": {"$ref": "#/components/schemas/Money"}},
                },
                "Money": {"type": "number", "minimum": 0},
                "Receipt": {"type": "object", "properties": {"id": {"type": "string"}}},
            },
        },
    )
    t = load_catalog(doc, "complete").tools[0]
    by_name = {p.name: p for p in t.params}
    assert list(by_name) == ["dry", "amount"]
    assert by_name["amount"].required is True
    assert json.loads(by_name["amount"].constraints_json) == {
        "$ref": "#/components/schemas/Money",
        "minimum": 0,
    }
    assert json.loads(t.output_schema_json) == {"$ref": "#/components/schemas/Receipt"}


def test_openapi_takes_the_lowest_2xx_response_that_has_a_json_schema():
    text_only = {
        "description": "x",
        "content": {"text/plain": {"schema": {"type": "string"}}},
    }
    op = {
        "operationId": "op",
        "responses": {
            "404": json_body({"title": "not it"}),
            "default": json_body({"title": "not it either"}),
            "2XX": json_body({"title": "range"}),
            "201": json_body({"title": "created"}),
            "202": json_body({"title": "accepted"}),
            "200": text_only,
        },
    }
    t = load_catalog(openapi(("/op", "post", op)), "complete").tools[0]
    assert json.loads(t.output_schema_json) == {"title": "created"}
    for code in ("201", "202", "2XX"):
        del op["responses"][code]
    t = load_catalog(openapi(("/op", "post", op)), "complete").tools[0]
    assert t.output_schema_json is None


def test_openapi_prefers_application_json_and_accepts_json_suffixes():
    content = {
        "text/plain": {"schema": {"title": "plain"}},
        "application/vnd.api+json": {"schema": {"title": "vendor"}},
        "application/json; charset=utf-8": {"schema": {"title": "main"}},
    }
    op = {"operationId": "op", "requestBody": {"content": content}}
    t = load_catalog(openapi(("/op", "post", op)), "complete").tools[0]
    assert json.loads(t.input_schema_json)["properties"] == {"body": {"title": "main"}}
    del content["application/json; charset=utf-8"]
    op2 = {"operationId": "op", "responses": {"200": {"content": content}}}
    t = load_catalog(openapi(("/op", "post", op2)), "complete").tools[0]
    assert json.loads(t.output_schema_json) == {"title": "vendor"}
    del content["application/vnd.api+json"]
    t = load_catalog(openapi(("/op", "post", op2)), "complete").tools[0]
    assert t.output_schema_json is None


def test_openapi_ignores_malformed_bodies_and_responses():
    op = {
        "operationId": "op",
        "requestBody": {"content": {"application/json": 3}},
        "responses": {
            "200": "ok",
            "201": {"content": "none"},
            "202": {"content": {"application/json": {"schema": 5}}},
        },
        "parameters": ["nonsense"],
    }
    t = load_catalog(openapi(("/op", "post", op)), "complete").tools[0]
    assert (t.params, t.output_schema_json) == ((), None)
    op["requestBody"] = "text"
    op["responses"] = []
    assert load_catalog(openapi(("/op", "post", op)), "complete").tools[0].params == ()


def test_openapi_name_clash_between_arguments_is_rejected():
    op = pay_operation(parameters=[{"name": "payee", "in": "path", "required": True}])
    with pytest.raises(ValueError, match="pay_invoice.*'payee'.*twice"):
        load_catalog(openapi(("/pay/{payee}", "post", op)), "complete")
    twice = {
        "operationId": "t",
        "parameters": [
            {"name": "id", "in": "path", "required": True},
            {"name": "id", "in": "query"},
        ],
    }
    with pytest.raises(ValueError, match="'id'.*twice"):
        load_catalog(openapi(("/t/{id}", "get", twice)), "complete")


def test_openapi_parameter_without_a_name_is_rejected():
    op = {"operationId": "op", "parameters": [{"in": "query"}]}
    with pytest.raises(ValueError, match="op.*parameter has no name"):
        load_catalog(openapi(("/op", "get", op)), "complete")


# Loader errors.


@pytest.mark.parametrize("data", [[], "x", None, {}, {"swagger": "2.0", "paths": {}}])
def test_a_document_of_neither_layout_is_rejected(data):
    with pytest.raises(ValueError, match="MCP object with a tools list"):
        load_catalog(data, "complete")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"tools": "x"}, "tools must be a list"),
        ({"tools": [1]}, "tool 1 is not an object"),
        ({"tools": [tool("a"), {}]}, "tool 2 has no name"),
        ({"tools": [{"name": ""}]}, "tool 1 has no name"),
        ({"tools": [{"name": 3}]}, "tool 1 has no name"),
        (
            {"tools": [{"name": "t", "inputSchema": []}]},
            "t: inputSchema is not an object",
        ),
        (
            {"tools": [{"name": "t", "outputSchema": "x"}]},
            "t: outputSchema is not an object",
        ),
        (
            {"tools": [{"name": "t", "annotations": []}]},
            "t: annotations is not an object",
        ),
        ({"openapi": "2.0"}, "only OpenAPI 3"),
        ({"openapi": 3}, "only OpenAPI 3"),
        ({"openapi": "3.0.0", "paths": []}, "paths must be an object"),
    ],
)
def test_malformed_catalogs_are_rejected_with_a_reason(data, message):
    with pytest.raises(ValueError, match=message):
        load_catalog(data, "complete")


def test_null_schema_fields_count_as_absent():
    data = mcp(
        {"name": "t", "inputSchema": None, "outputSchema": None, "annotations": None}
    )
    t = load_catalog(data, "complete").tools[0]
    assert (t.input_schema_json, t.output_schema_json, t.annotations_json) == (
        "{}",
        None,
        "{}",
    )
