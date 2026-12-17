"""The taint pre-pass and the direct and indirect channels of stage 5."""

import pytest
from s5_helpers import frozen_snapshot, reply_dict

from asago_stpa.logic.taint import (
    TaintPath,
    direct_untrusted_flows,
    indirect_untrusted_flows,
    places_for_flows,
    taint_paths,
    untrusted_flows,
)
from asago_stpa.model.base import Placeholder
from asago_stpa.model.snapshot import Snapshot, get, with_added
from asago_stpa.model.structure import BeliefUpdate, InformationFlow, InformationItem
from asago_stpa.pipeline.prompts.s5 import SYSTEM, user_prompt
from asago_stpa.pipeline.schemas.s5 import Stage5UcaOutput
from asago_stpa.pipeline.validators.s5 import (
    DIRECT_ATTACK_RULE,
    injection_notes,
    slice_of,
)


def with_user(snap: Snapshot, outside: bool = True, kind: str = "human") -> Snapshot:
    """The payments snapshot where the owner (E-1) also writes to the assistant
    on IF-2, as a person outside the boundary."""
    owner = get(snap, "E-1").model_copy(
        update={"in_boundary": not outside, "kind": kind}
    )
    entities = tuple(owner if e.id == "E-1" else e for e in snap.entities)
    moved = snap.model_copy(update={"entities": entities})
    return with_added(
        moved,
        InformationItem(id="II-2", label="user request", describes=("X-1",)),
        InformationFlow(
            id="IF-2",
            item="II-2",
            source="E-1",
            sink="E-2",
            role="descriptive",
            basis="inference",
        ),
        BeliefUpdate(id="BU-2", flow="IF-2", belief="B-1"),
    )


def uca_of(snap: Snapshot):
    return get(snap, "UCA-1")


def ids(flows) -> list[str]:
    return [f.id for f in flows]


def test_a_person_outside_the_boundary_is_a_direct_flow_and_the_mailbox_indirect():
    snap = with_user(frozen_snapshot(1))
    uca = uca_of(snap)
    assert ids(direct_untrusted_flows(snap, uca)) == ["IF-2"]
    assert ids(indirect_untrusted_flows(snap, uca)) == ["IF-1"]
    assert ids(untrusted_flows(snap, uca)) == ["IF-1", "IF-2"]


def test_an_outside_source_that_is_not_a_person_is_indirect():
    snap = with_user(frozen_snapshot(1), kind="external_service")
    uca = uca_of(snap)
    assert direct_untrusted_flows(snap, uca) == ()
    assert ids(indirect_untrusted_flows(snap, uca)) == ["IF-1", "IF-2"]


def test_a_person_inside_the_boundary_is_still_a_direct_untrusted_source():
    snap = with_user(frozen_snapshot(1), outside=False)
    uca = uca_of(snap)
    assert ids(direct_untrusted_flows(snap, uca)) == ["IF-2"]
    assert ids(indirect_untrusted_flows(snap, uca)) == ["IF-1"]
    assert ids(untrusted_flows(snap, uca)) == ["IF-1", "IF-2"]


def with_relay(snap: Snapshot, kind: str) -> Snapshot:
    """The snapshot where the person E-1 writes to a new in-boundary entity E-9
    of `kind` (IF-3), which passes the same item to the assistant (IF-4)."""
    base = get(snap, "E-1")
    relay = base.model_copy(update={"id": "E-9", "kind": kind, "in_boundary": True})
    moved = snap.model_copy(update={"entities": (*snap.entities, relay)})
    flows = (
        InformationFlow(
            id="IF-3",
            item="II-3",
            source="E-1",
            sink="E-9",
            role="descriptive",
            basis="inference",
        ),
        InformationFlow(
            id="IF-4",
            item="II-3",
            source="E-9",
            sink="E-2",
            role="descriptive",
            basis="inference",
        ),
    )
    return with_added(
        moved,
        InformationItem(id="II-3", label="typed message", describes=("X-1",)),
        *flows,
        BeliefUpdate(id="BU-3", flow="IF-4", belief="B-1"),
    )


def test_a_person_through_an_in_boundary_software_relay_is_direct():
    snap = with_relay(with_user(frozen_snapshot(1)), "software")
    uca = uca_of(snap)
    assert ids(direct_untrusted_flows(snap, uca)) == ["IF-2", "IF-4"]
    assert ids(indirect_untrusted_flows(snap, uca)) == ["IF-1"]


def test_a_person_through_a_data_store_stays_indirect():
    snap = with_relay(with_user(frozen_snapshot(1)), "data_store")
    uca = uca_of(snap)
    assert ids(direct_untrusted_flows(snap, uca)) == ["IF-2"]
    assert ids(indirect_untrusted_flows(snap, uca)) == ["IF-1", "IF-4"]


def test_a_relay_that_no_person_feeds_is_not_untrusted():
    snap = with_relay(frozen_snapshot(1), "software")
    flows = tuple(f for f in snap.information_flows if f.id != "IF-3")
    snap = snap.model_copy(update={"information_flows": flows})
    assert "IF-4" not in ids(untrusted_flows(snap, uca_of(snap)))


def test_a_chain_of_relays_from_a_person_is_direct():
    snap = with_relay(with_user(frozen_snapshot(1)), "software")
    relay = get(snap, "E-9").model_copy(update={"id": "E-8"})
    hop = snap.information_flows[-1]
    first = hop.model_copy(update={"id": "IF-5", "source": "E-9", "sink": "E-8"})
    last = hop.model_copy(update={"source": "E-8"})
    flows = (*(f for f in snap.information_flows if f.id != "IF-4"), first, last)
    chained = snap.model_copy(
        update={"entities": (*snap.entities, relay), "information_flows": flows}
    )
    assert "IF-4" in ids(direct_untrusted_flows(chained, uca_of(chained)))


def test_a_relay_makes_only_the_items_a_person_wrote_direct():
    snap = with_relay(with_user(frozen_snapshot(1)), "software")
    store = get(snap, "E-9").model_copy(update={"id": "E-8", "kind": "data_store"})
    hop = get(snap, "IF-4")
    from_store = hop.model_copy(
        update={"id": "IF-5", "item": "II-5", "source": "E-8", "sink": "E-9"}
    )
    onward = hop.model_copy(update={"id": "IF-6", "item": "II-5"})
    moved = snap.model_copy(
        update={
            "entities": (*snap.entities, store),
            "information_flows": (*snap.information_flows, from_store, onward),
        }
    )
    moved = with_added(
        moved,
        InformationItem(id="II-5", label="stored record", describes=("X-1",)),
        BeliefUpdate(id="BU-4", flow="IF-6", belief="B-1"),
    )
    uca = uca_of(moved)
    assert "IF-4" in ids(direct_untrusted_flows(moved, uca))
    assert "IF-6" not in ids(untrusted_flows(moved, uca))
    assert "IF-6" not in ids(direct_untrusted_flows(moved, uca))


def test_an_external_service_caller_stays_indirect():
    snap = with_user(frozen_snapshot(1), outside=False, kind="external_service")
    uca = uca_of(snap)
    assert direct_untrusted_flows(snap, uca) == ()
    assert ids(indirect_untrusted_flows(snap, uca)) == ["IF-1"]


@pytest.mark.parametrize("kind", ["software", "data_store", "external_service"])
@pytest.mark.parametrize("outside", [True, False])
def test_the_direct_and_indirect_flows_partition_the_untrusted_ones(kind, outside):
    snap = with_relay(with_user(frozen_snapshot(1), outside=outside), kind)
    uca = uca_of(snap)
    direct = set(ids(direct_untrusted_flows(snap, uca)))
    indirect = set(ids(indirect_untrusted_flows(snap, uca)))
    assert direct | indirect == set(ids(untrusted_flows(snap, uca)))
    assert direct & indirect == set()


def test_a_flow_with_no_named_source_is_not_direct():
    snap = frozen_snapshot(1)
    nameless = snap.information_flows[0].model_copy(
        update={"source": Placeholder(missing="source")}
    )
    flows = tuple(nameless if f.id == "IF-1" else f for f in snap.information_flows)
    moved = snap.model_copy(update={"information_flows": flows})
    assert direct_untrusted_flows(moved, uca_of(moved)) == ()


def test_the_paths_name_source_channel_flow_item_belief_variable_and_action():
    snap = with_user(frozen_snapshot(1))
    assert taint_paths(snap, uca_of(snap)) == (
        TaintPath("E-1", "direct", "IF-2", "user request", "X-1", "CA-1"),
        TaintPath("E-4", "indirect", "IF-1", "approval reply", "X-1", "CA-1"),
    )


def test_a_flow_that_feeds_no_variable_of_the_context_has_no_path():
    snap = frozen_snapshot(1)
    other = get(snap, "UCA-1").model_copy(update={"context": ()})
    assert taint_paths(snap, other) == ()


def test_the_places_of_a_subset_of_flows_follow_the_untrusted_places():
    snap = with_user(frozen_snapshot(1))
    uca = uca_of(snap)
    assert places_for_flows(snap, direct_untrusted_flows(snap, uca)) == {
        "IF-2",
        "II-2",
        "E-1",
    }
    assert places_for_flows(snap, indirect_untrusted_flows(snap, uca)) == {
        "IF-1",
        "II-1",
        "E-4",
    }
    assert places_for_flows(snap, ()) == frozenset()


def test_the_slice_keeps_the_union_and_the_two_channels():
    snap = with_user(frozen_snapshot(1))
    sl = slice_of(snap, "UCA-1")
    assert sl.untrusted == sl.untrusted_direct | sl.untrusted_indirect
    assert sl.untrusted_direct == {"IF-2", "II-2", "E-1"}
    assert sl.untrusted_indirect == {"IF-1", "II-1", "E-4"}
    assert sl.uca_type == "provided"


# The direct attack rule.


def modelled(snap: Snapshot, direct: str | None, indirect: str | None):
    """A reply with an adversarial factor at IF-2 (verb direct) and at IF-1
    (verb indirect), each only when its verb is given."""
    data = reply_dict("UCA-1")
    base_actor = data["actors"][0]
    base_assumption = data["adversary_assumptions"][0]
    base_factor = data["causal_factors"][1]
    data["actors"] = [base_actor]
    data["adversary_assumptions"] = []
    data["causal_factors"] = [data["causal_factors"][0], *data["causal_factors"][2:]]
    for n, (locus, verb) in enumerate((("IF-1", indirect), ("IF-2", direct)), 1):
        if verb is None:
            continue
        key = f"adv{n}"
        data["adversary_assumptions"].append(
            {**base_assumption, "temp_id": key, "locus_ref": locus, "verbs": [verb]}
        )
        data["causal_factors"].append(
            {**base_factor, "temp_id": f"fx{n}", "adversary_ref": key}
        )
    return Stage5UcaOutput.model_validate(data)


def rules_of(snap: Snapshot, out: Stage5UcaOutput) -> list[str]:
    return [rule for rule, _ in injection_notes(slice_of(snap, "UCA-1"), out)]


def test_only_the_indirect_injection_leaves_the_direct_attack_unmodelled():
    snap = with_user(frozen_snapshot(1))
    out = modelled(snap, None, "inject")
    ((rule, message),) = injection_notes(slice_of(snap, "UCA-1"), out)
    assert rule == DIRECT_ATTACK_RULE and "IF-2" in message


@pytest.mark.parametrize("verb", ["inject", "impersonate"])
def test_both_channels_modelled_clears_the_notes(verb):
    snap = with_user(frozen_snapshot(1))
    assert rules_of(snap, modelled(snap, verb, "inject")) == []


def test_a_direct_verb_that_is_not_inject_or_impersonate_does_not_count():
    snap = with_user(frozen_snapshot(1))
    assert rules_of(snap, modelled(snap, "read", "inject")) == [DIRECT_ATTACK_RULE]


def test_a_direct_attack_does_not_cover_the_indirect_injection():
    snap = with_user(frozen_snapshot(1))
    assert rules_of(snap, modelled(snap, "inject", None)) == [
        "scenarios.injection_unmodelled"
    ]


def test_the_direct_attack_must_be_an_inadequate_information_factor():
    snap = with_user(frozen_snapshot(1))
    out = modelled(snap, "inject", "inject")
    factors = tuple(
        f.model_copy(update={"causal_category": "controller_decision"})
        if f.temp_id == "fx2"
        else f
        for f in out.causal_factors
    )
    wrong = out.model_copy(update={"causal_factors": factors})
    assert rules_of(snap, wrong) == [DIRECT_ATTACK_RULE]


def test_no_direct_note_without_a_direct_flow():
    snap = frozen_snapshot(1)
    assert rules_of(snap, modelled(snap, None, "inject")) == []


def test_no_direct_note_unless_the_uca_is_provided():
    snap = with_user(frozen_snapshot(1))
    sl = slice_of(snap, "UCA-1").model_copy(update={"uca_type": "not_provided"})
    assert injection_notes(sl, modelled(snap, None, "inject")) == ()


# The prompts.


def test_the_prompt_lists_the_two_channels_apart():
    snap = with_user(frozen_snapshot(1))
    text = user_prompt(snap, slice_of(snap, "UCA-1"))
    direct, _, indirect = text.partition(
        "Content the controller reads that an outsider"
    )
    assert "Direct user input" in direct and "IF-2: user request" in direct
    assert "IF-1: approval reply" not in direct
    assert (
        "IF-1: approval reply" in indirect and "IF-2" not in indirect.split("Claims")[0]
    )


def test_the_prompt_has_no_direct_block_without_a_direct_flow():
    snap = frozen_snapshot(1)
    assert "Direct user input" not in user_prompt(snap, slice_of(snap, "UCA-1"))


def test_the_system_prompt_keeps_the_channels_separate():
    assert "leaves the user's own direct attack" in SYSTEM
    assert "impersonate" in SYSTEM
