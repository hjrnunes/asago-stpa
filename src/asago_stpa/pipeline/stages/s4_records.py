"""Stage 4 record building for one control action.

`write_action` turns a validated judgement into the records of stage 4: the
selection and table, the region and function judgements, the cells, the control
conflicts, the UCAs that pass the quality gates with their controller
constraints, and the four seeds of each UCA. It uses the deterministic modules
of `logic/` as they are and records one deterministic run for the action.
"""

import hashlib
from collections import Counter
from dataclasses import dataclass, replace
from typing import Literal

from asago_stpa.ids import id_prefix
from asago_stpa.logic.constraints import infeasible_rows, monotonicity_inversions
from asago_stpa.logic.context_table import build_table
from asago_stpa.logic.fsm import envelope_of
from asago_stpa.logic.judgements import (
    CellAssessment,
    contradictions,
    control_conflicts,
    derive_uca_drafts,
    expand_cells,
)
from asago_stpa.logic.render import Names, render_constraint, render_context, render_uca
from asago_stpa.logic.seeds import seed_scenarios
from asago_stpa.model.base import (
    Cube,
    Placeholder,
    ProvenanceRef,
    QuestionDeps,
    Record,
    cube,
)
from asago_stpa.model.claims import EventRef
from asago_stpa.model.findings import RULES, Finding, FindingKind
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.scenarios import CAUSAL_CATEGORIES
from asago_stpa.model.snapshot import Snapshot, find, with_added
from asago_stpa.model.structure import (
    Belief,
    ContextSelection,
    ControlAction,
    ControlFlow,
    Entity,
    InformationItem,
    Variable,
)
from asago_stpa.model.ucas import (
    UCA,
    ContextTable,
    ControlConflict,
    ControllerConstraint,
    DurationSpec,
    FunctionJudgement,
    RegionJudgement,
    TimingSpec,
)
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.schemas.s4 import (
    ContextConditionOut,
    DurationOut,
    FunctionNeedOut,
    RegionOut,
    Stage4ActionJudgement,
    TimingOut,
)
from asago_stpa.pipeline.stages.s4_facts import (
    Domains,
    controller_of,
    inbound_events,
    inbound_triggers,
    left_out,
    orders_of,
    table_constraints,
)
from asago_stpa.pipeline.validators.common import strip_articles
from asago_stpa.pipeline.validators.s4 import (
    Reading,
    Rejection,
    Reply,
    apply_need_gates,
    apply_region_gates,
    cap_unspecified,
    dedup_ucas,
    effective_context,
    strip_context_labels,
)

RUN_ACTION = "stage4_derive_ucas"
SEVERITY: dict[FindingKind, Literal["error", "warning", "info"]] = {
    "document_error": "error",
    "system_deficiency": "error",
    "coverage_gap": "warning",
    "review": "info",
}
Note = tuple[str, tuple[str, ...], str]


@dataclass(frozen=True)
class Written:
    """One analysed action: the judgement and where it came from."""

    action: ControlAction
    columns: Domains
    select_ref: ProvenanceRef | None
    judge_ref: ProvenanceRef
    judgement: Stage4ActionJudgement
    trimmed: tuple[str, ...] = ()
    notes: tuple[Note, ...] = ()


def _words(label: str) -> str:
    return label.replace("_", " ")


# Spec and cube conversion.


def event_of(ref: str) -> EventRef:
    """The event a reference names: an action, a variable or an information item."""
    prefix = id_prefix(ref)
    if prefix == "CA":
        return EventRef(kind="action", ref=ref)
    if prefix == "X":
        return EventRef(kind="state_change", ref=ref)
    return EventRef(kind="information_received", ref=ref)


def timing_of(spec: TimingOut | None) -> TimingSpec | None:
    """The timing spec of a reply; None without a reference event."""
    if spec is None or spec.reference_ref is None:
        return None
    return TimingSpec(
        reference=event_of(spec.reference_ref),
        relation=spec.relation,
        bound=spec.bound,
        bound_status=spec.bound_status,
    )


def duration_of(spec: DurationOut | None) -> DurationSpec | None:
    """The duration spec of a reply."""
    if spec is None:
        return None
    reference = None if spec.reference_ref is None else event_of(spec.reference_ref)
    return DurationSpec(
        relation=spec.relation,
        reference=reference,
        bound=spec.bound,
        bound_status=spec.bound_status,
    )


def cube_of(
    context: tuple[ContextConditionOut, ...], domains: dict[str, tuple[str, ...]]
) -> Cube:
    """The cube of a context, without the conditions that allow every value."""
    return cube({c.variable_ref: c.values for c in effective_context(context, domains)})


def region_record(
    record_id: str,
    table: ContextTable,
    region: RegionOut,
    ref: ProvenanceRef,
) -> RegionJudgement:
    """The region judgement of one reply region."""
    return RegionJudgement(
        id=record_id,
        derived_from=(ref,),
        action=table.action,
        table=table.id,
        type=region.uca_type,
        cube=cube_of(region.context, dict(table.columns)),
        parameter=region.parameter,
        timing=timing_of(region.timing),
        duration=duration_of(region.duration),
        verdict=region.verdict,
        vulnerabilities=tuple(dict.fromkeys(region.vulnerability_refs)),
        scope_assumptions=(),
        rationale=region.rationale,
    )


def function_record(
    record_id: str, table: ContextTable, need: FunctionNeedOut, ref: ProvenanceRef
) -> FunctionJudgement:
    """The function judgement of one reply need."""
    return FunctionJudgement(
        id=record_id,
        derived_from=(ref,),
        action=table.action,
        table=table.id,
        cube=cube_of(need.context, dict(table.columns)),
        functions=tuple(dict.fromkeys(need.function_refs)),
        verdict=need.verdict,
        rationale=need.rationale,
    )


# Ids and findings.


def renumbered[R: Record](
    snap: Snapshot, record_type: str, records: tuple[R, ...], ref: ProvenanceRef
) -> tuple[R, ...]:
    """The records under new ids of `record_type`, citing `ref`."""
    ids = new_ids(snap, record_type, len(records))
    return tuple(
        r.model_copy(update={"id": i, "derived_from": (ref,)})
        for i, r in zip(ids, records, strict=True)
    )


def make_findings(
    snap: Snapshot, refs: tuple[ProvenanceRef, ...], notes: tuple[Note, ...]
) -> tuple[Finding, ...]:
    """An open finding for each note, with new ids, citing `refs`."""
    kinds = {rule.name: rule.kind for rule in RULES}
    ids = new_ids(snap, "Finding", len(notes))
    return tuple(
        Finding(
            id=i,
            rule=rule,
            kind=kinds[rule],
            severity=SEVERITY[kinds[rule]],
            subjects=subjects,
            status="open",
            message=message,
            derived_from=refs,
        )
        for i, (rule, subjects, message) in zip(ids, notes, strict=True)
    )


# The table and the judgements.


def add_table(snap: Snapshot, w: Written) -> tuple[Snapshot, ContextTable]:
    """The selection and the context table of the action."""
    ref = w.select_ref or w.judge_ref
    (selection_id,) = new_ids(snap, "ContextSelection", 1)
    (table_id,) = new_ids(snap, "ContextTable", 1)
    built = build_table(
        table_id,
        w.action.id,
        w.columns,
        constraints=table_constraints(snap, w.action, w.columns),
    )
    table = built.table.model_copy(update={"derived_from": (ref,)})
    selection = ContextSelection(
        id=selection_id,
        derived_from=(ref,),
        action=w.action.id,
        variables=tuple(var for var, _ in w.columns),
    )
    return with_added(snap, selection, table), table


def add_judgements(
    snap: Snapshot,
    w: Written,
    table: ContextTable,
    regions: tuple[RegionOut, ...],
    needs: tuple[FunctionNeedOut, ...],
) -> tuple[Snapshot, tuple[RegionJudgement, ...], tuple[FunctionJudgement, ...]]:
    """The region and function judgements of the reply."""
    ids = new_ids(snap, "RegionJudgement", len(regions))
    held = tuple(
        region_record(i, table, r, w.judge_ref)
        for i, r in zip(ids, regions, strict=True)
    )
    snap = with_added(snap, *held)
    fids = new_ids(snap, "FunctionJudgement", len(needs))
    functions = tuple(
        function_record(i, table, n, w.judge_ref)
        for i, n in zip(fids, needs, strict=True)
    )
    return with_added(snap, *functions), held, functions


def read_as_safe(
    judgements: tuple[RegionJudgement, ...],
) -> tuple[RegionJudgement, ...]:
    """The judgements as the cell logic reads them: an excluded region that names
    no vulnerability is safe for every vulnerability a hazardous region names. The
    stored records keep the references as the model gave them."""
    named = tuple(
        sorted(
            {
                v
                for j in judgements
                if j.verdict == "hazardous"
                for v in j.vulnerabilities
            }
        )
    )
    return tuple(
        j.model_copy(update={"vulnerabilities": named})
        if j.verdict == "excluded" and not j.vulnerabilities
        else j
        for j in judgements
    )


def cells_of(
    table: ContextTable, judgements: tuple[RegionJudgement, ...]
) -> tuple[CellAssessment, ...]:
    """The cells of the table, one per row, type, vulnerability and partition.
    They are worked out again for each run and not stored."""
    named = tuple(sorted({v for j in judgements for v in j.vulnerabilities}))
    return expand_cells(table, judgements, named)


def add_conflicts(
    snap: Snapshot,
    table: ContextTable,
    cells: tuple[CellAssessment, ...],
    functions: tuple[FunctionJudgement, ...],
    run: ProvenanceRef,
) -> tuple[Snapshot, tuple[ControlConflict, ...]]:
    """Thomas's conflicts of the table (Eq. 3 and Eq. 5)."""
    found = renumbered(
        snap, "ControlConflict", control_conflicts(table, cells, functions), run
    )
    return with_added(snap, *found), found


# Names, seeds and statements.


def _event_name(snap: Snapshot, uca: UCA) -> str | None:
    spec = uca.timing if uca.timing is not None else uca.duration
    record = (
        None
        if spec is None or spec.reference is None
        else find(snap, spec.reference.ref)
    )
    if isinstance(record, Variable):
        return _words(record.name)
    if isinstance(record, ControlAction | InformationItem):
        return _words(record.label)
    return None


def labels_of(snap: Snapshot) -> tuple[tuple[str, str], ...]:
    """The name of each variable, to put a context in words."""
    return tuple((v.id, _words(v.name)) for v in snap.variables)


def named_parameters(
    held: tuple[RegionJudgement, ...], regions: tuple[RegionOut, ...]
) -> dict[str, str]:
    """The declared parameter each region judgement says deviates, by judgement id."""
    return {
        j.id: r.parameter_name
        for j, r in zip(held, regions, strict=True)
        if r.parameter_name is not None
    }


def _sole_param(action: ControlAction) -> list[str]:
    return [p.name for p in action.params] if len(action.params) == 1 else []


def _param_words(uca: UCA, action: ControlAction, named: dict[str, str]) -> str | None:
    """The parameters a parameter UCA is about: those its regions name, in region
    order and without repeats, or the action's only parameter."""
    said = [n for j, n in named.items() if j in uca.from_judgements]
    found = [_words(n) for n in dict.fromkeys(said or _sole_param(action))]
    return _listed(found) if found else None


def _listed(words: list[str]) -> str:
    """ "a", "a and b" or "a, b and c"."""
    head, last = words[:-1], words[-1]
    return f"{', '.join(head)} and {last}" if head else last


def names_for(
    snap: Snapshot, uca: UCA, action: ControlAction, named: dict[str, str]
) -> Names:
    """The words a UCA and its seeds are rendered with."""
    controller = controller_of(snap, action)
    name = "controller" if controller is None else strip_articles(controller.name)
    return Names(
        controller=f"The {name}",
        action=_words(action.label),
        context=render_context(uca.context, labels_of(snap)),
        other_action=_event_name(snap, uca),
        param=_param_words(uca, action, named),
    )


def _turned_on(snap: Snapshot, uca: UCA, action: ControlAction) -> tuple[Belief, ...]:
    """The beliefs of the issuers that the UCA turns on. An action with several
    issuers uses only the beliefs that represent a context variable."""
    held = tuple(b for b in snap.beliefs if b.holder in action.issuers)
    if len(action.issuers) < 2:
        return held
    context = {entry.var for entry in uca.context}
    return tuple(b for b in held if context & set(b.represents))


def flows_for(snap: Snapshot, uca: UCA, action: ControlAction) -> tuple[str, ...]:
    """The information flows that update a belief the UCA turns on."""
    named = {b.id for b in _turned_on(snap, uca, action)}
    return tuple(
        dict.fromkeys(u.flow for u in snap.belief_updates if u.belief in named)
    )


def _hops(snap: Snapshot, via: tuple[str, ...], recipient: str) -> tuple[str, ...]:
    end = find(snap, recipient)
    return (*via, *((end.id,) if isinstance(end, Entity) else ()))


def _flow_hops(snap: Snapshot, flow: ControlFlow) -> tuple[str, ...] | None:
    via, end = flow.via, flow.recipient
    if isinstance(via, Placeholder) or isinstance(end, Placeholder):
        return None
    return _hops(snap, via, end)


def _distinct_hops(found: tuple[tuple[str, ...] | None, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(h for hops in found for h in hops or ()))


def path_for(snap: Snapshot, action: ControlAction) -> tuple[str, ...] | None:
    """The entities the action passes, flow by flow; None when no flow carries it
    or a flow leaves its hops or its recipient open."""
    found = tuple(
        _flow_hops(snap, f) for f in snap.control_flows if f.action == action.id
    )
    if not found or None in found:
        return None
    return _distinct_hops(found)


def add_ucas(
    snap: Snapshot,
    w: Written,
    ucas: tuple[UCA, ...],
    run: ProvenanceRef,
    named: dict[str, str],
) -> tuple[Snapshot, tuple[UCA, ...]]:
    """The UCAs with ids and statements, and their controller constraints."""
    ids = new_ids(snap, "UCA", len(ucas))
    stated = tuple(
        u.model_copy(
            update={
                "id": i,
                "derived_from": (w.judge_ref, run),
                "statement": render_uca(u, names_for(snap, u, w.action, named)),
            }
        )
        for i, u in zip(ids, ucas, strict=True)
    )
    snap = with_added(snap, *stated)
    cids = new_ids(snap, "ControllerConstraint", len(stated))
    constraints = tuple(
        ControllerConstraint(
            id=c,
            derived_from=(run,),
            uca=u.id,
            statement=render_constraint(u, names_for(snap, u, w.action, named)),
        )
        for c, u in zip(cids, stated, strict=True)
    )
    return with_added(snap, *constraints), stated


def add_seeds(
    snap: Snapshot,
    action: ControlAction,
    ucas: tuple[UCA, ...],
    run: ProvenanceRef,
    named: dict[str, str],
) -> Snapshot:
    """The four seeds of each UCA, numbered in UCA order."""
    (first,) = new_ids(snap, "ScenarioSeed", 1)
    start = int(first.rsplit("-", 1)[1])
    path = path_for(snap, action)
    seeds = tuple(
        seed.model_copy(update={"derived_from": (run,)})
        for k, uca in enumerate(ucas)
        for seed in seed_scenarios(
            uca,
            names_for(snap, uca, action, named),
            flows_for(snap, uca, action),
            path,
            start + len(CAUSAL_CATEGORIES) * k,
        )
    )
    return with_added(snap, *seeds)


# Findings.


def _outcome(r: Rejection) -> str:
    if r.doubted:
        return "kept as given, but doubted"
    if r.demoted:
        return "kept as unresolved, to leave the cell an open question"
    return "kept as unresolved, not trusted as excluded" if r.kept else "dropped"


def gate_notes(action: str, rejected: tuple[Rejection, ...]) -> tuple[Note, ...]:
    """A note for each region a gate dropped or kept as unresolved."""
    return tuple(
        (
            "uca.contradictory_judgements" if r.doubted else "uca.gate_rejected",
            (action,),
            f"{action} {r.label} {_outcome(r)}: {r.reason}",
        )
        for r in rejected
    )


def selection_notes(
    action: str, reading: Reading, failed: str | None
) -> tuple[Note, ...]:
    """A note for each thing a context selection did that its reply did not say:
    a label read as its id, refs left out, refs cut, or the first candidates used
    because the reply gave no valid variable."""
    where = f"{action} selection"
    found: list[Note] = [
        ("reply.ref_label_stripped", (action,), f"{where}: read {old!r} as {new}")
        for old, new in reading.stripped
    ]
    if reading.dropped:
        found.append(
            (
                "uca.gate_rejected",
                (action,),
                f"{where}: {', '.join(reading.dropped)} left out (not a candidate "
                "variable, or chosen more than once)",
            )
        )
    if reading.cut:
        found.append(
            (
                "uca.gate_rejected",
                (action,),
                f"{where}: {', '.join(reading.cut)} cut, as only the first "
                f"{len(reading.refs)} chosen variables are used",
            )
        )
    if reading.fallback:
        why = failed or "the reply named no candidate variable"
        found.append(
            (
                "uca.gate_rejected",
                (action,),
                f"{where} gave no usable variable ({why}); the first candidates that "
                f"fit the row limit are used: {', '.join(reading.refs)}",
            )
        )
    return tuple(found)


def trimmed_notes(w: Written) -> tuple[Note, ...]:
    """A note when the table was cut to fit the row limit."""
    if not w.trimmed:
        return ()
    return (
        (
            "uca.gate_rejected",
            (w.action.id,),
            f"{w.action.id} selection cut: {', '.join(w.trimmed)} left out so the "
            "table fits the row limit",
        ),
    )


def dropped_notes(snap: Snapshot, dropped: tuple[UCA, ...]) -> tuple[Note, ...]:
    """A note for each UCA the cap on unresolved bounds dropped."""
    labels = labels_of(snap)
    return tuple(
        (
            "uca.gate_rejected",
            (u.action,),
            f"{u.action} {u.type} UCA when "
            f"{render_context(u.context, labels) or 'always'} "
            "dropped: another UCA with the same type and vulnerabilities already "
            "leaves its bound unresolved",
        )
        for u in dropped
    )


def _unconditional_claims(
    regions: tuple[RegionOut, ...], held: tuple[RegionJudgement, ...]
) -> dict[str, str]:
    """The justification of each hazardous region called unconditional, by id."""
    return {
        h.id: r.unconditional_reason or ""
        for r, h in zip(regions, held, strict=True)
        if r.unconditional and r.verdict == "hazardous" and not h.cube
    }


def unconditional_notes(
    regions: tuple[RegionOut, ...],
    held: tuple[RegionJudgement, ...],
    ucas: tuple[UCA, ...],
) -> tuple[Note, ...]:
    """A note for each UCA that such a region produced, quoting the justification
    so a reviewer can check it."""
    claims = _unconditional_claims(regions, held)
    found = ((u, claims.keys() & set(u.from_judgements)) for u in ucas)
    return tuple(
        (
            "uca.unconditional_claimed",
            (u.id, u.action),
            f"{u.id} holds in every context, by the model's claim: {claims[min(ids)]}",
        )
        for u, ids in found
        if ids
    )


def conflict_notes(
    snap: Snapshot, table: ContextTable, conflicts: tuple[ControlConflict, ...]
) -> tuple[Note, ...]:
    """A note for each control conflict."""
    labels = labels_of(snap)
    rules = {
        "act_and_inaction": "uca.control_conflict",
        "function_and_vulnerability": "uca.functional_conflict",
    }
    return tuple(
        (
            rules[c.kind],
            (table.action, table.id),
            f"{c.kind.replace('_', ' ')} in {table.id} when "
            f"{render_context(c.context, labels) or 'every row'}",
        )
        for c in conflicts
    )


def contradiction_notes(
    table: ContextTable, judgements: tuple[RegionJudgement, ...]
) -> tuple[Note, ...]:
    """A note for each (type, vulnerability) that a hazardous and an excluded
    region both claim in some row."""
    pairs = Counter((t, v) for _, t, v, _ in contradictions(table, judgements))
    return tuple(
        (
            "uca.contradictory_judgements",
            (table.action, table.id),
            f"{type_} for {vuln} is both hazardous and excluded in {rows} rows "
            f"of {table.id}",
        )
        for (type_, vuln), rows in sorted(pairs.items())
    )


def inversion_notes(
    snap: Snapshot, table: ContextTable, cells: tuple[CellAssessment, ...]
) -> tuple[Note, ...]:
    """A note for each stronger state judged hazardous where a weaker state of the
    same variable is judged safe. The verdicts stay as they are."""
    names = {v.id: _words(v.name) for v in snap.variables}
    found = monotonicity_inversions(table, cells, orders_of(snap, table.columns))
    return tuple(
        (
            "uca.monotonicity_inversion",
            (table.action, table.id, i.variable),
            f"{table.action} provided is excluded at "
            f"{names.get(i.variable, i.variable)} {i.weaker} but hazardous at the "
            f"stronger {i.stronger} for {i.vulnerability} in {i.rows} pairs of "
            f"rows of {table.id}",
        )
        for i in found
    )


def unassessed_notes(
    table: ContextTable, cells: tuple[CellAssessment, ...]
) -> tuple[Note, ...]:
    """A note for each type that has cells no region decides."""
    counts = Counter(c.type for c in cells if c.verdict == "unassessed")
    return tuple(
        (
            "uca.unassessed_cells",
            (table.action, table.id),
            f"{n} cells of {type_} in {table.id} are unassessed: no region "
            "decides them",
        )
        for type_, n in sorted(counts.items())
    )


def left_out_notes(snap: Snapshot, action: ControlAction) -> tuple[Note, ...]:
    """A note for each variable of the controller that no column could use."""
    return tuple(
        (
            "uca.domain_unknown",
            (action.id, var),
            f"{var} is not in the table of {action.id}: {why}",
        )
        for var, why in left_out(snap, action)
    )


def run_record(
    run_id: str,
    w: Written,
    ucas: tuple[UCA, ...],
    findings: tuple[Finding, ...],
) -> DeterministicRun:
    """The deterministic run that derived the UCAs of one action."""
    basis = f"{w.judgement.model_dump_json()}|{w.columns}"
    return DeterministicRun(
        id=run_id,
        action=RUN_ACTION,
        subject=w.action.id,
        deps=QuestionDeps(),
        input_digest=hashlib.sha256(basis.encode()).hexdigest(),
        outcome="produced" if ucas else "no_output",
        outputs=tuple(u.id for u in ucas),
        findings=tuple(f.id for f in findings),
    )


def label_notes(action: str, pairs: tuple[tuple[str, str], ...]) -> tuple[Note, ...]:
    """A note for each context column read as the id its label starts with."""
    return tuple(
        (
            "reply.ref_label_stripped",
            (action,),
            f"{action} judgement: read {old!r} as {new}",
        )
        for old, new in pairs
    )


def write_action(snap: Snapshot, written: Written) -> Snapshot:
    """The snapshot with every record stage 4 derives for one action."""
    judgement, stripped = strip_context_labels(written.judgement, dict(written.columns))
    w = replace(
        written,
        judgement=judgement,
        notes=(*written.notes, *label_notes(written.action.id, stripped)),
    )
    (run_id,) = new_ids(snap, "DeterministicRun", 1)
    run = ProvenanceRef(kind="deterministic", ref=run_id, rev=0)
    needs, spurned = apply_need_gates(
        w.judgement.function_needs,
        dict(w.columns),
        tuple(f.id for f in snap.system_functions),
    )
    reply = Reply(
        action=w.action.id,
        continuous=w.action.temporality == "continuous",
        parameters=tuple(p.name for p in w.action.params),
        regions=w.judgement.regions,
        needs=needs,
        inbound_events=inbound_events(snap, w.action),
        inbound_triggers=inbound_triggers(snap, w.action),
        forbidden_events=envelope_of(snap, w.action.id).downstream_forbidden,
    )
    kept, rejected = apply_region_gates(w.judgement.regions, dict(w.columns), reply)
    snap, table = add_table(snap, w)
    snap, held, functions = add_judgements(snap, w, table, kept, needs)
    read = read_as_safe(held)
    cells = cells_of(table, read)
    snap, conflicts = add_conflicts(snap, table, cells, functions, run)
    named = named_parameters(held, kept)
    free = (
        infeasible_rows(w.columns, table_constraints(snap, w.action, w.columns))
        if table.coverage == "exhaustive"
        else frozenset()
    )
    drafts = derive_uca_drafts(table, cells, held, named, free)
    kept_ucas, dropped = cap_unspecified(dedup_ucas(drafts, named))
    snap, ucas = add_ucas(snap, w, kept_ucas, run, named)
    snap = add_seeds(snap, w.action, ucas, run, named)
    notes = (
        *left_out_notes(snap, w.action),
        *w.notes,
        *trimmed_notes(w),
        *gate_notes(w.action.id, (*rejected, *spurned)),
        *dropped_notes(snap, dropped),
        *unconditional_notes(kept, held, ucas),
        *conflict_notes(snap, table, conflicts),
        *contradiction_notes(table, read),
        *unassessed_notes(table, cells),
        *inversion_notes(snap, table, cells),
    )
    findings = make_findings(snap, (run,), notes)
    snap = with_added(snap, *findings)
    return with_added(snap, run_record(run_id, w, ucas, findings))
