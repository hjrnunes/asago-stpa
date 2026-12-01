"""Tests of the live snapshot: the records that a later answer superseded.

A record that cites an answer that a later answer to the same question replaced is
superseded, and a view and the subjects of an action read the snapshot without it.
The records are written by hand: an answer names its question, and a record names
the answers it cites in its provenance.
"""

from logic_helpers import (
    answer_record,
    belief,
    control_flow,
    deps_v,
    finding_record,
    key,
    ref,
    snap_with,
    variable,
)

from asago_stpa.logic.current import (
    current_control_flows,
    dead_ids,
    history_answers,
    live_snapshot,
)
from asago_stpa.model.base import ProvenanceRef, Record
from asago_stpa.model.ledger import DeterministicRun, QuestionDeps
from asago_stpa.model.snapshot import Snapshot, with_added

ASKED = key("identify_vulnerability_variables", "V-1", "")
OTHER = key("identify_vulnerability_variables", "V-5", "")


def _by(item: Record, *refs: ProvenanceRef) -> Record:
    return item.model_copy(update={"derived_from": refs})


def _answered(payments_input, *records: Record) -> Snapshot:
    """`ANS-1` is replaced by `ANS-2` for `ASKED`; `ANS-3` is the only answer to
    `OTHER`. `records` come after them."""
    answers = (
        answer_record("ANS-1", ASKED, deps_v(1)),
        answer_record("ANS-2", ASKED, deps_v(1)),
        answer_record("ANS-3", OTHER, deps_v(1)),
    )
    return snap_with(payments_input, *answers, *records)


def _run(run_id: str) -> DeterministicRun:
    return DeterministicRun(
        id=run_id,
        action="derive_ucas",
        subject="CA-1",
        deps=QuestionDeps(),
        input_digest="digest",
        outcome="produced",
        outputs=(),
        findings=(),
    )


def _ids(records) -> list[str]:
    return [record.id for record in records]


def test_a_record_of_a_history_answer_is_dead(payments_input):
    snap = _answered(
        payments_input, _by(variable("X-1", "system"), ref("answer", "ANS-1"))
    )
    assert history_answers(snap) == {"ANS-1"}
    assert dead_ids(snap) == {"X-1"}
    assert _ids(live_snapshot(snap).variables) == []


def test_a_record_of_the_current_answer_of_its_question_stands(payments_input):
    held = (
        _by(variable("X-1", "system"), ref("answer", "ANS-2")),
        _by(variable("X-2", "system"), ref("answer", "ANS-3")),
    )
    snap = _answered(payments_input, *held)
    assert dead_ids(snap) == frozenset()
    assert live_snapshot(snap) is snap


def test_a_snapshot_without_history_is_its_own_live_snapshot(payments_input):
    snap = snap_with(payments_input, answer_record("ANS-1", ASKED, deps_v(1)))
    assert dead_ids(snap) == frozenset()
    assert live_snapshot(snap) is snap


def test_one_history_answer_among_the_references_of_a_record_kills_it(payments_input):
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system"), ref("answer", "ANS-2"), ref("answer", "ANS-1")),
        _by(variable("X-2", "system"), ref("answer", "ANS-1"), ref("answer", "ANS-3")),
    )
    assert dead_ids(snap) == {"X-1", "X-2"}


def test_a_record_that_cites_no_answer_stands(payments_input):
    snap = _answered(
        payments_input,
        variable("X-1", "system"),
        _by(variable("X-2", "system"), ref("answer", "ANS-99")),
    )
    assert dead_ids(snap) == frozenset()


def test_only_an_answer_reference_makes_a_record_dead(payments_input):
    # The ids that name a history answer in a reference of another kind name
    # something else: the reference of a record, a claim or a run is no answer.
    held = tuple(
        _by(variable(f"X-{n}", "system"), ref(kind, "ANS-1"))
        for n, kind in enumerate(
            ("record", "claim", "input", "deterministic", "resolution"), 1
        )
    )
    snap = _answered(payments_input, *held)
    assert history_answers(snap) == {"ANS-1"}
    assert dead_ids(snap) == frozenset()


def test_the_live_snapshot_leaves_out_the_dead_records_of_every_table(payments_input):
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system"), ref("answer", "ANS-1")),
        variable("X-2", "system"),
        _by(belief("B-1", "R-1", ["X-2"]), ref("answer", "ANS-1")),
        _by(belief("B-2", "R-1", ["X-2"]), ref("answer", "ANS-3")),
    )
    live = live_snapshot(snap)
    assert _ids(live.variables) == ["X-2"]
    assert _ids(live.beliefs) == ["B-2"]
    assert _ids(snap.variables) == ["X-1", "X-2"]


def test_the_ledger_the_runs_and_the_findings_stay_as_they_are(payments_input):
    cited = (ref("answer", "ANS-1"),)
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system"), *cited),
        _by(_run("DR-1"), *cited),
        _by(finding_record("FND-1"), *cited),
    )
    live = live_snapshot(snap)
    assert live.variables == ()
    assert _ids(live.deterministic_runs) == ["DR-1"]
    assert _ids(live.findings) == ["FND-1"]
    assert live.answers == snap.answers
    assert live.questions == snap.questions
    assert live.input == snap.input


def test_the_record_of_a_run_that_a_later_run_replaced_stands(payments_input):
    snap = with_added(
        _answered(payments_input),
        _run("DR-1"),
        _run("DR-2"),
        _by(variable("X-1", "system"), ref("deterministic", "DR-1")),
    )
    assert _ids(live_snapshot(snap).variables) == ["X-1"]


def test_the_tables_without_a_dead_record_are_the_ones_of_the_snapshot(payments_input):
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system"), ref("answer", "ANS-1")),
        belief("B-1", "R-1", ["X-2"]),
    )
    live = live_snapshot(snap)
    assert live.beliefs is snap.beliefs
    assert live.variables is not snap.variables


def test_a_dead_record_that_a_record_which_stands_names_stays(payments_input):
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system"), ref("answer", "ANS-1")),
        belief("B-1", "R-1", ["X-1"]),
    )
    assert dead_ids(snap) == frozenset()
    assert live_snapshot(snap) is snap


def test_a_dead_record_stays_with_the_dead_records_that_it_names(payments_input):
    held = ref("answer", "ANS-1")
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system", ["X-2"]), held),
        _by(variable("X-2", "system", ["X-3"]), held),
        _by(variable("X-3", "system"), held),
        _by(variable("X-4", "system"), held),
        belief("B-1", "R-1", ["X-1"]),
    )
    assert dead_ids(snap) == {"X-4"}


def test_dead_records_that_only_dead_records_name_are_dead(payments_input):
    held = ref("answer", "ANS-1")
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system", ["X-2"]), held),
        _by(variable("X-2", "system"), held),
    )
    assert dead_ids(snap) == {"X-1", "X-2"}


def test_a_finding_that_names_a_dead_record_keeps_it(payments_input):
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system"), ref("answer", "ANS-1")),
        finding_record("FND-1").model_copy(update={"subjects": ("X-1",)}),
    )
    assert dead_ids(snap) == frozenset()


def test_a_snapshot_read_again_gives_an_equal_live_snapshot(payments_input):
    snap = _answered(
        payments_input, _by(variable("X-1", "system"), ref("answer", "ANS-1"))
    )
    before = snap.model_copy()
    assert live_snapshot(snap) == live_snapshot(snap)
    assert snap == before


def test_the_live_snapshot_follows_the_snapshot_that_is_read(payments_input):
    spent = _answered(
        payments_input, _by(variable("X-1", "system"), ref("answer", "ANS-1"))
    )
    stands = _answered(payments_input, variable("X-1", "system"))
    assert live_snapshot(spent).variables == ()
    assert _ids(live_snapshot(stands).variables) == ["X-1"]
    assert live_snapshot(spent).variables == ()


def test_a_dead_variable_that_a_variable_which_stands_is_part_of_stays(
    payments_input,
):
    held = ref("answer", "ANS-1")
    snap = _answered(
        payments_input,
        variable("X-1", "system"),
        _by(variable("X-2", "system", ["X-1"]), held),
        _by(variable("X-3", "system", ["X-2"]), held),
        _by(variable("X-4", "system"), held),
    )
    assert dead_ids(snap) == {"X-4"}


def test_a_replaced_parent_stays_through_the_parts_of_its_parts(payments_input):
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system", ["X-2"]), ref("answer", "ANS-1")),
        _by(variable("X-2", "system", ["X-3"]), ref("answer", "ANS-1")),
        _by(variable("X-3", "system"), ref("answer", "ANS-3")),
    )
    assert dead_ids(snap) == frozenset()


def test_a_replaced_parent_whose_parts_are_replaced_too_is_dead(payments_input):
    held = ref("answer", "ANS-1")
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system", ["X-2"]), held),
        _by(variable("X-2", "system"), held),
        _by(variable("X-3", "system"), ref("answer", "ANS-3")),
    )
    assert dead_ids(snap) == {"X-1", "X-2"}


def test_a_chain_of_replaced_parents_stays_down_to_the_last_part(payments_input):
    held = ref("answer", "ANS-1")
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system", ["X-2"]), held),
        _by(variable("X-2", "system", ["X-3"]), held),
        _by(variable("X-3", "system", ["X-4"]), held),
        _by(variable("X-4", "system"), ref("answer", "ANS-3")),
    )
    assert dead_ids(snap) == frozenset()


def test_the_parts_of_a_replaced_parent_stay_with_it_when_a_part_of_theirs_stands(
    payments_input,
):
    held = ref("answer", "ANS-1")
    snap = _answered(
        payments_input,
        _by(variable("X-1", "system", ["X-2", "X-3"]), held),
        _by(variable("X-2", "system", ["X-4"]), held),
        _by(variable("X-3", "system"), held),
        _by(variable("X-4", "system"), ref("answer", "ANS-3")),
    )
    assert dead_ids(snap) == frozenset()


def test_a_control_flow_of_a_replaced_answer_is_no_current_flow(payments_input):
    snap = _answered(
        payments_input,
        _by(control_flow("CF-1", "CA-1", "E-1"), ref("answer", "ANS-1")),
        _by(control_flow("CF-2", "CA-1", "E-2"), ref("answer", "ANS-2")),
        control_flow("CF-3", "CA-1", "E-3"),
    )
    assert _ids(current_control_flows(snap)) == ["CF-2", "CF-3"]
