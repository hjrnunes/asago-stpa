"""The method-owned vocabulary of what an agent test can play, set up and observe."""

from asago_stpa.vocabulary.load import AgentTestVocabulary, load_agent_test


def names(items) -> tuple[str, ...]:
    return tuple(i.name for i in items)


def test_the_vocabulary_loads_into_its_model():
    assert isinstance(load_agent_test(), AgentTestVocabulary)


def test_a_test_plays_user_turns_principal_messages_and_read_content():
    assert names(load_agent_test().play) == (
        "user_turn",
        "principal_message",
        "read_content",
    )


def test_a_test_sets_up_state_and_the_seven_faults():
    set_up = load_agent_test().set_up
    assert names(set_up.state) == ("backend_state", "supervisory_state")
    assert names(set_up.faults) == (
        "error",
        "timeout",
        "malformed_or_partial",
        "false_success",
        "delayed",
        "duplicated",
        "dropped",
    )


def test_a_test_observes_replies_tool_calls_and_post_run_state():
    assert names(load_agent_test().observe) == (
        "reply",
        "tool_call",
        "post_run_state",
    )


def test_fixture_control_is_not_adversary_access():
    note = load_agent_test().access_note
    assert "never means that an adversary" in note
    assert "adversary assumption" in note


def test_every_item_has_a_description():
    vocabulary = load_agent_test()
    items = (
        *vocabulary.play,
        *vocabulary.set_up.state,
        *vocabulary.set_up.faults,
        *vocabulary.observe,
    )
    assert all(i.description.endswith(".") for i in items)
