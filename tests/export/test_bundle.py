"""Building and writing the analysis bundle."""

import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import get_args

import pytest
from contract.builders import (
    PROCEDURES_NOTE,
    USE_CASE,
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)
from jsonschema import Draft202012Validator
from ledger import ledger_helpers as h
from runner_helpers import RISK_IDS

from asago_stpa.contract import ContractError, validate_bundle
from asago_stpa.export.bundle import (
    build_bundle,
    bundle_bytes,
    coverage_rows,
    deterministic_row,
    judgement_row,
    run_identity,
    token_totals,
    write_outputs,
)
from asago_stpa.logic.availability import unavailable_ids
from asago_stpa.logic.trace import risk_branches
from asago_stpa.method.registry import ACTION_SPECS, by_name, method_digest
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.bundle import OUT_OF_SCOPE, CoverageRow, ReplayInfo
from asago_stpa.model.ledger import (
    Budgets,
    DeterministicRun,
    Question,
    QuestionKey,
    QuestionStatus,
    RequestRecord,
)
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.prompts.render import template_hashes
from asago_stpa.runner import RunResult

REPO = Path(__file__).resolve().parents[2]
SCHEMA_FILE = REPO / "schema" / "stpa-analysis-v1.schema.json"
STATUSES = get_args(QuestionStatus)


def request(
    acquirer: str = "scripted",
    profile: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> RequestRecord:
    return RequestRecord(
        request_id="r",
        family="define_purpose",
        children=(),
        attempt=1,
        acquirer=acquirer,
        model_profile=profile,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        transport_retries=0,
        outcome="applied",
        reply_digest="d",
    )


def question(action: str, subject: str, status: str) -> Question:
    return Question(
        key=QuestionKey(action=action, subject=subject),
        status=status,
        deps=QuestionDeps(),
        subjects=(subject,),
        template_hash="h",
    )


def det_run(number: int, action: str, outcome: str) -> DeterministicRun:
    return DeterministicRun(
        id=f"DR-{number}",
        action=action,
        subject=f"s{number}",
        deps=QuestionDeps(),
        input_digest="d",
        outcome=outcome,
        outputs=(),
        findings=(),
    )


def with_requests(result: RunResult, requests: tuple[RequestRecord, ...]) -> RunResult:
    return RunResult(snapshot=result.snapshot.model_copy(update={"requests": requests}))


def of_snapshot(snapshot: Snapshot):
    return build_bundle(RunResult(snapshot=snapshot), snapshot.input, Budgets())


# The plan's own tests.


def test_bundle_is_valid_and_counts_are_separate(unscripted_result, pay_input):
    b = build_bundle(unscripted_result, pay_input, Budgets())
    assert validate_bundle(json.loads(bundle_bytes(b))) == ()
    assert b.run.requests == len(unscripted_result.snapshot.requests)
    assert (
        b.run.questions == len(unscripted_result.snapshot.questions) != b.run.requests
    )


def test_coverage_lists_all_66_actions_with_run_counts(unscripted_result, pay_input):
    bundle = build_bundle(unscripted_result, pay_input, Budgets())
    rows = {r.action: dict(r.counts) for r in bundle.coverage}
    assert len(rows) == 66 and rows["segment_sources"]["runs"] >= 1


def test_serialisation_is_deterministic(unscripted_result, pay_input):
    assert bundle_bytes(build_bundle(unscripted_result, pay_input, Budgets())) == (
        bundle_bytes(build_bundle(unscripted_result, pay_input, Budgets()))
    )


def test_outputs_are_written_atomically(tmp_path, any_bundle):
    write_outputs(any_bundle, "# r\n", tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["analysis.json", "report.md"]


# The bundle of a run.


def test_bundle_bytes_satisfy_the_published_schema(unscripted_result, pay_input):
    schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    b = build_bundle(unscripted_result, pay_input, Budgets())
    document = json.loads(bundle_bytes(b))
    assert list(Draft202012Validator(schema).iter_errors(document)) == []
    assert b.schema_version == "stpa-analysis-v1"


def test_a_scripted_run_names_its_acquirer_and_reports_no_tokens(
    unscripted_result, pay_input
):
    run = build_bundle(unscripted_result, pay_input, Budgets()).run
    assert run.acquirer == "scripted"
    assert run.model_profile == "none"
    assert run.input_tokens == run.output_tokens == 0
    assert run.requests > 0


def test_the_bundle_keeps_the_snapshot_and_the_out_of_scope_line(
    unscripted_result, pay_input
):
    b = build_bundle(unscripted_result, pay_input, Budgets())
    assert b.snapshot == unscripted_result.snapshot
    assert b.out_of_scope == OUT_OF_SCOPE


def test_the_parts_a_reader_recomputes_come_from_the_snapshot(
    unscripted_result, pay_input
):
    snap = unscripted_result.snapshot
    b = build_bundle(unscripted_result, pay_input, Budgets())
    assert b.unavailable == tuple(sorted(unavailable_ids(snap)))
    assert b.funnel == risk_branches(snap)
    assert len(b.funnel) > 0


@pytest.mark.parametrize(
    ("published", "run_status", "handoff_status"),
    [
        (payments_complete, "closed_with_unknowns", "complete"),
        (payments_partial, "incomplete", "partial"),
        (payments_blocked, "incomplete", "blocked"),
        (empty_complete, "closed", "complete"),
    ],
)
def test_status_and_handoff_are_the_ones_the_engine_computes(
    published, run_status, handoff_status
):
    fixture = published()
    b = of_snapshot(fixture.snapshot)
    assert validate_bundle(json.loads(bundle_bytes(b))) == ()
    assert (b.run.status, b.handoff.status) == (run_status, handoff_status)
    assert b.handoff == fixture.handoff
    assert b.unavailable == fixture.unavailable


def test_a_run_with_only_stale_questions_is_incomplete_and_partial():
    snap = payments_complete().snapshot
    key = ("assign_responsibilities", "SCO-1", "structure")
    stale = tuple(
        q.model_copy(update={"status": "stale"})
        if (q.key.action, q.key.subject, q.key.scope) == key
        else q
        for q in snap.questions
    )
    assert stale != snap.questions
    b = of_snapshot(snap.model_copy(update={"questions": stale}))
    assert (b.run.status, b.handoff.status) == ("incomplete", "partial")
    assert validate_bundle(json.loads(bundle_bytes(b))) == ()


def test_a_spent_budget_makes_the_run_incomplete():
    snap = payments_complete().snapshot.model_copy(update={"budget_exhausted": True})
    b = of_snapshot(snap)
    assert b.run.budget_exhausted is True
    assert b.run.status == "incomplete"
    assert b.handoff.status == "partial"


def test_run_info_records_the_budgets_the_method_and_the_replay(
    unscripted_result, pay_input
):
    budgets = Budgets(max_requests=7, batch_child_cap=20)
    replay = ReplayInfo(file_sha256="0" * 64, hits=3, fallbacks=1)
    run = build_bundle(unscripted_result, pay_input, budgets, replay).run
    assert run.budgets == budgets
    assert run.replay == replay
    assert run.method_digest == method_digest()
    assert run.template_hashes == template_hashes()
    assert run.budget_exhausted is False


def test_a_run_with_no_replay_file_has_no_replay_info(unscripted_result, pay_input):
    assert build_bundle(unscripted_result, pay_input, Budgets()).run.replay is None


# Who answered, and how many tokens.


def test_run_identity_is_the_one_value_the_requests_share():
    requests = (request("llm", "profile-a"), request("llm", "profile-a"))
    assert run_identity(requests) == ("llm", "profile-a")


def test_run_identity_joins_distinct_values_in_sorted_order():
    requests = (
        request("scripted", None),
        request("llm", "profile-b"),
        request("replay", "profile-a"),
        request("llm", "profile-b"),
    )
    assert run_identity(requests) == ("llm+replay+scripted", "none+profile-a+profile-b")


def test_run_identity_is_none_without_requests():
    assert run_identity(()) == ("none", "none")


def test_run_identity_names_a_missing_profile_none():
    assert run_identity((request("scripted", None),)) == ("scripted", "none")


def test_build_bundle_joins_mixed_acquirer_names(unscripted_result, pay_input):
    first, *rest = unscripted_result.snapshot.requests
    mixed = with_requests(
        unscripted_result, (first.model_copy(update={"acquirer": "llm"}), *rest)
    )
    assert build_bundle(mixed, pay_input, Budgets()).run.acquirer == "llm+scripted"


def test_build_bundle_reports_none_without_requests(unscripted_result, pay_input):
    empty = with_requests(unscripted_result, ())
    b = build_bundle(empty, pay_input, Budgets())
    assert (b.run.acquirer, b.run.model_profile) == ("none", "none")
    assert b.run.requests == 0
    assert b.run.questions == len(unscripted_result.snapshot.questions)
    assert validate_bundle(json.loads(bundle_bytes(b))) == ()


def test_token_totals_sum_the_request_records():
    requests = (
        request(input_tokens=3, output_tokens=5),
        request(input_tokens=7, output_tokens=11),
    )
    assert token_totals(requests) == (10, 16)
    assert token_totals(()) == (0, 0)


def test_build_bundle_sums_the_tokens_of_the_requests(unscripted_result, pay_input):
    metered = with_requests(
        unscripted_result,
        (request(input_tokens=3, output_tokens=5), request(input_tokens=7)),
    )
    run = build_bundle(metered, pay_input, Budgets()).run
    assert (run.input_tokens, run.output_tokens) == (10, 5)


# The pins of the input.


def test_pins_digest_each_document_risk_and_the_tool_catalog(
    unscripted_result, pay_input
):
    pins = build_bundle(unscripted_result, pay_input, Budgets()).inputs
    documents = (pay_input.use_case, *pay_input.supporting_sources)
    assert len(documents) == 2
    assert pins.documents == tuple(
        (d.id, hashlib.sha256(d.text.encode()).hexdigest()) for d in documents
    )
    assert [risk_id for risk_id, _ in pins.risks] == list(RISK_IDS)
    assert len({digest for _, digest in pins.risks}) == len(RISK_IDS)
    assert pins.tool_catalog == pay_input.tools.raw_digest
    assert pins.tool_completeness == "complete"


def test_pins_state_a_partial_catalog(unscripted_result, pay_input):
    partial = pay_input.model_copy(
        update={"tools": pay_input.tools.model_copy(update={"completeness": "partial"})}
    )
    pins = build_bundle(unscripted_result, partial, Budgets()).inputs
    assert pins.tool_completeness == "partial"
    assert pins.tool_catalog == pay_input.tools.raw_digest


def test_pins_of_an_unknown_inventory_hold_no_catalog():
    pins = of_snapshot(payments_complete().snapshot).inputs
    assert pins.documents == (
        ("doc-use-case", USE_CASE.digest),
        ("doc-procedures", PROCEDURES_NOTE.digest),
    )
    assert (pins.tool_catalog, pins.tool_completeness) == (None, None)


def test_the_pins_come_from_the_input_argument(unscripted_result, pay_input):
    card = pay_input.risks[0].model_copy(update={"description": "Changed."})
    other = pay_input.model_copy(update={"risks": (card, *pay_input.risks[1:])})
    before = build_bundle(unscripted_result, pay_input, Budgets()).inputs
    after = build_bundle(unscripted_result, other, Budgets()).inputs
    assert after.risks[0] != before.risks[0]
    assert after.risks[0][0] == before.risks[0][0]
    assert after.risks[1:] == before.risks[1:]
    assert after.documents == before.documents


# Coverage.


def test_coverage_rows_follow_the_registry_and_agree_with_the_snapshot(
    unscripted_result, pay_input
):
    snap = unscripted_result.snapshot
    rows = build_bundle(unscripted_result, pay_input, Budgets()).coverage
    assert [r.action for r in rows] == [s.name for s in ACTION_SPECS]
    assert [r.kind for r in rows] == [s.kind for s in ACTION_SPECS]
    assert Counter(r.kind for r in rows) == {"judgement": 45, "deterministic": 21}
    for row in rows:
        counts = dict(row.counts)
        if row.kind == "deterministic":
            assert tuple(counts) == ("runs", "produced", "no_output")
            assert counts["produced"] + counts["no_output"] == counts["runs"]
            held = sum(r.action == row.action for r in snap.deterministic_runs)
            assert counts["runs"] == held
        else:
            assert set(counts) <= set(STATUSES)
            assert sum(counts.values()) == sum(
                q.key.action == row.action for q in snap.questions
            )


def test_coverage_counts_every_question_and_every_deterministic_run(
    unscripted_result, pay_input
):
    snap = unscripted_result.snapshot
    rows = build_bundle(unscripted_result, pay_input, Budgets()).coverage
    judged = [dict(r.counts) for r in rows if r.kind == "judgement"]
    assert sum(sum(c.values()) for c in judged) == len(snap.questions)
    runs = [dict(r.counts)["runs"] for r in rows if r.kind == "deterministic"]
    assert sum(runs) == len(snap.deterministic_runs) > 0


def test_a_judgement_row_counts_each_status_in_declared_order(payments_input):
    snap = Snapshot(
        input=payments_input,
        questions=(
            question("define_scope", "a", "unknown"),
            question("define_scope", "b", "answered"),
            question("define_scope", "c", "unknown"),
            question("identify_vulnerabilities", "a", "open"),
        ),
    )
    assert judgement_row(snap, by_name("define_scope")) == CoverageRow(
        action="define_scope",
        kind="judgement",
        counts=(("answered", 1), ("unknown", 2)),
    )


def test_a_judgement_row_can_hold_all_nine_statuses(payments_input):
    snap = Snapshot(
        input=payments_input,
        questions=tuple(question("define_scope", s, s) for s in reversed(STATUSES)),
    )
    row = judgement_row(snap, by_name("define_scope"))
    assert row.counts == tuple((status, 1) for status in STATUSES)
    assert len(STATUSES) == 9


def test_a_judgement_row_with_no_question_has_no_counts(payments_input):
    row = judgement_row(Snapshot(input=payments_input), by_name("define_scope"))
    assert row.counts == ()


def test_a_deterministic_row_counts_runs_by_outcome(payments_input):
    snap = Snapshot(
        input=payments_input,
        deterministic_runs=(
            det_run(1, "segment_sources", "produced"),
            det_run(2, "segment_sources", "no_output"),
            det_run(3, "segment_sources", "produced"),
            det_run(4, "check_claim_conflicts", "no_output"),
        ),
    )
    assert deterministic_row(snap, by_name("segment_sources")) == CoverageRow(
        action="segment_sources",
        kind="deterministic",
        counts=(("runs", 3), ("produced", 2), ("no_output", 1)),
    )


def test_a_deterministic_row_with_no_run_holds_zeros(payments_input):
    row = deterministic_row(Snapshot(input=payments_input), by_name("segment_sources"))
    assert row.counts == (("runs", 0), ("produced", 0), ("no_output", 0))


def test_coverage_rows_of_an_empty_snapshot_still_list_every_action(payments_input):
    rows = coverage_rows(Snapshot(input=payments_input))
    assert [r.action for r in rows] == [s.name for s in ACTION_SPECS]
    assert all(sum(n for _, n in r.counts) == 0 for r in rows)


# Bytes.


def test_bundle_bytes_end_in_one_newline_and_equal_the_dump(
    unscripted_result, pay_input
):
    b = build_bundle(unscripted_result, pay_input, Budgets())
    data = bundle_bytes(b)
    assert data == b.model_dump_json(indent=2).encode() + b"\n"
    assert data.endswith(b"}\n") and not data.endswith(b"\n\n")


PIPELINE = """
import asyncio, hashlib, sys
from runner_helpers import payments_run_input
from asago_stpa.export.bundle import build_bundle, bundle_bytes
from asago_stpa.model.ledger import Budgets
from asago_stpa.runner import run
from asago_stpa.testing.scripted import ScriptedAcquirer

inp = payments_run_input()
res = asyncio.run(run(inp, ScriptedAcquirer(()), Budgets()))
data = bundle_bytes(build_bundle(res, inp, Budgets()))
sys.stdout.write(hashlib.sha256(data).hexdigest())
"""


def spawn(hash_seed: str) -> subprocess.Popen:
    env = {
        **os.environ,
        "PYTHONHASHSEED": hash_seed,
        "PYTHONPATH": os.pathsep.join([str(REPO / "src"), str(REPO / "tests")]),
    }
    return subprocess.Popen(
        [sys.executable, "-c", PIPELINE],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_the_bytes_do_not_depend_on_the_process(unscripted_result, pay_input):
    first, second = spawn("1"), spawn("2")
    (one, one_err), (two, two_err) = first.communicate(), second.communicate()
    assert first.returncode == 0, one_err
    assert second.returncode == 0, two_err
    here = bundle_bytes(build_bundle(unscripted_result, pay_input, Budgets()))
    assert one == two == hashlib.sha256(here).hexdigest()


# Writing.


def test_outputs_hold_the_bundle_bytes_and_the_report(tmp_path, any_bundle):
    write_outputs(any_bundle, "# caf\u00e9\n", tmp_path)
    assert (tmp_path / "analysis.json").read_bytes() == bundle_bytes(any_bundle)
    assert (tmp_path / "report.md").read_bytes() == "# caf\u00e9\n".encode()


def test_writing_again_replaces_both_files(tmp_path, any_bundle):
    write_outputs(empty_complete(), "# old\n", tmp_path)
    write_outputs(any_bundle, "# new\n", tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["analysis.json", "report.md"]
    assert (tmp_path / "analysis.json").read_bytes() == bundle_bytes(any_bundle)
    assert (tmp_path / "report.md").read_text(encoding="utf-8") == "# new\n"


def test_a_missing_directory_is_made(tmp_path, any_bundle):
    out = tmp_path / "runs" / "one"
    write_outputs(any_bundle, "# r\n", out)
    assert sorted(p.name for p in out.iterdir()) == ["analysis.json", "report.md"]


def break_handoff(b):
    other = "partial" if b.handoff.status != "partial" else "blocked"
    return b.model_copy(
        update={"handoff": b.handoff.model_copy(update={"status": other})}
    )


def break_run_status(b):
    return b.model_copy(
        update={"run": b.run.model_copy(update={"status": "incomplete"})}
    )


def break_unavailable(b):
    return b.model_copy(update={"unavailable": ("L-1",)})


@pytest.mark.parametrize(
    ("code", "break_it"),
    [
        ("handoff.mismatch", break_handoff),
        ("run.mismatch", break_run_status),
        ("availability.mismatch", break_unavailable),
    ],
)
def test_a_bundle_the_contract_rejects_is_not_written(
    tmp_path, any_bundle, code, break_it
):
    with pytest.raises(ContractError) as caught:
        write_outputs(break_it(any_bundle), "# r\n", tmp_path)
    assert [issue.code for issue in caught.value.issues] == [code]
    assert list(tmp_path.iterdir()) == []


def test_a_rejected_bundle_makes_no_directory(tmp_path, any_bundle):
    out = tmp_path / "never"
    with pytest.raises(ContractError):
        write_outputs(break_handoff(any_bundle), "# r\n", out)
    assert not out.exists()


def test_a_failing_second_write_leaves_the_directory_empty(
    tmp_path, any_bundle, monkeypatch
):
    real = Path.write_bytes
    calls: list[str] = []

    def flaky(self, data):
        calls.append(self.name)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", flaky)
    with pytest.raises(OSError, match="disk full"):
        write_outputs(any_bundle, "# r\n", tmp_path)
    assert len(calls) == 2
    assert list(tmp_path.iterdir()) == []


def fail_second_replace(monkeypatch):
    real = os.replace
    calls: list[str] = []

    def flaky(source, target):
        calls.append(os.fspath(target))
        if len(calls) == 2:
            raise OSError("rename failed")
        real(source, target)

    monkeypatch.setattr(os, "replace", flaky)


def test_a_failing_second_replace_leaves_the_directory_empty(
    tmp_path, any_bundle, monkeypatch
):
    fail_second_replace(monkeypatch)
    with pytest.raises(OSError, match="rename failed"):
        write_outputs(any_bundle, "# r\n", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_failing_second_replace_restores_the_files_it_found(
    tmp_path, any_bundle, monkeypatch
):
    write_outputs(empty_complete(), "# old\n", tmp_path)
    fail_second_replace(monkeypatch)
    with pytest.raises(OSError, match="rename failed"):
        write_outputs(any_bundle, "# new\n", tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["analysis.json", "report.md"]
    assert (tmp_path / "analysis.json").read_bytes() == bundle_bytes(empty_complete())
    assert (tmp_path / "report.md").read_text(encoding="utf-8") == "# old\n"


# A run that a question holds.


def test_a_held_question_makes_the_bundle_incomplete():
    held = h.held_bundle()
    assert payments_complete().run.status == "closed_with_unknowns"
    assert held.run.status == "incomplete"
    assert not held.run.budget_exhausted


def test_a_bundle_of_a_held_run_is_valid_and_is_written(tmp_path):
    held = h.held_bundle()
    assert validate_bundle(json.loads(bundle_bytes(held))) == ()
    write_outputs(held, "# r\n", tmp_path)
    written = json.loads((tmp_path / "analysis.json").read_text(encoding="utf-8"))
    assert written["run"]["status"] == "incomplete"
    questions = {q["key"]["action"]: q for q in written["snapshot"]["questions"]}
    assert questions["define_scope"]["status"] == "unknown"
    assert questions["define_scope"]["reason"].startswith("invalid_after_corrections:")


def test_a_bundle_that_calls_a_held_run_closed_with_unknowns_is_not_written(tmp_path):
    held = h.held_bundle()
    stated = held.model_copy(
        update={"run": held.run.model_copy(update={"status": "closed_with_unknowns"})}
    )
    with pytest.raises(ContractError) as caught:
        write_outputs(stated, "# r\n", tmp_path)
    assert [issue.code for issue in caught.value.issues] == ["run.mismatch"]
    assert list(tmp_path.iterdir()) == []
