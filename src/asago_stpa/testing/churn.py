"""An acquirer whose valid answers change when a question is asked again.

A recorded case gives a question the same answer each time it is asked, so a run
over it never shows a loop that comes from a model that rewords, reorders or adds
an item on the second ask. `VaryingAcquirer` answers from a script as
`ScriptedAcquirer` does and then varies each answer to a question that is
asked again. The variation is a pure function of the seed, the question and the
number of answers the question has had, so a run is the same every time.

The variation of the nth answer to a question, counting from the second, applies
to every action whose answer lists items (a list of objects that carry words in
`label`, `statement` or `name`):

- every list in the answer comes back in another order;
- with `reword`, the words of every listed item carry a wording that cycles
  with n;
- the second answer adds two items to every list: one that no earlier answer
  had, in new words and with no tool it confirms, and the first item again as
  it stands, under another handle (a model that declares again what the view
  already holds);
- the third answer adds a near-duplicate of the first item of every list: the
  same item under another handle and in other words;
- later answers add nothing, as a model that sees what the analysis holds runs
  out of items to add.

A model that adds an item on every ask would never settle, whatever the engine
does, so the variation stops after two. The variation does not depend on how a
particular model words its replies: it adds, reorders and rewords as any model
can.

A variable is decomposed into parts on its first ask when its label hashes to an
even number, and each later ask rewords and reorders the parts.

With `steady` it varies nothing and only measures, so that a run of a varying
model can be held to the asks and the view sizes of a run of a steady one.

The acquirer also measures each request it answers: `widest` holds, by family,
the most characters of the view that a child of one request carries.
"""

import copy
import random
import re
import zlib
from collections import Counter
from collections.abc import Mapping
from typing import Any

from asago_stpa.acquire.protocol import ChildInfo, RenderedRequest, Submission
from asago_stpa.testing.scripted import ScriptedAcquirer, ScriptEntry

DECOMPOSE = "decompose_variables"

# The wordings a name takes in turn: a model that rewords an item re-asked
# comes back to a wording it used before.
WORDINGS = ("", ", as stated in the sources", ", as the sources describe it")
# The fields that hold the words of a listed item, in the order they are tried.
WORD_FIELDS = ("label", "statement", "name")
# The ask that adds an invented item, and the ask that adds a near-duplicate,
# counted from the second.
INVENTING_ASK = 1
DUPLICATING_ASK = 2
_NUMBERED = re.compile(r"\d+")


def _shuffled(node: Any, rng: random.Random) -> Any:
    """`node` with every list in another order."""
    if isinstance(node, list):
        shuffled = [_shuffled(item, rng) for item in node]
        rng.shuffle(shuffled)
        return shuffled
    if isinstance(node, dict):
        return {key: _shuffled(value, rng) for key, value in node.items()}
    return node


def _worded(name: str, n: int) -> str:
    """`name` in the wording of the nth ask."""
    for wording in WORDINGS:
        name = name.removesuffix(wording)
    return name + WORDINGS[n % len(WORDINGS)]


def _words_of(item: Any) -> str | None:
    """The field that holds the words of a listed item, if it has one."""
    if not isinstance(item, dict):
        return None
    return next((f for f in WORD_FIELDS if isinstance(item.get(f), str)), None)


def _listings(answer: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """The lists of the answer whose every item is an object with words."""
    return [
        value
        for value in answer.values()
        if isinstance(value, list)
        and value
        and all(_words_of(item) is not None for item in value)
    ]


def _free_handle(answer: dict[str, Any]) -> str:
    """A handle that no item of the answer has."""
    held = [
        int(number)
        for listing in _listings(answer)
        for item in listing
        for number in _NUMBERED.findall(str(item.get("handle", "")))
    ]
    return f"n{max(held, default=0) + 1}"


def _reworded(listing: list[dict[str, Any]], n: int) -> None:
    for item in listing:
        field = _words_of(item)
        if field is not None:
            item[field] = _worded(item[field], n)


def _invented(
    listing: list[dict[str, Any]], handle: str, subject: str, n: int
) -> dict[str, Any]:
    """An item that no earlier answer had: the first item with other words, no
    tool it confirms and no sentence it cites."""
    item = copy.deepcopy(listing[0])
    field = _words_of(item) or "label"
    item[field] = f"A further item for {subject} seen on ask {n}"
    for name, value in (("confirms", None), ("spans", [])):
        if name in item:
            item[name] = value
    if "handle" in item:
        item["handle"] = handle
    return item


def _exact_duplicate(listing: list[dict[str, Any]], handle: str) -> dict[str, Any]:
    """The first item again, as it stands and under another handle."""
    item = copy.deepcopy(listing[0])
    if "handle" in item:
        item["handle"] = handle
    return item


def _near_duplicate(
    listing: list[dict[str, Any]], handle: str, n: int
) -> dict[str, Any]:
    """The first item again, in other words and under another handle."""
    item = copy.deepcopy(listing[0])
    field = _words_of(item) or "label"
    item[field] = f"{item[field]}, restated on ask {n}"
    if "handle" in item:
        item["handle"] = handle
    return item


class VaryingAcquirer(ScriptedAcquirer):
    """A scripted acquirer whose answer to a question asked again is a variation
    of the scripted one."""

    def __init__(
        self,
        entries: tuple[ScriptEntry, ...],
        seed: int = 1,
        reword: bool = False,
        steady: bool = False,
        name: str = "varying",
    ) -> None:
        super().__init__(entries, name)
        self.seed = seed
        self.reword = reword
        self.steady = steady
        self._seen: dict[str, int] = {}
        self.asked: Counter[str] = Counter()
        self.widest: dict[str, int] = {}

    async def acquire(self, request: RenderedRequest) -> Submission:
        each = len(request.user) // max(len(request.children), 1)
        self.widest[request.family] = max(self.widest.get(request.family, 0), each)
        return await super().acquire(request)

    def _rng(self, asked: str, n: int) -> random.Random:
        return random.Random(f"{self.seed}:{asked}:{n}")

    def _answer(self, info: ChildInfo, aliases: Mapping[str, str]) -> Any:
        asked = info.key.text()
        self.asked[asked] += 1
        n = self._seen.get(asked, 0)
        if info.key.action == DECOMPOSE:
            answer = self._decomposed(info, 0 if self.steady else n)
        else:
            answer = super()._answer(info, aliases)
        if n and not self.steady:
            answer = self._varied(info, answer, n)
        if isinstance(answer, dict) and answer.get("kind") == "answer":
            self._seen[asked] = n + 1
        return answer

    def _decomposed(self, info: ChildInfo, n: int) -> dict[str, Any]:
        label = " ".join(info.subject_labels)
        even = zlib.crc32(f"{self.seed}:{label}".encode()) % 2 == 0
        if not even:
            return {"kind": "answer", "observable": True, "parts": []}
        parts = [
            {
                "handle": f"n{i}",
                "name": _worded(f"{label}: {kind}", n),
                "domain": ["yes", "no"],
            }
            for i, kind in enumerate(("part one", "part two"), start=1)
        ]
        return {"kind": "answer", "observable": False, "parts": parts}

    def _varied(self, info: ChildInfo, answer: Any, n: int) -> Any:
        if not isinstance(answer, dict) or answer.get("kind") != "answer":
            return answer
        rng = self._rng(info.key.text(), n)
        varied = _shuffled(answer, rng)
        for listing in _listings(varied):
            if self.reword:
                _reworded(listing, n)
        for listing in _listings(varied):
            self._grown(listing, varied, info, n)
        return varied

    def _grown(
        self,
        listing: list[dict[str, Any]],
        answer: dict[str, Any],
        info: ChildInfo,
        n: int,
    ) -> None:
        """Add to `listing` the item that the nth ask adds, if it adds one."""
        handle = _free_handle(answer)
        if n == INVENTING_ASK:
            listing.append(_invented(listing, handle, info.key.subject, n))
            listing.append(_exact_duplicate(listing, _free_handle(answer)))
        elif n == DUPLICATING_ASK:
            listing.append(_near_duplicate(listing, handle, n))


class AskingAcquirer(VaryingAcquirer):
    """A varying acquirer that asks for context as `asks_as` says, a
    `not_assessable` or `unknown` child that names the kind in `needs`."""

    def __init__(
        self, entries: tuple[ScriptEntry, ...], asks_as: str, **options: Any
    ) -> None:
        super().__init__(entries, **options)
        self.asks_as = asks_as


class UnknownAcquirer(VaryingAcquirer):
    """A varying acquirer that answers every child of the action `unknown_action`
    with the placeholder note `placeholder`, and the others as the script says.

    A scripted answer that names an element the run never made, because an
    answer before it was unknown, becomes the same placeholder: a model that
    cannot find the element it should name settles for unknown."""

    def __init__(
        self, entries: tuple[ScriptEntry, ...], unknown_action: str, **options: Any
    ) -> None:
        super().__init__(entries, **options)
        self.unknown_action = unknown_action

    def _answer(self, info: ChildInfo, aliases: Mapping[str, str]) -> Any:
        if info.key.action != self.unknown_action:
            try:
                return super()._answer(info, aliases)
            except ValueError:
                pass
        self.asked[info.key.text()] += 1
        return {"kind": "unknown", "note": "placeholder"}
