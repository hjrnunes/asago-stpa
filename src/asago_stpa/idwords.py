"""Words for the kinds of id, so a correction says what a field takes and what a
reply put there."""

from collections.abc import Iterable

from asago_stpa.ids import id_prefix

# What each id prefix stands for. A prefix that is missing reads as an element.
NOUNS: dict[str, str] = {
    "SP": "sentence",
    "TL": "tool",
    "TA": "tool argument",
    "SCO": "scope",
    "ST": "stakeholder",
    "VAL": "value",
    "L": "loss",
    "RD": "risk disposition",
    "V": "vulnerability",
    "SC": "system constraint",
    "F": "system function",
    "E": "entity",
    "R": "responsibility",
    "RAL": "responsibility allocation",
    "RC": "responsibility constraint",
    "X": "variable",
    "B": "belief",
    "CA": "control action",
    "CF": "control flow",
    "II": "information item",
    "IF": "information flow",
    "BU": "belief update",
    "LA": "loop condition assessment",
    "CEA": "constraint action assessment",
    "COA": "coordination assessment",
    "CSN": "context selection",
    "CL": "claim",
    "CCF": "claim conflict",
    "RES": "claim resolution",
    "CT": "context table",
    "RJ": "region judgement",
    "FJ": "function judgement",
    "CEL": "cell assessment",
    "UCA": "unsafe control action",
    "CTC": "control conflict",
    "CC": "controller constraint",
    "CKA": "context knowledge assessment",
    "SD": "scenario seed",
    "A": "actor",
    "ADV": "adversary assumption",
    "FAC": "causal factor",
    "LS": "loss scenario",
    "REQ": "requirement",
    "OBS": "observability assessment",
    "FND": "finding",
}

# What a reply calls the ids of each namespace, where the prefix does not say.
_NAMESPACE_NOUNS = {
    "span": "sentence",
    "risk": "risk",
    "tool": "tool",
    "tool_arg": "tool argument",
    "element": "element",
}


def _with_article(noun: str) -> str:
    return f"{'an' if noun[0] in 'aeiou' else 'a'} {noun}"


def noun_of(item_id: str) -> str:
    """The kind of record an id of the shape `<prefix>-<digits>` names."""
    return NOUNS.get(id_prefix(item_id) or "", "element")


def kind_of(item_id: str, namespace: str | None) -> str:
    """What `item_id` is, as the end of "<id> is ...": its kind when it names an
    element, its namespace otherwise, and a statement that the request holds no
    such id when `namespace` is None."""
    if namespace is None:
        return "not an id of this request"
    noun = noun_of(item_id) if namespace == "element" else _NAMESPACE_NOUNS[namespace]
    return f"{_with_article(noun)} id"


def takes(namespace: str, prefixes: Iterable[str], examples: Iterable[str] = ()) -> str:
    """What a reference field takes: the kinds its prefixes name, else the
    namespace, followed by `examples` when there are any."""
    nouns = [NOUNS.get(p, p) for p in prefixes] or [_NAMESPACE_NOUNS[namespace]]
    text = f"{' or '.join(nouns)} ids"
    shown = ", ".join(examples)
    return f"{text} such as {shown}" if shown else text
