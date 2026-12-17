"""Golden situation: an omission of the agent, run through stage 4."""

from helpers import FakeAcquirer
from s4_helpers import frozen, replies, run_stage

from asago_stpa.model.scenarios import CAUSAL_CATEGORIES


def test_an_omission_of_the_agent_gets_the_four_causal_categories():
    snap = run_stage(FakeAcquirer(replies()), snap=frozen()).snapshot
    (omission,) = [u for u in snap.ucas if u.action == "CA-1"]
    assert omission.type == "not_provided"
    seeds = [s for s in snap.seeds if s.derived_from_uca == omission.id]
    assert [s.causal_category for s in seeds] == list(CAUSAL_CATEGORIES)
    assert [s.uca_occurs for s in seeds] == [True, True, False, False]
    assert all(s.uca_type == "not_provided" for s in seeds)
