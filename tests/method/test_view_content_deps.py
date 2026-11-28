"""Tests that a question reads what its view shows.

A view that shows more than the question read would leave the question answered
on content that has since changed. Each test changes one record the view of a
question newly shows and checks that the question reads another state: its
dependencies differ. A change to a record the view does not show leaves the
dependencies as they are.
"""

from asago_stpa.method.registry import by_name
from asago_stpa.model.base import Record
from asago_stpa.model.snapshot import Snapshot, with_added, with_replaced
from asago_stpa.model.structure import ControlAction, ResponsibilityConstraint


def edited(snap: Snapshot, record: Record, **changes: object) -> Snapshot:
    """`snap` with `record` replaced by its next revision, holding `changes`."""
    revised = record.model_copy(update={"rev": record.rev + 1, **changes})
    return with_replaced(snap, revised)


def asked(action: str, snap: Snapshot):
    return by_name(action).enumerate(snap)


def reopened(action: str, before: Snapshot, after: Snapshot) -> list[bool]:
    """For each question of `before`, whether `after` asks it with other reads."""
    old, new = asked(action, before), asked(action, after)
    assert [s.key for s in old] == [s.key for s in new]
    return [n.deps != o.deps for o, n in zip(old, new, strict=True)]


def controller_inputs(snap: Snapshot):
    """The information flows into the entity that holds the first responsibility
    that issues an action."""
    action = next(a for a in snap.control_actions if a.issuer)
    holder = next(
        a.holder for a in snap.allocations if a.responsibility == action.issuer
    )
    return tuple(f for f in snap.information_flows if f.sink == holder)


# The questions that judge a control action.


def test_a_table_variable_the_judge_view_names_reopens_the_judgement(
    pay_snapshot_tabled,
):
    snap = pay_snapshot_tabled
    (action, _) = next(
        (a, t)
        for a in snap.control_actions
        for t in snap.context_tables
        if t.action == a.id
    )
    table = [t for t in snap.context_tables if t.action == action.id][-1]
    column = next(v for v in snap.variables if v.id == table.columns[0][0])
    after = edited(snap, column, name="the delegation as the owner left it")
    for name in ("judge_providing", "judge_not_providing", "judge_timing"):
        assert any(reopened(name, snap, after)), name


def test_a_flow_into_the_controller_reopens_the_questions_of_timing_only(
    pay_snapshot_tabled,
):
    snap = pay_snapshot_tabled
    (flow, *_) = controller_inputs(snap)
    after = edited(snap, flow, role="other")
    assert any(reopened("judge_timing", snap, after))
    assert not any(reopened("judge_providing", snap, after))
    assert not any(reopened("judge_not_providing", snap, after))


def test_a_flow_into_the_controller_reopens_the_question_of_duration(
    pay_snapshot_continuous,
):
    snap = pay_snapshot_continuous
    (flow, *_) = controller_inputs(snap)
    after = edited(snap, flow, role="other")
    assert asked("judge_duration", snap)
    assert any(reopened("judge_duration", snap, after))


# The question about the vulnerabilities no unsafe control action cites.


def test_a_new_control_action_reopens_the_question_about_an_uncited_vulnerability(
    pay_snapshot_uncited,
):
    snap = pay_snapshot_uncited
    first = snap.control_actions[0]
    after = with_added(snap, first.model_copy(update={"id": "CA-99"}))
    assert isinstance(first, ControlAction)
    assert reopened("explain_uncited_vulnerabilities", snap, after) == [True]


# The questions about the decision of the controller.


def test_a_constraint_of_the_responsibility_reopens_the_decision_questions(
    pay_snapshot_causes,
):
    action = next(a for a in pay_snapshot_causes.control_actions if a.issuer)
    constraint = ResponsibilityConstraint(
        id="RC-1",
        responsibility=action.issuer,
        statement="Pay only after the owner approved the invoice.",
        basis="inference",
    )
    snap = with_added(pay_snapshot_causes, constraint)
    after = edited(snap, constraint, statement="Pay only against a signed approval.")
    assert any(reopened("explain_controller_decision", snap, after))
    issuer = next(r for r in snap.responsibilities if r.id == action.issuer)
    held = edited(snap, issuer, statement="Pay what the owner approved.")
    assert any(reopened("explain_controller_decision", snap, held))


def test_a_belief_update_reopens_the_decision_and_the_belief_questions(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    update = snap.belief_updates[0]
    after = edited(snap, update, flow=update.flow + "-moved")
    assert any(reopened("explain_controller_decision", snap, after))
    assert any(reopened("explain_belief_update", snap, after))


def test_an_action_of_another_controller_reopens_the_belief_update_questions(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    first = snap.control_actions[0]
    after = with_added(snap, first.model_copy(update={"id": "CA-99"}))
    assert all(reopened("explain_belief_update", snap, after))
    assert not any(reopened("explain_controller_decision", snap, after))


# The questions about the information a controller receives.


def test_an_entity_at_the_end_of_a_flow_reopens_the_flow_questions(pay_snapshot_causes):
    snap = pay_snapshot_causes
    flow = next(f for f in snap.information_flows if isinstance(f.source, str))
    entity = next(e for e in snap.entities if e.id == flow.source)
    after = edited(snap, entity, name="the owner's mailbox")
    for name in ("explain_misleading_information", "consider_attacked_information"):
        assert any(reopened(name, snap, after)), name


def test_an_actor_reopens_the_question_about_an_attack_only(pay_snapshot_causes):
    snap = pay_snapshot_causes
    actor = snap.actors[0]
    after = with_added(snap, actor.model_copy(update={"id": "A-99"}))
    assert all(reopened("consider_attacked_information", snap, after))
    assert not any(reopened("explain_misleading_information", snap, after))


def test_the_claims_on_who_reaches_a_flow_are_read_by_the_attack_question(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    questions = [
        q for q in asked("consider_attacked_information", snap) if len(q.subjects) > 1
    ]
    assert questions
    for question in questions:
        assert f"{question.subjects[1]}|access" in question.deps.claims
    for question in asked("explain_misleading_information", snap):
        assert not any(c.endswith("|access") for c in question.deps.claims)


# The questions about the assembly of the loss scenarios.


def test_a_vulnerability_of_the_action_reopens_the_assembly_and_the_other_causes(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    uca = snap.ucas[0]
    vulnerability = next(v for v in snap.vulnerabilities if v.id in uca.vulnerabilities)
    after = edited(snap, vulnerability, statement="The assistant pays twice.")
    assert any(reopened("assemble_scenarios", snap, after))
    assert any(reopened("identify_other_causes", snap, after))


# The question about what the controller can know of a context variable.


def test_an_item_a_flow_carries_reopens_the_question_about_the_knowledge(
    pay_snapshot_rendered,
):
    snap = pay_snapshot_rendered
    carried = {f.item for f in snap.information_flows}
    item = next(i for i in snap.information_items if i.id in carried)
    after = edited(snap, item, label="the owner's reply, as typed")
    assert any(reopened("assess_context_knowledge", snap, after))
