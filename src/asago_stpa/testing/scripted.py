"""An acquirer that answers from a script, for tests and recorded cases.

A script lists the answers to give to chosen questions. An entry answers a child
of a request when its action equals the action of the question, its scope equals
the scope of the question, and its subject label is a case-insensitive substring
of one of the labels of the question's subjects. The scope is compared exactly,
so an entry with the default empty scope answers only a question that has none.
The first entry that matches answers; an empty subject label matches any child
that has a label. Every child no entry covers gets the same flat `unknown` answer, so
a run over a script that is short or empty still ends: each question closes as
unknown.

An entry may name a kind of context in `needs`. Until the view of the child is
widened with that kind, the child answers `missing_context` for it, and the
engine widens the view in the next request; once the view carries the kind, the
child gets the answer of the entry. The acquirer asks as a `missing_context` child by
default. With `asks_as` set to `not_assessable` or `unknown` it asks as the
non-answer a model gives when it names the kind in `needs` and keeps another
`kind`, which the engine reads as the same request.

An entry may name a number in `nth_answer`. It then answers only the nth answer
the acquirer gives to one question, so a question that the engine asks again
after a decision can get another answer than it got before. A request for
context and the unknown child of a question no entry covers are no answers. List
the entry of a later answer before the entry of every answer, because the first
entry that matches answers.

An answer may name an element by its label with a string of the form
`$alias(<label>)`. The string must fill the whole value; it resolves to the alias
of the request whose label equals the text exactly. Labels are cut to 60
characters in a request. When several aliases share a label, the first one in
the order of the request's table wins.
"""

import json
import re
from collections import Counter
from collections.abc import Mapping
from typing import Any

from pydantic import Field

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest, Submission, Usage
from asago_stpa.model.base import Frozen

# The kinds a scripted child may ask for context as.
ASKS_AS = ("missing_context", "not_assessable", "unknown")

# The flat child of a question that no script entry answers.
UNSCRIPTED: dict[str, str] = {"kind": "unknown", "note": "not scripted in fixture"}

# The greedy group lets a label hold parentheses: `$alias(Pay (manual))`.
_PLACEHOLDER = re.compile(r"\$alias\((.*)\)", re.DOTALL)


def context_request(needs: str, asks_as: str = "missing_context") -> dict[str, str]:
    """The flat child that asks for the context `needs`, in the `kind` `asks_as`.

    Raises `ValueError` for a `kind` that is no way to ask.
    """
    if asks_as not in ASKS_AS:
        raise ValueError(f"{asks_as!r} is none of {', '.join(ASKS_AS)}")
    own = {
        "missing_context": {"missing_input": f"The view lacks the {needs}."},
        "not_assessable": {"missing_input": f"The view lacks the {needs}."},
        "unknown": {"note": f"The view lacks the {needs}."},
    }
    return {"kind": asks_as, **own[asks_as], "needs": needs}


class ScriptEntry(Frozen):
    """One scripted answer: the action it answers, the label of the subject it
    answers it for, the scope, and the answer as a flat reply child.

    The `subject`, when given, must equal the subject of the question. It tells
    apart the questions whose labels hold the same text, such as the two
    variable questions of one unsafe control action.

    The `scope` must equal the scope of the question. The default, an empty
    scope, answers only a question that has no scope, not a question of every
    scope.

    `needs` names a kind of context, such as `spans`. The entry answers a child
    only once the view of that child holds the kind; until then the child asks
    for it. The default asks for nothing.

    `nth_answer` limits the entry to one answer of a question, counted from 1. The
    default answers every time.
    """

    action: str
    subject_label: str
    subject: str = ""
    scope: str = ""
    needs: str | None = None
    nth_answer: int | None = Field(default=None, ge=1)
    answer: dict[str, Any]


def _names(label: str, labels: tuple[str, ...]) -> bool:
    """Whether `label` is a case-insensitive substring of one of `labels`."""
    needle = label.casefold()
    return any(needle in held.casefold() for held in labels)


def _matches(entry: ScriptEntry, info: ChildInfo, given: int) -> bool:
    """Whether `entry` answers the question of `info`, which the acquirer has
    answered `given` times."""
    return (
        entry.action == info.key.action
        and entry.subject in ("", info.key.subject)
        and entry.scope == info.key.scope
        and entry.nth_answer in (None, given + 1)
        and _names(entry.subject_label, info.subject_labels)
    )


def _alias_of(label: str, aliases: Mapping[str, str]) -> str:
    if label not in aliases:
        raise ValueError(f"no alias of the request has the label {label!r}")
    return aliases[label]


def _resolved(node: Any, aliases: Mapping[str, str]) -> Any:
    """A copy of `node` with each `$alias(<label>)` string replaced by its alias."""
    if isinstance(node, str):
        found = _PLACEHOLDER.fullmatch(node)
        return node if found is None else _alias_of(found.group(1), aliases)
    if isinstance(node, list | tuple):
        return [_resolved(item, aliases) for item in node]
    if isinstance(node, dict):
        return {key: _resolved(item, aliases) for key, item in node.items()}
    return node


class ScriptedAcquirer:
    """Answers every child of a request from `entries`; usage is zero.

    A child that no entry covers is answered unknown. Entries are kept as given.
    A placeholder whose label the request does not hold raises `ValueError`, and
    so does an `asks_as` outside `ASKS_AS`. The acquirer counts the answers it
    gives to each question, for `nth_answer`.
    """

    def __init__(
        self,
        entries: tuple[ScriptEntry, ...],
        name: str = "scripted",
        asks_as: str = "missing_context",
    ) -> None:
        if asks_as not in ASKS_AS:
            raise ValueError(f"{asks_as!r} is none of {', '.join(ASKS_AS)}")
        self.entries = entries
        self.name = name
        self.asks_as = asks_as
        self._given: Counter[str] = Counter()

    def _answer(self, info: ChildInfo, aliases: Mapping[str, str]) -> Any:
        asked = info.key.text()
        given = self._given[asked]
        entry = next((e for e in self.entries if _matches(e, info, given)), None)
        if entry is None:
            return dict(UNSCRIPTED)
        if entry.needs is not None and entry.needs not in info.widened:
            return context_request(entry.needs, self.asks_as)
        answer = _resolved(entry.answer, aliases)
        self._given[asked] += 1
        return answer

    async def acquire(self, request: RenderedRequest) -> Submission:
        # Reversed, so that the first alias of a label is the one that is kept.
        aliases = {label: alias for alias, label in reversed(request.alias_labels)}
        children = {
            info.child: self._answer(info, aliases) for info in request.child_info
        }
        return Submission(
            request_id=request.request_id,
            content=json.dumps({"children": children}),
            acquirer=self.name,
            model_profile=None,
            usage=Usage(),
        )
