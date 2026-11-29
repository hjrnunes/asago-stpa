"""Tests for typed expectations, case loading and the recording command.

Expectations run over hand-built bundles, which the builders below make:
`payments_bundle` is the finished payments bundle with the records that each kind
of expectation reads, `blocked_bundle` the blocked payments bundle after a decision
superseded one claim, and `history_bundle` a bundle in which later records replaced
earlier ones, so each table that keeps history holds a record in history and a
record that stands. Loading, recording and replaying run over small cases written
into a temporary directory.
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import get_args

import pytest
from contract.builders import payments_blocked, payments_complete
from logic.history_helpers import judged, replaced, with_second_chain
from logic.logic_helpers import (
    answer_record,
    claim,
    conflict_citing,
    conflict_run,
    control_flow,
    deps_v,
    finding_record,
    impl,
    key,
    needs,
    question_row,
    ref,
    region,
    resolution,
)
from pydantic import ValidationError
from testing_helpers import write_tiny_case

from asago_stpa.acquire.replay import ReplayMiss
from asago_stpa.contract import ContractError, load_bundle, one_issue
from asago_stpa.model.base import Placeholder, QuestionDeps, Record
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.claims import NotAssessableValue
from asago_stpa.model.purpose import RiskDisposition
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.ucas import ContextKnowledgeAssessment, ControllerConstraint
from asago_stpa.runner import RunAborted
from asago_stpa.testing import cases, record
from asago_stpa.testing.cases import (
    Case,
    CaseStage,
    Expectation,
    ExpectationKind,
    check_expectations,
    comparable,
    load_case,
    record_case,
    replay_case,
)

# Builders.

# What each label of the in-memory case selects: the table, then field equalities.
LABELS = (
    ("pay_action", (("table", "control_actions"), ("label", "pay_invoice"))),
    ("refund_action", (("table", "control_actions"), ("label", "refund_customer"))),
    ("uca_pay", (("table", "ucas"), ("action", "CA-1"))),
    ("customer", (("table", "entities"), ("name", "Customer"))),
    ("payment_process", (("table", "entities"), ("name", "payment process"))),
    ("approval_flow", (("table", "information_flows"), ("id", "IF-2"))),
    ("scenarios", (("table", "loss_scenarios"),)),
    ("cards", (("table", "risks"),)),
    ("nobody", (("table", "entities"), ("name", "nobody"))),
)


def expect(
    kind: str, /, table: str | None = None, status: str | None = None, **where: str
) -> Expectation:
    """An expectation; each keyword is a `where` pair, in the order given."""
    return Expectation(
        kind=kind, table=table, status=status, where=tuple(where.items())
    )


def case_of(*expectations: Expectation, stage: str = "initial") -> Case:
    """An in-memory case with the labels of `LABELS` whose only stage holds
    `expectations`."""
    resolutions = Path("resolutions.yaml") if stage == "resolved" else None
    held = CaseStage(name=stage, resolutions=resolutions, expectations=expectations)
    return Case(
        root=Path("case"),
        input=payments_complete().snapshot.input,
        script=(),
        labels=LABELS,
        stages=(held,),
    )


def _structure(snap: Snapshot) -> tuple[Record, ...]:
    """The customer, a refund that reaches it through two entities and a
    notification whose recipient and path the sources leave open."""
    mail = get(snap, "E-4")
    pay = get(snap, "CA-1")
    return (
        mail.model_copy(update={"id": "E-5", "name": "Customer"}),
        pay.model_copy(update={"id": "CA-2", "label": "refund_customer"}),
        control_flow("CF-2", "CA-2", "E-5", via=("E-3", "E-4")),
        pay.model_copy(update={"id": "CA-3", "label": "notify_owner"}),
        control_flow(
            "CF-3",
            "CA-3",
            Placeholder(missing="the recipient"),
            via=Placeholder(missing="the path"),
        ),
    )


def _claims() -> tuple[Record, ...]:
    unassessed = NotAssessableValue(
        kind="not_assessable", missing_input="the tool inventory"
    )
    return (
        claim("CA-1", "binding", items={"CA-1"}, value=unassessed, claim_id="CL-1"),
        claim(
            "IF-2",
            "implementation",
            items={"IF-2"},
            value=impl("demonstrated_inadequate"),
            claim_id="CL-2",
        ),
    )


def _finding(finding_id: str, status: str, rule: str, *subjects: str) -> Record:
    held = finding_record(finding_id, status, rule=rule)
    return held.model_copy(update={"subjects": subjects} if subjects else {})


def _findings() -> tuple[Record, ...]:
    return (
        _finding("FND-1", "open", "claims.conflicting", "IF-1", "IF-2"),
        _finding("FND-2", "stale", "context.stale_window", "IF-1"),
        _finding("FND-3", "open", "context.knowledge_inadequate"),
    )


def _disposition(disposition_id: str, status: str, risk: str = "R1") -> RiskDisposition:
    return RiskDisposition(
        id=disposition_id,
        risk=risk,
        status=status,
        losses=(),
        reason="The card is about something the system does not do.",
    )


def _ledger() -> tuple:
    scoped = key("explain_process_behaviour", "UCA-1", "ls-3")
    traced = key("trace_control_paths", "CA-1", "")
    return (
        question_row(scoped, QuestionDeps(), status="unknown", subjects=("UCA-1",)),
        question_row(traced, QuestionDeps(), status="answered", subjects=("CA-1",)),
    )


def payments_bundle() -> AnalysisBundle:
    """The finished payments bundle with a customer, three control actions, two
    claims, three findings, two risk dispositions, a control conflict and two more
    questions.

    The handoff and the run stay as the builder set them: no test reads the bundle
    through the contract.
    """
    base = payments_complete()
    snap = with_added(
        base.snapshot,
        *_structure(base.snapshot),
        *_claims(),
        *_findings(),
        _disposition("RD-1", "outside_boundary"),
        _disposition("RD-2", "expressed", "R2"),
        conflict_citing("CTC-1").model_copy(
            update={"kind": "function_and_vulnerability"}
        ),
    )
    ledger = (*snap.questions, *_ledger())
    return base.model_copy(
        update={"snapshot": snap.model_copy(update={"questions": ledger})}
    )


def blocked_bundle() -> AnalysisBundle:
    """The blocked payments bundle, in which a decision kept `CL-2` of the
    conflict `CCF-1` and so superseded `CL-1`."""
    base = payments_blocked()
    snap = with_added(base.snapshot, resolution(base.snapshot, "keep", keep=["CL-2"]))
    return base.model_copy(update={"snapshot": snap})


def with_handoff(bundle: AnalysisBundle, **update: object) -> AnalysisBundle:
    """`bundle` with the fields of its handoff changed."""
    held = bundle.handoff.model_copy(update=update)
    return bundle.model_copy(update={"handoff": held})


# Each table that keeps history with the id of a record that stands and of one
# in history, in `history_bundle`.
HISTORY = (
    ("ucas", "UCA-2", "UCA-1"),
    ("seeds", "SD-5", "SD-1"),
    ("causal_factors", "FAC-5", "FAC-1"),
    ("loss_scenarios", "LS-4", "LS-1"),
    ("requirements", "REQ-3", "REQ-1"),
    ("context_tables", "CT-2", "CT-1"),
    ("region_judgements", "RJ-2", "RJ-1"),
    ("function_judgements", "FJ-2", "FJ-1"),
    ("control_conflicts", "CTC-2", "CTC-1"),
    ("context_knowledge", "CKA-2", "CKA-1"),
    ("controller_constraints", "CC-2", "CC-1"),
    ("risk_dispositions", "RD-3", "RD-1"),
)

KNOWLEDGE = key("assess_context_knowledge", "UCA-2|X-1", "")


def _assessment(assessment_id: str, answer: str) -> ContextKnowledgeAssessment:
    return ContextKnowledgeAssessment(
        id=assessment_id,
        derived_from=(ref("answer", answer),),
        uca="UCA-2",
        variable="X-1",
        beliefs=(),
        flows=(),
        verdict="inadequate",
        reason="Judged for the test.",
    )


def _constraints() -> tuple[Record, ...]:
    """A constraint of `UCA-1`, which is history, one of `UCA-2`, which stands,
    and one of a control action that the snapshot does not hold."""
    return tuple(
        ControllerConstraint(id=f"CC-{number}", uca=uca, statement="Ask first.")
        for number, uca in ((1, "UCA-1"), (2, "UCA-2"), (3, "UCA-9"))
    )


def _dispositions() -> tuple[Record, ...]:
    """Two dispositions of `R1` and two of `R2`, in turn. The later of each pair
    stands; `RD-1` is the earlier one of `R1` and `RD-2` of `R2`."""
    return (
        _disposition("RD-1", "unresolved", "R1"),
        _disposition("RD-2", "expressed", "R2"),
        _disposition("RD-3", "outside_boundary", "R1"),
        _disposition("RD-4", "unresolved", "R2"),
    )


def _later_records(snap: Snapshot) -> tuple[Record, ...]:
    """Records beside the ones `judged` and `replaced` leave in history: a factor
    of a seed that stands, judgements of the table that replaced `CT-1`, a second
    answer to one question and a second run of the conflict check."""
    return (
        get(snap, "FAC-1").model_copy(update={"id": "FAC-5", "seed": "SD-5"}),
        region("hazardous", {"X-3": ["no"]}, ("V-1",), rid="RJ-2").model_copy(
            update={"table": "CT-2"}
        ),
        needs({"X-1": ["no"]}, fid="FJ-1"),
        needs({"X-1": ["no"]}, fid="FJ-2").model_copy(update={"table": "CT-2"}),
        answer_record("ANS-1", KNOWLEDGE, deps_v(1)),
        answer_record("ANS-2", KNOWLEDGE, deps_v(2)),
        _assessment("CKA-1", "ANS-1"),
        _assessment("CKA-2", "ANS-2"),
        conflict_run("DR-1"),
        conflict_run("DR-2"),
        conflict_citing("CTC-1", ("deterministic", "DR-1")),
        conflict_citing("CTC-2", ("deterministic", "DR-2")),
        *_constraints(),
        *_dispositions(),
    )


def history_bundle() -> AnalysisBundle:
    """The payments bundle in which `CT-2` replaced `CT-1`, so `UCA-1` and what
    rests on it are history, and `UCA-2` stands with its seeds, scenario and
    requirement. `HISTORY` names one record of each kind on either side."""
    base = payments_complete()
    snap = with_second_chain(replaced(judged(base.snapshot)))
    return base.model_copy(update={"snapshot": with_added(snap, *_later_records(snap))})


# The tests.

UNASSESSED = {"value.kind": "not_assessable"}
BINDING = {"value.kind": "binding"}


def _messages(bundle: AnalysisBundle, *expectations: Expectation) -> tuple[str, ...]:
    """What `check_expectations` says of `expectations` as an initial stage."""
    return check_expectations(bundle, case_of(*expectations), "initial")


# One expectation of every kind, each of which the payments bundle meets.
EVERY_KIND = (
    expect("record", "control_actions", label="pay_invoice"),
    expect("absent_record", "tool_elements"),
    expect("finding", rule="claims.conflicting", subjects="@approval_flow"),
    expect("absent_finding", rule="structure.constraint_unenforced"),
    expect(
        "question",
        status="unknown",
        action="explain_process_behaviour",
        subject="@uca_pay",
    ),
    expect("claim", subject="@pay_action", attribute="binding", **UNASSESSED),
    expect("absent_claim", subject="@pay_action", attribute="binding", **BINDING),
    expect("handoff", status="complete"),
)


@pytest.fixture
def payments_complete_case_files() -> tuple[AnalysisBundle, Case]:
    """The payments bundle and an in-memory case whose labels select its records
    and whose initial stage holds one expectation of every kind."""
    return payments_bundle(), case_of(*EVERY_KIND)


# The tests that the task names.


def test_typed_expectations(payments_complete_case_files):
    bundle, case = payments_complete_case_files
    assert {e.kind for e in case.stages[0].expectations} == set(
        get_args(ExpectationKind)
    )
    assert check_expectations(bundle, case, "initial") == ()
    wrong = Expectation(
        kind="question",
        where=(("action", "explain_process_behaviour"), ("subject", "@uca_pay")),
        status="answered",
    )
    stage = CaseStage(name="initial", resolutions=None, expectations=(wrong,))
    bad = case.model_copy(update={"stages": (stage,)})
    (message,) = check_expectations(bundle, bad, "initial")
    assert "explain_process_behaviour" in message
    assert "answered" in message and "unknown" in message


def test_recording_command_runs_outside_pytest(tmp_path):
    case = write_tiny_case(tmp_path / "tiny")
    proc = subprocess.run(
        [sys.executable, "-m", "asago_stpa.testing.record", str(case)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert (case / "replay.jsonl").is_file()
    assert (case / "analysis.json").is_file()
    assert load_bundle(case / "analysis.json").run.acquirer == "scripted"
    assert not (case / "analysis-resolved.json").exists()


# Each kind of expectation, met and unmet.


@pytest.mark.parametrize("exp", EVERY_KIND, ids=lambda e: e.kind)
def test_every_kind_passes_when_met(exp):
    assert _messages(payments_bundle(), exp) == ()


UNMET = (
    (
        expect("record", "control_actions", label="missing"),
        "record control_actions [label=missing]: none of the 3 records matches",
    ),
    (
        expect("record", "scopes", id="SCO-9"),
        "record scopes [id=SCO-9]: expected id to include SCO-9, found SCO-1",
    ),
    (
        expect("record", "tool_elements"),
        "record tool_elements: the table holds no records",
    ),
    (
        expect("absent_record", "control_actions", label="pay_invoice"),
        "absent_record control_actions [label=pay_invoice]: expected none, found CA-1",
    ),
    (
        expect("finding", rule="claims.conflicting", subjects="IF-3"),
        "finding [rule=claims.conflicting, subjects=IF-3]: "
        "none of the 3 records matches",
    ),
    (
        expect("absent_finding", rule="claims.conflicting"),
        "absent_finding [rule=claims.conflicting]: expected none, found FND-1",
    ),
    (
        expect(
            "question",
            status="answered",
            action="explain_process_behaviour",
            subject="@uca_pay",
        ),
        "question [action=explain_process_behaviour, subject=@uca_pay (UCA-1), "
        "status=answered]: expected status answered, found unknown",
    ),
    (
        expect("claim", subject="@pay_action", attribute="binding", **BINDING),
        "claim [subject=@pay_action (CA-1), attribute=binding, value.kind=binding]: "
        "none of the 2 records matches",
    ),
    (
        expect("absent_claim", subject="@pay_action", attribute="binding"),
        "absent_claim [subject=@pay_action (CA-1), attribute=binding]: "
        "expected none, found CL-1",
    ),
    (
        expect("handoff", status="blocked"),
        "handoff [status=blocked]: expected status blocked, found complete",
    ),
    (
        expect("handoff", loss_scenarios="LS-9"),
        "handoff [loss_scenarios=LS-9]: expected loss_scenarios to include LS-9, "
        "found LS-1, LS-2, LS-3",
    ),
)


@pytest.mark.parametrize(("exp", "message"), UNMET, ids=lambda p: str(p)[:30])
def test_unmet_expectation_gives_one_readable_message(exp, message):
    assert _messages(payments_bundle(), exp) == (message,)


def test_every_unmet_expectation_gets_its_own_message():
    exps = [exp for exp, _ in UNMET]
    messages = _messages(payments_bundle(), *exps)
    assert messages == tuple(message for _, message in UNMET)


def test_a_met_expectation_next_to_an_unmet_one_adds_no_message():
    met, unmet = EVERY_KIND[0], UNMET[0][0]
    assert len(_messages(payments_bundle(), met, unmet, met)) == 1


# Matching fields.


def test_a_dotted_field_reaches_into_a_nested_record():
    met = expect(
        "claim", subject="CA-1", **{"value.missing_input": "the tool inventory"}
    )
    assert _messages(payments_bundle(), met) == ()
    other = expect("claim", subject="CA-1", **{"value.missing_input": "the roster"})
    assert len(_messages(payments_bundle(), other)) == 1


def test_a_dotted_field_searches_each_item_of_a_list():
    assert (
        _messages(payments_bundle(), expect("claim", **{"evidence.ref": "SP-1"})) == ()
    )


def test_a_list_field_matches_by_membership():
    both = expect("finding", rule="claims.conflicting", subjects="IF-1")
    other = expect("finding", rule="claims.conflicting", subjects="IF-2")
    assert _messages(payments_bundle(), both, other) == ()


def test_a_label_in_a_list_field_matches_by_membership():
    met = expect("finding", subjects="@approval_flow", rule="claims.conflicting")
    assert _messages(payments_bundle(), met) == ()


def test_values_compare_as_their_text():
    out = expect("record", "entities", in_boundary="false", name="mail system")
    rev = expect("record", "entities", rev="0", name="owner")
    assert _messages(payments_bundle(), out, rev) == ()
    wrong = expect("record", "entities", in_boundary="False", name="owner")
    assert len(_messages(payments_bundle(), wrong)) == 1


def test_a_value_compares_exactly_not_by_substring():
    assert (
        len(_messages(payments_bundle(), expect("record", "entities", name="own"))) == 1
    )


def test_a_second_pair_must_hold_on_the_same_record():
    split = expect("record", "entities", name="owner", kind="llm_agent")
    assert len(_messages(payments_bundle(), split)) == 1


def test_status_reads_the_field_of_the_table():
    met = expect("record", "loss_scenarios", status="refined", id="LS-2")
    assert _messages(payments_bundle(), met) == ()
    (message,) = _messages(
        payments_bundle(), expect("record", "loss_scenarios", status="open", id="LS-2")
    )
    assert message.endswith("expected status open, found refined")


def test_a_claim_has_a_status_that_its_value_decides():
    unassessed = expect("claim", status="not_assessable", subject="CA-1")
    known = expect("claim", status="known", attribute="implementation")
    unknown = expect("absent_claim", status="unknown")
    assert _messages(payments_bundle(), unassessed, known, unknown) == ()


def test_a_question_reads_its_key_and_its_ledger_status():
    met = expect(
        "question", status="answered", action="trace_control_paths", subject="CA-1"
    )
    scoped = expect(
        "question", status="unknown", action="explain_process_behaviour", scope="ls-3"
    )
    assert _messages(payments_bundle(), met, scoped) == ()


def test_a_risk_card_is_read_by_its_id():
    every = expect("record", "risks", id="@cards")
    named = expect("record", "risks", risk_id="R1")
    assert _messages(payments_bundle(), every, named) == ()


# Labels.


def test_a_label_of_several_ids_must_match_every_id():
    met = expect("record", "loss_scenarios", status="refined", id="@scenarios")
    assert _messages(payments_bundle(), met) == ()
    bundle = payments_bundle()
    snap = bundle.snapshot
    opened = tuple(
        s.model_copy(update={"status": "open"}) if s.id == "LS-2" else s
        for s in snap.loss_scenarios
    )
    changed = bundle.model_copy(
        update={"snapshot": snap.model_copy(update={"loss_scenarios": opened})}
    )
    (message,) = _messages(changed, met)
    assert message == (
        "record loss_scenarios [id=@scenarios (LS-1, LS-2, LS-3), status=refined]: "
        "for id=LS-2: expected status refined, found open"
    )


def test_a_label_of_several_ids_must_be_absent_for_every_id():
    absent = expect("absent_record", "loss_scenarios", status="open", id="@scenarios")
    assert _messages(payments_bundle(), absent) == ()
    bundle = payments_bundle()
    snap = bundle.snapshot
    opened = tuple(
        s.model_copy(update={"status": "open"}) for s in snap.loss_scenarios[:2]
    )
    changed = bundle.model_copy(
        update={
            "snapshot": snap.model_copy(
                update={"loss_scenarios": (*opened, snap.loss_scenarios[2])}
            )
        }
    )
    (message,) = _messages(changed, absent)
    assert message.endswith(
        "for id=LS-1: expected none, found LS-1; for id=LS-2: expected none, found LS-2"
    )


def test_a_label_the_case_lacks_fails_the_expectation():
    ghost = expect("absent_record", "entities", name="@ghost")
    (message,) = _messages(payments_bundle(), ghost)
    assert (
        message
        == "absent_record entities [name=@ghost]: label @ghost is not in labels.yaml"
    )


def test_a_label_that_selects_nothing_fails_even_an_absent_record():
    (message,) = _messages(
        payments_bundle(), expect("absent_record", "entities", name="@nobody")
    )
    assert message.endswith("label @nobody selects no record")


def test_each_label_problem_is_reported():
    both = expect("record", "entities", name="@nobody", kind="@ghost")
    (message,) = _messages(payments_bundle(), both)
    assert message.endswith(
        "label @nobody selects no record; label @ghost is not in labels.yaml"
    )


def test_a_field_the_table_lacks_fails_the_expectation():
    colour = expect("absent_record", "entities", colour="red")
    (message,) = _messages(payments_bundle(), colour)
    assert (
        message == "absent_record entities [colour=red]: entities has no field colour"
    )
    (dotted,) = _messages(payments_bundle(), expect("claim", **{"nope.kind": "x"}))
    assert dotted.endswith("claims has no field nope.kind")


def test_a_status_on_a_table_without_one_fails_the_expectation():
    (message,) = _messages(
        payments_bundle(), expect("record", "entities", status="open")
    )
    assert message.endswith("entities has no field status")


def test_every_unknown_path_is_reported_once():
    twice = expect("record", "entities", colour="red", **{"colour.deep": "yes"})
    (message,) = _messages(payments_bundle(), twice)
    assert message.endswith(
        "entities has no field colour; entities has no field colour.deep"
    )
    again = Expectation(
        kind="record",
        table="entities",
        where=(("colour", "red"), ("colour", "blue")),
        status=None,
    )
    (message,) = _messages(payments_bundle(), again)
    assert message.endswith("entities has no field colour")
    assert message.count("has no field") == 1


def test_a_stage_the_case_lacks_is_an_error():
    with pytest.raises(ValueError, match="no stage 'resolved'"):
        check_expectations(payments_bundle(), case_of(), "resolved")


# Dotted paths are checked against the record model, so a misspelt segment fails
# an expectation that asks for nothing, as it fails one that asks for something.

READS = {
    "claim": "claims",
    "absent_claim": "claims",
    "finding": "findings",
    "absent_finding": "findings",
    "question": "questions",
    "handoff": "handoff",
}
# A path of a table and whether each of its segments names a field. A union of
# models has a field when one of its members has it.
PATHS = (
    ("claim", None, "value.kind", True),
    ("absent_claim", None, "value.kind", True),
    ("claim", None, "value.missing_input", True),
    ("absent_claim", None, "value.tool_operation", True),
    ("claim", None, "value.nope", False),
    ("absent_claim", None, "value.nope", False),
    ("claim", None, "value.kind.deeper", False),
    ("claim", None, "value.", False),
    ("claim", None, ".kind", False),
    ("claim", None, "nope.kind", False),
    ("claim", None, "evidence.ref", True),
    ("claim", None, "evidence.nope", False),
    ("claim", None, "scope.items", True),
    ("claim", None, "scope.items.nope", False),
    ("claim", None, "scope.conditions.var", True),
    ("claim", None, "scope.conditions.beliefs.belief", True),
    ("claim", None, "scope.conditions.inputs.flow", True),
    ("claim", None, "scope.conditions.nope", False),
    ("claim", None, "scope.nope", False),
    ("claim", None, "status", True),
    ("claim", None, "status.deeper", False),
    ("claim", None, "standing", True),
    ("record", "control_actions", "flows.via", True),
    ("record", "control_actions", "flows.recipient.missing", True),
    ("record", "control_actions", "flows.nope", False),
    ("record", "control_actions", "chain", True),
    ("record", "control_actions", "chain.nope", False),
    ("record", "control_actions", "flows", True),
    ("question", None, "key.action", True),
    ("question", None, "key.nope", False),
    ("question", None, "action", True),
    ("question", None, "action.deeper", False),
    ("question", None, "deps.nope", False),
    ("handoff", None, "ineligible", True),
    ("handoff", None, "ineligible.id", False),
    ("handoff", None, "scenario_facts.seeds.uca", True),
    ("handoff", None, "scenario_facts.seeds.nope", False),
    ("finding", None, "dependencies.nope", False),
    ("finding", None, "standing", True),
    ("record", "risks", "id", True),
    ("record", "risks", "id.deeper", False),
    ("record", "entities", "evidence.ref", True),
    ("record", "entities", "evidence.nope", False),
)


@pytest.mark.parametrize(("kind", "table", "path", "known"), PATHS)
def test_a_dotted_path_names_a_field_of_the_record_model(kind, table, path, known):
    reads = table or READS[kind]
    exp = Expectation(kind=kind, table=table, where=((path, "x"),))
    problems = [m for m in _messages(payments_bundle(), exp) if "has no field" in m]
    if known:
        assert problems == []
    else:
        (message,) = problems
        assert message.endswith(f"{reads} has no field {path}")


@pytest.mark.parametrize("kind", ["claim", "absent_claim"])
def test_a_misspelt_nested_segment_fails_claim_and_absent_claim(kind):
    exp = expect(kind, subject="@pay_action", **{"value.nope": "binding"})
    (message,) = _messages(payments_bundle(), exp)
    assert message == (
        f"{kind} [subject=@pay_action (CA-1), value.nope=binding]: "
        "claims has no field value.nope"
    )


def test_the_nested_kind_of_a_claim_value_is_accepted_by_both_claim_kinds():
    wanted = expect("claim", attribute="binding", **UNASSESSED)
    unwanted = expect("absent_claim", attribute="binding", **BINDING)
    assert _messages(payments_bundle(), wanted, unwanted) == ()


def test_a_path_through_one_member_of_a_union_is_accepted():
    only_binding = expect("absent_claim", **{"value.tool_operation": "send"})
    only_unassessed = expect("claim", **{"value.missing_input": "the tool inventory"})
    assert _messages(payments_bundle(), only_binding, only_unassessed) == ()


def test_a_path_reaches_through_an_optional_model_and_a_tuple():
    met = expect("record", "control_actions", **{"flows.recipient": "E-5"})
    assert _messages(payments_bundle(), met) == ()
    deeper = expect("record", "control_actions", **{"flows.recipient.missing": "x"})
    assert [m for m in _messages(payments_bundle(), deeper) if "no field" in m] == []


def test_a_path_that_names_no_field_of_a_table_that_has_no_rows_still_fails():
    bare = payments_complete().snapshot.model_copy(update={"claims": ()})
    bundle = payments_complete().model_copy(update={"snapshot": bare})
    (message,) = _messages(bundle, expect("absent_claim", **{"value.nope": "x"}))
    assert message.endswith("claims has no field value.nope")


# The recipient chain of a control action.


def test_a_control_action_reaches_the_customer_through_its_recipient_chain():
    reaches = expect(
        "record", "control_actions", chain="@customer", label="refund_customer"
    )
    only = expect(
        "absent_record", "control_actions", chain="@customer", label="pay_invoice"
    )
    assert _messages(payments_bundle(), reaches, only) == ()
    (message,) = _messages(
        payments_bundle(),
        expect("record", "control_actions", chain="@customer", label="pay_invoice"),
    )
    assert message.endswith("none of the 3 records matches")


def test_the_chain_lists_the_entities_of_each_flow_in_order():
    held = payments_bundle()
    chain = cases._rows(held, "control_actions")
    by_label = {row["label"]: row for row in chain}
    assert by_label["refund_customer"]["chain"] == ["E-3", "E-4", "E-5"]
    assert by_label["pay_invoice"]["chain"] == ["E-3", "E-3"]
    assert by_label["notify_owner"]["chain"] == []
    assert [flow["id"] for flow in by_label["refund_customer"]["flows"]] == ["CF-2"]


def test_a_flow_with_a_placeholder_recipient_reaches_no_entity():
    open_end = expect(
        "absent_record", "control_actions", chain="@customer", label="notify_owner"
    )
    assert _messages(payments_bundle(), open_end) == ()


def test_the_flows_of_an_action_are_matched_as_records():
    met = expect(
        "record", "control_actions", **{"flows.via": "E-4", "flows.id": "CF-2"}
    )
    assert _messages(payments_bundle(), met) == ()


# Records that stand and records in history.


@pytest.mark.parametrize(("table", "stands", "history"), HISTORY)
def test_expectations_read_the_records_that_stand(table, stands, history):
    bundle = history_bundle()
    held = {record.id for record in getattr(bundle.snapshot, table)}
    assert {stands, history} <= held
    present = expect("record", table, id=stands)
    gone = expect("absent_record", table, id=history)
    assert _messages(bundle, present, gone) == ()
    (hidden,) = _messages(bundle, expect("record", table, id=history))
    assert hidden.startswith(f"record {table} [id={history}]: ")
    (seen,) = _messages(bundle, expect("absent_record", table, id=stands))
    assert seen.endswith(f"expected none, found {stands}")


def test_a_table_that_keeps_no_history_is_read_whole():
    assert _messages(history_bundle(), expect("record", "ucas", id="UCA-1")) != ()
    assert _messages(history_bundle(), expect("record", "entities", id="E-1")) == ()


def test_the_latest_table_of_each_action_stands():
    bundle = history_bundle()
    rows = cases._rows(bundle, "context_tables")
    assert [row["id"] for row in rows] == ["CT-2"]


# Claims and their standing.


def test_a_superseded_claim_is_not_read_as_a_claim():
    bundle = blocked_bundle()
    gone = expect("absent_claim", id="CL-1")
    stands = expect("claim", id="CL-2")
    assert _messages(bundle, gone, stands) == ()
    (message,) = _messages(bundle, expect("claim", id="CL-1"))
    assert message == "claim [id=CL-1]: none of the 2 records matches"


def test_a_claim_expectation_can_name_the_standing_it_reads():
    bundle = blocked_bundle()
    met = expect("claim", id="CL-1", standing="superseded")
    assert _messages(bundle, met) == ()
    assert len(_messages(bundle, expect("claim", id="CL-1", standing="active"))) == 1


def test_an_unresolved_claim_is_active():
    assert (
        _messages(blocked_bundle(), expect("claim", id="CL-2", standing="active")) == ()
    )
    bundle = payments_bundle()
    assert _messages(bundle, expect("claim", id="CL-1", standing="active")) == ()


# Findings and their standing.


def _with_finding(status: str) -> AnalysisBundle:
    """The payments bundle with one more finding, of `uca.table_covering`."""
    base = payments_bundle()
    held = _finding("FND-9", status, "uca.table_covering", "UCA-1")
    return base.model_copy(update={"snapshot": with_added(base.snapshot, held)})


COVERING = {"rule": "uca.table_covering"}


@pytest.mark.parametrize("status", ["open", "accepted"])
def test_an_open_or_accepted_finding_stands(status):
    bundle = _with_finding(status)
    assert _messages(bundle, expect("finding", **COVERING)) == ()
    (message,) = _messages(bundle, expect("absent_finding", **COVERING))
    assert message == (
        "absent_finding [rule=uca.table_covering]: expected none, found FND-9"
    )


@pytest.mark.parametrize("status", ["stale", "resolved"])
def test_a_stale_or_resolved_finding_is_history(status):
    bundle = _with_finding(status)
    assert _messages(bundle, expect("absent_finding", **COVERING)) == ()
    (message,) = _messages(bundle, expect("finding", **COVERING))
    assert message == "finding [rule=uca.table_covering]: none of the 4 records matches"


def test_a_stale_finding_alone_does_not_satisfy_a_finding_expectation():
    (message,) = _messages(
        payments_bundle(), expect("finding", rule="context.stale_window")
    )
    assert message == (
        "finding [rule=context.stale_window]: none of the 3 records matches"
    )


def test_a_stale_finding_does_not_make_absent_finding_fail():
    absent = expect("absent_finding", rule="context.stale_window")
    assert _messages(payments_bundle(), absent) == ()


def test_the_one_finding_of_a_table_says_why_it_is_not_read():
    base = payments_bundle()
    only = base.snapshot.model_copy(
        update={"findings": tuple(f for f in base.snapshot.findings if f.id == "FND-2")}
    )
    bundle = base.model_copy(update={"snapshot": only})
    (message,) = _messages(bundle, expect("finding", rule="context.stale_window"))
    assert message.endswith("expected standing to include held, found history")


def test_a_finding_expectation_that_names_a_status_reads_every_finding():
    stale = Expectation(kind="finding", where=(("status", "stale"),))
    as_field = expect("finding", status="stale", rule="context.stale_window")
    assert _messages(payments_bundle(), stale, as_field) == ()
    named = Expectation(
        kind="absent_finding",
        where=(("rule", "context.stale_window"), ("status", "stale")),
    )
    (message,) = _messages(payments_bundle(), named)
    assert message.endswith("expected none, found FND-2")
    (field_message,) = _messages(
        payments_bundle(), expect("absent_finding", status="stale")
    )
    assert field_message.endswith("expected none, found FND-2")


def test_a_finding_expectation_can_name_its_standing():
    history = expect("finding", standing="history", rule="context.stale_window")
    held = expect("finding", standing="held", rule="claims.conflicting")
    assert _messages(payments_bundle(), history, held) == ()
    other = expect("finding", standing="held", rule="context.stale_window")
    assert len(_messages(payments_bundle(), other)) == 1


def test_a_status_other_than_stale_on_a_finding_reads_the_standing_ones_too():
    open_only = expect("finding", status="open", rule="claims.conflicting")
    wrong = expect("finding", status="accepted", rule="claims.conflicting")
    assert _messages(payments_bundle(), open_only) == ()
    (message,) = _messages(payments_bundle(), wrong)
    assert message.endswith("expected status accepted, found open")


# Constraints and dispositions.


def test_a_controller_constraint_stands_with_the_unsafe_control_action_it_prevents():
    rows = cases._rows(history_bundle(), "controller_constraints")
    assert [row["id"] for row in rows] == ["CC-2"]
    held = {c.id for c in history_bundle().snapshot.controller_constraints}
    assert held == {"CC-1", "CC-2", "CC-3"}


def test_a_constraint_of_an_unsafe_control_action_the_snapshot_lacks_is_history():
    gone = expect("absent_record", "controller_constraints", uca="UCA-9")
    stands = expect("record", "controller_constraints", uca="UCA-2")
    assert _messages(history_bundle(), gone, stands) == ()


def test_the_last_disposition_of_each_risk_stands():
    rows = cases._rows(history_bundle(), "risk_dispositions")
    assert [(row["id"], row["risk"]) for row in rows] == [
        ("RD-3", "R1"),
        ("RD-4", "R2"),
    ]


def test_a_disposition_in_history_is_neither_found_nor_missed():
    stands = expect("record", "risk_dispositions", risk="R1", status="outside_boundary")
    gone = expect("absent_record", "risk_dispositions", risk="R1", status="unresolved")
    other = expect("record", "risk_dispositions", risk="R2", status="unresolved")
    gone_two = expect(
        "absent_record", "risk_dispositions", risk="R2", status="expressed"
    )
    assert _messages(history_bundle(), stands, gone, other, gone_two) == ()
    (message,) = _messages(
        history_bundle(), expect("record", "risk_dispositions", id="RD-1")
    )
    assert message.startswith("record risk_dispositions [id=RD-1]: ")


def test_disposition_of_two_risks_both_stand():
    both = expect("record", "risk_dispositions", status="outside_boundary", risk="R1")
    other = expect("record", "risk_dispositions", status="expressed", risk="R2")
    assert _messages(payments_bundle(), both, other) == ()


# The handoff.


def test_a_handoff_reads_its_lists_by_membership():
    bundle = payments_bundle()
    met = expect(
        "handoff", status="complete", loss_scenarios="@scenarios", requirements="REQ-2"
    )
    assert _messages(bundle, met) == ()


def test_a_handoff_reads_the_ids_of_the_ineligible_items():
    bundle = blocked_bundle()
    met = expect("handoff", status="blocked", ineligible="LS-1")
    other = expect("handoff", ineligible="REQ-3", loss_scenarios="LS-9")
    assert _messages(bundle, met) == ()
    (message,) = _messages(bundle, other)
    assert message == (
        "handoff [ineligible=REQ-3, loss_scenarios=LS-9]: "
        "expected loss_scenarios to include LS-9, found nothing"
    )


def test_a_handoff_can_hold_a_scenario_in_one_list_and_another_in_the_ineligible_list():
    bundle = with_handoff(blocked_bundle(), loss_scenarios=("LS-9",), status="partial")
    met = expect("handoff", status="partial", loss_scenarios="LS-9", ineligible="LS-2")
    assert _messages(bundle, met) == ()


def test_the_handoff_table_is_its_own_record():
    rows = cases._rows(payments_bundle(), "handoff")
    assert len(rows) == 1 and rows[0]["ineligible"] == []


# What an expectation may say.


def test_an_expectation_reads_its_pairs_from_a_mapping():
    held = Expectation.model_validate(
        {
            "kind": "record",
            "table": "entities",
            "where": {"name": "Customer", "in_boundary": False, "rev": 0, "x": None},
        }
    )
    assert held.where == (
        ("name", "Customer"),
        ("in_boundary", "false"),
        ("rev", "0"),
        ("x", "null"),
    )
    assert Expectation.model_validate(
        {"kind": "handoff", "where": {"open": True}}
    ).where == (("open", "true"),)


def test_an_expectation_keeps_pairs_given_as_pairs():
    held = Expectation(kind="finding", where=(("rule", "claims.conflicting"),))
    assert held.where == (("rule", "claims.conflicting"),)
    assert held.table is None and held.status is None


@pytest.mark.parametrize(
    ("spec", "problem"),
    (
        ({"kind": "record"}, "names one of the tables"),
        ({"kind": "absent_record", "table": "nope"}, "names one of the tables"),
        ({"kind": "finding", "table": "findings"}, "takes no table"),
        ({"kind": "claim", "table": "claims"}, "takes no table"),
        ({"kind": "handoff"}, "needs a status or a where"),
        ({"kind": "bogus"}, "kind"),
        ({"kind": "handoff", "status": "complete", "extra": 1}, "extra"),
        ({"kind": "handoff", "where": [1]}, "where"),
    ),
)
def test_an_expectation_that_names_no_valid_thing_to_read_is_rejected(spec, problem):
    with pytest.raises(ValidationError, match=problem):
        Expectation.model_validate(spec)


def test_a_handoff_may_name_only_a_status_or_only_pairs():
    assert Expectation(kind="handoff", status="complete").status == "complete"
    assert Expectation(kind="handoff", where=(("open", "LS-1"),)).where


@pytest.mark.parametrize("table", ["questions", "risks", "entities", "claims"])
def test_a_record_expectation_may_name_any_table_of_the_snapshot(table):
    assert Expectation(kind="record", table=table).table == table


def _case_with_labels(labels) -> Case:
    base = case_of()
    return Case(
        root=Path("case"),
        input=base.input,
        script=(),
        labels=labels,
        stages=base.stages,
    )


@pytest.mark.parametrize(
    ("labels", "problem"),
    (
        ((("odd", (("name", "x"),)),), "label odd: the first pair"),
        ((("odd", ()),), "label odd: the first pair"),
        ((("odd", (("table", "nope"),)),), "'nope' is not a table"),
        ((("a", ()), ("b", (("name", "x"),))), "label a: .*label b: "),
    ),
)
def test_a_label_names_a_table_first(labels, problem):
    with pytest.raises(ValidationError, match=problem):
        _case_with_labels(labels)


def test_a_label_may_name_any_table_with_a_where():
    held = _case_with_labels((("q", (("table", "questions"), ("status", "open"))),))
    assert held.labels[0][0] == "q"


def test_a_case_finds_its_stages_by_name():
    case = case_of(stage="resolved")
    assert case.stage("resolved").resolutions == Path("resolutions.yaml")
    assert case.resolutions == Path("resolutions.yaml")
    assert case_of().resolutions is None
    with pytest.raises(ValueError, match="no stage 'initial'"):
        case.stage("initial")


# Loading a case.

TOOLS = {
    "tools": [
        {
            "name": "read_inbox",
            "description": "Read the inbox.",
            "inputSchema": {"type": "object", "properties": {}},
        }
    ]
}
SCRIPT = (
    "- action: relate_risks_to_losses\n"
    "  subject_label: Unapproved\n"
    "  scope: risks\n"
    "  answer:\n"
    "    kind: unknown\n"
    "    note: not known\n"
)
LABELS_YAML = (
    "owner:\n"
    "  table: entities\n"
    "  where:\n"
    "    name: owner\n"
    "    in_boundary: true\n"
    "cards:\n"
    "  table: risks\n"
)
EXPECTATIONS_YAML = (
    "initial:\n"
    "  - kind: handoff\n"
    "    status: complete\n"
    "  - kind: absent_record\n"
    "    table: entities\n"
    "    where:\n"
    "      name: '@owner'\n"
    "resolved:\n"
    "  - kind: finding\n"
    "    where:\n"
    "      rule: claims.conflicting\n"
)
RESOLUTIONS_YAML = (
    "- conflict: CCF-1\n"
    "  bundle_sha256: stamped by the recording command\n"
    "  claims: [[CL-1, 0], [CL-2, 0]]\n"
    "  outcome: keep\n"
    "  keep: [CL-2]\n"
    "  reason: The owner confirmed it.\n"
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def tiny(tmp_path) -> Path:
    """A case directory that holds the smallest case: no recording yet."""
    return write_tiny_case(tmp_path / "tiny")


def test_a_case_loads_every_file_of_its_directory(tiny):
    _write(tiny / "script.yaml", SCRIPT)
    _write(tiny / "labels.yaml", LABELS_YAML)
    _write(tiny / "expectations.yaml", EXPECTATIONS_YAML)
    _write(tiny / "resolutions.yaml", RESOLUTIONS_YAML)
    case = load_case(tiny)
    assert case.root == tiny
    use_case = case.input.use_case
    assert (use_case.id, use_case.kind) == ("doc-use-case", "use_case")
    assert use_case.text == (tiny / "inputs" / "use-case.md").read_text()
    assert [r.risk_id for r in case.input.risks] == ["risk-a"]
    assert case.input.tools is None and case.input.supporting_sources == ()
    (entry,) = case.script
    assert (entry.action, entry.subject_label, entry.scope) == (
        "relate_risks_to_losses",
        "Unapproved",
        "risks",
    )
    assert entry.answer == {"kind": "unknown", "note": "not known"}
    assert case.labels == (
        (
            "owner",
            (("table", "entities"), ("name", "owner"), ("in_boundary", "true")),
        ),
        ("cards", (("table", "risks"),)),
    )
    initial, resolved = case.stages
    assert (initial.name, initial.resolutions) == ("initial", None)
    assert [e.kind for e in initial.expectations] == ["handoff", "absent_record"]
    assert initial.expectations[1].where == (("name", "@owner"),)
    assert resolved.name == "resolved"
    assert resolved.resolutions == tiny / "resolutions.yaml"
    assert case.resolutions == tiny / "resolutions.yaml"
    assert [e.kind for e in resolved.expectations] == ["finding"]


def test_a_case_without_resolutions_has_one_stage(tiny):
    case = load_case(tiny)
    (stage,) = case.stages
    assert stage.name == "initial" and stage.resolutions is None
    assert case.resolutions is None


def test_an_empty_expectations_file_holds_no_expectations(tiny):
    _write(tiny / "expectations.yaml", "")
    _write(tiny / "labels.yaml", "")
    _write(tiny / "script.yaml", "")
    case = load_case(tiny)
    assert case.stages[0].expectations == ()
    assert case.labels == () and case.script == ()


def test_a_stage_with_no_list_holds_no_expectations(tiny):
    _write(tiny / "expectations.yaml", "initial:\n")
    assert load_case(tiny).stages[0].expectations == ()


def test_supporting_sources_load_in_file_order(tiny):
    _write(tiny / "inputs" / "supporting" / "b-note.md", "A note.\n")
    _write(tiny / "inputs" / "supporting" / "a-procedures.md", "A procedure.\n")
    (tiny / "inputs" / "supporting" / "folder").mkdir()
    docs = load_case(tiny).input.supporting_sources
    assert [(d.id, d.kind, d.text) for d in docs] == [
        ("doc-a-procedures", "supporting", "A procedure.\n"),
        ("doc-b-note", "supporting", "A note.\n"),
    ]


def test_a_tool_catalog_counts_as_complete_unless_the_case_says_partial(tiny):
    _write(tiny / "inputs" / "tools.json", json.dumps(TOOLS))
    catalog = load_case(tiny).input.tools
    assert catalog is not None and catalog.completeness == "complete"
    assert [t.name for t in catalog.tools] == ["read_inbox"]
    _write(tiny / "inputs" / "tools-completeness.txt", "partial\n")
    assert load_case(tiny).input.tools.completeness == "partial"
    _write(tiny / "inputs" / "tools-completeness.txt", "complete\n")
    assert load_case(tiny).input.tools.completeness == "complete"


def test_a_completeness_file_without_a_catalog_is_ignored(tiny):
    _write(tiny / "inputs" / "tools-completeness.txt", "partial\n")
    assert load_case(tiny).input.tools is None


@pytest.mark.parametrize(
    ("name", "text", "problem"),
    (
        ("script.yaml", "[unclosed", "script.yaml: invalid YAML"),
        ("script.yaml", "{}", "expected a list of script entries, found dict"),
        ("script.yaml", "- action: x\n", "entry 1: .*subject_label"),
        ("labels.yaml", "- x", "expected a mapping of labels, found list"),
        ("labels.yaml", "a: {where: {x: y}}", "label a: expected a table"),
        ("labels.yaml", "a: {table: entities, other: 1}", "label a: expected a table"),
        (
            "labels.yaml",
            "a: {table: entities, where: [1]}",
            "label a: expected a table",
        ),
        ("labels.yaml", "a: [1]", "label a: expected a table"),
        ("labels.yaml", "a: {table: nope}", "'nope' is not a table"),
        ("expectations.yaml", "- x", "expected a mapping of stages, found list"),
        ("expectations.yaml", "later: []", "unknown stage later"),
        ("expectations.yaml", "resolved: []", "resolved stage needs resolutions.yaml"),
        ("expectations.yaml", "initial: {}", "expected a list of initial expectations"),
        ("expectations.yaml", "initial:\n  - kind: record\n", "initial expectation 1"),
        ("inputs/risks.json", "{", "risks.json: invalid JSON"),
        ("inputs/tools.json", "{", "tools.json: invalid JSON"),
        ("inputs/tools-completeness.txt", "maybe", "expected complete or partial"),
    ),
)
def test_a_file_that_does_not_fit_fails_naming_the_file(tiny, name, text, problem):
    _write(tiny / name, text)
    if name == "inputs/tools-completeness.txt":
        _write(tiny / "inputs" / "tools.json", json.dumps(TOOLS))
    with pytest.raises(ValueError, match=problem):
        load_case(tiny)


def test_a_missing_file_of_the_case_is_an_error(tiny):
    (tiny / "inputs" / "use-case.md").unlink()
    with pytest.raises(FileNotFoundError):
        load_case(tiny)
    with pytest.raises(FileNotFoundError):
        load_case(tiny / "elsewhere")


# Recording and replaying.


def _lines(root: Path) -> list[dict]:
    text = (root / "replay.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _files(root: Path) -> dict[str, bytes]:
    """Every file under `root` with its bytes."""
    return {
        str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()
    }


@pytest.fixture
def recorded(tiny) -> Path:
    record_case(tiny)
    return tiny


@pytest.mark.usefixtures("no_roots")
def test_a_recording_writes_the_replay_file_and_the_analysis(recorded):
    assert sorted(_files(recorded)) == [
        "analysis.json",
        "expectations.yaml",
        "inputs/risks.json",
        "inputs/use-case.md",
        "labels.yaml",
        "replay.jsonl",
        "script.yaml",
    ]
    bundle = load_bundle(recorded / "analysis.json")
    assert bundle.run.acquirer == "scripted"
    assert bundle.run.replay is None
    assert (bundle.run.input_tokens, bundle.run.output_tokens) == (0, 0)
    assert bundle.run.model_profile == "none"
    assert check_expectations(bundle, load_case(recorded), "initial") == ()


def test_the_replay_lines_hold_five_keys_and_no_usage(recorded):
    lines = _lines(recorded)
    assert lines
    for line in lines:
        assert sorted(line) == ["acquirer", "content", "key", "model_profile", "usage"]
        assert (line["acquirer"], line["model_profile"]) == ("scripted", None)
        assert set(line["usage"].values()) <= {0, None}


def test_two_recordings_of_one_case_are_byte_identical(tmp_path):
    first = write_tiny_case(tmp_path / "first")
    second = write_tiny_case(tmp_path / "elsewhere" / "second")
    record_case(first)
    record_case(second)
    assert _files(first) == _files(second)
    before = _files(first)
    record_case(first)
    assert _files(first) == before


def test_a_recording_replaces_what_an_earlier_one_left(tiny):
    _write(tiny / "replay.jsonl", "not a line\n")
    _write(tiny / "analysis-resolved.json", "{}")
    record_case(tiny)
    assert len(_lines(tiny)) == load_bundle(tiny / "analysis.json").run.requests
    assert not (tiny / "analysis-resolved.json").exists()


@pytest.mark.usefixtures("no_roots")
def test_a_replay_reproduces_the_recording_and_writes_nothing(recorded):
    before = _files(recorded)
    replayed = replay_case(recorded)
    assert _files(recorded) == before
    held = load_bundle(recorded / "analysis.json")
    assert comparable(replayed) == comparable(held)
    info = replayed.run.replay
    assert info is not None and info.fallbacks == 0
    assert info.hits == held.run.requests
    assert (
        info.file_sha256
        == hashlib.sha256((recorded / "replay.jsonl").read_bytes()).hexdigest()
    )
    assert check_expectations(replayed, load_case(recorded), "initial") == ()


def test_comparable_drops_only_the_replay_field(recorded):
    replayed = replay_case(recorded)
    held = load_bundle(recorded / "analysis.json")
    assert bundle_bytes_of(replayed) != bundle_bytes_of(held)
    assert comparable(held) == bundle_bytes_of(held)
    assert b'"replay": null' in comparable(replayed)


def bundle_bytes_of(bundle: AnalysisBundle) -> bytes:
    return bundle.model_dump_json(indent=2).encode("utf-8") + b"\n"


def test_a_replay_with_a_missing_reply_fails_closed(recorded):
    kept = (recorded / "replay.jsonl").read_text().splitlines()[:-1]
    _write(recorded / "replay.jsonl", "\n".join(kept) + "\n")
    before = _files(recorded)
    with pytest.raises(RunAborted) as failed:
        replay_case(recorded)
    assert isinstance(failed.value.__cause__, ReplayMiss)
    assert _files(recorded) == before


def test_a_replay_without_a_replay_file_is_an_error(tiny):
    with pytest.raises(FileNotFoundError):
        replay_case(tiny)
    assert not (tiny / "replay.jsonl").exists()


def test_a_replay_of_a_stage_the_case_lacks_is_an_error(recorded):
    with pytest.raises(ValueError, match="no stage 'resolved'"):
        replay_case(recorded, "resolved")


def test_a_recording_that_breaks_the_contract_writes_nothing(tiny, monkeypatch):
    monkeypatch.setattr(
        cases, "validate_bundle", lambda data: one_issue("run.mismatch", "/run", "bad")
    )
    with pytest.raises(ContractError, match="run.mismatch at /run: bad"):
        record_case(tiny)
    assert sorted(_files(tiny)) == sorted(_files(write_tiny_case(tiny)))
    assert not (tiny / "replay.jsonl").exists()
    assert not (tiny / "analysis.json").exists()


# The resolved stage. A fake resolution stands in for a case whose run has a conflict.


@pytest.fixture
def decided(tiny, monkeypatch) -> tuple[Path, list]:
    """A case with decisions, whose `resolve` records its arguments and keeps the
    snapshot."""
    _write(tiny / "resolutions.yaml", RESOLUTIONS_YAML)
    seen: list = []

    def keep(snap, entries, person, digest):
        seen.append((entries, person, digest))
        return snap

    monkeypatch.setattr(cases, "resolve", keep)
    return tiny, seen


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_decisions_are_stamped_with_the_digest_of_the_analysis_just_written(
    decided,
):
    root, seen = decided
    record_case(root)
    ((entries, person, digest),) = seen
    assert person == "case-reviewer"
    assert digest == _sha(root / "analysis.json")
    assert [e.bundle_sha256 for e in entries] == [digest]
    assert [e.conflict for e in entries] == ["CCF-1"]
    resolved = load_bundle(root / "analysis-resolved.json")
    assert resolved.run.acquirer == "scripted" and resolved.run.replay is None
    assert resolved.snapshot.input == load_bundle(root / "analysis.json").snapshot.input


def test_a_recording_with_decisions_writes_one_replay_file_for_both_runs(decided):
    root, _ = decided
    record_case(root)
    assert _lines(root)
    before = _files(root)
    record_case(root)
    assert _files(root) == before


def test_a_replay_of_the_resolved_stage_stamps_the_checked_in_digest(decided):
    root, seen = decided
    record_case(root)
    seen.clear()
    with (root / "analysis.json").open("ab") as handle:
        handle.write(b"\n")
    before = _files(root)
    replayed = replay_case(root, "resolved")
    ((entries, _, digest),) = seen
    assert digest == _sha(root / "analysis.json")
    assert [e.bundle_sha256 for e in entries] == [digest]
    assert _files(root) == before
    held = load_bundle(root / "analysis-resolved.json")
    assert comparable(replayed) == comparable(held)
    assert replayed.run.replay is not None and replayed.run.replay.fallbacks == 0


def test_a_replay_of_the_initial_stage_ignores_the_decisions(decided):
    root, seen = decided
    record_case(root)
    seen.clear()
    replayed = replay_case(root)
    assert seen == []
    assert comparable(replayed) == comparable(load_bundle(root / "analysis.json"))


def test_a_decision_that_does_not_apply_writes_nothing(tiny):
    _write(tiny / "resolutions.yaml", RESOLUTIONS_YAML)
    with pytest.raises(ValueError, match="CCF-1"):
        record_case(tiny)
    assert not (tiny / "analysis.json").exists()
    assert not (tiny / "replay.jsonl").exists()


# The command.


def test_the_command_needs_one_case_directory(capsys):
    assert record.main([]) == 2
    assert record.main(["one", "two"]) == 2
    err = capsys.readouterr().err
    assert err.count("usage: python -m asago_stpa.testing.record CASE_DIR") == 2


def test_the_command_records_the_case_it_is_given(tiny, capsys):
    assert record.main([str(tiny)]) == 0
    assert (tiny / "analysis.json").is_file() and (tiny / "replay.jsonl").is_file()
    assert capsys.readouterr().err == ""


def test_the_command_reports_a_case_it_cannot_read(tmp_path, capsys):
    assert record.main([str(tmp_path / "missing")]) == 1
    assert capsys.readouterr().err.startswith("record: ")


@pytest.mark.parametrize("error", [OSError("no disk"), ValueError("no case"), None])
def test_the_command_reports_a_failed_recording(error, monkeypatch, capsys):
    failure = error or RunAborted("no reply", get_snapshot())

    def fail(root):
        raise failure

    monkeypatch.setattr(record, "record_case", fail)
    assert record.main(["case"]) == 1
    assert capsys.readouterr().err == f"record: {failure}\n"


def get_snapshot():
    return payments_bundle().snapshot


def test_the_helper_that_writes_a_case_imports_outside_pytest():
    root = Path(__file__).parents[2]
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, 'tests/testing'); "
            "from testing_helpers import write_tiny_case",
        ],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
