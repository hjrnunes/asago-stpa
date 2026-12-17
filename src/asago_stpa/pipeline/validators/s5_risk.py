"""Checks and repairs for the risk attribution reply of one UCA.

A reply must say once for each listed risk whether it needs an adversary. Its
verdicts are sparse: it lists only the pairs of a factor and a risk the graph
offered that it judges `tests` or `unresolved`, and a pair it leaves out is
`motivated_only`. The last attempt takes what it can use: a repeated, unknown or
contradicted verdict is repaired, and each repair is a note; an omitted pair is
no repair.
"""

from collections.abc import Iterable, Iterator, Mapping
from typing import NamedTuple

from asago_stpa.model.base import Frozen
from asago_stpa.pipeline.schemas.s5 import RiskVerdictOut, Stage5RiskOutput
from asago_stpa.pipeline.validators.common import repeated

Pair = tuple[str, str]
Note = tuple[str, str]

REPAIRED_RULE = "attribution.verdict_repaired"
OMITTED = "Graph-motivated via shared loss; factor does not directly test this risk."
NO_RATIONALE = "the reply gave no rationale"
NO_FLAG = (
    "the reply did not say whether the risk needs an adversary; its need is unknown "
    "and it is stored as no_adversary unless an adversarial factor tests it."
)


class RiskFrame(Frozen):
    """What a risk attribution reply is checked against: the UCA, the pairs it
    must judge, and the factors whose origin is adversarial."""

    uca: str
    pairs: tuple[Pair, ...]
    adversarial: frozenset[str]


class Settled(NamedTuple):
    verdicts: tuple[RiskVerdictOut, ...]
    needs: dict[str, bool]
    notes: tuple[Note, ...]
    unknown: frozenset[str] = frozenset()


UNKNOWN_NEED = "has no answer on whether it needs an adversary"


def _label(pair: Pair) -> str:
    return f"{pair[0]} / {pair[1]}"


def _pair(v: RiskVerdictOut) -> Pair:
    return (v.factor_ref, v.risk_ref)


def needs_adversary(out: Stage5RiskOutput | None) -> dict[str, bool]:
    """Whether each risk needs an adversary: true when any answer given for it says
    so. A risk with no answer is absent."""
    answers: dict[str, bool] = {}
    for flag in () if out is None else out.risks:
        answers[flag.risk_ref] = answers.get(flag.risk_ref, False) or (
            flag.requires_adversary
        )
    return answers


def _contradicts(v: RiskVerdictOut, frame: RiskFrame, needs: dict[str, bool]) -> bool:
    """A verdict that says the factor tests a risk that needs an adversary, or whose
    need is unknown for want of an answer, while the factor has no adversarial
    origin."""
    return (
        v.verdict == "tests"
        and needs.get(v.risk_ref, True)
        and v.factor_ref not in frame.adversarial
    )


def _listed(frame: RiskFrame) -> tuple[str, ...]:
    """The risks of the frame, once each, in the order the pairs name them."""
    return tuple(dict.fromkeys(risk for _, risk in frame.pairs))


def _flag_problems(out: Stage5RiskOutput, frame: RiskFrame) -> Iterator[str]:
    listed = _listed(frame)
    given = [f.risk_ref for f in out.risks]
    yield from (f"risks: {r} is not a listed risk" for r in given if r not in listed)
    yield from (f"risks: repeats the risk {r}" for r in repeated(given))
    yield from (f"risks: gives no answer for {r}" for r in listed if r not in given)


def _pair_problems(out: Stage5RiskOutput, frame: RiskFrame) -> Iterator[str]:
    known = set(frame.pairs)
    given = [_pair(v) for v in out.verdicts]
    yield from (
        f"verdicts: {_label(p)} is not a listed pair" for p in given if p not in known
    )
    yield from (f"verdicts: repeats the pair {p}" for p in repeated(map(_label, given)))


def _claim_problems(out: Stage5RiskOutput, frame: RiskFrame) -> Iterator[str]:
    yield from (
        f"verdicts: {_label(_pair(v))} has an empty rationale"
        for v in out.verdicts
        if not v.rationale.strip()
    )
    needs = needs_adversary(out)
    yield from (
        f"verdicts: {_label(_pair(v))} tests a risk that needs an adversary "
        "through a factor whose origin is not adversarial; use motivated_only"
        for v in out.verdicts
        if v.risk_ref in needs and _contradicts(v, frame, needs)
    )


def risk_problems(
    out: Stage5RiskOutput, frame: RiskFrame, final: bool = False
) -> tuple[str, ...]:
    """What a reply must fix. The last attempt asks for nothing: `settle` repairs
    the pairs and verdicts the reply gets wrong."""
    if final:
        return ()
    return (
        *_flag_problems(out, frame),
        *_pair_problems(out, frame),
        *_claim_problems(out, frame),
    )


def _unresolved(pair: Pair, why: str) -> RiskVerdictOut:
    return RiskVerdictOut(
        factor_ref=pair[0],
        risk_ref=pair[1],
        verdict="unresolved",
        rationale=why,
    )


def _omitted(pair: Pair) -> RiskVerdictOut:
    """The verdict of a pair the reply leaves out: the graph motivates the factor
    for the risk and the reply does not say it tests it."""
    return RiskVerdictOut(
        factor_ref=pair[0],
        risk_ref=pair[1],
        verdict="motivated_only",
        rationale=OMITTED,
    )


def _first_per_pair(
    verdicts: Iterable[RiskVerdictOut], known: set[Pair]
) -> dict[Pair, RiskVerdictOut]:
    first: dict[Pair, RiskVerdictOut] = {}
    for v in verdicts:
        if _pair(v) in known:
            first.setdefault(_pair(v), v)
    return first


def _repair(
    pair: Pair, v: RiskVerdictOut | None, frame: RiskFrame, needs: dict[str, bool]
) -> tuple[RiskVerdictOut, str | None]:
    """The verdict a pair keeps, and why it was set to unresolved, if it was."""
    if v is None:
        return _omitted(pair), None
    if not v.rationale.strip():
        return _unresolved(pair, NO_RATIONALE), f"{NO_RATIONALE}; set to unresolved."
    if _contradicts(v, frame, needs):
        need = "needs an adversary" if v.risk_ref in needs else UNKNOWN_NEED
        return _unresolved(pair, v.rationale), (
            f"tests a risk that {need} through a factor that is not adversarial; "
            "set to unresolved."
        )
    return v, None


def _unflagged_notes(
    frame: RiskFrame, needs: Mapping[str, bool], names: Mapping[str, str]
) -> Iterator[Note]:
    return (
        (REPAIRED_RULE, f"{names.get(risk, risk)}: {NO_FLAG}")
        for risk in _listed(frame)
        if risk not in needs
    )


def settle(
    out: Stage5RiskOutput | None,
    frame: RiskFrame,
    shown: Mapping[str, str] | None = None,
) -> Settled:
    """One verdict per listed pair, in the order of `frame.pairs`. A pair the reply
    leaves out is `motivated_only`, with no note. A pair with an empty rationale
    or with a contradicted claim is `unresolved`, and each such repair is a note.
    A risk with no answer is taken as needing no adversary, with a note.
    `shown` maps the risk names of the frame to the ones the notes print."""
    names = shown or {}
    held = _first_per_pair(() if out is None else out.verdicts, set(frame.pairs))
    needs = needs_adversary(out)

    def label(pair: Pair) -> str:
        return _label((pair[0], names.get(pair[1], pair[1])))

    repaired = [
        (pair, *_repair(pair, held.get(pair), frame, needs)) for pair in frame.pairs
    ]
    verdicts = [v for _, v, _ in repaired]
    notes: list[Note] = [
        (REPAIRED_RULE, f"{label(pair)}: {why}") for pair, _, why in repaired if why
    ]
    notes.extend(_unflagged_notes(frame, needs, names))
    return Settled(
        tuple(verdicts),
        {risk: needs.get(risk, False) for risk in _listed(frame)},
        tuple(notes),
        frozenset(risk for risk in _listed(frame) if risk not in needs),
    )
