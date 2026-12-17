"""Sentences for unsafe control actions and their controller constraints.

Each category has one form for the statement and one for the constraint, after
the syntax of the STPA Handbook (Tables 2.3 and 2.5). A form is a template over
named fields, so one UCA always renders the same text. A bound the sources leave
open renders as TBD. Every form ends with the context, so a caller can append a
clause after it.
"""

from asago_stpa.model.base import Cube, Frozen
from asago_stpa.model.ucas import UCA, DurationSpec, TimingSpec

TBD = "TBD"
PARAMETER_FORM = "provided_parameter"
# The relation of a late action when its timing is missing.
DEFAULT_RELATION = "later than"
# The word for a parameter the caller gave no label.
DEFAULT_PARAMETER = "parameter"


class Names(Frozen):
    """The words a UCA is rendered with.

    `context` is the rendered context and is empty when the UCA holds in every
    context. `other_action` names what the timing or duration refers to: the
    other action of an out-of-order UCA, or the reference event. `param` names
    the parameter of a parameterised action.
    """

    controller: str
    action: str
    context: str
    other_action: str | None = None
    param: str | None = None


class Form(Frozen):
    """The statement and the constraint of one category."""

    key: str
    uca: str
    constraint: str


FORMS = (
    Form(
        key="provided",
        uca="{controller} provides {action}{when}",
        constraint="{controller} must not provide {action}{when}",
    ),
    Form(
        key=PARAMETER_FORM,
        uca="{controller} provides {action} with {deviation} {param}{when}",
        constraint=(
            "{controller} must not provide {action} with {deviation} {param}{when}"
        ),
    ),
    Form(
        key="not_provided",
        uca="{controller} does not provide {action}{when}",
        constraint="{controller} must provide {action}{when}",
    ),
    Form(
        key="too_early",
        uca="{controller} provides {action} too early (before {reference}){when}",
        constraint="{controller} must not provide {action} before {reference}{when}",
    ),
    Form(
        key="too_late",
        uca=("{controller} provides {action} too late ({lateness}){when}"),
        constraint=(
            "{controller} must provide {action} within {bound} of {reference}{when}"
        ),
    ),
    Form(
        key="out_of_order",
        uca="{controller} provides {action} before {reference}{when}",
        constraint="{controller} must not provide {action} before {reference}{when}",
    ),
    Form(
        key="stopped_too_soon",
        uca="{controller} stops providing {action} too soon (before {limit}){when}",
        constraint="{controller} must not stop providing {action} before {limit}{when}",
    ),
    Form(
        key="applied_too_long",
        uca=(
            "{controller} continues providing {action} too long (after {limit}){when}"
        ),
        constraint="{controller} must stop providing {action} by {limit}{when}",
    ),
)


def form_for(key: str) -> Form:
    """The form named `key`; an unknown key raises `KeyError`."""
    for form in FORMS:
        if form.key == key:
            return form
    raise KeyError(key)


def form_key(uca: UCA) -> str:
    """The key of the form that renders `uca`.

    A parameter selects the parameter variant of a provided action. The other
    types ignore it.
    """
    if uca.type == "provided" and uca.parameter is not None:
        return PARAMETER_FORM
    return uca.type


def specified_bound(spec: TimingSpec | DurationSpec | None) -> str | None:
    """The bound of `spec`, or None when the sources leave it open."""
    if spec is None or spec.bound_status == "unresolved":
        return None
    return spec.bound


def reference_text(spec: TimingSpec | DurationSpec | None, names: Names) -> str | None:
    """What `spec` refers to: the caller's label, else the id of the event."""
    if names.other_action is not None:
        return names.other_action
    if spec is not None and spec.reference is not None:
        return spec.reference.ref
    return None


def limit_text(duration: DurationSpec | None, names: Names) -> str:
    """The point a duration is measured to: a bound, a reference or both."""
    parts = (specified_bound(duration), reference_text(duration, names))
    return " after ".join(part for part in parts if part) or TBD


def relation_text(timing: TimingSpec | None) -> str:
    """The relation of a timing in words, such as `later than`."""
    if timing is None:
        return DEFAULT_RELATION
    return timing.relation.replace("_", " ")


def lateness_text(timing: TimingSpec | None, names: Names) -> str:
    """How late a too-late action is: the bound after the reference, or just the
    reference while the bound is open, so that TBD never follows the relation."""
    relation = relation_text(timing)
    reference = reference_text(timing, names) or TBD
    bound = specified_bound(timing)
    if bound is None:
        word = relation if relation in ("after", "later than") else "after"
        return f"{word} {reference}"
    lead = bound if relation == "after" else f"{relation} {bound}"
    return f"{lead} after {reference}"


def when_clause(context: str) -> str:
    """The clause that states the context; empty when the context is."""
    return f" when {context}" if context else ""


def sentence_fields(uca: UCA, names: Names) -> dict[str, str]:
    """Every field a form can name, for `uca` and `names`."""
    return {
        "controller": names.controller,
        "action": names.action,
        "when": when_clause(names.context),
        "deviation": (uca.parameter or "").replace("_", "-"),
        "param": names.param or DEFAULT_PARAMETER,
        "lateness": lateness_text(uca.timing, names),
        "relation": relation_text(uca.timing),
        "bound": specified_bound(uca.timing) or TBD,
        "reference": reference_text(uca.timing, names) or TBD,
        "limit": limit_text(uca.duration, names),
    }


def render_uca(uca: UCA, names: Names) -> str:
    """The statement of `uca`."""
    return form_for(form_key(uca)).uca.format(**sentence_fields(uca, names))


def render_constraint(uca: UCA, names: Names) -> str:
    """The controller constraint that prevents `uca`."""
    return form_for(form_key(uca)).constraint.format(**sentence_fields(uca, names))


def render_context(cube: Cube, labels: tuple[tuple[str, str], ...]) -> str:
    """The context of a cube as `<label> is <value>` clauses.

    Clauses follow the order of the cube and join with `and`. The values of one
    variable sort and join with `or`. A variable with no label shows its id. An
    empty cube renders an empty string.
    """
    label_of = dict(labels)
    return " and ".join(
        f"{label_of.get(entry.var, entry.var)} is {' or '.join(sorted(entry.values))}"
        for entry in cube
    )
