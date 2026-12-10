"""Tests for the process-model FSM checks and the timing envelope."""

from constraint_helpers import forbid, transition

from asago_stpa.logic.fsm import (
    FsmFacts,
    TimingEnvelope,
    cyclic,
    envelope_of,
    fsm_problems,
    touches,
)
from asago_stpa.model.inputs import AnalysisInput, SourceDocument
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import InformationItem

FACTS = FsmFacts(
    actions=frozenset({"CA-1", "CA-2", "CA-3"}),
    domains={"X-1": ("no", "yes"), "X-2": ("no", "yes")},
    events=frozenset({"CA-1", "X-1"}),
)


def problems(*transitions, constraints=()):
    return fsm_problems(transitions, FACTS, constraints)


def test_sound_transitions_have_no_problems():
    assert (
        problems(
            transition(1, "CA-1", produces={"X-1": ("yes",)}, precedes=("CA-2",)),
            transition(2, "CA-2", requires={"X-1": ("yes",)}, deadline_after=("CA-1",)),
        )
        == ()
    )


def test_unknown_references_are_named():
    found = problems(
        transition(
            1,
            "CA-9",
            requires={"X-7": ("a",)},
            produces={"X-1": ("maybe",)},
            precedes=("CA-8",),
            deadline_after=("E-5",),
        )
    )
    text = "\n".join(found)
    for part in ("CA-9", "CA-8", "E-5", "X-7, which", "outside the domain of X-1"):
        assert part in text


def test_a_value_list_that_is_empty_is_outside_the_domain():
    (p,) = problems(transition(1, "CA-1", requires={"X-1": ()}))
    assert "outside the domain of X-1" in p


def test_an_action_cannot_precede_itself():
    (p,) = problems(transition(1, "CA-1", precedes=("CA-1",)))
    assert "cannot precede itself" in p


def test_two_transitions_for_one_action_are_rejected():
    (p,) = problems(transition(1, "CA-1"), transition(2, "CA-1"))
    assert "CA-1 has 2 transitions" in p


def test_a_cycle_is_rejected_for_two_and_three_nodes():
    two = problems(
        transition(1, "CA-1", precedes=("CA-2",)),
        transition(2, "CA-2", precedes=("CA-1",)),
    )
    assert any("cycle through CA-1, CA-2" in p for p in two)
    three = problems(
        transition(1, "CA-1", precedes=("CA-2",)),
        transition(2, "CA-2", precedes=("CA-3",)),
        transition(3, "CA-3", precedes=("CA-1",)),
    )
    assert any("cycle through CA-1, CA-2, CA-3" in p for p in three)


def test_a_chain_is_not_a_cycle():
    assert cyclic((("CA-1", "CA-2"), ("CA-2", "CA-3"), ("CA-1", "CA-3"))) == ()


def test_a_required_state_the_constraints_forbid_is_rejected():
    both = (forbid(1, X_1=("yes",), X_2=("yes",)),)
    t = transition(1, "CA-1", requires={"X-1": ("yes",), "X-2": ("yes",)})
    (p,) = problems(t, constraints=both)
    assert "AT-1" in p and "forbidden" in p
    ok = transition(2, "CA-2", requires={"X-1": ("yes",)})
    assert problems(ok, constraints=both) == ()
    assert problems(t) == ()


def test_local_problems_hide_the_reachability_check():
    both = (forbid(1, X_1=("yes",), X_2=("yes",)),)
    t = transition(1, "CA-9", requires={"X-1": ("yes",), "X-2": ("yes",)})
    found = problems(t, constraints=both)
    assert len(found) == 1 and "CA-9" in found[0]


# Envelope.


def snapshot(*records):
    doc = SourceDocument(id="doc-use-case", kind="use_case", text="x")
    base = Snapshot(input=AnalysisInput(use_case=doc, risks=()))
    return with_added(base, *records)


def test_a_snapshot_without_transitions_has_no_fsm():
    assert envelope_of(snapshot(), "CA-1") == TimingEnvelope()
    assert not touches(snapshot(), "CA-1")


def test_an_action_no_transition_touches_has_no_fsm():
    snap = snapshot(transition(1, "CA-2", precedes=("CA-3",)))
    assert envelope_of(snap, "CA-1").has_fsm is False
    assert not touches(snap, "CA-1")


def test_the_envelope_reads_writers_order_items_and_deadlines():
    item = InformationItem(id="II-1", label="approval", describes=("X-1",))
    snap = snapshot(
        item,
        InformationItem(id="II-2", label="other", describes=("X-2",)),
        transition(1, "CA-1", precedes=("CA-2",), produces={"X-2": ("yes",)}),
        transition(
            2,
            "CA-2",
            requires={"X-1": ("yes",)},
            precedes=("CA-3",),
            deadline_after=("CA-1",),
        ),
        transition(3, "CA-3", terminal=True),
        transition(4, "CA-4", produces={"X-1": ("yes",)}),
    )
    env = envelope_of(snap, "CA-2")
    assert env.has_fsm
    assert env.upstream_prereqs == {"CA-1", "CA-4", "II-1"}
    assert env.downstream_forbidden == {"CA-3"}
    assert env.deadlines == {"CA-1", "CA-3"}


def test_a_writer_of_a_required_variable_touches_the_action():
    snap = snapshot(
        transition(1, "CA-2", requires={"X-1": ("yes",)}),
        transition(2, "CA-3", produces={"X-1": ("yes",)}),
    )
    assert touches(snap, "CA-2")
    assert envelope_of(snap, "CA-2").upstream_prereqs == {"CA-3"}


def test_an_action_that_only_follows_another_is_touched():
    snap = snapshot(transition(1, "CA-1", precedes=("CA-2",)))
    env = envelope_of(snap, "CA-2")
    assert env.has_fsm and env.upstream_prereqs == {"CA-1"}
    assert env.downstream_forbidden == frozenset()


def test_a_cycle_in_a_snapshot_does_not_loop_forever():
    snap = snapshot(
        transition(1, "CA-1", precedes=("CA-2",)),
        transition(2, "CA-2", precedes=("CA-1",)),
    )
    env = envelope_of(snap, "CA-1")
    assert env.downstream_forbidden == {"CA-2"}
