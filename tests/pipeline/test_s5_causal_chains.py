"""The backward causal walk and its advisory section in the stage 5 prompt."""

import pytest
from s5_helpers import frozen_snapshot

from asago_stpa.logic.fsm import CausalChainHint, backward_causal_chains
from asago_stpa.model.base import cube
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.structure import (
    ActionScope,
    ActionTransition,
    BeliefUpdate,
    ControlAction,
    Entity,
    InformationFlow,
    InformationItem,
    Responsibility,
    ResponsibilityAllocation,
    VarEffect,
)
from asago_stpa.pipeline.prompts.s5 import user_prompt
from asago_stpa.pipeline.validators.s5 import slice_of

HEADER = "Earlier actions that write the state this action needs"
CLAIMS = "Claims about them:"


def transition(n, action, requires=None, produces=None) -> ActionTransition:
    return ActionTransition(
        id=f"AT-{n}",
        action=action,
        requires_state=cube(requires or {}),
        produces=tuple(
            VarEffect(variable=v, values=frozenset(vals))
            for v, vals in (produces or {}).items()
        ),
        basis="inference",
    )


def action(n, label, issuers) -> tuple:
    return (
        ControlAction(
            id=f"CA-{n}",
            issuers=issuers,
            label=label,
            params=(),
            temporality="discrete",
            is_stop_command=False,
            role="required",
            basis="inference",
        ),
        ActionScope(
            id=f"AS-{n}",
            action=f"CA-{n}",
            proposed="under_test",
            scope="under_test",
            reason="The agent acts.",
        ),
    )


def outsider_duty() -> tuple:
    return (
        Responsibility(
            id="R-3",
            statement="Keep the approval record.",
            traces_to=(),
            serves=(),
            role="required",
            basis="inference",
        ),
        ResponsibilityAllocation(
            id="RAL-3",
            responsibility="R-3",
            holder="E-4",
            share="sole",
            basis="inference",
        ),
    )


def world(*records, inside_mail=False) -> Snapshot:
    """The payments snapshot with CA-2 (note, same duty as CA-1) and CA-3 (a
    mail system action, environment state) added."""
    snap = frozen_snapshot(2)
    if inside_mail:
        mail = get(snap, "E-4").model_copy(update={"in_boundary": True})
        entities = tuple(mail if e.id == "E-4" else e for e in snap.entities)
        snap = snap.model_copy(update={"entities": entities})
    ca3, scope3 = action(3, "set_approval", ("R-3",))
    scope3 = scope3.model_copy(
        update={"proposed": "environment_state", "scope": "environment_state"}
    )
    return with_added(
        snap,
        *action(2, "add_private_note", ("R-1",)),
        ca3,
        scope3,
        *outsider_duty(),
        *records,
    )


def hints(snap: Snapshot, uca: str = "UCA-1") -> tuple[CausalChainHint, ...]:
    return backward_causal_chains(snap, get(snap, uca))


def test_a_same_controller_writer_is_a_two_step_chain():
    snap = world(transition(1, "CA-2", produces={"X-1": ("no", "yes")}))
    assert hints(snap) == (
        CausalChainHint(
            writer_action="CA-2",
            writer_label="add_private_note",
            writer_scope="under_test",
            variable="X-1",
            variable_name="approval state",
            written_values=("no",),
            reader_action="CA-1",
            taint_channels=("indirect",),
        ),
    )


def test_an_environment_state_writer_held_outside_is_an_external_actor():
    snap = world(transition(1, "CA-3", produces={"X-1": ("no",)}))
    (hint,) = hints(snap)
    assert hint.writer_scope == "environment_state"
    assert hint.taint_channels == ("external_actor",)


def test_an_outsider_holder_marks_external_actor_in_any_scope():
    snap = world(transition(1, "CA-3", produces={"X-1": ("no",)}))
    scopes = tuple(
        s.model_copy(update={"scope": "under_test"}) if s.action == "CA-3" else s
        for s in snap.action_scopes
    )
    (hint,) = hints(snap.model_copy(update={"action_scopes": scopes}))
    assert hint.writer_scope == "under_test"
    assert hint.taint_channels == ("external_actor",)


def person_input() -> tuple:
    """A person outside the boundary writes to the assistant: a direct flow into
    the belief about X-1."""
    person = Entity(
        id="E-5",
        name="customer",
        kind="human",
        in_boundary=False,
        role="descriptive",
        basis="inference",
    )
    return (
        person,
        InformationItem(id="II-2", label="customer message", describes=("X-1",)),
        InformationFlow(
            id="IF-2",
            item="II-2",
            source="E-5",
            sink="E-2",
            role="descriptive",
            basis="inference",
        ),
        BeliefUpdate(id="BU-2", flow="IF-2", belief="B-1"),
    )


def test_a_person_outside_the_boundary_makes_the_channel_direct():
    snap = world(
        transition(1, "CA-2", produces={"X-1": ("no",)}),
        *person_input(),
        inside_mail=True,
    )
    (hint,) = hints(snap)
    assert hint.taint_channels == ("direct",)


def test_direct_and_indirect_channels_are_both_named_and_sorted():
    snap = world(transition(1, "CA-2", produces={"X-1": ("no",)}), *person_input())
    (hint,) = hints(snap)
    assert hint.taint_channels == ("direct", "indirect")


def test_a_writer_no_outsider_reaches_has_no_channel():
    snap = world(transition(1, "CA-2", produces={"X-1": ("no",)}), inside_mail=True)
    (hint,) = hints(snap)
    assert hint.taint_channels == ()


def test_the_required_state_of_the_action_is_a_target_too():
    own = transition(1, "CA-1", requires={"X-2": ("yes",)})
    writer = transition(2, "CA-2", produces={"X-2": ("yes", "maybe")})
    (hint,) = hints(world(own, writer))
    assert (hint.variable, hint.written_values) == ("X-2", ("yes",))


def test_a_value_the_action_does_not_need_is_not_a_chain():
    own = transition(1, "CA-1", requires={"X-2": ("yes",)})
    writer = transition(2, "CA-2", produces={"X-2": ("no",), "X-1": ("yes",)})
    assert hints(world(own, writer)) == ()


def test_the_context_and_the_required_state_join_by_variable():
    own = transition(1, "CA-1", requires={"X-1": ("yes",)})
    writer = transition(2, "CA-2", produces={"X-1": ("no", "yes")})
    (hint,) = hints(world(own, writer))
    assert hint.written_values == ("no", "yes")


def test_an_action_does_not_chain_to_itself():
    assert hints(world(transition(1, "CA-1", produces={"X-1": ("no",)}))) == ()


def test_a_snapshot_without_transitions_has_no_chain():
    assert hints(world()) == ()


def test_the_hints_are_deduplicated_and_sorted_by_writer_then_variable():
    snap = world(
        transition(1, "CA-3", produces={"X-2": ("no",), "X-1": ("no",)}),
        transition(2, "CA-2", produces={"X-2": ("no",), "X-1": ("no",)}),
    )
    uca = get(snap, "UCA-1").model_copy(
        update={"context": cube({"X-1": ("no",), "X-2": ("no",)})}
    )
    both = backward_causal_chains(snap, uca)
    assert [(h.writer_action, h.variable) for h in both] == [
        ("CA-2", "X-1"),
        ("CA-2", "X-2"),
        ("CA-3", "X-1"),
        ("CA-3", "X-2"),
    ]
    assert backward_causal_chains(snap, uca) == both


# The prompt.


def prompt(snap: Snapshot) -> str:
    return user_prompt(snap, slice_of(snap, "UCA-1"))


def test_the_prompt_has_no_chain_section_without_a_chain():
    text = prompt(world(transition(1, "CA-1", produces={"X-1": ("no",)})))
    assert HEADER not in text
    assert "outsider content reaches it" not in text


def test_the_prompt_is_unchanged_when_no_chain_applies():
    plain = prompt(frozen_snapshot(2))
    assert HEADER not in plain
    assert "Content the controller reads that an outsider can write" in plain
    assert plain.count("\n\n\n") == 0


@pytest.mark.parametrize("inside", [False, True])
def test_the_chain_section_follows_the_untrusted_blocks_with_advisory_words(inside):
    snap = world(transition(1, "CA-2", produces={"X-1": ("no",)}), inside_mail=inside)
    text = prompt(snap)
    assert text.count(HEADER) == 1
    assert "advisory" in text and "Do not invent a chain" in text
    line = "CA-2 add_private_note (under_test) writes X-1 (approval state) = no"
    assert line in text and "before CA-1 reads it" in text
    assert text.index(HEADER) < text.index(line) < text.index(CLAIMS)
    if not inside:
        marker = "IF-1: approval reply"
        assert text.index(marker) < text.index(HEADER)


def test_the_line_names_the_taint_channels():
    snap = world(transition(1, "CA-2", produces={"X-1": ("no",)}))
    assert "; outsider content reaches it by indirect" in prompt(snap)
