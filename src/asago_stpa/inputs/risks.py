"""Lossless risk-card loading.

A risk file is either a list of cards or an object with a `risks` list. The
loader keeps every card field: the modelled ones in typed fields, the rest in
`extra_json`, and the whole original card in `raw_json` as canonical JSON, so
a card survives loading unchanged. Cards come from a policy-mapper export
whose description field is named `risk_description`.
"""

from typing import NamedTuple

from asago_stpa.logic.judgements import UNNUMBERED, canonical, with_handles
from asago_stpa.model.findings import RULES, Finding
from asago_stpa.model.inputs import RiskEvidence, RiskInput

# The evidence fields the model already carries; every other key of an item
# goes to that item's `extra_json`.
_EVIDENCE_FIELDS = (
    "text",
    "document",
    "page",
    "section",
    "chunk_index",
    "sentence_index",
)
# The card fields the model already carries; every other key goes to the
# risk's `extra_json`.
_CARD_FIELDS = ("risk_id", "risk_name", "risk_description", "evidence")


class _Card(NamedTuple):
    """One card: its modelled fields, its leftover keys and its raw form."""

    risk_id: str
    name: str
    description: str
    evidence: tuple
    extra: dict
    raw: dict


def _card_list(data: object) -> list:
    """The cards of `data`: a list of cards, or the `risks` list of an object."""
    shape = "a list of cards or an object with a risks list"
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        raise ValueError(f"risk cards must be {shape}")
    risks = data.get("risks")
    if not isinstance(risks, list):
        raise ValueError(f"risk cards must hold a risks list: {shape}")
    return risks


def _as_str(value: object) -> str:
    """The value as a string, empty when it is missing."""
    return "" if value is None else str(value)


def _risk_id(position: int, raw: dict) -> str:
    """The card's id, which every card must carry."""
    risk_id = raw.get("risk_id")
    if risk_id is None or risk_id == "":
        raise ValueError(f"risk card {position} has no risk_id")
    return str(risk_id)


def _evidence_items(risk_id: str, raw: object) -> tuple:
    """The card's evidence items; a missing or null key means none."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError(f"risk {risk_id}: evidence is not a list")
    return tuple(raw)


def _card(position: int, raw: object) -> _Card:
    """One card as a modelled core plus its unmodelled keys and raw form."""
    if not isinstance(raw, dict):
        raise ValueError(f"risk card {position} is not an object")
    risk_id = _risk_id(position, raw)
    return _Card(
        risk_id=risk_id,
        name=_as_str(raw.get("risk_name")),
        description=_as_str(raw.get("risk_description")),
        evidence=_evidence_items(risk_id, raw.get("evidence")),
        extra={key: value for key, value in raw.items() if key not in _CARD_FIELDS},
        raw=raw,
    )


def _evidence(risk_id: str, raw: object) -> RiskEvidence:
    """One evidence item as a modelled core plus its unmodelled keys."""
    if not isinstance(raw, dict):
        raise ValueError(f"risk {risk_id}: an evidence item is not an object")
    extra = {key: value for key, value in raw.items() if key not in _EVIDENCE_FIELDS}
    return RiskEvidence(
        text=_as_str(raw.get("text")),
        document=raw.get("document"),
        page=raw.get("page"),
        section=raw.get("section"),
        chunk_index=raw.get("chunk_index"),
        sentence_index=raw.get("sentence_index"),
        extra_json=canonical(extra),
    )


def _risk(card: _Card) -> RiskInput:
    """The card as a `RiskInput`, which loses no field of the original."""
    return RiskInput(
        risk_id=card.risk_id,
        name=card.name,
        description=card.description,
        evidence=tuple(_evidence(card.risk_id, raw) for raw in card.evidence),
        extra_json=canonical(card.extra),
        raw_json=canonical(card.raw),
    )


def _incomplete(card: _Card) -> Finding | None:
    """An open finding that one risk has no description, else None.

    The finding has no dependencies, and that is correct: it comes from the input
    risk cards, `runner.initial_snapshot` is the only writer of `Snapshot.input`
    and no field of a `CandidateDelta` writes inputs, so no change can alter what
    the finding read. It must read `sources` if inputs ever become editable.
    """
    if card.description:
        return None
    kind = next(spec.kind for spec in RULES if spec.name == "inputs.risk_incomplete")
    return Finding(
        id=UNNUMBERED,
        rule="inputs.risk_incomplete",
        kind=kind,
        severity="warning",
        subjects=(),
        status="open",
        message=f"risk {card.risk_id} has no description",
    )


def _reject_duplicates(cards: tuple) -> None:
    """Raise naming the id when two cards share one risk_id."""
    seen: set[str] = set()
    for card in cards:
        if card.risk_id in seen:
            raise ValueError(f"duplicate risk_id: {card.risk_id}")
        seen.add(card.risk_id)


def load_risks(data: object) -> tuple[tuple[RiskInput, ...], tuple[Finding, ...]]:
    """Load risk cards from either layout, losing no field.

    Returns the risks in file order and one open finding per risk whose
    description is empty. Raises `ValueError` naming the position when a card
    is not an object or has no `risk_id`, naming the id on a duplicate
    `risk_id`, and describing the shape when `data` is neither layout.
    """
    cards = tuple(
        _card(position, raw) for position, raw in enumerate(_card_list(data), 1)
    )
    _reject_duplicates(cards)
    risks = tuple(_risk(card) for card in cards)
    findings = with_handles(f for f in (_incomplete(card) for card in cards) if f)
    return risks, findings
