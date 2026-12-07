"""Tests for the question ledger records and the snapshot."""

from typing import get_args, get_origin

import pytest
from model_builders import cube_record_with_set
from pydantic import ValidationError

from asago_stpa.ids import PREFIXES
from asago_stpa.model.base import Frozen, QuestionDeps, Record
from asago_stpa.model.claims import Claim, ClaimConflict
from asago_stpa.model.findings import Finding
from asago_stpa.model.inputs import ToolElement
from asago_stpa.model.ledger import (
    TERMINAL,
    Answer,
    Budgets,
    DeterministicRun,
    Question,
    QuestionKey,
    QuestionStatus,
    RequestRecord,
)
from asago_stpa.model.purpose import Loss
from asago_stpa.model.requirements import Requirement
from asago_stpa.model.scenarios import LossScenario
from asago_stpa.model.snapshot import (
    TABLES,
    Snapshot,
    all_records,
    find,
    get,
    with_added,
    with_replaced,
)
from asago_stpa.model.structure import ContextSelection
from asago_stpa.model.ucas import UCA

KEY = QuestionKey(action="judge_control_actions", subject="CA-1")
DEPS = QuestionDeps()


def loss(loss_id="L-1", statement="s", rev=None):
    fields = {
        "id": loss_id,
        "statement": statement,
        "from_values": (),
        "from_risks": (),
    }
    if rev is not None:
        fields["rev"] = rev
    return Loss(**fields)


def empty_snapshot(payments_input):
    return Snapshot(input=payments_input)


def test_get_finds_records_by_id(payments_input):
    snap = with_added(empty_snapshot(payments_input), loss())
    assert get(snap, "L-1").statement == "s"


def test_get_rejects_an_unknown_id_and_find_returns_none(payments_input):
    snap = with_added(empty_snapshot(payments_input), loss())
    assert find(snap, "L-9") is None
    with pytest.raises(KeyError):
        get(snap, "L-9")


def test_snapshot_round_trips_json_byte_for_byte(payments_input):
    snap = with_added(empty_snapshot(payments_input), cube_record_with_set())
    dumped = snap.model_dump_json()
    assert Snapshot.model_validate_json(dumped).model_dump_json() == dumped


def test_json_bytes_ignore_the_insertion_order_of_sets(payments_input):
    one = with_added(
        empty_snapshot(payments_input), cube_record_with_set("no", "yes")
    ).model_copy(update={"applied_submissions": frozenset({"b|two", "a|one"})})
    two = with_added(
        empty_snapshot(payments_input), cube_record_with_set("yes", "no")
    ).model_copy(update={"applied_submissions": frozenset({"a|one", "b|two"})})
    assert one.model_dump_json() == two.model_dump_json()


def test_every_record_type_has_a_table():
    types = {t for _, t in TABLES}
    assert {
        Loss,
        Claim,
        ClaimConflict,
        UCA,
        LossScenario,
        Requirement,
        Finding,
        Answer,
        DeterministicRun,
        ToolElement,
        ContextSelection,
    } <= types


def test_the_tables_cover_every_record_field_except_questions():
    record_fields = {
        name for name, info in Snapshot.model_fields.items() if _is_table(info)
    }
    assert {name for name, _ in TABLES} == record_fields - {"questions"}
    assert len(TABLES) == 49


def _is_table(info) -> bool:
    args = get_args(info.annotation)
    return (
        get_origin(info.annotation) is tuple
        and len(args) == 2
        and isinstance(args[0], type)
        and issubclass(args[0], Record)
    )


def test_the_tables_line_up_with_the_id_prefixes():
    assert {model.__name__ for _, model in TABLES} == {name for name, _ in PREFIXES}
    assert len(TABLES) == 49


def test_all_records_walks_every_table(payments_input):
    snap = with_added(empty_snapshot(payments_input), loss())
    assert set(all_records(snap)) == {loss()}


def test_adding_a_duplicate_id_is_rejected(payments_input):
    snap = with_added(empty_snapshot(payments_input), loss())
    with pytest.raises(ValueError, match="L-1"):
        with_added(snap, loss(statement="t"))


def test_adding_the_same_id_to_two_tables_is_rejected(payments_input):
    snap = with_added(empty_snapshot(payments_input), loss())
    same_id = ContextSelection(id="L-1", action="CA-1", variables=())
    with pytest.raises(ValueError, match="L-1"):
        with_added(snap, same_id)


def test_adding_two_records_of_one_table_in_one_call_keeps_both(payments_input):
    snap = with_added(empty_snapshot(payments_input), loss("L-1", "kept"))
    added = with_added(snap, loss("L-2", "first"), loss("L-3", "second"))
    assert [record.id for record in added.losses] == ["L-1", "L-2", "L-3"]


def test_adding_the_same_new_id_twice_in_one_call_is_rejected(payments_input):
    with pytest.raises(ValueError, match="L-9"):
        with_added(
            empty_snapshot(payments_input),
            loss("L-9", "first"),
            loss("L-9", "second"),
        )


def test_replacement_must_bump_revision(payments_input):
    snap = with_added(empty_snapshot(payments_input), loss())
    with pytest.raises(ValueError, match="L-1"):
        with_replaced(snap, loss(statement="t", rev=0))


def test_replacement_with_the_next_revision_succeeds(payments_input):
    snap = with_added(empty_snapshot(payments_input), loss())
    replaced = with_replaced(snap, loss(statement="t", rev=1))
    assert get(replaced, "L-1").statement == "t"
    assert get(replaced, "L-1").rev == 1


def test_replacing_an_unknown_id_is_rejected(payments_input):
    with pytest.raises(KeyError):
        with_replaced(empty_snapshot(payments_input), loss(loss_id="L-9", rev=1))


def test_replacing_two_records_of_one_table_in_one_call_applies_both(payments_input):
    snap = with_added(
        empty_snapshot(payments_input),
        loss("L-1", "old one"),
        loss("L-2", "old two"),
    )
    replaced = with_replaced(
        snap, loss("L-1", "new one", rev=1), loss("L-2", "new two", rev=1)
    )
    assert [record.statement for record in replaced.losses] == ["new one", "new two"]


def test_replacing_the_same_id_twice_in_one_call_is_rejected(payments_input):
    snap = with_added(empty_snapshot(payments_input), loss("L-1", "old"))
    with pytest.raises(ValueError, match="L-1"):
        with_replaced(snap, loss("L-1", "first", rev=1), loss("L-1", "second", rev=2))


def test_a_snapshot_is_frozen(payments_input):
    snap = empty_snapshot(payments_input)
    with pytest.raises(ValidationError):
        snap.rev = 3


def test_the_planned_budget_defaults():
    budgets = Budgets()
    assert budgets.max_passes == 64
    assert budgets.max_new_subjects_per_pass == 200
    assert budgets.max_requests == 800
    assert budgets.max_tokens == 5_000_000
    assert budgets.batch_child_cap == 25
    assert budgets.max_corrections == 2


def test_question_key_text():
    assert QuestionKey(action="a", subject="s", scope="c").text() == "a|s|c"
    assert QuestionKey(action="a", subject="s").text() == "a|s|"


def test_the_nine_question_statuses():
    assert set(get_args(QuestionStatus)) == {
        "open",
        "answered",
        "not_applicable",
        "unknown",
        "not_assessable",
        "scheduled",
        "deferred",
        "stale",
        "blocked_conflict",
    }
    assert set(TERMINAL) == {"answered", "not_applicable", "unknown", "not_assessable"}


def test_a_question_holds_its_shape():
    question = Question(
        key=KEY,
        status="open",
        deps=DEPS,
        subjects=("CA-1",),
        template_hash="h",
        attempts=0,
    )
    assert question.key == KEY
    assert question.status == "open"
    assert question.scheduled_into is None
    assert question.discharged_by is None
    assert question.blocked_by == ()
    assert question.answer is None


def test_an_answer_holds_its_shape():
    answer = Answer(
        id="ANS-1",
        question=KEY,
        request_id="req-1",
        content_digest="d",
        payload_json="{}",
        premises=DEPS,
    )
    assert answer.question == KEY
    assert answer.rev == 0


def test_a_deterministic_run_holds_its_shape():
    run = DeterministicRun(
        id="DR-1",
        action="check_claim_conflicts",
        subject="CA-1",
        deps=DEPS,
        input_digest="d",
        outcome="produced",
        outputs=("CL-1",),
        findings=(),
    )
    assert run.outcome == "produced"
    assert run.scope == ""


def test_a_request_record_holds_its_shape():
    record = RequestRecord(
        request_id="req-1",
        family="define_purpose",
        children=(KEY,),
        attempt=1,
        acquirer="scripted",
        model_profile=None,
        input_tokens=10,
        output_tokens=5,
        transport_retries=0,
        outcome="applied",
        reply_digest="d",
    )
    assert record.unknown_children == ()


def test_records_and_plain_frozen_values_stay_apart():
    assert issubclass(RequestRecord, Frozen)
    assert not issubclass(RequestRecord, Record)
    for model in (Answer, DeterministicRun):
        assert issubclass(model, Record)


def test_the_snapshot_keeps_no_cell_table():
    assert "cell_assessments" not in Snapshot.model_fields
    assert "cell_assessments" not in dict(TABLES)
