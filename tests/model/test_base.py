"""Tests for the base record types, typed references, cubes and durations."""

import hashlib
from typing import Annotated, Literal, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import Field, ValidationError

import asago_stpa.model.base as base
from asago_stpa.model.base import (
    ActorId,
    BeliefId,
    Cube,
    CubeEntry,
    Duration,
    ElementRef,
    EntityId,
    EvidenceRef,
    FactorId,
    Frozen,
    Interval,
    LossId,
    Placeholder,
    ProvenanceRef,
    QuestionDeps,
    Record,
    Ref,
    RefField,
    RespId,
    RiskRef,
    SortedSet,
    SpanId,
    ToolArgId,
    ToolId,
    VarId,
    VulnId,
    add,
    compare,
    cube,
    deps_changed,
    deps_digest,
    reference_fields,
    references,
)


def test_records_are_frozen_and_closed():
    r = Record(id="L-1")
    with pytest.raises(ValidationError):
        r.id = "L-2"
    with pytest.raises(ValidationError):
        Record(id="L-1", extra_field=1)


def test_cube_is_sorted_and_serialises_deterministically():
    c = cube({"X-2": ["no"], "X-1": ["yes", "no"]})
    assert [e.var for e in c] == ["X-1", "X-2"]
    assert CubeEntry(var="X-1", values=frozenset({"yes", "no"})).model_dump(
        mode="json"
    ) == {"var": "X-1", "values": ["no", "yes"]}


def test_calendar_month_is_an_interval():
    month = Duration(amount=1, unit="month").interval()
    assert compare(month, Duration(amount=27, unit="day").interval()) == "gt"
    assert compare(month, Duration(amount=32, unit="day").interval()) == "lt"
    assert compare(month, Duration(amount=30, unit="day").interval()) == "unknown"
    assert (
        compare(
            Duration(amount=2, unit="day").interval(),
            Duration(amount=48, unit="hour").interval(),
        )
        == "eq"
    )


def test_reference_fields_follow_annotations():
    class Probe(Record):
        losses: tuple[LossId, ...]
        via: tuple[EntityId, ...] | Placeholder

    fields = {(f.path, f.namespace) for f in reference_fields(Probe)}
    assert fields == {("losses[]", "element"), ("via[]", "element")}
    assert references(
        Probe(id="V-1", losses=("L-1",), via=Placeholder(missing="path"))
    ) == (("losses[]", "L-1"),)


# Every ID alias with its namespace and prefixes.
ALIASES = {
    "StakeholderId": ("element", ("ST",)),
    "ValueId": ("element", ("VAL",)),
    "LossId": ("element", ("L",)),
    "VulnId": ("element", ("V",)),
    "ConstraintId": ("element", ("SC",)),
    "FunctionId": ("element", ("F",)),
    "EntityId": ("element", ("E",)),
    "RespId": ("element", ("R",)),
    "RespConstraintId": ("element", ("RC",)),
    "VarId": ("element", ("X",)),
    "BeliefId": ("element", ("B",)),
    "CAId": ("element", ("CA",)),
    "CFId": ("element", ("CF",)),
    "InfoItemId": ("element", ("II",)),
    "InfoFlowId": ("element", ("IF",)),
    "BeliefUpdateId": ("element", ("BU",)),
    "TableId": ("element", ("CT",)),
    "JudgementId": ("element", ("RJ", "FJ")),
    "UcaId": ("element", ("UCA",)),
    "SeedId": ("element", ("SD",)),
    "LsId": ("element", ("LS",)),
    "ReqId": ("element", ("REQ",)),
    "ObsId": ("element", ("OBS",)),
    "ClaimId": ("element", ("CL",)),
    "ConflictId": ("element", ("CCF",)),
    "FactorId": ("element", ("FAC",)),
    "AdvId": ("element", ("ADV",)),
    "ActorId": ("element", ("A",)),
    "SpanId": ("span", ("SP",)),
    "ToolId": ("tool", ("TL",)),
    "ToolArgId": ("tool_arg", ("TA",)),
    "RiskRef": ("risk", ()),
    "ElementRef": ("element", ()),
}


@pytest.mark.parametrize("name", sorted(ALIASES))
def test_id_alias_carries_namespace_and_prefixes(name):
    alias = getattr(base, name)
    ref = get_args(alias)[1]
    assert (ref.namespace, ref.prefixes) == ALIASES[name]


def test_id_aliases_validate_as_plain_strings():
    class Holder(Frozen):
        loss: LossId
        spans: tuple[SpanId, ...]

    assert Holder(loss="L-1", spans=("SP-1",)).loss == "L-1"
    with pytest.raises(ValidationError):
        Holder(loss=1, spans=())
    assert Holder.model_json_schema()["properties"]["loss"] == {
        "title": "Loss",
        "type": "string",
    }


def test_ref_is_a_closed_model_with_known_namespaces():
    assert Ref.model_validate({"namespace": "span"}).prefixes == ()
    with pytest.raises(ValidationError):
        Ref(namespace="other")
    with pytest.raises(ValidationError):
        Ref(namespace="span", unknown=1)


@pytest.mark.parametrize(
    "build",
    [
        lambda: ProvenanceRef(kind="record", ref="L-1", rev=0),
        lambda: EvidenceRef(kind="span", ref="SP-1"),
        lambda: Placeholder(missing="path"),
        lambda: CubeEntry(var="X-1", values=frozenset({"yes"})),
        lambda: Interval(lo=1, hi=2),
        lambda: Duration(amount=1, unit="day"),
        lambda: QuestionDeps(),
        lambda: Ref(namespace="span"),
        lambda: RefField(path="a", namespace="span", prefixes=()),
    ],
)
def test_every_base_model_is_frozen_and_closed(build):
    item = build()
    first_field = next(iter(type(item).model_fields))
    with pytest.raises(ValidationError):
        setattr(item, first_field, getattr(item, first_field))
    with pytest.raises(ValidationError):
        type(item)(**item.model_dump(), extra_field=1)


def test_record_defaults_and_vocabularies():
    r = Record(id="L-1")
    assert (r.rev, r.derived_from) == (0, ())
    with pytest.raises(ValidationError):
        ProvenanceRef(kind="guess", ref="x", rev=0)
    with pytest.raises(ValidationError):
        EvidenceRef(kind="guess", ref="x")
    assert Placeholder(missing="m").kind == "placeholder"
    assert set(get_args(base.Role)) == {"descriptive", "required", "proposed"}
    assert set(get_args(base.Basis)) == {"source", "inference", "assumption"}
    assert set(get_args(base.Implementation)) == {
        "evidenced",
        "unknown",
        "stated_absent",
        "demonstrated_inadequate",
    }
    kinds = set(get_args(ProvenanceRef.model_fields["kind"].annotation))
    assert kinds == {
        "answer",
        "record",
        "claim",
        "input",
        "deterministic",
        "resolution",
    }


class Setty(Frozen):
    items: SortedSet = frozenset()


def test_sorted_set_dumps_sorted_json_and_round_trips():
    forward = Setty(items=frozenset(["b", "c", "a", "d"]))
    backward = Setty(items=frozenset(["d", "a", "c", "b"]))
    assert forward.model_dump_json() == '{"items":["a","b","c","d"]}'
    assert forward.model_dump_json() == backward.model_dump_json()
    assert Setty.model_validate_json(forward.model_dump_json()) == forward
    assert isinstance(forward.model_dump()["items"], frozenset)


def test_cube_collapses_duplicates_and_accepts_any_iterable():
    c = cube({"X-3": iter(["b", "a", "b"]), "X-1": ("z",)})
    assert c == (
        CubeEntry(var="X-1", values=frozenset({"z"})),
        CubeEntry(var="X-3", values=frozenset({"a", "b"})),
    )
    assert cube({}) == ()


def test_cube_entries_order_by_variable_then_values():
    no = CubeEntry(var="X-1", values=frozenset({"no"}))
    both = CubeEntry(var="X-1", values=frozenset({"no", "yes"}))
    yes = CubeEntry(var="X-1", values=frozenset({"yes"}))
    other = CubeEntry(var="X-2", values=frozenset({"a"}))
    assert sorted([other, yes, both, no]) == [no, both, yes, other]
    assert not no < no
    assert not other < no


def test_an_entry_does_not_order_against_other_types():
    entry = CubeEntry(var="X-1", values=frozenset({"no"}))
    with pytest.raises(TypeError):
        sorted(["X-1", entry])


def test_cubes_sort_by_their_entries():
    yes_first = cube({"X-1": ["no"], "X-2": ["yes"]})
    no_first = cube({"X-1": ["no"], "X-2": ["no"]})
    assert sorted([yes_first, no_first, cube({})]) == [cube({}), no_first, yes_first]


def test_cube_dumps_the_same_bytes_whatever_the_insertion_order():
    one = cube({"X-2": ["no", "yes"], "X-1": ["b", "a"]})
    two = cube({"X-1": ["a", "b"], "X-2": ["yes", "no"]})
    assert [e.model_dump_json() for e in one] == [e.model_dump_json() for e in two]
    assert one[0].model_dump_json() == '{"var":"X-1","values":["a","b"]}'


@pytest.mark.parametrize(
    ("unit", "seconds"),
    [
        ("second", 1),
        ("minute", 60),
        ("hour", 3_600),
        ("day", 86_400),
        ("week", 604_800),
    ],
)
def test_exact_units_give_a_point_interval(unit, seconds):
    assert Duration(amount=3, unit=unit).interval() == Interval(
        lo=3 * seconds, hi=3 * seconds
    )


def test_month_bounds_scale_with_the_amount():
    day = 86_400
    assert Duration(amount=1, unit="month").interval() == Interval(
        lo=28 * day, hi=31 * day
    )
    assert Duration(amount=2, unit="month").interval() == Interval(
        lo=56 * day, hi=62 * day
    )
    assert Duration(amount=0, unit="month").interval() == Interval(lo=0, hi=0)


def test_duration_rejects_an_unknown_unit():
    with pytest.raises(ValidationError):
        Duration(amount=1, unit="year")


def test_add_sums_each_bound():
    month = Duration(amount=1, unit="month").interval()
    week = Duration(amount=1, unit="week").interval()
    assert add(month, week) == Interval(lo=35 * 86_400, hi=38 * 86_400)
    assert add(week, week) == Duration(amount=2, unit="week").interval()


@pytest.mark.parametrize(
    ("a", "b", "outcome"),
    [
        ((1, 2), (3, 4), "lt"),
        ((3, 4), (1, 2), "gt"),
        ((5, 5), (5, 5), "eq"),
        ((1, 3), (2, 4), "unknown"),
        ((1, 2), (2, 3), "unknown"),
        ((2, 3), (1, 2), "unknown"),
        ((5, 5), (5, 6), "unknown"),
        ((4, 6), (4, 6), "unknown"),
        ((1, 9), (4, 5), "unknown"),
        ((4, 5), (1, 9), "unknown"),
        ((0, 0), (0, 1), "unknown"),
    ],
)
def test_compare_outcomes(a, b, outcome):
    assert compare(Interval(lo=a[0], hi=a[1]), Interval(lo=b[0], hi=b[1])) == outcome


@st.composite
def interval_with_member(draw):
    lo = draw(st.integers(0, 1_000))
    span = draw(st.integers(0, 1_000))
    return Interval(lo=lo, hi=lo + span), draw(st.integers(lo, lo + span))


@given(interval_with_member(), interval_with_member())
def test_compare_is_sound_for_every_member_pair(first, second):
    (a, x), (b, y) = first, second
    outcome = compare(a, b)
    assert {"lt": x < y, "gt": x > y, "eq": x == y, "unknown": True}[outcome]
    mirror = {"lt": "gt", "gt": "lt", "eq": "eq", "unknown": "unknown"}
    assert compare(b, a) == mirror[outcome]


# Models that exercise every shape the reference walker follows.


class Grant(Frozen):
    actor: ActorId
    locus: ElementRef
    verbs: SortedSet = frozenset()


class Param(Frozen):
    name: str
    tool_arg: ToolArgId | None = None


class Condition(Frozen):
    beliefs: tuple[BeliefId, ...]


class Wide(Record):
    holder: RespId
    parent: VulnId | None = None
    losses: tuple[LossId, ...] = ()
    alternatives: tuple[tuple[FactorId, ...], ...] = ()
    columns: tuple[tuple[VarId, tuple[str, ...]], ...] = ()
    via: tuple[EntityId, ...] | Placeholder = Placeholder(missing="path")
    uses: Grant | None = None
    params: tuple[Param, ...] = ()
    conditions: Cube | Condition | None = None
    tool_operation: ToolId | Literal["none_bound"] = "none_bound"
    wrapped: Annotated[Grant | Condition, Field(description="either")] | None = None
    risks: tuple[RiskRef, ...] = ()
    spans: tuple[SpanId, ...] = ()
    note: str = ""


def wide(**changes):
    return Wide(id="W-1", holder="R-1", **changes)


def test_reference_fields_name_every_typed_path():
    fields = {(f.path, f.namespace) for f in reference_fields(Wide)}
    assert fields == {
        ("holder", "element"),
        ("parent", "element"),
        ("losses[]", "element"),
        ("alternatives[][]", "element"),
        ("columns[][0]", "element"),
        ("via[]", "element"),
        ("uses.actor", "element"),
        ("uses.locus", "element"),
        ("params[].tool_arg", "tool_arg"),
        ("conditions[].var", "element"),
        ("conditions.beliefs[]", "element"),
        ("tool_operation", "tool"),
        ("wrapped.actor", "element"),
        ("wrapped.locus", "element"),
        ("wrapped.beliefs[]", "element"),
        ("risks[]", "risk"),
        ("spans[]", "span"),
    }


def test_reference_fields_carry_the_alias_prefixes():
    by_path = {f.path: f for f in reference_fields(Wide)}
    assert by_path["holder"] == RefField(
        path="holder", namespace="element", prefixes=("R",)
    )
    assert by_path["spans[]"] == RefField(
        path="spans[]", namespace="span", prefixes=("SP",)
    )
    assert by_path["risks[]"].prefixes == ()
    assert by_path["uses.locus"].prefixes == ()


def test_reference_fields_ignore_untyped_text_and_bookkeeping():
    paths = {f.path for f in reference_fields(Wide)}
    assert not {"id", "rev", "derived_from", "note"} & paths
    assert reference_fields(Record) == ()
    assert reference_fields(Placeholder) == ()


def test_reference_fields_are_stable_in_declaration_order():
    paths = [f.path for f in reference_fields(Wide)]
    assert paths[:4] == ["holder", "parent", "losses[]", "alternatives[][]"]
    assert reference_fields(Wide) == reference_fields(Wide)


def test_references_list_every_id_that_is_present():
    item = wide(
        parent="V-1",
        losses=("L-1", "L-2"),
        alternatives=(("FAC-1", "FAC-2"), (), ("FAC-3",)),
        columns=(("X-1", ("yes", "no")), ("X-2", ("a",))),
        via=("E-1", "E-2"),
        uses=Grant(actor="A-1", locus="IF-1", verbs=frozenset({"read"})),
        params=(Param(name="a", tool_arg="TA-1"), Param(name="b")),
        tool_operation="TL-2",
        risks=("R7",),
        spans=("SP-4",),
    )
    assert references(item) == (
        ("holder", "R-1"),
        ("parent", "V-1"),
        ("losses[]", "L-1"),
        ("losses[]", "L-2"),
        ("alternatives[][]", "FAC-1"),
        ("alternatives[][]", "FAC-2"),
        ("alternatives[][]", "FAC-3"),
        ("columns[][0]", "X-1"),
        ("columns[][0]", "X-2"),
        ("via[]", "E-1"),
        ("via[]", "E-2"),
        ("uses.actor", "A-1"),
        ("uses.locus", "IF-1"),
        ("params[].tool_arg", "TA-1"),
        ("tool_operation", "TL-2"),
        ("risks[]", "R7"),
        ("spans[]", "SP-4"),
    )


def test_references_skip_absent_values_and_placeholders():
    assert references(wide()) == (("holder", "R-1"),)
    assert references(wide(parent=None, uses=None, conditions=None)) == (
        ("holder", "R-1"),
    )
    assert references(wide(via=Placeholder(missing="path"), losses=())) == (
        ("holder", "R-1"),
    )


def test_references_skip_literal_alternatives():
    assert ("tool_operation", "none_bound") not in references(wide())
    assert references(wide(tool_operation="TL-1"))[-1] == ("tool_operation", "TL-1")


def test_references_follow_the_union_member_that_holds_the_value():
    cond = wide(conditions=cube({"X-2": ["a"], "X-1": ["b"]}))
    assert references(cond)[1:] == (
        ("conditions[].var", "X-1"),
        ("conditions[].var", "X-2"),
    )
    belief = wide(conditions=Condition(beliefs=("B-1", "B-2")))
    assert references(belief)[1:] == (
        ("conditions.beliefs[]", "B-1"),
        ("conditions.beliefs[]", "B-2"),
    )
    nested = wide(wrapped=Condition(beliefs=("B-3",)))
    assert references(nested)[1:] == (("wrapped.beliefs[]", "B-3"),)
    grant = wide(wrapped=Grant(actor="A-2", locus="E-9"))
    assert references(grant)[1:] == (
        ("wrapped.actor", "A-2"),
        ("wrapped.locus", "E-9"),
    )


def test_references_are_empty_for_a_record_without_typed_fields():
    assert references(Record(id="L-1")) == ()
    assert references(Placeholder(missing="x")) == ()


class Twin(Record):
    first: tuple[EntityId, ...] | tuple[LossId, ...] = ()


def test_unions_of_tuples_report_each_member_as_a_field():
    fields = {(f.path, f.prefixes) for f in reference_fields(Twin)}
    assert fields == {("first[]", ("E",)), ("first[]", ("L",))}


def make_deps(**changes):
    values = {
        "claims": frozenset({"b|y", "a|x"}),
        "records": (("L-1", 0),),
        "collections": (("q", "d"),),
        "spec_digest": "s",
        "sources": (("doc", "dg"),),
    }
    return QuestionDeps(**{**values, **changes})


def test_deps_digest_is_sha256_of_canonical_json():
    expected = (
        '{"claims":["a|x","b|y"],"collections":[["q","d"]],"records":[["L-1",0]],'
        '"sources":[["doc","dg"]],"spec_digest":"s"}'
    )
    assert deps_digest(make_deps()) == hashlib.sha256(expected.encode()).hexdigest()


def test_default_deps_have_a_fixed_digest():
    expected = (
        '{"claims":[],"collections":[],"records":[],"sources":[],"spec_digest":""}'
    )
    assert deps_digest(QuestionDeps()) == hashlib.sha256(expected.encode()).hexdigest()
    assert len(deps_digest(QuestionDeps())) == 64


def test_deps_digest_ignores_how_the_claim_set_was_built():
    names = [f"s{i}|attr" for i in range(40)]
    forward = make_deps(claims=frozenset(names))
    backward = make_deps(claims=frozenset(reversed(names)))
    assert deps_digest(forward) == deps_digest(backward)
    assert forward.claims == backward.claims


@pytest.mark.parametrize(
    "changes",
    [
        {"claims": frozenset({"a|x"})},
        {"records": (("L-1", 1),)},
        {"records": (("L-2", 0),)},
        {"collections": (("q", "e"),)},
        {"spec_digest": "t"},
        {"sources": (("doc", "dh"),)},
    ],
)
def test_deps_digest_changes_with_every_field(changes):
    assert deps_digest(make_deps(**changes)) != deps_digest(make_deps())


@pytest.mark.parametrize(
    "changes",
    [
        {"claims": frozenset({"a|x"})},
        {"records": (("L-1", 1),)},
        {"collections": (("q", "e"),)},
        {"collections": (("r", "d"),)},
        {"spec_digest": "t"},
        {"sources": (("doc", "dh"),)},
    ],
)
def test_deps_changed_is_true_when_any_field_differs(changes):
    assert deps_changed(make_deps(), make_deps(**changes))
    assert deps_changed(make_deps(**changes), make_deps())


def test_deps_changed_is_false_for_equal_deps_however_they_were_built():
    names = [f"s{i}|attr" for i in range(10)]
    forward = make_deps(claims=frozenset(names))
    backward = make_deps(claims=frozenset(reversed(names)))
    assert not deps_changed(forward, backward)
    assert not deps_changed(make_deps(), make_deps())
