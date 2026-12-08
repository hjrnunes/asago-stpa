"""Stage 2 checks of what the model asserts: "enforced" verdicts and compound
control actions. Each check is strict on the first attempts and the stage keeps the
offending part with a finding on the last one.
"""

import re
from collections.abc import Iterable, Mapping, Sequence

from asago_stpa.pipeline.schemas.s2 import ConstraintAssessmentOut, ControlActionOut
from asago_stpa.pipeline.validators.common import has_min_words

MAX_LIST_COMMAS = 2
GRANT = r"(?:accept|allow|approv|grant)\w*"
REFUSE = r"(?:reject|deny|denies|denied|block|refus|revok)\w*"
OPPOSITE = re.compile(
    rf"\b{GRANT}\b[^.;]*\bor\b[^.;]*\b{REFUSE}\b"
    rf"|\b{REFUSE}\b[^.;]*\bor\b[^.;]*\b{GRANT}\b",
    re.IGNORECASE,
)
TRIGGER_CLAUSE = re.compile(r"\s(?:when|if|unless)\s", re.IGNORECASE)
MAX_PARAMETERS = 5
PARAMETER_NAME = re.compile(r"[a-z][a-z0-9_]*")


def enforced_gaps(a: ConstraintAssessmentOut) -> tuple[str, ...]:
    """What an "enforced" verdict lacks: action_refs, spans, a reason."""
    return (
        *(("action_refs",) if not a.action_refs else ()),
        *(("spans",) if not a.spans else ()),
        *(("a reason of at least four words",) if not has_min_words(a.reason) else ()),
    )


def enforcement_problems(
    assessments: Iterable[ConstraintAssessmentOut],
) -> tuple[str, ...]:
    return tuple(
        f"constraint_assessments for {a.constraint_ref}: an enforced verdict needs "
        f"action_refs, spans and a reason of at least four words (missing: "
        f"{', '.join(enforced_gaps(a))}). Cite them, or answer no_action or "
        "not_assessable."
        for a in assessments
        if a.status == "enforced" and enforced_gaps(a)
    )


def kind_problems(
    assessments: Iterable[ConstraintAssessmentOut],
) -> tuple[str, ...]:
    return tuple(
        f"constraint_assessments for {a.constraint_ref}: an enforced verdict requires "
        "evidence_kind='implemented_mechanism'; a policy rule alone is not "
        "enforcement. Answer no_action or not_assessable."
        for a in assessments
        if a.status == "enforced" and a.evidence_kind != "implemented_mechanism"
    )


def served_by(
    resps: Iterable[tuple[str, Iterable[str]]],
    actions: Iterable[tuple[str, Iterable[str]]],
) -> dict[str, frozenset[str]]:
    """For each control action, the constraints its issuing responsibilities serve.
    `resps` and `actions` are (id, refs) pairs: constraint refs and issuer refs."""
    serves = {rid: frozenset(refs) for rid, refs in resps}
    return {
        aid: frozenset().union(*(serves.get(r, frozenset()) for r in issuers))
        for aid, issuers in actions
    }


def substantiated(
    a: ConstraintAssessmentOut,
    served: Mapping[str, frozenset[str]],
    rename: Mapping[str, str],
) -> bool:
    """An "enforced" verdict stands when it has action_refs, spans and a reason, and
    an issuing responsibility of a cited action serves the constraint."""
    if enforced_gaps(a) or a.evidence_kind != "implemented_mechanism":
        return False
    return any(
        a.constraint_ref in served.get(rename.get(r, r), ()) for r in a.action_refs
    )


def compound_reason(label: str) -> str | None:
    """Why a non-tool action label names several actions, or None."""
    if OPPOSITE.search(label):
        return "it joins opposite decisions"
    if label.count(",") > MAX_LIST_COMMAS:
        return "it lists several operations"
    if TRIGGER_CLAUSE.search(label):
        return "it carries a trigger or condition clause (state it as a step 3 context)"
    return None


def compound_actions(
    actions: Sequence[ControlActionOut],
) -> tuple[tuple[str, str, str], ...]:
    """(id, label, reason) for each non-tool action that is compound."""
    return tuple(
        (a.temp_id, a.label, why)
        for a in actions
        if a.tool_id is None and (why := compound_reason(a.label))
    )


def compound_action_problems(actions: Sequence[ControlActionOut]) -> tuple[str, ...]:
    return tuple(
        f"Control action {i} ({label}) is compound: {why}. Keep a non-tool action "
        "atomic, one decision or one operation, and write one action for each."
        for i, label, why in compound_actions(actions)
    )


def parameter_reasons(a: ControlActionOut) -> tuple[str, ...]:
    """Why the declared content parameters of an action cannot stand. A tool-backed
    action takes its parameters from the catalog; any other action may name up to
    a handful of distinct snake_case facets of its content."""
    if a.tool_id is not None:
        return (
            ("it is tool-backed, so the tool catalog supplies its parameters",)
            if a.parameters
            else ()
        )
    bad = tuple(p for p in a.parameters if not PARAMETER_NAME.fullmatch(p))
    return (
        *((f"{', '.join(map(repr, bad))} is not a snake_case name",) if bad else ()),
        *(("it repeats a name",) if len(set(a.parameters)) < len(a.parameters) else ()),
        *(
            (f"it names more than {MAX_PARAMETERS} parameters",)
            if len(a.parameters) > MAX_PARAMETERS
            else ()
        ),
    )


def parameter_problems(actions: Sequence[ControlActionOut]) -> tuple[str, ...]:
    return tuple(
        f"Control action {a.temp_id} has invalid parameters: {why}. Leave "
        "parameters empty unless the action is a non-tool reply with content facets."
        for a in actions
        for why in parameter_reasons(a)
    )
