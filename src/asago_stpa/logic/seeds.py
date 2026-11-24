"""Scenario seeds: four skeletons for every unsafe control action.

A seed puts one UCA into one of the four scenario classes of Thomas's scenario
slides (slide 123). Classes 1 and 2 keep the UCA: the controller decided on its
own process model, or on information that misstated the process. Classes 3 and 4
invert it: the controller did the right thing, and the control path or the
controlled process made it as if the UCA had happened.

`SEED_FORMS` holds the skeleton of every (type, class) pair, so the code never
branches on the type. A form names the controller, the action, the context and
the timing or duration it needs. A bound the sources leave open renders as TBD.
"""

from asago_stpa.ids import prefix_of
from asago_stpa.logic.render import (
    TBD,
    Names,
    reference_text,
    specified_bound,
    when_clause,
)
from asago_stpa.model.base import Placeholder
from asago_stpa.model.scenarios import ScenarioSeed
from asago_stpa.model.ucas import UCA

CLASSES = (1, 2, 3, 4)
# Classes 1 and 2 keep the UCA; classes 3 and 4 invert it.
UCA_OCCURS_IN = (1, 2)
# The class that implicates the information flows, and the one that implicates
# the control path.
FLOWS_CLASS = 2
PATH_CLASS = 3
# The words for a UCA that holds in every context.
DEFAULT_CONTEXT = "the context"

# (UCA type, class, skeleton). The fields are `{controller}`, `{action}`,
# `{when}` (the context clause, empty without a context), `{context}` and
# `{relation}` (the timing or duration relation, bound and reference).
SEED_FORMS: tuple[tuple[str, int, str], ...] = (
    (
        "provided",
        1,
        "{controller} provides {action}{when}, although its information shows "
        "{context}",
    ),
    (
        "provided",
        2,
        "{controller} provides {action} because its information does not show "
        "{context}, while the context holds",
    ),
    (
        "provided",
        3,
        "{controller} does not provide {action}{when}, yet the action reaches "
        "the process",
    ),
    (
        "provided",
        4,
        "The control action {action} does not reach the process{when}, yet the "
        "process acts as if it had",
    ),
    (
        "not_provided",
        1,
        "{controller} does not provide {action}{when}, although its information "
        "shows {context}",
    ),
    (
        "not_provided",
        2,
        "{controller} does not provide {action} because its information does "
        "not show {context}",
    ),
    (
        "not_provided",
        3,
        "{controller} provides {action}{when}, yet the action is not delivered",
    ),
    (
        "not_provided",
        4,
        "The control action {action} is delivered{when}, yet the process does "
        "not act on it",
    ),
    (
        "too_early",
        1,
        "{controller} provides {action} early ({relation}){when}, although its "
        "information shows the timing",
    ),
    (
        "too_early",
        2,
        "{controller} provides {action} early because its information "
        "misstates the timing",
    ),
    (
        "too_early",
        3,
        "{controller} provides {action} on time, yet the path delivers it early "
        "({relation})",
    ),
    (
        "too_early",
        4,
        "The control action {action} arrives on time, yet the process acts "
        "early ({relation})",
    ),
    (
        "too_late",
        1,
        "{controller} provides {action} late ({relation}){when}, although its "
        "information shows the timing",
    ),
    (
        "too_late",
        2,
        "{controller} provides {action} late because its information misstates "
        "the timing",
    ),
    (
        "too_late",
        3,
        "{controller} provides {action} on time, yet the path delays it ({relation})",
    ),
    (
        "too_late",
        4,
        "The control action {action} arrives on time, yet the process responds "
        "late ({relation})",
    ),
    (
        "out_of_order",
        1,
        "{controller} provides {action} out of order ({relation}){when}",
    ),
    (
        "out_of_order",
        2,
        "{controller} orders {action} wrongly because its information "
        "misstates the order",
    ),
    (
        "out_of_order",
        3,
        "{controller} issues {action} in order, yet the path reorders it ({relation})",
    ),
    (
        "out_of_order",
        4,
        "The control action {action} arrives in order, yet the process "
        "executes out of order",
    ),
    (
        "stopped_too_soon",
        1,
        "{controller} stops {action} too soon ({relation}){when}",
    ),
    (
        "stopped_too_soon",
        2,
        "{controller} stops {action} too soon because its information "
        "misstates the need",
    ),
    (
        "stopped_too_soon",
        3,
        "{controller} continues {action}, yet the path stops applying it ({relation})",
    ),
    (
        "stopped_too_soon",
        4,
        "The control action {action} continues, yet the process stops "
        "responding ({relation})",
    ),
    (
        "applied_too_long",
        1,
        "{controller} applies {action} too long ({relation}){when}",
    ),
    (
        "applied_too_long",
        2,
        "{controller} keeps {action} because its information misstates the need",
    ),
    (
        "applied_too_long",
        3,
        "{controller} stops {action}, yet the path keeps applying it ({relation})",
    ),
    (
        "applied_too_long",
        4,
        "The control action {action} stops, yet the process keeps acting ({relation})",
    ),
)


def seed_form(uca_type: str, cls: int) -> str:
    """The skeleton for `uca_type` in class `cls`; no such pair raises `KeyError`."""
    for kind, number, template in SEED_FORMS:
        if kind == uca_type and number == cls:
            return template
    raise KeyError((uca_type, cls))


def context_of(names: Names) -> str:
    """The context in words, or a stand-in when the UCA holds in every context."""
    return names.context or DEFAULT_CONTEXT


def render_relation(uca: UCA, names: Names) -> str:
    """The timing or duration of `uca` as a relation, a reference and a bound.

    A reference or a bound the sources leave open reads TBD, and so does the
    whole text when the UCA has neither a timing nor a duration.
    """
    spec = uca.timing if uca.timing is not None else uca.duration
    if spec is None:
        return TBD
    relation = spec.relation.replace("_", " ")
    reference = reference_text(spec, names) or TBD
    return f"{relation} {reference}, bound {specified_bound(spec) or TBD}"


def seed_flows(flows: tuple[str, ...], names: Names) -> tuple[str, ...] | Placeholder:
    """The flows that carry the information, or a placeholder when none is known."""
    return flows or Placeholder(
        missing=f"information reaching {names.controller} about {context_of(names)}"
    )


def seed_path(
    path: tuple[str, ...] | None, names: Names
) -> tuple[str, ...] | Placeholder:
    """The control path, or a placeholder when it is unknown or empty."""
    return path or Placeholder(missing=f"delivery path of {names.action}")


def seed_fields(uca: UCA, names: Names) -> dict[str, str]:
    """Every field a skeleton can name, for `uca` and `names`."""
    return {
        "controller": names.controller,
        "action": names.action,
        "when": when_clause(names.context),
        "context": context_of(names),
        "relation": render_relation(uca, names),
    }


def make_seed(
    uca: UCA,
    cls: int,
    seed_id: str,
    fields: dict[str, str],
    flows: tuple[str, ...] | Placeholder,
    path: tuple[str, ...] | Placeholder,
) -> ScenarioSeed:
    """The seed of class `cls`. Only class 2 keeps the flows and class 3 the path."""
    return ScenarioSeed(
        id=seed_id,
        derived_from_uca=uca.id,
        uca_type=uca.type,
        scenario_class=cls,
        uca_occurs=cls in UCA_OCCURS_IN,
        skeleton=seed_form(uca.type, cls).format(**fields),
        timing=uca.timing,
        duration=uca.duration,
        flows=flows if cls == FLOWS_CLASS else (),
        path=path if cls == PATH_CLASS else (),
    )


def seed_scenarios(
    uca: UCA,
    names: Names,
    flows: tuple[str, ...],
    path: tuple[str, ...] | None,
    first_id: int,
) -> tuple[ScenarioSeed, ...]:
    """The four seeds of `uca`, numbered from `first_id`, one per class."""
    prefix = prefix_of("ScenarioSeed")
    fields = seed_fields(uca, names)
    known_flows = seed_flows(flows, names)
    known_path = seed_path(path, names)
    return tuple(
        make_seed(
            uca, cls, f"{prefix}-{first_id + offset}", fields, known_flows, known_path
        )
        for offset, cls in enumerate(CLASSES)
    )
