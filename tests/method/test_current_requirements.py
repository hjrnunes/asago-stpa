"""Tests that the requirement step reads the loss scenarios and requirements that
stand.

A new table of an action makes its unsafe control actions history, and so the seeds,
loss scenarios and requirements that rest on them. The question about the
observability of a requirement, the one trace of the requirements and the
derivation of the requirements of an unsafe control action read what stands. A
finding that reads a requirement goes stale with it. The first tests hold the chain
by hand, with a loss scenario that joins a seed that stands and one in history; the
last ones take the table, the run and the findings from the engine.
"""

from answer_helpers import answered
from contract.builders import payments_complete
from ledger import ledger_helpers as h
from logic.history_helpers import (
    judged,
    loss_scenario,
    replaced,
    requirement,
    with_second_chain,
)
from rerun_helpers import checked, statuses
from stale_helpers import linked

from asago_stpa.core import run_deterministic
from asago_stpa.logic.current import current_requirements, current_scenarios
from asago_stpa.logic.trace import trace_requirements
from asago_stpa.method.derive_requirements import (
    derive_subjects,
    observability_subjects,
    trace_subjects,
)
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.findings import Finding
from asago_stpa.model.snapshot import Snapshot, with_added

DERIVE = "derive_ucas"
SELECT = "select_context_variables"
TABLE = "build_context_table"
CHAIN = (
    DERIVE,
    "check_unassessed_cells",
    "check_control_conflicts",
    "render_ucas_and_constraints",
    "check_context_knowledge",
    "seed_scenarios",
)
READS = "FND-91"
UNRELATED = "FND-90"


def _before() -> Snapshot:
    """The complete payments snapshot with `UCA-1`, which rests on a judgement of
    the table `CT-1`, and `UCA-2`, which stands, with their loss scenarios and
    requirements. Each of `LS-4`, `LS-5` and `REQ-5` joins or covers the chain of
    one action and the chain of the other."""
    return judged(with_second_chain(payments_complete().snapshot))


def _after() -> Snapshot:
    """`_before` after the table `CT-2` of `CA-1` replaced `CT-1`."""
    return replaced(_before())


def _keys(subjects) -> list[str]:
    return [s.key for s in subjects]


def _read(subject) -> set[str]:
    """The ids of the records the subject reads."""
    return {record for record, _ in subject.deps.records}


def _numbered(prefix: str, *numbers: int) -> set[str]:
    return {f"{prefix}-{n}" for n in numbers}


# The question about the observability of a requirement.


def test_every_requirement_is_asked_about_while_the_unsafe_control_actions_stand():
    assert _keys(observability_subjects(_before())) == [f"REQ-{n}" for n in range(1, 6)]


def test_a_requirement_of_a_loss_scenario_in_history_is_not_asked_about():
    assert _keys(observability_subjects(_after())) == ["REQ-3"]


def test_the_question_about_a_requirement_that_stands_reads_its_scenarios():
    (subject,) = observability_subjects(_after())
    assert subject.subjects == ("REQ-3", "LS-4")
    assert {"REQ-3", "LS-4", "UCA-2"} <= _read(subject)


# The one trace of the requirements.


def test_the_trace_reads_every_requirement_and_the_chain_behind_it_while_it_stands():
    (subject,) = trace_subjects(_before())
    assert _read(subject) == {
        *_numbered("REQ", 1, 2, 3, 4, 5),
        *_numbered("LS", 1, 2, 3, 4, 5),
        *_numbered("SD", *range(1, 9)),
        *_numbered("UCA", 1, 2),
    }


def test_the_trace_reads_only_the_chain_that_stands():
    (subject,) = trace_subjects(_after())
    assert _read(subject) == {
        "REQ-3",
        "LS-4",
        *_numbered("SD", 5, 6, 7, 8),
        "UCA-2",
    }


# The derivation of the requirements of an unsafe control action.


def test_the_derivation_reads_the_scenarios_that_join_the_seeds_of_the_action():
    first, second = derive_subjects(_before())
    assert first.subjects == ("UCA-1", "LS-1", "LS-2", "LS-3", "LS-5")
    assert second.subjects == ("UCA-2", "LS-4", "LS-5")


def test_the_derivation_reads_no_scenario_that_joins_a_seed_in_history():
    (subject,) = derive_subjects(_after())
    assert subject.subjects == ("UCA-2", "LS-4")
    assert not {"LS-1", "LS-2", "LS-3", "LS-5"} & _read(subject)


# What the engine does with the requirements of a table before.


def _reselected(snap: Snapshot) -> Snapshot:
    """`snap` after the engine applied a second selection of `CA-1`, with the
    variables of the first, and built the table `CT-2` from it."""
    chosen = answered(snap, SELECT, "CA-1", selected=["X-1", "X-2", "X-4"], new=[])
    return checked(chosen, TABLE)


def _finding(finding_id: str, *reads: str) -> Finding:
    """An open finding that names and reads the records `reads` at revision 0. No
    rule reads a requirement yet, so the finding borrows a rule of the scenarios."""
    return Finding(
        id=finding_id,
        rule="scenarios.ungrounded",
        kind="document_error",
        severity="warning",
        subjects=reads,
        dependencies=QuestionDeps(records=tuple((item, 0) for item in reads)),
        status="open",
        message="the scenario names no source",
    )


def test_a_new_table_leaves_no_requirement_that_stands(pay_snapshot_requirements):
    snap = pay_snapshot_requirements
    assert _keys(observability_subjects(snap)) == ["REQ-1", "REQ-2"]
    after = _reselected(snap)
    assert [r.id for r in after.requirements] == ["REQ-1", "REQ-2"]
    assert current_scenarios(after) == ()
    assert current_requirements(after) == ()
    assert observability_subjects(after) == ()
    assert trace_requirements(after) == ()


def test_a_new_table_stales_the_findings_about_the_requirements_it_made_history(
    pay_snapshot_requirements,
):
    snap = with_added(
        pay_snapshot_requirements, _finding(READS, "REQ-1"), _finding(UNRELATED)
    )
    after = _reselected(snap)
    assert statuses(after)[READS] == "stale"
    assert statuses(after)[UNRELATED] == "open"


def _seeded(snap: Snapshot) -> Snapshot:
    """`snap` after the checks that derive the unsafe control actions and seed them."""
    for name in CHAIN:
        snap = checked(snap, name)
    return snap


def test_a_new_derivation_retires_the_requirements_of_the_actions_before(
    pay_snapshot_judged,
):
    snap = linked(_seeded(pay_snapshot_judged))
    held = with_added(snap, loss_scenario("LS-1", "SD-1"), requirement("REQ-1", "LS-1"))
    delta = run_deterministic(held, h.item(held, DERIVE))
    assert delta.change.retired == {
        "UCA-1",
        "UCA-2",
        *_numbered("SD", *range(1, 9)),
        "LS-1",
        "REQ-1",
    }
