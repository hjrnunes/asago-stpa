"""The root actions: the judgement actions whose non-answer would end the useful
part of a run.

A run builds toward the use-case derivation (`HANDOFF`). An action is a *root*
when it is a judgement action, every chain of requirements that reaches the
handoff passes through it, and it is the only action that makes at least one
kind of record it creates. Take such an action away and the handoff has nothing
to stand on: no other action makes what it makes, and no path avoids it. An
action whose records another action also makes (the four region judgements, the
variable steps, the review of wording) is not a root, because its dependents can
still read what the other makes.

The set is computed from the requirements and the `creates` of the registered
specs, so it cannot drift from them.
"""

from collections.abc import Sequence

from asago_stpa.method.registry import ACTION_SPECS
from asago_stpa.method.spec import ActionSpec

# The action whose product the method exists to reach.
HANDOFF = "derive_ucas"


def _reaches(by: dict[str, ActionSpec], target: str, removed: str) -> bool:
    """Whether every requirement of `target` can be met without `removed`: the
    action itself is gone, and an action is lost when any action it requires is."""
    lost: dict[str, bool] = {}

    def usable(name: str) -> bool:
        if name == removed:
            return False
        if name not in lost:
            lost[name] = all(usable(r) for r in by[name].requires)
        return lost[name]

    return usable(target)


def _only_maker(spec: ActionSpec, specs: Sequence[ActionSpec]) -> bool:
    """Whether `spec` creates a kind of record that no other action creates."""
    others = frozenset(
        kind for other in specs if other.name != spec.name for kind in other.creates
    )
    return any(kind not in others for kind in spec.creates)


def root_actions(
    specs: Sequence[ActionSpec], handoff: str = HANDOFF
) -> frozenset[str]:
    """The names of the root actions among `specs`: the judgement actions that
    the handoff cannot be reached without and that alone make a kind of record."""
    by = {spec.name: spec for spec in specs}
    return frozenset(
        spec.name
        for spec in specs
        if spec.kind == "judgement"
        and spec.name != handoff
        and not _reaches(by, handoff, spec.name)
        and _only_maker(spec, specs)
    )


ROOT_ACTIONS = root_actions(ACTION_SPECS)
