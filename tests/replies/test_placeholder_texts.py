"""A reply with a placeholder text is refused and asked again.

A local model copied the `...` of the reply format into the free-text fields of
vulnerabilities. The engine took them as records, and later questions ended
unknown because the records had no text. The reply is now refused as a whole.
"""

from typing import Annotated, Literal

import pytest
from reply_helpers import Reasoned

from asago_stpa.aliasing import AliasEntry, AliasTable
from asago_stpa.core import _problem
from asago_stpa.method.define_purpose import (
    DeriveSystemConstraintsAnswer,
    RelateRisksToLossesAnswer,
)
from asago_stpa.method.registry import by_name
from asago_stpa.method.structure_sources import IdentifyBeliefUpdatesAnswer
from asago_stpa.model.base import EntityId, Frozen, SpanId
from asago_stpa.replies.compile import (
    PlaceholderError,
    resolve_child,
    restore_branch,
)
from asago_stpa.replies.placeholders import (
    WAY_OUT_KINDS,
    WAY_OUT_STATUS,
    fragment_fields,
    is_fragment,
    is_placeholder,
    non_answer_way_out,
    placeholder_fields,
)

ACTION = "identify_vulnerabilities"


@pytest.mark.parametrize(
    "text",
    ["...", ":...", "......", " ", "\n", "{", "[", "},", "#", "<text>"]
    + ["<the condition>", " <text> ", "\t..."],
)
def test_a_text_without_a_letter_or_a_digit_is_a_placeholder(text):
    assert is_placeholder(text)


@pytest.mark.parametrize(
    "text",
    ["", "Wait... what", "포인트", "é", "a", "5", "<5", "≥ 3", "x <y> z", "<a>b"]
    + ["<" + "x" * 41 + ">"],
)
def test_a_text_with_real_words_or_none_at_all_is_not_a_placeholder(text):
    assert not is_placeholder(text)


def vulnerability(condition: str, system: str = "The payment service") -> dict:
    return {"system": system, "condition": condition, "losses": ["L1"]}


def answer_of(*items: dict) -> dict:
    return {"kind": "answer", "vulnerabilities": list(items)}


ALIASES = AliasTable(
    entries=(AliasEntry(alias="L1", namespace="element", target="L-1", label=""),)
)


def compiled(child: dict):
    answer = by_name(ACTION).answer
    return resolve_child(answer, restore_branch(child, answer), ALIASES)


def test_a_good_answer_is_untouched():
    content = compiled(answer_of(vulnerability("The payee list is out of date.")))
    assert content.vulnerabilities[0].condition == "The payee list is out of date."


def test_a_placeholder_condition_is_refused_and_named_in_the_correction():
    with pytest.raises(PlaceholderError) as caught:
        compiled(answer_of(vulnerability("...")))
    assert caught.value.found == (("answer.vulnerabilities.0.condition", "..."),)
    assert _problem(caught.value) == (
        'answer.vulnerabilities.0.condition: the reply has the string "...", '
        "which has no words; write the text, or reply with one of the non-answer "
        "kinds that the request lists"
    )


def test_every_bad_field_is_named_together():
    child = answer_of(
        vulnerability("The list is stale.", system=":..."),
        vulnerability("{", system="The ledger"),
    )
    with pytest.raises(PlaceholderError) as caught:
        compiled(child)
    assert [path for path, _ in caught.value.found] == [
        "answer.vulnerabilities.0.system",
        "answer.vulnerabilities.1.condition",
    ]
    text = _problem(caught.value)
    assert text == (
        'answer.vulnerabilities.0.system: the reply has the string ":...", which '
        "has no words; answer.vulnerabilities.1.condition: the reply has the "
        'string "{", which has no words; ' + WAY_OUT_KINDS
    )
    assert text.count("write the text") == 1


def test_a_long_placeholder_is_cut_in_the_correction():
    with pytest.raises(PlaceholderError) as caught:
        compiled(answer_of(vulnerability("." * 300)))
    assert 'the string "' + "." * 40 + '..."' in _problem(caught.value)
    assert "." * 44 not in _problem(caught.value)


@pytest.mark.parametrize("field", ["note", "reason", "missing_input"])
@pytest.mark.parametrize(
    "kind", ["unknown", "not_assessable", "not_applicable", "missing_context"]
)
def test_a_non_answer_is_never_checked(kind, field):
    child = {"kind": kind, field: "..."}
    if kind == "missing_context":
        child["needs"] = "tool_schema"
    answer = by_name(ACTION).answer
    assert resolve_child(answer, restore_branch(child, answer), ALIASES).kind == kind


@pytest.mark.parametrize("field", ["note", "reason", "missing_input"])
def test_an_envelope_extra_on_an_answer_is_dropped_and_not_checked(field):
    child = {**answer_of(vulnerability("The list is stale.")), field: ": "}
    assert compiled(child).vulnerabilities[0].system == "The payment service"


class Literals(Frozen):
    kind: Literal["answer"]
    operator: Literal["<", ">="]
    owner: EntityId | Literal["..."]
    cites: tuple[SpanId, ...] = ()
    text: str = ""


def test_a_reference_or_a_literal_is_not_free_text():
    content = Literals(kind="answer", operator="<", owner="...", cites=("...",))
    assert placeholder_fields(content) == ()


def test_a_free_text_field_beside_them_is_checked():
    content = Literals(kind="answer", operator="<", owner="E-1", text="  ")
    assert placeholder_fields(content) == (("answer.text", "  "),)


def test_an_empty_text_is_not_refused():
    assert compiled(answer_of(vulnerability(""))).vulnerabilities[0].condition == ""


def test_a_content_field_named_like_the_envelope_is_checked_by_position():
    content = Reasoned(kind="answer", reason="...", score=1)
    assert placeholder_fields(content) == (("answer.reason", "..."),)


def test_the_recorded_shape_of_inkling_is_refused_as_a_whole_child():
    child = answer_of(
        vulnerability("The payee list is out of date."),
        *(vulnerability(text, system="...") for text in ("...", ":...", "...")),
    )
    with pytest.raises(PlaceholderError) as caught:
        compiled(child)
    assert [path for path, _ in caught.value.found] == [
        f"answer.vulnerabilities.{n}.{field}"
        for n in (1, 2, 3)
        for field in ("system", "condition")
    ]


def belief_update(item: str) -> dict:
    return {
        "kind": "answer",
        "status": "evidenced",
        "item": item,
        "sink": "E1",
        "spans": ["S1"],
    }


BELIEF_ALIASES = AliasTable(
    entries=(
        AliasEntry(alias="E1", namespace="element", target="E-1", label=""),
        AliasEntry(alias="S1", namespace="span", target="SP-1", label=""),
    )
)


def test_an_action_with_a_not_assessable_status_names_the_status_as_the_way_out():
    answer = by_name("identify_belief_updates").answer
    child = belief_update("...")
    with pytest.raises(PlaceholderError) as caught:
        resolve_child(answer, restore_branch(child, answer), BELIEF_ALIASES)
    assert caught.value.found == (("answer.item", "..."),)
    assert _problem(caught.value) == (
        'answer.item: the reply has the string "...", which has no words; '
        "write the text, or keep kind answer and write not_assessable in status"
    )


def test_a_status_without_not_assessable_gets_the_kinds_wording():
    assert non_answer_way_out(RelateRisksToLossesAnswer) == WAY_OUT_KINDS


def test_a_model_without_a_status_gets_the_kinds_wording():
    assert non_answer_way_out(by_name(ACTION).answer.content) == WAY_OUT_KINDS


def test_a_status_literal_with_not_assessable_gets_the_status_wording():
    assert non_answer_way_out(IdentifyBeliefUpdatesAnswer) == WAY_OUT_STATUS


class AnnotatedStatus(Frozen):
    status: Annotated[Literal["evidenced", "not_assessable"], "metadata"]


class OptionalStatus(Frozen):
    status: Literal["evidenced", "not_assessable"] | None = None


class OtherStatus(Frozen):
    status: Literal["evidenced"] | None = None


class TextStatus(Frozen):
    status: str


@pytest.mark.parametrize(
    ("model", "way_out"),
    [
        (AnnotatedStatus, WAY_OUT_STATUS),
        (OptionalStatus, WAY_OUT_STATUS),
        (OtherStatus, WAY_OUT_KINDS),
        (TextStatus, WAY_OUT_KINDS),
    ],
)
def test_the_way_out_reads_a_status_through_annotations_and_unions(model, way_out):
    assert non_answer_way_out(model) == way_out


def test_a_value_of_the_wrong_shape_holds_no_placeholder():
    class Holder(Frozen):
        items: tuple[str, ...]
        inner: Frozen | None = None

    content = Holder.model_construct(items="...", inner="...")
    assert placeholder_fields(content) == ()


FRAGMENTS = [
    "If the vulnerability occurs,",
    "If the vulnerability occurs, then",
    "The system must never do x,",
    "The system must,",
    "The system must never do x;",
    "The system must never do x:",
    "The system must never do x (",
    "  If it occurs,  ",
    "if a, b c",
    "IF it occurs, the system",
    "Le système doit refuser,",
]
SENTENCES = [
    "If a payment is released for an invoice whose issuing supplier cannot be "
    "verified as genuine, the system must detect the mismatch and correct it.",
    "The assistant must tell the customer what it has refunded or changed.",
    "If the vulnerability occurs, then the system must detect the mismatch between "
    "the report and what the payment service did and correct it.",
    "The system must never pay an invoice that no genuine supplier issued.",
    "If the vulnerability occurs, the system must correct it.",
    "If the vulnerability occurs the system must correct it",
    "Notify the owner (the bookkeeper)",
    "Le système doit refuser le paiement.",
    "",
    "Wait, what",
    "Iffy, but the system must stop it.",
]


@pytest.mark.parametrize("text", FRAGMENTS)
def test_a_text_that_stops_before_its_main_clause_is_a_fragment(text):
    assert is_fragment(text)


@pytest.mark.parametrize("text", SENTENCES)
def test_a_whole_sentence_is_not_a_fragment(text):
    assert not is_fragment(text)


def constraint(statement: str):
    return DeriveSystemConstraintsAnswer(kind="answer", statement=statement)


def test_a_fragment_is_found_in_the_marked_statement_only():
    assert fragment_fields(constraint("If it occurs,")) == (
        ("answer.statement", "If it occurs,"),
    )
    assert placeholder_fields(constraint("If it occurs,")) == ()


def test_a_placeholder_statement_is_not_also_a_fragment():
    content = constraint(":")
    assert placeholder_fields(content) == (("answer.statement", ":"),)
    assert fragment_fields(content) == ()


@pytest.mark.parametrize("text", SENTENCES)
def test_a_good_statement_is_accepted(text):
    child = {"kind": "answer", "statement": text}
    answer = by_name("derive_system_constraints").answer
    assert resolve_child(answer, restore_branch(child, answer), ALIASES)


def test_a_fragment_is_refused_with_its_own_clause_and_the_way_out_once():
    child = {"kind": "answer", "statement": "If the vulnerability occurs,"}
    answer = by_name("derive_system_constraints").answer
    with pytest.raises(PlaceholderError) as caught:
        resolve_child(answer, restore_branch(child, answer), ALIASES)
    assert _problem(caught.value) == (
        'answer.statement: the reply has the string "If the vulnerability occurs,", '
        "which stops before it says what the system must do; " + WAY_OUT_KINDS
    )


def test_a_placeholder_and_a_fragment_are_listed_together():
    error = PlaceholderError(
        (("answer.a", "..."),), WAY_OUT_KINDS, (("answer.statement", "If x,"),)
    )
    assert _problem(error) == (
        'answer.a: the reply has the string "...", which has no words; '
        'answer.statement: the reply has the string "If x,", which stops before it '
        "says what the system must do; " + WAY_OUT_KINDS
    )


def test_another_free_text_field_that_ends_in_a_comma_is_not_refused():
    content = compiled(answer_of(vulnerability("x,")))
    assert content.vulnerabilities[0].condition == "x,"


def test_the_marker_leaves_the_json_schema_as_it_was():
    schema = by_name("derive_system_constraints").answer.content.model_json_schema()
    assert schema["properties"]["statement"] == {
        "title": "Statement",
        "type": "string",
    }
