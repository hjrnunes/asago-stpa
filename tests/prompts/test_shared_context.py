"""A request states once the view fields that all its questions show with one value.

The fields come from `SHARED_FIELDS`. The tests check which fields move to the
shared section, that no line of the old request is lost, and that a request with
nothing in common keeps its questions as they were.
"""

from types import SimpleNamespace

import pytest

from asago_stpa.prompts import render
from asago_stpa.prompts.render import render_request, shared_fields
from prompts.prompt_helpers import build_request, keys_of

SHARED_FAMILIES = ("define_purpose", "identify_vulnerabilities", "identify_variables")
HEADING = "## Shared context"
NOTE = "The shared context above is part of this view."


def sections_of(request):
    """The sections shared_fields reads: each holds the view of a child."""
    return [SimpleNamespace(view=view) for _, _, view in request[1]]


def two_sentences(snap):
    """A request of two questions of a family that lists no shared field."""
    keys = keys_of(snap, "classify_source_spans")[:2]
    assert len(keys) == 2
    return build_request(snap, "read_sources", keys)


def lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip()]


# Which fields are shared.


def test_the_purpose_questions_share_what_the_whole_view_holds(fixture_define_purpose):
    found = shared_fields("define_purpose", sections_of(fixture_define_purpose))
    assert found == {"scope", "spans", "risk_cards"}


def test_a_field_one_question_shows_alone_stays_with_it(fixture_define_purpose):
    """Only the scope question shows the supporting sentences without being asked."""
    held = sections_of(fixture_define_purpose)
    assert held[0].view.supporting_sources
    assert "supporting_sources" not in shared_fields("define_purpose", held)


def test_a_field_with_two_values_is_not_shared(fixture_define_purpose):
    held = sections_of(fixture_define_purpose)
    other = held[1].view.model_copy(update={"values": ()})
    held[1] = SimpleNamespace(view=other)
    assert "values" not in shared_fields("define_purpose", held)


def test_a_field_that_is_empty_in_every_question_is_not_shared(fixture_define_purpose):
    held = [
        SimpleNamespace(view=s.view.model_copy(update={"stakeholders": ()}))
        for s in sections_of(fixture_define_purpose)
    ]
    assert "stakeholders" not in shared_fields("define_purpose", held)


def test_a_request_of_one_question_shares_nothing(fixture_define_purpose):
    held = sections_of(fixture_define_purpose)[:1]
    assert shared_fields("define_purpose", held) == frozenset()


def test_a_family_that_lists_no_field_shares_nothing(pay_snap_prompts):
    request = two_sentences(pay_snap_prompts)
    assert shared_fields("read_sources", sections_of(request)) == frozenset()


def test_the_subject_of_a_question_is_never_shared(fixture_define_purpose):
    held = sections_of(fixture_define_purpose)
    same = [SimpleNamespace(view=held[0].view) for _ in held]
    assert "subject" not in shared_fields("define_purpose", same)


# The prompts.


def test_the_shared_section_leads_the_questions_and_opens_once(fixture_define_purpose):
    _, user = render_request(*fixture_define_purpose)
    assert user.count(HEADING) == 1
    assert user.index(HEADING) < user.index("## Question c1:")


def test_each_shared_item_is_stated_once(fixture_define_purpose):
    _, user = render_request(*fixture_define_purpose)
    for label in (
        "Scope record:",
        "Risk cards:",
        "Sentences of the use case:",
    ):
        assert user.count(f"\n{label}\n") == 1
    assert user.count("- risk: R1;") == 1


def test_every_question_says_its_view_includes_the_shared_section(
    fixture_define_purpose,
):
    _, user = render_request(*fixture_define_purpose)
    assert user.count(NOTE) == len(fixture_define_purpose[1])


def test_the_system_prompt_announces_the_shared_section_when_there_is_one(
    fixture_define_purpose, action_request
):
    system, _ = render_request(*fixture_define_purpose)
    assert "Shared context section" in system
    alone, user = render_request(*action_request("relate_risks_to_losses"))
    assert "Shared context" not in alone and HEADING not in user and NOTE not in user


def test_a_request_with_nothing_in_common_has_no_shared_section(pay_snap_prompts):
    system, user = render_request(*two_sentences(pay_snap_prompts))
    assert "Shared context" not in system and HEADING not in user and NOTE not in user


@pytest.mark.parametrize("family", SHARED_FAMILIES)
def test_the_shared_section_loses_no_line_of_the_request(
    family, family_request, pay_snap_prompts, monkeypatch
):
    request = family_request(family, True)
    if family == "identify_variables":
        # The decomposition shows its own variable, so a request that holds it
        # shares nothing; the questions that name states do. The snapshot has one
        # vulnerability, so the request asks about it twice.
        keys = keys_of(pay_snap_prompts, "identify_vulnerability_variables") * 2
        request = build_request(pay_snap_prompts, family, keys)
    _, once = render_request(*request)
    monkeypatch.setattr(render, "SHARED_FIELDS", ())
    _, repeated = render_request(*request)
    assert HEADING in once and HEADING not in repeated
    assert set(lines(repeated)) <= set(lines(once))
    assert len(once) < len(repeated)


# The rows of one controller.


def profile_rows(snap):
    """A request of two rows of the profile of the same controller."""
    every = keys_of(snap, "profile_controllers")
    keys = [key for key in every if key.subject == every[0].subject]
    assert len(keys) >= 2
    return build_request(snap, "profile_controllers", keys[:2])


def test_the_rows_of_one_controller_share_its_slice(pay_snap_prompts):
    request = profile_rows(pay_snap_prompts)
    found = shared_fields("profile_controllers", sections_of(request))
    assert {"controller", "responsibilities", "actions", "beliefs"} <= found


def test_the_slice_of_a_controller_stands_once_for_all_its_rows(pay_snap_prompts):
    request = profile_rows(pay_snap_prompts)
    _, user = render_request(*request)
    assert user.count(HEADING) == 1
    assert user.count("\nControl actions:\n") == 1
    assert user.count(NOTE) == 2
    assert user.index("\nControl actions:\n") < user.index("## Question c1:")


def test_the_rows_request_loses_no_line_and_gets_shorter(pay_snap_prompts, monkeypatch):
    request = profile_rows(pay_snap_prompts)
    _, once = render_request(*request)
    monkeypatch.setattr(render, "SHARED_FIELDS", ())
    _, repeated = render_request(*request)
    assert set(lines(repeated)) <= set(lines(once))
    assert len(once) < len(repeated)
