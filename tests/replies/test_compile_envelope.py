"""Tests for a child that leaves out its optional envelope fields and for the
promotion of a lone explanation to the field the branch owns."""

import json

import pytest
from pydantic import ValidationError
from reply_helpers import (
    Plain,
    Reasoned,
    answer_of,
    lean,
    reply_text,
)

from asago_stpa.method.replies import (
    MissingContext,
    NotApplicable,
    NotAssessable,
    Unknown,
)
from asago_stpa.replies.compile import NOT_GIVEN, decode, restore_branch

PLAIN = answer_of(Plain)
REASONED = answer_of(Reasoned)

OWN = {
    "not_applicable": "reason",
    "unknown": "note",
    "not_assessable": "missing_input",
}
TEXTS = ("reason", "note", "missing_input")
ABSENT = object()


def bare(kind):
    """The restored child of a `kind` that has no explanation to move: an
    `unknown` or a `not_assessable` records that none was given."""
    if kind == "not_applicable":
        return {"kind": kind}
    return {"kind": kind, OWN[kind]: NOT_GIVEN}


UNSET = [ABSENT, None, "", " ", "\t\n"]
UNSET_IDS = ["absent", "null", "empty", "space", "whitespace"]
CASES = [(kind, own, src) for kind, own in OWN.items() for src in TEXTS if src != own]
CASE_IDS = [f"{kind}-from-{src}" for kind, _, src in CASES]


def _child(kind, **fields):
    """A child as a model writes it: the kind and the fields that are set, with
    `ABSENT` marking a field that the child leaves out."""
    return {"kind": kind, **{k: v for k, v in fields.items() if v is not ABSENT}}


# A child that leaves out its envelope fields.


@pytest.mark.parametrize(
    ("child", "model"),
    [
        (lean(PLAIN, kind="answer", score=3), Plain(kind="answer", score=3)),
        (
            lean(PLAIN, kind="not_applicable", reason="out of scope"),
            NotApplicable(kind="not_applicable", reason="out of scope"),
        ),
        (
            lean(PLAIN, kind="unknown", note="no data"),
            Unknown(kind="unknown", note="no data"),
        ),
        (
            lean(PLAIN, kind="not_assessable", missing_input="tools"),
            NotAssessable(kind="not_assessable", missing_input="tools"),
        ),
        (
            lean(PLAIN, kind="missing_context", needs="spans"),
            MissingContext(
                kind="missing_context", needs="spans", missing_input="not given"
            ),
        ),
    ],
    ids=["answer", "not_applicable", "unknown", "not_assessable", "missing_context"],
)
def test_a_child_without_its_unused_envelope_fields_validates(child, model):
    assert PLAIN.validate(restore_branch(child, PLAIN)) == model


def test_a_lean_helper_child_holds_no_envelope_key_it_was_not_given():
    assert lean(PLAIN, kind="answer", score=3) == {"kind": "answer", "score": 3}
    assert lean(PLAIN, kind="unknown", note="n") == {
        "kind": "unknown",
        "score": None,
        "note": "n",
    }


def test_an_answer_that_leaves_out_every_envelope_key_restores_to_its_content():
    restored = restore_branch({"kind": "answer", "score": 3}, PLAIN)
    assert restored == {"kind": "answer", "score": 3}


def test_a_non_answer_that_leaves_out_every_other_key_restores_to_its_field():
    for kind, own in (*OWN.items(), ("missing_context", "needs")):
        restored = restore_branch({"kind": kind, own: "v"}, PLAIN)
        expected = {"kind": kind, own: "v"}
        if kind == "missing_context":
            expected["missing_input"] = "not given"
        assert restored == expected


def test_a_reply_that_omits_every_optional_key_decodes():
    raw = reply_text(
        c1={"kind": "answer", "score": 1},
        c2={"kind": "unknown", "score": None, "note": "n"},
    )
    assert decode(raw, ("c1", "c2")) == {
        "children": {
            "c1": {"kind": "answer", "score": 1},
            "c2": {"kind": "unknown", "score": None, "note": "n"},
        }
    }


def test_a_child_that_leaves_out_a_content_field_still_fails_validation():
    restored = restore_branch({"kind": "answer"}, PLAIN)
    assert restored == {"kind": "answer"}
    with pytest.raises(ValidationError):
        PLAIN.validate(restored)


# Promotion: one explanation in the wrong field moves to the owned field.


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
@pytest.mark.parametrize("state", UNSET, ids=UNSET_IDS)
def test_a_lone_explanation_moves_to_the_field_the_branch_owns(
    kind, own, source, state
):
    child = _child(kind, **{own: state, source: "the reason why"})
    restored = restore_branch(child, PLAIN)
    assert restored == {"kind": kind, own: "the reason why"}
    assert PLAIN.validate(restored).kind == kind


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
def test_a_lone_explanation_moves_beside_null_fields_and_null_extras(kind, own, source):
    child = lean(PLAIN, kind=kind, **{own: None, source: "why"}, needs=None)
    assert restore_branch(child, PLAIN) == {"kind": kind, own: "why"}


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
def test_the_promoted_text_keeps_its_whitespace(kind, own, source):
    child = _child(kind, **{source: "  why\n"})
    assert restore_branch(child, PLAIN) == {"kind": kind, own: "  why\n"}


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
@pytest.mark.parametrize("held", ["kept", " kept ", "x"])
def test_an_owned_field_with_text_is_not_replaced(kind, own, source, held):
    child = _child(kind, **{own: held, source: "other"})
    assert restore_branch(child, PLAIN) == {"kind": kind, own: held}


@pytest.mark.parametrize("kind", list(OWN))
@pytest.mark.parametrize("state", UNSET, ids=UNSET_IDS)
def test_two_explanations_in_the_other_fields_do_not_move(kind, state):
    own = OWN[kind]
    first, second = (name for name in TEXTS if name != own)
    child = _child(kind, **{own: state, first: "one", second: "two"})
    restored = restore_branch(child, PLAIN)
    unset = state is ABSENT or (state is None and kind != "not_applicable")
    expected = bare(kind) if unset else {"kind": kind, own: state}
    assert restored == expected
    if state in (ABSENT, None) and kind == "not_applicable":
        with pytest.raises(ValidationError):
            PLAIN.validate(restored)


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
def test_a_lone_explanation_with_no_text_in_the_owned_field_is_not_a_second_source(
    kind, own, source
):
    other = next(name for name in TEXTS if name not in (own, source))
    child = _child(kind, **{own: ABSENT, source: "why", other: "  "})
    assert restore_branch(child, PLAIN) == {"kind": kind, own: "why"}


@pytest.mark.parametrize("kind", list(OWN))
def test_blank_sources_do_not_move(kind):
    own = OWN[kind]
    first, second = (name for name in TEXTS if name != own)
    restored = restore_branch(_child(kind, **{first: "", second: " "}), PLAIN)
    assert restored == bare(kind)


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
@pytest.mark.parametrize("value", [0, 5, True, False, ["why"], {"a": "why"}, 1.5])
def test_a_source_that_is_no_string_does_not_move(kind, own, source, value):
    restored = restore_branch(_child(kind, **{source: value}), PLAIN)
    assert restored == bare(kind)


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
@pytest.mark.parametrize("value", [5, ["why"], True])
def test_a_source_that_is_no_string_is_not_a_second_source(kind, own, source, value):
    other = next(name for name in TEXTS if name not in (own, source))
    child = _child(kind, **{source: "why", other: value})
    assert restore_branch(child, PLAIN) == {"kind": kind, own: "why"}


@pytest.mark.parametrize("kind", list(OWN))
def test_an_owned_field_that_is_no_string_is_not_replaced(kind):
    own = OWN[kind]
    source = next(name for name in TEXTS if name != own)
    restored = restore_branch(_child(kind, **{own: 5, source: "why"}), PLAIN)
    assert restored == {"kind": kind, own: 5}


@pytest.mark.parametrize("kind", list(OWN))
@pytest.mark.parametrize("needs", ["spans", "tool_schema"])
def test_needs_is_never_a_source(kind, needs):
    child = _child(kind, needs=needs)
    assert restore_branch(child, PLAIN) == bare(kind)


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
def test_needs_is_not_a_second_source(kind, own, source):
    child = _child(kind, **{source: "why"}, needs="spans")
    assert restore_branch(child, PLAIN) == {"kind": kind, own: "why"}


@pytest.mark.parametrize("source", TEXTS)
@pytest.mark.parametrize("state", [ABSENT, None])
def test_needs_is_never_a_target(source, state):
    child = _child("missing_context", needs=state, **{source: "why"})
    restored = restore_branch(child, PLAIN)
    expected = {"kind": "missing_context", "missing_input": "why"}
    assert restored == (expected if state is ABSENT else {**expected, "needs": None})
    with pytest.raises(ValidationError):
        PLAIN.validate(restored)


@pytest.mark.parametrize("source", TEXTS)
def test_a_missing_context_child_with_needs_keeps_it_and_names_the_text(source):
    child = _child("missing_context", needs="spans", **{source: "why"})
    assert restore_branch(child, PLAIN) == {
        "kind": "missing_context",
        "needs": "spans",
        "missing_input": "why",
    }


@pytest.mark.parametrize("source", TEXTS)
def test_an_answer_does_not_promote_an_explanation(source):
    child = _child("answer", score=3, **{source: "why"})
    assert restore_branch(child, PLAIN) == {"kind": "answer", "score": 3}


@pytest.mark.parametrize("kind", ["bogus", "Unknown", "", None, 3, ["unknown"]])
def test_a_child_without_a_branch_does_not_promote(kind):
    restored = restore_branch({"kind": kind, "reason": "why"}, PLAIN)
    assert restored == (
        {"reason": "why"} if kind is None else {"kind": kind, "reason": "why"}
    )


def test_a_content_field_that_shares_an_envelope_name_is_a_target_when_owned():
    child = {"kind": "not_applicable", "note": "none apply", "score": None}
    assert restore_branch(child, REASONED) == {
        "kind": "not_applicable",
        "reason": "none apply",
    }


def test_a_content_field_that_shares_an_envelope_name_is_a_source_under_a_non_answer():
    child = {"kind": "unknown", "reason": "no data", "score": None}
    assert restore_branch(child, REASONED) == {"kind": "unknown", "note": "no data"}


def test_a_content_field_that_shares_an_envelope_name_stays_under_an_answer():
    child = {"kind": "answer", "reason": "because", "score": 2, "note": "x"}
    assert restore_branch(child, REASONED) == {
        "kind": "answer",
        "reason": "because",
        "score": 2,
    }


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
def test_promotion_leaves_the_payload_untouched(kind, own, source):
    child = _child(kind, **{own: None, source: "why"})
    before = json.dumps(child)
    restore_branch(child, PLAIN)
    assert json.dumps(child) == before


@pytest.mark.parametrize(("kind", "own", "source"), CASES, ids=CASE_IDS)
def test_a_promoted_child_leaves_no_extra_field_error(kind, own, source):
    child = lean(PLAIN, kind=kind, **{source: "why"})
    model = PLAIN.validate(restore_branch(child, PLAIN))
    assert model.model_dump() == {"kind": kind, own: "why"}


def test_a_field_other_than_the_envelope_never_moves():
    child = {"kind": "unknown", "remark": "why", "score": 1}
    restored = restore_branch(child, PLAIN)
    assert restored == {
        "kind": "unknown",
        "note": NOT_GIVEN,
        "remark": "why",
        "score": 1,
    }
    with pytest.raises(ValidationError):
        PLAIN.validate(restored)
