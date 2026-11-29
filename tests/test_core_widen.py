"""Tests of the context a widened question may ask for again.

`tests/fixtures/identify_system_functions_asks.json` holds the two reply bodies
that a live run gave to the system-function questions of a payments analysis:
every child asked for the supporting sources, the view was widened with them,
and every child asked again with no word of what it lacked.
"""

import json
from pathlib import Path

import pytest
from core_helpers import submission
from prompts.prompt_helpers import build_request, keys_of

from asago_stpa.core import (
    WorkItem,
    apply,
    compile_submission,
    prepare,
)
from asago_stpa.ledger.generate import questions_for
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.purpose import SystemFunction
from asago_stpa.model.snapshot import Snapshot, all_records
from asago_stpa.prompts.render import remaining_extensions, render_request
from asago_stpa.replies.compile import decode

ASKS = json.loads(
    (
        Path(__file__).parent / "fixtures" / "identify_system_functions_asks.json"
    ).read_text()
)
ACTION = "identify_system_functions"
LACKING = "the sentences of the supporting sources"


@pytest.fixture
def snap(pay_snap_prompts: Snapshot) -> Snapshot:
    """The payments snapshot with the open question about the scope."""
    held = {q.key for q in pay_snap_prompts.questions}
    new = tuple(
        q for q in questions_for(pay_snap_prompts, by_name(ACTION)) if q.key not in held
    )
    rows = (*pay_snap_prompts.questions, *new)
    return pay_snap_prompts.model_copy(update={"questions": rows})


def item(snap: Snapshot) -> WorkItem:
    keys = tuple(q.key for q in snap.questions if q.key.action == ACTION)
    return WorkItem(
        kind="judgement", action=None, family="define_purpose", children=keys
    )


def recorded(number: int, **fields):
    """Child `c1` of the recorded reply `number`, with `fields` set."""
    body = decode(ASKS[number], ("c1",))
    assert isinstance(body, dict)
    return {**body["children"]["c1"], **fields}


def send(snap: Snapshot, reply: dict):
    """The request on `snap`, the snapshot after `reply` answers it, and the
    update the question gets."""
    p = prepare(snap, item(snap))
    delta = compile_submission(snap, p, submission(p, c1=reply))
    (update,) = delta.question_updates
    return p, apply(snap, delta), update


def functions(snap: Snapshot):
    return [r for r in all_records(snap) if isinstance(r, SystemFunction)]


def test_the_recorded_asks_name_no_missing_input():
    assert recorded(0)["missing_input"] is None
    assert recorded(1)["missing_input"] is None
    assert recorded(0)["needs"] == recorded(1)["needs"] == "supporting_sources"


def test_a_repeated_ask_for_widened_context_is_corrected_not_ended(snap):
    first, widened, update = send(snap, recorded(0, missing_input=LACKING))
    assert (update.status, update.reason) == (
        "open",
        "missing_context:supporting_sources",
    )
    assert first.child_info[0].widened == ()
    second, again, update = send(widened, recorded(1, missing_input=LACKING))
    assert second.child_info[0].widened == ("supporting_sources",)
    assert update.status == "open" and update.answer is None
    assert update.reason == "missing_context:supporting_sources"
    assert "supporting_sources" in update.correction
    assert "already" in update.correction
    assert "not_assessable" in update.correction and "unknown" in update.correction
    assert functions(again) == functions(snap)


def test_a_valid_answer_after_the_correction_is_applied(snap):
    _, widened, _ = send(snap, recorded(0, missing_input=LACKING))
    _, corrected, _ = send(widened, recorded(1, missing_input=LACKING))
    third = prepare(corrected, item(corrected))
    assert third.child_info[0].widened == ("supporting_sources",)
    assert "Correction:" in third.user and "Sentences of the supporting" in third.user
    answer = {
        **recorded(1),
        "kind": "answer",
        "needs": None,
        "functions": [{"statement": "Pay approved invoices.", "from_goals": []}],
    }
    _, done, update = send(corrected, answer)
    assert update.status == "answered"
    added = [f.statement for f in functions(done) if f not in functions(snap)]
    assert added == ["Pay approved invoices."]


def test_a_question_corrected_twice_ends_unknown(snap):
    _, state, _ = send(snap, recorded(0, missing_input=LACKING))
    for mark in ("a", "b"):
        _, state, update = send(state, recorded(1, missing_input=LACKING + mark))
        assert update.status == "open"
    _, state, update = send(state, recorded(1, missing_input=LACKING + "c"))
    assert update.status == "unknown"
    assert update.reason.startswith("invalid_after_corrections")


@pytest.mark.parametrize("blank", ["", "  ", None])
def test_an_ask_without_missing_input_widens_the_view(snap, blank):
    first, widened, update = send(snap, recorded(0, missing_input=blank))
    assert (update.status, update.correction) == ("open", None)
    assert update.reason == "missing_context:supporting_sources"
    second = prepare(widened, item(widened))
    assert first.child_info[0].widened == ()
    assert second.child_info[0].widened == ("supporting_sources",)


def test_a_repeated_ask_without_missing_input_is_still_corrected(snap):
    _, widened, _ = send(snap, recorded(0, missing_input=None))
    _, _, update = send(widened, recorded(1, missing_input=None))
    assert update.status == "open" and "already holds" in update.correction


def test_a_filled_missing_input_is_accepted(snap):
    _, _, update = send(snap, recorded(0, missing_input=LACKING))
    assert (update.status, update.correction) == ("open", None)
    assert update.reason == "missing_context:supporting_sources"


def test_a_non_answer_that_asks_needs_no_new_missing_input(snap):
    reply = recorded(0, kind="unknown", note="the goals are not stated")
    _, _, update = send(snap, reply)
    assert (update.status, update.correction) == ("open", None)
    assert update.reason == "missing_context:supporting_sources"


def test_the_request_after_a_widening_offers_no_more_context(snap):
    first, widened, _ = send(snap, recorded(0, missing_input=LACKING))
    second = prepare(widened, item(widened))
    assert "You can ask for" in first.system and "missing_context" in first.system
    assert "You can ask for" not in second.system
    assert "ask for more context" not in second.system
    assert "item 5" not in second.system
    child = second.reply_schema["properties"]["children"]["properties"]["c1"]
    assert "missing_context" not in child["properties"]["kind"]["enum"]
    assert child["properties"]["needs"]["enum"] == [None]
    assert second.request_id != first.request_id


def test_a_request_offers_the_union_of_what_its_children_may_still_ask(
    pay_snap_prompts,
):
    snap = pay_snap_prompts
    keys = (
        *keys_of(snap, "identify_stakeholders"),
        *keys_of(snap, ACTION),
    )
    assert len(keys) >= 2
    family, children, aliases = build_request(snap, "define_purpose", keys)
    some = render_request(
        family, children, aliases, widened={keys[0]: ("supporting_sources",)}
    )
    every = render_request(
        family, children, aliases, widened={k: ("supporting_sources",) for k in keys}
    )
    none = render_request(family, children, aliases)
    assert "You can ask for: supporting_sources." in some[0]
    assert "You can ask for" not in every[0]
    assert none[0] == some[0]


def test_a_widened_question_has_no_kind_left_to_ask():
    spec = by_name("select_context_variables")
    offered = remaining_extensions("judge_control_actions", spec, ())
    assert offered == ("loss_statements", "tool_schema")
    assert remaining_extensions("judge_control_actions", spec, ("tool_schema",)) == ()


def test_the_key_of_the_question_is_unchanged_by_a_widening(snap):
    key = QuestionKey(action=ACTION, subject="SCO-1", scope="")
    assert item(snap).children == (key,)
