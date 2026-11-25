"""Fixtures for the acquisition tests."""

from collections.abc import Callable

import pytest
from acquire_helpers import ScriptedClient, connection_error

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest
from asago_stpa.model.ledger import QuestionKey

_FIRST = QuestionKey(action="define_scope", subject="doc-use-case")
_SECOND = QuestionKey(action="define_scope", subject="doc-notes", scope="part")


@pytest.fixture
def rendered() -> RenderedRequest:
    """A request of two questions, built by hand."""
    return RenderedRequest(
        request_id="0123456789abcdef",
        family="define_purpose",
        children=(_FIRST.text(), _SECOND.text()),
        child_info=(
            ChildInfo(child="c1", key=_FIRST, subject_labels=("the use case",)),
            ChildInfo(child="c2", key=_SECOND, subject_labels=("the notes",)),
        ),
        alias_labels=(("R1", "Unapproved payment"),),
        system="You answer questions about a control structure.",
        user="Question c1 and question c2.",
        reply_schema={
            "type": "object",
            "properties": {"children": {"type": "object"}},
            "required": ["children"],
        },
        prompt_hash="a" * 64,
        schema_hash="b" * 64,
        alias_hash="c" * 64,
        base_rev=3,
        attempt=0,
    )


@pytest.fixture
def other_rendered(rendered: RenderedRequest) -> RenderedRequest:
    """A request that differs from `rendered` in everything the replay identity
    reads."""
    key = QuestionKey(action="relate_risks_to_losses", subject="R1")
    return rendered.model_copy(
        update={
            "request_id": "fedcba9876543210",
            "family": "relate_risks",
            "children": (key.text(),),
            "child_info": (ChildInfo(child="c1", key=key, subject_labels=("R1",)),),
            "prompt_hash": "d" * 64,
            "schema_hash": "e" * 64,
            "alias_hash": "f" * 64,
            "base_rev": 4,
        }
    )


@pytest.fixture
def failing_client() -> Callable[[str], ScriptedClient]:
    """A factory of chat clients whose calls fail with a connection error that
    holds the given text."""

    def build(message: str) -> ScriptedClient:
        return ScriptedClient([connection_error(message), connection_error(message)])

    return build
