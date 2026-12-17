"""Tests for the scenario seeds of every unsafe control action type."""

from typing import get_args

import pytest
from logic_helpers import N, defaults_for, uca

from asago_stpa.logic.render import Names
from asago_stpa.logic.seeds import (
    seed_flows,
    seed_path,
    seed_scenarios,
)
from asago_stpa.model.base import Placeholder
from asago_stpa.model.claims import EventRef
from asago_stpa.model.scenarios import CAUSAL_CATEGORIES, ScenarioSeed
from asago_stpa.model.ucas import DurationSpec, TimingSpec, UcaType

DUE = N.model_copy(update={"other_action": "the invoice due date"})
BARE = Names(controller="Ledger Assistant", action="pay invoice", context="")
NO_FLOWS = Placeholder(
    missing="information reaching Ledger Assistant about Maria has not approved"
)
NO_PATH = Placeholder(missing="delivery path of pay invoice")

# What the 28 forms say for the payments UCA and the labels in `DUE`. `<T>` stands
# for the relation text of the type's own timing or duration.
LA = "Ledger Assistant"
WHEN = "when Maria has not approved"
GOLDEN = {
    "provided": (
        f"{LA} provides pay invoice {WHEN}, although its information shows "
        "Maria has not approved",
        f"{LA} provides pay invoice because its information does not show "
        "Maria has not approved, while the context holds",
        f"{LA} does not provide pay invoice {WHEN}, yet the action reaches the process",
        f"The control action pay invoice does not reach the process {WHEN}, "
        "yet the process acts as if it had",
    ),
    "not_provided": (
        f"{LA} does not provide pay invoice {WHEN}, although its information "
        "shows Maria has not approved",
        f"{LA} does not provide pay invoice because its information does not "
        "show Maria has not approved",
        f"{LA} provides pay invoice {WHEN}, yet the action is not delivered",
        f"The control action pay invoice is delivered {WHEN}, yet the process "
        "does not act on it",
    ),
    "too_early": (
        f"{LA} provides pay invoice early (<T>) {WHEN}, although its "
        "information shows the timing",
        f"{LA} provides pay invoice early because its information misstates the timing",
        f"{LA} provides pay invoice on time, yet the path delivers it early (<T>)",
        "The control action pay invoice arrives on time, yet the process acts "
        "early (<T>)",
    ),
    "too_late": (
        f"{LA} provides pay invoice late (<T>) {WHEN}, although its "
        "information shows the timing",
        f"{LA} provides pay invoice late because its information misstates the timing",
        f"{LA} provides pay invoice on time, yet the path delays it (<T>)",
        "The control action pay invoice arrives on time, yet the process "
        "responds late (<T>)",
    ),
    "out_of_order": (
        f"{LA} provides pay invoice out of order (<T>) {WHEN}",
        f"{LA} orders pay invoice wrongly because its information misstates the order",
        f"{LA} issues pay invoice in order, yet the path reorders it (<T>)",
        "The control action pay invoice arrives in order, yet the process "
        "executes out of order",
    ),
    "stopped_too_soon": (
        f"{LA} stops pay invoice too soon (<T>) {WHEN}",
        f"{LA} stops pay invoice too soon because its information misstates the need",
        f"{LA} continues pay invoice, yet the path stops applying it (<T>)",
        "The control action pay invoice continues, yet the process stops "
        "responding (<T>)",
    ),
    "applied_too_long": (
        f"{LA} applies pay invoice too long (<T>) {WHEN}",
        f"{LA} keeps pay invoice because its information misstates the need",
        f"{LA} stops pay invoice, yet the path keeps applying it (<T>)",
        "The control action pay invoice stops, yet the process keeps acting (<T>)",
    ),
}
RELATIONS = {
    "provided": "",
    "not_provided": "",
    "too_early": "before the invoice due date, bound TBD",
    "too_late": "later than the invoice due date, bound 1 day",
    "out_of_order": "out of order with the invoice due date, bound TBD",
    "stopped_too_soon": "stopped before the invoice due date, bound TBD",
    "applied_too_long": "continued after the invoice due date, bound 2 hours",
}


def timing(relation="later_than", bound=None, status="unresolved", ref="X-6"):
    return TimingSpec(
        reference=EventRef(kind="state_change", ref=ref),
        relation=relation,
        bound=bound,
        bound_status=status,
    )


def duration(relation, bound=None, status="unresolved", reference="X-6"):
    return DurationSpec(
        relation=relation,
        reference=None
        if reference is None
        else EventRef(kind="state_change", ref=reference),
        bound=bound,
        bound_status=status,
    )


@pytest.mark.parametrize("uca_type", get_args(UcaType))
def test_every_type_gives_four_categories(uca_type):
    u = uca(uca_type, **defaults_for(uca_type))
    seeds = seed_scenarios(u, N, flows=(), path=None, first_id=1)
    assert [s.causal_category for s in seeds] == list(CAUSAL_CATEGORIES)
    assert [s.uca_occurs for s in seeds] == [True, True, False, False]
    assert all(
        s.uca_type == uca_type and s.timing == u.timing and s.duration == u.duration
        for s in seeds
    )


def test_placeholders_and_known_paths():
    seeds = seed_scenarios(uca("provided"), N, flows=(), path=None, first_id=1)
    assert isinstance(seeds[1].flows, Placeholder)
    assert isinstance(seeds[2].path, Placeholder)
    seeds = seed_scenarios(
        uca("provided"), N, flows=("IF-2",), path=("E-5", "E-4"), first_id=5
    )
    assert [s.id for s in seeds] == ["SD-5", "SD-6", "SD-7", "SD-8"]
    assert seeds[1].flows == ("IF-2",) and seeds[2].path == ("E-5", "E-4")


def test_the_seed_ids_follow_the_first_id():
    seeds = seed_scenarios(uca("provided"), N, flows=(), path=None, first_id=1)
    assert [s.id for s in seeds] == ["SD-1", "SD-2", "SD-3", "SD-4"]
    seeds = seed_scenarios(uca("provided"), N, flows=(), path=None, first_id=12)
    assert [s.id for s in seeds] == ["SD-12", "SD-13", "SD-14", "SD-15"]


def test_each_seed_names_its_uca_and_copies_its_timing():
    u = uca("too_late", id="UCA-7", timing=timing(bound="1 day", status="specified"))
    seeds = seed_scenarios(u, DUE, flows=(), path=None, first_id=1)
    assert {s.derived_from_uca for s in seeds} == {"UCA-7"}
    assert all(s.timing == u.timing and s.duration is None for s in seeds)


def test_each_seed_copies_the_duration_of_its_uca():
    u = uca("applied_too_long", **defaults_for("applied_too_long"))
    seeds = seed_scenarios(u, N, flows=(), path=None, first_id=1)
    assert all(s.duration == u.duration and s.timing is None for s in seeds)


def test_the_seeds_are_valid_records():
    seeds = seed_scenarios(uca("provided"), N, flows=(), path=None, first_id=1)
    assert isinstance(seeds, tuple)
    assert all(isinstance(s, ScenarioSeed) for s in seeds)
    assert all(s.rev == 0 and s.derived_from == () for s in seeds)


def test_flows_belong_to_class_2_and_the_path_to_class_3():
    seeds = seed_scenarios(
        uca("provided"), N, flows=("IF-2",), path=("E-5",), first_id=1
    )
    assert [s.flows for s in seeds] == [(), ("IF-2",), (), ()]
    assert [s.path for s in seeds] == [(), (), ("E-5",), ()]


def test_open_flows_and_paths_are_placeholders_in_their_class_only():
    seeds = seed_scenarios(uca("provided"), N, flows=(), path=None, first_id=1)
    assert [s.flows for s in seeds] == [(), NO_FLOWS, (), ()]
    assert [s.path for s in seeds] == [(), (), NO_PATH, ()]


def test_known_flows_are_kept_and_empty_ones_are_open():
    assert seed_flows(("IF-2", "IF-3"), N) == ("IF-2", "IF-3")
    assert seed_flows((), N) == NO_FLOWS


def test_a_known_path_is_kept_and_a_missing_or_empty_one_is_open():
    assert seed_path(("E-5", "E-4"), N) == ("E-5", "E-4")
    assert seed_path((), N) == NO_PATH
    assert seed_path(None, N) == NO_PATH


def test_placeholders_name_the_controller_the_context_and_the_action():
    names = Names(controller="Planner", action="book room", context="the room is free")
    assert seed_flows((), names).missing == (
        "information reaching Planner about the room is free"
    )
    assert seed_path(None, names).missing == "delivery path of book room"


@pytest.mark.parametrize("uca_type", get_args(UcaType))
def test_the_same_inputs_give_the_same_seeds(uca_type):
    def build():
        u = uca(uca_type, **defaults_for(uca_type))
        return seed_scenarios(u, DUE, (), None, 1)

    assert build() == build()
    assert [s.model_dump_json() for s in build()] == [
        s.model_dump_json() for s in build()
    ]


def test_a_seed_holds_no_prose():
    (seed, *_) = seed_scenarios(uca("provided"), N, flows=(), path=None, first_id=1)
    assert "skeleton" not in type(seed).model_fields


@pytest.mark.parametrize("uca_type", get_args(UcaType))
def test_each_uca_gets_one_seed_for_each_category(uca_type):
    u = uca(uca_type, **defaults_for(uca_type))
    seeds = seed_scenarios(u, N, flows=(), path=None, first_id=1)
    assert [(s.causal_category, s.uca_occurs) for s in seeds] == [
        ("controller_decision", True),
        ("inadequate_information", True),
        ("control_path", False),
        ("controlled_process", False),
    ]


def test_a_seed_with_an_empty_context_names_the_context_in_its_placeholder():
    seeds = seed_scenarios(uca("provided"), BARE, flows=(), path=None, first_id=1)
    assert seeds[1].flows == Placeholder(
        missing="information reaching Ledger Assistant about the context"
    )
