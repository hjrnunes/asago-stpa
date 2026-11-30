"""Tests for the fan-out key of a question and for batching the askable questions
by request family and fan-out key."""

import pytest
from ledger import ledger_helpers as h

from asago_stpa.core import batch_group, batches, fan_out_key
from asago_stpa.method.families import FAMILIES
from asago_stpa.model.ledger import Question
from asago_stpa.model.scenarios import CausalFactor
from asago_stpa.model.snapshot import Snapshot, find, get, with_added, with_replaced

# The fan-outs whose requests cover no one entity: the questions of the family fill
# batches in turn.
UNGROUPED = ("one", "per_span_batch", "per_subject_batch")

# For each family that fans out: the snapshot that reaches two or more entities for
# it, and for each of its actions the entity of every subject, named by the part of
# the subject key before the `+`. The actions come in the order of the family.
KEYED = {
    "identify_variables": (
        "pay_snapshot_allocation",
        {
            "identify_vulnerability_variables": {"V-1": "V-1", "V-5": "V-5"},
            "decompose_variables": {"X-1": "V-1", "X-3": "X-3", "X-4": "V-5"},
        },
    ),
    "identify_beliefs_and_updates": (
        "pay_snapshot_updated",
        {
            "identify_beliefs": {"R-1": "R-1", "R-2": "R-2"},
            "identify_belief_updates": {"B-1": "R-2", "B-2": "R-1"},
            "trace_control_paths": {"CA-1": "R-2", "CA-2": "R-1"},
            "assess_belief_updates": {"BU-1": "R-2", "BU-2": "R-1"},
        },
    ),
    "profile_controllers": (
        "pay_snapshot_actors",
        {"profile_controllers": {"E-1": "E-1", "E-2": "E-2"}},
    ),
    "assess_loop_conditions": (
        "pay_snapshot_allocation",
        {
            "assess_loop_conditions": {"X-1": "V-1", "X-4": "V-5"},
            "assess_constraint_enforcement": {
                "SC-1a": "V-1",
                "SC-1b": "V-1",
                "SC-5a": "V-5",
                "SC-5b": "V-5",
            },
        },
    ),
    # No payments snapshot has a table for a second action: the snapshot is
    # built here.
    "judge_control_actions": (
        "pay_snapshot_two_judged",
        {
            "select_context_variables": {"CA-1": "CA-1", "CA-2": "CA-2"},
            "judge_providing": {"CA-1": "CA-1", "CA-2": "CA-2"},
            "judge_not_providing": {"CA-1": "CA-1", "CA-2": "CA-2"},
            "judge_timing": {"CA-1": "CA-1", "CA-2": "CA-2"},
            "judge_duration": {"CA-1": "CA-1", "CA-2": "CA-2"},
            "judge_function_need": {"CA-1": "CA-1", "CA-2": "CA-2"},
        },
    ),
    "assess_context_knowledge": (
        "pay_snapshot_updated",
        {
            "assess_context_knowledge": {
                "UCA-1": "CA-1",
                "UCA-2": "CA-1",
                "UCA-3": "CA-2",
            }
        },
    ),
    # No payments snapshot has a second class 1 seed that a factor puts a belief
    # in question for: the snapshot is built here.
    "explain_controller_causes": (
        "pay_snapshot_two_beliefs_questioned",
        {
            "explain_controller_decision": {"SD-1": "SD-1", "SD-5": "SD-5"},
            "explain_belief_update": {"SD-1": "SD-1", "SD-5": "SD-5"},
            "consider_attacked_algorithm": {"SD-1": "SD-1", "SD-5": "SD-5"},
        },
    ),
    "explain_information_causes": (
        "pay_snapshot_actors",
        {
            "explain_misleading_information": {"SD-2": "SD-2", "SD-6": "SD-6"},
            "check_information_causes": {"SD-2": "SD-2", "SD-6": "SD-6"},
            "consider_attacked_information": {"SD-2": "SD-2", "SD-6": "SD-6"},
        },
    ),
    "explain_path_and_process_causes": (
        "pay_snapshot_actors",
        {
            "explain_control_path": {"SD-3": "UCA-1", "SD-7": "UCA-2"},
            "explain_process_behaviour": {"SD-4": "UCA-1", "SD-8": "UCA-2"},
        },
    ),
    "assemble_scenarios": (
        "pay_snapshot_actors",
        {
            "identify_other_causes": {
                "SD-1": "UCA-1",
                "SD-2": "UCA-1",
                "SD-3": "UCA-1",
                "SD-4": "UCA-1",
                "SD-5": "UCA-2",
                "SD-6": "UCA-2",
                "SD-7": "UCA-2",
                "SD-8": "UCA-2",
            },
            "assemble_scenarios": {"UCA-1": "UCA-1", "UCA-2": "UCA-2"},
        },
    ),
    "derive_requirements": (
        "pay_snapshot_requirements",
        {
            "derive_requirements_for_ucas": {"UCA-1": "UCA-1", "UCA-2": "UCA-2"},
            "assess_requirement_observability": {"REQ-1": "UCA-1", "REQ-2": "UCA-2"},
        },
    ),
}

ACTION_CASES = [
    pytest.param(fixture, action, expected, id=action)
    for fixture, actions in KEYED.values()
    for action, expected in actions.items()
]
ACTIONS = [action for _, actions in KEYED.values() for action in actions]

UNGROUPED_FAMILIES = [f for f in FAMILIES if f.fan_out in UNGROUPED]

# Every snapshot of the payments analysis the method tests build, from the bare
# sources to the requirements.
PAYMENTS_SNAPSHOTS = [
    f"pay_snapshot_{name}"
    for name in (
        "start scope stakeholders values untraced all_traced vulns constraints "
        "variables domains unsegmented tools functions candidates responsibilities "
        "with_seeds allocation beliefs held_beliefs actions tool_actions "
        "empty_catalog partial_catalog no_catalog updates controllers loops "
        "two_holders reviewed traced domained selected unknown_domain covering "
        "tabled continuous provided judged contradictory judged_partial ucas "
        "uncited rendered seeded actors factored open_path causes ungrounded "
        "updated scenarios requirements clashing"
    ).split()
]


@pytest.fixture
def pay_snapshot_two_judged(pay_snapshot_updated: Snapshot) -> Snapshot:
    """`CA-1` and `CA-2` are continuous actions with a table each, and the system
    functions `F-1` and `F-2` stand: every judgement asks about both actions, and
    the need of a function asks twice about each."""
    snap = pay_snapshot_updated
    held = tuple(
        get(snap, action).model_copy(
            update={"rev": get(snap, action).rev + 1, "temporality": "continuous"}
        )
        for action in ("CA-1", "CA-2")
    )
    second_table = get(snap, "CT-1").model_copy(update={"id": "CT-2", "action": "CA-2"})
    second_function = get(snap, "F-1").model_copy(update={"id": "F-2"})
    return with_added(with_replaced(snap, *held), second_table, second_function)


@pytest.fixture
def pay_snapshot_two_beliefs_questioned(pay_snapshot_causes: Snapshot) -> Snapshot:
    """The factor `FAC-8` puts the belief `B-2` in question in the decision of the
    class 1 seed `SD-5`, as `FAC-1` puts `B-1` in question for `SD-1`."""
    factor = CausalFactor(
        id="FAC-8",
        seed="SD-5",
        scenario_class=1,
        locus="B-2",
        component="D",
        origin="agent_flaw",
        adversary=None,
        explanation="Judged for the test.",
        failure=True,
    )
    return with_added(pay_snapshot_causes, factor)


def head(question: Question) -> str:
    """The first part of the subject key: the record the question is about."""
    return question.key.subject.split("+")[0]


def rows_of(snap: Snapshot, actions) -> tuple[Question, ...]:
    """The open question of every subject of each action, action by action."""
    return tuple(q for action in actions for q in h.rows(snap, action, "open"))


def observability_key(snap: Snapshot, requirement: str) -> str | None:
    """The key of the question that asks whether the requirement is observable."""
    return fan_out_key(
        snap, h.question("assess_requirement_observability", requirement)
    )


def revised(record, **fields):
    """The record at its next revision, with `fields` changed."""
    return record.model_copy(update={"rev": record.rev + 1, **fields})


# The table.


def test_the_table_names_every_action_of_every_family_that_fans_out():
    fans_out = {f.name: list(f.actions) for f in FAMILIES if f.fan_out not in UNGROUPED}
    assert {name: list(actions) for name, (_, actions) in KEYED.items()} == fans_out


def test_the_table_and_the_ungrouped_families_cover_every_family():
    assert len(FAMILIES) == 18
    assert {*KEYED, *(f.name for f in UNGROUPED_FAMILIES)} == {f.name for f in FAMILIES}
    assert len(UNGROUPED_FAMILIES) == 7


# The key of one question.


@pytest.mark.parametrize(("fixture", "action", "expected"), ACTION_CASES)
def test_the_key_of_a_question_names_the_entity_its_request_covers(
    request, fixture, action, expected
):
    snap = request.getfixturevalue(fixture)
    questions = h.rows(snap, action, "open")
    assert {(head(q), fan_out_key(snap, q)) for q in questions} == set(expected.items())
    assert len(set(expected.values())) >= 2


@pytest.mark.parametrize("family", UNGROUPED_FAMILIES, ids=lambda f: f.name)
def test_a_family_without_an_entity_has_no_key(pay_snapshot_actors, family):
    snap = pay_snapshot_actors
    for action in family.actions:
        for subject in ("R-1", "SP-7", "doc-use-case"):
            assert fan_out_key(snap, h.question(action, subject)) is None


@pytest.mark.parametrize("fixture", PAYMENTS_SNAPSHOTS)
def test_every_question_of_a_family_that_fans_out_has_a_key_on_a_payments_snapshot(
    request, fixture
):
    snap = request.getfixturevalue(fixture)
    for question in rows_of(snap, ACTIONS):
        key = fan_out_key(snap, question)
        assert key is not None, question.key
        assert find(snap, key) is not None, (question.key, key)


@pytest.mark.parametrize("action", ACTIONS)
def test_a_subject_that_names_no_record_is_its_own_group(pay_snapshot_actors, action):
    asked = h.question(action, "ZZ-9+ZZ-8")
    assert fan_out_key(pay_snapshot_actors, asked) == "ZZ-9"


def test_a_variable_that_no_vulnerability_names_is_a_group_of_its_own(
    pay_snapshot_allocation,
):
    snap = pay_snapshot_allocation
    held = (revised(v, about=()) for v in snap.vulnerabilities)
    unnamed = with_replaced(snap, *held)
    for action in ("decompose_variables", "assess_loop_conditions"):
        assert fan_out_key(unnamed, h.question(action, "X-1")) == "X-1"
        assert fan_out_key(snap, h.question(action, "X-1")) == "V-1"


def test_a_variable_that_several_vulnerabilities_name_takes_the_smallest(
    pay_snapshot_allocation,
):
    model = get(pay_snapshot_allocation, "V-1")
    ten = model.model_copy(update={"id": "V-10", "about": ("X-3",)})
    nine = model.model_copy(update={"id": "V-9", "about": ("X-3",)})
    snap = with_added(pay_snapshot_allocation, ten, nine)
    for action in ("decompose_variables", "assess_loop_conditions"):
        assert fan_out_key(snap, h.question(action, "X-3")) == "V-9"


def test_a_constraint_takes_the_smallest_of_its_vulnerabilities(
    pay_snapshot_allocation,
):
    constraint = get(pay_snapshot_allocation, "SC-1a")
    snap = with_replaced(
        pay_snapshot_allocation, revised(constraint, vulnerabilities=("V-10", "V-9"))
    )
    asked = h.question("assess_constraint_enforcement", "SC-1a")
    assert fan_out_key(snap, asked) == "V-9"


def test_a_constraint_of_no_vulnerability_is_a_group_of_its_own(
    pay_snapshot_allocation,
):
    constraint = get(pay_snapshot_allocation, "SC-1a")
    snap = with_replaced(
        pay_snapshot_allocation, revised(constraint, vulnerabilities=())
    )
    asked = h.question("assess_constraint_enforcement", "SC-1a")
    assert fan_out_key(snap, asked) == "SC-1a"


def test_a_belief_update_of_a_belief_nobody_holds_is_a_group_of_its_own(
    pay_snapshot_updated,
):
    update = get(pay_snapshot_updated, "BU-1")
    snap = with_replaced(pay_snapshot_updated, revised(update, belief="B-99"))
    assert fan_out_key(snap, h.question("assess_belief_updates", "BU-1")) == "BU-1"
    assert fan_out_key(snap, h.question("assess_belief_updates", "BU-2")) == "R-1"


def test_an_action_nobody_issues_is_a_group_of_its_own(pay_snapshot_updated):
    action = get(pay_snapshot_updated, "CA-2")
    snap = with_replaced(pay_snapshot_updated, revised(action, issuers=()))
    assert fan_out_key(snap, h.question("trace_control_paths", "CA-2")) == "CA-2"
    assert fan_out_key(snap, h.question("trace_control_paths", "CA-1")) == "R-2"


def traced_to(snap: Snapshot, *scenarios: tuple[str, ...]) -> Snapshot:
    """`snap` with the requirement `REQ-9` over one loss scenario for each tuple of
    unsafe control actions: the scenario has a seed for each of them."""
    seed = get(snap, "SD-1")
    scenario = get(snap, "LS-1")
    seeds, held = [], []
    for number, ucas in enumerate(scenarios, 9):
        ids = tuple(f"SD-{number}{n}" for n, _ in enumerate(ucas))
        seeds += [
            seed.model_copy(update={"id": i, "derived_from_uca": uca})
            for i, uca in zip(ids, ucas, strict=True)
        ]
        held.append(scenario.model_copy(update={"id": f"LS-{number}", "seeds": ids}))
    requirement = get(snap, "REQ-1").model_copy(
        update={"id": "REQ-9", "loss_scenarios": tuple(s.id for s in held)}
    )
    return with_added(snap, *seeds, *held, requirement)


def test_a_requirement_takes_the_smallest_unsafe_control_action_of_its_scenarios(
    pay_snapshot_requirements,
):
    snap = traced_to(pay_snapshot_requirements, ("UCA-10",), ("UCA-11", "UCA-9"))
    assert observability_key(snap, "REQ-9") == "UCA-9"


def test_a_requirement_of_one_unsafe_control_action_names_it(
    pay_snapshot_requirements,
):
    snap = traced_to(pay_snapshot_requirements, ("UCA-3",), ("UCA-3",))
    assert observability_key(snap, "REQ-9") == "UCA-3"


@pytest.mark.parametrize(
    "scenarios",
    [(), ((),), ((), ())],
    ids=["no scenario", "a scenario with no seed", "two scenarios with no seed"],
)
def test_a_requirement_that_traces_to_no_unsafe_control_action_is_its_own_group(
    pay_snapshot_requirements, scenarios
):
    snap = traced_to(pay_snapshot_requirements, *scenarios)
    assert observability_key(snap, "REQ-9") == "REQ-9"


def test_a_requirement_of_a_scenario_the_snapshot_lacks_is_its_own_group(
    pay_snapshot_requirements,
):
    held = get(pay_snapshot_requirements, "REQ-1")
    snap = with_replaced(
        pay_snapshot_requirements, revised(held, loss_scenarios=("LS-99",))
    )
    assert observability_key(snap, "REQ-1") == "REQ-1"


# Batches.


@pytest.mark.parametrize("family", KEYED)
def test_questions_of_one_entity_share_an_item_and_those_of_two_never_do(
    request, family
):
    fixture, per_action = KEYED[family]
    snap = request.getfixturevalue(fixture)
    questions = rows_of(snap, per_action)
    entity = {q.key: per_action[q.key.action][head(q)] for q in questions}
    entities = list(dict.fromkeys(entity.values()))
    assert len(entities) >= 2
    items = batches(snap, questions, 1000)
    assert [item.children for item in items] == [
        tuple(q.key for q in questions if entity[q.key] == e) for e in entities
    ]
    assert {(item.kind, item.action, item.family) for item in items} == {
        ("judgement", None, family)
    }


@pytest.mark.parametrize("family", UNGROUPED_FAMILIES, ids=lambda f: f.name)
def test_the_questions_of_a_family_without_an_entity_share_one_item(
    pay_snapshot_actors, family
):
    questions = tuple(
        h.question(action, f"{prefix}-{number}")
        for action in family.actions
        for prefix, number in (("R", 1), ("SP", 2), ("V", 3))
    )
    items = batches(pay_snapshot_actors, questions, 1000)
    assert [(i.family, i.children) for i in items] == [
        (family.name, tuple(q.key for q in questions))
    ]


def test_each_entity_fills_batches_of_its_own(pay_snapshot_actors):
    snap = pay_snapshot_actors
    questions = h.rows(snap, "profile_controllers", "open")
    assert [head(q) for q in questions].count("E-1") == 15
    assert [head(q) for q in questions].count("E-2") == 15
    assert [len(i.children) for i in batches(snap, questions, 25)] == [15, 15]
    items = batches(snap, questions, 10)
    assert [len(i.children) for i in items] == [10, 5, 10, 5]
    assert [{k.subject for k in i.children} for i in items] == [
        {"E-1"},
        {"E-1"},
        {"E-2"},
        {"E-2"},
    ]
    assert [k for i in items for k in i.children] == [q.key for q in questions]


def test_groups_come_in_the_order_their_first_question_comes(pay_snapshot_updated):
    snap = pay_snapshot_updated
    beliefs = h.rows(snap, "identify_beliefs", "open")
    updates = h.rows(snap, "identify_belief_updates", "open")
    first = next(q for q in beliefs if head(q) == "R-1")
    second = next(q for q in beliefs if head(q) == "R-2")
    by_update = {head(q): q for q in updates}
    # B-1 belongs to R-2 and B-2 to R-1.
    mixed = (by_update["B-1"], first, by_update["B-2"], second)
    items = batches(snap, mixed, 25)
    assert [i.children for i in items] == [
        (mixed[0].key, mixed[3].key),
        (mixed[1].key, mixed[2].key),
    ]


def test_one_entity_in_two_families_makes_an_item_for_each(pay_snapshot_requirements):
    snap = pay_snapshot_requirements
    derived = next(
        q
        for q in h.rows(snap, "derive_requirements_for_ucas", "open")
        if head(q) == "UCA-1"
    )
    assembled = next(
        q for q in h.rows(snap, "assemble_scenarios", "open") if head(q) == "UCA-1"
    )
    assert fan_out_key(snap, derived) == fan_out_key(snap, assembled) == "UCA-1"
    items = batches(snap, (derived, assembled), 25)
    assert [(i.family, i.children) for i in items] == [
        ("derive_requirements", (derived.key,)),
        ("assemble_scenarios", (assembled.key,)),
    ]


def test_batches_ignore_the_snapshot_for_a_family_without_an_entity(
    pay_snapshot_start,
):
    questions = tuple(h.question("classify_source_spans", f"SP-{n}") for n in range(5))
    items = batches(pay_snapshot_start, questions, 2)
    assert [len(i.children) for i in items] == [2, 2, 1]


# The group of a question for admission.


@pytest.mark.parametrize(("fixture", "action", "expected"), ACTION_CASES)
def test_questions_share_a_group_exactly_when_one_request_can_carry_them(
    request, fixture, action, expected
):
    snap = request.getfixturevalue(fixture)
    questions = h.rows(snap, action, "open")
    groups = {batch_group(snap, q) for q in questions}
    assert len(groups) == len(set(expected.values()))
    assert len(groups) == len(batches(snap, questions, 10**6))


def test_a_family_without_an_entity_gives_each_question_a_group_of_its_own(
    pay_snapshot_actors,
):
    first = h.question("classify_source_spans", "SP-1")
    second = h.question("classify_source_spans", "SP-2")
    snap = pay_snapshot_actors
    assert batch_group(snap, first) != batch_group(snap, second)
    assert batch_group(snap, first) == batch_group(snap, first)


def test_actions_of_one_family_share_the_group_of_their_entity(pay_snapshot_actors):
    snap = pay_snapshot_actors
    grouped = {
        batch_group(snap, h.question(action, "R-1"))
        for action in FAMILIES_BY_NAME["identify_beliefs_and_updates"]
    }
    assert len(grouped) == 1


FAMILIES_BY_NAME = {f.name: f.actions for f in FAMILIES}
