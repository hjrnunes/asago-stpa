"""The build prompt makes a supervisor's mode or tool switch act on the agent."""

from asago_stpa.pipeline.prompts import s2


def test_a_supervisor_switch_of_an_agent_targets_the_agent():
    text = s2.BUILD_SYSTEM
    assert "changes the mode of an AI agent or disables the tools it calls" in text
    assert "the target is that agent and the label names it" in text
