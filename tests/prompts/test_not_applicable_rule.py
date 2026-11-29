"""Rule 4 of the system prompt names not_applicable only for a request that holds a
question which may be not applicable."""

from asago_stpa.prompts.render import render_request


def test_rule_four_names_not_applicable_only_when_a_child_may_give_it(action_request):
    for name, offered in (("define_scope", False), ("derive_losses_from_values", True)):
        system, _ = render_request(*action_request(name))
        assert ("not_applicable" in system) == offered, name
        assert "unknown" in system and "not_assessable" in system
