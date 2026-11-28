"""An acquirer whose valid answers change when a question is asked again.

A recorded case gives a question the same answer each time it is asked, so a run
over it never shows a loop that comes from a model that rewords, reorders or adds
an item on the second ask. `VaryingAcquirer` answers from a script as
`ScriptedAcquirer` does and then varies each answer to a question that is
asked again. The variation is a pure function of the seed, the question and the
number of answers the question has had, so a run is the same every time.

The variation of the nth answer to a question, counting from the second:

- every list in the answer comes back in another order;
- the name of every part, and with `reword` of every variable, carries a wording
  that cycles with n;
- the variables of a vulnerability gain a variable that no earlier answer had,
  on the second and third answers.

A variable is decomposed into parts on its first ask when its label hashes to an
even number, and each later ask rewords and reorders the parts.
"""

import random
import zlib
from collections import Counter
from collections.abc import Mapping
from typing import Any

from asago_stpa.acquire.protocol import ChildInfo
from asago_stpa.testing.scripted import ScriptedAcquirer, ScriptEntry

VARIABLES = "identify_vulnerability_variables"
DECOMPOSE = "decompose_variables"

# The wordings a name takes in turn: a model that rewords an item re-asked
# comes back to a wording it used before.
WORDINGS = ("", ", as stated in the sources", ", as the sources describe it")
# The asks that add an item, counted from the second.
GROWING_ASKS = (1, 2)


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


def _reworded(variables: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    return [{**item, "name": _worded(item["name"], n)} for item in variables]


class VaryingAcquirer(ScriptedAcquirer):
    """A scripted acquirer whose answer to a question asked again is a variation
    of the scripted one."""

    def __init__(
        self,
        entries: tuple[ScriptEntry, ...],
        seed: int = 1,
        reword: bool = False,
        name: str = "varying",
    ) -> None:
        super().__init__(entries, name)
        self.seed = seed
        self.reword = reword
        self._seen: dict[str, int] = {}
        self.asked: Counter[str] = Counter()

    def _rng(self, asked: str, n: int) -> random.Random:
        return random.Random(f"{self.seed}:{asked}:{n}")

    def _answer(self, info: ChildInfo, aliases: Mapping[str, str]) -> Any:
        asked = info.key.text()
        self.asked[asked] += 1
        n = self._seen.get(asked, 0)
        if info.key.action == DECOMPOSE:
            answer = self._decomposed(info, n)
        else:
            answer = super()._answer(info, aliases)
        if n:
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
        if self.reword and info.key.action == VARIABLES:
            varied["variables"] = _reworded(varied["variables"], n)
        if info.key.action == VARIABLES and n in GROWING_ASKS:
            varied["variables"].append(self._extra(info, varied, n))
        return varied

    def _extra(self, info: ChildInfo, answer: dict[str, Any], n: int) -> dict[str, Any]:
        handle = f"n{len(answer['variables']) + 1}"
        return {
            "handle": handle,
            "name": f"A state of {info.key.subject} seen on ask {n}",
            "domain": ["yes", "no"],
            "spans": [],
        }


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
