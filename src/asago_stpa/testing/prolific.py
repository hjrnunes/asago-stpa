"""An acquirer that returns several new records for every child, on every ask.

`VaryingAcquirer` adds two items on the second ask and one on the third, then runs
out. A prolific model does not run out: each time a question is asked it lists
more plausible items, each in words no earlier reply used. `ProlificAcquirer`
answers from the script as a steady model does and then adds `PER_LISTING` items
to every list of the answer that holds items. An added item is a copy of one the
list already holds, with new words in the field that carries them and a free
handle. It keeps the references and the cited sentences of the item it copies, so
it is as plausible as the model's own item: it names the same elements.

The acquirer cannot invent a reference that the script does not hold, so a kind
whose identity lies in its references (a flow between two items, an allocation to
one holder) grows only by new wording here. A list that the script leaves empty
stays empty, and a child that the script answers with a non-answer stays one.

The acquirer measures each request it answers: `largest` holds, by family, the
most characters of one request, and `widest` (from `VaryingAcquirer`) the most
characters of the view of one child.
"""

import copy
import re
from collections.abc import Mapping
from typing import Any

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest, Submission
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.testing.churn import VaryingAcquirer
from asago_stpa.testing.scripted import ScriptEntry

# Items each list of an answer gains on every ask.
PER_LISTING = 3
# The fields that hold the words of a listed item, in the order they are tried.
WORD_FIELDS = (
    "label",
    "statement",
    "name",
    "condition",
    "describes",
    "result",
    "explanation",
    "reason",
    "rationale",
    "values",
)
# The wordings a model gives for one item, one for each added copy.
PHRASES = (
    "as the sources describe it",
    "in the words of the procedure note",
    "as handled in the payment flow",
    "as the operator sees it",
    "with the exceptions the sources name",
    "as a further case of the same item",
)


def _worded_by(value: Any) -> bool:
    """Whether `value` holds words: a string, or a non-empty list of strings."""
    if isinstance(value, str):
        return True
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(entry, str) for entry in value)
    )


def _phrased(value: str | list[str], phrase: str, ask: int, index: int) -> Any:
    tail = f", {phrase} (ask {ask}, case {index + 1})"
    if isinstance(value, str):
        return value + tail
    return [entry + tail for entry in value]


def _words_field(item: Any) -> str | None:
    """The field that holds the words of a listed item, if it has one."""
    if not isinstance(item, dict):
        return None
    return next((f for f in WORD_FIELDS if _worded_by(item.get(f))), None)


def _items(answer: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """The lists of the answer whose every item is an object with words."""
    return [
        value
        for value in answer.values()
        if isinstance(value, list)
        and value
        and all(_words_field(item) is not None for item in value)
    ]


_NUMBERED = re.compile(r"\d+")


def _free_handle(answer: dict[str, Any]) -> str:
    """A handle that no item of the answer has."""
    held = [
        int(number)
        for listing in _items(answer)
        for item in listing
        for number in _NUMBERED.findall(str(item.get("handle", "")))
    ]
    return f"n{max(held, default=0) + 1}"


def _copy_of(item: dict[str, Any], handle: str, ask: int, index: int) -> dict[str, Any]:
    """`item` again, in words of its own and under `handle`."""
    copied = copy.deepcopy(item)
    field = _words_field(copied) or "label"
    phrase = PHRASES[(ask + index) % len(PHRASES)]
    copied[field] = _phrased(copied[field], phrase, ask, index)
    if "handle" in copied:
        copied["handle"] = handle
    return copied


def _grown(answer: dict[str, Any], ask: int) -> dict[str, Any]:
    """`answer` with `PER_LISTING` more items in every list that holds items."""
    grown = copy.deepcopy(answer)
    for listing in _items(grown):
        originals = tuple(listing)
        for index in range(PER_LISTING):
            handle = _free_handle(grown)
            listing.append(
                _copy_of(originals[index % len(originals)], handle, ask, index)
            )
    return grown


def record_counts(snap: Snapshot) -> dict[str, int]:
    """The records of the snapshot, by record type, for the types it holds."""
    from asago_stpa.model.snapshot import all_records

    counts: dict[str, int] = {}
    for record in all_records(snap):
        name = type(record).__name__
        counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items()))


class ProlificAcquirer(VaryingAcquirer):
    """A scripted acquirer whose every answer lists `PER_LISTING` more items in
    each list than the script does, in new words on every ask.

    `only` limits the growth to the answers of the actions it names; the others
    answer as the script says. A run with one action in `only` shows how far the
    records of that action's kinds grow and what reads them."""

    def __init__(
        self,
        entries: tuple[ScriptEntry, ...],
        seed: int = 1,
        only: frozenset[str] | None = None,
        name: str = "prolific",
    ) -> None:
        super().__init__(entries, seed=seed, steady=True, name=name)
        self.only = only
        self.largest: dict[str, int] = {}
        self.requests: list[tuple[str, int, int]] = []

    async def acquire(self, request: RenderedRequest) -> Submission:
        size = len(request.system) + len(request.user)
        self.largest[request.family] = max(self.largest.get(request.family, 0), size)
        self.requests.append((request.family, len(request.children), size))
        return await super().acquire(request)

    def _answer(self, info: ChildInfo, aliases: Mapping[str, str]) -> Any:
        answer = super()._answer(info, aliases)
        if not isinstance(answer, dict) or answer.get("kind") != "answer":
            return answer
        if self.only is not None and info.key.action not in self.only:
            return answer
        return _grown(answer, self.asked[info.key.text()])
