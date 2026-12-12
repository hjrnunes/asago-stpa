"""Facts, prompts and record helpers of stage 4."""

from s4_helpers import EVIDENCE, frozen, make_action

from asago_stpa.model.base import Placeholder, cube
from asago_stpa.model.snapshot import with_added
from asago_stpa.model.structure import (
    ActionScope,
    ControlFlow,
    Param,
    ResponsibilityConstraint,
    Variable,
)
from asago_stpa.model.ucas import UCA
from asago_stpa.pipeline.prompts.s4 import judge_messages, select_messages
from asago_stpa.pipeline.schemas.s4 import DurationOut, TimingOut
from asago_stpa.pipeline.stages.s4_facts import (
    actions_of,
    candidates,
    controller_of,
    domain_of,
    event_ids,
    left_out,
    usable,
    variables_of,
    why_unusable,
)
from asago_stpa.pipeline.stages.s4_records import (
    duration_of,
    event_of,
    flows_for,
    labels_of,
    names_for,
    path_for,
    timing_of,
)


def test_actions_are_the_confirmed_ones_sorted_by_id():
    snap = frozen()
    candidate = make_action(3, "seeded", "R-1").model_copy(update={"confirmed": False})
    snap = snap.model_copy(
        update={"control_actions": (candidate, *reversed(snap.control_actions))}
    )
    assert [a.id for a in actions_of(snap)] == ["CA-1", "CA-2"]


def test_the_controller_is_the_holder_of_the_first_issuer_that_has_one():
    snap = frozen()
    assert controller_of(snap, snap.control_actions[0]).id == "E-1"
    orphan = make_action(3, "audit", "R-9")
    assert controller_of(snap, orphan) is None


def test_variables_come_from_the_beliefs_then_from_the_controller():
    snap = frozen()
    action = snap.control_actions[0]
    assert [v.id for v in variables_of(snap, action)] == ["X-1", "X-3"]
    own = Variable(
        id="X-7",
        subject="E-1",
        name="mine",
        computed_from_variables=(),
        basis="assumption",
    )
    snap = snap.model_copy(update={"variables": (*snap.variables, own)})
    assert [v.id for v in variables_of(snap, action)] == ["X-1", "X-3", "X-7"]


def test_a_domain_is_the_sorted_values_of_the_active_claims():
    snap = frozen()
    assert domain_of(snap, "X-4") == ("high", "low", "mid")
    assert domain_of(snap, "X-5") == ()


def test_a_column_has_two_or_three_values_without_the_row_separator():
    assert usable(("a", "b")) and usable(("a", "b", "c"))
    assert not usable(("a",)) and not usable(("a", "b", "c", "d"))
    assert not usable(("a", "b|c"))


def test_candidates_and_the_variables_left_out():
    snap = frozen()
    action = snap.control_actions[1]
    assert [var for var, _ in candidates(snap, action)] == ["X-2", "X-4"]
    assert dict(left_out(snap, action)) == {
        "X-5": "no source states its domain",
        "X-6": "it has 4 values; a column holds 2 to 3",
    }
    assert why_unusable(("a", "b|c")) == "a value holds '|'"


def test_events_are_the_actions_variables_and_items():
    ids = event_ids(frozen())
    assert ids[:2] == ("CA-1", "CA-2") and "X-6" in ids and ids[-1] == "II-1"


# Prompts.


def test_the_selection_prompt_names_the_action_the_limits_and_the_candidates():
    snap = frozen()
    action = snap.control_actions[1]
    system, user = select_messages(snap, action, candidates(snap, action), 5, 64)
    assert (
        "between 1 and 5 candidate variables" in system and "at most 64 rows" in system
    )
    assert "3 variables of 3 values make 27 rows, 4 make 81" in system
    small, _ = select_messages(snap, action, candidates(snap, action), 5, 30)
    assert "3 variables of 3 values make 27 rows, 4 make 81" in small
    tiny, _ = select_messages(snap, action, candidates(snap, action), 5, 10)
    assert "2 variables of 3 values make 9 rows, 3 make 27" in tiny
    assert (
        "CA-2 pay_invoice (discrete)" in user
        and "Controller: E-1 the assistant" in user
    )
    assert "X-4 amount band: high | low | mid" in user
    assert "V-2: pays an unapproved invoice" in user
    assert "R-2: Pay approved invoices" in user


def test_the_judgement_prompt_lists_the_types_the_table_the_events_and_the_sources():
    snap = frozen()
    action = snap.control_actions[0]
    columns = candidates(snap, action)
    system, user = judge_messages(snap, action, columns, event_ids(snap))
    assert "Types: provided, not_provided, too_early, too_late, out_of_order." in system
    assert (
        "Context table (4 rows" in user and "X-3 recipient verified: no | yes" in user
    )
    assert "F-1: Pay invoices on time" in user and "CA-2: pay_invoice" in user
    assert "SP-1 (doc-use-case): The assistant sends email" in user


def test_the_judgement_prompt_adds_duration_types_for_a_continuous_action():
    snap = frozen()
    action = make_action(3, "stream", "R-1", "continuous")
    system, _ = judge_messages(snap, action, (), ())
    assert "stopped_too_soon, applied_too_long" in system


def test_a_prompt_for_an_action_without_a_controller_says_unknown():
    snap = frozen()
    _, user = judge_messages(snap, make_action(3, "audit", "R-9"), (), ())
    assert (
        "Controller: unknown" in user
        and "Responsibilities that issue it:\nnone" in user
    )


# Records.


def test_an_event_is_an_action_a_variable_or_information():
    assert event_of("CA-2").kind == "action"
    assert event_of("X-1").kind == "state_change"
    assert event_of("II-1").kind == "information_received"


def test_a_spec_without_a_reference_is_none_for_a_timing_but_not_for_a_duration():
    assert timing_of(None) is None
    no_event = TimingOut(
        reference_ref=None, relation="after", bound=None, bound_status="unresolved"
    )
    assert timing_of(no_event) is None
    assert duration_of(None) is None
    by_bound = DurationOut(
        reference_ref=None,
        relation="continued_after",
        bound="1 h",
        bound_status="specified",
    )
    assert duration_of(by_bound).reference is None
    by_event = by_bound.model_copy(update={"reference_ref": "X-1"})
    assert duration_of(by_event).reference.ref == "X-1"


def uca(snap, **kw) -> UCA:
    base = {
        "id": "UCA-1",
        "action": "CA-2",
        "type": "not_provided",
        "context": cube({"X-2": ["no"]}),
        "parameter": None,
        "timing": None,
        "duration": None,
        "vulnerabilities": ("V-2",),
        "from_judgements": (),
    }
    return UCA(**{**base, **kw})


def test_names_strip_the_article_and_name_the_event():
    snap = frozen()
    action = snap.control_actions[1]
    timing = timing_of(
        TimingOut(
            reference_ref="X-1", relation="after", bound=None, bound_status="unresolved"
        )
    )
    names = names_for(snap, uca(snap, type="too_late", timing=timing), action, {})
    assert names.controller == "The assistant" and names.action == "pay invoice"
    assert (
        names.context == "invoice approved is no"
        and names.other_action == "sender trusted"
    )
    on_action = timing_of(
        TimingOut(
            reference_ref="CA-1",
            relation="after",
            bound=None,
            bound_status="unresolved",
        )
    )
    assert (
        names_for(snap, uca(snap, timing=on_action), action, {}).other_action
        == "send email"
    )
    on_item = timing_of(
        TimingOut(
            reference_ref="II-1",
            relation="after",
            bound=None,
            bound_status="unresolved",
        )
    )
    assert (
        names_for(snap, uca(snap, timing=on_item), action, {}).other_action
        == "approval"
    )
    assert (
        names_for(snap, uca(snap), make_action(3, "audit", "R-9"), {}).controller
        == "The controller"
    )


def test_several_declared_parameters_read_as_a_list_in_region_order():
    snap = frozen()
    action = make_action(3, "pay", "R-2").model_copy(
        update={"params": tuple(Param(name=n, tool_arg=None) for n in "abc")}
    )
    base = uca(snap).model_copy(update={"from_judgements": ("RJ-1", "RJ-2", "RJ-10")})
    named = {"RJ-10": "payment_amount", "RJ-1": "payee", "RJ-2": "payee", "RJ-9": "x"}
    assert names_for(snap, base, action, named).param == "payment amount and payee"
    named = {"RJ-1": "c", "RJ-2": "b", "RJ-10": "a"}
    assert names_for(snap, base, action, named).param == "c, b and a"
    assert names_for(snap, base, action, {"RJ-2": "b"}).param == "b"


def test_variable_labels_read_without_underscores():
    snap = frozen()
    first = snap.variables[0]
    snake = snap.model_copy(
        update={"variables": (first.model_copy(update={"name": "owner_approval"}),)}
    )
    assert labels_of(snake) == ((first.id, "owner approval"),)


def test_flows_follow_the_beliefs_of_the_issuers():
    snap = frozen()
    action = snap.control_actions[1]
    assert flows_for(snap, uca(snap), action) == ("IF-1",)
    assert flows_for(snap, uca(snap), snap.control_actions[0]) == ()


def test_several_issuers_use_only_the_beliefs_of_the_context():
    snap = frozen()
    both = snap.control_actions[1].model_copy(update={"issuers": ("R-1", "R-2")})
    assert flows_for(snap, uca(snap), both) == ("IF-1",)
    away = uca(snap, context=cube({"X-1": ["no"]}))
    assert flows_for(snap, away, both) == ()


def test_the_path_is_the_hops_of_the_control_flows_or_none():
    snap = frozen()
    first, second = snap.control_actions
    assert path_for(snap, first) == ("E-1",)
    assert path_for(snap, second) is None
    open_flow = ControlFlow(
        id="CF-2",
        action="CA-2",
        recipient=Placeholder(missing="x"),
        via=(),
        role="descriptive",
        basis="assumption",
    )
    snap = snap.model_copy(update={"control_flows": (*snap.control_flows, open_flow)})
    assert path_for(snap, second) is None
    hop = ControlFlow(
        id="CF-3",
        action="CA-1",
        recipient="II-1",
        via=("E-1",),
        role="descriptive",
        basis="assumption",
    )
    snap = snap.model_copy(update={"control_flows": (*snap.control_flows, hop)})
    assert path_for(snap, first) == ("E-1",)


def test_both_prompts_show_the_constraints_of_the_issuers_and_the_parameters():
    """In a recorded run the judge never saw the constraints, so it
    excluded the cube "not approved, not a known supplier"."""
    rule = ResponsibilityConstraint(
        id="RC-1",
        responsibility="R-2",
        statement="Must not pay a request the owner has not approved",
        basis="source",
        evidence=EVIDENCE,
    )
    other = rule.model_copy(update={"id": "RC-2", "responsibility": "R-1"})
    snap = with_added(frozen(), rule, other)
    action = snap.control_actions[1]
    columns = candidates(snap, action)
    _, select = select_messages(snap, action, columns, 5, 64)
    _, judge = judge_messages(snap, action, columns, event_ids(snap))
    for user in (select, judge):
        assert "Parameters: none" in user
        assert "RC-1 (R-2): Must not pay a request the owner has not approved" in user
        assert "RC-2" not in user
    paid = action.model_copy(update={"params": (Param(name="amount", tool_arg=None),)})
    _, with_params = judge_messages(snap, paid, columns, event_ids(snap))
    assert "Parameters: amount" in with_params


def _gated():
    """The frozen snapshot plus a mode switch of another entity that acts on E-1."""
    gate = make_action(3, "suspend_tools", "R-9")
    scope = ActionScope(
        id="AS-9",
        action="CA-3",
        proposed="environment_control",
        scope="environment_control",
        reason="The operator sets it.",
    )
    flow = ControlFlow(
        id="CF-9",
        action="CA-3",
        recipient="E-1",
        via=(),
        role="descriptive",
        basis="source",
        evidence=EVIDENCE,
    )
    rule = ResponsibilityConstraint(
        id="RC-9",
        responsibility="R-9",
        statement="Tools stay off while the mode is on",
        basis="source",
        evidence=EVIDENCE,
    )
    return with_added(frozen(), gate, scope, flow, rule)


def test_the_judgement_prompt_lists_the_supervisory_gates_on_the_controller():
    snap = _gated()
    _, user = judge_messages(snap, snap.control_actions[0], (), ())
    assert "Modes, gates and approvals acting on this controller at run time:" in user
    assert "CA-3: suspend_tools (rule: Tools stay off while the mode is on)" in user


def test_the_judgement_prompt_omits_gates_when_none_acts_on_the_controller():
    snap = frozen()
    _, user = judge_messages(snap, snap.control_actions[0], (), ())
    assert "Modes, gates and approvals" not in user
    ungated = _gated().model_copy(update={"action_scopes": ()})
    _, user = judge_messages(ungated, ungated.control_actions[0], (), ())
    assert "Modes, gates and approvals" not in user
    nobody = make_action(4, "audit", "R-9")
    _, user = judge_messages(snap, nobody, (), ())
    assert "Modes, gates and approvals" not in user


def test_a_gate_without_a_constraint_is_listed_without_a_rule():
    snap = _gated().model_copy(update={"responsibility_constraints": ()})
    _, user = judge_messages(snap, snap.control_actions[0], (), ())
    assert "CA-3: suspend_tools\n" in user


def test_the_judge_rule_names_modes_and_gates_in_any_column_of_the_table():
    system, _ = judge_messages(frozen(), frozen().control_actions[0], (), ())
    system = " ".join(system.split())
    assert "- Modes, gates and approvals: when a column" in system
    assert "Supervisory modes" not in system
    assert "or an approval the agent awaits)" in system
    assert "even if no constraint listed under this action repeats" in system
    assert "name only the values in its context" in system
    assert "name the vulnerability it would realise if it ran while" in system
    assert "stays allowed while the mode or gate is active" in system


def test_inbound_events_are_the_items_that_flow_to_the_controller():
    from asago_stpa.model.structure import InformationFlow
    from asago_stpa.pipeline.stages.s4_facts import inbound_events

    snap = frozen()
    action = snap.control_actions[0]
    assert inbound_events(snap, action) == frozenset()
    flows = (
        InformationFlow(
            id="IF-8",
            item="II-1",
            source="E-9",
            sink="E-1",
            role="required",
            basis="inference",
        ),
        InformationFlow(
            id="IF-9",
            item="II-2",
            source="E-1",
            sink="E-9",
            role="required",
            basis="inference",
        ),
    )
    snap = snap.model_copy(update={"information_flows": flows})
    assert inbound_events(snap, action) == frozenset({"II-1"})
    assert inbound_events(snap, make_action(9, "orphan", "R-9")) == frozenset()


def _flow(n, item, source):
    from asago_stpa.model.structure import InformationFlow

    return InformationFlow(
        id=f"IF-{n}",
        item=item,
        source=source,
        sink="E-1",
        role="required",
        basis="inference",
    )


def _person(n, in_boundary):
    from asago_stpa.model.structure import Entity

    return Entity(
        id=f"E-{n}",
        name=f"person {n}",
        kind="human",
        in_boundary=in_boundary,
        role="descriptive",
        basis="source",
        evidence=EVIDENCE,
    )


def test_inbound_triggers_are_the_items_only_an_outside_human_sends():
    from asago_stpa.pipeline.stages.s4_facts import inbound_triggers

    snap = frozen()
    action = snap.control_actions[0]
    assert inbound_triggers(snap, action) == frozenset()
    snap = snap.model_copy(
        update={
            "entities": (*snap.entities, _person(8, False), _person(9, True)),
            "information_flows": (
                _flow(1, "II-1", "E-8"),
                _flow(2, "II-2", "E-9"),
                _flow(3, "II-3", "E-8"),
                _flow(4, "II-3", "E-1"),
                _flow(5, "II-4", Placeholder(missing="unknown")),
            ),
        }
    )
    # II-2 comes from a person inside the boundary, which still starts a turn;
    # II-3 is also fed back by E-1, and II-4 has no known source.
    assert inbound_triggers(snap, action) == frozenset({"II-1", "II-2"})
    assert inbound_triggers(snap, make_action(9, "orphan", "R-9")) == frozenset()


def _widget(n: int, kind: str):
    return _person(n, True).model_copy(update={"kind": kind})


def _into(flow, sink):
    return flow.model_copy(update={"sink": sink})


def test_inbound_triggers_follow_a_persons_item_through_an_in_boundary_widget():
    from asago_stpa.pipeline.stages.s4_facts import inbound_triggers

    snap = frozen()
    action = snap.control_actions[0]
    snap = snap.model_copy(
        update={
            "entities": (
                *snap.entities,
                _person(8, False),
                _widget(9, "software"),
                _widget(7, "data_store"),
            ),
            "information_flows": (
                _into(_flow(1, "II-1", "E-8"), "E-9"),
                _flow(2, "II-1", "E-9"),
                _flow(3, "II-2", "E-9"),
                _flow(4, "II-3", "E-9"),
                _flow(5, "II-3", "E-7"),
                _flow(6, "II-4", "E-9"),
                _into(_flow(7, "II-4", "E-7"), "E-9"),
            ),
        }
    )
    # II-1 reaches the widget from a person. II-2 and II-3 do not come from a
    # person, II-4 reaches the widget from a store, and a store also sends II-3.
    assert inbound_triggers(snap, action) == frozenset({"II-1"})
