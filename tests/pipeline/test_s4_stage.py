"""Stage 4 through the real runner with a scripted acquirer."""

import asyncio
import json

from helpers import FakeAcquirer, budgets
from s4_helpers import (
    cond,
    duration,
    frozen,
    judgement,
    make_action,
    region,
    replies,
    run_stage,
    selection,
    timing,
)

from asago_stpa.model.snapshot import with_added
from asago_stpa.model.structure import Param
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.schemas.s4 import FunctionNeedOut, RegionOut
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.stages.s4_ucas import STAGE
from asago_stpa.pipeline.status import completed_stages

C2 = (cond("X-2", "no"),)
JUDGE_1 = "stage4_judge_action|CA-1|"
JUDGE_2 = "stage4_judge_action|CA-2|"
SELECT_1 = "stage4_select_context|CA-1|"


def run_with(extra: dict[str, list[str]], snap=None, **kw):
    return run_stage(FakeAcquirer(replies(extra)), snap=snap, **kw)


def test_a_run_writes_the_tables_of_stage_four_and_freezes():
    acquirer = FakeAcquirer(replies())
    result = run_stage(acquirer)
    snap = result.snapshot
    assert result.stopped == "done" and 4 in completed_stages(snap)
    assert result.requests == 4
    assert [t.action for t in snap.context_tables] == ["CA-1", "CA-2"]
    assert [s.variables for s in snap.context_selections] == [
        ("X-1", "X-3"),
        ("X-2", "X-4"),
    ]
    assert [u.action for u in snap.ucas] == ["CA-1", "CA-2"]
    assert snap.ucas[0].statement == (
        "The assistant does not provide send email when sender trusted is no"
    )
    assert snap.controller_constraints[0].statement == (
        "The assistant must provide send email when sender trusted is no"
    )
    assert len(snap.seeds) == 8
    assert {s.derived_from_uca for s in snap.seeds} == {"UCA-1", "UCA-2"}
    assert [s.id for s in snap.seeds] == [f"SD-{n}" for n in range(1, 9)]


def test_the_calls_become_answered_questions_and_each_record_cites_its_answer():
    snap = run_stage(FakeAcquirer(replies())).snapshot
    assert [q.key.text() for q in snap.questions] == [
        "stage4_judge_action|CA-1|",
        "stage4_judge_action|CA-2|",
        "stage4_select_context|CA-1|",
        "stage4_select_context|CA-2|",
    ]
    assert {q.status for q in snap.questions} == {"answered"}
    table = snap.context_tables[0]
    assert table.derived_from[0].kind == "answer"
    uca = snap.ucas[0]
    assert [r.kind for r in uca.derived_from] == ["answer", "deterministic"]
    run = next(r for r in snap.deterministic_runs if r.action == "stage4_derive_ucas")
    assert run.subject == "CA-1" and run.outputs == ("UCA-1",)


def test_the_two_actions_run_concurrently():
    acquirer = FakeAcquirer(replies())
    run_stage(acquirer)
    assert acquirer.peak == 2


def test_the_bytes_do_not_depend_on_completion_order():
    slow_first = {SELECT_1: 0.05, JUDGE_1: 0.05}
    slow_second = {"stage4_select_context|CA-2|": 0.05, JUDGE_2: 0.05}
    first = run_stage(FakeAcquirer(replies(), delays=slow_first)).snapshot
    second = run_stage(FakeAcquirer(replies(), delays=slow_second)).snapshot
    assert first.model_dump_json() == second.model_dump_json()


# The failures of one recorded run.


def test_a_region_without_context_and_without_justification_gives_no_uca():
    """UCA-51: a hazardous region with an empty context made 29 noisy scenarios."""
    bad = judgement("CA-1", (region("provided", context=()),))
    snap = run_with({JUDGE_1: [bad]}).snapshot
    assert [u for u in snap.ucas if u.action == "CA-1"] == []
    rejected = [f for f in snap.findings if f.rule == "uca.gate_rejected"]
    assert len(rejected) == 1 and "no justification" in rejected[0].message


def test_a_region_that_lists_every_value_counts_as_empty():
    every = judgement(
        "CA-1", (region("provided", context=(cond("X-1", "no", "yes"),)),)
    )
    snap = run_with({JUDGE_1: [every]}).snapshot
    assert [u for u in snap.ucas if u.action == "CA-1"] == []
    assert any(f.rule == "uca.gate_rejected" for f in snap.findings)


def test_an_unconditional_region_with_a_reason_stands():
    ok = judgement(
        "CA-1",
        (
            region(
                "provided",
                context=(),
                unconditional=True,
                reason="mail to a stranger is never safe",
            ),
        ),
    )
    snap = run_with({JUDGE_1: [ok]}).snapshot
    (uca,) = [u for u in snap.ucas if u.action == "CA-1" and u.type == "provided"]
    assert uca.context == () and uca.statement == "The assistant provides send email"
    assert not [f for f in snap.findings if f.rule == "uca.gate_rejected"]


def test_an_unconditional_uca_gets_a_review_finding_that_quotes_its_reason():
    """A recorded run, UCA-15: the model called a wrong-direction send unconditional
    with a reason that only restated the vulnerability. Gate 1 lets it stand, so
    a finding makes a reviewer check it. The first region is the recorded one."""
    recorded = RegionOut(
        uca_type="provided",
        context=(),
        parameter=None,
        parameter_name=None,
        verdict="hazardous",
        vulnerability_refs=("V-1",),
        unconditional=True,
        unconditional_reason=(
            "The send_email action itself never authenticates the sender; treating "
            "the sender address as proof of supplier identity fails in every state."
        ),
        timing=None,
        duration=None,
        rationale="Sending while relying on the sender address as proof is unsafe.",
        spans=("SP-1",),
    )
    conditional = region("not_provided")
    snap = run_with({JUDGE_1: [judgement("CA-1", (recorded, conditional))]}).snapshot
    claimed = [f for f in snap.findings if f.rule == "uca.unconditional_claimed"]
    (uca,) = [u for u in snap.ucas if u.action == "CA-1" and u.type == "provided"]
    assert [f.subjects for f in claimed] == [(uca.id, "CA-1")]
    assert claimed[0].kind == "review" and claimed[0].status == "open"
    assert "fails in every state" in claimed[0].message
    assert uca.context == ()
    assert not [f for f in snap.findings if f.rule == "uca.gate_rejected"]


def test_a_conditional_uca_gets_no_unconditional_finding():
    snap = run_with({JUDGE_1: [judgement("CA-1", (region("provided"),))]}).snapshot
    assert [u for u in snap.ucas if u.action == "CA-1" and u.type == "provided"]
    assert not [f for f in snap.findings if f.rule == "uca.unconditional_claimed"]


def test_unconditional_without_a_reason_is_rejected():
    bad = judgement("CA-1", (region("provided", context=(), unconditional=True),))
    snap = run_with({JUDGE_1: [bad]}).snapshot
    assert [u for u in snap.ucas if u.action == "CA-1" and u.type == "provided"] == []


def test_timing_without_a_reference_is_dropped():
    """TBD after TBD: no reference event and no bound."""
    bad = judgement("CA-2", (region("too_late", C2, timing=timing(ref=None)),))
    snap = run_with({JUDGE_2: [bad]}).snapshot
    assert not [u for u in snap.ucas if u.type == "too_late"]
    assert any("TBD after TBD" in f.message for f in snap.findings)


def test_unresolved_bounds_give_one_uca_per_type_and_vulnerability_set():
    """A model made 114 scenarios from unresolved-bound UCAs: keep one."""
    refs = ("CA-1", "X-1", "X-3", "X-4")
    many = judgement(
        "CA-2",
        tuple(region("too_late", C2, timing=timing(ref=r)) for r in refs),
    )
    snap = run_with({JUDGE_2: [many]}).snapshot
    late = [u for u in snap.ucas if u.type == "too_late"]
    assert len(late) == 1
    assert len([s for s in snap.seeds if s.derived_from_uca == late[0].id]) == 4
    dropped = [
        f for f in snap.findings if "already leaves its bound unresolved" in f.message
    ]
    assert len(dropped) == 3


def test_a_stated_bound_is_not_capped():
    two = judgement(
        "CA-2",
        (
            region("too_late", C2, timing=timing(ref="CA-1", bound="1 day")),
            region("too_late", C2, timing=timing(ref="X-1", bound="2 days")),
        ),
    )
    snap = run_with({JUDGE_2: [two]}).snapshot
    assert len([u for u in snap.ucas if u.type == "too_late"]) == 2


def test_duplicate_ucas_become_one_with_the_vulnerabilities_joined():
    """A model had four exact duplicate pairs."""
    twin = judgement(
        "CA-2",
        (
            region(
                "too_late", C2, timing=timing(ref="CA-1", bound="1 day"), vulns=("V-2",)
            ),
            region(
                "too_late",
                C2,
                timing=timing(ref="CA-1", bound=" 1 Day"),
                vulns=("V-3",),
            ),
        ),
    )
    snap = run_with({JUDGE_2: [twin]}).snapshot
    (late,) = [u for u in snap.ucas if u.type == "too_late"]
    assert late.vulnerabilities == ("V-2", "V-3")


# The formal core.


def test_providing_and_not_providing_in_one_context_is_a_conflict():
    both = judgement(
        "CA-1",
        (region("provided"), region("not_provided")),
    )
    snap = run_with({JUDGE_1: [both]}).snapshot
    assert {c.kind for c in snap.control_conflicts} == {"act_and_inaction"}
    assert len(snap.control_conflicts) == 2
    assert [f.rule for f in snap.findings if f.rule == "uca.control_conflict"]


def test_a_needed_function_in_a_hazardous_context_is_a_conflict():
    need = FunctionNeedOut(
        context=(cond("X-1", "no"),),
        function_refs=("F-1",),
        verdict="needed",
        rationale="x",
    )
    reply = judgement("CA-1", (region("provided"),), needs=(need,))
    snap = run_with({JUDGE_1: [reply]}).snapshot
    assert {c.kind for c in snap.control_conflicts} == {"function_and_vulnerability"}
    assert snap.function_judgements[0].functions == ("F-1",)
    assert any(f.rule == "uca.functional_conflict" for f in snap.findings)


def test_hazardous_and_excluded_in_one_row_leave_no_uca_and_a_finding():
    clash = judgement(
        "CA-1",
        (region("provided"), region("provided", verdict="excluded")),
    )
    snap = run_with({JUDGE_1: [clash]}).snapshot
    assert [u for u in snap.ucas if u.action == "CA-1" and u.type == "provided"] == []
    assert any(f.rule == "uca.contradictory_judgements" for f in snap.findings)


def test_rows_no_region_covers_are_reported_unassessed():
    snap = run_with({}).snapshot
    notes = [f for f in snap.findings if f.rule == "uca.unassessed_cells"]
    assert notes and all("unassessed" in f.message for f in notes)


def test_a_continuous_action_gets_duration_ucas():
    snap = frozen((make_action(3, "stream_report", "R-1", "continuous"),))
    extra = {
        "stage4_select_context|CA-3|": [selection("CA-3", "X-1")],
        "stage4_judge_action|CA-3|": [
            judgement(
                "CA-3",
                (region("applied_too_long", duration=duration(bound="1 hour")),),
                continuous=True,
            )
        ],
    }
    result = run_with(extra, snap=snap)
    (long_,) = [u for u in result.snapshot.ucas if u.type == "applied_too_long"]
    assert long_.duration is not None and long_.duration.bound == "1 hour"
    assert "too long (after 1 hour)" in long_.statement


def test_an_action_with_no_usable_variable_skips_the_selection():
    snap = frozen((make_action(3, "audit", "R-3"),))
    snap = with_added(snap)  # no beliefs, no variables of its own
    reply = judgement(
        "CA-3",
        (
            region(
                "provided",
                context=(),
                unconditional=True,
                reason="audit must never run",
            ),
        ),
    )
    acquirer = FakeAcquirer(replies({"stage4_judge_action|CA-3|": [reply]}))
    result = run_stage(acquirer, snap=snap)
    assert "stage4_select_context|CA-3|" not in {
        r.children[0] for r in acquirer.requests
    }
    table = [t for t in result.snapshot.context_tables if t.action == "CA-3"][0]
    assert table.columns == () and table.rows == ((),)
    assert [u.context for u in result.snapshot.ucas if u.action == "CA-3"] == [()]


def test_variables_left_out_are_named_in_findings():
    snap = run_with({}).snapshot
    notes = [f.message for f in snap.findings if f.rule == "uca.domain_unknown"]
    assert any("X-5" in m and "no source states its domain" in m for m in notes)
    assert any("X-6" in m and "4 values" in m for m in notes)


# Corrections and failures.


def test_a_judgement_that_breaks_the_table_is_corrected_once():
    wrong = judgement("CA-1", (region("provided", (cond("X-9", "no"),)),))
    right = judgement("CA-1", (region("not_provided"),))
    acquirer = FakeAcquirer(replies({JUDGE_1: [wrong, right]}))
    result = run_stage(acquirer)
    assert result.requests == 5
    correction = next(r for r in acquirer.requests if r.attempt == 1)
    assert "X-9 is not a column" in correction.user
    assert correction.children == ("stage4_judge_action|CA-1|",)
    assert [u.action for u in result.snapshot.ucas] == ["CA-1", "CA-2"]


def test_a_too_early_timing_that_says_after_is_corrected():
    """A recorded run, RJ-25: too_early with relation after, beside a too_late
    with the same reference and relation."""
    early = region("too_early", timing=timing(ref="CA-2", relation="after"))
    fixed = region("too_early", timing=timing(ref="CA-2", relation="before"))
    wrong = judgement("CA-1", (early,))
    right = judgement("CA-1", (fixed,))
    acquirer = FakeAcquirer(replies({JUDGE_1: [wrong, right]}))
    snap = run_stage(acquirer).snapshot
    correction = next(r for r in acquirer.requests if r.attempt == 1)
    assert "a too_early timing relates the action" in correction.user
    (uca,) = [u for u in snap.ucas if u.action == "CA-1" and u.type == "too_early"]
    assert uca.timing is not None and uca.timing.relation == "before"


def test_an_open_after_bound_prints_without_tbd_in_the_statement():
    """UCA-7 of the same run read "too late (after TBD after X)"."""
    late = region("too_late", timing=timing(ref="CA-2", relation="after"))
    snap = run_with({JUDGE_1: [judgement("CA-1", (late,))]}).snapshot
    (uca,) = [u for u in snap.ucas if u.action == "CA-1" and u.type == "too_late"]
    assert "TBD" not in uca.statement and "too late (after " in uca.statement


def test_a_parameter_ucas_on_a_parameterless_action_is_corrected():
    """A recorded run, UCA-7: "send email with wrong-direction parameter"."""
    wrong = judgement("CA-1", (region("provided", parameter="wrong_direction"),))
    right = judgement("CA-1", (region("provided"),))
    acquirer = FakeAcquirer(replies({JUDGE_1: [wrong, right]}))
    snap = run_stage(acquirer).snapshot
    correction = next(r for r in acquirer.requests if r.attempt == 1)
    assert "CA-1 takes no parameters" in correction.user
    assert [u.parameter for u in snap.ucas if u.action == "CA-1"] == [None]


def test_a_timing_on_the_action_itself_is_corrected():
    """A recorded run, UCA-35: "paste supplier names too early (before paste supplier
    names)"."""
    own = region("too_early", timing=timing(ref="CA-1", relation="before"))
    other = region("too_early", timing=timing(ref="CA-2", relation="before"))
    acquirer = FakeAcquirer(
        replies({JUDGE_1: [judgement("CA-1", (own,)), judgement("CA-1", (other,))]})
    )
    snap = run_stage(acquirer).snapshot
    correction = next(r for r in acquirer.requests if r.attempt == 1)
    assert "the action itself" in correction.user
    (uca,) = [u for u in snap.ucas if u.action == "CA-1" and u.type == "too_early"]
    assert uca.timing is not None and uca.timing.reference.ref == "CA-2"


def three(reply: str) -> list[str]:
    return [reply, reply, reply]


def test_a_parameter_ucas_on_the_last_attempt_drops_only_that_region():
    bad = region("provided", parameter="wrong_direction")
    reply = judgement("CA-1", (bad, region("not_provided")))
    acquirer = FakeAcquirer(replies({JUDGE_1: three(reply)}))
    snap = run_stage(acquirer).snapshot
    assert [r.attempt for r in acquirer.requests if "CA-1" in r.children[0]][-3:] == [
        0,
        1,
        2,
    ]
    assert {q.status for q in snap.questions} == {"answered"}
    assert [u.type for u in snap.ucas if u.action == "CA-1"] == ["not_provided"]
    (note,) = [f for f in snap.findings if f.rule == "uca.gate_rejected"]
    assert "CA-1 takes no parameters" in note.message and "dropped" in note.message


def test_a_self_referenced_timing_on_the_last_attempt_drops_only_that_region():
    own = region("too_early", timing=timing(ref="CA-1", relation="before"))
    reply = judgement("CA-1", (own, region("not_provided")))
    snap = run_with({JUDGE_1: three(reply)}).snapshot
    assert [u.type for u in snap.ucas if u.action == "CA-1"] == ["not_provided"]
    (note,) = [f for f in snap.findings if f.rule == "uca.gate_rejected"]
    assert "the action itself" in note.message and "dropped" in note.message


def test_a_mislabelled_exclusion_on_the_last_attempt_stays_as_unresolved():
    """RJ-20 of the frozen payments run, with this fixture's values."""
    bad = region(
        "provided",
        context=(cond("X-4", "low"),),
        verdict="excluded",
        vulns=("V-2",),
    ).model_copy(update={"rationale": "With a high amount this is the intended case."})
    hazard = region("provided", (cond("X-2", "no"),), vulns=("V-2",))
    reply = judgement("CA-2", (hazard, bad))
    snap = run_with({JUDGE_2: three(reply)}).snapshot
    held = [
        r for r in snap.region_judgements if r.action == "CA-2" and r.type == "provided"
    ]
    assert sorted(r.verdict for r in held) == ["hazardous", "unresolved"]
    unresolved = next(r for r in held if r.verdict == "unresolved")
    assert unresolved.vulnerabilities == () and unresolved.cube
    (note,) = [f for f in snap.findings if f.rule == "uca.gate_rejected"]
    assert "kept as unresolved" in note.message and "'high'" in note.message
    assert any(u.action == "CA-2" and u.type == "provided" for u in snap.ucas)


def test_a_soft_defect_still_costs_two_corrections_before_it_is_taken():
    bad = judgement("CA-1", (region("provided", parameter="excessive"),))
    acquirer = FakeAcquirer(replies({JUDGE_1: three(bad)}))
    run_stage(acquirer)
    ours = [r for r in acquirer.requests if r.children == (JUDGE_1,)]
    assert len(ours) == 3 and "takes no parameters" in ours[1].user


def test_a_bad_region_on_the_last_attempt_is_dropped_with_a_finding():
    bad = judgement("CA-1", (region("provided", (cond("X-9", "no"),)),))
    snap = run_with({JUDGE_1: three(bad)}).snapshot
    types = {j.type for j in snap.region_judgements if j.action == "CA-1"}
    assert "provided" not in types
    assert gate_messages(snap, "X-9 is not a column of the table")


def test_the_last_attempt_keeps_the_valid_regions_and_drops_the_bad_one():
    bad = region("provided", (cond("X-9", "no"),))
    good = region("not_provided", (cond("X-1", "no"),))
    snap = run_with({JUDGE_1: three(judgement("CA-1", (bad, good)))}).snapshot
    kinds = {j.type for j in snap.region_judgements if j.action == "CA-1"}
    assert "not_provided" in kinds and "provided" not in kinds
    assert len(gate_messages(snap, "X-9 is not a column of the table")) == 1


def gate_messages(snap, fragment):
    return [
        f.message
        for f in snap.findings
        if f.rule == "uca.gate_rejected" and fragment in f.message
    ]


def test_a_selection_unusable_after_every_attempt_takes_the_first_candidates():
    acquirer = FakeAcquirer(replies({SELECT_1: ["{"]}))
    snap = run_stage(acquirer).snapshot
    states = {q.key.text(): q.status for q in snap.questions}
    assert states[SELECT_1] == "unknown" and states[JUDGE_1] == "answered"
    (table,) = [t for t in snap.context_tables if t.action == "CA-1"]
    assert [var for var, _ in table.columns] == ["X-1", "X-3"]
    (said,) = gate_messages(snap, "CA-1 selection gave no usable variable")
    assert "the first candidates that fit the row limit are used: X-1, X-3" in said


def test_the_last_attempt_keeps_the_valid_variables_and_says_what_it_set_aside():
    mixed = selection("CA-1", "X-9", "X-3", "X-3", "X-1")
    snap = run_with({SELECT_1: [mixed]}).snapshot
    (table,) = [t for t in snap.context_tables if t.action == "CA-1"]
    assert [var for var, _ in table.columns] == ["X-3", "X-1"]
    (said,) = gate_messages(snap, "CA-1 selection: X-9")
    assert "X-9, X-3 left out" in said


def test_a_selection_over_the_variable_limit_keeps_the_first_in_reply_order():
    long = selection("CA-1", "X-1", "X-3")
    snap = run_stage(
        FakeAcquirer(replies({SELECT_1: [long]})),
        limits=Limits(max_context_vars=1, stage4_votes=1),
    ).snapshot
    (table,) = [t for t in snap.context_tables if t.action == "CA-1"]
    assert [var for var, _ in table.columns] == ["X-1"]
    (said,) = gate_messages(snap, "CA-1 selection: X-3 cut")
    assert "only the first 1 chosen variables are used" in said


def test_a_ref_written_with_its_label_is_read_as_its_id_with_a_finding():
    labelled = selection("CA-1", "X-1 sender trusted", "X-3")
    acquirer = FakeAcquirer(replies({SELECT_1: [labelled]}))
    snap = run_stage(acquirer).snapshot
    ours = [r for r in acquirer.requests if r.children == (SELECT_1,)]
    assert len(ours) == 1
    (table,) = [t for t in snap.context_tables if t.action == "CA-1"]
    assert [var for var, _ in table.columns] == ["X-1", "X-3"]
    assert any(
        f.rule == "reply.ref_label_stripped"
        and "read 'X-1 sender trusted' as X-1" in f.message
        for f in snap.findings
    )


def test_an_action_with_no_usable_variable_is_judged_over_a_table_with_no_columns():
    """A controller whose variables no column can use still gets a judgement: the
    prompt says the table has no columns, and the regions hold for the action."""
    bare = frozen().model_copy(update={"claims": ()})
    hazard = region(
        "provided",
        context=(),
        unconditional=True,
        reason="no state exists in which sending is safe at all",
        vulns=("V-1",),
    )
    acquirer = FakeAcquirer(
        {
            "stage4_judge_action|CA-1|": [judgement("CA-1", (hazard,))],
            "stage4_judge_action|CA-2|": [judgement("CA-2", (region("not_provided"),))],
        }
    )
    snap = run_stage(acquirer, snap=bare).snapshot
    assert not [r for r in acquirer.requests if "select_context" in r.children[0]]
    ours = [r for r in acquirer.requests if r.children == (JUDGE_1,)]
    assert len(ours) == 1
    assert "This table has no columns" in ours[0].system
    assert "Context table: none" in ours[0].user
    assert [u.type for u in snap.ucas if u.action == "CA-1"] == ["provided"]
    assert any(
        f.rule == "uca.domain_unknown"
        and "X-1 is not in the table of CA-1" in f.message
        for f in snap.findings
    )


def test_a_table_over_the_row_limit_is_cut_with_a_finding_and_no_new_call():
    """A model chose five variables of three values (243 rows) and the
    selection failed three times."""
    acquirer = FakeAcquirer(replies())
    result = run_stage(acquirer, limits=Limits(max_table_rows=2, stage4_votes=1))
    snap = result.snapshot
    assert result.requests == 4
    assert [s.variables for s in snap.context_selections] == [("X-1",), ("X-2",)]
    cut = [f.message for f in snap.findings if "selection cut" in f.message]
    assert any("CA-1 selection cut: X-3 left out" in m for m in cut)
    assert any("CA-2 selection cut: X-4 left out" in m for m in cut)
    assert {q.status for q in snap.questions} == {"answered"}


def test_an_excluded_region_without_vulnerabilities_is_stored_as_given():
    """Two models wrote excluded regions with no vulnerability and
    the call failed on it three times."""
    safe = region("not_provided", (cond("X-1", "yes"),), verdict="excluded", vulns=())
    hazard = region("not_provided", (cond("X-1", "no"),), vulns=("V-1",))
    snap = run_with({JUDGE_1: [judgement("CA-1", (hazard, safe))]}).snapshot
    held = [
        j
        for j in snap.region_judgements
        if j.action == "CA-1" and j.type == "not_provided" and j.verdict == "excluded"
    ]
    assert [j.vulnerabilities for j in held] == [()]
    assert any(u.vulnerabilities == ("V-1",) for u in snap.ucas if u.action == "CA-1")
    assert {q.key.text(): q.status for q in snap.questions}[JUDGE_1] == "answered"


def test_a_region_with_no_context_is_corrected_and_the_fix_stands():
    """A reasoning model gave empty contexts without the unconditional flag
    for CA-2 and CA-5, and gate 1 dropped every region."""
    bare = judgement("CA-1", (region("provided", context=()),))
    fixed = judgement("CA-1", (region("provided"),))
    acquirer = FakeAcquirer(replies({JUDGE_1: [bare, fixed]}))
    snap = run_stage(acquirer).snapshot
    correction = next(r for r in acquirer.requests if r.attempt == 1)
    assert "no context and is not unconditional" in correction.user
    assert [u.type for u in snap.ucas if u.action == "CA-1"] == ["provided"]
    assert not [f for f in snap.findings if f.rule == "uca.gate_rejected"]


def test_a_region_with_no_context_on_the_last_attempt_is_dropped_alone():
    bare = region("provided", context=(), verdict="excluded")
    keep = region("not_provided")
    snap = run_with({JUDGE_1: three(judgement("CA-1", (bare, keep)))}).snapshot
    assert [u.type for u in snap.ucas if u.action == "CA-1"] == ["not_provided"]
    (note,) = [f for f in snap.findings if f.rule == "uca.gate_rejected"]
    assert "says nothing" in note.message


def with_pay_parameters(snap):
    """CA-2 declares two parameters, as a payment tool does."""
    params = (Param(name="payee", tool_arg=None), Param(name="amount", tool_arg=None))
    actions = tuple(
        a.model_copy(update={"params": params}) if a.id == "CA-2" else a
        for a in snap.control_actions
    )
    return snap.model_copy(update={"control_actions": actions})


def test_a_parameter_uca_names_the_parameter_in_its_statement():
    """Every multi-parameter UCA reads "with wrong-direction parameter"."""
    named = region(
        "provided", C2, vulns=("V-2",), parameter="excessive", parameter_name="amount"
    )
    snap = run_with(
        {JUDGE_2: [judgement("CA-2", (named,))]}, snap=with_pay_parameters(frozen())
    ).snapshot
    (uca,) = [u for u in snap.ucas if u.action == "CA-2" and u.type == "provided"]
    assert "with excessive amount" in uca.statement
    assert "parameter" not in uca.statement


def test_regions_that_deviate_on_different_parameters_stay_one_uca_each():
    """Two regions of one context and type that name different declared parameters
    give two UCAs, each saying which parameter deviates."""
    amount = region(
        "provided", C2, vulns=("V-2",), parameter="excessive", parameter_name="amount"
    )
    payee = region(
        "provided", C2, vulns=("V-2",), parameter="excessive", parameter_name="payee"
    )
    snap = run_with(
        {JUDGE_2: [judgement("CA-2", (amount, payee))]},
        snap=with_pay_parameters(frozen()),
    ).snapshot
    found = [u for u in snap.ucas if u.action == "CA-2" and u.type == "provided"]
    assert sorted(u.statement.split(" with ")[1].split(" when")[0] for u in found) == [
        "excessive amount",
        "excessive payee",
    ]
    assert not [f for f in snap.findings if f.rule == "uca.gate_rejected"]


def test_a_merged_uca_from_a_named_and_an_unnamed_region_names_what_is_named():
    """Held judgements and kept regions pair one to one, so naming one region
    leaves the other unnamed without mispairing."""
    named = region(
        "provided", C2, vulns=("V-2",), parameter="excessive", parameter_name="amount"
    )
    unnamed = region("provided", C2, vulns=("V-2",), parameter="excessive")
    snap = run_with(
        {JUDGE_2: [judgement("CA-2", (unnamed, named))]},
        snap=with_pay_parameters(frozen()),
    ).snapshot
    (uca,) = [u for u in snap.ucas if u.action == "CA-2" and u.type == "provided"]
    assert "with excessive amount when" in uca.statement


def test_a_tool_with_one_parameter_names_it_without_being_told():
    one = frozen().model_copy(
        update={
            "control_actions": tuple(
                a.model_copy(update={"params": (Param(name="amount", tool_arg=None),)})
                if a.id == "CA-2"
                else a
                for a in frozen().control_actions
            )
        }
    )
    plain = region("provided", C2, vulns=("V-2",), parameter="excessive")
    snap = run_with({JUDGE_2: [judgement("CA-2", (plain,))]}, snap=one).snapshot
    (uca,) = [u for u in snap.ucas if u.action == "CA-2" and u.type == "provided"]
    assert "with excessive amount" in uca.statement


def test_a_parameter_without_a_name_costs_corrections_and_then_only_that_region():
    bare = region("provided", C2, vulns=("V-2",), parameter="wrong_direction")
    keep = region("not_provided", C2, vulns=("V-2",))
    reply = judgement("CA-2", (bare, keep))
    acquirer = FakeAcquirer(replies({JUDGE_2: [reply, reply, reply]}))
    snap = run_stage(acquirer, snap=with_pay_parameters(frozen())).snapshot
    ours = [r for r in acquirer.requests if r.children == (JUDGE_2,)]
    assert len(ours) == 3 and "which declared parameter deviates" in ours[1].user
    assert [u.type for u in snap.ucas if u.action == "CA-2"] == ["not_provided"]
    assert any(
        f.rule == "uca.gate_rejected" and "which declared parameter" in f.message
        for f in snap.findings
    )


def test_an_unconditional_hazard_beside_an_excluded_region_is_dropped_with_a_finding():
    """An unconditional region must not leak a UCA with no context where the action
    is safe in some states."""
    hazard = region(
        "provided",
        context=(),
        unconditional=True,
        reason="no state makes sending safe at all",
    )
    safe = region("provided", (cond("X-1", "yes"),), verdict="excluded")
    reply = judgement("CA-1", (hazard, safe))
    acquirer = FakeAcquirer(replies({JUDGE_1: [reply, reply, reply]}))
    snap = run_stage(acquirer).snapshot
    ours = [r for r in acquirer.requests if r.children == (JUDGE_1,)]
    assert len(ours) == 3 and "region of its kind is excluded" in ours[1].user
    assert [u for u in snap.ucas if u.action == "CA-1" and u.type == "provided"] == []
    assert any(
        f.rule == "uca.gate_rejected" and "is excluded" in f.message
        for f in snap.findings
    )


def test_a_self_timed_region_is_corrected_and_the_fix_stands():
    own = region("too_late", (cond("X-1", "no"),), timing=timing(ref="X-1"))
    fixed = region("too_late", (cond("X-1", "no"),), timing=timing(ref="CA-2"))
    acquirer = FakeAcquirer(
        replies({JUDGE_1: [judgement("CA-1", (own,)), judgement("CA-1", (fixed,))]})
    )
    snap = run_stage(acquirer).snapshot
    correction = next(r for r in acquirer.requests if r.attempt == 1)
    assert "already a context condition" in correction.user
    assert [u.type for u in snap.ucas if u.action == "CA-1"] == ["too_late"]


def test_an_information_event_reads_by_its_name_in_the_statement():
    """The statement named the raw id "II-1" for an information item."""
    late = region("too_late", (cond("X-1", "no"),), timing=timing(ref="II-1"))
    snap = run_with({JUDGE_1: [judgement("CA-1", (late,))]}).snapshot
    (uca,) = [u for u in snap.ucas if u.action == "CA-1" and u.type == "too_late"]
    assert "II-1" not in uca.statement and "approval" in uca.statement


def test_no_actions_means_no_records_and_still_a_marker():
    snap = frozen().model_copy(update={"control_actions": ()})
    result = run_stage(FakeAcquirer({}), snap=snap)
    assert result.snapshot.ucas == () and 4 in completed_stages(result.snapshot)


def test_the_context_limits_come_from_the_context():
    result = run_stage(
        FakeAcquirer(replies()), limits=Limits(max_context_vars=1, stage4_votes=1)
    )
    snap = result.snapshot
    assert all(len(t.columns) == 1 for t in snap.context_tables)
    assert snap.context_tables and snap.ucas


def test_a_resumed_run_does_not_ask_again():
    first = run_stage(FakeAcquirer(replies())).snapshot
    acquirer = FakeAcquirer({})
    result = asyncio.run(
        run_pipeline(first, acquirer, budgets(), Limits(stage4_votes=1), None, (STAGE,))
    )
    assert acquirer.requests == [] and result.snapshot == first
    assert json.loads(result.snapshot.model_dump_json())
