"""Tests for a correction answer replacing the judgements it corrects.

A judging question that the contradiction check reopens is answered again, and
the new answer is the one that stands: the judgements of the answer before, the
unsafe control actions derived from them and the findings that read them stay as
history. The same holds for the assessment of what the controller knows. Another
question of the same action, or of another pair, keeps what it made. The answers
go through the engine (`answered`), never by hand.
"""

from answer_helpers import answered, question_of, region
from rerun_helpers import checked, due, open_findings, statuses

from asago_stpa.logic.current import (
    current_function_judgements,
    current_region_judgements,
    current_ucas,
)
from asago_stpa.method.registry import by_name
from asago_stpa.model.snapshot import get, with_added

JUDGE = "judge_providing"
JUDGE_OMITTING = "judge_not_providing"
JUDGE_NEED = "judge_function_need"
CONTRADICTIONS = "check_contradictory_judgements"
CONFLICTS = "check_control_conflicts"
DERIVE = "derive_ucas"
RENDER = "render_ucas_and_constraints"

CONTRADICTORY = "uca.contradictory_judgements"
FUNCTIONAL_CONFLICT = "uca.functional_conflict"

# Every row where `X-1` is revoked is judged both hazardous and excluded.
CLASH = [region("hazardous", ["revoked"]), region("excluded", ["revoked"])]
# The two regions no longer overlap.
FIXED = [region("hazardous", ["revoked"]), region("excluded", ["delegated"])]


def _clashed(snap):
    """`snap` after the judgements `RJ-1` and `RJ-2` of one answer clashed and the
    check reopened the question."""
    return checked(answered(snap, JUDGE, "CA-1", regions=CLASH), CONTRADICTIONS)


def _corrected(snap):
    """`snap` after the correction answer gave `RJ-3` and `RJ-4`."""
    return answered(_clashed(snap), JUDGE, "CA-1", regions=FIXED)


def _keys(name, snap):
    return [subject.key for subject in by_name(name).enumerate(snap)]


def _ids(records):
    return [record.id for record in records]


# The judgements of the answer that corrects.


def test_a_contradiction_reopens_the_question_once_for_each_answer(
    pay_snapshot_tabled,
):
    snap = _clashed(pay_snapshot_tabled)
    row = question_of(snap, JUDGE, "CA-1")
    assert (row.status, row.attempts) == ("open", 1)


def test_a_correction_answer_replaces_the_judgements_it_corrects(pay_snapshot_tabled):
    snap = _corrected(pay_snapshot_tabled)
    assert _ids(snap.region_judgements) == ["RJ-1", "RJ-2", "RJ-3", "RJ-4"]
    assert _ids(current_region_judgements(snap)) == ["RJ-3", "RJ-4"]


def test_the_contradiction_finding_goes_stale_with_the_correction(pay_snapshot_tabled):
    snap = _clashed(pay_snapshot_tabled)
    (held,) = open_findings(snap, CONTRADICTORY)
    after = answered(snap, JUDGE, "CA-1", regions=FIXED)
    assert statuses(after)[held.id] == "stale"
    assert due(after, CONTRADICTIONS) == ("CA-1",)


def test_the_check_after_the_correction_finds_no_contradiction(pay_snapshot_tabled):
    snap = checked(_corrected(pay_snapshot_tabled), CONTRADICTIONS)
    assert open_findings(snap, CONTRADICTORY) == ()
    assert question_of(snap, JUDGE, "CA-1").status == "answered"
    assert due(snap, CONTRADICTIONS) == ()


def test_the_derivation_after_the_correction_reads_the_new_judgements_only(
    pay_snapshot_tabled,
):
    snap = checked(_corrected(pay_snapshot_tabled), DERIVE)
    assert [u.from_judgements for u in current_ucas(snap)] == [("RJ-3",)]


def test_a_correction_that_still_clashes_stales_the_finding_and_gives_a_new_one(
    pay_snapshot_tabled,
):
    snap = _clashed(pay_snapshot_tabled)
    (before,) = open_findings(snap, CONTRADICTORY)
    again = checked(answered(snap, JUDGE, "CA-1", regions=CLASH), CONTRADICTIONS)
    (held,) = open_findings(again, CONTRADICTORY)
    assert held.id != before.id
    assert statuses(again)[before.id] == "stale"


# What the answer before gave.


def _overlapping(snap):
    """`snap` after one answer judged providing hazardous where `X-1` is revoked or
    delegated and excluded where it is delegated, the check found the contradiction
    and `UCA-1` was derived from `RJ-1`, the one cell it leaves."""
    wide = [
        region("hazardous", ["revoked", "delegated"]),
        region("excluded", ["delegated"]),
    ]
    return checked(
        checked(answered(snap, JUDGE, "CA-1", regions=wide), CONTRADICTIONS), DERIVE
    )


def test_an_unsafe_control_action_the_answer_before_gave_is_history(
    pay_snapshot_tabled,
):
    snap = _overlapping(pay_snapshot_tabled)
    assert [u.id for u in current_ucas(snap)] == ["UCA-1"]
    assert _keys(RENDER, snap) == ["UCA-1"]
    after = answered(snap, JUDGE, "CA-1", regions=FIXED)
    assert [u.id for u in after.ucas] == ["UCA-1"]
    assert current_ucas(after) == ()
    assert _keys(RENDER, after) == []


# The judgements of another question.


def test_a_correction_leaves_the_judgements_of_another_judging_action(
    pay_snapshot_tabled,
):
    omitted = [region("hazardous", ["revoked"], ("V-5",))]
    snap = answered(pay_snapshot_tabled, JUDGE_OMITTING, "CA-1", regions=omitted)
    after = _corrected(snap)
    assert _ids(after.region_judgements) == ["RJ-1", "RJ-2", "RJ-3", "RJ-4", "RJ-5"]
    assert _ids(current_region_judgements(after)) == ["RJ-1", "RJ-4", "RJ-5"]
    assert get(after, "RJ-1").type == "not_provided"


# The function judgements of one question.


def _needed(function, verdict, values):
    """A reply that judges whether `function` needs the action where `X-1` takes
    `values`."""
    return [
        {
            "verdict": verdict,
            "context": [{"var": "X-1", "values": values}],
            "functions": [function],
            "rationale": "Judged for the test.",
        }
    ]


def _with_second_function(snap):
    return with_added(snap, get(snap, "F-1").model_copy(update={"id": "F-2", "rev": 0}))


def test_a_new_need_answer_replaces_the_function_judgements_it_corrects(
    pay_snapshot_tabled,
):
    snap = _with_second_function(pay_snapshot_tabled)
    snap = answered(
        snap, JUDGE_NEED, "CA-1+F-1", regions=_needed("F-1", "needed", ["revoked"])
    )
    snap = answered(
        snap, JUDGE_NEED, "CA-1+F-2", regions=_needed("F-2", "needed", ["revoked"])
    )
    after = answered(
        snap, JUDGE_NEED, "CA-1+F-1", regions=_needed("F-1", "not_needed", ["revoked"])
    )
    assert _ids(after.function_judgements) == ["FJ-1", "FJ-2", "FJ-3"]
    assert _ids(current_function_judgements(after)) == ["FJ-2", "FJ-3"]


def test_a_new_need_answer_stales_the_conflict_the_answer_before_made(
    pay_snapshot_tabled,
):
    hazard = answered(
        pay_snapshot_tabled, JUDGE, "CA-1", regions=[region("hazardous", ["revoked"])]
    )
    needing = answered(
        hazard, JUDGE_NEED, "CA-1+F-1", regions=_needed("F-1", "needed", ["revoked"])
    )
    snap = checked(needing, CONFLICTS)
    held = open_findings(snap, FUNCTIONAL_CONFLICT)
    assert held
    after = answered(
        snap, JUDGE_NEED, "CA-1+F-1", regions=_needed("F-1", "not_needed", ["revoked"])
    )
    assert {statuses(after)[f.id] for f in held} == {"stale"}
    assert open_findings(checked(after, CONFLICTS), FUNCTIONAL_CONFLICT) == ()
