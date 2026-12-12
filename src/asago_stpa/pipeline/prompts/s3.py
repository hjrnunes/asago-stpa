"""Stage 3 prompts: one process model per controller, and the coordination check."""

from asago_stpa.logic.scoping import recipients_of
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import ControlAction
from asago_stpa.pipeline.prompts.common import render_spans
from asago_stpa.pipeline.prompts.render import render
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.validators.s3 import (
    coordination_candidates,
    flows_of,
    responsibilities_of,
)
from asago_stpa.pipeline.validators.s3_structure import domains_of


def _names(snap: Snapshot) -> dict[str, str]:
    return {e.id: e.name for e in snap.entities}


def _who(names: dict[str, str], ref: object, unnamed: str) -> str:
    """The name of the entity `ref` points to, the id of any other record, and
    `unnamed` for a link the sources leave open."""
    return names.get(ref, ref) if isinstance(ref, str) else unnamed


def _holders(snap: Snapshot, responsibility: str) -> str:
    names = _names(snap)
    held = sorted(
        {a.holder for a in snap.allocations if a.responsibility == responsibility}
    )
    return ", ".join(f"{h} {_who(names, h, h)}" for h in held)


def _controller_lines(snap: Snapshot, controller: str) -> str:
    entity = next(e for e in snap.entities if e.id == controller)
    return f"{entity.id} {entity.name} ({entity.kind})"


def _responsibility_lines(snap: Snapshot, controller: str) -> str:
    held = set(responsibilities_of(snap, controller))
    return "\n".join(
        f"{r.id}: {r.statement}" for r in snap.responsibilities if r.id in held
    )


def _action_lines(snap: Snapshot, controller: str) -> str:
    held = set(responsibilities_of(snap, controller))
    return (
        "\n".join(
            f"{a.id}: {a.label} (issued under {', '.join(a.issuers)})"
            for a in snap.control_actions
            if held & set(a.issuers)
        )
        or "No control action is issued by this controller."
    )


def _flow_lines(snap: Snapshot, controller: str) -> str:
    wanted = set(flows_of(snap, controller))
    items = {i.id: i.label for i in snap.information_items}
    names = _names(snap)
    return (
        "\n".join(
            f"{f.id}: {items.get(f.item, f.item)} from "
            f"{_who(names, f.source, 'an unnamed source')} to "
            f"{_who(names, f.sink, 'an unnamed sink')}"
            for f in snap.information_flows
            if f.id in wanted
        )
        or "No information flow reaches this controller."
    )


def _environment_lines(snap: Snapshot, controller: str) -> str:
    """The actions of other entities that act on the controller or set what it
    reads, as the scope step recorded them."""
    held = {a.action: a.scope for a in snap.action_scopes}
    effect = {
        "environment_control": "changes the controller's mode or gate",
        "environment_state": "sets state the controller reads",
    }
    return (
        "\n".join(
            f"{a.id}: {a.label} (by {_issuers(snap, a)}; {effect[held[a.id]]})"
            for a in snap.control_actions
            if held.get(a.id) in effect
            and (
                held[a.id] == "environment_state"
                or controller in recipients_of(snap, a.id)
            )
        )
        or "No other entity acts on this controller or sets what it reads."
    )


def _issuers(snap: Snapshot, action: ControlAction) -> str:
    return (
        "; ".join(sorted({_holders(snap, r) for r in action.issuers})) or "no one named"
    )


def _hazard_lines(snap: Snapshot) -> str:
    return "\n".join(f"{v.id}: {v.condition}" for v in snap.vulnerabilities)


def process_model_prompt(
    snap: Snapshot, controller: str, limits: Limits
) -> tuple[str, str]:
    """The system and user prompts of the process-model call for `controller`."""
    system = render("s3_process_model_system.j2", max_variables=limits.max_variables)
    user = render(
        "s3_process_model_user.j2",
        controller=_controller_lines(snap, controller),
        responsibilities=_responsibility_lines(snap, controller),
        actions=_action_lines(snap, controller),
        flows=_flow_lines(snap, controller),
        environment=_environment_lines(snap, controller),
        hazards=_hazard_lines(snap),
        spans=render_spans(snap),
    )
    return system, user


def _variable_lines(snap: Snapshot, controller: str) -> str:
    domains = domains_of(snap, controller)
    names = {v.id: v.name for v in snap.variables}
    return (
        "\n".join(
            f"{var}: {names[var]}; values: {', '.join(values)}"
            for var, values in domains.items()
        )
        or "This controller has no variable with a listed domain."
    )


def _item_lines(snap: Snapshot, controller: str) -> str:
    """The information items that reach `controller`, once each, with where they
    come from."""
    wanted = set(flows_of(snap, controller))
    labels = {i.id: i.label for i in snap.information_items}
    names = _names(snap)
    sources: dict[str, list[str]] = {}
    for f in snap.information_flows:
        if f.id in wanted:
            src = _who(names, f.source, "an unnamed source")
            sources.setdefault(f.item, []).append(src)
    return (
        "\n".join(
            f"{item}: {labels.get(item, item)} (from {', '.join(sorted(set(srcs)))})"
            for item, srcs in sorted(sources.items())
        )
        or "No information item reaches this controller."
    )


def _entity_lines(snap: Snapshot) -> str:
    side = {True: "inside", False: "outside"}
    return "\n".join(
        f"{e.id}: {e.name} ({e.kind}, {side[e.in_boundary]} the boundary)"
        for e in snap.entities
    )


def dynamics_prompt(snap: Snapshot, controller: str) -> tuple[str, str]:
    """The system and user prompts of the dynamics call for `controller`."""
    user = render(
        "s3_dynamics_user.j2",
        controller=_controller_lines(snap, controller),
        variables=_variable_lines(snap, controller),
        actions=_action_lines(snap, controller),
        environment=_environment_lines(snap, controller),
        items=_item_lines(snap, controller),
        entities=_entity_lines(snap),
        spans=render_spans(snap),
    )
    return render("s3_dynamics_system.j2"), user


def _model_lines(snap: Snapshot, controllers: tuple[str, ...]) -> str:
    """Each controller's variables under its name, with the beliefs that
    represent them, so facts of different controllers sit side by side."""
    names = _names(snap)
    blocks = []
    for c in controllers:
        lines = [f"{c} {_who(names, c, c)}:"]
        for v in snap.variables:
            if v.subject == c:
                held = ", ".join(
                    f"{b.id} (under {b.holder})"
                    for b in snap.beliefs
                    if v.id in b.represents
                )
                lines.append(f"{v.id}: {v.name}. Beliefs: {held or 'not stated'}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _allocation_lines(snap: Snapshot) -> str:
    statements = {r.id: r.statement for r in snap.responsibilities}
    names = _names(snap)
    return "\n".join(
        f"{a.responsibility} (held by {a.holder} {_who(names, a.holder, a.holder)}): "
        f"{statements.get(a.responsibility, a.responsibility)}"
        for a in snap.allocations
    )


def _control_flow_lines(snap: Snapshot) -> str:
    actions = {a.id: a for a in snap.control_actions}
    names = _names(snap)
    lines = []
    for f in snap.control_flows:
        action = actions.get(f.action)
        label = action.label if action else f.action
        issuers = ", ".join(
            sorted({_holders(snap, r) for r in (action.issuers if action else ())})
        )
        lines.append(
            f"{f.id}: {f.action} ({label}, issued by {issuers or 'no one named'}) "
            f"-> {f.recipient} {_who(names, f.recipient, 'an unnamed recipient')}"
        )
    return "\n".join(lines)


def _responsibility_candidates(
    snap: Snapshot, found: tuple[tuple[str, tuple[str, ...]], ...]
) -> list[str]:
    statements = {r.id: r.statement for r in snap.responsibilities}
    names = _names(snap)
    return [
        f"{r} (held by {', '.join(f'{h} {_who(names, h, h)}' for h in holders)}): "
        f"{statements.get(r, r)}"
        for r, holders in found
    ]


def _fact_candidates(
    snap: Snapshot, found: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]
) -> list[str]:
    owner = {v.id: v.subject for v in snap.variables}
    names = _names(snap)
    lines = []
    for name, ids, _ in found:
        variables = ", ".join(
            f"{x} ({_who(names, owner[x], 'the system')})" for x in ids
        )
        beliefs = ", ".join(b.id for b in snap.beliefs if set(ids) & set(b.represents))
        lines.append(
            f"{name}: variables {variables}; beliefs {beliefs or 'not stated'}"
        )
    return lines


def _process_candidates(
    snap: Snapshot, found: tuple[tuple[str, tuple[str, ...]], ...]
) -> list[str]:
    names = _names(snap)
    flows = {f.id: f for f in snap.control_flows}
    return [
        f"{c} {_who(names, c, c)}: "
        + "; ".join(
            f"{i} -> {flows[i].recipient} "
            f"{_who(names, flows[i].recipient, 'an unnamed recipient')}"
            for i in ids
        )
        for c, ids in found
    ]


def _candidate_lines(snap: Snapshot, controllers: tuple[str, ...]) -> str:
    """The subjects the coordination call assesses, in groups that name the
    kind of assessment each takes."""
    found = coordination_candidates(snap, controllers)
    groups = (
        ("Shared responsibilities", _responsibility_candidates(snap, found[0])),
        ("Likely shared facts", _fact_candidates(snap, found[1])),
        (
            "Controllers whose actions reach more than one recipient",
            _process_candidates(snap, found[2]),
        ),
    )
    return "\n\n".join(
        f"{title}:\n" + "\n".join(lines) for title, lines in groups if lines
    )


def coordination_prompt(
    snap: Snapshot, controllers: tuple[str, ...]
) -> tuple[str, str]:
    """The system and user prompts of the coordination call."""
    user = render(
        "s3_coordination_user.j2",
        controllers="; ".join(_controller_lines(snap, c) for c in controllers),
        candidates=_candidate_lines(snap, controllers),
        allocations=_allocation_lines(snap),
        models=_model_lines(snap, controllers),
        control_flows=_control_flow_lines(snap),
        spans=render_spans(snap),
    )
    return render("s3_coordination_system.j2"), user
