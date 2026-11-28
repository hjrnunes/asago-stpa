"""Fixtures for the prompt tests: requests built from the payments snapshots.

A request fixture is `(family, children, aliases)`, the arguments of
`render_request`. The builders live in `prompt_helpers`.

The request fixtures read `pay_snap_prompts`, the payments snapshot with the chain
from a control action to its requirements, so every family has a question to ask.
"""

from collections.abc import Callable

import pytest
from pydantic import BaseModel
from views.view_helpers import reaching

from asago_stpa.aliasing import AliasTable
from asago_stpa.method.families import FAMILIES, Family
from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.prompts.render import offered_extensions
from prompts.prompt_helpers import (
    Child,
    Request,
    build_request,
    extensions_of,
    extra_keys,
    family_named,
    keys_of,
)

DEFINE_PURPOSE = "define_purpose"
RELATE = "relate_risks_to_losses"
JUDGE = "judge_control_actions"
CORRECTION = "The reply named a vulnerability that the view does not show."


@pytest.fixture
def fixture_define_purpose(pay_snap_aliased: Snapshot) -> Request:
    """The purpose questions of the aliased payments snapshot: the first question
    of each action and the questions of both risk cards, whose ids differ from
    their aliases `R1` and `R2`."""
    snap = pay_snap_aliased
    keys = tuple(
        key
        for action in family_named(DEFINE_PURPOSE).actions
        for key in (
            keys_of(snap, action) if action == RELATE else keys_of(snap, action)[:1]
        )
    )
    return build_request(snap, DEFINE_PURPOSE, keys)


@pytest.fixture
def family_request(pay_snap_prompts: Snapshot) -> Callable[..., Request]:
    """The request of one family on the prompts snapshot: the first question of
    each action of the family, and the questions that show a gap. With `extended`,
    every view field group the family offers is shown."""

    def build(family: str, extended: bool = False) -> Request:
        snap = pay_snap_prompts
        if family == "explain_uncited_vulnerabilities":
            snap = reaching(snap)
        keys = (
            *(keys_of(snap, a)[0] for a in family_named(family).actions),
            *extra_keys(snap, family),
        )
        wider = extensions_of(family) if extended else frozenset()
        return build_request(snap, family, keys, wider)

    return build


@pytest.fixture
def all_family_fixtures(
    family_request: Callable[..., Request],
) -> tuple[tuple[Family, tuple[Child, ...], AliasTable, BaseModel], ...]:
    """One entry for each view of the request of every family, with and without
    the field groups the family offers: the family, the children and the aliases
    of the request, and the view."""
    requests = (
        family_request(family.name, extended)
        for family in FAMILIES
        for extended in (False, True)
    )
    return tuple(
        (family, children, aliases, view)
        for family, children, aliases in requests
        for _, _, view in children
    )


@pytest.fixture
def golden_fixture(family_request: Callable[..., Request]) -> Callable[[str], Request]:
    """The request whose prompts a family's golden file holds: the questions of
    `family_request`, with every view field group the family offers shown."""

    def build(family: str) -> Request:
        return family_request(family, True)

    return build


@pytest.fixture
def action_request(pay_snap_prompts: Snapshot) -> Callable[..., Request]:
    """The request of one question on the prompts snapshot, with the field groups
    the action is offered. The question is the first one the enumerator asks unless
    `key` names another."""

    def build(action: str, key: QuestionKey | None = None) -> Request:
        spec = by_name(action)
        family = str(spec.family)
        asked = key or keys_of(pay_snap_prompts, action)[0]
        wider = frozenset(offered_extensions(family, spec))
        return build_request(pay_snap_prompts, family, (asked,), wider)

    return build


@pytest.fixture
def fixture_judge_with_correction(
    family_request: Callable[..., Request],
) -> tuple[Family, tuple[Child, ...], AliasTable, dict[QuestionKey, str]]:
    """A request of two judgement questions, with a correction for the second.

    The arguments are those of `render_request`: the family, the children, the
    aliases and the corrections.
    """
    family, children, aliases = family_request(JUDGE)
    asked = children[1][0]
    assert asked.action == "judge_providing"
    return family, children, aliases, {asked: CORRECTION}
