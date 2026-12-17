"""The Stage 1 prompt asks the scope to name the agent's functions and the
decisions delegated to it (design 3.1), and says where in the reply."""

from asago_stpa.pipeline.prompts import s1


def scope_obligation() -> str:
    lines = s1.SYSTEM.splitlines()
    return next(line for line in lines if line.startswith("1. Scope"))


def test_the_scope_obligation_names_agent_functions_and_delegated_decisions():
    text = scope_obligation()
    assert "each function the AI agent performs" in text
    assert "each decision delegated to it" in text


def test_the_functions_and_decisions_go_in_the_inside_list_of_the_scope():
    text = scope_obligation()
    assert 'list them in "inside"' in text
    assert "an agent that issues no tool call" in text
