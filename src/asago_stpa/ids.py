"""Canonical id prefixes and their allocation."""

import re
from collections.abc import Iterable
from typing import Literal

# One prefix per record type, keyed by class name. A tool element holds both
# tools (`TL-n`) and tool arguments (`TA-n`); the catalog code allocates those
# directly, so the entry names the tool prefix.
PREFIXES: tuple[tuple[str, str], ...] = (
    ("Span", "SP"),
    ("ToolElement", "TL"),
    ("Scope", "SCO"),
    ("Stakeholder", "ST"),
    ("Value", "VAL"),
    ("Loss", "L"),
    ("RiskDisposition", "RD"),
    ("Vulnerability", "V"),
    ("SystemConstraint", "SC"),
    ("SystemFunction", "F"),
    ("Entity", "E"),
    ("EntityScope", "ES"),
    ("ActionScope", "AS"),
    ("Responsibility", "R"),
    ("ResponsibilityAllocation", "RAL"),
    ("ResponsibilityConstraint", "RC"),
    ("Variable", "X"),
    ("Belief", "B"),
    ("ControlAction", "CA"),
    ("ControlFlow", "CF"),
    ("InformationItem", "II"),
    ("InformationFlow", "IF"),
    ("BeliefUpdate", "BU"),
    ("LoopConditionAssessment", "LA"),
    ("ConstraintActionAssessment", "CEA"),
    ("CoordinationAssessment", "COA"),
    ("ContextSelection", "CSN"),
    ("DomainConstraint", "DC"),
    ("ValueOrder", "VO"),
    ("ActionTransition", "AT"),
    ("VarDynamics", "VD"),
    ("ItemClassification", "IC"),
    ("Claim", "CL"),
    ("ClaimConflict", "CCF"),
    ("ClaimResolution", "RES"),
    ("ContextTable", "CT"),
    ("RegionJudgement", "RJ"),
    ("FunctionJudgement", "FJ"),
    ("UCA", "UCA"),
    ("ControlConflict", "CTC"),
    ("ControllerConstraint", "CC"),
    ("ContextKnowledgeAssessment", "CKA"),
    ("ScenarioSeed", "SD"),
    ("Actor", "A"),
    ("AdversaryAssumption", "ADV"),
    ("CausalFactor", "FAC"),
    ("CategoryDisposition", "CD"),
    ("RiskAttribution", "RAT"),
    ("LossScenario", "LS"),
    ("Requirement", "REQ"),
    ("ObservabilityAssessment", "OBS"),
    ("Finding", "FND"),
    ("Answer", "ANS"),
    ("DeterministicRun", "DR"),
)

_CONSTRAINT_SUFFIX = (("prevent", "a"), ("detect_minimise", "b"))

_ID_SHAPE = re.compile(r"(?P<prefix>.+)-[0-9]+[a-z]?")


def prefix_of(record_type: str) -> str:
    """The id prefix of a record type, named by its class name."""
    for name, prefix in PREFIXES:
        if name == record_type:
            return prefix
    raise KeyError(record_type)


def id_prefix(item_id: str) -> str | None:
    """The prefix of an id shaped `<prefix>-<digits>`, else None.

    A system constraint id may end in a letter, as in `SC-2a`.
    """
    match = _ID_SHAPE.fullmatch(item_id)
    return None if match is None else match["prefix"]


def _number(item: str, prefix: str) -> int | None:
    """The number of an id shaped `<prefix>-<digits>`, else None."""
    match = re.fullmatch(rf"{re.escape(prefix)}-([0-9]+)", item)
    return None if match is None else int(match.group(1))


def highest_number(existing: Iterable[str], prefix: str) -> int:
    """The highest number of an id shaped `<prefix>-<digits>` held, else 0."""
    numbers = (_number(item, prefix) for item in existing)
    return max((number for number in numbers if number is not None), default=0)


def next_ids(existing: Iterable[str], prefix: str, n: int) -> tuple[str, ...]:
    """The next `n` ids, numbered after the highest `<prefix>-<number>` held."""
    highest = highest_number(existing, prefix)
    return tuple(f"{prefix}-{highest + step}" for step in range(1, n + 1))


def constraint_id(vuln_id: str, form: Literal["prevent", "detect_minimise"]) -> str:
    """The id of a system constraint: its vulnerability's number plus a letter."""
    number = _number(vuln_id, prefix_of("Vulnerability"))
    if number is None:
        raise ValueError(f"not a vulnerability id: {vuln_id!r}")
    return f"{prefix_of('SystemConstraint')}-{number}{dict(_CONSTRAINT_SUFFIX)[form]}"
