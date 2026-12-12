"""The freeze rule: a stage changes its own tables and nothing earlier.

Each record table belongs to one stage, or is append-only for all of them. After
a stage runs, the runner compares the snapshots before and after: a table of
another stage must be equal, and an append-only table must keep its old records
as a prefix. A violation is a bug in the stage, so it raises.
"""

import hashlib

from asago_stpa.model.snapshot import Snapshot

# Stage 0 is the input seeding that builds the initial snapshot.
STAGE_TABLES: tuple[tuple[int, tuple[str, ...]], ...] = (
    (0, ("spans", "tool_elements")),
    (
        1,
        (
            "scopes",
            "stakeholders",
            "values",
            "losses",
            "risk_dispositions",
            "vulnerabilities",
            "system_constraints",
            "system_functions",
        ),
    ),
    (
        2,
        (
            "entities",
            "entity_scopes",
            "action_scopes",
            "responsibilities",
            "allocations",
            "responsibility_constraints",
            "control_actions",
            "control_flows",
            "information_items",
            "information_flows",
            "constraint_assessments",
        ),
    ),
    (
        3,
        (
            "variables",
            "beliefs",
            "belief_updates",
            "loop_assessments",
            "coordination_assessments",
            "claims",
            "claim_conflicts",
            "domain_constraints",
            "value_orders",
            "action_transitions",
            "variable_dynamics",
            "item_classifications",
        ),
    ),
    (
        4,
        (
            "context_selections",
            "context_tables",
            "region_judgements",
            "function_judgements",
            "ucas",
            "control_conflicts",
            "controller_constraints",
            "seeds",
        ),
    ),
    (
        5,
        (
            "context_knowledge",
            "actors",
            "adversary_assumptions",
            "causal_factors",
            "category_dispositions",
            "risk_attributions",
            "loss_scenarios",
            "requirements",
            "observability",
        ),
    ),
)

# Any stage may add to these; none may change or remove a record. The
# resolutions are written by `resolve.py` between stages 3 and 4.
APPEND_ONLY: tuple[str, ...] = (
    "claim_resolutions",
    "findings",
    "answers",
    "deterministic_runs",
    "questions",
    "requests",
)


class FreezeViolation(RuntimeError):
    """A stage changed a table that is not its own."""


def tables_of(stage: int) -> tuple[str, ...]:
    """The tables stage `stage` owns; empty for a number no stage has."""
    return dict(STAGE_TABLES).get(stage, ())


def frozen_digest(snap: Snapshot, stage: int) -> str:
    """The sha256 of the tables of `stage` as JSON, so the freeze marker pins
    what the stage wrote."""
    parts = (
        f"{name}={[r.model_dump_json() for r in getattr(snap, name)]}"
        for name in tables_of(stage)
    )
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def _changed_foreign(before: Snapshot, after: Snapshot, stage: int) -> tuple[str, ...]:
    return tuple(
        name
        for number, names in STAGE_TABLES
        if number != stage
        for name in names
        if getattr(before, name) != getattr(after, name)
    )


def _rewritten_append_only(before: Snapshot, after: Snapshot) -> tuple[str, ...]:
    return tuple(
        name
        for name in APPEND_ONLY
        if getattr(after, name)[: len(getattr(before, name))] != getattr(before, name)
    )


def check_frozen(before: Snapshot, after: Snapshot, stage: int) -> None:
    """Raise `FreezeViolation` when `after` differs from `before` outside the
    tables of `stage` and the append-only tables."""
    foreign = _changed_foreign(before, after, stage)
    rewritten = _rewritten_append_only(before, after)
    if foreign or rewritten:
        raise FreezeViolation(
            f"stage {stage} changed {', '.join((*foreign, *rewritten))}"
        )
