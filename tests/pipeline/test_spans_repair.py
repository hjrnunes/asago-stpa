"""A spans field that names record ids keeps its span ids and records the repair."""

import asyncio
import json

from helpers import FakeAcquirer, budgets, snapshot

from asago_stpa.model.base import Frozen
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.pipeline.calls import Call, ask, drop_record_ids, record_calls
from asago_stpa.pipeline.dag import make_context
from asago_stpa.pipeline.stage import Limits


class Scenario(Frozen):
    text: str
    spans: tuple[str, ...]


class Reply(Frozen):
    spans: tuple[str, ...]
    scenarios: tuple[Scenario, ...]


# The shapes of the recorded failures: record ids beside or instead of span ids.
MIXED = Reply(
    spans=("SP-1", "CL-33", "V-1"),
    scenarios=(
        Scenario(text="a", spans=("BU-12", "SP-2")),
        Scenario(text="b", spans=("SP-1",)),
    ),
)
ONLY_RECORDS = Reply(spans=("CL-39",), scenarios=())


def test_record_ids_are_dropped_where_a_span_id_remains():
    out, notes = drop_record_ids(MIXED)
    assert out.spans == ("SP-1",)
    assert out.scenarios[0].spans == ("SP-2",)
    assert out.scenarios[1].spans == ("SP-1",)
    assert notes == (
        "reply: dropped the record ids CL-33, V-1 from spans",
        "reply.scenarios[0]: dropped the record ids BU-12 from spans",
    )


def test_a_field_with_no_span_id_left_is_not_touched():
    out, notes = drop_record_ids(ONLY_RECORDS)
    assert out is ONLY_RECORDS and notes == ()


def test_a_clean_reply_is_returned_as_it_is():
    clean = Reply(spans=("SP-1",), scenarios=())
    out, notes = drop_record_ids(clean)
    assert out is clean and notes == ()


def _call() -> Call:
    key = QuestionKey(action="t1", subject="a", scope="")
    return Call(key=key, system="system", user="ask", output=Reply)


def _run(replies):
    ctx = make_context(
        snapshot(), FakeAcquirer({"t1|a|": replies}), budgets(), Limits(), None
    )
    return asyncio.run(ask(ctx, _call()))


def test_a_repaired_reply_is_accepted_without_a_correction():
    result = _run([MIXED.model_dump_json()])
    assert result.answered and result.attempts == 1
    assert len(result.repairs) == 2


def test_a_reply_with_only_record_ids_still_passes_the_schema_to_the_check():
    result = _run([ONLY_RECORDS.model_dump_json()])
    assert result.answered and result.repairs == ()


def test_each_repair_becomes_an_info_finding_of_the_accepted_reply():
    result = _run([MIXED.model_dump_json()])
    snap = record_calls(snapshot(), [result])
    assert [f.rule for f in snap.findings] == ["reply.spans_record_ids"] * 2
    assert {f.severity for f in snap.findings} == {"info"}
    assert "CL-33, V-1" in snap.findings[0].message
    payload = json.loads(snap.answers[0].payload_json)
    assert payload["spans"] == ["SP-1"]


def test_a_rejected_reply_leaves_no_finding():
    def check(output):
        return ("no",) if output.spans == ("SP-1",) else ()

    ctx = make_context(
        snapshot(),
        FakeAcquirer(
            {"t1|a|": [MIXED.model_dump_json(), ONLY_RECORDS.model_dump_json()]}
        ),
        budgets(),
        Limits(),
        None,
    )
    result = asyncio.run(ask(ctx, _call(), check))
    assert result.attempts == 2 and result.repairs == ()
    assert record_calls(snapshot(), [result]).findings == ()
