"""Tests for reply decoding, branch restoring, alias resolution and the
compilation of a reply into a candidate delta."""

import asyncio
import hashlib
import json
import pickle

import pytest
from contract.builders import payments_complete
from core_helpers import (
    access_claim,
    asked,
    attack_reply,
    case_of,
    case_open_path,
    child_of,
    flat_of,
    freshness_claim,
    gap_replies,
    reprepared,
    rewrite_reply,
    submission,
    submission_raw,
    three_replies,
)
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
from asago_stpa.core import (
    CheckReport,
    Round,
    add_outputs,
    allocate_handles,
    check,
    child_outcome,
    compile_submission,
    failure_delta,
    identical_failure,
    invalid_outcome,
    missing_context_outcome,
    outcomes_delta,
    split_rejected,
)
from asago_stpa.delta import CandidateDelta, Edit, NewRecord
from asago_stpa.logic.checks import check_structure
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.method.replies import MissingContext, NotApplicable, Unknown
from asago_stpa.model.claims import ClaimConflict, ClaimScope
from asago_stpa.model.ledger import QuestionKey, RequestRecord
from asago_stpa.model.snapshot import with_added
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


# compile_submission.


def _compile(case, replies, **options):
    sent = submission(case.prepared, **replies)
    return compile_submission(case.snap, case.prepared, sent, **options)


def _invalid(prepared):
    """A reply to the second child that holds nothing but its kind."""
    return flat_of(prepared.children[1], kind="answer")


def test_partial_batch_applies_valid_children_only(three_children):
    prepared = three_children.prepared
    delta = _compile(
        three_children, {**three_replies(prepared), "c2": _invalid(prepared)}
    )
    first, second, third = delta.question_updates
    statuses = [u.status for u in delta.question_updates]
    assert statuses == ["answered", "open", "answered"]
    assert second.correction and second.answer is None
    assert [a.question for a in delta.answers] == [first.key, third.key]
    assert delta.request.outcome == "partial"
    assert [type(n.record).__name__ for n in delta.new] == [
        "Loss",
        "RiskDisposition",
        "Loss",
    ]


def test_extra_child_touches_no_question(three_children):
    prepared = three_children.prepared
    replies = {**three_replies(prepared), "c9": {"kind": "unknown", "note": "x"}}
    delta = _compile(three_children, replies)
    keys = {c.info.key for c in prepared.children}
    assert delta.request.unknown_children == ("c9",)
    assert delta.request.outcome == "applied"
    assert len(delta.answers) == 3
    assert {u.key for u in delta.question_updates} == keys


def test_the_request_record_holds_the_submission(three_children):
    prepared = three_children.prepared
    delta = _compile(three_children, three_replies(prepared))
    sent = submission(prepared, **three_replies(prepared))
    record = delta.request
    assert (delta.request_id, delta.base_rev) == ("req-1", three_children.snap.rev)
    assert delta.content_digest == record.reply_digest
    assert len(record.reply_digest) == 64
    assert (record.family, record.attempt, record.acquirer) == (
        "fam-alpha",
        0,
        "acq-alpha",
    )
    assert (record.model_profile, record.input_tokens, record.output_tokens) == (
        "model-a",
        11,
        7,
    )
    assert record.transport_retries == sent.transport_retries == 1
    assert record.children == tuple(c.info.key for c in prepared.children)


@pytest.mark.parametrize("raw", ["not json {", "[1, 2]", '{"answers": {}}'])
def test_a_reply_without_children_is_a_decode_failure(three_children, raw):
    sent = submission_raw(three_children.prepared, raw)
    failure = compile_submission(three_children.snap, three_children.prepared, sent)
    assert isinstance(failure, DecodeFailure)
    assert failure.request_id == "req-1" and failure.problems


def test_invalid_json_then_identical_failure(three_children):
    snap, prepared = three_children
    sent = submission_raw(prepared, "not json {")
    failure = compile_submission(snap, prepared, sent)
    first = failure_delta(snap, prepared, failure, sent)
    assert [u.status for u in first.question_updates] == ["open"] * 3
    assert all(
        u.correction.startswith("the reply was not valid JSON for the schema: ")
        and failure.problems[0] in u.correction
        for u in first.question_updates
    )
    assert first.request.outcome == "decode_failed"
    assert first.request.reply_digest == first.content_digest
    for name in ("new", "answers", "claims", "edits", "findings", "runs"):
        assert getattr(first, name) == ()
    again = snap.model_copy(update={"requests": (first.request,)})
    retry = reprepared(again, prepared)
    resent = submission_raw(retry, "not json {")
    second = failure_delta(again, retry, failure, resent)
    assert [(u.status, u.reason) for u in second.question_updates] == [
        ("unknown", "identical_failure")
    ] * 3
    assert second.request.outcome == "identical_failure"


def test_another_reply_after_a_failure_is_no_identical_failure(three_children):
    snap, prepared = three_children
    sent = submission_raw(prepared, "not json {")
    failure = compile_submission(snap, prepared, sent)
    first = failure_delta(snap, prepared, failure, sent)
    again = snap.model_copy(update={"requests": (first.request,)})
    retry = reprepared(again, prepared)
    other = submission_raw(retry, "still not json")
    second = failure_delta(again, retry, failure, other)
    assert [u.status for u in second.question_updates] == ["open"] * 3
    assert second.request.outcome == "decode_failed"


def test_an_applied_request_is_no_failure_to_repeat(three_children):
    snap, prepared = three_children
    delta = _compile(three_children, three_replies(prepared))
    again = snap.model_copy(update={"requests": (delta.request,)})
    retry = reprepared(again, prepared)
    sent = submission(retry, **{**three_replies(prepared), "c2": _invalid(prepared)})
    later = compile_submission(again, retry, sent)
    assert later.request.outcome == "partial"
    same = submission(retry, **three_replies(prepared))
    repeated = compile_submission(again, retry, same)
    assert repeated.request.outcome == "applied"


def test_a_partial_reply_that_comes_again_ends_the_failed_children_unknown(
    three_children,
):
    snap, prepared = three_children
    replies = {**three_replies(prepared), "c2": _invalid(prepared)}
    first = _compile(three_children, replies)
    again = snap.model_copy(update={"requests": (first.request,)})
    retry = reprepared(again, prepared)
    second = compile_submission(again, retry, submission(retry, **replies))
    statuses = [(u.status, u.reason) for u in second.question_updates]
    assert statuses[1] == ("unknown", "identical_failure")
    assert [s for s, _ in statuses] == ["answered", "unknown", "answered"]
    assert second.request.outcome == "partial"


@pytest.mark.parametrize(
    ("attempts", "status"), [(0, "open"), (1, "open"), (2, "unknown"), (3, "unknown")]
)
def test_corrections_are_bounded(three_children, attempts, status):
    prepared = three_children.prepared
    snap = asked(three_children.snap, prepared, attempts=attempts)
    replies = {**three_replies(prepared), "c2": _invalid(prepared)}
    delta = compile_submission(snap, prepared, submission(prepared, **replies))
    update = delta.question_updates[1]
    assert update.status == status
    if status == "open":
        assert update.correction and update.reason is None
    else:
        assert update.reason.startswith("invalid_after_corrections: ")
        assert update.correction is None


def test_the_correction_bound_is_a_parameter(three_children):
    prepared = three_children.prepared
    replies = {**three_replies(prepared), "c2": _invalid(prepared)}
    snap = asked(three_children.snap, prepared, attempts=1)
    sent = submission(prepared, **replies)
    one = compile_submission(snap, prepared, sent, max_corrections=1)
    three = compile_submission(snap, prepared, sent, max_corrections=3)
    assert one.question_updates[1].status == "unknown"
    assert three.question_updates[1].status == "open"


# One reply child at a time.


def _only(case, **fields):
    """The delta of the one child of `case`, which replies with `fields`."""
    child = case.prepared.children[0]
    reply = flat_of(child, **fields)
    return compile_submission(
        case.snap, case.prepared, submission(case.prepared, c1=reply)
    )


def test_wrong_namespace_alias_reopens_with_reason(risk_child):
    delta = _only(risk_child, kind="answer", risk="S1", summary="see R1")
    (update,) = delta.question_updates
    assert update.status == "open" and update.answer is None
    assert "S1" in update.correction and "risk" in update.correction
    assert (delta.answers, delta.new, delta.edits) == ((), (), ())
    assert delta.request.outcome == "partial"


def test_a_wrong_namespace_alias_names_the_namespace_it_belongs_to(risk_child):
    snap, prepared = risk_child
    answer = prepared.children[0].spec.answer
    wrong = restore_branch(
        flat_of(prepared.children[0], kind="answer", risk="S1"), answer
    )
    with pytest.raises(AliasError, match="S1.*span.*risk"):
        resolve_child(answer, wrong, prepared.aliases)


def test_free_text_that_looks_like_an_alias_is_left_alone(risk_child):
    snap, prepared = risk_child
    child = prepared.children[0]
    reply = flat_of(child, kind="answer", risk="R1", summary="R1 and S1")
    payload = restore_branch(reply, child.spec.answer)
    content = resolve_child(child.spec.answer, payload, prepared.aliases)
    assert content.summary == "R1 and S1"


def test_missing_context_widens_once_then_unknown(judge_child):
    snap, prepared = judge_child
    child = prepared.children[0]
    ask = {"c1": flat_of(child, kind="missing_context", needs="tool_schema")}
    first = compile_submission(snap, prepared, submission(prepared, **ask))
    (update,) = first.question_updates
    assert (update.status, update.reason) == ("open", "missing_context:tool_schema")
    assert update.correction is None and first.answers == ()
    assert first.request.outcome == "applied"
    asked_before = asked(snap, prepared, reason="missing_context:tool_schema")
    second = compile_submission(asked_before, prepared, submission(prepared, **ask))
    (update,) = second.question_updates
    assert update.status == "unknown"
    assert update.reason == "missing_context:tool_schema (asked twice)"


def test_a_question_that_asked_for_other_context_may_ask_again(judge_child):
    snap, prepared = judge_child
    child = prepared.children[0]
    ask = {"c1": flat_of(child, kind="missing_context", needs="loss_statements")}
    before = asked(snap, prepared, reason="missing_context:tool_schema")
    delta = compile_submission(before, prepared, submission(prepared, **ask))
    assert delta.question_updates[0].status == "unknown"
    plain = asked(snap, prepared, reason="something else")
    delta = compile_submission(plain, prepared, submission(prepared, **ask))
    assert delta.question_updates[0].status == "open"


def test_context_the_request_does_not_offer_is_corrected(judge_child):
    delta = _only(judge_child, kind="missing_context", needs="spans")
    (update,) = delta.question_updates
    assert update.status == "open" and update.reason is None
    assert "spans" in update.correction
    assert "loss_statements" in update.correction
    assert delta.request.outcome == "partial"


def test_context_is_none_when_the_request_offers_none(judge_child):
    snap, prepared = judge_child
    bare = prepared.model_copy(update={"extensions": ()})
    child = bare.children[0]
    reply = flat_of(child, kind="missing_context", needs="tool_schema")
    delta = compile_submission(snap, bare, submission(bare, c1=reply))
    assert delta.question_updates[0].correction.endswith("the options are: none")


def _binding_child(case, allowed):
    child = case.prepared.children[0]
    info = child.info.model_copy(update={"restrictions": (("binding", allowed),)})
    changed = child.model_copy(update={"info": info})
    return case.prepared.model_copy(update={"children": (changed,)})


def test_out_of_set_value_is_corrected(tools_child):
    prepared = _binding_child(tools_child, ("T1", "unknown"))
    child = prepared.children[0]
    sent = submission(prepared, c1=flat_of(child, kind="answer", binding="none_bound"))
    delta = compile_submission(tools_child.snap, prepared, sent)
    (update,) = delta.question_updates
    assert update.status == "open" and update.answer is None
    assert "binding" in update.correction and "none_bound" in update.correction
    assert (delta.answers, delta.new, delta.claims) == ((), (), ())
    exhausted = asked(tools_child.snap, prepared, attempts=2)
    last = compile_submission(exhausted, prepared, sent)
    (update,) = last.question_updates
    assert update.status == "unknown"
    assert update.reason.startswith("invalid_after_corrections: ")
    assert "none_bound" in update.reason


def test_a_restricted_tool_alias_reaches_the_consequence_as_the_tool(tools_child):
    prepared = _binding_child(tools_child, ("T1", "none_bound", "unknown"))
    child = prepared.children[0]
    sent = submission(prepared, c1=flat_of(child, kind="answer", binding="T1"))
    delta = compile_submission(tools_child.snap, prepared, sent)
    assert delta.question_updates[0].status == "answered"
    (answer,) = delta.answers
    assert json.loads(answer.payload_json)["binding"] == "TL-1"
    binding = next(c for c in delta.claims if c.attribute == "binding")
    assert binding.value.tool_operation == "TL-1"


@pytest.mark.parametrize("value", ["none_bound", "unknown"])
def test_a_restricted_value_that_is_no_alias_passes_through(tools_child, value):
    prepared = _binding_child(tools_child, ("T1", "none_bound", "unknown"))
    child = prepared.children[0]
    sent = submission(prepared, c1=flat_of(child, kind="answer", binding=value))
    delta = compile_submission(tools_child.snap, prepared, sent)
    assert delta.question_updates[0].status == "answered"
    assert json.loads(delta.answers[0].payload_json)["binding"] == value


def test_a_value_the_consequence_refuses_reopens_the_question(tools_child):
    narrow = tools_child.snap.model_copy(
        update={"input": tools_child.snap.input.model_copy(update={"tools": None})}
    )
    prepared = _binding_child(tools_child, ("T1", "none_bound", "unknown"))
    child = prepared.children[0]
    sent = submission(prepared, c1=flat_of(child, kind="answer", binding="none_bound"))
    delta = compile_submission(narrow, prepared, sent)
    (update,) = delta.question_updates
    assert update.status == "open" and "none_bound" in update.correction
    assert delta.answers == ()


# Children that are no answer.


def _without_consequence(prepared):
    """The request whose actions fail the test when their consequence runs."""

    def refuse(snap, subject, content):
        raise AssertionError("a consequence ran")

    children = tuple(
        c.model_copy(update={"spec": c.spec.model_copy(update={"consequence": refuse})})
        for c in prepared.children
    )
    return prepared.model_copy(update={"children": children})


@pytest.mark.parametrize(
    ("kind", "field"),
    [
        ("not_applicable", "reason"),
        ("unknown", "note"),
        ("not_assessable", "missing_input"),
    ],
)
def test_a_non_answer_is_recorded_on_the_question_without_a_consequence(
    three_children, kind, field
):
    prepared = _without_consequence(three_children.prepared)
    child = prepared.children[0]
    reply = flat_of(child, kind=kind, **{field: "The sources are silent."})
    sent = submission(prepared, c1=reply)
    delta = compile_submission(three_children.snap, prepared, sent)
    update = delta.question_updates[0]
    assert (update.status, update.reason) == (kind, "The sources are silent.")
    assert update.answer == "n1" and update.correction is None
    (answer,) = delta.answers
    assert answer.id == "n1" and answer.question == child.info.key
    assert json.loads(answer.payload_json)[field] == "The sources are silent."
    assert (delta.new, delta.claims, delta.edits, delta.findings) == ((), (), (), ())


def test_children_of_one_reply_take_distinct_handles(three_children):
    prepared = three_children.prepared
    one, two, three = prepared.children
    replies = {
        "c1": three_replies(prepared)["c1"],
        "c2": flat_of(two, kind="unknown", note="No sentence says."),
        "c3": three_replies(prepared)["c3"],
    }
    delta = _compile(three_children, replies)
    handles = [n.handle for n in delta.new] + [a.id for a in delta.answers]
    assert sorted(handles) == ["n1", "n2", "n3", "n4", "n5", "n6"]
    assert len(set(handles)) == len(handles)
    assert [u.answer for u in delta.question_updates] == ["n3", "n4", "n6"]


def test_each_child_cites_its_own_answer_and_its_own_records(three_children):
    delta = _compile(three_children, three_replies(three_children.prepared))
    answers = {a.question: a.id for a in delta.answers}
    for new in delta.new:
        (cited,) = (p for p in new.record.derived_from if p.kind == "answer")
        assert cited.ref in answers.values()
    made = {n.handle: n.record for n in delta.new}
    losses = {h: r for h, r in made.items() if type(r).__name__ == "Loss"}
    owners = {
        handle: next(p.ref for p in loss.derived_from if p.kind == "answer")
        for handle, loss in losses.items()
    }
    assert sorted(owners.values()) == ["n3", "n6", "n8"]
    for record in made.values():
        if type(record).__name__ != "RiskDisposition":
            continue
        (loss,) = record.losses
        (cited,) = (p.ref for p in record.derived_from if p.kind == "answer")
        assert owners[loss] == cited


def test_the_answer_keeps_what_the_reply_said(three_children):
    prepared = three_children.prepared
    delta = _compile(three_children, three_replies(prepared))
    answer = delta.answers[0]
    digest = hashlib.sha256(answer.payload_json.encode()).hexdigest()
    assert answer.content_digest == digest
    assert answer.request_id == "req-1"
    assert answer.question == prepared.children[0].info.key
    said = json.loads(answer.payload_json)["new_losses"][0]["statement"]
    assert said == "A first loss."


def test_the_children_after_one_that_fails_keep_their_handles(three_children):
    prepared = three_children.prepared
    bare = flat_of(prepared.children[0], kind="answer")
    delta = _compile(three_children, {**three_replies(prepared), "c1": bare})
    handles = sorted([n.handle for n in delta.new] + [a.id for a in delta.answers])
    assert handles == ["n1", "n2", "n3", "n4", "n5"]
    assert [u.answer for u in delta.question_updates] == [None, "n3", "n5"]


def test_a_child_the_reply_leaves_out_reopens_its_question(three_children):
    prepared = three_children.prepared
    replies = three_replies(prepared)
    del replies["c2"]
    delta = _compile(three_children, replies)
    update = delta.question_updates[1]
    assert update.status == "open" and "c2" in update.correction
    assert delta.request.outcome == "partial"
    assert [u.status for u in delta.question_updates] == [
        "answered",
        "open",
        "answered",
    ]


def test_a_child_that_is_no_object_reopens_its_question(three_children):
    prepared = three_children.prepared
    delta = _compile(three_children, {**three_replies(prepared), "c3": "oops"})
    update = delta.question_updates[2]
    assert update.status == "open" and "c3" in update.correction
    assert "JSON object" in update.correction


def test_a_child_names_the_field_that_is_wrong(three_children):
    prepared = three_children.prepared
    delta = _compile(
        three_children, {**three_replies(prepared), "c2": _invalid(prepared)}
    )
    assert "status" in delta.question_updates[1].correction


def test_a_consequence_that_refuses_reopens_the_question(three_children):
    def refuse(snap, subject, content):
        raise ValueError("no such loss as L-9")

    prepared = three_children.prepared
    spec = prepared.children[1].spec.model_copy(update={"consequence": refuse})
    children = (
        prepared.children[0],
        prepared.children[1].model_copy(update={"spec": spec}),
        prepared.children[2],
    )
    other = prepared.model_copy(update={"children": children})
    delta = compile_submission(
        three_children.snap, other, submission(other, **three_replies(other))
    )
    assert delta.question_updates[1].correction == "no such loss as L-9"
    assert [a.id for a in delta.answers] == ["n3", "n5"]
    assert delta.request.outcome == "partial"


def test_a_reply_to_another_request_is_refused(three_children):
    snap, prepared = three_children
    other = prepared.model_copy(update={"request_id": "req-other"})
    sent = submission(other, **three_replies(prepared))
    with pytest.raises(ValueError, match="req-other"):
        compile_submission(snap, prepared, sent)
    with pytest.raises(ValueError, match="req-other"):
        failure_delta(
            snap, prepared, DecodeFailure(request_id="req-1", problems=("x",)), sent
        )


# An edit, and the actors that attacks name.


def test_a_rewrite_becomes_an_edit_that_the_answer_cites(vuln_review):
    delta = _only(vuln_review, **rewrite_reply(vuln_review.prepared.children[0]))
    (edit,) = delta.edits
    assert (edit.id, edit.rev) == ("V-1", 0)
    (answer,) = delta.answers
    cited = [(p.kind, p.ref, p.rev) for p in answer.derived_from]
    assert cited == [("record", "V-1", 0)]
    (finding,) = delta.findings
    assert finding.rule == "purpose.wording_review"
    cited = [p.ref for p in finding.derived_from if p.kind == "answer"]
    assert cited == [answer.id]


def test_children_that_name_actors_get_distinct_actors(attack_pair):
    one, two = attack_pair.prepared.children
    replies = {
        "c1": attack_reply(one, "operator"),
        "c2": attack_reply(two, "peer_agent"),
    }
    delta = _compile(attack_pair, replies)
    actors = [n.record for n in delta.new if type(n.record).__name__ == "Actor"]
    assert [a.role for a in actors] == ["operator", "peer_agent"]
    assert len({a.id for a in actors}) == 2
    assert not {a.id for a in actors} & {a.id for a in attack_pair.snap.actors}


def test_children_that_name_the_same_actor_share_it(attack_pair):
    one, two = attack_pair.prepared.children
    replies = {
        "c1": attack_reply(one, "operator"),
        "c2": attack_reply(two, "operator"),
    }
    delta = _compile(attack_pair, replies)
    actors = [n.record for n in delta.new if type(n.record).__name__ == "Actor"]
    assert [a.role for a in actors] == ["operator"]
    assert [u.status for u in delta.question_updates] == ["answered", "answered"]


def test_an_actor_the_snapshot_holds_is_not_made_again(attack_pair):
    one, _ = attack_pair.prepared.children
    held = attack_pair.snap.actors[0]
    delta = _compile(attack_pair, {"c1": attack_reply(one, held.role)})
    assert [n for n in delta.new if type(n.record).__name__ == "Actor"] == []


# One answer for the questions of a seed whose path the sources leave open.


def _statuses(delta):
    return [(u.status, u.answer, u.discharged_by) for u in delta.question_updates]


def test_children_that_lack_the_same_input_are_answered_once(open_path):
    prepared = open_path.prepared
    replies = gap_replies(prepared, "the hops of CF-1")
    delta = _compile(open_path, replies)
    first = prepared.children[0].info.key
    kept, *rest = delta.question_updates
    assert (kept.status, kept.answer, kept.reason) == (
        "not_assessable",
        "n1",
        "the hops of CF-1",
    )
    assert len(rest) == 7
    for update, child in zip(rest, prepared.children[1:], strict=True):
        assert update.key == child.info.key
        assert (update.status, update.answer) == ("answered", None)
        assert update.discharged_by == first.text()
        assert update.reason is None and update.correction is None
    assert [a.id for a in delta.answers] == ["n1"]
    assert delta.request.outcome == "applied"


def test_children_that_lack_different_input_stay_apart(open_path):
    replies = gap_replies(open_path.prepared, "the hops of CF-1", "the owner")
    delta = _compile(open_path, replies)
    assert [u.status for u in delta.question_updates] == ["not_assessable"] * 8
    assert [u.discharged_by for u in delta.question_updates] == [None] * 8
    assert len(delta.answers) == 8


def test_a_child_that_says_more_stops_the_collapse(open_path):
    prepared = open_path.prepared
    replies = gap_replies(prepared, "the hops of CF-1")
    replies["c4"] = flat_of(prepared.children[3], kind="unknown", note="No sentence.")
    delta = _compile(open_path, replies)
    assert [u.status for u in delta.question_updates][3] == "unknown"
    assert [u.discharged_by for u in delta.question_updates] == [None] * 8
    assert len(delta.answers) == 8


def test_a_child_that_fails_stops_the_collapse(open_path):
    replies = gap_replies(open_path.prepared, "the hops of CF-1")
    del replies["c2"]
    delta = _compile(open_path, replies)
    assert [u.discharged_by for u in delta.question_updates] == [None] * 8
    assert delta.question_updates[1].status == "open"
    assert delta.request.outcome == "partial"


def test_a_seed_with_a_known_path_is_not_collapsed():
    case = case_open_path(flows=(), path=())
    delta = _compile(case, gap_replies(case.prepared, "the hops of CF-1"))
    assert [u.status for u in delta.question_updates] == ["not_assessable"] * 8
    assert len(delta.answers) == 8


def test_a_seed_with_one_part_open_is_collapsed():
    case = case_open_path(flows=())
    delta = _compile(case, gap_replies(case.prepared, "the hops of CF-1"))
    assert len(delta.answers) == 1


def test_children_of_a_subject_that_is_no_seed_are_not_collapsed(three_children):
    snap = three_children.snap
    spec = by_name("review_vulnerability_wording")
    scopes = [s.scope for s in spec.enumerate(snap) if s.key == "V-1"][:2]
    children = tuple(
        child_of(snap, spec.name, "V-1", scope, f"c{n}")
        for n, scope in enumerate(scopes, 1)
    )
    case = case_of(snap, children)
    delta = _compile(case, gap_replies(case.prepared, "the owner"))
    assert [u.discharged_by for u in delta.question_updates] == [None, None]
    assert len(delta.answers) == 2


def test_each_seed_keeps_its_own_first_question(open_path):
    snap = open_path.snap
    children = (
        child_of(snap, "explain_control_path", "SD-3", "case=sent_not_received", "c1"),
        child_of(snap, "explain_control_path", "SD-3", "case=security", "c2"),
        child_of(snap, "explain_process_behaviour", "SD-4", "case=security", "c3"),
        child_of(
            snap, "explain_process_behaviour", "SD-4", "case=does_not_respond", "c4"
        ),
    )
    case = case_of(snap, children)
    delta = _compile(case, gap_replies(case.prepared, "the hops of CF-1"))
    keys = [c.info.key for c in children]
    assert [u.discharged_by for u in delta.question_updates] == [
        None,
        keys[0].text(),
        None,
        keys[2].text(),
    ]
    assert [a.question for a in delta.answers] == [keys[0], keys[2]]


# Checking a delta and splitting off what the check rejects.


def _compiled(case):
    return _compile(case, three_replies(case.prepared))


def _dangling(delta, handle="n2"):
    """The delta with the loss that record `handle` names replaced by one that
    does not exist."""

    def broken(new):
        if new.handle != handle:
            return new
        record = new.record.model_copy(update={"losses": ("L-999",)})
        return new.model_copy(update={"record": record})

    return delta.model_copy(update={"new": tuple(broken(n) for n in delta.new)})


def test_check_names_the_new_element_that_dangles(three_children):
    snap = three_children.snap
    before = snap.model_dump_json()
    report = check(snap, _dangling(_compiled(three_children)))
    (finding,) = report.blocking
    assert finding.rule == "structure.dangling_reference"
    assert finding.subjects == ("n2",)
    assert "L-999" in finding.message
    assert report.findings == report.blocking
    assert snap.model_dump_json() == before


def test_check_finds_nothing_in_a_good_delta(three_children):
    report = check(three_children.snap, _compiled(three_children))
    assert report == CheckReport(blocking=(), findings=())


def test_check_reports_a_finding_that_does_not_block():
    snap = payments_complete().snapshot
    template = snap.responsibilities[0]
    record = template.model_copy(update={"id": "n1", "rev": 0})
    delta = CandidateDelta(
        base_rev=snap.rev, new=(NewRecord(handle="n1", record=record),)
    )
    report = check(snap, delta)
    (finding,) = report.findings
    assert finding.rule == "structure.responsibility_unallocated"
    assert finding.subjects == ("n1",)
    assert report.blocking == ()


def test_check_does_not_report_what_the_snapshot_already_has(three_children):
    snap = three_children.snap
    assert check_structure(snap)
    report = check(snap, _compiled(three_children))
    assert report.findings == ()


def test_split_rejected_drops_the_child_that_the_check_names(three_children):
    snap = three_children.snap
    delta = _dangling(_compiled(three_children))
    split = split_rejected(delta, check(snap, delta))
    assert [a.id for a in split.answers] == ["n6", "n8"]
    assert [n.handle for n in split.new] == ["n4", "n5", "n7"]
    first, second, third = split.question_updates
    assert first.status == "open" and first.answer is None
    assert first.correction == "RD-1.losses[] names L-999, which does not resolve"
    assert (second.status, second.answer) == ("answered", "n6")
    assert (third.status, third.answer) == ("answered", "n8")
    assert split.request.outcome == "partial"
    assert split.request_id == delta.request_id
    assert split.content_digest == delta.content_digest


def test_a_split_delta_adds_nothing_that_dangles(three_children):
    snap = three_children.snap
    delta = _dangling(_compiled(three_children))
    split = split_rejected(delta, check(snap, delta))
    after = add_outputs(snap, allocate_handles(snap, split))
    assert not [f for f in check_structure(after) if "dangling" in f.rule]
    assert check(snap, split).blocking == ()


def test_split_rejected_leaves_a_delta_the_check_does_not_name(three_children):
    delta = _compiled(three_children)
    assert split_rejected(delta, CheckReport(blocking=(), findings=())) is delta
    stray = check(three_children.snap, _dangling(delta)).blocking[0]
    elsewhere = stray.model_copy(update={"subjects": ("n99",)})
    report = CheckReport(blocking=(elsewhere,), findings=(elsewhere,))
    assert split_rejected(delta, report) is delta


def test_split_rejected_joins_the_messages_of_one_child(three_children):
    delta = _compiled(three_children)
    stray = check(three_children.snap, _dangling(delta)).blocking[0]
    other = stray.model_copy(update={"message": "second problem", "subjects": ("n1",)})
    report = CheckReport(blocking=(stray, other, other), findings=())
    split = split_rejected(delta, report)
    assert split.question_updates[0].correction == f"{stray.message}; second problem"


def test_split_rejected_takes_the_edits_and_claims_of_the_child(vuln_review):
    snap, prepared = vuln_review
    delta = _only(vuln_review, **rewrite_reply(prepared.children[0]))
    claim = freshness_claim("n9", "polled", "day").model_copy(
        update={"derived_from": delta.findings[0].derived_from[:1]}
    )
    delta = delta.model_copy(update={"claims": (claim,)})
    blocking = delta.findings[0].model_copy(update={"subjects": (delta.answers[0].id,)})
    split = split_rejected(delta, CheckReport(blocking=(blocking,), findings=()))
    assert (split.answers, split.edits, split.claims, split.findings) == (
        (),
        (),
        (),
        (),
    )
    assert split.question_updates[0].status == "open"


# The other steps of a compiled delta.


def test_outcomes_of_one_child_do_not_reach_another(three_children):
    snap, prepared = three_children
    rnd = Round(prepared=prepared, max_corrections=2, repeated=False)
    replies = three_replies(prepared)
    child = prepared.children[1]
    alone = child_outcome(snap, rnd, child, replies["c2"], 0)
    assert alone.handles == 3 and not alone.failed
    assert [n.handle for n in alone.delta.new] == ["n1", "n2"]
    assert alone.delta.answers[0].id == "n3"
    assert alone.after is not None and alone.after.rev == snap.rev


def test_a_child_that_is_invalid_changes_nothing(three_children):
    snap, prepared = three_children
    rnd = Round(prepared=prepared, max_corrections=2, repeated=False)
    child = prepared.children[1]
    outcome = child_outcome(snap, rnd, child, _invalid(prepared), 4)
    assert outcome.failed and outcome.handles == 0 and outcome.after is None
    assert outcome.delta == CandidateDelta()
    assert outcome.update.status == "open" and outcome.update.correction


def test_an_invalid_child_after_the_corrections_ends_unknown(three_children):
    snap, prepared = three_children
    key = prepared.children[0].info.key
    rnd = Round(prepared=prepared, max_corrections=2, repeated=False)
    outcome = invalid_outcome(asked(snap, prepared, attempts=2), rnd, key, "bad")
    assert outcome.update.status == "unknown"
    assert outcome.update.reason == "invalid_after_corrections: bad"
    assert outcome.failed
    sooner = invalid_outcome(asked(snap, prepared, attempts=1), rnd, key, "bad")
    assert (sooner.update.status, sooner.update.correction) == ("open", "bad")


def test_a_repeated_reply_ends_unknown_whatever_the_attempts(three_children):
    snap, prepared = three_children
    key = prepared.children[0].info.key
    rnd = Round(prepared=prepared, max_corrections=2, repeated=True)
    outcome = invalid_outcome(snap, rnd, key, "bad")
    assert outcome == identical_failure(key)
    assert outcome.update.reason == "identical_failure" and outcome.failed


def test_a_question_the_snapshot_lacks_starts_at_no_attempts(three_children):
    snap, prepared = three_children
    key = prepared.children[0].info.key
    rnd = Round(prepared=prepared, max_corrections=0, repeated=False)
    bare = snap.model_copy(update={"questions": ()})
    assert invalid_outcome(bare, rnd, key, "bad").update.status == "unknown"
    rnd = Round(prepared=prepared, max_corrections=1, repeated=False)
    assert invalid_outcome(bare, rnd, key, "bad").update.status == "open"


def test_missing_context_that_is_not_offered_raises(judge_child):
    snap, prepared = judge_child
    rnd = Round(prepared=prepared, max_corrections=2, repeated=False)
    with pytest.raises(ValueError, match="spans.*loss_statements, tool_schema"):
        missing_context_outcome(
            snap,
            rnd,
            prepared.children[0],
            MissingContext(kind="missing_context", needs="spans"),
        )


def test_outcomes_delta_orders_the_updates_by_child(three_children):
    snap, prepared = three_children
    rnd = Round(prepared=prepared, max_corrections=2, repeated=False)
    replies = three_replies(prepared)
    outcomes = tuple(
        child_outcome(snap, rnd, child, replies[child.info.child], 0)
        for child in prepared.children
    )
    record = RequestRecord(
        request_id="req-1",
        family="fam-alpha",
        children=(),
        attempt=0,
        acquirer="acq-alpha",
        model_profile="model-a",
        input_tokens=0,
        output_tokens=0,
        transport_retries=0,
        outcome="applied",
        reply_digest="d" * 64,
    )
    delta = outcomes_delta(prepared, outcomes, record)
    assert [u.key for u in delta.question_updates] == [o.key for o in outcomes]
    assert (delta.request_id, delta.base_rev) == ("req-1", snap.rev)
    assert delta.content_digest == "d" * 64
    assert delta.request is record
    assert len(delta.answers) == 3


# Handles inside every kind of reference.


def test_allocation_follows_a_handle_into_pairs_and_edit_values():
    snap = payments_complete().snapshot
    claims = (
        freshness_claim("n1", "polled", "day"),
        freshness_claim("n2", "periodic_copy", "month"),
    )
    conflict = ClaimConflict(
        id="n3",
        subject="IF-1",
        attribute="freshness",
        claims=(("n1", 0), ("n2", 0)),
        overlap=ClaimScope(items=frozenset({"IF-1"})),
        rule="single_valued",
    )
    loss = snap.losses[0].model_copy(update={"id": "n4"})
    edits = (
        Edit(id="V-1", rev=0, fields=(("losses", '["L-1","n4"]'),)),
        Edit(id="V-1", rev=0, fields=(("condition", '"About n4"'),)),
        Edit(id="V-404", rev=0, fields=(("losses", '["n4"]'),)),
    )
    delta = CandidateDelta(
        base_rev=snap.rev,
        claims=claims,
        new=(
            NewRecord(handle="n3", record=conflict),
            NewRecord(handle="n4", record=loss),
        ),
        edits=edits,
    )
    done = allocate_handles(snap, delta)
    assert [c.id for c in done.claims] == ["CL-1", "CL-2"]
    assert [n.handle for n in done.new] == ["CCF-1", "L-2"]
    assert done.new[0].record.claims == (("CL-1", 0), ("CL-2", 0))
    assert [e.fields for e in done.edits] == [
        (("losses", '["L-1","L-2"]'),),
        (("condition", '"About n4"'),),
        (("losses", '["n4"]'),),
    ]


def test_allocation_follows_a_handle_into_a_nested_edit_value():
    snap = with_added(payments_complete().snapshot, access_claim("CL-1", "A-1"))
    actor = snap.actors[0].model_copy(update={"id": "n1"})
    edit = Edit(id="CL-1", rev=0, fields=(("value", '{"actor":"n1","kind":"access"}'),))
    delta = CandidateDelta(
        base_rev=snap.rev, new=(NewRecord(handle="n1", record=actor),), edits=(edit,)
    )
    done = allocate_handles(snap, delta)
    assert done.new[0].handle == "A-2"
    assert done.edits[0].fields == (("value", '{"actor":"A-2","kind":"access"}'),)
