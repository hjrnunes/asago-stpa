"""Tests for reply decoding, branch restoring and alias resolution."""

import asyncio
import pickle

import pytest
from pydantic import ValidationError
from reply_helpers import (
    Binding,
    CitesRisk,
    Deep,
    Plain,
    Plan,
    Reasoned,
    Step,
    answer_of,
    flat,
    rendered,
    reply_text,
    step,
)

from asago_stpa.acquire.protocol import (
    Acquirer,
    ChildInfo,
    RenderedRequest,
    Submission,
    TransportError,
    Usage,
)
from asago_stpa.aliasing import AliasError
from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.method.replies import MissingContext, NotApplicable, Unknown
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.replies.compile import (
    DecodeFailure,
    RestrictionError,
    decode,
    resolve_child,
    restore_branch,
)

JUDGEMENT = tuple(spec for spec in ACTION_SPECS if spec.kind == "judgement")
EXTENDED = tuple(spec for spec in JUDGEMENT if spec.allowed_extensions)
PLAN = answer_of(Plan)
PLAIN = answer_of(Plain)
CITES = answer_of(CitesRisk)
DEEP = answer_of(Deep)
BINDING = answer_of(Binding)
REASONED = answer_of(Reasoned)


# decode.


def test_a_reply_with_a_children_object_decodes_to_its_dict():
    raw = reply_text(c1={"kind": "unknown", "note": "x"}, c2={})
    assert decode(raw, ("c1", "c2")) == {
        "children": {"c1": {"kind": "unknown", "note": "x"}, "c2": {}}
    }


def test_decode_keeps_every_top_level_key_and_an_empty_children_object():
    assert decode('{"children": {}, "extra": [1]}', ("c1",)) == {
        "children": {},
        "extra": [1],
    }


def test_a_reply_that_is_not_json_fails_with_the_parser_message():
    failure = decode("not json {", ("c1",), "req-9")
    assert failure == DecodeFailure(
        request_id="req-9", problems=("Expecting value at line 1, column 1",)
    )


def test_the_position_of_the_parse_error_is_part_of_the_problem():
    failure = decode('{"children":\n  {"c1": }}', ("c1",))
    assert isinstance(failure, DecodeFailure)
    assert failure.problems == ("Expecting value at line 2, column 10",)


@pytest.mark.parametrize("raw", ["", "   ", "{", '{"children": {"c1": }', "nul"])
def test_text_that_stops_or_never_starts_is_a_failure(raw):
    failure = decode(raw, ("c1",))
    assert isinstance(failure, DecodeFailure)
    assert len(failure.problems) == 1 and failure.problems[0]


def test_a_failure_has_an_empty_request_id_unless_one_is_given():
    failure = decode("[", ("c1",))
    assert isinstance(failure, DecodeFailure) and failure.request_id == ""


@pytest.mark.parametrize(
    "raw", ["[1, 2]", "3", "null", "true", '"text"', "NaN", "[]", '[{"children": {}}]']
)
def test_json_that_is_not_an_object_is_a_failure(raw):
    assert decode(raw, ("c1",), "r") == DecodeFailure(
        request_id="r", problems=("the reply is not a JSON object",)
    )


@pytest.mark.parametrize(
    "raw",
    [
        '{"answers": {}}',
        "{}",
        '{"children": null}',
        '{"children": []}',
        '{"children": "c1"}',
        '{"children": 3}',
        '{"Children": {}}',
    ],
)
def test_an_object_without_a_children_object_is_a_failure(raw):
    assert decode(raw, ("c1", "c2"), "r") == DecodeFailure(
        request_id="r",
        problems=("the reply needs a 'children' object with the keys c1, c2",),
    )


def test_a_reply_nested_too_deeply_is_a_failure():
    failure = decode("[" * 200_000, ("c1",))
    assert failure == DecodeFailure(
        request_id="", problems=("the reply is nested too deeply",)
    )


def test_decode_returns_a_failure_object_that_is_frozen():
    failure = decode("[", ("c1",))
    with pytest.raises(ValidationError):
        failure.request_id = "x"  # type: ignore[union-attr]


# restore_branch.


def test_an_answer_keeps_its_content_and_drops_the_wire_nulls():
    payload = flat(PLAIN, kind="answer", score=3)
    assert restore_branch(payload, PLAIN) == {"kind": "answer", "score": 3}


def test_a_null_of_a_field_with_a_default_is_dropped_so_the_default_applies():
    payload = flat(PLAN, kind="answer", steps=[])
    restored = restore_branch(payload, PLAN)
    assert restored == {"kind": "answer", "steps": [], "owner": None}
    assert PLAN.validate(restored) == Plan(kind="answer", steps=())


def test_a_null_of_a_required_field_stays_so_validation_fails():
    restored = restore_branch(flat(PLAIN, kind="answer"), PLAIN)
    assert restored == {"kind": "answer", "score": None}
    with pytest.raises(ValidationError):
        PLAIN.validate(restored)


def test_a_nullable_field_keeps_its_null():
    restored = restore_branch(flat(PLAN, kind="answer", steps=[], owner=None), PLAN)
    assert "owner" in restored and restored["owner"] is None


def test_nested_nulls_follow_the_same_rule():
    nested = step(tool=None, args=None, label=None)
    restored = restore_branch(flat(PLAN, kind="answer", steps=[nested]), PLAN)
    assert restored["steps"] == [{"action": "CA-1", "tool": None, "label": None}]
    assert PLAN.validate(restored).steps == (Step(action="CA-1"),)


def test_a_null_in_a_required_nested_field_stays():
    nested = step(action=None)
    restored = restore_branch(flat(PLAN, kind="answer", steps=[nested]), PLAN)
    assert restored["steps"] == [
        {"action": None, "tool": None, "args": [], "label": None}
    ]


def test_lists_of_lists_and_lists_of_scalars_pass_through():
    payload = flat(
        PLAN, kind="answer", steps=[], grid=[["X-1"], []], losses=["n1", None]
    )
    restored = restore_branch(payload, PLAN)
    assert restored["grid"] == [["X-1"], []]
    assert restored["losses"] == ["n1", None]


def test_a_nested_object_in_an_optional_field_is_restored():
    nested = {"tool": "T1", "cells": None, "inner": {"risk": None, "spans": None}}
    payload = flat(DEEP, kind="answer", rows=[nested, {"tool": "T2", "cells": [None]}])
    restored = restore_branch(payload, DEEP)
    assert restored["rows"] == [
        {"tool": "T1", "inner": {"risk": None}},
        {"tool": "T2", "cells": [None]},
    ]
    assert restored["kind"] == "answer" and restored["top"] is None


def test_a_list_of_objects_inside_an_optional_object_is_restored():
    payload = flat(
        DEEP,
        kind="answer",
        rows=[{"tool": "T1", "inner": {"risk": "R1", "spans": None}}],
    )
    restored = restore_branch(payload, DEEP)
    assert restored["rows"] == [{"tool": "T1", "inner": {"risk": "R1"}}]


@pytest.mark.parametrize(
    ("kind", "fields", "kept"),
    [
        ("not_applicable", {"reason": "out of scope"}, {"reason": "out of scope"}),
        ("unknown", {"note": "no data"}, {"note": "no data"}),
        ("not_assessable", {"missing_input": "tools"}, {"missing_input": "tools"}),
        ("missing_context", {"needs": "spans"}, {"needs": "spans"}),
    ],
)
def test_a_non_answer_keeps_only_its_own_field(kind, fields, kept):
    payload = flat(PLAIN, kind=kind, **fields)
    restored = restore_branch(payload, PLAIN)
    assert restored == {"kind": kind, **kept}
    assert PLAIN.validate(restored).kind == kind


def test_a_non_answer_with_a_null_in_its_own_field_keeps_it():
    payload = flat(PLAIN, kind="unknown")
    restored = restore_branch(payload, PLAIN)
    assert restored == {"kind": "unknown", "note": None}
    with pytest.raises(ValidationError):
        PLAIN.validate(restored)


def test_a_value_of_another_branch_is_kept_so_validation_rejects_it():
    payload = flat(PLAIN, kind="unknown", note="x", reason="y", score=1)
    restored = restore_branch(payload, PLAIN)
    assert restored == {"kind": "unknown", "note": "x", "reason": "y", "score": 1}
    with pytest.raises(ValidationError):
        PLAIN.validate(restored)


def test_a_field_the_model_lacks_loses_its_nulls_at_every_depth():
    payload = {
        "kind": "unknown",
        "note": "x",
        "extra": [{"a": None, "b": 1}, [None, {"c": None}], 4],
    }
    restored = restore_branch(payload, PLAIN)
    assert restored == {
        "kind": "unknown",
        "note": "x",
        "extra": [{"b": 1}, [None, {}], 4],
    }


def test_a_field_the_content_shares_with_the_wire_is_kept_for_an_answer():
    payload = flat(REASONED, kind="answer", reason="because", score=2)
    assert restore_branch(payload, REASONED) == {
        "kind": "answer",
        "reason": "because",
        "score": 2,
    }


def test_the_shared_field_belongs_to_the_not_applicable_branch_too():
    payload = flat(REASONED, kind="not_applicable", reason="none apply")
    assert restore_branch(payload, REASONED) == {
        "kind": "not_applicable",
        "reason": "none apply",
    }


def test_the_shared_field_of_another_branch_is_dropped_when_null():
    payload = flat(REASONED, kind="unknown", note="x")
    assert restore_branch(payload, REASONED) == {"kind": "unknown", "note": "x"}


@pytest.mark.parametrize("kind", ["bogus", None, 3, ["answer"]])
def test_an_unknown_kind_drops_every_null_and_keeps_the_rest(kind):
    payload = flat(PLAIN, kind=kind, note="n")
    restored = restore_branch(payload, PLAIN)
    assert restored == ({"note": "n"} if kind is None else {"kind": kind, "note": "n"})
    with pytest.raises(ValidationError):
        PLAIN.validate(restored)


def test_a_payload_without_a_kind_loses_its_nulls():
    assert restore_branch({"score": 1, "note": None}, PLAIN) == {"score": 1}


def test_restoring_leaves_the_payload_untouched():
    payload = flat(PLAN, kind="answer", steps=[step(args=None)])
    before = repr(payload)
    restore_branch(payload, PLAN)
    assert repr(payload) == before


def test_a_restored_answer_round_trips_through_validation():
    payload = flat(
        PLAN,
        kind="answer",
        steps=[step(tool="T2", args=["T2.a1"], label="send")],
        losses=["L-1", "n2"],
        owner="n1",
        grid=[["X-1"]],
        text="free",
    )
    model = PLAN.validate(restore_branch(payload, PLAN))
    assert model == Plan(
        kind="answer",
        steps=(Step(action="CA-1", tool="T2", args=("T2.a1",), label="send"),),
        losses=("L-1", "n2"),
        owner="n1",
        grid=(("X-1",),),
        text="free",
    )


# resolve_child.


def test_every_declared_reference_is_resolved(pay_aliases):
    payload = {
        "kind": "answer",
        "risk": "R2",
        "summary": "free text",
        "spans": ["S1", "S6"],
    }
    assert resolve_child(CITES, payload, pay_aliases) == CitesRisk(
        kind="answer",
        risk="credo-risk-026",
        summary="free text",
        spans=("SP-1", "SP-6"),
    )


def test_the_first_alias_of_a_namespace_maps_to_its_first_target(pay_aliases):
    payload = {"kind": "answer", "risk": "R1", "summary": "", "spans": ["S2"]}
    model = resolve_child(CITES, payload, pay_aliases)
    assert (model.risk, model.spans) == ("atlas-hallucination", ("SP-2",))


def test_a_reference_in_a_nested_model_and_list_is_resolved(pay_aliases):
    payload = {
        "kind": "answer",
        "steps": [
            {"action": "CA-1", "tool": "T3", "args": ["T3.a2", "T3.a4"], "label": None}
        ],
    }
    model = resolve_child(PLAN, payload, pay_aliases)
    assert model.steps == (
        Step(action="CA-1", tool="TL-3", args=("TA-4", "TA-6"), label=None),
    )


def test_references_at_every_depth_are_resolved(pay_aliases):
    payload = {
        "kind": "answer",
        "top": "S3",
        "rows": [
            {
                "tool": "T1",
                "cells": [["S1", "S2"], [], ["S6"]],
                "inner": {"risk": "R2", "spans": ["S4"]},
            },
            {"tool": "T2", "cells": [["S5"]]},
        ],
    }
    model = resolve_child(DEEP, payload, pay_aliases)
    assert model.top == "SP-3"
    first, second = model.rows
    assert first.tool == "TL-1"
    assert first.cells == (("SP-1", "SP-2"), (), ("SP-6",))
    assert first.inner is not None
    assert (first.inner.risk, first.inner.spans) == ("credo-risk-026", ("SP-4",))
    assert (second.tool, second.cells, second.inner) == ("TL-2", (("SP-5",),), None)


def test_a_missing_or_null_reference_field_stays_as_it_is(pay_aliases):
    payload = {"kind": "answer", "top": None, "rows": [{"tool": "T1", "inner": None}]}
    model = resolve_child(DEEP, payload, pay_aliases)
    assert model.top is None
    assert model.rows[0].inner is None and model.rows[0].cells == ()
    assert resolve_child(DEEP, {"kind": "answer"}, pay_aliases) == Deep(kind="answer")


def test_free_text_that_looks_like_an_alias_stays_untouched(pay_aliases):
    payload = {"kind": "answer", "risk": "R1", "summary": "R1 and S1 and T2.a1"}
    assert resolve_child(CITES, payload, pay_aliases).summary == "R1 and S1 and T2.a1"
    plan = {"kind": "answer", "steps": [], "text": "S1, T1 and R2", "grid": []}
    assert resolve_child(PLAN, plan, pay_aliases).text == "S1, T1 and R2"


def test_a_label_in_a_step_is_free_text_too(pay_aliases):
    payload = {"kind": "answer", "steps": [{"action": "CA-1", "label": "T1"}]}
    assert resolve_child(PLAN, payload, pay_aliases).steps[0].label == "T1"


def test_a_handle_passes_through_and_an_element_alias_resolves(pay_aliases):
    payload = {
        "kind": "answer",
        "steps": [],
        "losses": ["n3", "L-1", "n10"],
        "owner": "n1",
    }
    model = resolve_child(PLAN, payload, pay_aliases)
    assert model.losses == ("n3", "L-1", "n10")
    assert model.owner == "n1"


@pytest.mark.parametrize("handle", ["n0", "n", "N1", "n01", "n1x", "x1"])
def test_a_text_that_is_no_handle_must_be_an_alias(handle, pay_aliases):
    payload = {"kind": "answer", "steps": [], "losses": [handle]}
    with pytest.raises(AliasError) as error:
        resolve_child(PLAN, payload, pay_aliases)
    assert (error.value.alias, error.value.expected) == (handle, "element")
    assert error.value.actual is None


def test_a_handle_is_no_span_alias(pay_aliases):
    payload = {"kind": "answer", "risk": "R1", "summary": "", "spans": ["n1"]}
    with pytest.raises(AliasError) as error:
        resolve_child(CITES, payload, pay_aliases)
    assert (error.value.alias, error.value.expected) == ("n1", "span")


def test_a_span_alias_in_a_risk_field_names_the_alias_and_both_namespaces(
    pay_aliases,
):
    payload = {"kind": "answer", "risk": "S1", "summary": "", "spans": []}
    with pytest.raises(AliasError) as error:
        resolve_child(CITES, payload, pay_aliases)
    assert (error.value.alias, error.value.expected, error.value.actual) == (
        "S1",
        "risk",
        "span",
    )
    assert str(error.value) == "'S1' is a span alias; expected a risk alias"


def test_an_alias_the_table_does_not_hold_is_refused(pay_aliases):
    payload = {"kind": "answer", "risk": "R1", "summary": "", "spans": ["S99"]}
    with pytest.raises(AliasError) as error:
        resolve_child(CITES, payload, pay_aliases)
    assert (error.value.alias, error.value.expected, error.value.actual) == (
        "S99",
        "span",
        None,
    )


@pytest.mark.parametrize("canonical", ["SP-1", "credo-risk-026", "TL-1", "TA-1"])
def test_a_canonical_id_is_no_alias_of_a_request(canonical, pay_aliases):
    payload = {"kind": "answer", "risk": canonical, "summary": ""}
    with pytest.raises(AliasError) as error:
        resolve_child(CITES, payload, pay_aliases)
    assert error.value.alias == canonical


def test_a_tool_alias_in_an_argument_field_is_refused(pay_aliases):
    payload = {"kind": "answer", "steps": [{"action": "CA-1", "args": ["T2"]}]}
    with pytest.raises(AliasError) as error:
        resolve_child(PLAN, payload, pay_aliases)
    assert (error.value.alias, error.value.expected, error.value.actual) == (
        "T2",
        "tool_arg",
        "tool",
    )


def test_an_unknown_element_is_refused(pay_aliases):
    payload = {"kind": "answer", "steps": [{"action": "CA-99"}]}
    with pytest.raises(AliasError) as error:
        resolve_child(PLAN, payload, pay_aliases)
    assert (error.value.alias, error.value.expected) == ("CA-99", "element")


def test_the_first_bad_reference_in_declaration_order_is_reported(pay_aliases):
    payload = {"kind": "answer", "risk": "S1", "summary": "", "spans": ["R1"]}
    with pytest.raises(AliasError) as error:
        resolve_child(CITES, payload, pay_aliases)
    assert error.value.alias == "S1"


def test_a_table_that_holds_nothing_refuses_every_alias(empty_aliases):
    payload = {"kind": "answer", "risk": "R1", "summary": ""}
    with pytest.raises(AliasError):
        resolve_child(CITES, payload, empty_aliases)


def test_a_reference_that_is_not_text_reaches_validation(pay_aliases):
    for bad in (5, "S1", {"a": 1}):
        payload = {"kind": "answer", "risk": "R1", "summary": "", "spans": bad}
        with pytest.raises(ValidationError):
            resolve_child(CITES, payload, pay_aliases)
    payload = {"kind": "answer", "risk": 5, "summary": ""}
    with pytest.raises(ValidationError):
        resolve_child(CITES, payload, pay_aliases)


def test_a_reference_list_that_holds_a_number_reaches_validation(pay_aliases):
    payload = {"kind": "answer", "risk": "R1", "summary": "", "spans": ["S1", 7]}
    with pytest.raises(ValidationError):
        resolve_child(CITES, payload, pay_aliases)


def test_a_single_reference_where_a_list_belongs_reaches_validation(pay_aliases):
    payload = {"kind": "answer", "top": "S1", "rows": {"tool": "T1"}}
    with pytest.raises(ValidationError):
        resolve_child(DEEP, payload, pay_aliases)


def test_a_non_answer_resolves_to_its_typed_model(pay_aliases):
    unknown = resolve_child(PLAN, {"kind": "unknown", "note": "S1"}, pay_aliases)
    assert unknown == Unknown(kind="unknown", note="S1")
    gone = resolve_child(PLAN, {"kind": "not_applicable", "reason": "R1"}, pay_aliases)
    assert gone == NotApplicable(kind="not_applicable", reason="R1")
    more = resolve_child(
        PLAN, {"kind": "missing_context", "needs": "spans"}, pay_aliases
    )
    assert more == MissingContext(kind="missing_context", needs="spans")


def test_a_payload_that_does_not_fit_the_model_raises_a_validation_error(pay_aliases):
    with pytest.raises(ValidationError):
        resolve_child(PLAN, {"kind": "answer", "bogus": 1, "steps": []}, pay_aliases)
    with pytest.raises(ValidationError):
        resolve_child(PLAN, {"kind": "nonsense"}, pay_aliases)


def test_resolving_leaves_the_payload_untouched(pay_aliases):
    payload = {"kind": "answer", "risk": "R1", "summary": "", "spans": ["S1"]}
    resolve_child(CITES, payload, pay_aliases)
    assert payload == {"kind": "answer", "risk": "R1", "summary": "", "spans": ["S1"]}


# Restrictions: a restricted field takes only the values the harness allows.


def test_a_value_in_the_allowed_set_is_accepted_as_it_stands(pay_aliases):
    payload = {"kind": "answer", "binding": "T1", "spans": ["S2"]}
    model = resolve_child(
        BINDING, payload, pay_aliases, (("binding", ("T1", "none_bound")),)
    )
    assert model == Binding(kind="answer", binding="T1", spans=("SP-2",))


def test_a_literal_in_the_allowed_set_is_accepted(pay_aliases):
    payload = {"kind": "answer", "binding": "none_bound"}
    allowed = (("binding", ("T1", "none_bound", "unknown")),)
    assert resolve_child(BINDING, payload, pay_aliases, allowed).binding == "none_bound"


def test_a_value_outside_the_allowed_set_names_the_field_and_the_values(pay_aliases):
    payload = {"kind": "answer", "binding": "T9"}
    with pytest.raises(RestrictionError) as error:
        resolve_child(
            BINDING, payload, pay_aliases, (("binding", ("T1", "none_bound")),)
        )
    assert str(error.value) == "binding is 'T9'; expected one of T1, none_bound"
    assert (error.value.field, error.value.value, error.value.allowed) == (
        "binding",
        "T9",
        ("T1", "none_bound"),
    )
    assert isinstance(error.value, ValueError)


def test_a_restriction_error_keeps_its_parts_as_arguments(pay_aliases):
    payload = {"kind": "answer", "binding": "T9"}
    with pytest.raises(RestrictionError) as error:
        resolve_child(BINDING, payload, pay_aliases, (("binding", ("T1",)),))
    assert error.value.args == ("binding", "T9", ("T1",))
    copied = pickle.loads(pickle.dumps(error.value))
    assert str(copied) == str(error.value)
    assert (copied.field, copied.value, copied.allowed) == ("binding", "T9", ("T1",))


def test_an_empty_allowed_set_refuses_every_value(pay_aliases):
    payload = {"kind": "answer", "binding": "T1"}
    with pytest.raises(RestrictionError) as error:
        resolve_child(BINDING, payload, pay_aliases, (("binding", ()),))
    assert str(error.value) == "binding is 'T1'; expected one of "


def test_a_null_restricted_value_is_not_a_restriction_error(pay_aliases):
    payload = {"kind": "answer", "binding": None}
    with pytest.raises(ValidationError):
        resolve_child(BINDING, payload, pay_aliases, (("binding", ("T1",)),))


def test_a_restricted_field_the_payload_lacks_is_not_a_restriction_error(pay_aliases):
    with pytest.raises(ValidationError):
        resolve_child(BINDING, {"kind": "answer"}, pay_aliases, (("binding", ("T1",)),))


def test_a_restricted_value_that_is_not_text_is_refused(pay_aliases):
    for bad in (5, ["T1"], True):
        payload = {"kind": "answer", "binding": bad}
        with pytest.raises(RestrictionError):
            resolve_child(BINDING, payload, pay_aliases, (("binding", ("T1",)),))


def test_every_restriction_is_checked(pay_aliases):
    payload = {"kind": "answer", "binding": "T1", "summary": "zz"}
    allowed = (("binding", ("T1",)), ("summary", ("aa",)))
    with pytest.raises(RestrictionError) as error:
        resolve_child(BINDING, payload, pay_aliases, allowed)
    assert error.value.field == "summary"


def test_a_restriction_is_checked_before_the_aliases(pay_aliases):
    payload = {"kind": "answer", "binding": "T9", "spans": ["S99"]}
    with pytest.raises(RestrictionError):
        resolve_child(BINDING, payload, pay_aliases, (("binding", ("T1",)),))


def test_without_restrictions_any_text_is_accepted(pay_aliases):
    payload = {"kind": "answer", "binding": "anything at all"}
    assert resolve_child(BINDING, payload, pay_aliases).binding == "anything at all"
    assert resolve_child(BINDING, payload, pay_aliases, ()).binding == "anything at all"


def test_a_restriction_does_not_touch_the_non_answers(pay_aliases):
    payload = {"kind": "unknown", "note": "n"}
    model = resolve_child(BINDING, payload, pay_aliases, (("binding", ("T1",)),))
    assert model == Unknown(kind="unknown", note="n")


# Every judgement action.


def test_the_registry_has_45_judgement_actions_and_some_may_widen():
    assert len(JUDGEMENT) == 45
    assert len(EXTENDED) > 0


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda spec: spec.name)
def test_a_judgement_child_that_says_unknown_decodes_end_to_end(spec, pay_aliases):
    child = flat(spec.answer, kind="unknown", note="not enough to say")
    reply = decode(reply_text(c1=child), ("c1",))
    assert isinstance(reply, dict)
    restored = restore_branch(reply["children"]["c1"], spec.answer)
    assert restored == {"kind": "unknown", "note": "not enough to say"}
    resolved = resolve_child(spec.answer, restored, pay_aliases)
    assert resolved == Unknown(kind="unknown", note="not enough to say")


@pytest.mark.parametrize("spec", EXTENDED, ids=lambda spec: spec.name)
def test_a_judgement_child_that_needs_more_context_decodes_end_to_end(
    spec, pay_aliases
):
    needs = spec.allowed_extensions[0]
    child = flat(spec.answer, kind="missing_context", needs=needs)
    restored = restore_branch(child, spec.answer)
    resolved = resolve_child(spec.answer, restored, pay_aliases)
    assert resolved == MissingContext(kind="missing_context", needs=needs)


# The request and submission types.


def test_a_child_has_no_restrictions_unless_it_is_given_some():
    key = QuestionKey(action="a", subject="s")
    info = ChildInfo(child="c1", key=key, subject_labels=("one",))
    assert info.restrictions == ()
    narrowed = ChildInfo(
        child="c1", key=key, subject_labels=(), restrictions=(("binding", ("T1",)),)
    )
    assert narrowed.restrictions == (("binding", ("T1",)),)


def test_a_rendered_request_holds_its_parts_and_round_trips():
    request = rendered()
    assert request.children == ("act|k1|", "act|k2|")
    assert [info.child for info in request.child_info] == ["c1", "c2"]
    again = RenderedRequest.model_validate_json(request.model_dump_json())
    assert again == request


def test_the_harness_metadata_is_a_field_of_the_request_not_of_its_text():
    request = rendered()
    for text in (request.system, request.user):
        assert "label 1" not in text and "Unapproved payment" not in text
    assert request.child_info[0].subject_labels == ("label 1",)
    assert request.alias_labels == (("R1", "Unapproved payment"),)


def test_a_rendered_request_refuses_an_unknown_field():
    with pytest.raises(ValidationError):
        rendered(surprise=1)


def test_a_submission_defaults_to_no_retries_and_no_usage():
    sub = Submission(
        request_id="r", content="{}", acquirer="fake", model_profile=None, usage=Usage()
    )
    assert sub.transport_retries == 0
    assert sub.usage == Usage(input_tokens=0, output_tokens=0)
    assert sub.model_profile is None


def test_a_transport_error_is_a_runtime_error():
    assert issubclass(TransportError, RuntimeError)
    assert str(TransportError("endpoint unreachable")) == "endpoint unreachable"


def test_an_object_with_an_async_acquire_is_an_acquirer():
    class Fake:
        async def acquire(self, request: RenderedRequest) -> Submission:
            return Submission(
                request_id=request.request_id,
                content=reply_text(c1={"kind": "unknown", "note": "n"}),
                acquirer="fake",
                model_profile="model-a",
                usage=Usage(input_tokens=3, output_tokens=4),
            )

    assert isinstance(Fake(), Acquirer)
    result = asyncio.run(Fake().acquire(rendered()))
    assert result.request_id == "req-1" and result.usage.output_tokens == 4
    assert not isinstance(object(), Acquirer)
