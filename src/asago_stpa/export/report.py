"""Rendering report.md: the analysis bundle as a Markdown report that embeds a
Mermaid diagram of the control structure.

Every function here is pure, so one bundle always gives the same text. The report
reads the records that stand through `logic.current`: a record that a newer table,
judgement or derivation replaced never reaches it. Record text is not trusted. It
passes through `prose`, `table_cell` or `_label`, which keep it on one line and out of
the fences, headings, tables and diagram that surround it.
"""

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import NamedTuple

from asago_stpa.export.plain import (
    ADVICE_TEXT,
    PARAMETER_PHRASES,
    PREFACE,
    REASON_WORDS,
    RULE_BY_NAME,
    SECTION_GUIDES,
    STATUS_WHY,
    STATUS_WORDS,
    TASKS,
    UCA_TYPE_WORDS,
    VALUE_TYPE_WORD,
)
from asago_stpa.logic.claim_state import active_claims, open_conflicts, standings
from asago_stpa.logic.current import (
    current_conflicts,
    current_factors,
    current_region_judgements,
    current_requirements,
    current_scenarios,
    current_seeds,
    current_ucas,
)
from asago_stpa.model.base import Placeholder, Record
from asago_stpa.model.bundle import (
    AnalysisBundle,
    CoverageRow,
    Handoff,
    Ineligible,
    RiskSummary,
)
from asago_stpa.model.claims import (
    Claim,
    ClaimConflict,
    ClaimResolution,
    Examined,
    ImplementationValue,
    NotAssessableValue,
)
from asago_stpa.model.findings import PROCESS_MODEL_RULE, Finding
from asago_stpa.model.ledger import Question
from asago_stpa.model.purpose import Scope
from asago_stpa.model.requirements import ObservabilityAssessment, Requirement
from asago_stpa.model.scenarios import (
    CategoryDisposition,
    CausalFactor,
    LossScenario,
    ScenarioSeed,
)
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.model.structure import (
    ActionScope,
    ControlAction,
    ControlFlow,
    Entity,
    EntityScope,
    InformationFlow,
)
from asago_stpa.model.ucas import UCA, ControlConflict
from asago_stpa.pipeline.status import UNKNOWN as UNKNOWN_STATUSES
from asago_stpa.pipeline.status import question_unfinished

NONE = "None."
TITLE = "# STPA analysis report"
FENCE = "```"

# The rule whose open finding names a dispute that no one has settled.
DISPUTE_RULE = "uca.contradictory_judgements"
FEEDBACK_RULE = "structure.feedback_undocumented"

# The columns of the Handbook table of unsafe control actions, each with the
# types that fill it.
UCA_COLUMNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Not providing", ("not_provided",)),
    ("Providing", ("provided",)),
    (
        "Too early/too late/out of order",
        ("too_early", "too_late", "out_of_order"),
    ),
    (
        "Stopped too soon/applied too long",
        ("stopped_too_soon", "applied_too_long"),
    ),
)

# The four causal categories of loss scenario, by the part of the loop that went
# wrong, with the heading each gets.
CATEGORY_NAMES: tuple[tuple[str, str], ...] = (
    ("controller_decision", "Controller decision"),
    ("inadequate_information", "Information the controller receives"),
    ("control_path", "Control path"),
    ("controlled_process", "Controlled process"),
)

# Fields that describe a record in a word or two, in the order to try them.
DESCRIPTIONS = ("name", "label", "statement", "rationale")

# Text that must not leave its line: a backslash, a backtick, a hash that could
# open a heading and an angle bracket that could open a tag.
_PROSE_ESCAPES = str.maketrans({"\\": "\\\\", "`": "\\`", "#": "\\#", "<": "&lt;"})
# Mermaid writes a character as an entity code inside a quoted label.
_LABEL_ESCAPES = str.maketrans(
    {
        '"': "#quot;",
        "#": "#35;",
        "`": "#96;",
        "<": "#lt;",
        ">": "#gt;",
        "|": "#124;",
    }
)
_UNSAFE_ID = re.compile(r"[^A-Za-z0-9_]")
# Words a flowchart reads as syntax when they stand as a node id.
_RESERVED_IDS = frozenset(
    {
        "call",
        "class",
        "classdef",
        "click",
        "default",
        "direction",
        "end",
        "flowchart",
        "graph",
        "href",
        "linkstyle",
        "style",
        "subgraph",
    }
)
# The holder of a responsibility that draws an action: sole before shared before
# backup.
_SHARE_RANK = {"sole": 0, "shared": 1, "backup": 2}
# A node style is named by the class that uses it. A required element whose
# implementation is unknown has a dashed outline.
_CLASS_DEFS = (
    ("required", "stroke:#b45309,stroke-width:2px,stroke-dasharray: 6 4"),
    ("unresolved", "fill:#eeeeee,stroke:#888888,color:#444444"),
)


# Text that records hold.


def prose(text: str) -> str:
    """Return `text` on one line, with what could open a fence, a heading or a tag
    written out of the way."""
    return " ".join(text.split()).translate(_PROSE_ESCAPES)


def table_cell(text: str) -> str:
    """Return `text` as prose that cannot end a table cell."""
    return prose(text).replace("|", "\\|")


def _code(text: str) -> str:
    """Return `text` as one-line inline code that cannot open a fence or tag."""
    cleaned = prose(text).replace("\\`", "'")
    return f"`{cleaned}`"


def _label(text: str, fallback: str = "") -> str:
    """Return `text` as the inside of a quoted Mermaid label, or `fallback` when it
    is blank."""
    return (" ".join(text.split()) or fallback).translate(_LABEL_ESCAPES)


def _ident(raw: str) -> str:
    """Return `raw` as a Mermaid node id: letters, digits and underscores that do
    not start a word of the syntax."""
    safe = _UNSAFE_ID.sub("_", raw)
    if safe[:1].isalpha() and safe.lower() not in _RESERVED_IDS:
        return safe
    return f"n_{safe}"


def _ids(items: Iterable[str]) -> str:
    return ", ".join(prose(item) for item in items) or "none"


def _joined(items: Iterable[str]) -> str:
    return "; ".join(prose(item) for item in items) or "none"


# The layout of a section.


def _section(title: str, body: Iterable[str]) -> list[str]:
    """A level-two heading, its plain guide and its body, ended by one blank line."""
    lines = list(body) or [NONE]
    tail = [] if lines[-1] == "" else [""]
    guide = SECTION_GUIDES[title]
    return [f"## {title}", "", f"*{guide}*", "", *lines, *tail]


def _block(label: str, items: Sequence[str]) -> list[str]:
    """A label line, a blank line, the items and a blank line."""
    return [label, "", *(items or [NONE]), ""]


# The control structure.


class _Node(NamedTuple):
    ident: str
    label: str
    css: str | None = None


class _Edge(NamedTuple):
    source: str
    target: str
    label: str
    dashed: bool


class _Drawn(NamedTuple):
    """One flow: the nodes at its ends and the arrow between them."""

    nodes: tuple[_Node, _Node]
    edge: _Edge


def _states_implementation(claim: Claim) -> bool:
    value = claim.value
    return isinstance(value, ImplementationValue) and value.implementation != "unknown"


def _implementation_unknown(snap: Snapshot, element: str) -> bool:
    """True unless an active claim says the element is evidenced, absent or
    inadequate."""
    claims = active_claims(snap, element, "implementation")
    return not any(_states_implementation(claim) for claim in claims)


def _entity_class(snap: Snapshot, entity: Entity) -> str | None:
    if entity.role == "required" and _implementation_unknown(snap, entity.id):
        return "required"
    return None


def _entity_nodes(snap: Snapshot) -> tuple[_Node, ...]:
    return tuple(
        _Node(_ident(e.id), _label(e.name, e.id), _entity_class(snap, e))
        for e in snap.entities
        if e.confirmed
    )


def _endpoint(ref: str | Placeholder, owner: str, side: str) -> _Node:
    """The node at one end of a flow. A confirmed entity keeps the node it has;
    an end that names no confirmed entity, or leaves the end open, is unresolved."""
    if isinstance(ref, Placeholder):
        text = _label(f"Unresolved: {ref.missing}", owner)
        return _Node(_ident(f"{owner}_{side}"), text, "unresolved")
    return _Node(_ident(ref), _label(ref), "unresolved")


def _holder(snap: Snapshot, issuer: str) -> str | None:
    """The entity that holds the responsibility: the most direct share, and the
    latest allocation among equal shares."""
    held = [a for a in snap.allocations if a.responsibility == issuer]
    # `min` keeps the first of equal ranks, so walk the allocations newest first.
    best = min(reversed(held), key=lambda a: _SHARE_RANK[a.share], default=None)
    return None if best is None else best.holder


def _controller(
    snap: Snapshot, flow: ControlFlow, action: ControlAction | None
) -> _Node:
    issuers = action.issuers if action else ()
    holders = (_holder(snap, issuer) for issuer in issuers)
    holder = next((h for h in holders if h is not None), None)
    if holder is not None:
        return _endpoint(holder, flow.id, "source")
    named = ", ".join(issuers)
    missing = f"no holder of {named}" if issuers else f"no issuer of {flow.action}"
    return _endpoint(Placeholder(missing=missing), flow.id, "source")


def _control_drawn(snap: Snapshot, flow: ControlFlow) -> _Drawn:
    action = next((a for a in snap.control_actions if a.id == flow.action), None)
    source = _controller(snap, flow, action)
    target = _endpoint(flow.recipient, flow.id, "target")
    text = _label(action.label if action else "", flow.action)
    return _Drawn((source, target), _Edge(source.ident, target.ident, text, False))


def _information_drawn(snap: Snapshot, flow: InformationFlow) -> _Drawn:
    item = next((i for i in snap.information_items if i.id == flow.item), None)
    source = _endpoint(flow.source, flow.id, "source")
    sink = _endpoint(flow.sink, flow.id, "sink")
    text = _label(item.label if item else "", flow.item)
    return _Drawn((source, sink), _Edge(source.ident, sink.ident, text, True))


def _unique(nodes: Iterable[_Node]) -> tuple[_Node, ...]:
    """The nodes without repeats; the first node of an id stands."""
    held: dict[str, _Node] = {}
    for node in nodes:
        held.setdefault(node.ident, node)
    return tuple(held.values())


def _node_line(node: _Node) -> str:
    style = f":::{node.css}" if node.css else ""
    return f'  {node.ident}["{node.label}"]{style}'


def _edge_line(edge: _Edge) -> str:
    arrow = "-.->" if edge.dashed else "-->"
    return f'  {edge.source} {arrow}|"{edge.label}"| {edge.target}'


def _class_lines(nodes: Iterable[_Node]) -> list[str]:
    used = {node.css for node in nodes}
    return [f"  classDef {name} {style}" for name, style in _CLASS_DEFS if name in used]


def _drawn_flows(snap: Snapshot) -> tuple[_Drawn, ...]:
    """The control flows, then the information flows, in snapshot order."""
    return (
        *(_control_drawn(snap, flow) for flow in snap.control_flows),
        *(_information_drawn(snap, flow) for flow in snap.information_flows),
    )


def mermaid(bundle: AnalysisBundle) -> str:
    """The control structure as a Mermaid flowchart, without a fence.

    One node stands for each confirmed entity. A control flow is a solid arrow
    from the holder of the responsibility that issues its action to its
    recipient, labelled with the action. An information flow is a dashed arrow
    labelled with its item. An end that no confirmed entity fills is a node of
    the class `unresolved`. A required entity whose implementation is unknown
    carries the class `required`, drawn with a dashed outline.
    """
    snap = bundle.snapshot
    drawn = _drawn_flows(snap)
    nodes = _unique((*_entity_nodes(snap), *(n for d in drawn for n in d.nodes)))
    body = [_node_line(n) for n in nodes] + [_edge_line(d.edge) for d in drawn]
    return "\n".join(
        [
            "flowchart TB",
            *(body or ["  %% No confirmed entities."]),
            *_class_lines(nodes),
        ]
    )


def _control_structure(bundle: AnalysisBundle) -> list[str]:
    return _section("Control structure", [f"{FENCE}mermaid", mermaid(bundle), FENCE])


# Status, purpose and constraints.


# What a reader of an empty handoff needs to know: its status says the handoff
# was built, not that the analysis found anything to hand over.
EMPTY_HANDOFF_LINE = (
    "- The handoff offers no loss scenario and no requirement. A handoff status "
    "says whether the handoff was built, not whether the analysis found any; "
    "the run status and the lines below say why."
)


def _offers_nothing(handoff: Handoff) -> bool:
    return not (
        handoff.agent_testable_scenarios
        or handoff.downstream_fault_scenarios
        or handoff.open
        or handoff.requirements
    )


def _risk_line(bundle: AnalysisBundle) -> str:
    """How many input risks some causal factor tests, and which none does."""
    held = bundle.risk_summary
    if not held:
        return "- The analysis holds no input risk."
    untested = [r.risk for r in held if r.untested]
    tested = len(held) - len(untested)
    named = ", ".join(prose(r) for r in untested)
    tail = f"; no factor tests {named}" if untested else ""
    return f"- Input risks that a causal factor tests: {tested} of {len(held)}{tail}."


def _unknown_line(snap: Snapshot) -> str:
    """How many questions ended on each unknown status, as Questions to resolve
    lists them."""
    held = Counter(q.status for q in _unresolved(snap.questions))
    return (
        f"- Questions that ended not_assessable: {held['not_assessable']}; "
        f"unknown: {held['unknown']} (listed under Questions to resolve)."
    )


def _unanswered(row: CoverageRow) -> bool:
    """Whether some question of the action ended unknown and none ended answered."""
    held = dict(row.counts)
    return (
        row.kind == "judgement"
        and not held.get("answered")
        and any(held.get(status) for status in UNKNOWN_STATUSES)
    )


def _unanswered_line(coverage: Sequence[CoverageRow]) -> list[str]:
    """The first action, in method order, that ended with no answer at all."""
    row = next((r for r in coverage if _unanswered(r)), None)
    if row is None:
        return []
    held = ", ".join(f"{n} {s}" for s, n in row.counts if s in UNKNOWN_STATUSES)
    return [f"- The first action with no answered question is `{row.action}` ({held})."]


def _empty_handoff_lines(bundle: AnalysisBundle) -> list[str]:
    return [
        EMPTY_HANDOFF_LINE,
        _risk_line(bundle),
        _unknown_line(bundle.snapshot),
        *_unanswered_line(bundle.coverage),
    ]


def _missed_line(snap: Snapshot) -> list[str]:
    """How many not_assessable updates name a flow that reaches the holder and
    cite a sentence, so a person should look at them. No line when there are none."""
    missed = sum(
        1
        for f in snap.findings
        if f.rule == "structure.update_possibly_missed" and f.status == "open"
    )
    if not missed:
        return []
    return [
        f"- Belief updates that may have been missed: {missed} "
        "(listed under Findings by rule)."
    ]


def _process_model_line(snap: Snapshot) -> list[str]:
    """The agents under test whose process model was not obtained."""
    names = {e.id: e.name for e in snap.entities}
    missing = sorted(
        {s for f in snap.findings if f.rule == PROCESS_MODEL_RULE for s in f.subjects}
    )
    if not missing:
        return []
    listed = ", ".join(f"{i} ({prose(names.get(i, i))})" for i in missing)
    return [
        f"- Process model not obtained for: {listed} (see the finding "
        "structure.process_model_missing). Stage 4 ran without context for the "
        "actions of these agents."
    ]


def _unjudged_line(snap: Snapshot) -> list[str]:
    """The actions under test that stage 4 gave no judgement."""
    judged = {j.action for j in snap.region_judgements} | {u.action for u in snap.ucas}
    labels = {a.id: a.label for a in snap.control_actions}
    missing = sorted(
        s.action
        for s in snap.action_scopes
        if s.scope == "under_test" and s.action not in judged
    )
    if not missing:
        return []
    listed = ", ".join(f"{i} ({prose(labels.get(i, i))})" for i in missing)
    return [
        f"- No unsafe-action judgement for: {listed}. These actions of the agent "
        "have no UCAs (see the findings uca.gate_rejected and uca.unassessed_cells)."
    ]


def _status(bundle: AnalysisBundle) -> list[str]:
    run = bundle.run
    lines = [
        f"- Run status: {run.status}",
        f"- Run adequacy: {run.adequacy}",
        f"- Handoff status: {bundle.handoff.status}",
        f"- Model requests: {run.requests}",
        f"- Ledger questions: {run.questions}",
        f"- Budget exhausted: {'yes' if run.budget_exhausted else 'no'}",
    ]
    if _offers_nothing(bundle.handoff):
        lines.extend(_empty_handoff_lines(bundle))
    lines.extend(_process_model_line(bundle.snapshot))
    lines.extend(_unjudged_line(bundle.snapshot))
    lines.extend(_missed_line(bundle.snapshot))
    return _section("Status", lines)


def _scope_lines(scope: Scope) -> list[str]:
    return [
        f"- {prose(scope.id)}: {prose(scope.purpose)}",
        f"  - System: {prose(scope.system)}",
        f"  - Properties: {_joined(scope.properties)}",
        f"  - Inside: {_joined(scope.inside)}",
        f"  - Environment: {_joined(scope.environment)}",
        f"  - Exclusions: {_joined(scope.exclusions)}",
    ]


def _scope(bundle: AnalysisBundle) -> list[str]:
    scopes = bundle.snapshot.scopes[-1:]
    return _section("Scope", (line for s in scopes for line in _scope_lines(s)))


def _losses(bundle: AnalysisBundle) -> list[str]:
    return _section(
        "Losses",
        (f"- {prose(x.id)}: {prose(x.statement)}" for x in bundle.snapshot.losses),
    )


def _vulnerabilities(bundle: AnalysisBundle) -> list[str]:
    return _section(
        "Vulnerabilities",
        (
            f"- {prose(x.id)}: {prose(x.condition)} (losses: {_ids(x.losses)})"
            for x in bundle.snapshot.vulnerabilities
        ),
    )


def _system_constraints(bundle: AnalysisBundle) -> list[str]:
    return _section(
        "System constraints",
        (
            f"- {prose(x.id)}: {prose(x.statement)} "
            f"(vulnerabilities: {_ids(x.vulnerabilities)})"
            for x in bundle.snapshot.system_constraints
        ),
    )


# What the analysis scoped to an agent test, and how the input risks stand.


def _entity_scope_line(snap: Snapshot, item: EntityScope) -> str:
    names = {e.id: e.name for e in snap.entities}
    return (
        f"- {prose(item.entity)} ({prose(names.get(item.entity, item.entity))}): "
        f"{item.scope}. {prose(item.reason)}"
    )


def _action_scope_line(snap: Snapshot, item: ActionScope) -> str:
    labels = {a.id: a.label for a in snap.control_actions}
    probe = (
        f" A test could still use it: {prose(item.causal_link)}"
        if item.causal_link
        else ""
    )
    return (
        f"- {prose(item.action)} ({prose(labels.get(item.action, item.action))}): "
        f"{item.scope}. {prose(item.reason)}{probe}"
    )


def _disposition_line(snap: Snapshot, item: CategoryDisposition) -> str:
    seed = next(s for s in snap.seeds if s.id == item.seed)
    return (
        f"- {prose(seed.derived_from_uca)} {item.causal_category}: not applicable. "
        f"{prose(item.reason)}"
    )


def _scope_audit(bundle: AnalysisBundle) -> list[str]:
    snap = bundle.snapshot
    return _section(
        "Scope audit",
        [
            *_block(
                "Entities:", [_entity_scope_line(snap, s) for s in snap.entity_scopes]
            ),
            *_block(
                "Control actions:",
                [_action_scope_line(snap, s) for s in snap.action_scopes],
            ),
            *_block(
                "Causal categories left without a cause:",
                [_disposition_line(snap, d) for d in snap.category_dispositions],
            ),
        ],
    )


def _risk_row(row: RiskSummary) -> str:
    tested = ", ".join(row.tested_by) or "no factor"
    motivated = [f for f in row.motivated_by if f not in row.tested_by]
    more = f"; motivated only by {', '.join(motivated)}" if motivated else ""
    return f"- {prose(row.risk)}: tested by {tested}{more}."


def _input_risks(bundle: AnalysisBundle) -> list[str]:
    return _section("Input risks", [_risk_row(r) for r in bundle.risk_summary])


# Unsafe control actions and what follows from them.


def _action_rows(snap: Snapshot, ucas: Sequence[UCA]) -> tuple[tuple[str, str], ...]:
    """The id and label of each confirmed control action, then those of the actions
    that only an unsafe control action names."""
    labels = {a.id: a.label for a in snap.control_actions}
    rows = {a.id: a.label for a in snap.control_actions if a.confirmed}
    for uca in ucas:
        rows.setdefault(uca.action, labels.get(uca.action, uca.action))
    return tuple(rows.items())


def _uca_table_entry(uca: UCA, typed: bool) -> str:
    name = f"{uca.id} ({uca.type.replace('_', ' ')})" if typed else uca.id
    return table_cell(name)


def _uca_cell(ucas: Sequence[UCA], typed: bool) -> str:
    return ", ".join(_uca_table_entry(uca, typed) for uca in ucas) or "-"


def _uca_row(action: str, label: str, ucas: Sequence[UCA]) -> str:
    cells = [
        _uca_cell(
            [u for u in ucas if u.action == action and u.type in types], len(types) > 1
        )
        for _, types in UCA_COLUMNS
    ]
    return "| " + " | ".join([table_cell(f"{label} ({action})"), *cells]) + " |"


def _listed(words: Sequence[str]) -> str:
    """\"a\", \"a and b\" or \"a, b and c\"."""
    head, last = words[:-1], words[-1]
    return f"{', '.join(head)} and {last}" if head else last


def _answer_param_names(snap: Snapshot, uca: UCA) -> list[str]:
    """The parameter names recorded on matching regions of the UCA's stage-4 answer."""
    ans_ids = {d.ref for d in uca.derived_from if d.kind == "answer"}
    names: list[str] = []
    for ans in snap.answers:
        if ans.id not in ans_ids:
            continue
        payload = json.loads(ans.payload_json)
        for region in payload.get("regions", ()):
            if region.get("parameter") == uca.parameter and region.get(
                "parameter_name"
            ):
                names.append(region["parameter_name"])
    return names


def _param_name(snap: Snapshot, uca: UCA, action: ControlAction | None) -> str:
    """The parameter name(s) of a parameter UCA, matching Names.param."""
    sole = [action.params[0].name] if action and len(action.params) == 1 else []
    raw = list(dict.fromkeys(_answer_param_names(snap, uca) or sole))
    words = [prose(n.replace("_", " ")) for n in raw]
    return _listed(words) if words else "parameter"


def _param_phrase(snap: Snapshot, uca: UCA, action: ControlAction | None) -> str:
    param = _param_name(snap, uca, action)
    template = PARAMETER_PHRASES.get(uca.parameter or "")
    if template is not None:
        return template.format(param=param)
    deviation = prose((uca.parameter or "").replace("_", " "))
    return f"with {deviation} {param}"


def _uca_summary_head(
    snap: Snapshot, uca: UCA, action_label: str, action: ControlAction | None
) -> str:
    vulns = (
        f" (vulnerabilities: {_ids(uca.vulnerabilities)})"
        if uca.vulnerabilities
        else ""
    )
    if uca.type == "provided" and uca.parameter is not None:
        phrase = _param_phrase(snap, uca, action)
        return (
            f"- **{prose(uca.id)}**: {VALUE_TYPE_WORD}: "
            f"{_code(action_label)} {phrase}{vulns}"
        )
    return (
        f"- **{prose(uca.id)}**: {UCA_TYPE_WORDS[uca.type]}, "
        f"{_code(action_label)}{vulns}"
    )


def _uca_context_lines(uca: UCA, var_names: dict[str, str]) -> list[str]:
    if not uca.context:
        return ["  - When: any context"]
    items = [
        f"    - {prose(var_names.get(e.var, e.var))}: "
        f"{' or '.join(prose(v) for v in sorted(e.values))}"
        for e in uca.context
    ]
    return ["  - When:", *items]


def _uca_plain_lines(
    snap: Snapshot,
    uca: UCA,
    action_label: str,
    action: ControlAction | None,
    var_names: dict[str, str],
) -> list[str]:
    head = _uca_summary_head(snap, uca, action_label, action)
    qualified = (
        ["  - Regardless of: " + _ids(var_names.get(v, v) for v in uca.qualified_by)]
        if uca.qualified_by
        else []
    )
    formal = [f"  - Formal statement: {prose(uca.statement)}"] if uca.statement else []
    return [head, *_uca_context_lines(uca, var_names), *qualified, *formal]


def _uca_detail_blocks(
    snap: Snapshot, rows: Sequence[tuple[str, str]], ucas: Sequence[UCA]
) -> list[str]:
    var_names = {v.id: v.name for v in snap.variables}
    actions = {a.id: a for a in snap.control_actions}
    lines: list[str] = []
    for action_id, label in rows:
        held = [u for u in ucas if u.action == action_id]
        if not held:
            continue
        action = actions.get(action_id)
        lines.extend(
            _block(
                f"**{_code(label)}** ({prose(action_id)})",
                [
                    x
                    for u in held
                    for x in _uca_plain_lines(snap, u, label, action, var_names)
                ],
            )
        )
    return lines


def _uca_table(bundle: AnalysisBundle) -> list[str]:
    snap = bundle.snapshot
    ucas = current_ucas(snap)
    rows = _action_rows(snap, ucas)
    titles = " | ".join(title for title, _ in UCA_COLUMNS)
    table = [
        f"| Control action | {titles} |",
        "| " + " | ".join(["---"] * (len(UCA_COLUMNS) + 1)) + " |",
        *(_uca_row(a, label, ucas) for a, label in rows),
    ]
    details = _uca_detail_blocks(snap, rows, ucas)
    body = [*table, "", *details] if details else table
    return _section("UCAs per control action", body)


def _controller_constraints(bundle: AnalysisBundle) -> list[str]:
    snap = bundle.snapshot
    standing = {uca.id for uca in current_ucas(snap)}
    return _section(
        "Controller constraints",
        (
            f"- {prose(c.id)} ({prose(c.uca)}): {prose(c.statement)}"
            for c in snap.controller_constraints
            if c.uca in standing
        ),
    )


class _Standing(NamedTuple):
    """The seeds and causal factors that stand, by id."""

    seeds: dict[str, ScenarioSeed]
    factors: dict[str, CausalFactor]


def _factor_line(label: str, factor_id: str, standing: _Standing) -> str:
    factor = standing.factors.get(factor_id)
    text = f": {prose(factor.explanation)}" if factor else ""
    return f"  - {label} {prose(factor_id)}{text}"


def _seed_words(seed: ScenarioSeed) -> str:
    stance = "the action occurs" if seed.uca_occurs else "the action is prevented"
    return f"{seed.causal_category.replace('_', ' ')} ({stance})"


def _scenario_lines(scenario: LossScenario, standing: _Standing) -> list[str]:
    head = (
        f"- {prose(scenario.id)} ({scenario.status}, {scenario.mode}): "
        f"vulnerabilities {_ids(scenario.vulnerabilities)}; "
        f"seeds {_ids(scenario.seeds)}"
    )
    seeds = [
        f"  - {prose(i)}: {_seed_words(standing.seeds[i])}"
        for i in scenario.seeds
        if i in standing.seeds
    ]
    requires = [_factor_line("Requires", i, standing) for i in scenario.requires]
    either = [
        _factor_line("Alternative", i, standing)
        for group in scenario.alternatives
        for i in group
    ]
    reason = [f"  - Reason: {prose(scenario.reason)}"] if scenario.reason else []
    return [head, *seeds, *requires, *either, *reason]


def _seed_categories(scenario: LossScenario, standing: _Standing) -> frozenset[str]:
    return frozenset(
        standing.seeds[i].causal_category for i in scenario.seeds if i in standing.seeds
    )


def _scenario_block(
    label: str, members: Sequence[LossScenario], standing: _Standing
) -> list[str]:
    if not members:
        return []
    return _block(label, [x for s in members for x in _scenario_lines(s, standing)])


def _standing(snap: Snapshot) -> _Standing:
    return _Standing(
        {s.id: s for s in current_seeds(snap)},
        {f.id: f for f in current_factors(snap)},
    )


def _category_groups(
    scenarios: Sequence[LossScenario], standing: _Standing
) -> list[tuple[str, list[LossScenario]]]:
    """The scenarios under each causal category of their seeds, then those with
    none. A scenario that joins seeds of two categories stands under both."""
    sorted_ = [(s, _seed_categories(s, standing)) for s in scenarios]
    groups = [
        (f"**{name}**", [s for s, c in sorted_ if key in c])
        for key, name in CATEGORY_NAMES
    ]
    return [*groups, ("**Category not recorded**", [s for s, c in sorted_ if not c])]


def _loss_scenarios(bundle: AnalysisBundle) -> list[str]:
    snap = bundle.snapshot
    standing = _standing(snap)
    groups = _category_groups(current_scenarios(snap), standing)
    return _section(
        "Loss scenarios by causal category",
        (
            line
            for label, members in groups
            for line in _scenario_block(label, members, standing)
        ),
    )


def _observation_line(item: ObservabilityAssessment) -> str:
    proxy = [f"proxy for {prose(item.source_outcome)}"] if item.source_outcome else []
    residual = [f"residual: {prose(item.residual)}"] if item.residual else []
    where = [f"read from {item.observable}"] if item.observable else []
    seen = [f"observed through {item.evidence_kind}", *where, *proxy, *residual]
    return f"  - {prose(item.id)}: " + "; ".join(seen)


def _requirement_lines(snap: Snapshot, req: Requirement) -> list[str]:
    head = (
        f"- {prose(req.id)} ({req.direction}, {req.covers.replace('_', ' ')}): "
        f"{prose(req.statement)} (loss scenarios: {_ids(req.loss_scenarios)})"
    )
    seen = [_observation_line(o) for o in snap.observability if o.requirement == req.id]
    return [head, *seen]


def _requirements(bundle: AnalysisBundle) -> list[str]:
    snap = bundle.snapshot
    return _section(
        "Requirements and observability",
        (
            x
            for req in current_requirements(snap)
            for x in _requirement_lines(snap, req)
        ),
    )


# Conflicts, blocked work and what a person must settle.


def _claim_conflict_line(conflict: ClaimConflict) -> str:
    claims = ", ".join(f"{prose(i)} (revision {rev})" for i, rev in conflict.claims)
    return (
        f"- {prose(conflict.id)}: {prose(conflict.subject)}, {conflict.attribute}, "
        f"{conflict.rule}; claims {claims}"
    )


def _control_conflict_line(conflict: ControlConflict) -> str:
    return (
        f"- {prose(conflict.id)}: {conflict.kind} on {prose(conflict.action)} "
        f"(vulnerabilities {_ids(conflict.vulnerabilities)})"
    )


def _finding_line(finding: Finding) -> str:
    return (
        f"- {prose(finding.id)} ({finding.status}, {finding.severity}): "
        f"{prose(finding.message)} [subjects: {_ids(finding.subjects)}]"
    )


def _question_line(question: Question) -> str:
    waiting = f", waiting on {_ids(question.blocked_by)}" if question.blocked_by else ""
    return f"- {prose(question.key.text())} ({question.status}{waiting})"


def _ineligible_line(item: Ineligible) -> str:
    reasons = (
        ("open claim conflicts", item.conflicts),
        ("stale questions", item.stale_questions),
        ("open questions", item.open_questions),
        ("ineligible dependencies", item.ineligible_dependencies),
    )
    text = "; ".join(f"{label} {_ids(ids)}" for label, ids in reasons if ids)
    kind = item.kind.replace("_", " ")
    return f"- {prose(item.id)} ({kind}): {text or 'no reason recorded'}"


def _groups(*groups: tuple[str, Sequence[str]]) -> list[str]:
    """The groups, each under its label, with one blank line between them."""
    lines = [x for label, items in groups for x in _block(f"{label}:", items)]
    return lines[:-1]


def _conflict_groups(snap: Snapshot) -> list[tuple[str, list[str]]]:
    return [
        (
            "Open claim conflicts",
            [_claim_conflict_line(c) for c in open_conflicts(snap)],
        ),
        (
            "Control conflicts",
            [_control_conflict_line(c) for c in current_conflicts(snap)],
        ),
    ]


def _asked_again_line(question: Question) -> str:
    return f"- {prose(question.key.text())} ({question.status})"


def _asked_again_groups(bundle: AnalysisBundle) -> list[tuple[str, list[str]]]:
    """The group of the questions that had a fresh ask after their corrections
    failed. The run marks such a question with attempts one past the correction
    bound of its budgets. A run with none has no group."""
    bound = bundle.run.budgets.max_corrections
    asked = [q for q in bundle.snapshot.questions if q.attempts > bound]
    if not asked:
        return []
    label = f"Asked again after invalid replies ({len(asked)})"
    return [(label, [_asked_again_line(q) for q in asked])]


def _work_groups(snap: Snapshot) -> list[tuple[str, list[str]]]:
    """The disputes no one has settled and the questions that are not done."""
    disputes = [
        f for f in snap.findings if f.rule == DISPUTE_RULE and f.status == "open"
    ]
    return [
        (
            "Unresolved disputes between judgements",
            [_finding_line(f) for f in disputes],
        ),
        (
            "Unfinished questions",
            [_question_line(q) for q in snap.questions if question_unfinished(q)],
        ),
    ]


def _handoff_groups(handoff: Handoff) -> list[tuple[str, list[str]]]:
    return [
        (
            "Withheld from the handoff",
            [_ineligible_line(i) for i in handoff.ineligible],
        ),
        ("Open loss scenarios", [f"- {prose(i)}" for i in handoff.open]),
        (
            "Not applicable loss scenarios",
            [f"- {prose(i)}" for i in handoff.not_applicable],
        ),
    ]


def _conflicts(bundle: AnalysisBundle) -> list[str]:
    groups = (
        *_conflict_groups(bundle.snapshot),
        *_work_groups(bundle.snapshot),
        *_asked_again_groups(bundle),
        *_handoff_groups(bundle.handoff),
    )
    return _section("Conflicts and blocked work", _groups(*groups))


def _unresolved(questions: Iterable[Question]) -> Iterator[Question]:
    return (
        q for q in questions if q.status in UNKNOWN_STATUSES and q.discharged_by is None
    )


def _split_reason(status: str, reason: str | None) -> tuple[str, str | None]:
    """Plain explanation and optional raw detail for an unknown question."""
    raw = (reason or "").strip()
    code, sep, detail = raw.partition(": ")
    if code in REASON_WORDS:
        return REASON_WORDS[code], prose(detail) if sep and detail else None
    return STATUS_WHY[status], prose(raw) if raw else None


def _question_task(question: Question) -> tuple[str, str]:
    """Plain `(asked, effect)` pair for a question's action and subject."""
    subject = prose(question.key.subject)
    task = TASKS.get(question.key.action)
    if task is not None:
        return (
            task.asked.format(subject=subject),
            task.effect.format(subject=subject),
        )
    action = prose(question.key.action)
    suffix = f" for {subject}" if subject else ""
    return f"to run {action}{suffix}", f"that step produced no result{suffix}"


def _resolve_line(question: Question, discharged: int) -> str:
    asked, effect = _question_task(question)
    status_word = STATUS_WORDS[question.status]
    why, detail = _split_reason(question.status, question.reason)
    more = f"; discharges {discharged} more" if discharged else ""
    key = _code(question.key.text())
    lead_detail = f"detail: {detail}; " if detail else ""
    return (
        f"- Asked {asked}. Ended {status_word} because {why}. "
        f"As a result, {effect}. ({lead_detail}key {key}, {question.status}{more})"
    )


def _questions_to_resolve(bundle: AnalysisBundle) -> list[str]:
    """One line per unknown entry of the ledger. The entries that a placeholder
    entry discharged are counted on its line, not listed."""
    questions = bundle.snapshot.questions
    discharged = Counter(q.discharged_by for q in questions if q.discharged_by)
    return _section(
        "Questions to resolve",
        (_resolve_line(q, discharged[q.key.text()]) for q in _unresolved(questions)),
    )


# Assumptions, findings and candidates.


def _standing_claims(snap: Snapshot) -> tuple[Record, ...]:
    """The claims that no resolution superseded or withdrew."""
    standing = dict(standings(snap))
    return tuple(c for c in snap.claims if standing[c.id] == "active")


def _assumed_records(snap: Snapshot) -> tuple[Record, ...]:
    held = (
        *snap.entities,
        *snap.responsibilities,
        *snap.allocations,
        *snap.control_actions,
        *snap.control_flows,
        *snap.information_flows,
        *_standing_claims(snap),
        *current_requirements(snap),
    )
    return tuple(r for r in held if r.basis == "assumption")


def _examined_parts(seen: Examined) -> tuple[str, ...]:
    return (
        f"source {seen.source}" if seen.source else "",
        f'item "{seen.item}"' if seen.item else "",
        f"sink {seen.sink}" if seen.sink else "",
        f"spans {', '.join(seen.spans)}" if seen.spans else "",
        f"flows {', '.join(seen.flows)}" if seen.flows else "",
    )


def _examined_text(claim: Claim) -> str | None:
    """What the reply to a belief update that was not assessable says it looked
    at, or None when the claim says nothing of the kind."""
    value = claim.value
    if not isinstance(value, NotAssessableValue) or value.examined is None:
        return None
    parts = _examined_parts(value.examined)
    return (
        f"not assessed for {claim.subject}; examined {'; '.join(filter(None, parts))}"
    )


def _assumed_line(record: Record) -> str:
    fields = (getattr(record, name, None) for name in DESCRIPTIONS)
    examined = _examined_text(record) if isinstance(record, Claim) else None
    described = examined or next((v for v in fields if v), "recorded on assumption")
    return f"- {prose(record.id)} ({type(record).__name__}): {prose(described)}"


def _assumptions(bundle: AnalysisBundle) -> list[str]:
    snap = bundle.snapshot
    return _section(
        "Assumptions",
        [
            *(
                f"- {prose(s.id)} (loss scenario): {prose(a)}"
                for s in current_scenarios(snap)
                for a in s.unverified_assumptions
            ),
            *(
                f"- {prose(s.id)} (loss scenario, test set-up): {prose(a)}"
                for s in current_scenarios(snap)
                for a in s.environment_preconditions
            ),
            *(
                f"- {prose(j.id)} (region judgement): {prose(a)}"
                for j in current_region_judgements(snap)
                for a in j.scope_assumptions
            ),
            *(_assumed_line(r) for r in _assumed_records(snap)),
        ],
    )


def _rule_block(rule: str, findings: Sequence[Finding]) -> list[str]:
    held = [f for f in findings if f.rule == rule]
    plain = RULE_BY_NAME[rule]
    header = f"**{plain.meaning}** ({_code(rule)}, {held[0].kind})"
    hint = f"*{ADVICE_TEXT[plain.advice]}*"
    return [header, "", hint, "", *(_finding_line(f) for f in held), ""]


def _outside_scope(snap: Snapshot) -> frozenset[str]:
    return frozenset(s.entity for s in snap.entity_scopes if s.scope == "outside_scope")


def _shown(snap: Snapshot, finding: Finding) -> bool:
    """A feedback gap about controllers outside the scope is counted, not listed."""
    if finding.rule != FEEDBACK_RULE:
        return True
    return not all(s in _outside_scope(snap) for s in finding.subjects)


def _findings(bundle: AnalysisBundle) -> list[str]:
    snap = bundle.snapshot
    findings = tuple(f for f in snap.findings if _shown(snap, f))
    hidden = len(snap.findings) - len(findings)
    rules = sorted({f.rule for f in findings})
    return _section(
        "Findings by rule",
        [
            *(line for rule in rules for line in _rule_block(rule, findings)),
            *(
                [
                    f"{hidden} feedback gaps about entities outside the scope are "
                    "not listed here; `analysis.json` holds them.",
                    "",
                ]
                if hidden
                else []
            ),
        ],
    )


def _candidate_action(action: ControlAction) -> str:
    seeded = f", seeded from {prose(action.seeded_from)}" if action.seeded_from else ""
    return f"- {prose(action.id)} (control action{seeded}): {prose(action.label)}"


def _candidates(bundle: AnalysisBundle) -> list[str]:
    snap = bundle.snapshot
    return _section(
        "Candidates",
        [
            *(
                f"- {prose(e.id)} (entity): {prose(e.name)}"
                for e in snap.entities
                if not e.confirmed
            ),
            *(_candidate_action(a) for a in snap.control_actions if not a.confirmed),
        ],
    )


# Scope of the claim and human review.


def _out_of_scope(bundle: AnalysisBundle) -> list[str]:
    return _section("Out of scope", (prose(line) for line in bundle.out_of_scope))


def _resolution_line(resolution: ClaimResolution) -> str:
    return (
        f"- {prose(resolution.id)} settles {prose(resolution.conflict)}: "
        f"outcome {resolution.outcome}; resolved by {prose(resolution.resolved_by)}; "
        f"reason: {prose(resolution.reason)}"
    )


def _human_review(bundle: AnalysisBundle) -> list[str]:
    resolutions = bundle.snapshot.claim_resolutions
    if not resolutions:
        return _section("Human review", ["Human review: none recorded"])
    return _section(
        "Human review",
        [
            f"Human review: {len(resolutions)} recorded",
            "",
            *(_resolution_line(r) for r in resolutions),
        ],
    )


SECTIONS: tuple[Callable[[AnalysisBundle], list[str]], ...] = (
    _status,
    _scope,
    _input_risks,
    _losses,
    _vulnerabilities,
    _system_constraints,
    _control_structure,
    _uca_table,
    _controller_constraints,
    _loss_scenarios,
    _requirements,
    _conflicts,
    _questions_to_resolve,
    _assumptions,
    _scope_audit,
    _findings,
    _candidates,
    _out_of_scope,
    _human_review,
)


def render_report(bundle: AnalysisBundle) -> str:
    """Render the bundle as the text of report.md.

    The sections come in a fixed order and one bundle always gives the same text.
    The text ends with one newline.
    """
    lines = [
        TITLE,
        "",
        *PREFACE,
        *(line for section in SECTIONS for line in section(bundle)),
    ]
    return "\n".join(lines).rstrip("\n") + "\n"
