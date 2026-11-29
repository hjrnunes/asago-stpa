"""Tests that a run leaves out a finding the snapshot already holds.

A finding is held when the snapshot has an open or an accepted finding of the same
rule, subjects and message. A stale or a resolved finding is not held: its cause
is still there, so the run reports it again.
"""

import pytest
from ledger import ledger_helpers as h
from rerun_helpers import checked, standing

from asago_stpa.core import apply, run_deterministic
from asago_stpa.delta import CandidateDelta, NewRecord
from asago_stpa.model.purpose import RiskDisposition
from asago_stpa.model.snapshot import Snapshot, get, with_replaced

STRUCTURE = "check_structure"
DANGLING = "structure.dangling_reference"
UNALLOCATED = "structure.responsibility_unallocated"
CAPPED = "structure.cap_reached"


def _held() -> Snapshot:
    """`V-1` names a loss no table holds and two responsibilities have no
    allocation; checked, the snapshot holds three open findings."""
    snap = h.bundle()
    holder = get(snap, "V-1")
    changed = holder.model_copy(update={"rev": holder.rev + 1, "losses": ("L-999",)})
    return checked(with_replaced(snap, changed), STRUCTURE)


def _as(snap: Snapshot, status: str, rule: str | None = None) -> Snapshot:
    """`snap` with every finding, or each of `rule`, set to `status`."""
    return snap.model_copy(
        update={
            "findings": tuple(
                f.model_copy(update={"status": status}) if rule in (None, f.rule) else f
                for f in snap.findings
            )
        }
    )


def _disposition_added(snap: Snapshot) -> CandidateDelta:
    """The delta that adds a disposition, which no finding of the check reads but
    the check does."""
    record = RiskDisposition(
        id="n1", risk="R2", status="expressed", losses=(), reason="Checked."
    )
    return CandidateDelta(
        base_rev=snap.rev, new=(NewRecord(handle="n1", record=record),)
    )


def _found(snap: Snapshot) -> CandidateDelta:
    """The delta of running the check on every subject, due or not."""
    return run_deterministic(snap, h.item(snap, STRUCTURE))


def _differing(snap: Snapshot, field: str, value: object) -> Snapshot:
    """`snap` with `field` of its dangling finding set to `value`."""
    return snap.model_copy(
        update={
            "findings": tuple(
                f.model_copy(update={field: value}) if f.rule == DANGLING else f
                for f in snap.findings
            )
        }
    )


@pytest.mark.parametrize("status", ["open", "accepted"])
def test_a_finding_that_is_open_or_accepted_is_not_found_again(status):
    assert _found(_as(_held(), status)).findings == ()


@pytest.mark.parametrize("status", ["stale", "resolved"])
def test_a_finding_that_is_stale_or_resolved_is_found_again(status):
    found = _found(_as(_held(), status)).findings
    assert [(f.rule, f.status) for f in found] == [
        (DANGLING, "open"),
        (UNALLOCATED, "open"),
        (UNALLOCATED, "open"),
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("rule", CAPPED),
        ("subjects", ("E-1",)),
        (
            "message",
            (
                "V-1.losses[] names L-998, which does not resolve; "
                "L-998 is not held, and losses[] takes loss ids"
            ),
        ),
    ],
)
def test_a_finding_that_differs_in_rule_subjects_or_message_is_found_again(
    field, value
):
    found = _found(_differing(_held(), field, value)).findings
    assert [(f.rule, f.subjects) for f in found] == [(DANGLING, ("V-1",))]


def test_a_stale_finding_is_reported_once_as_a_fresh_open_finding_by_the_next_run():
    snap = _as(_held(), "stale")
    again = checked(apply(snap, _disposition_added(snap)), STRUCTURE)
    assert [f.status for f in again.findings] == ["stale"] * 3 + ["open"] * 3
    assert len(standing(again)) == len(set(standing(again))) == 3


def test_a_run_that_found_only_held_findings_records_no_output():
    delta = _found(_held())
    (run,) = delta.runs
    assert delta.findings == ()
    assert (run.outcome, run.outputs, run.findings) == ("no_output", (), ())


def test_a_run_lists_the_findings_it_reports_and_no_held_one():
    snap = _as(_held(), "stale", DANGLING)
    delta = _found(snap)
    (run,) = delta.runs
    (found,) = delta.findings
    assert found.rule == DANGLING
    assert (run.outcome, run.outputs, run.findings) == (
        "produced",
        (),
        (found.id,),
    )


def test_an_accepted_finding_stays_accepted_when_its_check_runs_again():
    snap = _as(_held(), "accepted", DANGLING)
    again = checked(apply(snap, _disposition_added(snap)), STRUCTURE)
    assert [(f.rule, f.status) for f in again.findings] == [
        (DANGLING, "accepted"),
        (UNALLOCATED, "open"),
        (UNALLOCATED, "open"),
    ]
