"""The reads of the structure questions cover what their views show.

A question that shows a name, a value or a record reads it, so a change to it asks
the question again and a change to a record the view leaves out does not.
"""

from asago_stpa.method.registry import by_name
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import ControlFlow


def bumped(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    """`snap` with the record `item_id` at its next revision."""
    current = get(snap, item_id)
    return with_replaced(
        snap, current.model_copy(update={"rev": current.rev + 1, **changes})
    )


def deps_of(name: str, snap: Snapshot) -> dict[str, object]:
    """The reads of each question of the action, by its key."""
    return {s.key: s.deps for s in by_name(name).enumerate(snap)}


def reopened(name: str, before: Snapshot, after: Snapshot) -> set[str]:
    """The keys of the questions of the action that `after` asks with other reads."""
    old, new = deps_of(name, before), deps_of(name, after)
    return {key for key in old if old[key] != new[key]}


# The belief updates.


def test_a_renamed_entity_reopens_every_update_question(pay_snapshot_held_beliefs):
    snap = pay_snapshot_held_beliefs
    after = bumped(snap, "E-4", name="The mail relay")
    assert reopened("identify_belief_updates", snap, after) == {"B-1", "B-2"}


def test_an_item_a_belief_may_carry_reopens_the_question_of_that_belief(
    pay_snapshot_updates,
):
    snap = pay_snapshot_updates
    (item,) = (i for i in snap.information_items if i.id == "II-1")
    assert set(item.describes) & set(get(snap, "B-1").represents)
    after = bumped(snap, "II-1", label="the supplier register")
    assert "B-1" in reopened("identify_belief_updates", snap, after)


# The profile.


def test_a_renamed_entity_a_flow_reaches_reopens_the_profile_of_the_controller(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    after = bumped(snap, "E-3", name="The ledger")
    assert reopened("profile_controllers", snap, after) == {"E-2"}


def test_an_entity_no_flow_of_a_controller_reaches_leaves_its_profile_alone(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    after = bumped(snap, "E-4", name="The mail relay")
    assert "E-2" not in reopened("profile_controllers", snap, after)


def test_a_profile_reads_the_domain_of_the_variables_its_beliefs_represent(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    held = {s.key: s.deps for s in by_name("profile_controllers").enumerate(snap)}
    represented = {f"{x}|domain" for x in get(snap, "B-1").represents}
    assert represented <= held["E-2"].claims
    assert not {f"{x}|domain" for x in get(snap, "B-2").represents} & held["E-2"].claims


def test_a_new_control_flow_into_a_controller_reopens_its_profile(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    flow = ControlFlow(
        id="CF-9",
        action="CA-2",
        recipient="E-2",
        via=(),
        role="descriptive",
        basis="inference",
    )
    assert "E-2" in reopened("profile_controllers", snap, with_added(snap, flow))


# The loop and the enforcement of a constraint.


def test_a_loop_question_reads_the_domain_of_its_variable(pay_snapshot_loops):
    loops = deps_of("assess_loop_conditions", pay_snapshot_loops)
    assert all(f"{key}|domain" in d.claims for key, d in loops.items())


def test_a_holder_a_loop_shows_reopens_it_when_renamed(pay_snapshot_loops):
    snap = pay_snapshot_loops
    after = bumped(snap, "E-1", name="The proprietor")
    assert reopened("assess_loop_conditions", snap, after) == set(
        deps_of("assess_loop_conditions", snap)
    )


def test_an_entity_that_holds_nothing_leaves_the_loops_alone(pay_snapshot_loops):
    snap = pay_snapshot_loops
    after = bumped(snap, "E-4", name="The mail relay")
    assert reopened("assess_loop_conditions", snap, after) == set()


def test_a_belief_update_reopens_the_loop_questions(pay_snapshot_loops):
    snap = pay_snapshot_loops
    after = bumped(snap, "BU-1", belief="B-2")
    assert reopened("assess_loop_conditions", snap, after)


def test_a_new_allocation_reopens_the_enforcement_questions(pay_snapshot_loops):
    snap = pay_snapshot_loops
    after = bumped(snap, "RAL-2", share="shared")
    assert reopened("assess_constraint_enforcement", snap, after) == set(
        deps_of("assess_constraint_enforcement", snap)
    )


def test_a_vulnerability_reopens_the_enforcement_questions(pay_snapshot_loops):
    snap = pay_snapshot_loops
    after = bumped(snap, "V-1", condition="A changed condition")
    assert reopened("assess_constraint_enforcement", snap, after) == set(
        deps_of("assess_constraint_enforcement", snap)
    )


def test_an_enforcement_question_reads_the_domain_of_the_variables_it_prevents(
    pay_snapshot_loops,
):
    snap = pay_snapshot_loops
    constraint = next(c for c in snap.system_constraints if "V-1" in c.vulnerabilities)
    reads = deps_of("assess_constraint_enforcement", snap)[constraint.id]
    assert "X-1|domain" in reads.claims


# The coordination questions.


def test_a_coordination_question_reads_the_domain_of_the_variables_it_shows(
    pay_snapshot_acting,
):
    asked = {
        s.key: s.deps
        for s in by_name("assess_coordination").enumerate(pay_snapshot_acting)
    }
    assert "X-2|domain" in asked["X-2"].claims
    assert "X-1|domain" in asked["CA-1+F-1+V-1"].claims
    assert "X-4|domain" in asked["CA-2+F-1+V-5"].claims


def test_a_belief_update_reopens_the_coordination_of_a_shared_process_model(
    pay_snapshot_acting,
):
    snap = pay_snapshot_acting
    after = bumped(snap, "BU-1", belief="B-2")
    assert reopened("assess_coordination", snap, after) == set(
        s.key for s in by_name("assess_coordination").enumerate(snap)
    )
