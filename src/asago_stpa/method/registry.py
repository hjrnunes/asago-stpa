"""The action registry: every spec of the method, in method order."""

from collections.abc import Sequence

from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.derive_requirements import CLAIM_CONFLICT_SPEC, REQUIREMENT_SPECS
from asago_stpa.method.families import FAMILIES, Family
from asago_stpa.method.identify_loss_scenarios import LOSS_SCENARIO_SPECS
from asago_stpa.method.identify_ucas import IDENTIFY_UCAS_SPECS
from asago_stpa.method.spec import ActionSpec, sha256_json, spec_digest
from asago_stpa.method.structure_review import (
    STRUCTURE_ASSESS_SPECS,
    STRUCTURE_CHECK_SPECS,
)
from asago_stpa.method.structure_sources import (
    STRUCTURE_BELIEF_SPECS,
    STRUCTURE_BUILD_SPECS,
)

# The step modules append their specs here, in method order. The control
# structure is built, checked and reviewed before anything reads it: beliefs and
# the assessments of the structure come after the review's edits. The claim check
# runs after every step, so it closes the tuple.
ACTION_SPECS: tuple[ActionSpec, ...] = (
    *DEFINE_PURPOSE_SPECS,
    *STRUCTURE_BUILD_SPECS,
    *STRUCTURE_CHECK_SPECS,
    *STRUCTURE_BELIEF_SPECS,
    *STRUCTURE_ASSESS_SPECS,
    *IDENTIFY_UCAS_SPECS,
    *LOSS_SCENARIO_SPECS,
    *REQUIREMENT_SPECS,
    CLAIM_CONFLICT_SPEC,
)


def find_spec(specs: Sequence[ActionSpec], name: str) -> ActionSpec:
    """The spec called `name`, else the one that used to be called `name`.

    A current name wins over an old one. Raises `KeyError` when no spec holds
    the name.
    """
    current = [s for s in specs if s.name == name]
    renamed = [s for s in specs if name in s.renamed_from]
    found = current or renamed
    if not found:
        raise KeyError(name)
    return found[0]


def by_name(name: str) -> ActionSpec:
    """The registered spec called `name`, or renamed from it."""
    return find_spec(ACTION_SPECS, name)


def digest_of(specs: Sequence[ActionSpec], families: Sequence[Family]) -> str:
    """The sha256 of the specs' digests, in order, and the families."""
    return sha256_json(
        {
            "specs": [[s.name, spec_digest(s)] for s in specs],
            "families": [f.model_dump(mode="json") for f in families],
        }
    )


def method_digest() -> str:
    """The digest of the whole method: every spec and every family."""
    return digest_of(ACTION_SPECS, FAMILIES)
