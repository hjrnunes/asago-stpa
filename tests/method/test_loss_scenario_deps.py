"""Tests that the questions about the update of a belief and about an attack on
information read what their views show, and nothing their own answers write.

The view of a fault of an update shows the actions of other controllers that
share a candidate variable with the action, and the variables they share. The
question reads the same actions and variables, so a change that moves them asks
the question again and a change that leaves them as they are does not.
"""

from answer_helpers import answered
from ledger import ledger_helpers as h
from stale_helpers import edit_delta

from asago_stpa.core import apply
from asago_stpa.logic.candidates import rival_actions
from asago_stpa.method.registry import by_name
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import Belief, Variable

UPDATE = "explain_belief_update"
ATTACK = "consider_attacked_information"
FLOW = "flow=IF-2"


def bumped(snap: Snapshot, item_id: str, **changes: object) -> Snapshot:
    """`snap` with the record `item_id` at its next revision."""
    current = get(snap, item_id)
    return with_replaced(
        snap, current.model_copy(update={"rev": current.rev + 1, **changes})
    )


def reads_of(name: str, snap: Snapshot) -> dict[tuple[str, str], object]:
    """The reads of each question of the action, by its key and scope."""
    return {(s.key, s.scope): s.deps for s in by_name(name).enumerate(snap)}


def reopened(name: str, before: Snapshot, after: Snapshot) -> set[tuple[str, str]]:
    """The questions of the action that `after` asks with other reads."""
    old, new = reads_of(name, before), reads_of(name, after)
    assert old.keys() == new.keys()
    return {key for key in old if old[key] != new[key]}


def without_flows(snap: Snapshot, *flows: str) -> Snapshot:
    """`snap` without the control flows `flows`."""
    kept = tuple(f for f in snap.control_flows if f.id not in flows)
    return snap.model_copy(update={"control_flows": kept})


def reaching_nothing(snap: Snapshot) -> Snapshot:
    """`snap` where the owner's action reaches the mail system, which no variable
    belongs to, and the owner believes nothing about a variable of the assistant's
    action, so the action competes with no other."""
    quiet = bumped(snap, "CF-2", recipient="E-4", via=("E-4",))
    return bumped(quiet, "B-2", represents=("X-3",))


def believing(holder: str, *variables: str, belief_id: str = "B-9") -> Belief:
    return Belief(
        id=belief_id,
        holder=holder,
        represents=variables,
        category="other_controllers",
        basis="assumption",
    )


# The update of a belief.


def test_a_control_flow_that_makes_an_action_a_rival_reopens_the_update_questions(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    before = without_flows(snap, "CF-2")
    assert len(reads_of(UPDATE, snap)) == 4
    assert reopened(UPDATE, before, snap) == set(reads_of(UPDATE, snap))


def test_a_belief_that_makes_an_action_a_rival_reopens_the_update_questions(
    pay_snap_requirements,
):
    snap = reaching_nothing(pay_snap_requirements)
    assert not rival_actions(snap, get(snap, "CA-1"))
    assert reopened(UPDATE, snap, with_added(snap, believing("R-1", "X-1")))


def test_a_belief_of_a_rival_that_adds_no_shared_variable_leaves_the_questions(
    pay_snap_requirements,
):
    snap = reaching_nothing(pay_snap_requirements)
    assert not reopened(UPDATE, snap, with_added(snap, believing("R-1", "X-3")))


def test_an_allocation_that_gives_the_rival_to_the_controller_reopens_the_questions(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    held = get(snap, "RAL-1")
    after = with_replaced(
        snap, held.model_copy(update={"rev": held.rev + 1, "holder": "E-2"})
    )
    assert reopened(UPDATE, snap, after)


def test_a_variable_no_candidate_names_leaves_the_update_questions(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    unrelated = Variable(
        id="X-9",
        subject="system",
        name="the retries left",
        computed_from_variables=(),
        basis="assumption",
    )
    assert not reopened(UPDATE, snap, with_added(snap, unrelated))


def test_an_action_no_control_flow_carries_leaves_the_update_questions(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    idle = get(snap, "CA-2").model_copy(update={"id": "CA-9"})
    assert not reopened(UPDATE, snap, with_added(snap, idle))


def test_a_shared_variable_or_a_rival_the_view_shows_reopens_the_questions(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    assert reopened(UPDATE, snap, bumped(snap, "CA-2", label="remind_owner"))
    assert reopened(UPDATE, snap, bumped(snap, "X-2", name="the suppliers listed"))


def test_the_update_questions_read_the_domains_and_the_bindings_the_view_shows(
    pay_snap_requirements,
):
    snap = pay_snap_requirements
    for deps in reads_of(UPDATE, snap).values():
        assert {"X-1|domain", "X-2|domain", "CA-2|binding"} <= deps.claims
        assert "X-4|domain" not in deps.claims


# An attack on information.


def siblings(snap: Snapshot) -> Snapshot:
    """`snap` where a second class 2 seed names the flow `IF-2` of `SD-2`, with
    both questions about an attack answered."""
    twin = get(snap, "SD-2").model_copy(update={"id": "SD-5"})
    return h.settled(with_added(snap, twin), (ATTACK,))


def attack(snap: Snapshot, seed: str) -> Snapshot:
    """`snap` after the actor `A-1` is said to inject into `IF-2`, as the answer
    to the question about `seed`."""
    return answered(
        snap,
        ATTACK,
        seed,
        FLOW,
        assumptions=[
            {
                "actor": "A-1",
                "verbs": ["inject"],
                "locus": "IF-2",
                "spans": ["SP-3"],
                "hypothetical": False,
                "rationale": None,
                "explanation": "The owner's mailbox accepts any sender.",
            }
        ],
    )


def statuses(snap: Snapshot) -> dict[str, str]:
    return {q.key.subject: q.status for q in snap.questions if q.key.action == ATTACK}


def test_the_answer_to_an_attack_does_not_reopen_a_sibling_that_names_the_flow(
    pay_snap_requirements,
):
    snap = siblings(pay_snap_requirements)
    assert statuses(snap) == {"SD-2": "answered", "SD-5": "answered"}
    after = attack(snap, "SD-2")
    assert any(c.attribute == "access" and c.id not in {"CL-7"} for c in after.claims)
    assert statuses(after) == {"SD-2": "answered", "SD-5": "answered"}


def test_the_access_claims_of_the_question_are_no_part_of_what_it_reads(
    pay_snap_requirements,
):
    snap = siblings(pay_snap_requirements)
    after = attack(snap, "SD-2")
    assert (
        reads_of(ATTACK, snap)[("SD-5", FLOW)]
        == reads_of(ATTACK, after)[("SD-5", FLOW)]
    )


def test_an_access_claim_another_action_made_reopens_the_attack_questions(
    pay_snap_requirements,
):
    snap = siblings(pay_snap_requirements)
    claim = get(snap, "CL-7")
    other = claim.model_copy(update={"id": "CL-70", "polarity": "denies"})
    after = with_added(snap, other)
    assert reopened(ATTACK, snap, after) == set(reads_of(ATTACK, snap))


def test_an_edit_of_an_access_claim_the_sources_state_reopens_the_attack_questions(
    pay_snap_requirements,
):
    snap = siblings(pay_snap_requirements)
    after = apply(snap, edit_delta(snap, "CL-7", polarity="denies"))
    assert statuses(after) == {"SD-2": "stale", "SD-5": "stale"}


def test_an_access_claim_on_another_flow_leaves_the_attack_questions(
    pay_snap_requirements,
):
    snap = siblings(pay_snap_requirements)
    elsewhere = get(snap, "CL-7").model_copy(update={"id": "CL-70", "subject": "IF-1"})
    assert not reopened(ATTACK, snap, with_added(snap, elsewhere))
