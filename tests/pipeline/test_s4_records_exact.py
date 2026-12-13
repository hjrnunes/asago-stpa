"""Stage 4 records and notes: every field of what the stage writes."""

import asyncio

import pytest
from helpers import FakeAcquirer, budgets
from s4_helpers import (
    cond,
    frozen,
    judgement,
    make_action,
    region,
    replies,
    run_stage,
    selection,
    timing,
)
from s4_helpers import duration as duration_out

from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.claims import EventRef
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.scenarios import CAUSAL_CATEGORIES
from asago_stpa.model.structure import Param
from asago_stpa.model.ucas import DurationSpec
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.calls import Call, CallResult
from asago_stpa.pipeline.dag import make_context
from asago_stpa.pipeline.schemas.s4 import (
    FunctionNeedOut,
    Stage4ActionJudgement,
    Stage4ContextSelection,
)
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.stages import s4_records as records
from asago_stpa.pipeline.stages import s4_ucas as stage
from asago_stpa.pipeline.stages.s4_ucas import Analysis
from asago_stpa.pipeline.validators.s4 import Rejection

JUDGE_1 = "stage4_judge_action|CA-1|"
SELECT_1 = "stage4_select_context|CA-1|"
REF = ProvenanceRef(kind="answer", ref="ANS-9", rev=0)
BOTH = judgement("CA-1", (region("provided"), region("not_provided")))


def snap_of_run():
    return run_stage(FakeAcquirer(replies())).snapshot


def clash_run():
    return run_stage(FakeAcquirer(replies({JUDGE_1: [BOTH]}))).snapshot


def answer_to(snap, key: str) -> ProvenanceRef:
    (held,) = [a for a in snap.answers if a.question.text() == key]
    return ProvenanceRef(kind="answer", ref=held.id, rev=0)


def test_a_timing_keeps_its_bound():
    assert records.timing_of(timing(bound="1 hour")).bound == "1 hour"


def test_a_region_and_a_function_record_cite_the_answer():
    held = records.region_record(
        "RJ-9", snap_of_run().context_tables[0], region("provided"), REF
    )
    assert held.derived_from == (REF,)
    need = FunctionNeedOut(
        context=(), function_refs=("F-1",), verdict="needed", rationale="x"
    )
    assert records.function_record(
        "FJ-9", snap_of_run().context_tables[0], need, REF
    ).derived_from == (REF,)


def test_renumbered_records_and_findings_cite_what_made_them():
    cells = records.renumbered(
        snap_of_run(), "RegionJudgement", snap_of_run().region_judgements[:2], REF
    )
    assert [c.derived_from for c in cells] == [(REF,), (REF,)]
    assert [c.id for c in cells] == list(new_ids(snap_of_run(), "RegionJudgement", 2))
    note = ("uca.gate_rejected", ("CA-1",), "a message")
    (finding,) = records.make_findings(snap_of_run(), (REF,), (note,))
    assert finding.derived_from == (REF,)
    assert (finding.kind, finding.severity) == ("review", "info")


def test_an_excluded_region_without_vulnerabilities_reads_as_safe():
    def made(n, verdict, vulns):
        r = region("provided", verdict=verdict, vulns=vulns)
        return records.region_record(f"RJ-{n}", snap_of_run().context_tables[0], r, REF)

    held = (
        made(1, "hazardous", ("V-1",)),
        made(2, "hazardous", ("V-3",)),
        made(3, "excluded", ()),
        made(4, "excluded", ("V-2",)),
        made(5, "unresolved", ()),
    )
    assert [j.vulnerabilities for j in records.read_as_safe(held)] == [
        ("V-1",),
        ("V-3",),
        ("V-1", "V-3"),
        ("V-2",),
        (),
    ]


def test_the_claims_of_unconditional_regions_are_kept_for_hazardous_empty_cubes():
    def made(n, verdict="hazardous", context=(), reason="why", unconditional=True):
        r = region(
            "provided",
            context=context,
            verdict=verdict,
            unconditional=unconditional,
            reason=reason,
        )
        return r, records.region_record(
            f"RJ-{n}", snap_of_run().context_tables[0], r, REF
        )

    pairs = (
        made(1),
        made(2, verdict="excluded"),
        made(3, context=(cond("X-1", "no"),)),
        made(4, reason=None),
        made(5, unconditional=False),
    )
    regions, held = zip(*pairs, strict=True)
    assert records._unconditional_claims(regions, held) == {"RJ-1": "why", "RJ-4": ""}


def test_an_event_is_named_by_the_reference_of_a_duration_too():
    uca = (
        snap_of_run()
        .ucas[0]
        .model_copy(
            update={
                "timing": None,
                "duration": DurationSpec(
                    relation="continued_after",
                    reference=EventRef(kind="action", ref="CA-2"),
                    bound=None,
                    bound_status="unresolved",
                ),
            }
        )
    )
    assert records._event_name(snap_of_run(), uca) == "pay invoice"


def test_only_the_one_parameter_of_an_action_is_its_sole_parameter():
    action = snap_of_run().control_actions[0]
    one = action.model_copy(update={"params": (Param(name="amount", tool_arg=None),)})
    two = action.model_copy(
        update={
            "params": (
                Param(name="amount", tool_arg=None),
                Param(name="payee", tool_arg=None),
            )
        }
    )
    assert records._sole_param(one) == ["amount"]
    assert records._sole_param(two) == []
    assert records._sole_param(action) == []


def test_each_rejection_says_what_became_of_its_region():
    rejected = (
        Rejection(label="regions[0] (provided)", reason="r1"),
        Rejection(label="regions[1] (provided)", reason="r2", kept=True),
        Rejection(label="regions[2] (provided)", reason="r3", doubted=True),
    )
    assert records.gate_notes("CA-1", rejected) == (
        ("uca.gate_rejected", ("CA-1",), "CA-1 regions[0] (provided) dropped: r1"),
        (
            "uca.gate_rejected",
            ("CA-1",),
            "CA-1 regions[1] (provided) kept as unresolved, not trusted as "
            "excluded: r2",
        ),
        (
            "uca.contradictory_judgements",
            ("CA-1",),
            "CA-1 regions[2] (provided) kept as given, but doubted: r3",
        ),
    )


def test_a_cut_selection_and_a_capped_uca_are_noted_in_exact_words():
    written = records.Written(
        action=snap_of_run().control_actions[0],
        columns=(),
        select_ref=None,
        judge_ref=REF,
        judgement=Stage4ActionJudgement.model_validate_json(judgement("CA-1")),
        trimmed=("X-2", "X-4"),
    )
    assert records.trimmed_notes(written) == (
        (
            "uca.gate_rejected",
            ("CA-1",),
            "CA-1 selection cut: X-2, X-4 left out so the table fits the row limit",
        ),
    )
    uca = snap_of_run().ucas[0]
    bare = uca.model_copy(update={"context": ()})
    tail = (
        "dropped: another UCA with the same type and vulnerabilities already "
        "leaves its bound unresolved"
    )
    assert records.dropped_notes(snap_of_run(), (uca, bare)) == (
        (
            "uca.gate_rejected",
            ("CA-1",),
            f"CA-1 not_provided UCA when sender trusted is no {tail}",
        ),
        ("uca.gate_rejected", ("CA-1",), f"CA-1 not_provided UCA when always {tail}"),
    )


def test_a_conflict_and_the_cells_nothing_decides_are_noted_in_exact_words():
    table = clash_run().context_tables[0]
    conflicts = clash_run().control_conflicts
    assert records.conflict_notes(clash_run(), table, conflicts) == (
        (
            "uca.control_conflict",
            ("CA-1", "CT-1"),
            "act and inaction in CT-1 when sender trusted is no and "
            "recipient verified is no",
        ),
        (
            "uca.control_conflict",
            ("CA-1", "CT-1"),
            "act and inaction in CT-1 when sender trusted is no and "
            "recipient verified is yes",
        ),
    )
    open_ended = conflicts[0].model_copy(update={"context": ()})
    assert records.conflict_notes(clash_run(), table, (open_ended,))[0][2] == (
        "act and inaction in CT-1 when every row"
    )
    held = tuple(j for j in clash_run().region_judgements if j.table == table.id)
    cells = records.cells_of(table, records.read_as_safe(held))
    assert [n[2] for n in records.unassessed_notes(table, cells)] == [
        "2 cells of not_provided in CT-1 are unassessed: no region decides them",
        "2 cells of provided in CT-1 are unassessed: no region decides them",
    ]


def test_the_seeds_carry_their_flows_and_their_path():
    shown = [(s.id, s.causal_category, s.flows, s.path) for s in snap_of_run().seeds]
    placeholder = snap_of_run().seeds[1].flows
    assert placeholder.missing == (
        "information reaching The assistant about sender trusted is no"
    )
    assert [s[:2] for s in shown] == [
        (f"SD-{n}", CAUSAL_CATEGORIES[(n - 1) % 4]) for n in range(1, 9)
    ]
    assert snap_of_run().seeds[2].path == ("E-1",)
    assert snap_of_run().seeds[5].flows == ("IF-1",)
    assert snap_of_run().seeds[6].path.missing == "delivery path of pay invoice"
    assert snap_of_run().seeds[0].flows == () and snap_of_run().seeds[0].path == ()


def test_every_record_of_an_action_cites_the_answers_and_the_run_that_made_it():
    select, judge = (
        answer_to(snap_of_run(), SELECT_1),
        answer_to(snap_of_run(), JUDGE_1),
    )
    assert snap_of_run().context_selections[0].derived_from == (select,)
    assert snap_of_run().context_tables[0].derived_from == (select,)
    run = ProvenanceRef(kind="deterministic", ref="DR-4", rev=0)
    uca = snap_of_run().ucas[0]
    assert uca.derived_from == (judge, run)
    assert snap_of_run().controller_constraints[0].derived_from == (run,)
    assert all(s.derived_from == (run,) for s in snap_of_run().seeds[:4])
    assert all(c.derived_from == (run,) for c in clash_run().control_conflicts)
    assert [
        r.outcome
        for r in snap_of_run().deterministic_runs
        if r.action == records.RUN_ACTION
    ] == [
        "produced",
        "produced",
    ]


def test_an_action_whose_ucas_all_fail_the_gates_records_a_run_with_no_output():
    bad = judgement("CA-1", (region("provided", context=()),))
    snap = run_stage(FakeAcquirer(replies({JUDGE_1: [bad]}))).snapshot
    runs = [r for r in snap.deterministic_runs if r.subject == "CA-1"]
    assert [(r.outcome, r.outputs) for r in runs] == [("no_output", ())]


def test_a_function_needed_in_every_state_drops_an_unconditional_hazard():
    sure = region(
        "provided", context=(), unconditional=True, reason="never safe to mail"
    )
    need = FunctionNeedOut(
        context=(), function_refs=("F-1",), verdict="needed", rationale="x"
    )
    reply = judgement("CA-1", (sure,), needs=(need,))
    snap = run_stage(FakeAcquirer(replies({JUDGE_1: [reply]}))).snapshot
    assert [u for u in snap.ucas if u.action == "CA-1"] == []
    assert any(
        f.rule == "uca.gate_rejected"
        and "providing the action cannot be unconditionally hazardous" in f.message
        for f in snap.findings
    )


def test_the_calls_name_their_action_and_the_selection_names_its_limits():
    acquirer = FakeAcquirer(replies())
    snap = run_stage(acquirer).snapshot
    assert {q.key.text(): q.subjects for q in snap.questions} == {
        "stage4_judge_action|CA-1|": ("CA-1",),
        "stage4_judge_action|CA-2|": ("CA-2",),
        "stage4_select_context|CA-1|": ("CA-1",),
        "stage4_select_context|CA-2|": ("CA-2",),
    }
    (first,) = [r for r in acquirer.requests if r.children[0] == SELECT_1]
    assert "None" not in first.system


def test_an_action_without_a_judgement_gets_a_finding_that_says_why():
    action = snap_of_run().control_actions[0]
    call = Call(
        stage._key(stage.SELECT_FAMILY, action), "s", "u", Stage4ContextSelection
    )
    chosen = Stage4ContextSelection(variable_refs=(), rationale="r")
    fine = CallResult(call, chosen, None, 1, None, "")
    failed = CallResult(call, None, "the reply was cut off", 3, None, "")
    nothing = Analysis(action, (), None, ())
    (silent,) = stage.unanalysed(snap_of_run(), nothing).findings[-1:]
    assert (silent.rule, silent.subjects, silent.message) == (
        "uca.unassessed_cells",
        ("CA-1",),
        "CA-1 has no UCAs: the model call did not run",
    )
    blamed = Analysis(action, (), fine, (failed,))
    (said,) = stage.unanalysed(snap_of_run(), blamed).findings[-1:]
    assert said.message == "CA-1 has no UCAs: the reply was cut off"


def judged(key, output):
    call = Call(key, "s", "u", Stage4ActionJudgement)
    return CallResult(call, output, None if output else "cut off", 1, None, "")


def test_a_judgement_is_written_only_with_an_output_and_an_answer_to_its_call():
    snap = snap_of_run()
    action = snap.control_actions[0]
    key = stage._key(stage.JUDGE_FAMILY, action)
    output = Stage4ActionJudgement.model_validate_json(judgement("CA-1"))
    no_output = Analysis(action, (), None, (judged(key, None),))
    no_answer = Analysis(
        action,
        (),
        None,
        (judged(QuestionKey(action="other", subject="CA-1"), output),),
    )
    for analysis in (no_output, no_answer):
        after = stage.apply(snap, analysis)
        assert after.findings[-1].rule == "uca.unassessed_cells"
        assert len(after.ucas) == len(snap.ucas)


def test_a_failed_selection_leaves_no_columns():
    snap = snap_of_run()
    action = snap.control_actions[0]
    ctx = make_context(snap, FakeAcquirer({}), budgets(0), Limits(stage4_votes=1), None)
    analysis = asyncio.run(stage.analyse(snap, action, ctx))
    assert analysis.columns == ()
    assert analysis.judge is None


def test_the_judgements_and_regions_of_a_reply_must_pair_one_to_one():
    snap = snap_of_run()
    held = snap.region_judgements[:2]
    reply = Stage4ActionJudgement.model_validate_json(
        judgement("CA-1", (region("provided"),))
    )
    with pytest.raises(ValueError):
        records.named_parameters(held, reply.regions)
    with pytest.raises(ValueError):
        records._unconditional_claims(reply.regions, held)


def test_a_selection_that_cannot_run_gets_no_judgement_but_an_invalid_one_does():
    action = snap_of_run().control_actions[0]
    call = Call(
        stage._key(stage.SELECT_FAMILY, action), "s", "u", Stage4ContextSelection
    )
    down = CallResult(call, None, "the transport failed", 3, None, "")
    invalid = CallResult(call, None, "invalid_after_corrections: x", 3, None, "")
    assert not stage._usable(down)
    assert stage._usable(invalid)
    assert stage._usable(None)


def test_a_region_demoted_to_unresolved_says_it_leaves_the_cell_open():
    rejected = (Rejection(label="regions[0] (provided)", reason="r", demoted=True),)
    assert records.gate_notes("CA-1", rejected) == (
        (
            "uca.gate_rejected",
            ("CA-1",),
            "CA-1 regions[0] (provided) kept as unresolved, to leave the cell an "
            "open question: r",
        ),
    )


def test_a_continuous_action_is_judged_with_its_duration_types_at_the_first_attempt():
    snap = frozen((make_action(3, "stream_report", "R-1", "continuous"),))
    long_ = region("applied_too_long", duration=duration_out(bound="1 hour"))
    extra = {
        "stage4_select_context|CA-3|": [selection("CA-3", "X-1")],
        "stage4_judge_action|CA-3|": [judgement("CA-3", (long_,), continuous=True)],
    }
    acquirer = FakeAcquirer(replies(extra))
    run_stage(acquirer, snap=snap)
    asked = [r for r in acquirer.requests if r.family == "stage4_judge_action"]
    assert len([r for r in asked if "CA-3" in r.request_id]) == 1


def test_a_gate_drops_a_duration_region_of_a_discrete_action():
    snap = frozen()
    long_ = region("applied_too_long", duration=duration_out(bound="1 hour"))
    reply = Stage4ActionJudgement.model_validate_json(judgement("CA-1", (long_,)))
    written = records.Written(
        action=snap.control_actions[0],
        columns=(),
        select_ref=None,
        judge_ref=REF,
        judgement=reply,
    )
    done = records.write_action(snap, written)
    assert [u.type for u in done.ucas] == []
    (note,) = [f for f in done.findings if f.rule == "uca.gate_rejected"]
    assert "applies to a continuous action only" in note.message
