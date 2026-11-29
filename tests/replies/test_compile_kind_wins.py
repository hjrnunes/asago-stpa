"""Tests for the rule that `kind` wins over the fields of the other branches,
for null items in lists and for the literals that a reference field allows."""

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from reply_helpers import (
    BOOKKEEPING,
    Anyone,
    Deep,
    Marked,
    Plain,
    Plan,
    Reasoned,
    answer_of,
    flat,
    reply_text,
)

from asago_stpa.aliasing import AliasError
from asago_stpa.method.registry import by_name
from asago_stpa.method.replies import MissingContext, NotAssessable, Unknown
from asago_stpa.method.structure_sources import AllocateVariablesAnswer
from asago_stpa.replies.compile import (
    RestrictionError,
    _literals_at,
    _schema_at,
    as_context_request,
    decode,
    names_context,
    resolve_child,
    restore_branch,
)
from asago_stpa.replies.schema import model_schema

PLAIN = answer_of(Plain)
PLAN = answer_of(Plan)
DEEP = answer_of(Deep)
REASONED = answer_of(Reasoned)
ANYONE = answer_of(Anyone)
MARKED = answer_of(Marked)

NON_ANSWERS = ("not_applicable", "unknown", "not_assessable", "missing_context")
OWN = {
    "not_applicable": "reason",
    "unknown": "note",
    "not_assessable": "missing_input",
    "missing_context": "needs",
}


def _kept(kind):
    """The envelope fields that the branch `kind` owns."""
    return (OWN[kind], "missing_input") if kind == "missing_context" else (OWN[kind],)


def _recorded(kind, kept):
    """`kept` with the "not given" that a missing_context records when it names
    no missing_input."""
    if kind == "missing_context" and "missing_input" not in kept:
        return {**kept, "missing_input": "not given"}
    return kept


def _ids(values):
    """Ids that mutmut can pass on a command line, whatever the values are."""
    return [f"v{n}" for n, _ in enumerate(values)]


STRANGE = ["text", " text ", "", " ", ["a"], [], {"a": 1}, {}, 0, 3, True, False]


# Rule A: the envelope fields that the branch does not own go, whatever they hold.


@pytest.mark.parametrize("value", STRANGE, ids=_ids(STRANGE))
@pytest.mark.parametrize("field", BOOKKEEPING)
def test_an_answer_drops_every_envelope_field_whatever_it_holds(field, value):
    payload = flat(PLAIN, kind="answer", score=3, **{field: value})
    assert restore_branch(payload, PLAIN) == {"kind": "answer", "score": 3}


@pytest.mark.parametrize("value", STRANGE, ids=_ids(STRANGE))
@pytest.mark.parametrize("kind", NON_ANSWERS)
def test_a_non_answer_drops_the_envelope_fields_it_does_not_own(kind, value):
    others = {name: value for name in BOOKKEEPING if name not in _kept(kind)}
    payload = flat(PLAIN, kind=kind, **{OWN[kind]: "own text"}, **others)
    assert restore_branch(payload, PLAIN) == {
        "kind": kind,
        **_recorded(kind, {OWN[kind]: "own text"}),
    }


@pytest.mark.parametrize("kind", ["answer", *NON_ANSWERS])
def test_a_child_that_fills_every_envelope_field_keeps_only_its_own(kind):
    texts = {"reason": "r", "note": "n", "missing_input": "m", "needs": "spans"}
    payload = flat(PLAIN, kind=kind, score=3 if kind == "answer" else None, **texts)
    own = {name: texts[name] for name in _kept(kind)} if kind in OWN else {"score": 3}
    assert restore_branch(payload, PLAIN) == {"kind": kind, **own}


@pytest.mark.parametrize(
    ("kind", "fields"),
    [
        ("answer", ("reason", "note", "needs", "missing_input")),
        ("not_assessable", ("note", "reason", "needs")),
        ("unknown", ("reason", "missing_input", "needs")),
        ("not_applicable", ("note", "needs")),
        ("missing_context", ("reason", "note")),
    ],
)
def test_each_combination_of_envelope_fields_seen_live_is_read(kind, fields):
    own = {OWN[kind]: "own"} if kind in OWN else {"score": 2}
    payload = flat(PLAIN, kind=kind, **own, **{name: "stray" for name in fields})
    restored = restore_branch(payload, PLAIN)
    assert restored == {"kind": kind, **_recorded(kind, own)}
    assert PLAIN.validate(restored).kind == kind


def test_a_missing_context_child_keeps_the_missing_input_it_names():
    payload = flat(
        PLAIN, kind="missing_context", needs="spans", missing_input="the sentences"
    )
    restored = restore_branch(payload, PLAIN)
    assert restored == {
        "kind": "missing_context",
        "needs": "spans",
        "missing_input": "the sentences",
    }


@pytest.mark.parametrize("source", ["reason", "note"])
def test_a_missing_context_child_names_what_it_lacks_in_another_text_field(source):
    payload = flat(PLAIN, kind="missing_context", needs="spans", **{source: "why"})
    assert restore_branch(payload, PLAIN) == {
        "kind": "missing_context",
        "needs": "spans",
        "missing_input": "why",
    }


def test_an_envelope_field_that_the_content_owns_stays_under_an_answer():
    payload = flat(REASONED, kind="answer", reason="because", score=2, note="x")
    restored = restore_branch(payload, REASONED)
    assert restored == {"kind": "answer", "reason": "because", "score": 2}
    assert REASONED.validate(restored).reason == "because"


def test_an_envelope_field_that_the_content_owns_goes_under_a_branch_without_it():
    payload = flat(REASONED, kind="unknown", note="n", reason="because", score=2)
    restored = restore_branch(payload, REASONED)
    assert restored == {"kind": "unknown", "note": "n", "score": 2}


@pytest.mark.parametrize("value", ["because", ["a"]])
def test_an_envelope_field_the_branch_owns_keeps_its_value(value):
    payload = flat(PLAIN, kind="not_applicable", reason=value, note="n")
    assert restore_branch(payload, PLAIN) == {"kind": "not_applicable", "reason": value}


def test_an_envelope_name_below_the_top_level_stays():
    row = {"tool": "T1", "reason": "x", "note": ""}
    restored = restore_branch(flat(DEEP, kind="answer", rows=[row]), DEEP)
    assert restored["rows"] == [row]


@pytest.mark.parametrize("kind", ["bogus", None, 3, "Answer", ""])
def test_without_a_branch_the_envelope_fields_stay(kind):
    payload = flat(PLAIN, kind=kind, note="n", reason="r", needs="spans")
    restored = restore_branch(payload, PLAIN)
    expected = {"note": "n", "reason": "r", "needs": "spans"}
    assert restored == (expected if kind is None else {"kind": kind, **expected})


# Rule A2: under a non-answer, a field the branch lacks goes when it says nothing.

IDLE = ["", " ", "\t", [], {}, False]


@pytest.mark.parametrize("value", IDLE, ids=_ids(IDLE))
@pytest.mark.parametrize("kind", NON_ANSWERS)
def test_a_non_answer_drops_an_empty_field_that_it_lacks(kind, value):
    payload = {**flat(PLAIN, kind=kind, **{OWN[kind]: "own"}), "existing": value}
    assert restore_branch(payload, PLAIN) == {
        "kind": kind,
        **_recorded(kind, {OWN[kind]: "own"}),
    }


@pytest.mark.parametrize("kind", NON_ANSWERS)
def test_a_non_answer_drops_a_field_that_repeats_its_kind(kind):
    payload = {**flat(PLAIN, kind=kind, **{OWN[kind]: "own"}), "status": kind}
    assert restore_branch(payload, PLAIN) == {
        "kind": kind,
        **_recorded(kind, {OWN[kind]: "own"}),
    }


SAYS = ["answer", "Unknown", "unknown ", "other", "x", ["x"], {"a": 1}, True, 0, 1, 0.0]


@pytest.mark.parametrize("value", SAYS, ids=_ids(SAYS))
def test_a_non_answer_keeps_a_field_it_lacks_that_says_something(value):
    payload = {**flat(PLAIN, kind="unknown", note="n"), "status": value}
    restored = restore_branch(payload, PLAIN)
    assert restored == {"kind": "unknown", "note": "n", "status": value}
    assert type(restored["status"]) is type(value)
    with pytest.raises(ValidationError) as caught:
        PLAIN.validate(restored)
    assert [item["type"] for item in caught.value.errors()] == ["extra_forbidden"]


def test_a_non_answer_keeps_the_content_of_the_answer_that_it_lacks():
    payload = flat(PLAN, kind="unknown", note="n", steps=[{"action": "CA-1"}])
    restored = restore_branch(payload, PLAN)
    assert restored == {"kind": "unknown", "note": "n", "steps": [{"action": "CA-1"}]}
    with pytest.raises(ValidationError):
        PLAN.validate(restored)


def test_a_non_answer_loses_an_empty_content_field_of_the_answer():
    payload = flat(PLAN, kind="not_assessable", missing_input="m", steps=[], text="")
    assert restore_branch(payload, PLAN) == {
        "kind": "not_assessable",
        "missing_input": "m",
    }


@pytest.mark.parametrize("kind", NON_ANSWERS)
def test_a_non_answer_keeps_an_empty_field_inside_the_branch_own_field(kind):
    payload = flat(PLAIN, kind=kind, **{OWN[kind]: ""})
    assert restore_branch(payload, PLAIN) == {
        "kind": kind,
        **_recorded(kind, {OWN[kind]: ""}),
    }


# Rule A3: under an answer, an unknown field is judged by its value alone.


@pytest.mark.parametrize("value", [[], {}, False, "answer", "x", ["x"], 0, True])
def test_an_answer_keeps_an_unknown_field_that_is_no_blank_string(value):
    payload = {**flat(PLAIN, kind="answer", score=3), "existing": value}
    restored = restore_branch(payload, PLAIN)
    assert restored == {"kind": "answer", "score": 3, "existing": value}
    with pytest.raises(ValidationError) as caught:
        PLAIN.validate(restored)
    assert [item["type"] for item in caught.value.errors()] == ["extra_forbidden"]


@pytest.mark.parametrize("blank", ["", " ", "\n\t"])
def test_an_answer_drops_an_unknown_field_that_is_a_blank_string(blank):
    payload = {**flat(PLAIN, kind="answer", score=3), "existing": blank}
    assert restore_branch(payload, PLAIN) == {"kind": "answer", "score": 3}


def test_an_unknown_field_under_an_answer_fails_validation_with_the_field_name():
    payload = {**flat(PLAIN, kind="answer", score=3), "status": "done"}
    with pytest.raises(ValidationError) as caught:
        PLAIN.validate(restore_branch(payload, PLAIN))
    (item,) = caught.value.errors()
    assert (item["type"], item["loc"]) == ("extra_forbidden", ("answer", "status"))


@given(
    st.dictionaries(
        st.sampled_from(BOOKKEEPING),
        st.recursive(
            st.none() | st.booleans() | st.integers() | st.text(),
            lambda inner: (
                st.lists(inner, max_size=3)
                | st.dictionaries(st.text(max_size=3), inner, max_size=3)
            ),
            max_leaves=6,
        ),
    )
)
def test_no_value_of_an_envelope_field_reaches_an_answer(fields):
    payload = {**flat(PLAIN, kind="answer", score=3), **fields}
    assert restore_branch(payload, PLAIN) == {"kind": "answer", "score": 3}


@given(
    st.sampled_from(NON_ANSWERS[:3]),
    st.dictionaries(
        st.sampled_from(BOOKKEEPING),
        st.none() | st.booleans() | st.integers() | st.text() | st.lists(st.text()),
    ),
    st.text(min_size=1).filter(lambda text: text.strip()),
)
def test_a_non_answer_keeps_its_own_field_and_nothing_of_the_others(
    kind, fields, own_text
):
    others = {name: v for name, v in fields.items() if name not in _kept(kind)}
    payload = {**flat(PLAIN, kind=kind), **others, OWN[kind]: own_text}
    assert restore_branch(payload, PLAIN) == {"kind": kind, OWN[kind]: own_text}


# Rule B: a null item of a list goes unless the item type admits null.


def test_a_null_item_of_a_list_of_strings_goes():
    payload = flat(MARKED, kind="answer", names=[None, "a", None, "b"])
    assert restore_branch(payload, MARKED)["names"] == ["a", "b"]


def test_a_list_that_holds_only_nulls_becomes_empty():
    assert restore_branch(flat(MARKED, kind="answer", names=[None]), MARKED) == {
        "kind": "answer",
        "names": [],
    }


def test_a_null_item_goes_from_a_list_of_references():
    payload = flat(PLAN, kind="answer", steps=[], losses=[None, "n1", "L-1", None])
    assert restore_branch(payload, PLAN)["losses"] == ["n1", "L-1"]


def test_a_null_item_goes_from_a_list_inside_a_list_of_objects():
    row = {"tool": "T1", "cells": [[None, "S1"], [None], []], "inner": None}
    restored = restore_branch(flat(DEEP, kind="answer", rows=[row]), DEEP)
    assert restored["rows"] == [
        {"tool": "T1", "cells": [["S1"], [], []], "inner": None}
    ]


def test_a_null_inner_list_of_a_list_of_lists_goes():
    row = {"tool": "T1", "cells": [None, ["S1"], None]}
    restored = restore_branch(flat(DEEP, kind="answer", rows=[row]), DEEP)
    assert restored["rows"] == [{"tool": "T1", "cells": [["S1"]]}]


def test_a_null_item_goes_from_a_list_of_the_nested_object_of_a_list():
    rows = [{"spans": [None, "S1"]}, {"spans": [None]}]
    restored = restore_branch(
        flat(MARKED, kind="answer", names=["a"], rows=rows), MARKED
    )
    assert restored["rows"] == [{"spans": ["S1"]}, {"spans": []}]


def test_a_null_item_stays_where_the_item_type_admits_null():
    payload = flat(MARKED, kind="answer", names=["a"], marks=[None, "m", None])
    assert restore_branch(payload, MARKED)["marks"] == [None, "m", None]
    assert MARKED.validate(restore_branch(payload, MARKED)).marks == (None, "m", None)


def test_a_null_item_stays_where_the_item_schema_says_nothing():
    payload = flat(MARKED, kind="answer", names=["a"], loose=[None, 1, None])
    assert restore_branch(payload, MARKED)["loose"] == [None, 1, None]


def test_a_null_item_stays_in_a_field_the_model_lacks():
    payload = {**flat(PLAIN, kind="answer", score=3), "extra": [None, "x", None]}
    assert restore_branch(payload, PLAIN)["extra"] == [None, "x", None]


def test_a_list_left_too_short_fails_validation():
    restored = restore_branch(flat(MARKED, kind="answer", names=[None]), MARKED)
    with pytest.raises(ValidationError) as caught:
        MARKED.validate(restored)
    (item,) = caught.value.errors()
    assert (item["type"], item["loc"]) == ("too_short", ("answer", "names"))


def test_a_list_that_keeps_enough_items_validates_once_the_nulls_go():
    restored = restore_branch(flat(MARKED, kind="answer", names=[None, "a"]), MARKED)
    assert MARKED.validate(restored).names == ("a",)


def test_other_falsy_items_stay_in_a_list():
    payload = {**flat(PLAIN, kind="answer", score=3), "extra": [0, "", False, []]}
    assert restore_branch(payload, PLAIN)["extra"] == [0, "", False, []]
    payload = flat(MARKED, kind="answer", names=["", "a"])
    assert restore_branch(payload, MARKED)["names"] == ["", "a"]


@given(st.lists(st.none() | st.text(max_size=3), max_size=8))
def test_dropping_nulls_keeps_the_other_items_in_order(items):
    restored = restore_branch(flat(MARKED, kind="answer", names=items), MARKED)
    assert restored["names"] == [item for item in items if item is not None]


@given(st.lists(st.none() | st.text(max_size=3), max_size=8))
def test_a_list_that_admits_null_is_never_changed(items):
    restored = restore_branch(flat(MARKED, kind="answer", marks=items), MARKED)
    assert restored["marks"] == items


# Rule D: a literal that the content model allows is no alias.


def _anyone(**fields):
    return {"kind": "answer", **fields}


def test_a_literal_beside_an_id_is_no_alias(pay_aliases):
    model = resolve_child(ANYONE, _anyone(subject="system"), pay_aliases)
    assert model == Anyone(kind="answer", subject="system")


def test_an_alias_beside_a_literal_still_resolves(pay_aliases):
    model = resolve_child(ANYONE, _anyone(subject="CA-1"), pay_aliases)
    assert model.subject == "CA-1"


@pytest.mark.parametrize(
    "text", ["not-an-alias", "System", "SYSTEM", " system", "system ", "systems", ""]
)
def test_a_text_that_is_not_the_literal_must_be_an_alias(text, pay_aliases):
    with pytest.raises(AliasError) as error:
        resolve_child(ANYONE, _anyone(subject=text), pay_aliases)
    assert (error.value.alias, error.value.expected) == (text, "element")


def test_a_literal_is_allowed_only_in_the_field_that_names_it(pay_aliases):
    with pytest.raises(AliasError) as error:
        resolve_child(ANYONE, _anyone(subject="system", backup="system"), pay_aliases)
    assert error.value.alias == "system"
    with pytest.raises(AliasError):
        resolve_child(ANYONE, _anyone(subject="system", peers=["system"]), pay_aliases)


def test_every_literal_of_an_enum_is_allowed_in_a_list(pay_aliases):
    payload = _anyone(subject="system", peers=["all", "CA-1", "none"])
    assert resolve_child(ANYONE, payload, pay_aliases).peers == ("all", "CA-1", "none")
    with pytest.raises(AliasError):
        resolve_child(ANYONE, _anyone(subject="system", peers=["some"]), pay_aliases)


def test_a_literal_is_allowed_in_a_nested_object_and_a_list_of_them(pay_aliases):
    payload = _anyone(
        subject="CA-1",
        where={"subject": "system"},
        places=[{"subject": "system"}, {"subject": "CA-1"}],
    )
    model = resolve_child(ANYONE, payload, pay_aliases)
    assert model.where is not None and model.where.subject == "system"
    assert [place.subject for place in model.places] == ["system", "CA-1"]
    bad = _anyone(subject="CA-1", places=[{"subject": "system"}, {"subject": "zz"}])
    with pytest.raises(AliasError) as error:
        resolve_child(ANYONE, bad, pay_aliases)
    assert error.value.alias == "zz"


def test_a_handle_still_names_a_new_element(pay_aliases):
    plan = {"kind": "answer", "steps": [], "owner": "n1", "losses": ["n2"]}
    assert resolve_child(PLAN, plan, pay_aliases).owner == "n1"
    with pytest.raises(AliasError):
        resolve_child(PLAN, {**plan, "owner": "system"}, pay_aliases)


def test_a_literal_does_not_reach_a_reference_that_allows_none(pay_aliases):
    with pytest.raises(AliasError):
        resolve_child(
            PLAN,
            {"kind": "answer", "steps": [], "text": "x", "owner": "all"},
            pay_aliases,
        )


def test_an_alias_of_another_namespace_is_still_refused_beside_a_literal(pay_aliases):
    with pytest.raises(AliasError) as error:
        resolve_child(ANYONE, _anyone(subject="S1"), pay_aliases)
    assert (error.value.alias, error.value.expected, error.value.actual) == (
        "S1",
        "element",
        "span",
    )


def test_a_literal_the_restriction_does_not_list_is_refused(pay_aliases):
    with pytest.raises(RestrictionError):
        resolve_child(
            ANYONE, _anyone(subject="system"), pay_aliases, (("subject", ("CA-1",)),)
        )
    allowed = (("subject", ("CA-1", "system")),)
    model = resolve_child(ANYONE, _anyone(subject="system"), pay_aliases, allowed)
    assert model.subject == "system"


def test_allocate_variables_takes_system_end_to_end(pay_aliases):
    answer = by_name("allocate_variables").answer
    child = flat(answer, kind="answer", subject="system")
    reply = decode(reply_text(c1=child), ("c1",))
    assert isinstance(reply, dict)
    restored = restore_branch(reply["children"]["c1"], answer)
    assert restored == {"kind": "answer", "subject": "system"}
    resolved = resolve_child(answer, restored, pay_aliases)
    assert resolved == AllocateVariablesAnswer(kind="answer", subject="system")


def test_allocate_variables_still_refuses_a_text_that_is_no_alias(pay_aliases):
    answer = by_name("allocate_variables").answer
    child = flat(answer, kind="answer", subject="not-an-alias")
    restored = restore_branch(child, answer)
    with pytest.raises(AliasError) as error:
        resolve_child(answer, restored, pay_aliases)
    assert error.value.alias == "not-an-alias"


# The literals of a schema, read at a path.

SCHEMA = model_schema(Anyone)


@pytest.mark.parametrize(
    ("steps", "literals"),
    [
        (("subject",), {"system"}),
        (("peers", "[]"), {"all", "none"}),
        (("where", "subject"), {"system"}),
        (("places", "[]", "subject"), {"system"}),
        (("backup",), set()),
        (("kind",), {"answer"}),
        (("nowhere",), set()),
        (("peers", "[]", "deeper"), set()),
        (("subject", "[]"), set()),
        (("where", "[]", "subject"), set()),
        ((), set()),
    ],
)
def test_the_literals_at_a_path_are_the_const_and_enum_texts_of_its_field(
    steps, literals
):
    assert _literals_at(SCHEMA, steps) == frozenset(literals)


@pytest.mark.parametrize(
    ("schema", "literals"),
    [
        ({"const": "a"}, {"a"}),
        ({"enum": ["a", "b"]}, {"a", "b"}),
        ({"enum": ["a", None, 3, True]}, {"a"}),
        ({"const": 3}, set()),
        ({"type": "string"}, set()),
        ({"anyOf": [{"type": "string"}, {"const": "s"}, {"enum": ["t"]}]}, {"s", "t"}),
        ({"anyOf": [{"type": "string", "pattern": "^n"}, {"type": "null"}]}, set()),
        ({"enum": ["a"], "anyOf": [{"const": "b"}]}, {"a", "b"}),
        ({}, set()),
    ],
)
def test_the_literals_of_a_schema_are_the_texts_of_its_branches(schema, literals):
    assert _literals_at(schema, ()) == frozenset(literals)


def test_the_schema_at_a_path_is_the_schema_of_its_field():
    assert _schema_at(SCHEMA, ()) is SCHEMA
    assert _schema_at(SCHEMA, ("kind",)) == SCHEMA["properties"]["kind"]
    places = SCHEMA["properties"]["places"]["items"]
    assert (
        _schema_at(SCHEMA, ("places", "[]", "subject"))
        == (places["properties"]["subject"])
    )
    assert _schema_at(SCHEMA, ("where", "subject", "x")) == {}
    assert _schema_at(SCHEMA, ("peers", "subject")) == {}
    assert _schema_at(SCHEMA, ("subject", "[]")) == {}
    assert _schema_at(SCHEMA, ("subject", "[]", "x")) == {}


# Replies shaped like the live ones, end to end.


def _read(name, child, aliases):
    answer = by_name(name).answer
    reply = decode(reply_text(c1=child), ("c1",))
    assert isinstance(reply, dict)
    restored = restore_branch(reply["children"]["c1"], answer)
    return resolve_child(answer, restored, aliases)


def test_an_answer_with_text_in_the_envelope_fields_is_read(pay_aliases):
    answer = by_name("identify_beliefs").answer
    belief = {"handle": "n1", "represents": ["CA-1"], "values": ["open", "shut"]}
    child = flat(
        answer,
        kind="answer",
        beliefs=[belief],
        reason="The beliefs follow from the text.",
        note="Two values.",
        needs="spans",
    )
    model = _read("identify_beliefs", child, pay_aliases)
    assert model.kind == "answer"
    assert model.beliefs[0].values == ("open", "shut")


def test_a_not_assessable_child_that_echoes_the_other_fields_is_read(pay_aliases):
    answer = by_name("identify_beliefs").answer
    child = {
        **flat(
            answer,
            kind="not_assessable",
            missing_input="the controller of the loop",
            note="Not stated.",
            reason="No text names it.",
            needs="spans",
            beliefs=[],
        ),
        "status": "not_assessable",
        "existing": [],
        "variables": [],
        "withdrawable": False,
    }
    model = _read("identify_beliefs", child, pay_aliases)
    assert model == NotAssessable(
        kind="not_assessable", missing_input="the controller of the loop"
    )


def test_an_unknown_child_with_the_other_envelope_fields_is_read(pay_aliases):
    answer = by_name("identify_beliefs").answer
    child = flat(
        answer,
        kind="unknown",
        note="Unclear.",
        reason="r",
        missing_input="m",
        needs="x",
    )
    assert _read("identify_beliefs", child, pay_aliases) == Unknown(
        kind="unknown", note="Unclear."
    )


def test_a_missing_context_child_with_the_other_envelope_fields_is_read(pay_aliases):
    answer = by_name("identify_beliefs").answer
    child = flat(
        answer,
        kind="missing_context",
        needs="spans",
        reason="r",
        note="n",
        missing_input="m",
    )
    assert _read("identify_beliefs", child, pay_aliases) == MissingContext(
        kind="missing_context", needs="spans", missing_input="m"
    )


def test_a_child_that_says_something_under_a_non_answer_kind_is_still_refused(
    pay_aliases,
):
    answer = by_name("identify_beliefs").answer
    belief = {"handle": "n1", "represents": ["CA-1"], "values": ["open"]}
    child = flat(answer, kind="unknown", note="n", beliefs=[belief])
    with pytest.raises(ValidationError):
        _read("identify_beliefs", child, pay_aliases)


def test_a_control_action_with_a_null_span_is_read(pay_aliases):
    answer = by_name("identify_control_actions").answer
    action = {
        "handle": "n1",
        "label": "Open the valve",
        "temporality": "discrete",
        "is_stop_command": False,
        "confirms": None,
        "spans": [None],
    }
    other = {**action, "handle": "n2", "spans": ["S1", None]}
    child = flat(answer, kind="answer", actions=[action, other], reason="", note="")
    model = _read("identify_control_actions", child, pay_aliases)
    assert [item.spans for item in model.actions] == [(), ("SP-1",)]


# A non-answer that names an offered kind of context asks for it.

OFFERED = ("spans", "tool_schema")


@pytest.mark.parametrize("kind", ["not_assessable", "unknown"])
@pytest.mark.parametrize("needs", OFFERED)
def test_a_non_answer_that_names_an_offered_kind_asks_for_it(kind, needs):
    payload = flat(PLAIN, kind=kind, needs=needs, **{OWN[kind]: "text"})
    asked = as_context_request(payload, OFFERED, ())
    assert asked == {**payload, "kind": "missing_context", "missing_input": "text"}
    restored = restore_branch(asked, PLAIN)
    assert restored == {
        "kind": "missing_context",
        "needs": needs,
        "missing_input": "text",
    }
    assert PLAIN.validate(restored) == MissingContext(
        kind="missing_context", needs=needs, missing_input="text"
    )


@pytest.mark.parametrize("kind", ["not_assessable", "unknown"])
def test_a_non_answer_that_asks_without_text_names_the_kind_it_needs(kind):
    payload = flat(PLAIN, kind=kind, needs="spans", reason=" ")
    asked = as_context_request(payload, OFFERED, ())
    assert asked["missing_input"] == "spans"


@pytest.mark.parametrize(
    ("field", "other"),
    [("missing_input", "note"), ("note", "reason")],
)
def test_an_ask_reads_the_first_text_of_the_non_answer(field, other):
    payload = flat(PLAIN, kind="unknown", needs="spans", **{field: "x", other: "y"})
    assert as_context_request(payload, OFFERED, ())["missing_input"] == "x"


def test_an_ask_reads_the_reason_when_no_other_text_is_there():
    payload = flat(PLAIN, kind="unknown", needs="spans", reason="x")
    assert as_context_request(payload, OFFERED, ())["missing_input"] == "x"


@pytest.mark.parametrize("kind", ["not_assessable", "unknown"])
def test_a_kind_the_view_already_shows_leaves_the_non_answer(kind):
    payload = flat(PLAIN, kind=kind, needs="spans", **{OWN[kind]: "text"})
    assert as_context_request(payload, OFFERED, ("spans",)) is payload
    other = as_context_request(payload, OFFERED, ("tool_schema",))
    assert other["kind"] == "missing_context"


@pytest.mark.parametrize("kind", ["not_assessable", "unknown"])
@pytest.mark.parametrize(
    "needs", [None, "", " ", "\n", "access_evidence", 3, ["spans"]]
)
def test_a_needs_that_names_no_offered_kind_leaves_the_non_answer(kind, needs):
    payload = flat(PLAIN, kind=kind, needs=needs, **{OWN[kind]: "text"})
    assert as_context_request(payload, OFFERED, ()) is payload
    assert restore_branch(payload, PLAIN) == {"kind": kind, OWN[kind]: "text"}


@pytest.mark.parametrize("kind", ["not_applicable", "missing_context", "answer", None])
def test_only_not_assessable_and_unknown_are_read_as_a_request(kind):
    payload = flat(PLAIN, kind=kind, needs="spans")
    assert as_context_request(payload, OFFERED, ()) is payload


@pytest.mark.parametrize(
    ("payload", "named"),
    [
        ({"kind": "unknown", "needs": "spans"}, True),
        ({"kind": "not_assessable", "needs": " x "}, True),
        ({"kind": "unknown", "needs": " "}, False),
        ({"kind": "unknown", "needs": None}, False),
        ({"kind": "unknown"}, False),
        ({"kind": "not_applicable", "needs": "spans"}, False),
        ({"needs": "spans"}, False),
    ],
)
def test_a_non_answer_names_context_with_a_text_in_needs(payload, named):
    assert names_context(payload) is named


@given(
    kind=st.sampled_from(["answer", *NON_ANSWERS, "bogus", None]),
    needs=st.one_of(st.none(), st.sampled_from([*OFFERED, "", " ", "other"])),
    offered=st.sets(st.sampled_from([*OFFERED, "other"])),
    widened=st.sets(st.sampled_from([*OFFERED, "other"])),
)
def test_a_child_changes_only_its_kind_and_only_to_missing_context(
    kind, needs, offered, widened
):
    payload = {"kind": kind, "needs": needs, "note": "n"}
    read = as_context_request(payload, offered, widened)
    asks = (
        kind in ("unknown", "not_assessable")
        and needs in offered
        and needs not in widened
    )
    assert read == ({**payload, "kind": "missing_context"} if asks else payload)


def test_an_unknown_field_under_an_answer_is_still_refused(pay_aliases):
    answer = by_name("allocate_variables").answer
    child = {**flat(answer, kind="answer", subject="system"), "variables": ["x"]}
    with pytest.raises(ValidationError) as caught:
        _read("allocate_variables", child, pay_aliases)
    assert caught.value.errors()[0]["type"] == "extra_forbidden"
