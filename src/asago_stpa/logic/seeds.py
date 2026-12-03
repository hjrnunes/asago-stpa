"""Scenario seeds: one per unsafe control action and causal category.

A seed puts one UCA into one of the four causal categories of Thomas's scenario
slides (slide 123). `controller_decision` and `inadequate_information` keep the
UCA: the controller decided on its own process model, or on information that
misstated the process. `control_path` and `controlled_process` invert it: the
controller did the right thing, and the control path or the controlled process
made it as if the UCA had happened. A seed holds no prose. The category, the
UCA, its timing or duration and the flows or path it implicates say all of it, and
the questions that follow write the account.
"""

from asago_stpa.ids import prefix_of
from asago_stpa.logic.render import Names
from asago_stpa.model.base import Placeholder
from asago_stpa.model.scenarios import (
    CAUSAL_CATEGORIES,
    UCA_OCCURS_IN,
    CausalCategory,
    ScenarioSeed,
)
from asago_stpa.model.ucas import UCA

# The category that implicates the information flows, and the one that
# implicates the control path.
FLOWS_CATEGORY = "inadequate_information"
PATH_CATEGORY = "control_path"
# The words for a UCA that holds in every context.
DEFAULT_CONTEXT = "the context"


def context_of(names: Names) -> str:
    """The context in words, or a stand-in when the UCA holds in every context."""
    return names.context or DEFAULT_CONTEXT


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


def make_seed(
    uca: UCA,
    category: CausalCategory,
    seed_id: str,
    flows: tuple[str, ...] | Placeholder,
    path: tuple[str, ...] | Placeholder,
) -> ScenarioSeed:
    """The seed of `category`. Only `inadequate_information` keeps the flows and
    `control_path` the path."""
    return ScenarioSeed(
        id=seed_id,
        derived_from_uca=uca.id,
        uca_type=uca.type,
        causal_category=category,
        uca_occurs=category in UCA_OCCURS_IN,
        timing=uca.timing,
        duration=uca.duration,
        flows=flows if category == FLOWS_CATEGORY else (),
        path=path if category == PATH_CATEGORY else (),
    )


def seed_scenarios(
    uca: UCA,
    names: Names,
    flows: tuple[str, ...],
    path: tuple[str, ...] | None,
    first_id: int,
) -> tuple[ScenarioSeed, ...]:
    """The four seeds of `uca`, numbered from `first_id`, one per causal category."""
    prefix = prefix_of("ScenarioSeed")
    known_flows = seed_flows(flows, names)
    known_path = seed_path(path, names)
    return tuple(
        make_seed(uca, cat, f"{prefix}-{first_id + offset}", known_flows, known_path)
        for offset, cat in enumerate(CAUSAL_CATEGORIES)
    )
