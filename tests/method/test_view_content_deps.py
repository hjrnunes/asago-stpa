"""Tests that a question reads what its view shows.

A view that shows more than the question read would leave the question answered
on content that has since changed. Each test changes one record the view of a
question newly shows and checks that the question reads another state: its
dependencies differ. A change to a record the view does not show leaves the
dependencies as they are.
"""

from asago_stpa.logic.ledger_state import Change, deps_touched
from asago_stpa.method.registry import by_name
from asago_stpa.model.base import Record
from asago_stpa.model.snapshot import Snapshot, with_added, with_replaced
from asago_stpa.model.structure import (
    ControlAction,
    InformationFlow,
    InformationItem,
    ResponsibilityConstraint,
)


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
    action = next(a for a in snap.control_actions if a.issuers)
    holder = next(
        a.holder for a in snap.allocations if a.responsibility == action.issuers[0]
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


def about_a_variable(snap: Snapshot) -> Snapshot:
    """`snap` where the uncited vulnerability is about the variable X-1."""
    (vulnerability,) = (v for v in snap.vulnerabilities if v.id == "V-5")
    return edited(snap, vulnerability, about=("X-1",))


def test_an_action_nobody_confirmed_leaves_the_uncited_vulnerability(
    pay_snapshot_uncited,
):
    snap = pay_snapshot_uncited
    candidate = snap.control_actions[0].model_copy(
        update={"id": "CA-99", "confirmed": False}
    )
    assert reopened(
        "explain_uncited_vulnerabilities", snap, with_added(snap, candidate)
    ) == [False]


def test_an_edit_of_a_candidate_leaves_and_of_a_confirmed_action_reopens_the_uncited(
    pay_snapshot_uncited,
):
    snap = pay_snapshot_uncited
    (first,) = snap.control_actions
    candidate = first.model_copy(update={"id": "CA-99", "confirmed": False})
    both = with_added(snap, candidate)
    edit = edited(both, candidate, label="remind_owner")
    assert reopened("explain_uncited_vulnerabilities", both, edit) == [False]
    assert reopened(
        "explain_uncited_vulnerabilities", snap, edited(snap, first, label="x")
    ) == [True]


def test_the_domain_of_a_variable_the_uncited_vulnerability_is_about_reopens_it(
    pay_snapshot_uncited,
):
    snap = about_a_variable(pay_snapshot_uncited)
    (subject,) = asked("explain_uncited_vulnerabilities", snap)
    assert "X-1|domain" in subject.deps.claims
    assert "X-2|domain" not in subject.deps.claims


# The question about the need a function has of an action.


def test_a_variable_the_table_names_reopens_the_question_about_the_need(
    pay_snapshot_tabled,
):
    snap = pay_snapshot_tabled
    column = next(v for v in snap.variables if v.id == "X-1")
    after = edited(snap, column, name="the delegation as the owner left it")
    assert reopened("judge_function_need", snap, after) == [True]
    other = next(v for v in snap.variables if v.id == "X-3")
    assert reopened("judge_function_need", snap, edited(snap, other, name="a")) == [
        False
    ]


def test_a_linked_vulnerability_reopens_the_question_about_the_need(
    pay_snapshot_tabled,
):
    snap = pay_snapshot_tabled
    (first, other) = snap.vulnerabilities
    assert first.id == "V-1" and not first.about
    unlinked = edited(snap, first, condition="a changed condition")
    assert reopened("judge_function_need", snap, unlinked) == [False]
    linked = edited(snap, first, about=("X-1",))
    assert reopened("judge_function_need", snap, linked) == [True]
    now = next(v for v in linked.vulnerabilities if v.id == "V-1")
    again = edited(linked, now, condition="a changed condition")
    assert reopened("judge_function_need", linked, again) == [True]
    elsewhere = edited(linked, other, condition="a changed condition")
    assert reopened("judge_function_need", linked, elsewhere) == [False]


# The questions about the update of a belief.


def test_an_item_no_flow_carries_leaves_the_update_questions_of_beliefs_on_a_variable(
    pay_snapshot_updates,
):
    snap = pay_snapshot_updates
    (shared,) = (b for b in snap.beliefs if b.id == "B-1")
    twin = shared.model_copy(update={"id": "B-9"})
    both = with_added(snap, twin)
    item = InformationItem(id="II-9", label="the supplier list", describes=("X-2",))
    assert not any(reopened("identify_belief_updates", both, with_added(both, item)))


def test_a_flow_about_the_variable_of_two_beliefs_reopens_the_update_question_of_both(
    pay_snapshot_updates,
):
    snap = pay_snapshot_updates
    (shared,) = (b for b in snap.beliefs if b.id == "B-1")
    both = with_added(snap, shared.model_copy(update={"id": "B-9"}))
    item = InformationItem(id="II-9", label="the supplier list", describes=("X-2",))
    flow = next(f for f in both.information_flows if f.item == "II-1")
    carried = with_added(
        with_added(both, item), flow.model_copy(update={"id": "IF-9", "item": "II-9"})
    )
    assert isinstance(flow, InformationFlow)
    keys = [q.key for q in asked("identify_belief_updates", both)]
    assert keys == ["B-1", "B-2", "B-9"]
    assert reopened("identify_belief_updates", both, carried) == [True, False, True]


# The questions about the decision of the controller.


def test_a_constraint_of_the_responsibility_reopens_the_decision_questions(
    pay_snapshot_causes,
):
    action = next(a for a in pay_snapshot_causes.control_actions if a.issuers)
    constraint = ResponsibilityConstraint(
        id="RC-1",
        responsibility=action.issuers[0],
        statement="Pay only after the owner approved the invoice.",
        basis="inference",
    )
    snap = with_added(pay_snapshot_causes, constraint)
    after = edited(snap, constraint, statement="Pay only against a signed approval.")
    assert any(reopened("explain_controller_decision", snap, after))
    issuer = next(r for r in snap.responsibilities if r.id == action.issuers[0])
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
    rival = first.model_copy(update={"id": "CA-99", "issuers": ("R-1",)})
    carried = snap.control_flows[0].model_copy(
        update={"id": "CF-99", "action": "CA-99"}
    )
    after = with_added(snap, rival, carried)
    assert all(reopened("explain_belief_update", snap, after))
    assert not any(reopened("explain_controller_decision", snap, after))


def test_an_action_no_control_flow_carries_leaves_the_belief_update_questions(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    first = snap.control_actions[0]
    idle = first.model_copy(update={"id": "CA-99", "issuers": ("R-1",)})
    after = with_added(snap, idle)
    assert not any(reopened("explain_belief_update", snap, after))


# The questions about the information a controller receives.


def test_an_entity_at_the_end_of_a_flow_reopens_the_flow_questions(pay_snapshot_causes):
    snap = pay_snapshot_causes
    flow = next(f for f in snap.information_flows if isinstance(f.source, str))
    entity = next(e for e in snap.entities if e.id == flow.source)
    after = edited(snap, entity, name="the owner's mailbox")
    for name in ("explain_misleading_information", "consider_attacked_information"):
        assert any(reopened(name, snap, after)), name


def test_an_edited_actor_reopens_the_question_about_an_attack_only(pay_snapshot_causes):
    snap = pay_snapshot_causes
    actor = snap.actors[0]
    after = edited(snap, actor, role="other")
    assert all(reopened("consider_attacked_information", snap, after))
    assert not any(reopened("explain_misleading_information", snap, after))


def test_the_attack_question_reads_each_actor_and_access_claim_by_revision(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    questions = [
        q for q in asked("consider_attacked_information", snap) if len(q.subjects) > 1
    ]
    assert questions
    for question in questions:
        read = {item for item, _ in question.deps.records}
        access = {
            c.id
            for c in snap.claims
            if c.attribute == "access" and c.subject == question.subjects[1]
        }
        assert {a.id for a in snap.actors} <= read
        assert access <= read
        assert not {"actors", "claims"} & {n for n, _ in question.deps.collections}
    elsewhere = {a.id for a in snap.actors}
    for question in asked("explain_misleading_information", snap):
        assert not elsewhere & {item for item, _ in question.deps.records}


def test_an_actor_or_an_access_claim_made_later_does_not_touch_the_attack_question(
    pay_snapshot_causes,
):
    """The questions about a control path and the behaviour of a process make actors
    and access claims, so a question that read the tables of both would reopen on
    their answers and close a loop with them."""
    snap = pay_snapshot_causes
    made = Change(
        records=frozenset({"A-99", "CL-90"}),
        collections=frozenset({"actors", "claims"}),
    )
    edit = Change(records=frozenset({snap.actors[0].id}))
    for question in asked("consider_attacked_information", snap):
        assert not deps_touched(question.deps, made)
        assert deps_touched(question.deps, edit)


def test_an_access_claim_on_the_flow_edited_reopens_the_attack_question_only(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    flows = {q.subjects[1] for q in asked("consider_attacked_information", snap)}
    held = next(
        c for c in snap.claims if c.attribute == "access" and c.subject in flows
    )
    after = edited(snap, held, polarity="denies")
    assert any(reopened("consider_attacked_information", snap, after))
    assert not any(reopened("explain_misleading_information", snap, after))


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
