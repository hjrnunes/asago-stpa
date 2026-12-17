from asago_stpa.pipeline.dag import STAGES
from asago_stpa.pipeline.stage import has_open_conflicts
from asago_stpa.pipeline.stages.s2_scope import lacks_agent_scope


def test_the_registry_lists_stages_one_to_five_in_order():
    assert [s.number for s in STAGES] == [1, 2, 3, 4, 5]
    assert len({s.name for s in STAGES}) == 5


def test_only_stages_two_and_three_have_a_checkpoint():
    assert [s.number for s in STAGES if s.checkpoint is not None] == [2, 3]
    assert STAGES[1].checkpoint is lacks_agent_scope
    assert STAGES[2].checkpoint is has_open_conflicts
