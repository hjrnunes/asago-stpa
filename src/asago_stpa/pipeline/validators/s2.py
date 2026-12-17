"""Stage 2 validators: references, the canonical entity registry, the tool-role
invariant, the control-action merge, the zero-orphan-tool gate and the review.

`build_problems` and `review_problems` list what the model can fix by replying
again. `gate_problems` is the set the single targeted correction names.
`registry`, `merge_actions` and `repair` are deterministic.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.schemas.s2 import (
    ConstraintAssessmentOut,
    ControlActionOut,
    EntityOut,
    ResponsibilityConstraintOut,
    ResponsibilityOut,
    Stage2AdditionsOut,
    Stage2BuildOutput,
    Stage2ReviewOutput,
)
from asago_stpa.pipeline.validators import s2_checks as checks
from asago_stpa.pipeline.validators.common import (
    blank_problems,
    normalise,
    repeated,
    strip_articles,
    union_ordered,
    unknown_refs,
)
from asago_stpa.pipeline.validators.s1 import Note
from asago_stpa.pipeline.validators.s2_replies import merge_replies

TOOL_SUFFIX = " tool"
SNIPPET = 90


@dataclass(frozen=True)
class Frame:
    """What a stage 2 reply may cite: spans, system constraints and catalog tools
    (id to name)."""

    spans: frozenset[str]
    constraints: frozenset[str]
    tools: Mapping[str, str]

    @classmethod
    def of(cls, snap: Snapshot) -> "Frame":
        return cls(
            spans=frozenset(s.id for s in snap.spans),
            constraints=frozenset(c.id for c in snap.system_constraints),
            tools={e.id: e.tool for e in snap.tool_elements if e.kind == "tool"},
        )


def ids(items: Iterable) -> list[str]:
    return [i.temp_id for i in items]


def missing(label: str, used: Iterable[str], known: Iterable[str]) -> tuple[str, ...]:
    held = tuple(sorted(known) if isinstance(known, (set, frozenset)) else known)
    gone = unknown_refs(used, frozenset(held))
    if not gone:
        return ()
    options = ", ".join(held) if held else "none"
    return (
        f"{label} names {', '.join(gone)}, which the reply does not define. "
        f"Use only ids the reply defines for that list (defined: {options}).",
    )


# Build reply checks.


def build_spans(out: Stage2BuildOutput) -> Iterable[str]:
    for group in (
        out.entities,
        out.responsibilities,
        out.responsibility_constraints,
        out.control_actions,
        out.unbound_tools,
    ):
        for item in group:
            yield from item.spans


def build_ids(out: Stage2BuildOutput) -> tuple[str, ...]:
    groups = (
        ("entities", out.entities),
        ("responsibilities", out.responsibilities),
        ("responsibility_constraints", out.responsibility_constraints),
        ("control_actions", out.control_actions),
    )
    return tuple(
        f"{name}: temp_id {dup} is used twice."
        for name, items in groups
        for dup in repeated(ids(items))
    )


def build_refs(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    return (*build_holding_refs(out, frame), *build_action_refs(out, frame))


def build_holding_refs(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    entities, resps = ids(out.entities), ids(out.responsibilities)
    return (
        *missing(
            "responsibilities.holder_ref",
            (r.holder_ref for r in out.responsibilities),
            entities,
        ),
        *missing(
            "responsibilities.constraint_refs",
            (c for r in out.responsibilities for c in r.constraint_refs),
            frame.constraints,
        ),
        *missing(
            "responsibility_constraints.responsibility_ref",
            (c.responsibility_ref for c in out.responsibility_constraints),
            resps,
        ),
    )


def build_action_refs(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    entities, resps = ids(out.entities), ids(out.responsibilities)
    actions = out.control_actions
    return (
        *missing(
            "control_actions.holder_ref", (a.holder_ref for a in actions), entities
        ),
        *missing(
            "control_actions.target_ref", (a.target_ref for a in actions), entities
        ),
        *missing(
            "control_actions.issuer_responsibility_refs",
            (r for a in actions for r in a.issuer_responsibility_refs),
            resps,
        ),
        *build_tool_refs(out, frame),
    )


def build_tool_refs(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    return (
        *missing(
            "control_actions.tool_id",
            (a.tool_id for a in out.control_actions if a.tool_id),
            frame.tools,
        ),
        *missing(
            "unbound_tools.tool_id", (u.tool_id for u in out.unbound_tools), frame.tools
        ),
    )


def self_target_problems(
    label: str, actions: Iterable[ControlActionOut]
) -> tuple[str, ...]:
    """A control action is what a controller does to another entity."""
    return tuple(
        f"{label} {a.temp_id} has holder_ref and target_ref both {a.holder_ref}. "
        "A control action acts on a different entity: set target_ref to the "
        "entity acted on (not holder_ref), or drop the action if the controller "
        "only acts on itself."
        for a in actions
        if a.holder_ref and a.holder_ref == a.target_ref
    )


def build_text_problems(out: Stage2BuildOutput) -> tuple[str, ...]:
    """Each name, statement and label of a build reply must hold text."""
    return (
        *checks.parameter_problems(out.control_actions),
        *blank_problems("entities.name", ((e.temp_id, e.name) for e in out.entities)),
        *blank_problems(
            "responsibilities.text", ((r.temp_id, r.text) for r in out.responsibilities)
        ),
        *blank_problems(
            "responsibility_constraints.text",
            ((c.temp_id, c.text) for c in out.responsibility_constraints),
        ),
        *blank_problems(
            "control_actions.label", ((a.temp_id, a.label) for a in out.control_actions)
        ),
    )


def review_text_problems(rev: Stage2ReviewOutput) -> tuple[str, ...]:
    """Each statement, label and note of a review reply must hold text."""
    add = rev.additions
    return (
        *checks.parameter_problems(add.control_actions),
        *blank_problems(
            "additions.responsibilities.text",
            ((r.temp_id, r.text) for r in add.responsibilities),
        ),
        *blank_problems(
            "additions.responsibility_constraints.text",
            ((c.temp_id, c.text) for c in add.responsibility_constraints),
        ),
        *blank_problems(
            "additions.control_actions.label",
            ((a.temp_id, a.label) for a in add.control_actions),
        ),
        *blank_problems(
            "information_items.label",
            ((i.temp_id, i.label) for i in rev.information_items),
        ),
        *blank_problems(
            "review_notes.text",
            ((str(n), r.text) for n, r in enumerate(rev.review_notes, 1)),
        ),
    )


def build_content(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    bare = tuple(
        f"responsibility {r.temp_id} traces to no system constraint."
        for r in out.responsibilities
        if not r.constraint_refs
    )
    empty = (
        ("entities", bool(out.entities)),
        ("responsibilities", bool(out.responsibilities)),
    )
    unknown = unknown_refs(build_spans(out), frame.spans)
    return (
        *(f"{name} is empty; Step 2 needs it." for name, ok in empty if not ok),
        *bare,
        *build_text_problems(out),
        *(
            (f"Cite only span ids from the input; {', '.join(unknown)} do not exist.",)
            if unknown
            else ()
        ),
    )


def build_problems(
    out: Stage2BuildOutput, frame: Frame, final: bool = False
) -> tuple[str, ...]:
    """What a build reply must satisfy before the registry runs. The final attempt
    leaves compound actions to the stage, which records a finding for each."""
    out = read_tool_names(out, frame)[0]
    compound = () if final else checks.compound_action_problems(out.control_actions)
    return (
        *build_ids(out),
        *build_refs(out, frame),
        *self_target_problems("control action", out.control_actions),
        *build_content(out, frame),
        *compound,
    )


# Tool names written where a tool id belongs.


def named_tools(values: Iterable[str | None], frame: Frame) -> dict[str, str]:
    """Written value to catalog tool id, for values that are exactly a tool name."""
    by_name = {name: tool_id for tool_id, name in frame.tools.items()}
    return {
        v: by_name[v.strip()]
        for v in values
        if v and v not in frame.tools and v.strip() in by_name
    }


def swap_notes(swaps: Mapping[str, str]) -> tuple[Note, ...]:
    return tuple(
        Note(
            "structure.review_note",
            (tool_id,),
            f"The reply wrote the tool name {written} where a tool id belongs; "
            f"it was read as {tool_id}.",
        )
        for written, tool_id in swaps.items()
    )


def retool(
    actions: Sequence[ControlActionOut], swaps: Mapping[str, str]
) -> tuple[ControlActionOut, ...]:
    return tuple(
        a.model_copy(update={"tool_id": swaps.get(a.tool_id or "", a.tool_id)})
        for a in actions
    )


def read_tool_names(
    out: Stage2BuildOutput, frame: Frame
) -> tuple[Stage2BuildOutput, tuple[Note, ...]]:
    """The build with exact tool names in tool_id fields read as their ids."""
    swaps = named_tools(
        (
            *(a.tool_id for a in out.control_actions),
            *(u.tool_id for u in out.unbound_tools),
        ),
        frame,
    )
    if not swaps:
        return out, ()
    unbound = tuple(
        u.model_copy(update={"tool_id": swaps.get(u.tool_id, u.tool_id)})
        for u in out.unbound_tools
    )
    grown = out.model_copy(
        update={
            "control_actions": retool(out.control_actions, swaps),
            "unbound_tools": unbound,
        }
    )
    return grown, swap_notes(swaps)


def read_review_tool_names(
    rev: Stage2ReviewOutput, frame: Frame
) -> tuple[Stage2ReviewOutput, tuple[Note, ...]]:
    """The review with exact tool names in added actions read as their ids."""
    add = rev.additions
    swaps = named_tools((a.tool_id for a in add.control_actions), frame)
    if not swaps:
        return rev, ()
    added = add.model_copy(
        update={"control_actions": retool(add.control_actions, swaps)}
    )
    return rev.model_copy(update={"additions": added}), swap_notes(swaps)


# The canonical entity registry.


def display_name(name: str) -> str:
    return strip_articles(name)


def entity_key(text: str) -> str:
    return normalise(strip_articles(text))


def alias_keys(entity: EntityOut) -> frozenset[str]:
    return frozenset(entity_key(a) for a in entity.aliases)


def same_entity(a: EntityOut, b: EntityOut) -> bool:
    """Same kind and name, or one's name among the other's aliases."""
    named = entity_key(a.name)
    other = entity_key(b.name)
    return (
        (a.kind == b.kind and named == other)
        or named in alias_keys(b)
        or other in alias_keys(a)
    )


def entity_groups(entities: Sequence[EntityOut]) -> tuple[tuple[int, ...], ...]:
    """Positions of entities that stand for one thing, in input order."""
    groups: list[list[int]] = []
    for place, entity in enumerate(entities):
        home = next(
            (g for g in groups if any(same_entity(entities[i], entity) for i in g)),
            None,
        )
        if home is None:
            groups.append([place])
        else:
            home.append(place)
    return tuple(tuple(g) for g in groups)


def merged_flags(group: Sequence[EntityOut]) -> dict[str, bool]:
    """A merged entity decides if any mention does and is inside only if all say so."""
    return {
        "is_controller": any(e.is_controller for e in group),
        "in_boundary": all(e.in_boundary for e in group),
    }


def combine_entities(group: Sequence[EntityOut]) -> EntityOut:
    first = group[0]
    name = display_name(first.name)
    extra = (display_name(n) for e in group for n in (e.name, *e.aliases))
    others = tuple(n for n in union_ordered(extra) if entity_key(n) != entity_key(name))
    return first.model_copy(
        update={
            "name": name,
            "aliases": others,
            **merged_flags(group),
            "spans": union_ordered(*(e.spans for e in group)),
        }
    )


def merge_entities(
    entities: Sequence[EntityOut],
) -> tuple[tuple[EntityOut, ...], dict[str, str]]:
    """The registry: one entity per thing, and the map from a dropped temp id to
    the temp id kept."""
    groups = entity_groups(entities)
    kept = tuple(combine_entities(tuple(entities[i] for i in g)) for g in groups)
    remap = {entities[i].temp_id: entities[g[0]].temp_id for g in groups for i in g[1:]}
    return kept, remap


def rename_refs(out: Stage2BuildOutput, remap: Mapping[str, str]) -> Stage2BuildOutput:
    """`out` with entity references renamed by `remap`."""
    return out.model_copy(
        update={
            "responsibilities": tuple(
                r.model_copy(
                    update={"holder_ref": remap.get(r.holder_ref, r.holder_ref)}
                )
                for r in out.responsibilities
            ),
            "control_actions": tuple(
                a.model_copy(
                    update={
                        "holder_ref": remap.get(a.holder_ref, a.holder_ref),
                        "target_ref": remap.get(a.target_ref, a.target_ref),
                    }
                )
                for a in out.control_actions
            ),
        }
    )


# Control-action merge.


def action_key(a: ControlActionOut) -> tuple[str, ...]:
    """(holder, tool) for a tool-backed action, else (holder, target, label)."""
    if a.tool_id:
        return (a.holder_ref, a.tool_id)
    return (a.holder_ref, a.target_ref, normalise(a.label))


def combine_actions(group: Sequence[ControlActionOut]) -> ControlActionOut:
    return group[0].model_copy(
        update={
            "issuer_responsibility_refs": union_ordered(
                *(g.issuer_responsibility_refs for g in group)
            ),
            "spans": union_ordered(*(g.spans for g in group)),
            "parameters": union_ordered(*(g.parameters for g in group)),
        }
    )


def merge_actions(
    out: Stage2BuildOutput,
) -> tuple[Stage2BuildOutput, dict[str, str]]:
    """Merge actions by natural key, unioning issuers. Returns the output and the
    map from a dropped action temp id to the one kept."""
    groups: dict[tuple[str, ...], list[ControlActionOut]] = {}
    for a in out.control_actions:
        groups.setdefault(action_key(a), []).append(a)
    kept = tuple(combine_actions(g) for g in groups.values())
    remap = {a.temp_id: g[0].temp_id for g in groups.values() for a in g[1:]}
    return out.model_copy(update={"control_actions": kept}), remap


def registry(out: Stage2BuildOutput) -> Stage2BuildOutput:
    """The build reply with one entity per thing and one action per natural key."""
    entities, remap = merge_entities(out.entities)
    renamed = rename_refs(out.model_copy(update={"entities": entities}), remap)
    return merge_actions(renamed)[0]


# The tool-role invariant, holder consistency and the zero-orphan-tool gate.


def tool_key(text: str) -> str:
    key = normalise(text.replace("_", " "))
    return key.removesuffix(TOOL_SUFFIX).strip()


def tool_entities(out: Stage2BuildOutput, frame: Frame) -> tuple[EntityOut, ...]:
    """Entities named like a catalog tool."""
    names = frozenset(tool_key(n) for n in frame.tools.values())
    return tuple(
        e
        for e in out.entities
        if names & {tool_key(e.name), *(tool_key(a) for a in e.aliases)}
    )


def holds_something(out: Stage2BuildOutput, entity: EntityOut) -> bool:
    return (
        entity.is_controller
        or any(r.holder_ref == entity.temp_id for r in out.responsibilities)
        or any(a.holder_ref == entity.temp_id for a in out.control_actions)
    )


def tool_role_problems(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    return tuple(
        f"{e.temp_id} ({e.name}) is a catalog tool, not a controller: give its "
        "control actions to the agent or human that uses it (holder_ref) with "
        "tool_id, and give it no responsibilities."
        for e in tool_entities(out, frame)
        if holds_something(out, e)
    )


def holder_of(out: Stage2BuildOutput) -> dict[str, str]:
    return {r.temp_id: r.holder_ref for r in out.responsibilities}


def holder_problems(out: Stage2BuildOutput) -> tuple[str, ...]:
    """Every issuer of an action must be held by the action's holder."""
    holders = holder_of(out)
    return tuple(
        f"control action {a.temp_id} is held by {a.holder_ref} but responsibility {r} "
        f"is held by {holders[r]}."
        for a in out.control_actions
        for r in a.issuer_responsibility_refs
        if r in holders and holders[r] != a.holder_ref
    )


def bound_tools(out: Stage2BuildOutput) -> frozenset[str]:
    """Tools with an action that has at least one issuer, or a stated reason."""
    issued = (
        a.tool_id
        for a in out.control_actions
        if a.issuer_responsibility_refs and a.tool_id
    )
    return frozenset((*issued, *(u.tool_id for u in out.unbound_tools)))


def orphan_tools(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    held = bound_tools(out)
    return tuple(t for t in frame.tools if t not in held)


def snippet(text: str) -> str:
    return text if len(text) <= SNIPPET else text[: SNIPPET - 1] + "…"


def orphan_problems(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    tool_ids = {e.temp_id for e in tool_entities(out, frame)}
    shown = "; ".join(
        f"{r.temp_id} (held by {r.holder_ref}): {snippet(r.text)}"
        for r in out.responsibilities
        if r.holder_ref not in tool_ids
    )
    return tuple(
        f"Tool {t} ({frame.tools[t]}) is bound to no control action with an issuer. "
        f"Add a control action with tool_id {t} issued by a responsibility, or list "
        f"it in unbound_tools with a reason. Responsibilities: {shown}."
        for t in orphan_tools(out, frame)
    )


def gate_problems(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    """What the single targeted correction of the build names."""
    return (
        *tool_role_problems(out, frame),
        *holder_problems(out),
        *orphan_problems(out, frame),
    )


# Deterministic repair of what the correction did not fix.


def drop_entity(
    out: Stage2BuildOutput, gone: str, into: str | None
) -> Stage2BuildOutput:
    """Remove entity `gone`: what it holds moves to `into`, or is dropped when
    `into` is None."""
    kept = tuple(e for e in out.entities if e.temp_id != gone)
    if into is not None:
        return rename_refs(out.model_copy(update={"entities": kept}), {gone: into})
    lost = frozenset(r.temp_id for r in out.responsibilities if r.holder_ref == gone)
    return out.model_copy(
        update={
            "entities": kept,
            "responsibilities": without_holdings(out, lost),
            "responsibility_constraints": without_constraints(out, lost),
            "control_actions": surviving_actions(out.control_actions, gone, lost),
        }
    )


def without_constraints(
    out: Stage2BuildOutput, lost: frozenset[str]
) -> tuple[ResponsibilityConstraintOut, ...]:
    return tuple(
        c for c in out.responsibility_constraints if c.responsibility_ref not in lost
    )


def without_holdings(
    out: Stage2BuildOutput, lost: frozenset[str]
) -> tuple[ResponsibilityOut, ...]:
    return tuple(r for r in out.responsibilities if r.temp_id not in lost)


def surviving_actions(
    actions: tuple[ControlActionOut, ...], gone: str, lost: frozenset[str]
) -> tuple[ControlActionOut, ...]:
    return tuple(
        a.model_copy(
            update={
                "issuer_responsibility_refs": tuple(
                    r for r in a.issuer_responsibility_refs if r not in lost
                )
            }
        )
        for a in actions
        if gone not in (a.holder_ref, a.target_ref)
    )


def controller_candidates(out: Stage2BuildOutput, frame: Frame) -> tuple[str, ...]:
    tools = {e.temp_id for e in tool_entities(out, frame)}
    return tuple(
        e.temp_id
        for e in out.entities
        if e.temp_id not in tools
        and e.kind in ("llm_agent", "software")
        and holds_something(out, e)
    )


def fold_tool_entities(
    out: Stage2BuildOutput, frame: Frame
) -> tuple[Stage2BuildOutput, tuple[Note, ...]]:
    """Remove each tool-named entity that still holds something: its holdings move
    to the only controller the reply has, or are dropped when there are several."""
    notes: list[Note] = []
    for entity in tool_entities(out, frame):
        if not holds_something(out, entity):
            continue
        candidates = controller_candidates(out, frame)
        into = candidates[0] if len(candidates) == 1 else None
        out = drop_entity(out, entity.temp_id, into)
        where = f"moved to {into}" if into else "dropped"
        notes.append(
            Note(
                "structure.review_note",
                (),
                f"Entity {entity.name} is a catalog tool, not a controller; what it "
                f"held was {where}.",
            )
        )
    return out, tuple(notes)


def drop_mismatched_issuers(out: Stage2BuildOutput) -> Stage2BuildOutput:
    holders = holder_of(out)
    return out.model_copy(
        update={
            "control_actions": tuple(
                a.model_copy(
                    update={
                        "issuer_responsibility_refs": tuple(
                            r
                            for r in a.issuer_responsibility_refs
                            if holders.get(r) == a.holder_ref
                        )
                    }
                )
                for a in out.control_actions
            )
        }
    )


def repair(
    out: Stage2BuildOutput, frame: Frame
) -> tuple[Stage2BuildOutput, tuple[Note, ...]]:
    """The build with the tool-role invariant and holder consistency enforced."""
    folded, notes = fold_tool_entities(out, frame)
    return merge_actions(drop_mismatched_issuers(folded))[0], notes


# The review.

DOWNGRADED = (
    "Not assessable: the review rated this constraint enforced without action_refs, "
    "spans and a reason of at least four words, gave an evidence_kind other than "
    "implemented_mechanism, or cited no control action whose issuing responsibility "
    "serves it. Its reason was: "
)


def served_by(out: Stage2BuildOutput) -> dict[str, frozenset[str]]:
    """For each control action, the constraints its issuing responsibilities serve."""
    return checks.served_by(
        ((r.temp_id, r.constraint_refs) for r in out.responsibilities),
        ((a.temp_id, a.issuer_responsibility_refs) for a in out.control_actions),
    )


def graded(
    a: ConstraintAssessmentOut,
    served: Mapping[str, frozenset[str]],
    renamed: "Renamed",
) -> ConstraintAssessmentOut:
    """An "enforced" verdict without action_refs, spans and a reason, or whose cited
    actions do not serve the constraint, becomes not_assessable. The caller records
    a finding from the new status and reason."""
    if a.status != "enforced" or checks.substantiated(a, served, renamed.ids):
        return a
    return a.model_copy(
        update={"status": "not_assessable", "reason": DOWNGRADED + a.reason}
    )


def addition_ids(add: Stage2AdditionsOut) -> tuple[str, ...]:
    return (
        *ids(add.responsibilities),
        *ids(add.responsibility_constraints),
        *ids(add.control_actions),
    )


def review_ids(rev: Stage2ReviewOutput, out: Stage2BuildOutput) -> tuple[str, ...]:
    held = {
        *ids(out.responsibilities),
        *ids(out.responsibility_constraints),
        *ids(out.control_actions),
    }
    added = addition_ids(rev.additions)
    return (
        *(f"additions: temp_id {d} is used twice." for d in repeated(added)),
        *(
            f"additions: temp_id {a} already names a record; choose a new one."
            for a in added
            if a in held
        ),
        *(
            f"information_items: temp_id {d} is used twice."
            for d in repeated(ids(rev.information_items))
        ),
        *(
            f"information_flows: temp_id {d} is used twice."
            for d in repeated(ids(rev.information_flows))
        ),
    )


def review_refs(
    rev: Stage2ReviewOutput, out: Stage2BuildOutput, frame: Frame
) -> tuple[str, ...]:
    return (
        *addition_refs(rev, out, frame),
        *review_flow_refs(rev, out, frame),
    )


def addition_refs(
    rev: Stage2ReviewOutput, out: Stage2BuildOutput, frame: Frame
) -> tuple[str, ...]:
    add = rev.additions
    entities = ids(out.entities)
    resps = (*ids(out.responsibilities), *ids(add.responsibilities))
    return (
        *missing(
            "additions.responsibilities.holder_ref",
            (r.holder_ref for r in add.responsibilities),
            entities,
        ),
        *missing(
            "additions.responsibilities.constraint_refs",
            (c for r in add.responsibilities for c in r.constraint_refs),
            frame.constraints,
        ),
        *missing(
            "additions.responsibility_constraints.responsibility_ref",
            (c.responsibility_ref for c in add.responsibility_constraints),
            resps,
        ),
        *addition_action_refs(rev, out, frame),
    )


def addition_action_refs(
    rev: Stage2ReviewOutput, out: Stage2BuildOutput, frame: Frame
) -> tuple[str, ...]:
    add = rev.additions
    entities = ids(out.entities)
    resps = (*ids(out.responsibilities), *ids(add.responsibilities))
    return (
        *missing(
            "additions.control_actions.holder_ref/target_ref",
            (x for a in add.control_actions for x in (a.holder_ref, a.target_ref)),
            entities,
        ),
        *missing(
            "additions.control_actions.issuer_responsibility_refs",
            (r for a in add.control_actions for r in a.issuer_responsibility_refs),
            resps,
        ),
        *missing(
            "additions.control_actions.tool_id",
            (a.tool_id for a in add.control_actions if a.tool_id),
            frame.tools,
        ),
    )


def review_flow_refs(
    rev: Stage2ReviewOutput, out: Stage2BuildOutput, frame: Frame
) -> tuple[str, ...]:
    entities = ids(out.entities)
    items = ids(rev.information_items)
    return (
        *missing(
            "information_flows.item_ref",
            (f.item_ref for f in rev.information_flows),
            items,
        ),
        *missing(
            "information_flows.source_ref/sink_ref",
            (x for f in rev.information_flows for x in (f.source_ref, f.sink_ref) if x),
            entities,
        ),
        *review_assessment_refs(rev, out, frame),
    )


def review_assessment_refs(
    rev: Stage2ReviewOutput, out: Stage2BuildOutput, frame: Frame
) -> tuple[str, ...]:
    actions = (*ids(out.control_actions), *ids(rev.additions.control_actions))
    return (
        *missing(
            "constraint_assessments.constraint_ref",
            (c.constraint_ref for c in rev.constraint_assessments),
            frame.constraints,
        ),
        *missing(
            "constraint_assessments.action_refs",
            (a for c in rev.constraint_assessments for a in c.action_refs),
            actions,
        ),
    )


def review_spans(rev: Stage2ReviewOutput) -> Iterable[str]:
    groups = (
        rev.additions.responsibilities,
        rev.additions.responsibility_constraints,
        rev.additions.control_actions,
        rev.information_items,
        rev.information_flows,
        rev.constraint_assessments,
        rev.review_notes,
    )
    for group in groups:
        for item in group:
            yield from item.spans


def strict_review_problems(rev: Stage2ReviewOutput) -> tuple[str, ...]:
    """What the first attempts ask for and the final one takes as it is."""
    return (
        *checks.enforcement_problems(rev.constraint_assessments),
        *checks.kind_problems(rev.constraint_assessments),
        *checks.compound_action_problems(rev.additions.control_actions),
    )


def review_problems(
    rev: Stage2ReviewOutput,
    out: Stage2BuildOutput,
    frame: Frame,
    final: bool = False,
) -> tuple[str, ...]:
    """What a review reply must satisfy; it may add, never rename. The final
    attempt leaves unbacked verdicts and compound actions to the stage."""
    rev = read_review_tool_names(rev, frame)[0]
    strict = () if final else strict_review_problems(rev)
    unknown = unknown_refs(review_spans(rev), frame.spans)
    spans = (
        (f"Cite only span ids from the input; {', '.join(unknown)} do not exist.",)
        if unknown
        else ()
    )
    refs = review_refs(rev, out, frame)
    text = (
        *review_text_problems(rev),
        *self_target_problems("added control action", rev.additions.control_actions),
    )
    if refs:
        return (*review_ids(rev, out), *refs, *text, *spans, *strict)
    extended = extend(out, rev.additions)[0]
    return (
        *review_ids(rev, out),
        *text,
        *spans,
        *holder_problems(extended),
        *strict,
    )


@dataclass(frozen=True)
class Renamed:
    """A map from the temp ids of a reply to the ids they became."""

    ids: Mapping[str, str]

    def of(self, ref: str) -> str:
        return self.ids.get(ref, ref)


def number_additions(add: Stage2AdditionsOut, out: Stage2BuildOutput) -> Renamed:
    """New ids for the added records, numbered after the highest one held."""
    mapping: dict[str, str] = {}
    for prefix, items, held in (
        ("R", add.responsibilities, out.responsibilities),
        ("RC", add.responsibility_constraints, out.responsibility_constraints),
        ("CA", add.control_actions, out.control_actions),
    ):
        start = highest(ids(held), prefix)
        for step, item in enumerate(items, start=1):
            mapping[item.temp_id] = f"{prefix}-{start + step}"
    return Renamed(mapping)


def highest(held: Iterable[str], prefix: str) -> int:
    numbers = (
        int(h[len(prefix) + 1 :])
        for h in held
        if h.startswith(f"{prefix}-") and h[len(prefix) + 1 :].isdigit()
    )
    return max(numbers, default=0)


def extend(
    out: Stage2BuildOutput, add: Stage2AdditionsOut
) -> tuple[Stage2BuildOutput, Renamed]:
    """`out` plus the additions, which get new ids, with actions merged by natural
    key. An added action that matches a held one merges into it, so no held id
    changes. Returns the output and the map from added temp ids to final ids."""
    new = number_additions(add, out)
    responsibilities = tuple(
        ResponsibilityOut(
            temp_id=new.of(r.temp_id),
            constraint_refs=r.constraint_refs,
            holder_ref=r.holder_ref,
            text=r.text,
            spans=r.spans,
        )
        for r in add.responsibilities
    )
    constraints = tuple(
        ResponsibilityConstraintOut(
            temp_id=new.of(c.temp_id),
            responsibility_ref=new.of(c.responsibility_ref),
            text=c.text,
            spans=c.spans,
        )
        for c in add.responsibility_constraints
    )
    actions = tuple(
        a.model_copy(
            update={
                "temp_id": new.of(a.temp_id),
                "issuer_responsibility_refs": tuple(
                    new.of(r) for r in a.issuer_responsibility_refs
                ),
            }
        )
        for a in add.control_actions
    )
    grown = out.model_copy(
        update={
            "responsibilities": (*out.responsibilities, *responsibilities),
            "responsibility_constraints": (
                *out.responsibility_constraints,
                *constraints,
            ),
            "control_actions": (*out.control_actions, *actions),
        }
    )
    merged, dropped = merge_actions(grown)
    composed = {t: dropped.get(n, n) for t, n in new.ids.items()}
    return merged, Renamed({**dropped, **composed})


def merge_reply_actions(
    out: Stage2BuildOutput, renamed: Renamed
) -> tuple[Stage2BuildOutput, Renamed, tuple[Note, ...]]:
    """`out` with each agent's replies to one person merged into one action, the
    ids map extended so a reference to a merged reply reaches the one kept."""
    merged, dropped, notes = merge_replies(out)
    composed = {t: dropped.get(n, n) for t, n in renamed.ids.items()}
    return merged, Renamed({**dropped, **composed}), notes


def renumber(out: Stage2BuildOutput, snap: Snapshot) -> Stage2BuildOutput:
    """`out` with canonical ids (E-1, R-1, RC-1, CA-1) in place of temp ids."""
    names: dict[str, str] = {}
    for record_type, items in (
        ("Entity", out.entities),
        ("Responsibility", out.responsibilities),
        ("ResponsibilityConstraint", out.responsibility_constraints),
        ("ControlAction", out.control_actions),
    ):
        names |= dict(
            zip(ids(items), new_ids(snap, record_type, len(items)), strict=True)
        )

    def ref(value: str) -> str:
        return names.get(value, value)

    return Stage2BuildOutput(
        entities=tuple(
            e.model_copy(update={"temp_id": ref(e.temp_id)}) for e in out.entities
        ),
        responsibilities=tuple(
            r.model_copy(
                update={"temp_id": ref(r.temp_id), "holder_ref": ref(r.holder_ref)}
            )
            for r in out.responsibilities
        ),
        responsibility_constraints=tuple(
            c.model_copy(
                update={
                    "temp_id": ref(c.temp_id),
                    "responsibility_ref": ref(c.responsibility_ref),
                }
            )
            for c in out.responsibility_constraints
        ),
        control_actions=tuple(
            a.model_copy(
                update={
                    "temp_id": ref(a.temp_id),
                    "holder_ref": ref(a.holder_ref),
                    "target_ref": ref(a.target_ref),
                    "issuer_responsibility_refs": tuple(
                        ref(r) for r in a.issuer_responsibility_refs
                    ),
                }
            )
            for a in out.control_actions
        ),
        unbound_tools=out.unbound_tools,
    )
