"""The select-context and factor prompts treat what another entity sets on the
agent while it runs (its mode, whether its tools are enabled) as a candidate
context and a candidate cause."""

from asago_stpa.pipeline.prompts import s4, s5


def select_system() -> str:
    return s4.select_system(3, 9)


def test_the_select_prompt_offers_a_mode_or_gate_set_on_the_agent_as_context():
    text = select_system()
    assert "another entity sets on the agent while it runs" in text
    assert "mode or a gate" in text
    assert "it is a candidate for any action it governs" in text


def test_the_factor_prompt_offers_the_signal_of_a_mode_or_gate_as_a_cause():
    text = s5.SYSTEM
    assert "the state another entity sets on the agent" in text
    for failure in ("not given", "given too late", "notice or ignores"):
        assert failure in text
