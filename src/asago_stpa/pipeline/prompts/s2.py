"""Stage 2 prompts: build the control structure, correct it once, review it once."""

from collections.abc import Mapping, Sequence
from itertools import groupby

from asago_stpa.logic.scoping import Proposal, holders_of, recipients_of
from asago_stpa.model.base import Placeholder
from asago_stpa.model.purpose import SystemConstraint
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.prompts.common import render_spans, render_tools
from asago_stpa.pipeline.prompts.render import render
from asago_stpa.pipeline.schemas.s2 import EntityOut, Stage2BuildOutput
from asago_stpa.vocabulary.load import AgentTestItem, load_agent_test

BUILD_SYSTEM = render("s2_build_system.j2")
REVIEW_SYSTEM = render("s2_review_system.j2")


def _items(label: str, items: Sequence[AgentTestItem]) -> str:
    lines = "\n".join(f"  - {i.name}: {i.description}" for i in items)
    return f"- {label}:\n{lines}"


def render_agent_test() -> str:
    """The fixed agent-test vocabulary as the scope call reads it."""
    v = load_agent_test()
    return "\n".join(
        (
            _items("play (what a test supplies)", v.play),
            _items("set up, state", v.set_up.state),
            _items("set up, faults of a tool or path", v.set_up.faults),
            _items("observe (what a test watches directly)", v.observe),
            f"- {v.access_note}",
        )
    )


SCOPE_SYSTEM = render("s2_scope_system.j2", vocabulary=render_agent_test())


def scope_head(snap: Snapshot) -> str:
    if not snap.scopes:
        return ""
    scope = snap.scopes[0]
    return f"Purpose: {scope.purpose}\nSystem: {scope.system}"


def render_purpose(snap: Snapshot, linked: bool = True) -> str:
    """The frozen stage 1 records a structure call reads. A system constraint shows
    the conditions of the vulnerabilities it answers (unless the caller lists them
    apart); only its id can be cited."""
    parts = (
        scope_head(snap),
        "Losses:\n" + "\n".join(f"- {x.statement}" for x in snap.losses),
        "System constraints:\n" + constraint_lines(snap, linked),
        "System functions:\n"
        + "\n".join(f"- {f.statement}" for f in snap.system_functions),
    )
    return "\n\n".join(p for p in parts if p)


def constraint_lines(snap: Snapshot, linked: bool) -> str:
    if linked:
        conditions = {v.id: v.condition for v in snap.vulnerabilities}
        return constraint_block(snap.system_constraints, conditions)
    return "\n".join(
        f"{c.id} ({c.form}): {c.statement}" for c in snap.system_constraints
    )


def constraint_block(
    constraints: Sequence[SystemConstraint], conditions: Mapping[str, str]
) -> str:
    """One line per constraint. Neighbours that answer the same vulnerabilities (a
    preventive and a mitigative constraint) show the conditions once, after both."""
    groups = [list(g) for _, g in groupby(constraints, key=lambda c: c.vulnerabilities)]
    return "\n".join(constraint_group(g, conditions) for g in groups)


def constraint_group(
    group: Sequence[SystemConstraint], conditions: Mapping[str, str]
) -> str:
    addressed = "; ".join(conditions.get(v, v) for v in group[0].vulnerabilities)
    lines = [f"{c.id} ({c.form}): {c.statement}" for c in group]
    if not addressed:
        return "\n".join(lines)
    if len(group) == 1:
        return f"{lines[0]} [addresses: {addressed}]"
    return "\n".join(lines) + f"\n  [both address: {addressed}]"


def build_user(snap: Snapshot) -> str:
    return render(
        "s2_build_user.j2",
        purpose=render_purpose(snap),
        spans=render_spans(snap),
        tools=render_tools(snap),
    )


def fix_user(base: str, previous: str, problems: Sequence[str]) -> str:
    """The one targeted correction: the original ask, the reply, the problems."""
    listed = "\n".join(f"- {p}" for p in problems)
    return render("s2_fix_user.j2", base=base, previous=previous, listed=listed)


def entity_line(e: EntityOut) -> str:
    also = f" (also: {', '.join(e.aliases)})" if e.aliases else ""
    return f"{e.temp_id} [{e.kind}] {e.name}{also}"


def render_structure(out: Stage2BuildOutput) -> str:
    """The numbered structure the review reads."""
    entities = "\n".join(entity_line(e) for e in out.entities)
    return (
        f"Entities:\n{entities}\n\nResponsibilities:\n{responsibility_lines(out)}\n\n"
        f"Control actions:\n{action_lines(out)}\n\n"
        f"Tools left unbound:\n{unbound_lines(out)}"
    )


def responsibility_lines(out: Stage2BuildOutput) -> str:
    return "\n".join(
        f"{r.temp_id} (holder {r.holder_ref}, serves "
        f"{', '.join(r.constraint_refs)}): {r.text}"
        for r in out.responsibilities
    )


def action_lines(out: Stage2BuildOutput) -> str:
    return "\n".join(
        f"{a.temp_id}: {a.holder_ref} -> {a.target_ref}, "
        f"{a.tool_id or 'no tool'}, {a.label}; "
        f"issued by {', '.join(a.issuer_responsibility_refs) or 'nobody'}"
        for a in out.control_actions
    )


def unbound_lines(out: Stage2BuildOutput) -> str:
    return "\n".join(f"{u.tool_id}: {u.reason}" for u in out.unbound_tools) or "none"


def render_links(snap: Snapshot) -> str:
    """One labelled line per constraint with the conditions of its vulnerabilities."""
    conditions = {v.id: v.condition for v in snap.vulnerabilities}
    lines = (
        f"{c.id}: " + "; ".join(conditions.get(v, v) for v in c.vulnerabilities)
        for c in snap.system_constraints
        if c.vulnerabilities
    )
    return "\n".join(lines) or "none"


def review_user(snap: Snapshot, out: Stage2BuildOutput) -> str:
    return render(
        "s2_review_user.j2",
        purpose=render_purpose(snap, linked=False),
        links=render_links(snap),
        structure=render_structure(out),
        spans=render_spans(snap),
        tools=render_tools(snap),
    )


def scope_entity_lines(snap: Snapshot, proposed: Sequence[Proposal]) -> str:
    named = {e.id: e for e in snap.entities}
    return "\n".join(
        f"{p.id} [{named[p.id].kind}] {named[p.id].name}: proposed {p.scope} "
        f"({p.reason})"
        for p in proposed
    )


def scope_responsibility_lines(snap: Snapshot) -> str:
    holder = {a.responsibility: a.holder for a in snap.allocations}
    return "\n".join(
        f"{r.id} (holder {holder.get(r.id, 'nobody')}): {r.statement}"
        for r in snap.responsibilities
    )


def scope_action_lines(snap: Snapshot, proposed: Sequence[Proposal]) -> str:
    by_id = {a.id: a for a in snap.control_actions}
    lines = []
    for p in proposed:
        action = by_id[p.id]
        holders = ", ".join(sorted(holders_of(snap, action))) or "nobody"
        targets = ", ".join(sorted(recipients_of(snap, action.id))) or "no one"
        lines.append(
            f"{p.id}: {holders} -> {targets}, {action.label}; proposed {p.scope} "
            f"({p.reason})"
        )
    return "\n".join(lines)


def scope_probe_lines(snap: Snapshot, proposed: Sequence[Proposal]) -> str:
    """The ids the rules proposed outside the scope, each with its label."""
    label = {a.id: a.label for a in snap.control_actions}
    return (
        "\n".join(
            f"{p.id}: {label[p.id]}" for p in proposed if p.scope == "outside_scope"
        )
        or "none"
    )


def scope_flow_lines(snap: Snapshot) -> str:
    items = {i.id: i.label for i in snap.information_items}
    lines = (
        f"{f.id}: {items.get(f.item, f.item)}, "
        f"{'unknown source' if isinstance(f.source, Placeholder) else f.source}"
        f" -> {f.sink}"
        for f in snap.information_flows
    )
    return "\n".join(lines) or "none"


def scope_user(
    snap: Snapshot, entities: Sequence[Proposal], actions: Sequence[Proposal]
) -> str:
    return render(
        "s2_scope_user.j2",
        purpose=render_purpose(snap, linked=False),
        entities=scope_entity_lines(snap, entities),
        responsibilities=scope_responsibility_lines(snap),
        actions=scope_action_lines(snap, actions),
        probed=scope_probe_lines(snap, actions),
        flows=scope_flow_lines(snap),
        spans=render_spans(snap),
    )
