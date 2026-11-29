"""Tests for coordination subjects, context candidates, structural checks and
risk traces."""

import pytest
from contract.builders import payments_complete
from logic_helpers import (
    allocation,
    belief,
    claim,
    control_action,
    control_flow,
    drop_hypothetical,
    effect,
    key,
    question_row,
    revised,
    variable,
)

from asago_stpa.ids import prefix_of
from asago_stpa.logic.candidates import context_variable_candidates
from asago_stpa.logic.checks import (
    check_risk_loss_tracing,
    check_scenario_grounding,
    check_structure,
    check_variable_hierarchy,
)
from asago_stpa.logic.coordination import (
    CoordinationSubject,
    coordination_subjects,
    effect_pairs,
    effect_pairs_of,
)
from asago_stpa.logic.trace import risk_branches, trace_requirements
from asago_stpa.method.common import collection
from asago_stpa.model.base import Placeholder, QuestionDeps, cube
from asago_stpa.model.bundle import RiskBranch
from asago_stpa.model.claims import AccessValue, DomainValue, UnknownValue
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.purpose import (
    Loss,
    RiskDisposition,
    SystemConstraint,
    SystemFunction,
    Vulnerability,
)
from asago_stpa.model.requirements import Requirement
from asago_stpa.model.scenarios import AccessGrant
from asago_stpa.model.snapshot import TABLES, Snapshot, with_added
from asago_stpa.model.structure import Entity
from asago_stpa.model.ucas import ControlConflict

# Coordination subjects.


def subject(kind: str, *subjects: str) -> CoordinationSubject:
    return CoordinationSubject(kind=kind, subjects=subjects)


def effect_on(claim_id: str, flow: str, items: set[str], polarity: str = "asserts"):
    """An effect claim saying that `flow` changes the variables in `items`."""
    return claim(
        flow,
        "effect",
        items=items,
        value=effect("pay"),
        polarity=polarity,
        claim_id=claim_id,
    )


def function(function_id: str) -> SystemFunction:
    return SystemFunction(
        id=function_id, statement=f"Serve the goal of {function_id}.", from_goals=()
    )


@pytest.fixture
def snap_action_function(complete_snapshot: Snapshot) -> Snapshot:
    """`R-2` serves `F-1`, and `CF-1` changes `X-1`, which `V-1` is about."""
    snap = with_added(complete_snapshot, function("F-1"))
    return with_added(
        revised(snap, "R-2", serves=("F-1",)), effect_on("CL-1", "CF-1", {"X-1"})
    )


@pytest.fixture
def snap_two_processes(complete_snapshot: Snapshot) -> Snapshot:
    """The owner holds `R-1`, whose `CA-2` reaches the payment process and the
    mail system; the assistant holds `R-2`. Neither process holds a
    responsibility."""
    return with_added(
        complete_snapshot,
        allocation("RAL-1", "R-1", "E-1", "sole"),
        allocation("RAL-2", "R-2", "E-2", "sole"),
        control_action("CA-2", "R-1"),
        control_flow("CF-2", "CA-2", "E-3"),
        control_flow("CF-3", "CA-2", "E-4"),
    )


def test_shared_allocation_is_a_coordination_subject(snap_two_holders):
    assert "shared_responsibility" in {
        s.kind for s in coordination_subjects(snap_two_holders)
    }


def test_shared_allocation_names_the_responsibility(snap_two_holders):
    assert coordination_subjects(snap_two_holders) == (
        subject("shared_responsibility", "R-2"),
    )


def test_one_allocation_is_not_shared(snap_unallocated):
    assert coordination_subjects(snap_unallocated) == ()


def test_the_untouched_payments_snapshot_has_no_coordination_subject(
    complete_snapshot,
):
    assert coordination_subjects(complete_snapshot) == ()


def test_two_holders_of_one_variable_share_a_process_model(complete_snapshot):
    snap = with_added(complete_snapshot, belief("B-2", "R-1", ["X-2"]))
    assert coordination_subjects(snap) == (subject("shared_process_model", "X-2"),)


def test_one_holder_with_two_beliefs_shares_no_process_model(complete_snapshot):
    snap = with_added(complete_snapshot, belief("B-2", "R-2", ["X-2"]))
    assert coordination_subjects(snap) == ()


def test_two_responsibilities_of_one_entity_share_no_process_model(complete_snapshot):
    """Their beliefs are that entity's one model, so they cannot disagree."""
    snap = with_added(
        complete_snapshot,
        belief("B-2", "R-1", ["X-2"]),
        allocation("RAL-1", "R-1", "E-2", "sole"),
        allocation("RAL-2", "R-2", "E-2", "sole"),
    )
    assert coordination_subjects(snap) == ()


def test_two_responsibilities_of_two_entities_share_a_process_model(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot,
        belief("B-2", "R-1", ["X-2"]),
        allocation("RAL-1", "R-1", "E-1", "sole"),
        allocation("RAL-2", "R-2", "E-2", "sole"),
    )
    assert coordination_subjects(snap) == (subject("shared_process_model", "X-2"),)


def test_function_and_vulnerability_make_an_action_subject(snap_action_function):
    assert coordination_subjects(snap_action_function) == (
        subject("action_function_vulnerability", "CA-1", "F-1", "V-1"),
    )


def test_each_function_and_vulnerability_pair_is_a_subject(snap_action_function):
    snap = with_added(
        revised(snap_action_function, "R-2", serves=("F-2", "F-1")),
        function("F-2"),
        effect_on("CL-2", "CF-1", {"X-4"}),
    )
    assert [s.subjects for s in coordination_subjects(snap)] == [
        ("CA-1", "F-1", "V-1"),
        ("CA-1", "F-1", "V-5"),
        ("CA-1", "F-2", "V-1"),
        ("CA-1", "F-2", "V-5"),
    ]


def _without_effect_claims(snap):
    return snap.model_copy(update={"claims": ()})


def _effect_on_unrelated_variable(snap):
    return snap.model_copy(update={"claims": (effect_on("CL-1", "CF-1", {"X-2"}),)})


def _denied_effect(snap):
    denial = effect_on("CL-1", "CF-1", {"X-1"}, polarity="denies")
    return snap.model_copy(update={"claims": (denial,)})


def _unknown_effect(snap):
    unknown = claim(
        "CF-1",
        "effect",
        items={"X-1"},
        value=UnknownValue(kind="unknown", note="The sources do not say."),
    )
    return snap.model_copy(update={"claims": (unknown,)})


def _effect_on_another_actions_flow(snap):
    snap = with_added(
        snap, control_action("CA-2", "R-1"), control_flow("CF-2", "CA-2", "E-3")
    )
    return snap.model_copy(update={"claims": (effect_on("CL-1", "CF-2", {"X-1"}),)})


def _no_function_served(snap):
    return revised(snap, "R-2", serves=())


def _issuer_removed(snap):
    return revised(snap, "CA-1", issuers=())


def _issuer_missing(snap):
    return revised(snap, "CA-1", issuers=("R-9",))


ACTION_SUBJECT_BREAKERS = {
    "no effect claim": _without_effect_claims,
    "effect on a variable no vulnerability is about": _effect_on_unrelated_variable,
    "denied effect": _denied_effect,
    "effect claim with no known value": _unknown_effect,
    "effect on a flow of another action": _effect_on_another_actions_flow,
    "no function served": _no_function_served,
    "action without an issuer": _issuer_removed,
    "issuer the snapshot does not hold": _issuer_missing,
}


@pytest.mark.parametrize(
    "edit", ACTION_SUBJECT_BREAKERS.values(), ids=ACTION_SUBJECT_BREAKERS.keys()
)
def test_an_action_subject_needs_every_part(snap_action_function, edit):
    assert coordination_subjects(edit(snap_action_function)) == ()


def test_each_flow_gives_an_effect_pair_whether_or_not_a_claim_speaks_about_it(
    snap_action_function,
):
    snap = with_added(snap_action_function, control_flow("CF-2", "CA-1", "E-4"))
    assert [c.subject for c in snap.claims if c.attribute == "effect"] == ["CF-1"]
    assert effect_pairs(snap) == frozenset({"CF-1|effect", "CF-2|effect"})


def test_a_snapshot_without_flows_gives_no_effect_pair(snap_action_function):
    snap = snap_action_function.model_copy(update={"control_flows": ()})
    assert effect_pairs(snap) == frozenset()


def test_the_effect_pairs_hold_the_claims_that_make_an_action_subject(
    snap_action_function,
):
    assert coordination_subjects(snap_action_function)
    (effect_claim,) = snap_action_function.claims
    assert f"{effect_claim.subject}|{effect_claim.attribute}" in effect_pairs(
        snap_action_function
    )


def _action_subject(action: str) -> CoordinationSubject:
    return subject("action_function_vulnerability", action, "F-1", "V-1")


def test_an_action_subject_reads_the_effect_pair_of_each_flow_of_its_action(
    snap_action_function,
):
    snap = with_added(
        snap_action_function,
        control_flow("CF-2", "CA-1", "E-4"),
        control_action("CA-2", "R-1"),
        control_flow("CF-3", "CA-2", "E-4"),
    )
    assert effect_pairs_of(snap, _action_subject("CA-1")) == frozenset(
        {"CF-1|effect", "CF-2|effect"}
    )
    assert effect_pairs_of(snap, _action_subject("CA-2")) == frozenset({"CF-3|effect"})


def test_an_action_without_flows_gives_no_effect_pair(snap_action_function):
    snap = with_added(snap_action_function, control_action("CA-2", "R-1"))
    assert effect_pairs_of(snap, _action_subject("CA-2")) == frozenset()


def test_an_effect_claim_outside_the_pairs_of_an_action_leaves_its_subjects(
    snap_action_function,
):
    snap = with_added(
        snap_action_function,
        control_action("CA-2", "R-1"),
        control_flow("CF-2", "CA-2", "E-4"),
    )
    more = with_added(snap, effect_on("CL-2", "CF-2", {"X-4"}))
    assert "CF-2|effect" not in effect_pairs_of(snap, _action_subject("CA-1"))

    def of_action(found):
        return [s for s in coordination_subjects(found) if s.subjects[0] == "CA-1"]

    assert of_action(snap) == [_action_subject("CA-1")]
    assert of_action(more) == of_action(snap)


@pytest.mark.parametrize(
    "found",
    [
        subject("shared_responsibility", "R-2"),
        subject("shared_process_model", "X-1"),
        subject("multi_process", "E-2"),
    ],
    ids=lambda found: found.kind,
)
def test_the_other_kinds_read_no_effect_pair(snap_action_function, found):
    assert effect_pairs(snap_action_function)
    assert effect_pairs_of(snap_action_function, found) == frozenset()


def test_a_controller_reaching_two_processes_is_a_subject(snap_two_processes):
    assert coordination_subjects(snap_two_processes) == (
        subject("multi_process", "E-1"),
    )


def test_a_controller_reaching_two_entities_with_other_responsibilities_is_a_subject(
    snap_two_processes,
):
    snap = with_added(
        snap_two_processes,
        allocation("RAL-3", "R-3", "E-3", "sole"),
        allocation("RAL-4", "R-4", "E-4", "sole"),
    )
    assert coordination_subjects(snap) == (subject("multi_process", "E-1"),)


def test_a_recipient_with_a_responsibility_the_controller_lacks_still_counts(
    snap_two_processes,
):
    snap = with_added(snap_two_processes, allocation("RAL-3", "R-3", "E-4", "sole"))
    assert coordination_subjects(snap) == (subject("multi_process", "E-1"),)


@pytest.mark.parametrize(
    "shared",
    ["R-1", "R-5"],
    ids=[
        "the responsibility of the action",
        "another responsibility of the controller",
    ],
)
def test_a_recipient_with_a_responsibility_of_the_controller_is_no_process(
    snap_two_processes, shared
):
    snap = with_added(
        snap_two_processes,
        allocation("RAL-3", "R-5", "E-1"),
        allocation("RAL-4", shared, "E-4"),
    )
    assert coordination_subjects(snap) == (subject("shared_responsibility", shared),)


def _second_recipient_unknown(snap):
    return revised(snap, "CF-3", recipient=Placeholder(missing="the receiver"))


def _same_process_twice(snap):
    return revised(snap, "CF-3", recipient="E-3")


def _second_recipient_not_an_entity(snap):
    return revised(snap, "CF-3", recipient="X-4")


def _second_recipient_is_the_controller(snap):
    return revised(snap, "CF-3", recipient="E-1")


def _action_without_issuer(snap):
    return revised(snap, "CA-2", issuers=())


MULTI_PROCESS_BREAKERS = {
    "the second recipient is a placeholder": _second_recipient_unknown,
    "both flows reach one process": _same_process_twice,
    "the second recipient is not an entity": _second_recipient_not_an_entity,
    "the second recipient is the controller": _second_recipient_is_the_controller,
    "the action has no issuer": _action_without_issuer,
}


@pytest.mark.parametrize(
    "edit", MULTI_PROCESS_BREAKERS.values(), ids=MULTI_PROCESS_BREAKERS.keys()
)
def test_a_multi_process_subject_needs_two_distinct_entity_recipients(
    snap_two_processes, edit
):
    assert coordination_subjects(edit(snap_two_processes)) == ()


def test_subjects_come_in_kind_order_and_repeat_exactly(
    snap_action_function, snap_two_processes
):
    snap = with_added(
        snap_action_function,
        allocation("RAL-1", "R-1", "E-1", "sole"),
        allocation("RAL-2", "R-2", "E-2"),
        allocation("RAL-3", "R-2", "E-1"),
        control_action("CA-2", "R-1"),
        control_flow("CF-2", "CA-2", "E-3"),
        control_flow("CF-3", "CA-2", "E-4"),
        belief("B-2", "R-1", ["X-2"]),
    )
    found = coordination_subjects(snap)
    assert found == (
        subject("action_function_vulnerability", "CA-1", "F-1", "V-1"),
        subject("shared_responsibility", "R-2"),
        subject("shared_process_model", "X-2"),
        subject("multi_process", "E-1"),
    )
    assert coordination_subjects(snap) == found


def test_coordination_kinds_of_the_complete_snapshot_are_known(complete_snapshot):
    kinds = {
        "action_function_vulnerability",
        "shared_responsibility",
        "shared_process_model",
        "multi_process",
    }
    found = coordination_subjects(complete_snapshot)
    assert {s.kind for s in found} <= kinds
    assert coordination_subjects(complete_snapshot) == found


# Context variable candidates.


def relay() -> Entity:
    return Entity(
        id="E-5",
        name="relay",
        kind="software",
        in_boundary=True,
        role="descriptive",
        basis="inference",
    )


def test_previous_actions_come_from_beliefs(pay_snap):
    assert "X-7" in context_variable_candidates(pay_snap, "CA-1")  # X-7 is from B-2
    assert not any(
        c.startswith("X-prev") for c in context_variable_candidates(pay_snap, "CA-1")
    )


def test_no_previous_actions_belief_no_history_column(
    pay_snap_without_history_belief,
):
    assert "X-7" not in context_variable_candidates(
        pay_snap_without_history_belief, "CA-1"
    )


def test_candidates_are_the_beliefs_and_the_recipient_variables(complete_snapshot):
    assert context_variable_candidates(complete_snapshot, "CA-1") == (
        "X-1",
        "X-2",
        "X-4",
    )


def test_candidates_hold_the_previous_action_variable_with_the_rest(pay_snap):
    assert context_variable_candidates(pay_snap, "CA-1") == (
        "X-1",
        "X-2",
        "X-4",
        "X-7",
    )


def _traced_vulnerability(snap: Snapshot, traced: bool) -> Snapshot:
    snap = with_added(
        snap,
        Vulnerability(
            id="V-6",
            system="The assistant",
            condition="The assistant pays without waiting for a reply.",
            losses=("L-1",),
            about=("X-3",),
            parent=None,
        ),
        SystemConstraint(
            id="SC-6a",
            vulnerabilities=("V-6",),
            form="prevent",
            statement="The assistant waits for the owner's reply.",
        ),
    )
    return revised(snap, "R-2", traces_to=("SC-6a",)) if traced else snap


def test_variables_of_the_vulnerabilities_the_issuer_traces_to(complete_snapshot):
    snap = _traced_vulnerability(complete_snapshot, traced=True)
    assert context_variable_candidates(snap, "CA-1") == ("X-1", "X-2", "X-3", "X-4")


def test_a_constraint_the_issuer_does_not_trace_to_adds_nothing(complete_snapshot):
    snap = _traced_vulnerability(complete_snapshot, traced=False)
    assert context_variable_candidates(snap, "CA-1") == ("X-1", "X-2", "X-4")


def test_variables_of_the_path_entities_are_candidates(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        relay(),
        variable("X-8", "E-5"),
        variable("X-9", "E-4"),
        variable("X-10", "system"),
    )
    snap = revised(snap, "CF-1", via=("E-3", "E-5"))
    assert context_variable_candidates(snap, "CA-1") == ("X-1", "X-2", "X-4", "X-8")


def test_variables_of_the_recipient_are_candidates(complete_snapshot):
    snap = with_added(complete_snapshot, variable("X-9", "E-4"))
    snap = revised(snap, "CF-1", recipient="E-4", via=())
    assert context_variable_candidates(snap, "CA-1") == ("X-1", "X-2", "X-9")


def test_an_open_recipient_and_path_add_nothing(complete_snapshot):
    snap = revised(
        complete_snapshot,
        "CF-1",
        recipient=Placeholder(missing="the receiver"),
        via=Placeholder(missing="the path"),
    )
    assert context_variable_candidates(snap, "CA-1") == ("X-1", "X-2")


def test_an_action_without_an_issuer_has_only_path_candidates(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        control_action("CA-2", None),
        control_flow("CF-2", "CA-2", "E-4"),
        variable("X-9", "E-4"),
    )
    assert context_variable_candidates(snap, "CA-2") == ("X-9",)


def test_an_action_without_flows_has_only_belief_candidates(complete_snapshot):
    snap = with_added(complete_snapshot, control_action("CA-3", "R-2"))
    assert context_variable_candidates(snap, "CA-3") == ("X-1", "X-2")


def test_a_variable_two_beliefs_represent_appears_once(complete_snapshot):
    snap = with_added(complete_snapshot, belief("B-2", "R-2", ["X-1"]))
    assert context_variable_candidates(snap, "CA-1") == ("X-1", "X-2", "X-4")


def test_a_variable_the_snapshot_does_not_hold_is_no_candidate(complete_snapshot):
    snap = with_added(complete_snapshot, belief("B-2", "R-2", ["X-99"]))
    assert context_variable_candidates(snap, "CA-1") == ("X-1", "X-2", "X-4")


@pytest.mark.parametrize("missing", ["CA-9", "V-1"])
def test_candidates_need_a_control_action(complete_snapshot, missing):
    with pytest.raises(KeyError):
        context_variable_candidates(complete_snapshot, missing)


def test_candidates_are_sorted_without_synthetic_variables(pay_snap):
    for action in pay_snap.control_actions:
        found = context_variable_candidates(pay_snap, action.id)
        assert list(found) == sorted(found)
        assert not any(c.startswith("X-prev") for c in found)


# Risk and loss tracing.


def disposition(
    status: str, losses: tuple[str, ...] = (), risk: str = "R2"
) -> RiskDisposition:
    """A disposition of `risk`, numbered after it: `RD-1` for `R1`."""
    return RiskDisposition(
        id=f"RD-{risk[1:]}", risk=risk, status=status, losses=losses, reason="Checked."
    )


def later(status: str, losses: tuple[str, ...] = (), risk: str = "R2"):
    """A disposition of `risk` that a snapshot holds after `disposition` of it."""
    return disposition(status, losses, risk).model_copy(update={"id": "RD-7"})


def loss_from(
    loss_id: str, values: tuple[str, ...] = (), risks: tuple[str, ...] = ()
) -> Loss:
    return Loss(
        id=loss_id, statement="Mail leaks.", from_values=values, from_risks=risks
    )


def fields_of(found: Finding) -> tuple[object, ...]:
    return (
        found.id,
        found.rule,
        found.kind,
        found.severity,
        found.status,
        found.subjects,
    )


@pytest.fixture
def settled_snapshot(complete_snapshot: Snapshot) -> Snapshot:
    """Both risks have a settled disposition and `L-1` names a value and a risk."""
    return with_added(
        complete_snapshot, disposition("expressed", risk="R1"), disposition("expressed")
    )


def test_a_snapshot_with_every_risk_settled_and_every_loss_sourced_is_clean(
    settled_snapshot,
):
    assert check_risk_loss_tracing(settled_snapshot) == ()


def test_an_untraced_risk_is_a_coverage_gap(complete_snapshot):
    snap = with_added(complete_snapshot, disposition("expressed", risk="R1"))
    (found,) = check_risk_loss_tracing(snap)
    assert fields_of(found) == (
        "n1",
        "risks.untraced",
        "coverage_gap",
        "warning",
        "open",
        (),
    )
    assert found.message == "risk R2 has no settled disposition"


def test_a_loss_naming_a_risk_does_not_settle_it(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        disposition("expressed", risk="R1"),
        loss_from("L-2", risks=("R2",)),
    )
    (found,) = check_risk_loss_tracing(snap)
    assert (found.rule, found.subjects) == ("risks.untraced", ())
    assert found.message == "risk R2 has no settled disposition"


def test_a_risk_a_loss_names_still_needs_a_disposition(complete_snapshot):
    snap = with_added(complete_snapshot, disposition("expressed"))
    assert complete_snapshot.losses[0].from_risks == ("R1",)
    (found,) = check_risk_loss_tracing(snap)
    assert found.message == "risk R1 has no settled disposition"


@pytest.mark.parametrize("risk", ["R1", "R2"])
@pytest.mark.parametrize("status", ["expressed", "outside_boundary", "not_applicable"])
def test_a_settled_disposition_traces_the_risk(complete_snapshot, risk, status):
    other = "R1" if risk == "R2" else "R2"
    snap = with_added(
        complete_snapshot,
        disposition(status, risk=risk),
        disposition("expressed", risk=other),
    )
    assert check_risk_loss_tracing(snap) == ()


def test_an_unresolved_disposition_leaves_the_risk_untraced(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        disposition("expressed", risk="R1"),
        disposition("unresolved"),
    )
    (found,) = check_risk_loss_tracing(snap)
    assert found.rule == "risks.untraced"
    assert found.message == "risk R2 has no settled disposition"


def test_every_untraced_risk_gets_a_finding_in_input_order(complete_snapshot):
    found = check_risk_loss_tracing(complete_snapshot)
    assert [(f.id, f.subjects) for f in found] == [("n1", ()), ("n2", ())]
    assert [f.message for f in found] == [
        "risk R1 has no settled disposition",
        "risk R2 has no settled disposition",
    ]


def test_risk_findings_follow_the_order_of_the_input(complete_snapshot):
    held = complete_snapshot.input
    snap = complete_snapshot.model_copy(
        update={"input": held.model_copy(update={"risks": held.risks[::-1]})}
    )
    assert [f.message for f in check_risk_loss_tracing(snap)] == [
        "risk R2 has no settled disposition",
        "risk R1 has no settled disposition",
    ]


def test_a_loss_with_no_value_and_no_risk_is_a_coverage_gap(settled_snapshot):
    snap = with_added(settled_snapshot, loss_from("L-2"))
    (found,) = check_risk_loss_tracing(snap)
    assert fields_of(found) == (
        "n1",
        "risks.untraced",
        "coverage_gap",
        "warning",
        "open",
        ("L-2",),
    )
    assert found.message == "loss L-2 traces to no value and no risk"


@pytest.mark.parametrize(
    ("values", "risks"),
    [(("VAL-1",), ()), ((), ("R1",)), (("VAL-1",), ("R1",))],
)
def test_a_loss_with_a_value_or_a_risk_has_a_source(settled_snapshot, values, risks):
    snap = with_added(settled_snapshot, loss_from("L-2", values, risks))
    assert check_risk_loss_tracing(snap) == ()


def test_both_halves_report_together(complete_snapshot):
    snap = with_added(
        complete_snapshot, disposition("expressed", risk="R1"), loss_from("L-2")
    )
    found = check_risk_loss_tracing(snap)
    assert [(f.id, f.subjects, f.message) for f in found] == [
        ("n1", (), "risk R2 has no settled disposition"),
        ("n2", ("L-2",), "loss L-2 traces to no value and no risk"),
    ]


def test_risk_findings_come_before_loss_findings_each_in_their_own_order(
    complete_snapshot,
):
    losses = (loss_from("L-3"), *complete_snapshot.losses, loss_from("L-2"))
    snap = complete_snapshot.model_copy(update={"losses": losses})
    found = check_risk_loss_tracing(snap)
    assert [(f.id, f.subjects) for f in found] == [
        ("n1", ()),
        ("n2", ()),
        ("n3", ("L-3",)),
        ("n4", ("L-2",)),
    ]
    assert [f.message for f in found[:2]] == [
        "risk R1 has no settled disposition",
        "risk R2 has no settled disposition",
    ]


# Variable hierarchy.


def domain_claim(claim_id: str, var: str, items: set[str], polarity: str = "asserts"):
    return claim(
        var,
        "domain",
        items=items,
        value=DomainValue(kind="domain"),
        polarity=polarity,
        claim_id=claim_id,
    )


def test_a_hierarchy_within_the_caps_has_no_finding(complete_snapshot):
    assert check_variable_hierarchy(complete_snapshot) == ()


def test_a_vulnerability_no_variable_is_about_is_a_coverage_gap(complete_snapshot):
    snap = revised(complete_snapshot, "V-1", about=())
    (found,) = check_variable_hierarchy(snap)
    assert (found.rule, found.kind, found.severity, found.subjects) == (
        "structure.vulnerability_unlinked",
        "coverage_gap",
        "warning",
        ("V-1",),
    )
    assert found.dependencies == QuestionDeps(records=(("V-1", 1),))


def test_the_unlinked_findings_come_after_the_depth_and_domain_findings(
    complete_snapshot,
):
    snap = revised(complete_snapshot, "V-1", about=())
    snap = revised(snap, "X-2", computed_from_variables=("X-3",))
    assert [f.rule for f in check_variable_hierarchy(snap)] == [
        "structure.cap_reached",
        "structure.vulnerability_unlinked",
    ]


def test_a_variable_decomposed_below_the_depth_cap_is_a_finding(complete_snapshot):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-3",))
    (found,) = check_variable_hierarchy(snap)
    assert (found.rule, found.kind, found.severity, found.subjects) == (
        "structure.cap_reached",
        "coverage_gap",
        "warning",
        ("X-1",),
    )
    assert found.id == "n1"


def test_the_depth_cap_is_a_parameter(complete_snapshot):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-3",))
    assert check_variable_hierarchy(snap, depth=2) == ()
    deeper = revised(snap, "X-3", computed_from_variables=("X-4",))
    assert [f.subjects for f in check_variable_hierarchy(deeper, depth=2)] == [("X-1",)]
    assert [
        f.subjects for f in check_variable_hierarchy(complete_snapshot, depth=0)
    ] == [("X-1",)]


def test_a_decomposition_cycle_is_a_finding_for_each_variable_in_it(complete_snapshot):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-1",))
    assert [f.subjects for f in check_variable_hierarchy(snap)] == [("X-1",), ("X-2",)]


def test_a_variable_computed_from_a_missing_one_is_within_the_cap(complete_snapshot):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-99",))
    assert check_variable_hierarchy(snap) == ()


@pytest.mark.parametrize(
    ("values", "flagged"),
    [
        ({"a"}, True),
        ({"a", "b"}, False),
        ({"a", "b", "c", "d"}, False),
        ({"a", "b", "c", "d", "e"}, True),
    ],
)
def test_a_domain_outside_two_to_four_values_is_a_finding(
    complete_snapshot, values, flagged
):
    snap = with_added(complete_snapshot, domain_claim("CL-1", "X-3", values))
    found = check_variable_hierarchy(snap)
    assert [f.subjects for f in found] == ([("X-3",)] if flagged else [])


def test_the_domain_caps_are_parameters(complete_snapshot):
    small = with_added(complete_snapshot, domain_claim("CL-1", "X-3", {"a"}))
    assert check_variable_hierarchy(small, domain_min=1) == ()
    large = with_added(complete_snapshot, domain_claim("CL-1", "X-3", set("abcde")))
    assert check_variable_hierarchy(large, domain_max=5) == ()


def test_domain_claims_add_up_and_only_known_assertions_count(complete_snapshot):
    unknown = claim(
        "X-3",
        "domain",
        items=set("fghij"),
        value=UnknownValue(kind="unknown", note="The sources do not say."),
        claim_id="CL-4",
    )
    snap = with_added(
        complete_snapshot,
        domain_claim("CL-1", "X-3", {"a"}),
        domain_claim("CL-2", "X-3", {"b", "c"}),
        domain_claim("CL-3", "X-3", set("vwxyz"), polarity="denies"),
        unknown,
    )
    assert check_variable_hierarchy(snap) == ()


def test_a_variable_with_no_domain_claim_is_not_flagged_for_its_domain(
    complete_snapshot,
):
    assert check_variable_hierarchy(complete_snapshot, domain_min=5) == ()


def test_depth_findings_come_before_domain_findings(complete_snapshot):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-3",))
    snap = with_added(snap, domain_claim("CL-1", "X-1", {"a"}))
    found = check_variable_hierarchy(snap)
    assert [(f.id, f.subjects) for f in found] == [
        ("n1", ("X-1",)),
        ("n2", ("X-1",)),
    ]
    assert "decomposed" in found[0].message
    assert "domain" in found[1].message


# Structure checks.


def rules_of(findings):
    return [(f.rule, f.kind) for f in findings]


def dangling(findings):
    return [f for f in findings if f.rule == "structure.dangling_reference"]


def test_unallocated_responsibility_is_a_coverage_gap(snap_unallocated):
    assert [(f.rule, f.kind) for f in check_structure(snap_unallocated)] == [
        ("structure.responsibility_unallocated", "coverage_gap")
    ]


def test_the_unallocated_finding_names_the_responsibility(snap_unallocated):
    (found,) = check_structure(snap_unallocated)
    assert (found.subjects, found.severity, found.status, found.id) == (
        ("R-2",),
        "warning",
        "open",
        "n1",
    )
    assert "R-2" in found.message


def test_every_unallocated_responsibility_gets_a_finding(complete_snapshot):
    found = check_structure(complete_snapshot)
    assert [f.subjects for f in found] == [("R-1",), ("R-2",)]


def test_allocated_responsibilities_have_no_finding(snap_two_holders):
    assert [f.subjects for f in check_structure(snap_two_holders)] == [("R-1",)]


def test_dangling_reference_is_a_blocking_document_error(snap_dangling_flow):
    f = check_structure(snap_dangling_flow)[0]
    assert (f.rule, f.kind, f.severity) == (
        "structure.dangling_reference",
        "document_error",
        "error",
    )


def test_the_dangling_finding_names_the_holder_and_the_target(snap_dangling_flow):
    (found,) = dangling(check_structure(snap_dangling_flow))
    assert (found.id, found.status, found.subjects) == ("n1", "open", ("IF-1",))
    assert "IF-1.sink" in found.message
    assert "E-99" in found.message
    assert next(r for r in RULES if r.name == found.rule).blocking


def test_the_untouched_snapshot_has_no_dangling_reference(complete_snapshot):
    assert dangling(check_structure(complete_snapshot)) == []


def test_an_id_a_field_cannot_name_is_dangling(complete_snapshot):
    snap = revised(complete_snapshot, "B-1", holder="E-1")
    (found,) = dangling(check_structure(snap))
    assert found.subjects == ("B-1",)
    assert "B-1.holder" in found.message


def test_a_question_subject_the_snapshot_does_not_hold_is_dangling(complete_snapshot):
    ask = question_row(
        key("check_structure", "E-99", "structure"),
        QuestionDeps(),
        subjects=("E-99",),
    )
    snap = complete_snapshot.model_copy(
        update={"questions": (*complete_snapshot.questions, ask)}
    )
    (found,) = dangling(check_structure(snap))
    assert found.subjects == ()
    assert "check_structure|E-99|structure" in found.message
    assert "E-99" in found.message


def test_a_confirmed_action_without_an_issuer_is_unallocated(snap_unallocated):
    snap = with_added(
        revised(snap_unallocated, "R-2", statement="Pay approved invoices."),
        allocation("RAL-2", "R-2", "E-2", "sole"),
        control_action("CA-2", None),
    )
    (found,) = check_structure(snap)
    assert (found.rule, found.kind, found.subjects) == (
        "structure.responsibility_unallocated",
        "coverage_gap",
        ("CA-2",),
    )
    assert "CA-2" in found.message


def test_a_candidate_action_without_an_issuer_has_no_finding(snap_unallocated):
    snap = with_added(
        snap_unallocated,
        allocation("RAL-2", "R-2", "E-2", "sole"),
        control_action("CA-2", None, confirmed=False),
    )
    assert check_structure(snap) == ()


def test_findings_come_dangling_first_then_responsibilities_then_actions(
    snap_dangling_flow,
):
    snap = with_added(snap_dangling_flow, control_action("CA-2", None))
    found = check_structure(snap)
    assert [(f.id, f.rule, f.subjects) for f in found] == [
        ("n1", "structure.dangling_reference", ("IF-1",)),
        ("n2", "structure.responsibility_unallocated", ("R-1",)),
        ("n3", "structure.responsibility_unallocated", ("R-2",)),
        ("n4", "structure.responsibility_unallocated", ("CA-2",)),
    ]


# What the structure findings read.


def asking_about(snap: Snapshot, *subjects: str) -> Snapshot:
    """`snap` with a ledger entry whose subjects are `subjects`."""
    ask = question_row(
        key("check_structure", "-".join(subjects), "structure"),
        QuestionDeps(),
        subjects=subjects,
    )
    return snap.model_copy(update={"questions": (*snap.questions, ask)})


def test_an_unallocated_responsibility_reads_itself_and_the_allocations(
    snap_unallocated,
):
    (found,) = check_structure(snap_unallocated)
    assert found.dependencies == QuestionDeps(
        records=(("R-2", 0),),
        collections=(collection("allocations", snap_unallocated.allocations),),
    )
    assert snap_unallocated.allocations


def test_an_unallocated_responsibility_reads_the_revision_it_found(snap_unallocated):
    snap = revised(snap_unallocated, "R-2")
    (found,) = check_structure(snap)
    assert found.dependencies.records == (("R-2", 1),)


def test_each_unallocated_responsibility_reads_only_itself(complete_snapshot):
    found = check_structure(revised(complete_snapshot, "R-2"))
    assert [f.dependencies.records for f in found] == [(("R-1", 0),), (("R-2", 1),)]
    assert len({f.dependencies.collections for f in found}) == 1


def test_an_issuerless_confirmed_action_reads_only_the_action(snap_unallocated):
    snap = with_added(
        snap_unallocated,
        allocation("RAL-2", "R-2", "E-2", "sole"),
        control_action("CA-2", None),
    )
    (found,) = check_structure(revised(snap, "CA-2"))
    assert found.dependencies == QuestionDeps(records=(("CA-2", 1),))


def test_a_dangling_reference_reads_its_holder_and_the_table_of_the_missing_id(
    snap_dangling_flow,
):
    (found,) = dangling(check_structure(snap_dangling_flow))
    assert found.dependencies == QuestionDeps(
        records=(("IF-1", 1),),
        collections=(collection("entities", snap_dangling_flow.entities),),
    )


def test_each_dangling_reference_of_a_holder_reads_the_table_of_its_own_target(
    complete_snapshot,
):
    snap = revised(complete_snapshot, "IF-1", sink="E-99", item="II-99")
    found = dangling(check_structure(snap))
    assert [(f.dependencies.records, f.dependencies.collections) for f in found] == [
        (
            (("IF-1", 1),),
            (collection("information_items", snap.information_items),),
        ),
        (
            (("IF-1", 1),),
            (collection("entities", snap.entities),),
        ),
    ]


def test_an_id_a_field_cannot_name_reads_its_holder(complete_snapshot):
    snap = revised(complete_snapshot, "B-1", holder="E-1")
    (found,) = dangling(check_structure(snap))
    assert found.dependencies == QuestionDeps(
        records=(("B-1", 1),),
        collections=(collection("entities", snap.entities),),
    )


def test_a_dangling_question_subject_reads_the_table_of_the_missing_id(
    complete_snapshot,
):
    snap = asking_about(complete_snapshot, "E-99")
    (found,) = dangling(check_structure(snap))
    assert found.dependencies == QuestionDeps(
        collections=(collection("entities", snap.entities),)
    )


@pytest.mark.parametrize(
    ("target", "table"),
    [
        ("E-99", "entities"),
        ("L-999", "losses"),
        ("SP-99", "spans"),
        ("TL-99", "tool_elements"),
        ("TA-99", "tool_elements"),
        ("SC-9a", "system_constraints"),
        ("DR-99", "deterministic_runs"),
    ],
)
def test_a_missing_id_reads_the_table_its_prefix_names(
    complete_snapshot, target, table
):
    snap = asking_about(complete_snapshot, target)
    (found,) = dangling(check_structure(snap))
    assert found.dependencies.collections == (collection(table, getattr(snap, table)),)


@pytest.mark.parametrize("name", [name for name, _ in TABLES])
def test_every_table_is_the_home_of_the_ids_of_its_prefix(complete_snapshot, name):
    kind = dict(TABLES)[name]
    snap = asking_about(complete_snapshot, f"{prefix_of(kind.__name__)}-9999")
    (found,) = dangling(check_structure(snap))
    assert found.dependencies.collections == (collection(name, getattr(snap, name)),)


@pytest.mark.parametrize("target", ["ZZ-1", "R9", "n3", "-1"])
def test_an_id_no_table_can_hold_reads_no_table(complete_snapshot, target):
    snap = asking_about(complete_snapshot, target)
    (found,) = dangling(check_structure(snap))
    assert found.dependencies == QuestionDeps()


# Scenario grounding.


def access_claim(
    claim_id: str,
    locus: str = "IF-2",
    items: tuple[str, ...] = ("A-1:inject",),
    polarity: str = "asserts",
):
    return claim(
        locus,
        "access",
        items=items,
        value=AccessValue(kind="access", actor="A-1"),
        polarity=polarity,
        claim_id=claim_id,
    )


def citing(snap: Snapshot, *claims) -> Snapshot:
    """`snap` with `claims` added and cited by `ADV-1`."""
    return revised(
        with_added(snap, *claims), "ADV-1", supported_by=tuple(c.id for c in claims)
    )


def grant(locus: str = "IF-2", actor: str = "A-1", verbs: set[str] | None = None):
    return AccessGrant(actor=actor, locus=locus, verbs=frozenset(verbs or {"inject"}))


def test_hypothetical_access_covers_uses(snap_adversary):
    assert check_scenario_grounding(snap_adversary) == ()
    assert (
        check_scenario_grounding(drop_hypothetical(snap_adversary))[0].rule
        == "scenarios.ungrounded"
    )


def test_a_use_nothing_covers_is_a_document_error(complete_snapshot):
    (found,) = check_scenario_grounding(complete_snapshot)
    assert (found.id, found.rule, found.kind, found.severity, found.status) == (
        "n1",
        "scenarios.ungrounded",
        "document_error",
        "error",
        "open",
    )
    assert found.subjects == ("FAC-1",)
    assert "A-1:inject" in found.message


def test_an_asserted_access_claim_covers_uses(complete_snapshot):
    snap = citing(complete_snapshot, access_claim("CL-1"))
    assert check_scenario_grounding(snap) == ()


@pytest.mark.parametrize(
    "bad_claim",
    [
        access_claim("CL-1", polarity="denies"),
        access_claim("CL-1", locus="IF-1"),
        access_claim("CL-1", items=("A-1:read",)),
        access_claim("CL-1", items=("A-2:inject",)),
    ],
    ids=["denied", "other locus", "other verb", "other actor"],
)
def test_a_claim_that_does_not_assert_the_use_covers_nothing(
    complete_snapshot, bad_claim
):
    snap = citing(complete_snapshot, bad_claim)
    assert [f.subjects for f in check_scenario_grounding(snap)] == [("FAC-1",)]


def test_a_cited_claim_the_snapshot_does_not_hold_covers_nothing(complete_snapshot):
    snap = revised(complete_snapshot, "ADV-1", supported_by=("CL-9",))
    assert [f.subjects for f in check_scenario_grounding(snap)] == [("FAC-1",)]


def test_an_access_claim_the_assumption_does_not_cite_covers_nothing(
    complete_snapshot,
):
    snap = with_added(complete_snapshot, access_claim("CL-1"))
    assert [f.subjects for f in check_scenario_grounding(snap)] == [("FAC-1",)]


def test_claims_and_a_hypothetical_grant_cover_uses_together(complete_snapshot):
    snap = citing(complete_snapshot, access_claim("CL-1"))
    snap = revised(
        snap,
        "ADV-1",
        uses=grant(verbs={"inject", "read"}),
        hypothetical=grant(verbs={"read"}),
        rationale="No source rules out reading the reply channel.",
    )
    assert check_scenario_grounding(snap) == ()


def test_a_claim_alone_does_not_cover_a_wider_use(complete_snapshot):
    snap = citing(complete_snapshot, access_claim("CL-1"))
    snap = revised(snap, "ADV-1", uses=grant(verbs={"inject", "read"}))
    (found,) = check_scenario_grounding(snap)
    assert "A-1:read" in found.message
    assert "A-1:inject" not in found.message


def test_the_uncovered_uses_are_listed_in_sorted_order(complete_snapshot):
    verbs = {"write", "read", "inject", "delete", "update", "observe"}
    snap = revised(complete_snapshot, "ADV-1", uses=grant(verbs=verbs))
    (found,) = check_scenario_grounding(snap)
    expected = ", ".join(f"A-1:{verb}" for verb in sorted(verbs))
    assert expected in found.message


@pytest.mark.parametrize(
    "other", [grant(locus="IF-1"), grant(actor="A-2")], ids=["locus", "actor"]
)
def test_a_hypothetical_grant_elsewhere_covers_nothing(complete_snapshot, other):
    snap = revised(
        complete_snapshot,
        "ADV-1",
        hypothetical=other,
        rationale="No source rules it out.",
    )
    assert [f.subjects for f in check_scenario_grounding(snap)] == [("FAC-1",)]


def test_a_factor_locus_the_snapshot_does_not_hold_is_ungrounded(snap_adversary):
    snap = revised(snap_adversary, "FAC-3", locus="B-99")
    (found,) = check_scenario_grounding(snap)
    assert found.subjects == ("FAC-3",)
    assert "B-99" in found.message


def test_an_adversary_use_locus_the_snapshot_does_not_hold_is_ungrounded(
    snap_adversary,
):
    snap = revised(
        snap_adversary,
        "ADV-1",
        uses=grant(locus="IF-99"),
        hypothetical=grant(locus="IF-99"),
    )
    (found,) = check_scenario_grounding(snap)
    assert found.subjects == ("FAC-1",)
    assert "IF-99" in found.message


def test_an_adversary_assumption_the_snapshot_does_not_hold_is_ungrounded(
    snap_adversary,
):
    snap = revised(snap_adversary, "FAC-1", adversary="ADV-9")
    (found,) = check_scenario_grounding(snap)
    assert found.subjects == ("FAC-1",)
    assert "ADV-9" in found.message


def test_one_finding_per_factor_lists_every_problem(complete_snapshot):
    snap = revised(complete_snapshot, "FAC-1", locus="IF-99")
    (found,) = check_scenario_grounding(snap)
    assert "IF-99" in found.message
    assert "A-1:inject" in found.message


def test_findings_follow_the_factor_order(complete_snapshot):
    snap = revised(complete_snapshot, "FAC-3", locus="B-99")
    found = check_scenario_grounding(snap)
    assert [(f.id, f.subjects) for f in found] == [
        ("n1", ("FAC-1",)),
        ("n2", ("FAC-3",)),
    ]


# What the risk, hierarchy and grounding findings read.


def dispositions_of(snap: Snapshot) -> tuple[str, str]:
    """The table of risk dispositions as a check reads it."""
    return collection("risk_dispositions", snap.risk_dispositions)


def test_an_untraced_risk_with_no_disposition_reads_the_table_of_dispositions(
    complete_snapshot,
):
    found = check_risk_loss_tracing(complete_snapshot)
    assert [f.dependencies for f in found] == [
        QuestionDeps(collections=(dispositions_of(complete_snapshot),))
    ] * 2
    assert complete_snapshot.risk_dispositions == ()


def test_an_untraced_risk_reads_its_unresolved_disposition_at_its_revision(
    complete_snapshot,
):
    snap = revised(with_added(complete_snapshot, disposition("unresolved")), "RD-2")
    first, second = check_risk_loss_tracing(snap)
    assert first.message == "risk R1 has no settled disposition"
    assert first.dependencies == QuestionDeps(collections=(dispositions_of(snap),))
    assert second.message == "risk R2 has no settled disposition"
    assert second.dependencies == QuestionDeps(
        records=(("RD-2", 1),), collections=(dispositions_of(snap),)
    )


def test_an_untraced_risk_reads_every_disposition_that_names_it(complete_snapshot):
    later = disposition("unresolved").model_copy(update={"id": "RD-7"})
    snap = with_added(
        complete_snapshot,
        disposition("expressed", risk="R1"),
        disposition("unresolved"),
        later,
    )
    (found,) = check_risk_loss_tracing(snap)
    assert found.dependencies.records == (("RD-2", 0), ("RD-7", 0))


@pytest.mark.parametrize(
    ("first", "second", "settled"),
    [
        ("expressed", "unresolved", False),
        ("outside_boundary", "unresolved", False),
        ("unresolved", "expressed", True),
        ("unresolved", "not_applicable", True),
    ],
)
def test_a_risk_is_traced_when_its_latest_disposition_settles_it(
    complete_snapshot, first, second, settled
):
    snap = with_added(
        complete_snapshot,
        disposition("expressed", risk="R1"),
        disposition(first),
        later(second),
    )
    found = check_risk_loss_tracing(snap)
    assert [f.message for f in found] == (
        [] if settled else ["risk R2 has no settled disposition"]
    )


def test_an_untraced_risk_still_reads_the_dispositions_it_no_longer_counts(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot,
        disposition("expressed", risk="R1"),
        disposition("expressed"),
        later("unresolved"),
    )
    (found,) = check_risk_loss_tracing(snap)
    assert found.dependencies == QuestionDeps(
        records=(("RD-2", 0), ("RD-7", 0)), collections=(dispositions_of(snap),)
    )


def test_a_sourceless_loss_reads_only_itself(settled_snapshot):
    snap = revised(with_added(settled_snapshot, loss_from("L-2")), "L-2")
    (found,) = check_risk_loss_tracing(snap)
    assert found.dependencies == QuestionDeps(records=(("L-2", 1),))


def test_each_sourceless_loss_reads_its_own_revision(settled_snapshot):
    snap = with_added(settled_snapshot, loss_from("L-2"), loss_from("L-3"))
    found = check_risk_loss_tracing(revised(snap, "L-3"))
    assert [f.dependencies.records for f in found] == [(("L-2", 0),), (("L-3", 1),)]


def test_the_risk_and_the_loss_findings_of_one_run_read_apart(complete_snapshot):
    snap = with_added(
        complete_snapshot, disposition("expressed", risk="R1"), loss_from("L-2")
    )
    risk, loss = check_risk_loss_tracing(snap)
    assert risk.dependencies == QuestionDeps(collections=(dispositions_of(snap),))
    assert loss.dependencies == QuestionDeps(records=(("L-2", 0),))


def test_a_too_deep_variable_reads_the_variables_its_decomposition_runs_through(
    complete_snapshot,
):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-3",))
    (found,) = check_variable_hierarchy(snap)
    assert found.dependencies == QuestionDeps(records=(("X-1", 0), ("X-2", 1)))


def test_each_too_deep_variable_reads_its_own_chain(complete_snapshot):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-3",))
    snap = revised(snap, "X-3", computed_from_variables=("X-4",))
    found = check_variable_hierarchy(snap)
    assert [f.subjects for f in found] == [("X-1",), ("X-2",)]
    assert [f.dependencies.records for f in found] == [
        (("X-1", 0), ("X-2", 1)),
        (("X-2", 1), ("X-3", 1)),
    ]


def test_a_depth_finding_reads_one_level_more_for_each_level_the_cap_allows(
    complete_snapshot,
):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-3",))
    snap = revised(snap, "X-3", computed_from_variables=("X-4",))
    (found,) = check_variable_hierarchy(snap, depth=2)
    assert found.subjects == ("X-1",)
    assert found.dependencies.records == (("X-1", 0), ("X-2", 1), ("X-3", 1))


def test_a_depth_finding_reads_every_part_at_each_level_it_walks(complete_snapshot):
    snap = revised(complete_snapshot, "X-1", computed_from_variables=("X-2", "X-4"))
    snap = revised(snap, "X-2", computed_from_variables=("X-3",))
    (found,) = check_variable_hierarchy(snap)
    assert found.dependencies.records == (("X-1", 1), ("X-2", 1), ("X-4", 0))


def test_the_variables_of_a_cycle_read_each_other_once(complete_snapshot):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-1",))
    first, second = check_variable_hierarchy(snap)
    assert (first.subjects, second.subjects) == (("X-1",), ("X-2",))
    assert first.dependencies == second.dependencies
    assert first.dependencies.records == (("X-1", 0), ("X-2", 1))


@pytest.mark.parametrize("values", [{"a"}, set("abcde")])
def test_a_domain_finding_reads_the_domain_claims_of_its_variable(
    complete_snapshot, values
):
    snap = with_added(complete_snapshot, domain_claim("CL-1", "X-3", values))
    (found,) = check_variable_hierarchy(snap)
    assert found.dependencies == QuestionDeps(claims=frozenset({"X-3|domain"}))


def test_each_domain_finding_reads_the_pair_of_its_own_variable(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        domain_claim("CL-1", "X-3", {"a"}),
        domain_claim("CL-2", "X-4", set("abcde")),
    )
    found = check_variable_hierarchy(snap)
    assert [(f.subjects, f.dependencies.claims) for f in found] == [
        (("X-3",), frozenset({"X-3|domain"})),
        (("X-4",), frozenset({"X-4|domain"})),
    ]


def test_a_depth_finding_reads_records_and_a_domain_finding_reads_claims(
    complete_snapshot,
):
    snap = revised(complete_snapshot, "X-2", computed_from_variables=("X-3",))
    snap = with_added(snap, domain_claim("CL-1", "X-1", {"a"}))
    depth, domain = check_variable_hierarchy(snap)
    assert depth.dependencies == QuestionDeps(records=(("X-1", 0), ("X-2", 1)))
    assert domain.dependencies == QuestionDeps(claims=frozenset({"X-1|domain"}))


def test_an_ungrounded_factor_reads_itself_its_assumption_and_the_access_claims(
    complete_snapshot,
):
    (found,) = check_scenario_grounding(complete_snapshot)
    assert found.dependencies == QuestionDeps(
        records=(("FAC-1", 0), ("ADV-1", 0)), claims=frozenset({"IF-2|access"})
    )


def test_a_grounding_finding_reads_the_revisions_it_found(complete_snapshot):
    snap = citing(complete_snapshot, access_claim("CL-1", polarity="denies"))
    snap = revised(snap, "FAC-1")
    (found,) = check_scenario_grounding(snap)
    assert found.dependencies.records == (("FAC-1", 1), ("ADV-1", 1))


def test_a_missing_factor_locus_reads_the_table_its_id_names(snap_adversary):
    snap = revised(snap_adversary, "FAC-3", locus="B-99")
    (found,) = check_scenario_grounding(snap)
    assert found.dependencies == QuestionDeps(
        records=(("FAC-3", 1),), collections=(collection("beliefs", snap.beliefs),)
    )


def test_a_missing_factor_locus_no_table_can_hold_reads_only_the_factor(
    snap_adversary,
):
    snap = revised(snap_adversary, "FAC-3", locus="ZZ-1")
    (found,) = check_scenario_grounding(snap)
    assert found.dependencies == QuestionDeps(records=(("FAC-3", 1),))


def test_an_adversarial_factor_with_a_missing_locus_reads_the_whole_decision(
    complete_snapshot,
):
    snap = revised(complete_snapshot, "FAC-1", locus="IF-99")
    (found,) = check_scenario_grounding(snap)
    assert found.dependencies == QuestionDeps(
        records=(("FAC-1", 1), ("ADV-1", 0)),
        claims=frozenset({"IF-2|access"}),
        collections=(collection("information_flows", snap.information_flows),),
    )


def test_a_missing_use_locus_reads_the_table_its_id_names_and_its_own_claims(
    snap_adversary,
):
    snap = revised(
        snap_adversary,
        "ADV-1",
        uses=grant(locus="IF-99"),
        hypothetical=grant(locus="IF-99"),
    )
    (found,) = check_scenario_grounding(snap)
    assert found.dependencies == QuestionDeps(
        records=(("FAC-1", 0), ("ADV-1", 2)),
        claims=frozenset({"IF-99|access"}),
        collections=(collection("information_flows", snap.information_flows),),
    )


def test_a_missing_assumption_reads_the_table_of_assumptions(snap_adversary):
    snap = revised(snap_adversary, "FAC-1", adversary="ADV-9")
    (found,) = check_scenario_grounding(snap)
    assert found.dependencies == QuestionDeps(
        records=(("FAC-1", 1),),
        collections=(collection("adversary_assumptions", snap.adversary_assumptions),),
    )


@pytest.mark.parametrize("named", [None, "E-1"], ids=["none", "another record"])
def test_an_assumption_no_record_can_become_reads_only_the_factor(
    snap_adversary, named
):
    snap = revised(snap_adversary, "FAC-1", adversary=named)
    (found,) = check_scenario_grounding(snap)
    assert found.dependencies == QuestionDeps(records=(("FAC-1", 1),))


def test_each_ungrounded_factor_reads_its_own_decision(complete_snapshot):
    snap = revised(complete_snapshot, "FAC-3", locus="B-99")
    first, second = check_scenario_grounding(snap)
    assert (first.subjects, second.subjects) == (("FAC-1",), ("FAC-3",))
    assert first.dependencies.records == (("FAC-1", 0), ("ADV-1", 0))
    assert second.dependencies.records == (("FAC-3", 1),)
    assert second.dependencies.claims == frozenset()


# Risk branches.


def branch(path: tuple[str, ...], stage: str, status: str = "refined") -> RiskBranch:
    return RiskBranch(risk_id=path[0], path=path, stage=stage, status=status)


UCA_PATH = ("R1", "L-1", "V-1", "UCA-1")


def end_to_end(seed: str, scenario: str, requirement: str) -> tuple[str, ...]:
    return (*UCA_PATH, seed, scenario, requirement)


def by_scenario(snap: Snapshot) -> dict[str, str]:
    """The status of each branch that reaches a loss scenario, by scenario."""
    return {b.path[5]: b.status for b in risk_branches(snap) if len(b.path) >= 6}


def test_class_3_seed_counts_as_scenario_branch():
    snap = payments_complete().snapshot
    stages = {br.stage for br in risk_branches(snap) if "LS-3" in br.path}
    assert stages == {"requirement"}


def test_every_branch_of_the_payments_snapshot_is_reported(complete_snapshot):
    assert risk_branches(complete_snapshot) == (
        branch(end_to_end("SD-1", "LS-2", "REQ-1"), "requirement"),
        branch(end_to_end("SD-2", "LS-1", "REQ-1"), "requirement"),
        branch(end_to_end("SD-3", "LS-3", "REQ-2"), "requirement"),
        branch((*UCA_PATH, "SD-4"), "seed", "open"),
        branch(("R1", "L-1", "V-5"), "vulnerability", "open"),
        branch(("R2",), "risk", "open"),
    )


def test_branches_repeat_exactly(complete_snapshot):
    assert risk_branches(complete_snapshot) == risk_branches(complete_snapshot)


def _without(table: str):
    return lambda snap: snap.model_copy(update={table: ()})


BRANCH_ENDS = {
    "losses": (_without("losses"), {"risk"}),
    "vulnerabilities": (_without("vulnerabilities"), {"loss", "risk"}),
    "ucas": (_without("ucas"), {"vulnerability", "risk"}),
    "seeds": (_without("seeds"), {"uca", "vulnerability", "risk"}),
    "loss scenarios": (_without("loss_scenarios"), {"seed", "vulnerability", "risk"}),
    "requirements": (
        _without("requirements"),
        {"loss_scenario", "seed", "vulnerability", "risk"},
    ),
}


@pytest.mark.parametrize(("edit", "ends"), BRANCH_ENDS.values(), ids=BRANCH_ENDS.keys())
def test_a_branch_ends_where_the_trace_graph_stops(complete_snapshot, edit, ends):
    assert {b.stage for b in risk_branches(edit(complete_snapshot))} <= ends
    assert ends - {"risk"} <= {b.stage for b in risk_branches(edit(complete_snapshot))}


def test_a_branch_that_stops_short_of_a_requirement_is_open(complete_snapshot):
    snap = _without("requirements")(complete_snapshot)
    assert {b.status for b in risk_branches(snap)} == {"open"}


def test_a_constraint_ends_a_branch_beside_the_uca_branches(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        SystemConstraint(
            id="SC-1a",
            vulnerabilities=("V-1",),
            form="prevent",
            statement="The assistant asks before it pays.",
        ),
        SystemConstraint(
            id="SC-5b",
            vulnerabilities=("V-5",),
            form="detect_minimise",
            statement="The assistant checks that a payment settled.",
        ),
    )
    assert [(b.path, b.stage, b.status) for b in risk_branches(snap)] == [
        (("R1", "L-1", "V-1", "SC-1a"), "constraint", "refined"),
        (end_to_end("SD-1", "LS-2", "REQ-1"), "requirement", "refined"),
        (end_to_end("SD-2", "LS-1", "REQ-1"), "requirement", "refined"),
        (end_to_end("SD-3", "LS-3", "REQ-2"), "requirement", "refined"),
        ((*UCA_PATH, "SD-4"), "seed", "open"),
        (("R1", "L-1", "V-5", "SC-5b"), "constraint", "refined"),
        (("R2",), "risk", "open"),
    ]


def test_a_scenario_continues_only_the_vulnerabilities_it_names(complete_snapshot):
    snap = revised(complete_snapshot, "UCA-1", vulnerabilities=("V-1", "V-5"))
    branches = risk_branches(snap)
    assert {b.stage for b in branches if "V-5" in b.path} == {"seed"}
    assert sum("V-5" in b.path for b in branches) == 4
    assert all("V-1" in b.path for b in branches if "LS-3" in b.path)


def test_a_scenario_that_is_open_makes_its_branch_open(complete_snapshot):
    snap = revised(complete_snapshot, "LS-2", status="open")
    assert by_scenario(snap) == {"LS-2": "open", "LS-1": "refined", "LS-3": "refined"}


def test_a_scenario_that_is_not_applicable_makes_its_branch_so(complete_snapshot):
    snap = revised(complete_snapshot, "LS-3", status="not_applicable")
    assert by_scenario(snap)["LS-3"] == "not_applicable"
    assert by_scenario(snap)["LS-1"] == "refined"


@pytest.mark.parametrize(
    ("recorded", "status"),
    [
        ("outside_boundary", "not_applicable"),
        ("not_applicable", "not_applicable"),
        ("unresolved", "unresolved"),
        ("expressed", "open"),
    ],
)
def test_a_risk_without_a_loss_takes_its_status_from_its_disposition(
    complete_snapshot, recorded, status
):
    snap = with_added(complete_snapshot, disposition(recorded))
    assert branch(("R2",), "risk", status) in risk_branches(snap)


@pytest.mark.parametrize(
    ("first", "second", "status"),
    [
        ("unresolved", "outside_boundary", "not_applicable"),
        ("outside_boundary", "unresolved", "unresolved"),
        ("not_applicable", "expressed", "open"),
        ("expressed", "unresolved", "unresolved"),
    ],
)
def test_the_latest_disposition_of_a_risk_decides_its_status(
    complete_snapshot, first, second, status
):
    snap = with_added(complete_snapshot, disposition(first), later(second))
    assert [b for b in risk_branches(snap) if b.risk_id == "R2"] == [
        branch(("R2",), "risk", status)
    ]


def test_the_losses_of_a_disposition_in_history_do_not_link_the_risk(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot, disposition("expressed", ("L-1",)), later("unresolved")
    )
    assert [b for b in risk_branches(snap) if b.risk_id == "R2"] == [
        branch(("R2",), "risk", "unresolved")
    ]


def test_the_losses_of_the_latest_disposition_link_the_risk(complete_snapshot):
    snap = with_added(
        complete_snapshot, disposition("unresolved"), later("expressed", ("L-1",))
    )
    branches = [b for b in risk_branches(snap) if b.risk_id == "R2"]
    assert len(branches) == 5
    assert all(b.path[:2] == ("R2", "L-1") for b in branches)


def test_a_disposition_that_lists_losses_adds_the_risk_to_their_branches(
    complete_snapshot,
):
    snap = with_added(complete_snapshot, disposition("expressed", ("L-1",)))
    branches = risk_branches(snap)
    assert [b.risk_id for b in branches] == ["R1"] * 5 + ["R2"] * 5
    assert all(b.path[:2] == ("R2", "L-1") for b in branches if b.risk_id == "R2")


def test_a_loss_the_risk_and_its_disposition_both_name_is_reported_once(
    complete_snapshot,
):
    snap = with_added(
        complete_snapshot,
        RiskDisposition(
            id="RD-1", risk="R1", status="expressed", losses=("L-1",), reason="Done."
        ),
    )
    assert len([b for b in risk_branches(snap) if b.risk_id == "R1"]) == 5


def test_an_unresolved_risk_makes_every_branch_below_it_unresolved(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        RiskDisposition(
            id="RD-1", risk="R1", status="unresolved", losses=(), reason="Unclear."
        ),
    )
    assert {b.status for b in risk_branches(snap) if b.risk_id == "R1"} == {
        "unresolved"
    }


def test_a_branch_behind_an_open_conflict_is_blocked(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    assert by_scenario(snap) == {
        "LS-2": "refined",
        "LS-1": "refined",
        "LS-3": "blocked",
    }
    assert {b.stage for b in risk_branches(snap) if "LS-3" in b.path} == {"requirement"}


def test_blocked_outranks_not_applicable(snap_factor_in_conflict_without_provenance):
    snap = revised(
        snap_factor_in_conflict_without_provenance, "LS-3", status="not_applicable"
    )
    assert by_scenario(snap)["LS-3"] == "blocked"


# Requirements and conflicts.


def conflict(
    conflict_id: str,
    kind: str = "act_and_inaction",
    action: str = "CA-1",
    context=None,
    vulnerabilities: tuple[str, ...] = ("V-1",),
) -> ControlConflict:
    return ControlConflict(
        id=conflict_id,
        kind=kind,
        action=action,
        context=cube({"X-1": ["no"]}) if context is None else context,
        vulnerabilities=vulnerabilities,
        functions=(),
    )


def touched(snap: Snapshot) -> dict[str, tuple[str, ...]]:
    return dict(trace_requirements(snap))


def test_every_requirement_is_listed_with_the_conflicts_it_touches(complete_snapshot):
    assert trace_requirements(complete_snapshot) == (("REQ-1", ()), ("REQ-2", ()))


def test_a_conflict_on_the_action_of_a_requirements_uca_touches_it(complete_snapshot):
    snap = with_added(complete_snapshot, conflict("CTC-1"))
    assert touched(snap) == {"REQ-1": ("CTC-1",), "REQ-2": ("CTC-1",)}


def test_control_and_functional_conflicts_are_both_carried_sorted(complete_snapshot):
    snap = with_added(
        complete_snapshot,
        conflict("CTC-2", kind="function_and_vulnerability"),
        conflict("CTC-1"),
    )
    assert touched(snap)["REQ-1"] == ("CTC-1", "CTC-2")


@pytest.mark.parametrize(
    "other",
    [
        conflict("CTC-1", action="CA-2"),
        conflict("CTC-1", context=cube({"X-1": ["yes"]})),
        conflict("CTC-1", vulnerabilities=("V-5",)),
        conflict("CTC-1", vulnerabilities=()),
    ],
    ids=["other action", "disjoint context", "other vulnerability", "no vulnerability"],
)
def test_a_conflict_must_share_action_context_and_vulnerability(
    complete_snapshot, other
):
    snap = with_added(complete_snapshot, other)
    assert touched(snap) == {"REQ-1": (), "REQ-2": ()}


def test_a_requirement_with_no_scenario_touches_nothing(complete_snapshot):
    open_requirement = Requirement(
        id="REQ-3",
        loss_scenarios=(),
        statement="The assistant keeps a record of each payment.",
        direction="required",
        covers="at_issue",
        basis="assumption",
    )
    snap = with_added(complete_snapshot, open_requirement, conflict("CTC-1"))
    assert touched(snap)["REQ-3"] == ()


def test_the_trace_repeats_exactly(complete_snapshot):
    snap = with_added(complete_snapshot, conflict("CTC-1"))
    assert trace_requirements(snap) == trace_requirements(snap)
