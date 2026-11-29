"""The root actions follow from the requirements of the method.

A root is a judgement action that the handoff (`derive_ucas`) cannot be reached
without and that alone makes a kind of record. The tests recompute the set with
a plain transitive closure, so they do not share code with `root_actions`.
"""

from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.method.roots import HANDOFF, ROOT_ACTIONS, root_actions

BY_NAME = {spec.name: spec for spec in ACTION_SPECS}

# The roots, in method order, with the number of actions that need each one
# (transitively) and, of those, the judgement actions.
EXPECTED = {
    "define_scope": (61, 43),
    "identify_stakeholders": (60, 42),
    "identify_stakeholder_values": (59, 41),
    "relate_risks_to_losses": (56, 38),
    "identify_vulnerabilities": (54, 37),
    "derive_system_constraints": (52, 35),
    "identify_system_functions": (49, 33),
    "assign_responsibilities": (48, 32),
    "identify_responsibility_constraints": (44, 28),
    "trace_control_paths": (44, 28),
    "identify_beliefs": (39, 25),
    "identify_belief_updates": (37, 24),
    "assess_loop_conditions": (34, 21),
    "assess_constraint_enforcement": (34, 21),
    "assess_coordination": (33, 20),
    "select_context_variables": (31, 19),
}


def needs(name: str) -> frozenset[str]:
    """Every action that `name` requires, directly or through others."""
    found: set[str] = set()
    todo = list(BY_NAME[name].requires)
    while todo:
        item = todo.pop()
        if item not in found:
            found.add(item)
            todo.extend(BY_NAME[item].requires)
    return frozenset(found)


def dependents(name: str) -> frozenset[str]:
    return frozenset(other for other in BY_NAME if name in needs(other))


def test_the_roots_are_the_pinned_set_in_method_order():
    ordered = [spec.name for spec in ACTION_SPECS if spec.name in ROOT_ACTIONS]
    assert ordered == list(EXPECTED)


def test_every_root_is_a_judgement_action_the_handoff_needs():
    for name in ROOT_ACTIONS:
        assert BY_NAME[name].kind == "judgement"
        assert name in needs(HANDOFF)


def test_the_dependent_counts_of_the_roots():
    counts = {
        name: (
            len(dependents(name)),
            len([d for d in dependents(name) if BY_NAME[d].kind == "judgement"]),
        )
        for name in ROOT_ACTIONS
    }
    assert counts == EXPECTED


def test_a_needed_action_is_a_root_unless_another_action_makes_its_records():
    needed = [n for n in needs(HANDOFF) if BY_NAME[n].kind == "judgement"]
    for name in needed:
        spec = BY_NAME[name]
        elsewhere = {
            kind
            for other in ACTION_SPECS
            if other.name != name
            for kind in other.creates
        }
        shares_everything = all(kind in elsewhere for kind in spec.creates)
        assert (name in ROOT_ACTIONS) != shares_everything, name


def test_an_action_a_sibling_shares_records_with_is_no_root():
    shared = {
        "judge_providing",
        "judge_not_providing",
        "judge_timing",
        "judge_duration",
        "review_vulnerability_wording",
        "decompose_variables",
        "identify_vulnerability_variables",
        "classify_source_spans",
        "derive_losses_from_values",
        "review_control_structure",
        "allocate_variables",
        "identify_control_actions",
    }
    assert not shared & ROOT_ACTIONS


def test_the_roots_of_a_smaller_method_are_computed_from_its_specs():
    chain = ("define_scope", "identify_stakeholders", "identify_stakeholder_values")
    specs = [
        BY_NAME[name].model_copy(update={"requires": ()})
        if name == chain[0]
        else BY_NAME[name].model_copy(
            update={"requires": (chain[chain.index(name) - 1],)}
        )
        for name in chain
    ]
    last = BY_NAME["derive_ucas"].model_copy(update={"requires": (chain[-1],)})
    assert root_actions([*specs, last]) == frozenset(chain)
