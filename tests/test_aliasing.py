"""Tests for the per-request alias tables."""

import hashlib
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from asago_stpa.aliasing import (
    AliasEntry,
    AliasError,
    AliasTable,
    ViewRefs,
    build_alias_table,
    is_handle,
    table_digest,
)
from asago_stpa.inputs.tools import load_catalog, tool_elements
from asago_stpa.model.inputs import AnalysisInput, RiskInput, SourceDocument, Span
from asago_stpa.model.snapshot import Snapshot, with_added

# A property test cannot take a fixture, so it builds on this snapshot.
BLANK = Snapshot(
    input=AnalysisInput(
        use_case=SourceDocument(id="doc", kind="use_case", text="A use case."),
        risks=(),
    )
)


def test_aliases_are_short_and_stable(pay_snap_tools):
    t = build_alias_table(
        pay_snap_tools,
        ViewRefs(
            elements=frozenset({"V-1"}),
            risks=frozenset({"credo-risk-026", "atlas-hallucination"}),
            spans=frozenset({"SP-3"}),
            tools=frozenset({"TL-3"}),
            tool_args=frozenset({"TA-4"}),
        ),
    )
    assert (
        t.enum("risk") == ("R1", "R2") and t.resolve("R2", "risk") == "credo-risk-026"
    )
    assert (
        t.resolve("T1", "tool") == "TL-3" and t.resolve("T1.a1", "tool_arg") == "TA-4"
    )
    assert t.resolve("V-1", "element") == "V-1"


def test_wrong_namespace_is_rejected(pay_snap_tools):
    t = build_alias_table(
        pay_snap_tools,
        ViewRefs(
            elements=frozenset(),
            risks=frozenset({"r"}),
            spans=frozenset({"SP-1"}),
            tools=frozenset(),
            tool_args=frozenset(),
        ),
    )
    with pytest.raises(AliasError) as e:
        t.resolve("S1", "risk")
    assert e.value.alias == "S1" and e.value.expected == "risk"


# Shared inputs.


def mcp(**tools: tuple[str, ...]) -> dict:
    """An MCP listing; each keyword is a tool and the string arguments it takes."""
    return {
        "tools": [
            {
                "name": name,
                "inputSchema": {
                    "type": "object",
                    "properties": {arg: {"type": "string"} for arg in args},
                },
            }
            for name, args in tools.items()
        ]
    }


def tool_snapshot(source: AnalysisInput, listing: dict) -> Snapshot:
    """A snapshot that holds the catalog of `listing` and its tool elements."""
    catalog = load_catalog(listing, "complete")
    return Snapshot(
        input=source.model_copy(update={"tools": catalog}),
        tool_elements=tool_elements(catalog),
    )


def risk_card(risk_id: str, name: str) -> RiskInput:
    return RiskInput(
        risk_id=risk_id,
        name=name,
        description="",
        evidence=(),
        extra_json="{}",
        raw_json="{}",
    )


def risk_snapshot(source: AnalysisInput, *cards: RiskInput) -> Snapshot:
    return Snapshot(input=source.model_copy(update={"risks": cards}))


def targets(table: AliasTable, namespace: str) -> tuple[str, ...]:
    """What each alias of `namespace` resolves to, in table order."""
    return tuple(table.resolve(alias, namespace) for alias in table.enum(namespace))


# The aliases of each namespace.


def test_every_namespace_resolves_to_its_target(pay_snap_tools):
    t = build_alias_table(
        pay_snap_tools,
        ViewRefs(
            elements={"V-1"},
            risks={"credo-risk-026", "atlas-hallucination"},
            spans={"SP-3"},
            tools={"TL-3"},
            tool_args={"TA-4"},
        ),
    )
    assert t.enum("risk") == ("R1", "R2")
    assert t.resolve("R1", "risk") == "atlas-hallucination"
    assert t.resolve("R2", "risk") == "credo-risk-026"
    assert t.enum("span") == ("S1",) and t.resolve("S1", "span") == "SP-3"
    assert t.enum("tool") == ("T1",) and t.resolve("T1", "tool") == "TL-3"
    assert t.enum("tool_arg") == ("T1.a1",)
    assert t.resolve("T1.a1", "tool_arg") == "TA-4"
    assert t.enum("element") == ("V-1",) and t.resolve("V-1", "element") == "V-1"
    assert t.enum("handle") == ()


def test_an_empty_view_gives_an_empty_table(pay_snap_tools):
    t = build_alias_table(pay_snap_tools, ViewRefs())
    assert t == AliasTable(entries=())
    assert t.enum("risk") == ()


def test_entries_run_by_namespace(pay_snap_tools):
    t = build_alias_table(
        pay_snap_tools,
        ViewRefs(
            elements={"V-1"},
            risks={"a"},
            spans={"SP-3"},
            tools={"TL-3"},
            tool_args={"TA-4"},
        ),
    )
    assert [(e.namespace, e.alias) for e in t.entries] == [
        ("risk", "R1"),
        ("span", "S1"),
        ("tool", "T1"),
        ("tool_arg", "T1.a1"),
        ("element", "V-1"),
    ]


def test_arguments_are_numbered_within_their_tool(pay_snap_tools):
    t = build_alias_table(
        pay_snap_tools,
        ViewRefs(
            tools={"TL-1", "TL-2", "TL-3"},
            tool_args={"TA-6", "TA-1", "TA-4", "TA-2"},
        ),
    )
    assert t.enum("tool") == ("T1", "T2", "T3")
    assert targets(t, "tool") == ("TL-1", "TL-2", "TL-3")
    assert t.enum("tool_arg") == ("T2.a1", "T2.a2", "T3.a1", "T3.a2")
    assert targets(t, "tool_arg") == ("TA-1", "TA-2", "TA-4", "TA-6")


def test_an_argument_number_ignores_its_place_in_the_tool(pay_snap_tools):
    t = build_alias_table(
        pay_snap_tools, ViewRefs(tools={"TL-3"}, tool_args={"TA-5", "TA-3"})
    )
    assert t.resolve("T1.a1", "tool_arg") == "TA-3"
    assert t.resolve("T1.a2", "tool_arg") == "TA-5"


def test_a_tool_with_no_argument_in_the_view_gets_no_argument_alias(pay_snap_tools):
    t = build_alias_table(pay_snap_tools, ViewRefs(tools={"TL-2", "TL-3"}))
    assert t.enum("tool") == ("T1", "T2") and t.enum("tool_arg") == ()


def test_an_argument_needs_its_tool_in_the_view(pay_snap_tools):
    refs = ViewRefs(tools={"TL-2"}, tool_args={"TA-1", "TA-4", "TA-6"})
    with pytest.raises(ValueError) as e:
        build_alias_table(pay_snap_tools, refs)
    assert str(e.value) == ("tool arguments without their tool in the view: TA-4, TA-6")


def test_the_arguments_without_a_tool_are_listed_by_number(payments_input):
    wide = {"wide": tuple(f"p{n}" for n in range(1, 13))}
    snap = tool_snapshot(payments_input, mcp(**wide))
    refs = ViewRefs(tool_args={"TA-10", "TA-2", "TA-9"})
    with pytest.raises(ValueError) as e:
        build_alias_table(snap, refs)
    assert str(e.value) == (
        "tool arguments without their tool in the view: TA-2, TA-9, TA-10"
    )


def test_an_argument_unknown_to_the_snapshot_is_rejected(pay_snap_tools):
    refs = ViewRefs(tools={"TL-3"}, tool_args={"TA-99"})
    with pytest.raises(ValueError, match="TA-99"):
        build_alias_table(pay_snap_tools, refs)


def test_a_tool_unknown_to_the_snapshot_owns_no_argument(pay_snap_tools):
    refs = ViewRefs(tools={"TL-99"}, tool_args={"TA-4"})
    with pytest.raises(ValueError, match="TA-4"):
        build_alias_table(pay_snap_tools, refs)
    t = build_alias_table(pay_snap_tools, ViewRefs(tools={"TL-99"}))
    assert t.resolve("T1", "tool") == "TL-99"


def test_tools_that_share_a_name_give_each_argument_one_alias(payments_input):
    listing = mcp(a=("x",), b=("y",))
    listing["tools"][1]["name"] = "a"
    snap = tool_snapshot(payments_input, listing)
    t = build_alias_table(
        snap, ViewRefs(tools={"TL-1", "TL-2"}, tool_args={"TA-1", "TA-2"})
    )
    assert t.enum("tool_arg") == ("T1.a1", "T1.a2")
    assert targets(t, "tool_arg") == ("TA-1", "TA-2")


# The order of the aliases.


def test_risks_sort_by_the_number_in_their_id(payments_input):
    snap = risk_snapshot(payments_input)
    t = build_alias_table(snap, ViewRefs(risks={"risk-10", "risk-9", "risk-2"}))
    assert targets(t, "risk") == ("risk-2", "risk-9", "risk-10")
    assert t.enum("risk") == ("R1", "R2", "R3")


def test_spans_follow_the_order_of_the_text(payments_input):
    snap = risk_snapshot(payments_input)
    t = build_alias_table(snap, ViewRefs(spans={"SP-12", "SP-3", "SP-100", "SP-21"}))
    assert targets(t, "span") == ("SP-3", "SP-12", "SP-21", "SP-100")
    assert t.enum("span") == ("S1", "S2", "S3", "S4")


def test_elements_sort_by_prefix_and_number(payments_input):
    snap = risk_snapshot(payments_input)
    t = build_alias_table(snap, ViewRefs(elements={"V-10", "CA-2", "V-2", "CA-11"}))
    assert t.enum("element") == ("CA-2", "CA-11", "V-2", "V-10")


def test_tools_sort_by_the_number_in_their_id(payments_input):
    names = {f"t{n}": () for n in range(1, 12)}
    snap = tool_snapshot(payments_input, mcp(**names))
    t = build_alias_table(snap, ViewRefs(tools={"TL-10", "TL-9", "TL-2", "TL-11"}))
    assert targets(t, "tool") == ("TL-2", "TL-9", "TL-10", "TL-11")
    assert t.enum("tool") == ("T1", "T2", "T3", "T4")


def test_arguments_sort_by_the_number_in_their_id(payments_input):
    wide = {"wide": tuple(f"p{n}" for n in range(1, 13))}
    snap = tool_snapshot(payments_input, mcp(**wide))
    t = build_alias_table(
        snap, ViewRefs(tools={"TL-1"}, tool_args={"TA-10", "TA-9", "TA-2", "TA-12"})
    )
    assert targets(t, "tool_arg") == ("TA-2", "TA-9", "TA-10", "TA-12")
    assert t.enum("tool_arg") == ("T1.a1", "T1.a2", "T1.a3", "T1.a4")


def test_arguments_follow_the_numeric_order_of_their_tools(payments_input):
    listing = mcp(**{f"t{n}": ("a",) for n in range(1, 12)})
    snap = tool_snapshot(payments_input, listing)
    t = build_alias_table(
        snap,
        ViewRefs(tools={"TL-10", "TL-9", "TL-2"}, tool_args={"TA-10", "TA-9", "TA-2"}),
    )
    assert targets(t, "tool") == ("TL-2", "TL-9", "TL-10")
    assert t.enum("tool_arg") == ("T1.a1", "T2.a1", "T3.a1")
    assert targets(t, "tool_arg") == ("TA-2", "TA-9", "TA-10")


def test_every_number_in_an_id_counts(payments_input):
    snap = risk_snapshot(payments_input)
    t = build_alias_table(snap, ViewRefs(risks={"x1-10", "x1-9", "x2-1"}))
    assert targets(t, "risk") == ("x1-9", "x1-10", "x2-1")


def test_ids_that_differ_only_in_leading_zeros_sort_by_text(payments_input):
    snap = risk_snapshot(payments_input)
    t = build_alias_table(snap, ViewRefs(risks={"x-1", "x-01", "x-001"}))
    assert targets(t, "risk") == ("x-001", "x-01", "x-1")


def test_a_longer_id_follows_its_prefix(payments_input):
    snap = risk_snapshot(payments_input)
    t = build_alias_table(snap, ViewRefs(risks={"abc", "ab", "ab2"}))
    assert targets(t, "risk") == ("ab", "ab2", "abc")


@given(st.frozensets(st.integers(min_value=1, max_value=500), max_size=12))
def test_numbered_ids_sort_by_value(numbers):
    t = build_alias_table(BLANK, ViewRefs(spans={f"SP-{n}" for n in numbers}))
    assert targets(t, "span") == tuple(f"SP-{n}" for n in sorted(numbers))
    assert t.enum("span") == tuple(f"S{n}" for n in range(1, len(numbers) + 1))


@given(st.frozensets(st.text(min_size=1, max_size=6), max_size=8))
def test_every_id_keeps_exactly_one_alias(ids):
    t = build_alias_table(BLANK, ViewRefs(risks=ids))
    assert t.enum("risk") == tuple(f"R{n}" for n in range(1, len(ids) + 1))
    assert set(targets(t, "risk")) == ids


def test_the_table_is_the_same_whatever_the_order_of_the_ids(pay_snap_tools):
    ids = ["TA-6", "TA-3", "TA-5", "TA-4"]
    forward = ViewRefs(tools={"TL-3"}, tool_args=frozenset(ids))
    backward = ViewRefs(tools={"TL-3"}, tool_args=frozenset(reversed(ids)))
    first = build_alias_table(pay_snap_tools, forward)
    assert first == build_alias_table(pay_snap_tools, backward)
    assert targets(first, "tool_arg") == ("TA-3", "TA-4", "TA-5", "TA-6")


# Resolution.


ALIASES = (
    ("R1", "risk"),
    ("S1", "span"),
    ("T1", "tool"),
    ("T1.a1", "tool_arg"),
    ("V-1", "element"),
)


@pytest.fixture
def full_table(pay_snap_tools) -> AliasTable:
    return build_alias_table(
        pay_snap_tools,
        ViewRefs(
            elements={"V-1"},
            risks={"risk-a"},
            spans={"SP-3"},
            tools={"TL-3"},
            tool_args={"TA-4"},
        ),
    )


@pytest.mark.parametrize(("alias", "home"), ALIASES)
def test_an_alias_resolves_only_in_its_own_namespace(full_table, alias, home):
    assert full_table.resolve(alias, home)
    for namespace in ("risk", "span", "tool", "tool_arg", "element", "handle"):
        if namespace != home:
            with pytest.raises(AliasError) as e:
                full_table.resolve(alias, namespace)
            assert (e.value.alias, e.value.expected) == (alias, namespace)
            assert e.value.actual == home


def test_an_unknown_alias_is_rejected(full_table):
    with pytest.raises(AliasError) as e:
        full_table.resolve("R9", "risk")
    assert (e.value.alias, e.value.expected, e.value.actual) == ("R9", "risk", None)
    assert str(e.value) == "'R9' is not an alias of this request; expected a risk alias"


def test_a_wrong_namespace_alias_names_both_namespaces(full_table):
    with pytest.raises(AliasError) as e:
        full_table.resolve("S1", "risk")
    assert (e.value.alias, e.value.expected, e.value.actual) == ("S1", "risk", "span")
    assert str(e.value) == "'S1' is a span alias; expected a risk alias"


def test_an_alias_error_is_a_value_error():
    assert issubclass(AliasError, ValueError)
    assert AliasError("a", "risk", None).args == ("a", "risk", None)
    assert AliasError("a", "risk", "span").args == ("a", "risk", "span")


def test_an_alias_of_the_same_text_in_two_namespaces_resolves_by_namespace():
    t = AliasTable(
        entries=(
            AliasEntry(alias="X", namespace="risk", target="r", label=""),
            AliasEntry(alias="X", namespace="span", target="s", label=""),
        )
    )
    assert t.resolve("X", "span") == "s"
    assert t.resolve("X", "risk") == "r"
    with pytest.raises(AliasError) as e:
        t.resolve("X", "tool")
    assert e.value.actual == "risk"


# Handles.


@pytest.mark.parametrize("text", ["n1", "n2", "n9", "n10", "n12", "n100", "n1000000"])
def test_handles_are_n_and_a_positive_number(text):
    assert is_handle(text) is True


@pytest.mark.parametrize(
    "text",
    ["n0", "n", "N1", "n1a", "xn1", "n1\n", "\nn1", " n1", "n1 ", "n01", "n-1", "n1.5"]
    + ["", "1", "m1", "nn1", "n١", "n1\u0660"],
)
def test_other_texts_are_not_handles(text):
    assert is_handle(text) is False


# Labels.


def test_a_risk_is_labelled_with_its_name(payments_input):
    snap = risk_snapshot(
        payments_input, risk_card("risk-a", "Unapproved payment"), risk_card("b", "B")
    )
    t = build_alias_table(snap, ViewRefs(risks={"risk-a", "b", "missing"}))
    assert [(e.target, e.label) for e in t.entries] == [
        ("b", "B"),
        ("missing", ""),
        ("risk-a", "Unapproved payment"),
    ]


def test_a_span_is_labelled_with_its_text(payments_input):
    span = Span(id="SP-1", document="doc", start=0, end=5, text="Hello there")
    snap = with_added(Snapshot(input=payments_input), span)
    t = build_alias_table(snap, ViewRefs(spans={"SP-1", "SP-2"}))
    assert [(e.target, e.label) for e in t.entries] == [
        ("SP-1", "Hello there"),
        ("SP-2", ""),
    ]


def test_tools_and_arguments_are_labelled_with_their_names(pay_snap_tools):
    t = build_alias_table(
        pay_snap_tools,
        ViewRefs(tools={"TL-3", "TL-99"}, tool_args={"TA-4", "TA-3"}),
    )
    assert [(e.alias, e.label) for e in t.entries] == [
        ("T1", "pay_invoice"),
        ("T2", ""),
        ("T1.a1", "pay_invoice.payee"),
        ("T1.a2", "pay_invoice.amount"),
    ]


def test_an_element_is_labelled_with_its_name_label_or_statement(pay_snap_tools):
    t = build_alias_table(
        pay_snap_tools,
        ViewRefs(elements={"E-1", "CA-1", "L-1", "V-1", "V-99"}),
    )
    assert {e.alias: e.label for e in t.entries} == {
        "E-1": "owner",
        "CA-1": "pay_invoice",
        "L-1": "Money leaves the account without the owner's approval.",
        "V-1": "",
        "V-99": "",
    }


def test_a_label_keeps_at_most_sixty_characters(payments_input):
    snap = risk_snapshot(
        payments_input,
        risk_card("a", "x" * 59),
        risk_card("b", "y" * 60),
        risk_card("c", "z" * 61),
    )
    t = build_alias_table(snap, ViewRefs(risks={"a", "b", "c"}))
    assert [e.label for e in t.entries] == ["x" * 59, "y" * 60, "z" * 60]


# Digest.


def test_building_twice_gives_equal_tables_and_digests(pay_snap_tools):
    refs = ViewRefs(
        elements={"V-1"},
        risks={"credo-risk-026", "atlas-hallucination"},
        spans={"SP-3"},
        tools={"TL-3"},
        tool_args={"TA-4"},
    )
    first = build_alias_table(pay_snap_tools, refs)
    second = build_alias_table(pay_snap_tools, refs)
    assert first == second
    assert first.model_dump_json() == second.model_dump_json()
    assert table_digest(first) == table_digest(second)


def test_the_digest_is_a_sha256_hex_string(full_table):
    assert re.fullmatch(r"[0-9a-f]{64}", table_digest(full_table))


def test_the_digest_follows_the_json_of_the_table():
    table = AliasTable(
        entries=(
            AliasEntry(alias="R1", namespace="risk", target="risk-a", label="first"),
            AliasEntry(
                alias="T1.a1", namespace="tool_arg", target="TA-4", label="pay.amount"
            ),
        )
    )
    text = (
        '{"entries":[{"alias":"R1","namespace":"risk","target":"risk-a",'
        '"label":"first"},{"alias":"T1.a1","namespace":"tool_arg",'
        '"target":"TA-4","label":"pay.amount"}]}'
    )
    assert table.model_dump_json() == text
    assert table_digest(table) == hashlib.sha256(text.encode()).hexdigest()
    assert table_digest(table) == (
        "4d8e3f796b45229d12edc5a21c344efb8716d6d65632a70b2819160125f94274"
    )


def test_a_different_table_has_a_different_digest(pay_snap_tools):
    base = ViewRefs(risks={"a", "b"}, tools={"TL-3"}, tool_args={"TA-4"})
    table = build_alias_table(pay_snap_tools, base)
    others = (
        ViewRefs(risks={"a"}, tools={"TL-3"}, tool_args={"TA-4"}),
        ViewRefs(risks={"a", "c"}, tools={"TL-3"}, tool_args={"TA-4"}),
        ViewRefs(risks={"a", "b"}, tools={"TL-3"}, tool_args={"TA-5"}),
        ViewRefs(risks={"a", "b"}, tools={"TL-2"}),
        ViewRefs(risks={"a", "b"}, tools={"TL-3"}, tool_args={"TA-4"}, spans={"SP-1"}),
    )
    digests = {table_digest(table)} | {
        table_digest(build_alias_table(pay_snap_tools, refs)) for refs in others
    }
    assert len(digests) == len(others) + 1


def test_a_table_that_differs_only_in_a_label_has_a_different_digest(pay_snap_tools):
    table = build_alias_table(pay_snap_tools, ViewRefs(tools={"TL-3"}))
    (entry,) = table.entries
    relabelled = AliasTable(entries=(entry.model_copy(update={"label": "other"}),))
    assert table != relabelled
    assert table_digest(table) != table_digest(relabelled)


# View references.


def test_view_refs_hold_sorted_sets():
    refs = ViewRefs(risks={"b", "a"}, spans=["SP-2", "SP-1"])
    assert refs.risks == frozenset({"a", "b"})
    assert refs.model_dump(mode="json")["spans"] == ["SP-1", "SP-2"]
    assert refs.elements == refs.tools == refs.tool_args == frozenset()


def test_view_refs_reject_an_unknown_field():
    with pytest.raises(ValueError):
        ViewRefs(handles={"n1"})


def test_view_refs_are_frozen():
    with pytest.raises(ValueError):
        ViewRefs().risks = frozenset({"a"})
