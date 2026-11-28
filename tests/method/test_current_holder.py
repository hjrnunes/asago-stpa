"""The step reads the current holder of a responsibility: when an older and a
newer allocation give one responsibility to two entities, the newer decides."""

import pytest
from method_helpers import settle_deterministic_for_tests

from asago_stpa.method import identify_loss_scenarios as scenarios
from asago_stpa.method import identify_ucas as ucas
from asago_stpa.model.snapshot import Snapshot, get
from asago_stpa.model.structure import ResponsibilityAllocation


@pytest.fixture
def renewed(pay_snapshot_rendered: Snapshot) -> Snapshot:
    """The owner `E-1` held `R-2` first; the allocation `RAL-2` gave it to the
    assistant `E-2` later."""
    older = ResponsibilityAllocation(
        id="RAL-9",
        responsibility="R-2",
        holder="E-1",
        share="sole",
        basis="inference",
    )
    return pay_snapshot_rendered.model_copy(
        update={"allocations": (older, *pay_snapshot_rendered.allocations)}
    )


def test_the_scenario_controller_is_the_holder_of_the_latest_allocation(renewed):
    action = get(renewed, "CA-1")
    holder = scenarios._controller_of(renewed, action)
    assert holder is not None
    assert holder.id == "E-2"
    assert scenarios._holder(renewed, "R-2") == holder


def test_a_scenario_flaw_of_the_responsibility_is_the_flaw_of_the_latest_holder(
    renewed,
):
    assert scenarios._entity_of(renewed, "R-2") == get(renewed, "E-2")
    assert scenarios._origin_of(renewed, "R-2") == "agent_flaw"


def test_the_scenario_seed_names_the_latest_controller(renewed):
    seeded = settle_deterministic_for_tests(renewed, ["seed_scenarios"])
    skeletons = [s.skeleton for s in seeded.seeds if s.derived_from_uca == "UCA-2"]
    assert skeletons
    assert skeletons[0].startswith("The assistant provides pay invoice")


def test_the_uca_controller_is_the_latest_allocation_and_its_holder(renewed):
    allocation, entity = ucas._controller(renewed, get(renewed, "CA-1"))
    assert (allocation.id, entity.id) == ("RAL-2", "E-2")


def test_the_uca_words_name_the_latest_controller(renewed):
    uca = get(renewed, "UCA-2")
    names = ucas._names(renewed, uca, get(renewed, "CA-1"))
    assert names.controller == "The assistant"


def test_the_uca_inputs_are_those_of_the_latest_controller(
    renewed, pay_snapshot_rendered
):
    """The flows `IF-1` and `IF-2` end at `E-2`, and none ends at `E-1`."""
    action = get(renewed, "CA-1")
    empty = ucas.collection("controller_inputs", ())
    assert ucas._inputs_read(renewed, action) != (empty,)
    assert ucas._inputs_read(renewed, action) == ucas._inputs_read(
        pay_snapshot_rendered, action
    )


def test_the_uca_words_read_the_latest_allocation_and_holder(renewed):
    read = ucas._words_read(renewed, get(renewed, "UCA-2"))
    ids = {r.id for r in read}
    assert {"RAL-2", "E-2"} <= ids
    assert "RAL-9" not in ids
