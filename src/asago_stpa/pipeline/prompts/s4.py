"""Stage 4 prompts: the context selection and the action judgement.

Both prompts state the Handbook step they serve (UCAs, STPA Handbook step 3) and
the rules the validators enforce, so the model rarely needs a correction.
"""

from asago_stpa.logic.scoping import recipients_of
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import ControlAction
from asago_stpa.pipeline.prompts.common import render_spans
from asago_stpa.pipeline.prompts.render import render
from asago_stpa.pipeline.stages.s4_facts import Domains, controller_of
from asago_stpa.pipeline.validators.s4 import expected_types


def _lines(items: tuple[str, ...]) -> str:
    return "\n".join(items) or "none"


def _rules(snap: Snapshot, action: ControlAction) -> str:
    return _lines(
        tuple(
            f"{c.id} ({c.responsibility}): {c.statement}"
            for c in snap.responsibility_constraints
            if c.responsibility in action.issuers
        )
    )


def _supervisory_gates(snap: Snapshot, action: ControlAction) -> str:
    """The actions of other entities that act on the controller of `action` at run
    time (scope `environment_control`), each with the constraints on its issuers."""
    controller = controller_of(snap, action)
    if controller is None:
        return "none"
    scoped = {s.action: s.scope for s in snap.action_scopes}
    gates = tuple(
        a
        for a in snap.control_actions
        if scoped.get(a.id) == "environment_control"
        and controller.id in recipients_of(snap, a.id)
    )
    return _lines(tuple(_gate_line(snap, g) for g in gates))


def _gate_line(snap: Snapshot, gate: ControlAction) -> str:
    rules = "; ".join(
        c.statement
        for c in snap.responsibility_constraints
        if c.responsibility in gate.issuers
    )
    return f"{gate.id}: {gate.label}" + (f" (rule: {rules})" if rules else "")


def _action_block(snap: Snapshot, action: ControlAction) -> str:
    controller = controller_of(snap, action)
    holder = "unknown" if controller is None else f"{controller.id} {controller.name}"
    duties = _lines(
        tuple(
            f"{r.id}: {r.statement}"
            for r in snap.responsibilities
            if r.id in action.issuers
        )
    )
    params = ", ".join(p.name for p in action.params) or "none"
    return (
        f"Control action: {action.id} {action.label} ({action.temporality})\n"
        f"Parameters: {params}\n"
        f"Controller: {holder}\n"
        f"Responsibilities that issue it:\n{duties}\n"
        f"Constraints on those responsibilities:\n{_rules(snap, action)}"
    )


def _row_example(max_rows: int) -> dict[str, int]:
    """How many variables of three values fit in `max_rows` rows, and the first
    count that does not."""
    fit = sum(1 for n in range(1, max_rows.bit_length() + 1) if 3**n <= max_rows)
    return {
        "fit": fit,
        "fit_rows": 3**fit,
        "over": fit + 1,
        "over_rows": 3 ** (fit + 1),
    }


def _vulnerabilities(snap: Snapshot) -> str:
    return _lines(tuple(f"{v.id}: {v.condition}" for v in snap.vulnerabilities))


def _domains(columns: Domains, names: dict[str, str]) -> str:
    return _lines(
        tuple(
            f"{var} {names.get(var, var)}: {' | '.join(values)}"
            for var, values in columns
        )
    )


def select_system(max_vars: int, max_rows: int) -> str:
    return render(
        "s4_select_system.j2",
        max_vars=max_vars,
        max_rows=max_rows,
        **_row_example(max_rows),
    )


def judge_system(types: tuple[str, ...], continuous: bool, no_columns: bool) -> str:
    return render(
        "s4_judge_system.j2",
        types=", ".join(types),
        continuous=continuous,
        no_columns=no_columns,
    )


def select_messages(
    snap: Snapshot,
    action: ControlAction,
    candidates: Domains,
    max_vars: int,
    max_rows: int,
) -> tuple[str, str]:
    """The (system, user) prompts of the context selection of `action`."""
    names = {v.id: v.name for v in snap.variables}
    user = render(
        "s4_select_user.j2",
        action_block=_action_block(snap, action),
        vulnerabilities=_vulnerabilities(snap),
        domains=_domains(candidates, names),
    )
    return select_system(max_vars, max_rows), user


EVENT_GROUPS = (
    ("CA-", "Other control actions (CA-*):"),
    ("II-", "Information events (II-*):"),
    (
        "X-",
        "State variables that are not columns of the table (X-*; a column of the "
        "table is a reference event only with a stated time bound):",
    ),
)


def _event_labels(snap: Snapshot) -> dict[str, str]:
    return {
        **{a.id: a.label for a in snap.control_actions},
        **{i.id: i.label for i in snap.information_items},
        **{v.id: v.name for v in snap.variables},
    }


def _event_group(
    title: str, ids: tuple[str, ...], labels: dict[str, str]
) -> tuple[str, str] | None:
    if not ids:
        return None
    return title, _lines(tuple(f"{e}: {labels.get(e, e)}" for e in ids))


def _listed(
    action: ControlAction, columns: Domains, events: tuple[str, ...]
) -> tuple[str, ...]:
    own = {action.id, *(var for var, _ in columns)}
    return tuple(e for e in events if e not in own)


def _event_groups(
    snap: Snapshot,
    action: ControlAction,
    columns: Domains,
    events: tuple[str, ...],
) -> tuple[tuple[str, str], ...]:
    """The reference events by kind, one labelled line each. The action itself is
    not listed, and neither are the columns of its table."""
    labels = _event_labels(snap)
    listed = _listed(action, columns, events)
    groups = (
        _event_group(
            title, tuple(filter(lambda e: e.startswith(prefix), listed)), labels
        )
        for prefix, title in EVENT_GROUPS
    )
    return tuple(g for g in groups if g is not None)


def judge_messages(
    snap: Snapshot,
    action: ControlAction,
    columns: Domains,
    events: tuple[str, ...],
) -> tuple[str, str]:
    """The (system, user) prompts of the judgement of `action` over its table."""
    names = {v.id: v.name for v in snap.variables}
    rows = 1
    for _, values in columns:
        rows *= len(values)
    user = render(
        "s4_judge_user.j2",
        action_block=_action_block(snap, action),
        supervisory_gates=_supervisory_gates(snap, action),
        vulnerabilities=_vulnerabilities(snap),
        functions=_lines(
            tuple(f"{f.id}: {f.statement}" for f in snap.system_functions)
        ),
        rows=rows,
        domains=_domains(columns, names),
        no_columns=not columns,
        event_groups=_event_groups(snap, action, columns, events),
        sources=render_spans(snap),
    )
    continuous = action.temporality == "continuous"
    system = judge_system(expected_types(continuous), continuous, not columns)
    return system, user
