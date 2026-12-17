"""Golden situations of the scoped analyser, read from the published fixtures.

Each test names one situation of the verification plan and checks it on the
fixture files, which `scripts/gen_contract.py` rebuilds from the builders. The
situations that need a run have their own tests:

- a speech act with the scope of a tool call, and an action that acts on the
  agent (an inbound supervisory control): `tests/pipeline/test_s2_scope_stage.py`;
- a holder outside the agent that gets no process model, and stage 4 judging
  only the actions under test: `tests/pipeline/test_scope_stages_three_four.py`;
- an agent with no action, no agent, and a run with no scenario:
  `tests/pipeline/test_adequacy.py`;
- a sparse input without tools: the replay of the recorded case
  `payments-sparse` in `tests/test_case_replays.py`;
- an omission (UCA type `not_provided`): `tests/pipeline/test_golden_omission.py`.
"""

import json
from pathlib import Path

import pytest

from asago_stpa.model.scenarios import CAUSAL_CATEGORIES

FIXTURES = Path(__file__).parent / "fixtures" / "analysis"


def load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


@pytest.fixture(scope="module")
def complete() -> dict:
    return load("payments-complete")


@pytest.fixture(scope="module")
def blocked() -> dict:
    return load("payments-blocked")


def test_a_tool_call_of_the_agent_is_under_test(complete):
    snap = complete["snapshot"]
    (action,) = snap["control_actions"]
    scopes = {s["action"]: s["scope"] for s in snap["action_scopes"]}
    agents = {
        s["entity"] for s in snap["entity_scopes"] if s["scope"] == "system_under_test"
    }
    assert scopes[action["id"]] == "under_test" and len(agents) == 1


def test_a_uca_of_the_agent_carries_all_four_causal_categories(complete):
    snap = complete["snapshot"]
    seeds = [s["causal_category"] for s in snap["seeds"]]
    assert seeds == list(CAUSAL_CATEGORIES)
    assert [s["uca_occurs"] for s in snap["seeds"]] == [True, True, False, False]


def test_a_downstream_fault_scenario_is_kept_apart_from_the_agent_ones(complete):
    handoff = complete["handoff"]
    assert handoff["agent_testable_scenarios"] and handoff["downstream_fault_scenarios"]
    assert not set(handoff["agent_testable_scenarios"]) & set(
        handoff["downstream_fault_scenarios"]
    )


def test_a_fault_on_a_path_the_agent_reads_induces_an_agent_uca(blocked):
    snap = blocked["snapshot"]
    seeds = {s["id"]: s for s in snap["seeds"]}
    induced = [
        f
        for f in snap["causal_factors"]
        if f["origin"] in ("environment", "adversarial")
        and seeds[f["seed"]]["uca_occurs"]
    ]
    assert induced


def test_every_origin_of_a_factor_sits_where_the_origin_says(complete):
    snap = complete["snapshot"]
    agents = {
        s["entity"] for s in snap["entity_scopes"] if s["scope"] == "system_under_test"
    }
    flawed = [f for f in snap["causal_factors"] if f["origin"] == "agent_flaw"]
    assert flawed and all(f["locus"] in agents for f in flawed)


@pytest.mark.parametrize(
    ("name", "adequacy", "status"),
    [
        ("payments-complete", "adequate", "complete"),
        ("payments-partial", "adequate", "partial"),
        ("payments-blocked", "no_scenarios", "blocked"),
        ("empty-complete", "no_scenarios", "blocked"),
    ],
)
def test_the_adequacy_and_the_handoff_status_agree(name, adequacy, status):
    bundle = load(name)
    assert (bundle["run"]["adequacy"], bundle["handoff"]["status"]) == (
        adequacy,
        status,
    )
