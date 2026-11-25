"""Fixtures for the prompt tests: requests built from the payments snapshots.

A request fixture is `(family, children, aliases)`, the arguments of
`render_request`. The builders live in `prompt_helpers`.
"""

from collections.abc import Callable

import pytest

from asago_stpa.method.registry import by_name
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot
from prompts.prompt_helpers import (
    Request,
    build_request,
    extensions_of,
    family_named,
    keys_of,
)

DEFINE_PURPOSE = "define_purpose"
RELATE = "relate_risks_to_losses"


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
def family_request(pay_snap_structure: Snapshot) -> Callable[..., Request]:
    """The request of one family on the structure snapshot: the first question of
    each action of the family. With `extended`, every view field group the family
    offers is shown."""

    def build(family: str, extended: bool = False) -> Request:
        keys = tuple(
            keys_of(pay_snap_structure, a)[0] for a in family_named(family).actions
        )
        wider = extensions_of(family) if extended else frozenset()
        return build_request(pay_snap_structure, family, keys, wider)

    return build


@pytest.fixture
def action_request(pay_snap_structure: Snapshot) -> Callable[..., Request]:
    """The request of one question on the structure snapshot, with the field
    groups the action may ask for. The question is the first one the enumerator
    asks unless `key` names another."""

    def build(action: str, key: QuestionKey | None = None) -> Request:
        spec = by_name(action)
        asked = key or keys_of(pay_snap_structure, action)[0]
        wider = frozenset(spec.allowed_extensions)
        return build_request(pay_snap_structure, str(spec.family), (asked,), wider)

    return build
