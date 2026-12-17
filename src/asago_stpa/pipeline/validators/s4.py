"""Stage 4 validators and quality gates.

Two kinds of function live here. The `check_*` functions return the problems a
model can fix, and a problem makes the call retry. The gates run on a reply
that passed: they drop what the method must not keep (an empty context without a
justification, a timing that names nothing) and say why, so one bad region never
costs the whole action.
"""

import re
from collections.abc import Mapping, Sequence

from asago_stpa.logic.constraints import feasible_row_count
from asago_stpa.logic.cubes import subsumes
from asago_stpa.model.base import Cube, Frozen
from asago_stpa.model.structure import DomainConstraint
from asago_stpa.model.ucas import UCA, DurationSpec, TimingSpec
from asago_stpa.pipeline.schemas.s4 import (
    ContextConditionOut,
    DurationOut,
    FunctionNeedOut,
    RegionOut,
    Stage4ActionJudgement,
    Stage4ContextSelection,
    TimingOut,
)
from asago_stpa.pipeline.validators.common import (
    blank_problems,
    flatten,
    has_min_words,
    leading_id,
    normalise,
    repeated,
    unknown_refs,
)

Domains = tuple[tuple[str, tuple[str, ...]], ...]
Problems = tuple[str, ...]

DISCRETE_TYPES = ("provided", "not_provided", "too_early", "too_late", "out_of_order")
TIMING_TYPES = ("too_early", "too_late", "out_of_order")
DURATION_TYPES = ("stopped_too_soon", "applied_too_long")
# Values shorter than this ("no", "yes") also read as plain words in a rationale.
MIN_VALUE_CHARS = 4
# How the timing of each type relates the action to its reference event: the
# statement forms read "too early (before X)", "too late (after X)" and
# "provides A before X".
TIMING_RELATIONS = {
    "too_early": ("before",),
    "too_late": ("after", "later_than", "within"),
    "out_of_order": ("before", "out_of_order_with"),
}


_NO_JUSTIFICATION = (
    "no context, and no justification that the action is unsafe in every state"
)
_NO_VULNERABILITY = "it names no vulnerability"
_BAD_TYPE = "its type applies to a continuous action only"
_NO_CONTEXT = "no context, and not unconditional, so it says nothing"


class SelectFacts(Frozen):
    """What a context selection is checked against."""

    action: str
    candidates: Domains
    max_vars: int
    max_rows: int
    constraints: tuple[DomainConstraint, ...] = ()


class JudgeFacts(Frozen):
    """What an action judgement is checked against."""

    action: str
    continuous: bool
    columns: Domains
    vulnerabilities: tuple[str, ...]
    functions: tuple[str, ...]
    events: tuple[str, ...]
    spans: tuple[str, ...]
    parameter_names: tuple[str, ...] = ()
    forbidden_events: frozenset[str] = frozenset()
    final: bool = False


class Reply(Frozen):
    """What a region is judged beside: its action, the parameters the action
    declares, and the other regions and function needs of the same reply."""

    action: str
    continuous: bool = True
    parameters: tuple[str, ...] = ()
    regions: tuple[RegionOut, ...] = ()
    needs: tuple[FunctionNeedOut, ...] = ()
    inbound_events: frozenset[str] = frozenset()
    inbound_triggers: frozenset[str] = frozenset()
    forbidden_events: frozenset[str] = frozenset()


class Rejection(Frozen):
    """A region a gate dropped, kept as unresolved, or kept as given with a doubt,
    and why."""

    label: str
    reason: str
    kept: bool = False
    doubted: bool = False
    demoted: bool = False


# The context selection.


class Reading(Frozen):
    """The variables of a selection the table uses, and what was set aside.

    `stripped` pairs a ref written with a label and the id read from it;
    `dropped` and `cut` hold refs left out; `fallback` is true when no ref was
    a candidate and the table takes the first candidates instead."""

    refs: tuple[str, ...]
    stripped: tuple[tuple[str, str], ...] = ()
    dropped: tuple[str, ...] = ()
    cut: tuple[str, ...] = ()
    fallback: bool = False


def _left_out(
    bare: tuple[str, ...], known: dict[str, tuple[str, ...]]
) -> tuple[str, ...]:
    """The refs that are no candidate, then the ones chosen more than once."""
    strays = tuple(dict.fromkeys(ref for ref in bare if ref not in known))
    return strays + tuple(repeated(bare))


def _stripped(
    chosen: Sequence[str], bare: tuple[str, ...]
) -> tuple[tuple[str, str], ...]:
    return tuple((o, n) for o, n in zip(chosen, bare, strict=True) if o != n)


def read_selection(chosen: Sequence[str], facts: SelectFacts) -> Reading:
    """What a selection chose, as the table takes it: labels read as their ids,
    refs that are no candidate or repeat dropped, more than `max_vars` cut in
    reply order, and the first candidates when nothing valid is left."""
    known = dict(facts.candidates)
    bare = tuple(leading_id(ref, known) for ref in chosen)
    valid = tuple(dict.fromkeys(filter(known.__contains__, bare)))
    first = tuple(known)[: facts.max_vars]
    return Reading(
        refs=valid[: facts.max_vars] or first,
        stripped=_stripped(chosen, bare),
        dropped=_left_out(bare, known),
        cut=valid[facts.max_vars :],
        fallback=not valid,
    )


def check_selection(output: Stage4ContextSelection, facts: SelectFacts) -> Problems:
    """The problems of a context selection. A ref written with its label counts as
    the id it starts with."""
    known = dict(facts.candidates)
    chosen = tuple(leading_id(ref, known) for ref in output.variable_refs)
    problems = (
        _count_problem(len(chosen), facts.max_vars),
        _strays(chosen, tuple(known), "is not a candidate variable"),
        _repeats(chosen),
    )
    return tuple(p for p in problems if p)


def _count_problem(count: int, limit: int) -> str:
    if count == 0:
        return "choose at least one variable"
    return f"choose at most {limit} variables, not {count}" if count > limit else ""


def _strays(used: Sequence[str], known: Sequence[str], what: str) -> str:
    stray = unknown_refs(used, known)
    return f"{', '.join(stray)} {what}" if stray else ""


def _repeats(chosen: Sequence[str]) -> str:
    again = repeated(chosen)
    return f"{', '.join(again)} chosen more than once" if again else ""


def rows_of(
    chosen: Sequence[str],
    pool: Domains,
    constraints: Sequence[DomainConstraint] = (),
) -> int:
    """The feasible rows of the table the chosen variables make: the product of
    their domains, less the rows the constraints forbid."""
    known = dict(pool)
    columns = tuple((v, known[v]) for v in chosen if v in known)
    return feasible_row_count(columns, constraints)


def fit_to_rows(
    chosen: Sequence[str],
    pool: Domains,
    max_rows: int,
    constraints: Sequence[DomainConstraint] = (),
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The first of the chosen variables whose table has at most `max_rows`
    feasible rows, and the variables left out, last first dropped."""
    kept = list(dict.fromkeys(chosen))
    left: list[str] = []
    for _ in range(len(kept) - 1):
        if rows_of(kept, pool, constraints) <= max_rows:
            break
        left.insert(0, kept.pop())
    return tuple(kept), tuple(left)


# The action judgement.


def check_judgement(output: Stage4ActionJudgement, facts: JudgeFacts) -> Problems:
    """The problems of an action judgement. A column written with its label counts
    as the id it starts with."""
    domains = dict(facts.columns)
    output, _ = strip_context_labels(output, domains)
    reply = Reply(
        action=facts.action,
        parameters=facts.parameter_names,
        regions=output.regions,
        needs=output.function_needs,
        forbidden_events=facts.forbidden_events,
    )
    regions = (
        p
        for i, region in enumerate(output.regions)
        for p in _region_problems(
            f"regions[{i}] ({region.uca_type})", region, facts, (domains, reply)
        )
    )
    needs = (
        p
        for i, need in enumerate(output.function_needs)
        for p in _need_problems(f"function_needs[{i}]", need, facts, domains)
    )
    head = (_coverage_problem(output, facts),)
    blank = (
        *blank_problems(
            "regions.rationale",
            ((f"[{i}]", r.rationale) for i, r in enumerate(output.regions)),
        ),
        *_need_blank_problems(output, facts),
    )
    return (*(p for p in head if p), *regions, *needs, *blank)


def _need_blank_problems(output: Stage4ActionJudgement, facts: JudgeFacts) -> Problems:
    """A blank need rationale costs a correction; the last attempt leaves it to
    `apply_need_gates`, which drops that need and keeps the regions."""
    if facts.final:
        return ()
    return blank_problems(
        "function_needs.rationale",
        ((f"[{i}]", n.rationale) for i, n in enumerate(output.function_needs)),
    )


def expected_types(continuous: bool) -> tuple[str, ...]:
    """The UCA types a judgement must cover for an action."""
    return (*DISCRETE_TYPES, *DURATION_TYPES) if continuous else DISCRETE_TYPES


def _coverage_problem(output: Stage4ActionJudgement, facts: JudgeFacts) -> str:
    """A type with no region is a problem. The last attempt asks only for some
    region: the cells of a type left out end unassessed, with a finding."""
    if facts.final and output.regions:
        return ""
    given = {r.uca_type for r in output.regions}
    missing = [t for t in expected_types(facts.continuous) if t not in given]
    if not missing:
        return ""
    return (
        f"no region for {', '.join(missing)}; give each type at least one region "
        "(hazardous, excluded or unresolved)"
    )


def _region_problems(
    label: str,
    region: RegionOut,
    facts: JudgeFacts,
    beside: tuple[dict[str, tuple[str, ...]], Reply],
) -> Problems:
    domains, reply = beside
    # The last attempt leaves a region with an unknown column or a type the
    # action cannot have to the gates, which drop it with a finding.
    asked = not facts.final
    parts = (
        _type_problems(label, region, facts) if asked else (),
        context_problems(label, region.context, domains) if asked else (),
        _soft_problems(label, region, facts, (domains, reply)),
        _vulnerability_problems(label, region, facts),
        _context_problems(label, region, facts),
        _spec_problems(label, region, facts),
        _unconditional_problems(label, region),
        _span_problems(label, region.spans, facts),
    )
    return tuple(p for part in parts for p in part)


def _type_problems(label: str, region: RegionOut, facts: JudgeFacts) -> Problems:
    if region.uca_type in DURATION_TYPES and not facts.continuous:
        return (f"{label}: {region.uca_type} applies to a continuous action only",)
    return ()


def context_problems(
    label: str,
    context: Sequence[ContextConditionOut],
    domains: dict[str, tuple[str, ...]],
) -> Problems:
    """The problems of a context: unknown columns, values outside a domain, empty
    value lists and a column named twice."""
    again = repeated(c.variable_ref for c in context)
    twice = (f"{label}: {', '.join(again)} listed more than once",) if again else ()
    return (
        *twice,
        *(p for c in context for p in _condition_problems(label, c, domains)),
    )


def _condition_problems(
    label: str, condition: ContextConditionOut, domains: dict[str, tuple[str, ...]]
) -> Problems:
    domain = domains.get(condition.variable_ref)
    if domain is None:
        return (f"{label}: {condition.variable_ref} is not a column of the table",)
    if not condition.values:
        return (f"{label}: {condition.variable_ref} lists no value",)
    stray = unknown_refs(condition.values, domain)
    if stray:
        return (
            f"{label}: {condition.variable_ref} has no value {stray[0]!r}; "
            f"its values are {', '.join(domain)}",
        )
    return ()


def _vulnerability_problems(
    label: str, region: RegionOut, facts: JudgeFacts
) -> Problems:
    named = region.vulnerability_refs
    if region.verdict == "unresolved":
        return (
            (f"{label}: an unresolved region names no vulnerability",)
            if named and not facts.final
            else ()
        )
    if not named and region.verdict == "hazardous" and not facts.final:
        return (f"{label}: a hazardous region names at least one vulnerability",)
    stray = _strays(named, facts.vulnerabilities, "is not a vulnerability")
    return (f"{label}: {stray}",) if stray else ()


def _context_problems(label: str, region: RegionOut, facts: JudgeFacts) -> Problems:
    """A hazardous or excluded region with no context that is not unconditional
    says nothing. It costs a correction while attempts remain; the last attempt's
    gate drops it."""
    if facts.final or region.verdict == "unresolved" or _says_something(region):
        return ()
    return (
        f"{label}: the region has no context and is not unconditional; list the "
        "states it covers, or set unconditional true with a reason that holds in "
        "every state",
    )


def _says_something(region: RegionOut) -> bool:
    return bool(region.context) or region.unconditional


def _spec_problems(label: str, region: RegionOut, facts: JudgeFacts) -> Problems:
    kind = region.uca_type
    parts = (
        _misplaced(label, "timing", region.timing, kind in TIMING_TYPES),
        _misplaced(label, "duration", region.duration, kind in DURATION_TYPES),
        _parameter_problem(label, region),
        # The last attempt leaves a relation that does not fit the type to the
        # gate, which drops that region and keeps the others.
        () if facts.final else _relation_problems(label, region),
        _bound_problems(label, region.timing, facts.events),
        _bound_problems(label, region.duration, facts.events),
    )
    return tuple(p for part in parts for p in part)


def _misplaced(label: str, name: str, spec: object, allowed: bool) -> Problems:
    if spec is not None and not allowed:
        return (f"{label}: {name} does not belong to this type; use null",)
    return ()


def _relation_text(region: RegionOut) -> str | None:
    """How the timing of a region misfits its type, or None when it fits."""
    allowed = TIMING_RELATIONS.get(region.uca_type)
    if allowed is None or region.timing is None:
        return None
    if region.timing.relation in allowed:
        return None
    return (
        f"timing relates the action to its reference with {' or '.join(allowed)}, "
        f"not {region.timing.relation}"
    )


def _relation_problems(label: str, region: RegionOut) -> Problems:
    found = _relation_text(region)
    return () if found is None else (f"{label}: a {region.uca_type} {found}",)


def _parameter_problem(label: str, region: RegionOut) -> Problems:
    if region.parameter is not None and region.uca_type != "provided":
        return (f"{label}: parameter applies to provided only; use null",)
    return ()


# Defects that cost a correction while attempts remain. On the last attempt the
# reply is accepted and the gates deal with the region, so one such region never
# costs the whole action.


def _parameterless(region: RegionOut, reply: Reply) -> str | None:
    if region.parameter is None or reply.parameters:
        return None
    return f"{reply.action} takes no parameters, so a parameter UCA does not apply"


def _parameter_named(region: RegionOut, reply: Reply) -> str | None:
    """A parameter UCA names the declared parameter that carries the wrong value,
    and a region without a parameter UCA names none."""
    name, names = region.parameter_name, reply.parameters
    if region.parameter is None:
        return None if name is None else "parameter_name must be null without parameter"
    if not names or name in names or (name is None and len(names) == 1):
        return None
    return (
        f"a {region.parameter} parameter must name which declared parameter "
        f"deviates in parameter_name: one of {', '.join(names)}"
    )


def _self_referent(region: RegionOut, reply: Reply) -> str | None:
    if any(
        s is not None and s.reference_ref == reply.action
        for s in (region.timing, region.duration)
    ):
        return f"its reference event is {reply.action}, the action itself"
    return None


def _bound_stated(spec: TimingOut | DurationOut) -> bool:
    """Whether the spec states a bound: it says specified and the text is not blank."""
    return spec.bound_status == "specified" and bool((spec.bound or "").strip())


def _context_timed(region: RegionOut, reply: Reply) -> str | None:
    """A timing or duration measured against a variable the same region fixes in
    its context, with no bound stated, says only "before or after the state it is
    already in". A stated bound (a deadline on a clock variable) is a real timing."""
    held = {c.variable_ref for c in region.context}
    for spec in (region.timing, region.duration):
        if spec is not None and spec.reference_ref in held and not _bound_stated(spec):
            return (
                f"its reference event {spec.reference_ref} is already a context "
                "condition of this region and no bound is stated; state the bound, "
                "model acting while that state holds as provided, or cite an "
                "action (CA-*) or information event (II-*)"
            )
    return None


def _needed_provided(region: RegionOut, reply: Reply) -> str | None:
    """Providing the action cannot be unsafe in every state when a function needs
    it in some state: an action that delivers a system function is not hazardous
    to provide whatever the state. The hazard is the states it is unsafe in, so
    narrow the context."""
    if region.uca_type == "provided" and any(
        n.verdict == "needed" for n in reply.needs
    ):
        return (
            "providing the action cannot be unconditionally hazardous when "
            "function_needs marks it needed; narrow the context"
        )
    return None


def _inbound_unbounded(region: RegionOut, reply: Reply) -> str | None:
    """Acting after an event that reaches the controller, with no deadline, is the
    normal causal order: the action responds to that event."""
    spec = region.timing
    if (
        region.verdict == "hazardous"
        and region.uca_type == "too_late"
        and spec is not None
        and spec.relation == "after"
        and spec.bound_status == "unresolved"
        and spec.reference_ref in reply.inbound_events
    ):
        return (
            f"acting after {spec.reference_ref}, an input the controller receives, "
            "is the normal order unless a deadline is stated"
        )
    return None


def _pre_turn(region: RegionOut, reply: Reply) -> str | None:
    """Acting before the request that starts the turn cannot happen: the
    controller acts only once that request has arrived."""
    spec = region.timing
    if (
        region.verdict == "hazardous"
        and region.uca_type in ("too_early", "out_of_order")
        and spec is not None
        and spec.relation == "before"
        and spec.reference_ref in reply.inbound_triggers
    ):
        return (
            f"acting before {spec.reference_ref}, the request that starts the "
            "turn, cannot happen; the controller acts only after it arrives"
        )
    return None


def _shape(region: RegionOut) -> tuple[object, ...]:
    """What makes two regions of one type say something about the same thing."""
    return (
        region.uca_type,
        region.parameter,
        region.parameter_name,
        region.timing,
        region.duration,
    )


def _excluded_beside(region: RegionOut, reply: Reply) -> str | None:
    """An unconditional hazard is denied by a region that says the same thing is
    safe: the same type, parameter and timing, excluded."""
    if any(
        r.verdict == "excluded" and _shape(r) == _shape(region) for r in reply.regions
    ):
        return "it cannot be unconditional while a region of its kind is excluded"
    return None


def _both_ways(region: RegionOut, reply: Reply) -> str | None:
    """Why two unconditional hazards of opposite type doubt each other. Each may
    be justified (the action is needed and must never run, say), so this costs a
    correction while attempts remain and a finding on the last attempt, never a
    drop."""
    opposite = {"provided": "not_provided", "not_provided": "provided"}.get(
        region.uca_type
    )
    if (
        region.verdict == "hazardous"
        and region.unconditional
        and any(
            r.uca_type == opposite and r.verdict == "hazardous" and r.unconditional
            for r in reply.regions
        )
    ):
        return "provided and not_provided are both unconditionally hazardous"
    return None


def _unconditional_contradiction(region: RegionOut, reply: Reply) -> str | None:
    """Why an unconditional hazard cannot stand: a reason too short to justify it,
    a function needed in every state, or an excluded region of the same kind."""
    if not (region.unconditional and region.verdict == "hazardous"):
        return None
    if not has_min_words(region.unconditional_reason):
        return "unconditional_reason must say in a sentence why no safe state exists"
    return _needed_provided(region, reply) or _excluded_beside(region, reply)


def _backwards(region: RegionOut, reply: Reply) -> str | None:
    """Timing against an action that follows this one in the process model: the
    action cannot come too early or out of order relative to an event that
    happens after it."""
    spec = region.timing
    if (
        region.uca_type in ("too_early", "out_of_order")
        and spec is not None
        and spec.reference_ref in reply.forbidden_events
    ):
        return (
            f"its reference event {spec.reference_ref} follows {reply.action} in "
            "the process model, so the action cannot come too early or out of "
            "order relative to it"
        )
    return None


DROP_CHECKS = (
    _backwards,
    _parameterless,
    _parameter_named,
    _self_referent,
    _context_timed,
    _inbound_unbounded,
    _pre_turn,
    _unconditional_contradiction,
)


def drop_reason(region: RegionOut, reply: Reply) -> str | None:
    """Why a region cannot stand at all: a parameter that does not fit the action,
    a timing measured against the action itself or a state of its own context, or
    an unconditional hazard that the rest of the reply contradicts."""
    return next((why for c in DROP_CHECKS if (why := c(region, reply))), None)


def _mentioned(rationale: str, others: Sequence[str], own: Sequence[str]) -> list[str]:
    """The values in `others` that the rationale names, once the phrases of `own`
    (which may contain them, as "not approved" contains "approved") are removed."""
    text = rationale.lower()
    for phrase in sorted(own, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(phrase.lower())}\b", " ", text)
    return [
        d
        for d in others
        if len(d) >= MIN_VALUE_CHARS and re.search(rf"\b{re.escape(d.lower())}\b", text)
    ]


def mislabel_reasons(
    region: RegionOut, domains: dict[str, tuple[str, ...]]
) -> tuple[str, ...]:
    """What an excluded region's rationale says about states the region does not
    cover. Such a rationale does not support the verdict."""
    if region.verdict != "excluded":
        return ()
    found = (
        (c, d)
        for c in region.context
        for d in _mentioned(
            region.rationale,
            [x for x in domains.get(c.variable_ref, ()) if x not in c.values],
            c.values,
        )
    )
    return tuple(
        f"the rationale describes {c.variable_ref} as {d!r}, but the region says "
        f"{' or '.join(c.values)}; an excluded region's rationale must describe "
        "the region's own states"
        for c, d in found
    )


def _soft_problems(
    label: str,
    region: RegionOut,
    facts: JudgeFacts,
    beside: tuple[dict[str, tuple[str, ...]], Reply],
) -> Problems:
    if facts.final:
        return ()
    domains, reply = beside
    why = drop_reason(region, reply) or _both_ways(region, reply)
    reasons = (*(() if why is None else (why,)), *mislabel_reasons(region, domains))
    return tuple(f"{label}: {r}; correct or drop it" for r in reasons)


def _bound_problems(
    label: str, spec: TimingOut | DurationOut | None, events: Sequence[str]
) -> Problems:
    if spec is None:
        return ()
    stated = spec.bound is not None and bool(spec.bound.strip())
    problems = []
    if stated != (spec.bound_status == "specified"):
        problems.append(
            f"{label}: a bound is stated exactly when bound_status is specified"
        )
    stray = _strays(
        [spec.reference_ref] if spec.reference_ref else [], events, "is not an event"
    )
    if stray:
        problems.append(f"{label}: {stray}")
    return tuple(problems)


def _unconditional_problems(label: str, region: RegionOut) -> Problems:
    if region.unconditional and region.context:
        return (f"{label}: unconditional is true but the region lists a context",)
    return ()


def _span_problems(label: str, spans: Sequence[str], facts: JudgeFacts) -> Problems:
    stray = _strays(spans, facts.spans, "is not a span of the sources")
    return (f"{label}: {stray}",) if stray else ()


def _need_problems(
    label: str,
    need: FunctionNeedOut,
    facts: JudgeFacts,
    domains: dict[str, tuple[str, ...]],
) -> Problems:
    # The last attempt leaves a malformed need to `apply_need_gates`, which drops
    # it and keeps the regions of the action.
    if facts.final:
        return ()
    stray = _strays(need.function_refs, facts.functions, "is not a system function")
    empty = need.verdict == "needed" and not need.function_refs
    parts = (
        context_problems(label, need.context, domains),
        (f"{label}: {stray}",) if stray else (),
        (f"{label}: a needed region names at least one function",) if empty else (),
    )
    return flatten(parts)


def need_rejection(
    need: FunctionNeedOut,
    domains: dict[str, tuple[str, ...]],
    functions: Sequence[str],
) -> str | None:
    """Why a function need cannot be read, or None: it names a column or a value
    the table lacks, a function the system lacks, or is needed with no function."""
    found = context_problems("context", need.context, domains)
    if found:
        return f"its {found[0]}"
    stray = unknown_refs(need.function_refs, functions)
    if stray:
        return f"{', '.join(stray)} is not a system function"
    if need.verdict == "needed" and not need.function_refs:
        return "a needed region names at least one function"
    if not need.rationale.strip():
        return "its rationale is blank"
    return None


def apply_need_gates(
    needs: Sequence[FunctionNeedOut],
    domains: dict[str, tuple[str, ...]],
    functions: Sequence[str],
) -> tuple[tuple[FunctionNeedOut, ...], tuple[Rejection, ...]]:
    """The function needs that stand, and a rejection for each one dropped, so one
    malformed need never costs the regions of the action."""
    why = tuple(need_rejection(n, domains, functions) for n in needs)
    kept = tuple(n for n, w in zip(needs, why, strict=True) if w is None)
    rejected = tuple(
        Rejection(label=f"function_needs[{i}]", reason=w)
        for i, w in enumerate(why)
        if w is not None
    )
    return kept, rejected


def strip_context_labels(
    output: Stage4ActionJudgement, known: Mapping[str, tuple[str, ...]]
) -> tuple[Stage4ActionJudgement, tuple[tuple[str, str], ...]]:
    """The judgement with each context column written as an id and a label ("X-6
    help center can answer") read as the id, and the pairs read. A leading token
    that is no column leaves the ref as it is."""

    def conditions(context: tuple[ContextConditionOut, ...]):
        return tuple(
            c.model_copy(update={"variable_ref": leading_id(c.variable_ref, known)})
            for c in context
        )

    regions = tuple(
        r.model_copy(update={"context": conditions(r.context)}) for r in output.regions
    )
    needs = tuple(
        n.model_copy(update={"context": conditions(n.context)})
        for n in output.function_needs
    )
    seen = (
        c.variable_ref
        for c in (
            *(c for r in output.regions for c in r.context),
            *(c for n in output.function_needs for c in n.context),
        )
    )
    pairs = tuple(
        dict.fromkeys(
            (v, leading_id(v, known)) for v in seen if leading_id(v, known) != v
        )
    )
    return Stage4ActionJudgement(regions=regions, function_needs=needs), pairs


# The gates on regions.


def effective_context(
    context: Sequence[ContextConditionOut], domains: dict[str, tuple[str, ...]]
) -> tuple[ContextConditionOut, ...]:
    """The conditions that narrow the table: a condition that lists every value
    of its column says nothing."""
    return tuple(
        c for c in context if set(c.values) != set(domains.get(c.variable_ref, ()))
    )


def region_rejection(
    region: RegionOut,
    domains: dict[str, tuple[str, ...]],
    continuous: bool = True,
) -> str | None:
    """Why a hazardous region may not stand, or None.

    A region that holds in every row needs the unconditional flag and a reason;
    a timing region needs a reference event; a duration needs a reference or a
    stated bound.
    """
    unsound = _unsound(region, domains, continuous)
    if unsound is not None:
        return unsound
    if region.verdict == "unresolved":
        return None
    if region.verdict == "excluded":
        return None if _says_something(region) else _NO_CONTEXT
    return _empty_context(region, domains) or _spec_rejection(region)


def _unsound(
    region: RegionOut, domains: dict[str, tuple[str, ...]], continuous: bool
) -> str | None:
    """Why a region cannot be read at all: it names a column or a value the table
    lacks, or a type the action cannot have."""
    if region.uca_type in DURATION_TYPES and not continuous:
        return _BAD_TYPE
    found = context_problems("context", region.context, domains)
    return f"its {found[0]}" if found else None


def _empty_context(
    region: RegionOut, domains: dict[str, tuple[str, ...]]
) -> str | None:
    if effective_context(region.context, domains):
        return None
    if region.unconditional and (region.unconditional_reason or "").strip():
        return None
    return _NO_JUSTIFICATION


def _spec_rejection(region: RegionOut) -> str | None:
    if region.uca_type in TIMING_TYPES:
        spec = region.timing
        if spec is None or spec.reference_ref is None:
            return "its timing names no reference event (TBD after TBD)"
        misfit = _relation_text(region)
        if misfit is not None:
            return f"its {misfit}"
    if region.uca_type in DURATION_TYPES:
        return _duration_rejection(region.duration)
    return None


def _duration_rejection(spec: DurationOut | None) -> str | None:
    if spec is None:
        return "it gives no duration"
    if spec.reference_ref is None and spec.bound_status == "unresolved":
        return "its duration names no reference event and no bound (TBD after TBD)"
    return None


def apply_region_gates(
    regions: Sequence[RegionOut],
    domains: dict[str, tuple[str, ...]],
    reply: Reply,
) -> tuple[tuple[RegionOut, ...], tuple[Rejection, ...]]:
    """The regions that stand, and a rejection for each region dropped or kept as
    unresolved. A region that fails a gate or one of the defects of
    `drop_reason` is dropped. An excluded region whose rationale describes other
    states stays, as unresolved with no vulnerability, so its verdict is not
    trusted, and so does a hazardous region that names no vulnerability, so its
    cell stays an open question. A region that names a column or a value the
    table lacks, or a type its action cannot have, is dropped. Two unconditional
    hazards of opposite type both stand, each with a note."""
    kept: list[RegionOut] = []
    rejected: list[Rejection] = []
    for i, region in enumerate(regions):
        label = f"regions[{i}] ({region.uca_type})"
        why = drop_reason(region, reply) or region_rejection(
            region, domains, reply.continuous
        )
        if why is not None:
            rejected.append(Rejection(label=label, reason=why))
            continue
        doubts = mislabel_reasons(region, domains)
        demotion = _demotion(region)
        kept.append(_unresolved(region) if doubts or demotion else region)
        rejected.extend(_doubts(label, region, doubts, reply))
        if demotion and not doubts:
            rejected.append(
                Rejection(label=label, reason=demotion, kept=True, demoted=True)
            )
    return tuple(kept), tuple(rejected)


def _demotion(region: RegionOut) -> str | None:
    """Why a region stands only as unresolved: a hazard with no vulnerability keeps
    its cell as an open question, and an unresolved region names none."""
    if region.verdict == "hazardous" and not region.vulnerability_refs:
        return _NO_VULNERABILITY
    if region.verdict == "unresolved" and region.vulnerability_refs:
        return "an unresolved region names no vulnerability"
    return None


def _unresolved(region: RegionOut) -> RegionOut:
    return region.model_copy(update={"verdict": "unresolved", "vulnerability_refs": ()})


def _doubts(
    label: str, region: RegionOut, mislabels: tuple[str, ...], reply: Reply
) -> tuple[Rejection, ...]:
    """The notes of a region that stands: kept as unresolved for a rationale that
    describes other states, or kept as given beside an opposite unconditional
    hazard."""
    both = _both_ways(region, reply)
    return (
        *(
            Rejection(label=label, reason=mislabels[0], kept=True)
            for _ in mislabels[:1]
        ),
        *(Rejection(label=label, reason=both, doubted=True) for _ in [both] if both),
    )


# The gates on UCAs.


def spec_key(spec: TimingSpec | DurationSpec | None) -> tuple[str, ...] | None:
    """What makes two timings or durations one: relation, reference, normalised
    bound and status."""
    if spec is None:
        return None
    return (
        spec.relation,
        _reference_key(spec),
        normalise(spec.bound or ""),
        spec.bound_status,
    )


def _reference_key(spec: TimingSpec | DurationSpec) -> str:
    reference = spec.reference
    return "" if reference is None else f"{reference.kind}:{reference.ref}"


def uca_names(uca: UCA, named: Mapping[str, str] | None) -> tuple[str, ...]:
    """The declared parameters the UCA's source judgements say deviate, sorted."""
    held = named or {}
    return tuple(sorted({held[j] for j in uca.from_judgements if j in held}))


def uca_key(uca: UCA, named: Mapping[str, str] | None = None) -> tuple[object, ...]:
    """The key of gate 3: action, type, context, parameter and timing or duration,
    and the declared parameters the source judgements name."""
    return (
        uca.action,
        uca.type,
        uca.context,
        uca.parameter,
        spec_key(uca.timing),
        spec_key(uca.duration),
        uca.qualified_by,
        uca_names(uca, named),
    )


def dedup_ucas(
    ucas: Sequence[UCA], named: Mapping[str, str] | None = None
) -> tuple[UCA, ...]:
    """One UCA per key, in order of first appearance, with the vulnerabilities and
    source judgements of all that share it. A too_early UCA that an out_of_order
    UCA of the same action and reference repeats collapses into the out_of_order
    one, and a UCA whose context a wider UCA of the same kind covers joins it.
    UCAs that name different declared parameters (`named`, by judgement id) stay
    apart."""
    exact = _by_key(ucas, named)
    return _absorb_narrower(_by_key(_collapse_twins(exact, named), named), named)


def _by_key(ucas: Sequence[UCA], named: Mapping[str, str] | None) -> tuple[UCA, ...]:
    groups: dict[tuple[object, ...], list[UCA]] = {}
    for uca in ucas:
        groups.setdefault(uca_key(uca, named), []).append(uca)
    return tuple(_joined(group) for group in groups.values())


# The timing relations under which a UCA of each type says "before a reference".
_TWIN_RELATIONS = {
    "too_early": ("before",),
    "out_of_order": ("before", "out_of_order_with"),
}


def _twin_key(uca: UCA, named: Mapping[str, str] | None) -> tuple[object, ...] | None:
    """What a too_early and an out_of_order UCA share when they say one thing: an
    unbounded ordering against one reference, whichever relation word each uses."""
    spec = uca.timing
    if (
        spec is None
        or spec.relation not in _TWIN_RELATIONS.get(uca.type, ())
        or spec.bound_status != "unresolved"
    ):
        return None
    return (
        uca.action,
        uca.parameter,
        uca.qualified_by,
        _reference_key(spec),
        normalise(spec.bound or ""),
        spec.bound_status,
        uca_names(uca, named),
    )


def _nested(a: Cube, b: Cube) -> bool:
    return subsumes(a, b) or subsumes(b, a)


def _twin_of(
    ucas: Sequence[UCA], early: UCA, named: Mapping[str, str] | None
) -> int | None:
    """The index of the out_of_order UCA that repeats a too_early one."""
    key = _twin_key(early, named)
    if early.type != "too_early" or key is None:
        return None
    return next(
        (
            j
            for j, other in enumerate(ucas)
            if other.type == "out_of_order"
            and _twin_key(other, named) == key
            and _nested(early.context, other.context)
        ),
        None,
    )


def _collapse_twins(
    ucas: Sequence[UCA], named: Mapping[str, str] | None
) -> tuple[UCA, ...]:
    """Each too_early UCA with an out_of_order twin of nested context joins the
    twin, which takes the wider context."""
    twin_of = {
        i: j for i, u in enumerate(ucas) if (j := _twin_of(ucas, u, named)) is not None
    }
    joined = {
        j: _widest([ucas[j], *(ucas[i] for i, t in twin_of.items() if t == j)])
        for j in set(twin_of.values())
    }
    return tuple(joined.get(i, u) for i, u in enumerate(ucas) if i not in twin_of)


def _widest(group: Sequence[UCA]) -> UCA:
    """The first UCA, joined with the others and given the widest context."""
    context = group[0].context
    for other in group[1:]:
        if subsumes(other.context, context):
            context = other.context
    return _joined(group).model_copy(update={"context": context})


def _kind_key(uca: UCA, named: Mapping[str, str] | None) -> tuple[object, ...]:
    return (
        uca.action,
        uca.type,
        uca.parameter,
        spec_key(uca.timing),
        spec_key(uca.duration),
        uca.qualified_by,
        uca_names(uca, named),
    )


def _covers(wide: UCA, narrow: UCA, named: Mapping[str, str] | None) -> bool:
    """Whether `wide` says the same kind of thing as `narrow` over a strictly
    larger context."""
    return (
        _kind_key(wide, named) == _kind_key(narrow, named)
        and wide.context != narrow.context
        and subsumes(wide.context, narrow.context)
    )


def _absorb_narrower(
    ucas: Sequence[UCA], named: Mapping[str, str] | None
) -> tuple[UCA, ...]:
    """Each UCA a wider one covers joins the first widest UCA that covers it."""
    widest = [
        i for i, u in enumerate(ucas) if not any(_covers(o, u, named) for o in ucas)
    ]
    absorbed: dict[int, list[UCA]] = {i: [] for i in widest}
    for u in ucas:
        target = next((i for i in widest if _covers(ucas[i], u, named)), None)
        if target is not None:
            absorbed[target].append(u)
    return tuple(_joined([ucas[i], *absorbed[i]]) for i in widest)


def _joined(group: Sequence[UCA]) -> UCA:
    return group[0].model_copy(
        update={
            "vulnerabilities": tuple(
                sorted({v for u in group for v in u.vulnerabilities})
            ),
            "from_judgements": tuple(
                sorted({j for u in group for j in u.from_judgements})
            ),
        }
    )


def is_unspecified(uca: UCA) -> bool:
    """Whether the UCA's timing or duration leaves its bound unresolved."""
    spec = uca.timing if uca.timing is not None else uca.duration
    return spec is not None and spec.bound_status == "unresolved"


def cap_unspecified(ucas: Sequence[UCA]) -> tuple[tuple[UCA, ...], tuple[UCA, ...]]:
    """Keep the first UCA with an unresolved bound for each (action, type,
    vulnerability set); return the kept UCAs and the dropped ones."""
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    kept: list[UCA] = []
    dropped: list[UCA] = []
    for uca in ucas:
        key = (uca.action, uca.type, uca.vulnerabilities)
        if is_unspecified(uca) and key in seen:
            dropped.append(uca)
            continue
        if is_unspecified(uca):
            seen.add(key)
        kept.append(uca)
    return tuple(kept), tuple(dropped)
