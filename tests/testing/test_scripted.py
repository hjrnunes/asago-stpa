"""Tests for the scripted acquirer: which entry answers which child, the
`$alias` placeholders and the unknown child that every other question gets."""

import asyncio
import json

import pytest

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest
from asago_stpa.core import WorkItem, prepare
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.testing.scripted import (
    UNSCRIPTED,
    ScriptedAcquirer,
    ScriptEntry,
    context_request,
)

UNKNOWN = {"kind": "unknown", "note": "not scripted in fixture"}
ANSWER = {"kind": "answer", "status": "expressed", "losses": []}


def _child(
    name: str,
    action: str,
    subject: str,
    labels: tuple[str, ...],
    scope: str = "",
    widened: tuple[str, ...] = (),
) -> ChildInfo:
    key = QuestionKey(action=action, subject=subject, scope=scope)
    return ChildInfo(child=name, key=key, subject_labels=labels, widened=widened)


def _request(
    children: tuple[ChildInfo, ...],
    aliases: tuple[tuple[str, str], ...] = (),
) -> RenderedRequest:
    return RenderedRequest(
        request_id="0123456789abcdef",
        family="define_purpose",
        children=tuple(info.key.text() for info in children),
        child_info=children,
        alias_labels=aliases,
        system="system",
        user="user",
        reply_schema={"type": "object"},
        prompt_hash="a" * 64,
        schema_hash="b" * 64,
        alias_hash="c" * 64,
        base_rev=0,
        attempt=0,
    )


def _reply(acquirer: ScriptedAcquirer, request: RenderedRequest) -> dict:
    """The children of the reply, by reply key."""
    sub = asyncio.run(acquirer.acquire(request))
    return json.loads(sub.content)["children"]


def _entry(
    action: str = "define_scope",
    label: str = "use case",
    scope: str = "",
    answer: dict | None = None,
) -> ScriptEntry:
    return ScriptEntry(
        action=action,
        subject_label=label,
        scope=scope,
        answer=ANSWER if answer is None else answer,
    )


@pytest.fixture
def rendered_two_children() -> RenderedRequest:
    return _request(
        (
            _child("c1", "define_scope", "doc-use-case", ("the use case",)),
            _child("c2", "identify_stakeholders", "SCO-1", ("Payments scope",)),
        )
    )


@pytest.fixture
def rendered_risk_child() -> RenderedRequest:
    return _request(
        (
            _child(
                "c1",
                "relate_risks_to_losses",
                "risk-a",
                ("Email compromise",),
                scope="risks",
            ),
        ),
        aliases=(("R1", "Email compromise"), ("L-1", "funds lost")),
    )


# The tests the task names.


def test_unmatched_children_are_unknown(rendered_two_children):
    sub = asyncio.run(ScriptedAcquirer(()).acquire(rendered_two_children))
    children = json.loads(sub.content)["children"]
    assert set(children) == {"c1", "c2"}
    assert all(c["kind"] == "unknown" for c in children.values())
    assert all(c["note"] == "not scripted in fixture" for c in children.values())


def test_alias_placeholders_resolve(rendered_risk_child):
    acq = ScriptedAcquirer(
        (
            ScriptEntry(
                action="relate_risks_to_losses",
                subject_label="email compromise",
                scope="risks",
                answer={
                    "kind": "answer",
                    "status": "expressed",
                    "losses": ["$alias(funds lost)"],
                },
            ),
        )
    )
    content = json.loads(asyncio.run(acq.acquire(rendered_risk_child)).content)
    assert "$alias" not in json.dumps(content)
    assert content["children"]["c1"]["losses"] == ["L-1"]


# The unknown child.


def test_the_unscripted_child_is_the_constant_the_module_names():
    assert UNSCRIPTED == UNKNOWN


def test_an_unmatched_child_gets_its_own_copy_of_the_unknown_child(
    rendered_two_children,
):
    children = _reply(ScriptedAcquirer(()), rendered_two_children)
    children["c1"]["note"] = "changed"
    assert UNSCRIPTED == UNKNOWN
    assert children["c2"] == UNKNOWN


def test_a_script_answers_only_the_children_its_entries_match(rendered_two_children):
    acq = ScriptedAcquirer((_entry(),))
    assert _reply(acq, rendered_two_children) == {"c1": ANSWER, "c2": UNKNOWN}


def test_each_child_gets_the_answer_of_its_own_entry(rendered_two_children):
    first = _entry(answer={"kind": "answer", "which": "first"})
    second = _entry("identify_stakeholders", "payments", answer={"which": "second"})
    children = _reply(ScriptedAcquirer((second, first)), rendered_two_children)
    assert children == {
        "c1": {"kind": "answer", "which": "first"},
        "c2": {"which": "second"},
    }


def test_the_reply_lists_the_children_in_the_order_of_the_request():
    request = _request(
        (
            _child("c2", "define_scope", "doc-use-case", ("the use case",)),
            _child("c1", "define_scope", "doc-use-case", ("the use case",)),
        )
    )
    sub = asyncio.run(ScriptedAcquirer(()).acquire(request))
    assert list(json.loads(sub.content)["children"]) == ["c2", "c1"]


def test_a_request_with_no_children_gets_an_empty_reply():
    sub = asyncio.run(ScriptedAcquirer((_entry(),)).acquire(_request(())))
    assert json.loads(sub.content) == {"children": {}}


# Matching.


def _answered(entry: ScriptEntry, child: ChildInfo) -> bool:
    """Whether `entry` answers `child`, rather than the unknown child."""
    children = _reply(ScriptedAcquirer((entry,)), _request((child,)))
    return children["c1"] == ANSWER


def test_the_subject_label_matches_as_a_case_insensitive_substring():
    child = _child("c1", "define_scope", "doc-use-case", ("The Use Case",))
    assert _answered(_entry(label="use case"), child)
    assert _answered(_entry(label="THE USE"), child)
    assert _answered(_entry(label="The Use Case"), child)
    assert not _answered(_entry(label="use cases"), child)
    assert not _answered(_entry(label="scope"), child)


def test_a_child_matches_when_any_of_its_labels_does():
    child = _child("c1", "define_scope", "doc-use-case", ("alpha", "the use case"))
    assert _answered(_entry(label="use case"), child)
    assert _answered(_entry(label="alpha"), child)
    assert not _answered(_entry(label="beta"), child)


def test_an_entry_with_an_empty_label_matches_any_child_that_has_a_label():
    labelled = _child("c1", "define_scope", "doc-use-case", ("the use case",))
    bare = _child("c1", "define_scope", "doc-use-case", ())
    assert _answered(_entry(label=""), labelled)
    assert not _answered(_entry(label=""), bare)


def test_the_action_must_equal_the_action_of_the_question():
    child = _child("c1", "define_scope", "doc-use-case", ("the use case",))
    assert _answered(_entry(action="define_scope"), child)
    assert not _answered(_entry(action="define_scop"), child)
    assert not _answered(_entry(action="define_scope_x"), child)
    assert not _answered(_entry(action="Define_Scope"), child)


def test_a_scope_must_equal_the_scope_of_the_question():
    child = _child("c1", "define_scope", "doc-use-case", ("the use case",), "risks")
    assert _answered(_entry(scope="risks"), child)
    assert not _answered(_entry(scope="risk"), child)
    assert not _answered(_entry(scope="other"), child)


def test_an_entry_without_a_scope_answers_only_a_question_without_one():
    bare = _child("c1", "define_scope", "doc-use-case", ("the use case",), "")
    assert _answered(_entry(scope=""), bare)
    for scope in ("risks", "ls-3"):
        child = _child("c1", "define_scope", "doc-use-case", ("the use case",), scope)
        assert not _answered(_entry(scope=""), child)
        assert _answered(_entry(scope=scope), child)


def test_a_scope_matches_the_scope_of_the_question_and_no_other():
    scoped = _child("c1", "define_scope", "doc-use-case", ("the use case",), "risks")
    other = _child("c2", "define_scope", "doc-use-case", ("the use case",), "")
    request = _request((scoped, other))
    first = _entry(scope="risks", answer={"which": "risks"})
    second = _entry(scope="", answer={"which": "bare"})
    assert _reply(ScriptedAcquirer((second, first)), request) == {
        "c1": {"which": "risks"},
        "c2": {"which": "bare"},
    }


def test_the_first_matching_entry_wins():
    child = _child("c1", "define_scope", "doc-use-case", ("the use case",))
    skipped = _entry(label="elsewhere", answer={"which": "skipped"})
    first = _entry(answer={"which": "first"})
    later = _entry(label="use", answer={"which": "later"})
    acq = ScriptedAcquirer((skipped, first, later))
    assert _reply(acq, _request((child,)))["c1"] == {"which": "first"}


def test_an_entry_that_matches_in_every_field_but_one_does_not_answer():
    child = _child("c1", "define_scope", "doc-use-case", ("the use case",), "risks")
    near = (
        _entry(action="other", scope="risks"),
        _entry(label="other", scope="risks"),
        _entry(scope="other"),
    )
    assert _reply(ScriptedAcquirer(near), _request((child,))) == {"c1": UNKNOWN}


# The placeholders.


def _aliased(answer: object, aliases=(("E-1", "Customer"),)) -> object:
    """The answer of a one-entry script after the placeholders resolved."""
    request = _request(
        (_child("c1", "define_scope", "doc-use-case", ("the use case",)),), aliases
    )
    acq = ScriptedAcquirer((_entry(answer={"value": answer}),))
    return _reply(acq, request)["c1"]["value"]


def test_a_placeholder_is_replaced_by_the_alias_of_its_label():
    assert _aliased("$alias(Customer)") == "E-1"


def test_a_placeholder_resolves_inside_lists_and_objects_at_any_depth():
    answer = {"one": ["$alias(Customer)", {"two": ["x", "$alias(Customer)"]}]}
    assert _aliased(answer) == {"one": ["E-1", {"two": ["x", "E-1"]}]}


def test_a_value_that_is_no_placeholder_stays_as_it_is():
    answer = ["plain", 3, True, None, 1.5, "$alias", "$alias(", "see $alias(Customer)"]
    assert _aliased(answer) == answer


def test_a_placeholder_must_fill_the_whole_string():
    assert _aliased("pay $alias(Customer) now") == "pay $alias(Customer) now"
    assert _aliased(" $alias(Customer)") == " $alias(Customer)"


def test_a_label_may_hold_parentheses():
    aliases = (("E-2", "Pay (manual)"),)
    assert _aliased("$alias(Pay (manual))", aliases) == "E-2"


def test_a_label_matches_exactly():
    for label in ("customer", "Custom", "Customer ", "Customers"):
        with pytest.raises(ValueError, match=f"'{label}'"):
            _aliased(f"$alias({label})")


def test_a_placeholder_with_no_label_in_the_request_names_the_label():
    with pytest.raises(ValueError, match="'Missing label'"):
        _aliased("$alias(Missing label)", aliases=())


def test_the_first_alias_of_a_label_in_table_order_wins():
    aliases = (("E-7", "Customer"), ("E-3", "Customer"), ("E-1", "Other"))
    assert _aliased("$alias(Customer)", aliases) == "E-7"


def test_a_key_of_an_answer_is_no_placeholder():
    request = _request(
        (_child("c1", "define_scope", "doc-use-case", ("the use case",)),),
        (("E-1", "Customer"),),
    )
    acq = ScriptedAcquirer((_entry(answer={"$alias(Customer)": "x"}),))
    assert _reply(acq, request)["c1"] == {"$alias(Customer)": "x"}


def test_resolving_placeholders_leaves_the_entry_as_written():
    answer = {"losses": ["$alias(Customer)"]}
    entry = _entry(answer=answer)
    request = _request(
        (_child("c1", "define_scope", "doc-use-case", ("the use case",)),),
        (("E-1", "Customer"),),
    )
    acq = ScriptedAcquirer((entry,))
    assert _reply(acq, request) == _reply(acq, request)
    assert entry.answer == {"losses": ["$alias(Customer)"]}


def test_a_placeholder_whose_label_the_request_lacks_fails_the_whole_reply(
    rendered_two_children,
):
    acq = ScriptedAcquirer((_entry(answer={"losses": ["$alias(Customer)"]}),))
    with pytest.raises(ValueError, match="Customer"):
        _reply(acq, rendered_two_children)


# The context an entry asks for.

ASKED = context_request("spans")


def _needing(needs: str | None = "spans", answer: dict | None = None) -> ScriptEntry:
    return ScriptEntry(
        action="define_scope",
        subject_label="use case",
        needs=needs,
        answer=ANSWER if answer is None else answer,
    )


def _widened(*kinds: str, aliases: tuple[tuple[str, str], ...] = ()) -> RenderedRequest:
    """A request of one child whose view was widened with `kinds`."""
    child = _child(
        "c1", "define_scope", "doc-use-case", ("the use case",), widened=kinds
    )
    return _request((child,), aliases)


def test_an_entry_that_needs_a_kind_asks_for_it_while_the_child_lacks_it():
    reply = _reply(ScriptedAcquirer((_needing(),)), _widened())
    assert reply == {"c1": ASKED}


def test_an_entry_that_needs_a_kind_answers_once_the_child_has_it():
    reply = _reply(ScriptedAcquirer((_needing(),)), _widened("spans"))
    assert reply == {"c1": ANSWER}


def test_an_entry_asks_again_for_the_kind_while_the_child_has_only_another():
    reply = _reply(ScriptedAcquirer((_needing(),)), _widened("tool_schema"))
    assert reply == {"c1": ASKED}


def test_an_entry_names_the_kind_it_needs():
    acq = ScriptedAcquirer((_needing("tool_schema"),))
    assert _reply(acq, _widened()) == {"c1": context_request("tool_schema")}


def test_other_kinds_in_the_child_do_not_stop_it_answering():
    reply = _reply(ScriptedAcquirer((_needing(),)), _widened("tool_schema", "spans"))
    assert reply == {"c1": ANSWER}


def test_an_entry_that_needs_nothing_answers_whatever_the_child_has():
    acq = ScriptedAcquirer((_entry(),))
    assert _reply(acq, _widened()) == {"c1": ANSWER}
    assert _reply(acq, _widened("spans")) == {"c1": ANSWER}


def test_an_entry_that_needs_a_kind_asks_only_for_the_child_it_matches(
    rendered_two_children,
):
    reply = _reply(ScriptedAcquirer((_needing(),)), rendered_two_children)
    assert reply == {"c1": ASKED, "c2": UNKNOWN}


def test_the_first_matching_entry_asks_though_a_later_one_would_answer():
    acq = ScriptedAcquirer((_needing(), _entry(answer={"which": "later"})))
    assert _reply(acq, _widened()) == {"c1": ASKED}
    assert _reply(acq, _widened("spans")) == {"c1": ANSWER}


def test_a_child_that_asks_for_a_kind_resolves_no_placeholder_of_its_answer():
    entry = _needing(answer={"losses": ["$alias(Customer)"]})
    acq = ScriptedAcquirer((entry,))
    assert _reply(acq, _widened()) == {"c1": ASKED}
    widened = _widened("spans", aliases=(("E-1", "Customer"),))
    assert _reply(acq, widened) == {"c1": {"losses": ["E-1"]}}


@pytest.mark.parametrize(
    ("asks_as", "child"),
    [
        ("missing_context", ASKED),
        (
            "not_assessable",
            {
                "kind": "not_assessable",
                "missing_input": "The view lacks the spans.",
                "needs": "spans",
            },
        ),
        (
            "unknown",
            {"kind": "unknown", "note": "The view lacks the spans.", "needs": "spans"},
        ),
    ],
)
def test_an_entry_asks_for_its_kind_as_the_kind_the_acquirer_names(asks_as, child):
    acq = ScriptedAcquirer((_needing(),), asks_as=asks_as)
    assert acq.asks_as == asks_as
    assert _reply(acq, _widened()) == {"c1": child}
    assert _reply(acq, _widened("spans")) == {"c1": ANSWER}


def test_an_acquirer_asks_as_missing_context_by_default():
    assert ScriptedAcquirer(()).asks_as == "missing_context"


@pytest.mark.parametrize("asks_as", ["answer", "not_applicable", "", "Unknown"])
def test_an_acquirer_refuses_a_way_of_asking_it_does_not_know(asks_as):
    with pytest.raises(ValueError, match="is none of"):
        ScriptedAcquirer((), asks_as=asks_as)
    with pytest.raises(ValueError, match="is none of"):
        context_request("spans", asks_as)


def test_a_script_asks_a_real_request_for_its_kind_then_answers(
    pay_snap_missing_tool_schema,
):
    key = QuestionKey(action="select_context_variables", subject="CA-1")
    item = WorkItem(
        kind="judgement", action=None, family="judge_control_actions", children=(key,)
    )
    asked = tuple(
        q.model_copy(update={"reason": None}) if q.key == key else q
        for q in pay_snap_missing_tool_schema.questions
    )
    plain = pay_snap_missing_tool_schema.model_copy(update={"questions": asked})
    answer = {"kind": "answer", "variables": []}
    entry = ScriptEntry(
        action="select_context_variables",
        subject_label="",
        needs="tool_schema",
        answer=answer,
    )
    acq = ScriptedAcquirer((entry,))
    before = prepare(plain, item).rendered()
    after = prepare(pay_snap_missing_tool_schema, item).rendered()
    assert _reply(acq, before) == {"c1": context_request("tool_schema")}
    assert _reply(acq, after) == {"c1": answer}


# The answer an entry gives to a question asked again.

LATER = {"kind": "answer", "status": "expressed", "losses": ["later"]}


def _nth(nth: int, needs: str | None = None) -> ScriptEntry:
    return ScriptEntry(
        action="define_scope",
        subject_label="use case",
        needs=needs,
        nth_answer=nth,
        answer=LATER,
    )


def test_an_entry_for_the_second_answer_waits_until_the_question_was_answered():
    acq = ScriptedAcquirer((_nth(2), _entry()))
    assert _reply(acq, _widened()) == {"c1": ANSWER}
    assert _reply(acq, _widened()) == {"c1": LATER}


def test_an_entry_for_the_first_answer_answers_only_once():
    acq = ScriptedAcquirer((_nth(1), _entry()))
    replies = [_reply(acq, _widened())["c1"] for _ in range(3)]
    assert replies == [LATER, ANSWER, ANSWER]


def test_an_entry_for_the_second_answer_answers_only_that_one():
    acq = ScriptedAcquirer((_nth(2), _entry()))
    replies = [_reply(acq, _widened())["c1"] for _ in range(4)]
    assert replies == [ANSWER, LATER, ANSWER, ANSWER]


def test_an_entry_with_no_number_answers_every_time():
    acq = ScriptedAcquirer((_entry(),))
    assert [_reply(acq, _widened())["c1"] for _ in range(3)] == [ANSWER] * 3


def test_each_question_counts_its_own_answers():
    other = _child("c2", "define_scope", "doc-other", ("the other use case",))
    both = _request((_widened().child_info[0], other))
    entry = ScriptEntry(
        action="define_scope", subject_label="", nth_answer=2, answer=LATER
    )
    acq = ScriptedAcquirer((entry, _entry(label="")))
    assert _reply(acq, _widened()) == {"c1": ANSWER}
    assert _reply(acq, both) == {"c1": LATER, "c2": ANSWER}


def test_a_request_for_context_is_no_answer():
    acq = ScriptedAcquirer((_nth(2, "spans"), _needing()))
    assert _reply(acq, _widened()) == {"c1": ASKED}
    assert _reply(acq, _widened("spans")) == {"c1": ANSWER}
    assert _reply(acq, _widened()) == {"c1": ASKED}
    assert _reply(acq, _widened("spans")) == {"c1": LATER}


def test_the_unknown_child_of_an_unscripted_question_is_no_answer():
    acq = ScriptedAcquirer((_nth(2),))
    assert _reply(acq, _widened()) == {"c1": UNKNOWN}
    assert _reply(acq, _widened()) == {"c1": UNKNOWN}


def test_a_new_acquirer_counts_from_nothing():
    entries = (_nth(2), _entry())
    first = ScriptedAcquirer(entries)
    _reply(first, _widened())
    assert _reply(first, _widened()) == {"c1": LATER}
    assert _reply(ScriptedAcquirer(entries), _widened()) == {"c1": ANSWER}


@pytest.mark.parametrize("nth", [0, -1])
def test_an_entry_numbers_its_answer_from_one(nth):
    with pytest.raises(ValueError, match="nth_answer"):
        ScriptEntry(action="a", subject_label="", nth_answer=nth, answer={})


def test_an_entry_with_a_subject_answers_only_the_question_of_that_subject():
    other = _child("c2", "define_scope", "doc-other", ("use case",))
    both = _request((_widened().child_info[0], other))
    entry = ScriptEntry(
        action="define_scope",
        subject_label="use case",
        subject=other.key.subject,
        answer=ANSWER,
    )
    assert _reply(ScriptedAcquirer((entry,)), both) == {"c1": UNKNOWN, "c2": ANSWER}


@pytest.mark.parametrize("asks_as", ["missing_context", "not_assessable", "unknown"])
def test_a_request_for_context_says_what_the_view_lacks(asks_as):
    asked = context_request("spans", asks_as)
    assert "spans" in (asked.get("missing_input") or asked.get("note"))
