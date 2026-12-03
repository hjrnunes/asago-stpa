"""Tests for what stands in a snapshot when a new answer replaces an earlier one.

An answer to a question does not edit the records the answer before it made: the
judgements and assessments stay in the snapshot as history. The latest answer of
a question defines what stands. The records are written by hand: a judgement
cites its answer in its provenance, and an answer names the question it answers.
"""

from history_helpers import requirement
from logic_helpers import (
    answer_record,
    conflict_citing,
    conflict_run,
    deps_v,
    key,
    needs,
    plain_table,
    ref,
    region,
    snap_with,
    uca,
)

from asago_stpa.logic.current import (
    current_assessments,
    current_conflicts,
    current_function_judgements,
    current_region_judgements,
    current_requirements,
    current_scenarios,
    current_ucas,
    judgements_on,
    made_by,
    needs_on,
)
from asago_stpa.model.scenarios import LossScenario
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.ucas import ContextKnowledgeAssessment

PROVIDING = key("judge_providing", "CA-1", "")
OMITTING = key("judge_not_providing", "CA-1", "")
NEED_ONE = key("judge_function_need", "CA-1+F-1", "")
NEED_TWO = key("judge_function_need", "CA-1+F-2", "")
KNOWLEDGE_ONE = key("assess_context_knowledge", "UCA-1+X-1", "")
KNOWLEDGE_TWO = key("assess_context_knowledge", "UCA-1+X-2", "")
ASSEMBLING = key("assemble_scenarios", "UCA-1", "")
ASSEMBLING_OTHER = key("assemble_scenarios", "UCA-2", "")


def _ids(records) -> list[str]:
    return [record.id for record in records]


def _by(item, *answers: str, records: tuple[str, ...] = ()):
    """The record as the answers made it, with the records it read."""
    refs = (
        *(ref("answer", answer) for answer in answers),
        *(ref("record", target) for target in records),
    )
    return item.model_copy(update={"derived_from": refs})


def _assessment(assessment_id: str, variable: str) -> ContextKnowledgeAssessment:
    return ContextKnowledgeAssessment(
        id=assessment_id,
        uca="UCA-1",
        variable=variable,
        beliefs=(),
        flows=(),
        verdict="inadequate",
        reason="Judged for the test.",
    )


def _asked(payments_input) -> Snapshot:
    """Nine answers, in order, and what they made on the table `CT-1`.

    `ANS-3` is the newest answer to the providing question, so `ANS-1` and what it
    made is history; `ANS-5` replaces `ANS-4` for the need of `F-1`, and `ANS-8`
    replaces `ANS-7` for the assessment of `X-1`. `ANS-2`, `ANS-6` and `ANS-9` are
    the only answers of their questions.
    """
    asked = (
        ("ANS-1", PROVIDING),
        ("ANS-2", OMITTING),
        ("ANS-3", PROVIDING),
        ("ANS-4", NEED_ONE),
        ("ANS-5", NEED_ONE),
        ("ANS-6", NEED_TWO),
        ("ANS-7", KNOWLEDGE_ONE),
        ("ANS-8", KNOWLEDGE_ONE),
        ("ANS-9", KNOWLEDGE_TWO),
    )
    answers = tuple(answer_record(n, question, deps_v(1)) for n, question in asked)

    def judged(rid, *answers_, **fields):
        return _by(
            region("hazardous", {"X-1": ["no"]}, ("V-1",), rid=rid), *answers_, **fields
        )

    regions = (
        judged("RJ-1", "ANS-1"),
        judged("RJ-2", "ANS-2"),
        judged("RJ-3", "ANS-3"),
        judged("RJ-4"),
        judged("RJ-5", "ANS-99"),
        judged("RJ-6", records=("ANS-1",)),
        judged("RJ-7", "ANS-1", "ANS-3"),
    )
    functions = (
        _by(needs({"X-1": ["no"]}, fid="FJ-1"), "ANS-4"),
        _by(needs({"X-1": ["no"]}, fid="FJ-2"), "ANS-5"),
        _by(needs({"X-1": ["no"]}, fid="FJ-3"), "ANS-6"),
    )
    assessments = (
        _by(_assessment("CKA-1", "X-1"), "ANS-7"),
        _by(_assessment("CKA-2", "X-1"), "ANS-8"),
        _by(_assessment("CKA-3", "X-2"), "ANS-9"),
        _assessment("CKA-4", "X-3"),
    )
    return snap_with(
        payments_input,
        plain_table("CT-1"),
        *answers,
        *regions,
        *functions,
        *assessments,
    )


# The judgements that stand.


def test_a_region_judgement_stands_unless_a_later_answer_replaced_its_answer(
    payments_input,
):
    snap = _asked(payments_input)
    assert _ids(current_region_judgements(snap)) == [
        "RJ-2",
        "RJ-3",
        "RJ-4",
        "RJ-5",
        "RJ-6",
    ]


def test_a_function_judgement_stands_unless_a_later_answer_replaced_its_answer(
    payments_input,
):
    snap = _asked(payments_input)
    assert _ids(current_function_judgements(snap)) == ["FJ-2", "FJ-3"]


def test_a_judgement_that_cites_the_answer_before_and_the_latest_does_not_stand(
    payments_input,
):
    assert "RJ-7" not in _ids(current_region_judgements(_asked(payments_input)))


def test_a_record_that_bears_the_id_of_an_answer_is_no_answer(payments_input):
    assert "RJ-6" in _ids(current_region_judgements(_asked(payments_input)))


def test_the_judgements_of_a_table_are_those_of_it_that_stand(payments_input):
    snap = _asked(payments_input)
    (table,) = snap.context_tables
    assert _ids(judgements_on(snap, table)) == ["RJ-2", "RJ-3", "RJ-4", "RJ-5", "RJ-6"]
    assert _ids(needs_on(snap, table)) == ["FJ-2", "FJ-3"]


def test_a_judgement_of_the_latest_answer_does_not_stand_on_a_replaced_table(
    payments_input,
):
    snap = with_added(_asked(payments_input), plain_table("CT-2"))
    assert current_region_judgements(snap) == ()
    assert current_function_judgements(snap) == ()


# The assessments that stand.


def test_an_assessment_stands_unless_a_later_answer_replaced_its_answer(
    payments_input,
):
    snap = _asked(payments_input)
    assert _ids(current_assessments(snap)) == ["CKA-2", "CKA-3", "CKA-4"]


# The records the answers of a question made.


def test_the_records_of_a_question_are_those_that_cite_any_answer_to_it(
    payments_input,
):
    snap = _asked(payments_input)
    assert _ids(made_by(snap, PROVIDING)) == ["RJ-1", "RJ-3", "RJ-7"]
    assert _ids(made_by(snap, OMITTING)) == ["RJ-2"]
    assert _ids(made_by(snap, NEED_ONE)) == ["FJ-1", "FJ-2"]
    assert _ids(made_by(snap, NEED_TWO)) == ["FJ-3"]
    assert _ids(made_by(snap, KNOWLEDGE_ONE)) == ["CKA-1", "CKA-2"]
    assert _ids(made_by(snap, KNOWLEDGE_TWO)) == ["CKA-3"]


def test_a_question_nothing_answered_made_no_record(payments_input):
    snap = _asked(payments_input)
    assert made_by(snap, key("judge_timing", "CA-1", "")) == ()


# The unsafe control actions and conflicts that rest on them.


def test_an_unsafe_control_action_of_a_replaced_answer_does_not_stand(payments_input):
    snap = _asked(payments_input).model_copy(
        update={
            "ucas": (
                uca("provided", id="UCA-1", from_judgements=("RJ-1",)),
                uca("provided", id="UCA-2", from_judgements=("RJ-3",)),
                uca("provided", id="UCA-3", from_judgements=("FJ-1",)),
                uca("provided", id="UCA-4", from_judgements=("FJ-2",)),
            )
        }
    )
    assert _ids(current_ucas(snap)) == ["UCA-2", "UCA-4"]


def test_a_conflict_a_run_found_on_a_replaced_answer_does_not_stand(payments_input):
    snap = _asked(payments_input).model_copy(
        update={
            "deterministic_runs": (
                conflict_run("DR-1", "RJ-1", "CT-1"),
                conflict_run("DR-2", "RJ-3", "CT-1"),
            ),
            "control_conflicts": (
                conflict_citing("CTC-1", ("deterministic", "DR-1")),
                conflict_citing("CTC-2", ("deterministic", "DR-2")),
            ),
        }
    )
    assert _ids(current_conflicts(snap)) == ["CTC-2"]


# The loss scenarios that stand.


def _scenario(scenario_id: str, *answers: str) -> LossScenario:
    """A scenario of the seed `SD-1` that the answers made."""
    scenario = LossScenario(
        id=scenario_id,
        seeds=("SD-1",),
        vulnerabilities=("V-1",),
        requires=(),
        alternatives=(),
        timing=None,
        environment_preconditions=(),
        unverified_assumptions=(),
        mode="failure",
        status="refined",
        reason=None,
    )
    return _by(scenario, *answers)


def _assembled(payments_input) -> Snapshot:
    """`ANS-2` is the newest answer that assembles the scenarios of `UCA-1`, so
    `ANS-1` and what it made is history; `ANS-3` is the only answer that
    assembles those of `UCA-2`. `LS-1` and `LS-6` come from `ANS-1`, `LS-2` from
    `ANS-2`, `LS-3` from `ANS-3`, `LS-4` cites no answer and `LS-5` an answer the
    snapshot lacks. `REQ-1` covers `LS-1` and `REQ-2` covers `LS-2`."""
    asked = (
        ("ANS-1", ASSEMBLING),
        ("ANS-2", ASSEMBLING),
        ("ANS-3", ASSEMBLING_OTHER),
    )
    answers = tuple(answer_record(n, question, deps_v(1)) for n, question in asked)
    scenarios = (
        _scenario("LS-1", "ANS-1"),
        _scenario("LS-2", "ANS-2"),
        _scenario("LS-3", "ANS-3"),
        _scenario("LS-4"),
        _scenario("LS-5", "ANS-99"),
        _scenario("LS-6", "ANS-1"),
    )
    covering = (requirement("REQ-1", "LS-1"), requirement("REQ-2", "LS-2"))
    return snap_with(payments_input, *answers, *scenarios, *covering)


def test_a_loss_scenario_stands_unless_a_later_answer_replaced_its_answer(
    payments_input,
):
    snap = _assembled(payments_input)
    assert _ids(current_scenarios(snap)) == ["LS-2", "LS-3", "LS-4", "LS-5"]


def test_a_requirement_of_a_scenario_that_a_later_answer_replaced_is_history(
    payments_input,
):
    snap = _assembled(payments_input)
    assert _ids(current_requirements(snap)) == ["REQ-2"]
