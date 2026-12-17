"""Stage 1 validators: references, the root gate, the scope gate, merges and caps.

`problems` lists what the model can fix by replying again. `scope_problems` is
the scope-exclusion consistency gate, asked at most once. `consolidate` applies
the deterministic merges and the soft caps; none of them calls the model.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from asago_stpa.model.base import EvidenceRef, Frozen, ProvenanceRef
from asago_stpa.model.findings import RULES, SEVERITIES, Finding
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.aliases import resolved
from asago_stpa.pipeline.alloc import new_ids
from asago_stpa.pipeline.schemas.s1 import (
    ExclusionOut,
    LossOut,
    RiskDispositionOut,
    Stage1CoreOutput,
    Stage1DispositionsOutput,
    Stage1Output,
    SystemConstraintOut,
    VulnerabilityOut,
)
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.validators.common import (
    blank_problems,
    cluster,
    normalise,
    repeated,
    union_ordered,
    unknown_refs,
)

STOP_WORDS = frozenset(
    "a an the of to in for and or by from that is are as with on at it its be".split()
)
STEM_LENGTH = 6
# A loss restates an excluded risk when it holds this share of the risk name's
# word stems, and at least two of them.
RESTATES_SHARE = 2 / 3
MIN_STEMS = 2
CHECKED_LISTS = (
    "stakeholders",
    "values",
    "losses",
    "vulnerabilities",
    "system_constraints",
    "system_functions",
)


class Identified(Protocol):
    temp_id: str


@dataclass(frozen=True)
class Note:
    """A finding to record: the rule, the elements it concerns and the message."""

    rule: str
    subjects: tuple[str, ...]
    message: str


def provenance_of(answer: str | None) -> tuple[ProvenanceRef, ...]:
    """The `derived_from` of a record the answer `answer` produced."""
    if answer is None:
        return ()
    return (ProvenanceRef(kind="answer", ref=answer, rev=0),)


def answer_of(snap: Snapshot, key: QuestionKey) -> str | None:
    """The id of the answer bound to the question `key`, if it was answered."""
    return next((q.answer for q in snap.questions if q.key == key), None)


def evidence_of(spans: Iterable[str]) -> tuple[EvidenceRef, ...]:
    return tuple(EvidenceRef(kind="span", ref=s) for s in spans)


def basis_of(spans: Sequence[str]) -> str:
    """`source` when spans back the claim, else `inference`."""
    return "source" if spans else "inference"


def findings_of(
    snap: Snapshot, notes: Sequence[Note], derived: tuple[ProvenanceRef, ...]
) -> tuple[Finding, ...]:
    """One open finding per note, with the next finding ids."""
    kinds = {r.name: r.kind for r in RULES}
    severities = dict(SEVERITIES)
    ids = new_ids(snap, "Finding", len(notes))
    return tuple(
        Finding(
            id=i,
            derived_from=derived,
            rule=n.rule,
            kind=kinds[n.rule],
            severity=severities[kinds[n.rule]],
            subjects=n.subjects,
            status="open",
            message=n.message,
        )
        for i, n in zip(ids, notes, strict=True)
    )


# Checks the model can fix by replying again.


def spans_of(out: Stage1Output) -> Iterable[str]:
    """Every span id the reply cites."""
    scope = out.scope
    yield from scope.spans
    for exclusion in scope.exclusions:
        yield from exclusion.spans
    for name in CHECKED_LISTS:
        for item in getattr(out, name):
            yield from item.spans
    for disposition in out.risk_dispositions:
        yield from disposition.spans


def span_problems(out: Stage1Output, known: frozenset[str]) -> tuple[str, ...]:
    bad = unknown_refs(spans_of(out), known)
    return (
        f"Cite only span ids from the input; {', '.join(bad)} do not exist.",
    ) * bool(bad)


def duplicate_problems(out: Stage1Output) -> tuple[str, ...]:
    found = tuple(
        f"{name}: temp_id {dup} is used twice."
        for name in CHECKED_LISTS
        for dup in repeated(i.temp_id for i in getattr(out, name))
    )
    return found


def dangling(label: str, used: Iterable[str], known: Iterable[str]) -> tuple[str, ...]:
    held = tuple(known)
    missing = unknown_refs(used, frozenset(held))
    if not missing:
        return ()
    options = ", ".join(held) if held else "none"
    return (
        f"{label} names {', '.join(missing)}, which the reply does not define. "
        f"Use only ids the reply defines for that list (defined: {options}).",
    )


def reference_problems(out: Stage1Output) -> tuple[str, ...]:
    ids = {name: [i.temp_id for i in getattr(out, name)] for name in CHECKED_LISTS}
    return (
        *dangling(
            "values.stakeholder_ref",
            (v.stakeholder_ref for v in out.values),
            ids["stakeholders"],
        ),
        *dangling(
            "losses.value_refs",
            (r for x in out.losses for r in x.value_refs),
            ids["values"],
        ),
        *vulnerability_ref_problems(out, ids),
    )


def vulnerability_ref_problems(
    out: Stage1Output, ids: dict[str, list[str]]
) -> tuple[str, ...]:
    return (
        *dangling(
            "risk_dispositions.loss_refs",
            (r for d in out.risk_dispositions for r in d.loss_refs),
            ids["losses"],
        ),
        *dangling(
            "vulnerabilities.loss_refs",
            (r for v in out.vulnerabilities for r in v.loss_refs),
            ids["losses"],
        ),
        *constraint_ref_problems(out, ids),
    )


def constraint_ref_problems(
    out: Stage1Output, ids: dict[str, list[str]]
) -> tuple[str, ...]:
    return (
        *dangling(
            "system_constraints.vulnerability_ref",
            (c.vulnerability_ref for c in out.system_constraints),
            ids["vulnerabilities"],
        ),
        *dangling(
            "system_functions.goal_refs",
            (r for f in out.system_functions for r in f.goal_refs),
            ids["values"],
        ),
    )


def disposition_problem(d: RiskDispositionOut) -> tuple[str, ...]:
    if d.status == "expressed" and not d.loss_refs:
        return (f"{d.risk_id} is expressed but names no loss.",)
    if d.status == "outside_boundary" and (d.loss_refs or not d.reason):
        return (
            f"{d.risk_id} is outside the boundary: give a reason and no loss_refs.",
        )
    return ()


def unaliased(out: Stage1Output, real: Mapping[str, str]) -> Stage1Output:
    """`out` with each risk alias replaced by the risk id it stands for."""
    exclusions = tuple(
        e.model_copy(update={"risk_ids": resolved(e.risk_ids, real)})
        for e in out.scope.exclusions
    )
    dispositions = tuple(
        d.model_copy(update={"risk_id": real.get(d.risk_id, d.risk_id)})
        for d in out.risk_dispositions
    )
    return out.model_copy(
        update={
            "scope": out.scope.model_copy(update={"exclusions": exclusions}),
            "risk_dispositions": dispositions,
        }
    )


def coverage_problems(out: Stage1Output, risks: Sequence[str]) -> tuple[str, ...]:
    return coverage_of(out.risk_dispositions, risks)


def coverage_of(
    dispositions: Sequence[RiskDispositionOut], risks: Sequence[str]
) -> tuple[str, ...]:
    """What keeps `dispositions` from holding each of `risks` exactly once."""
    held = [d.risk_id for d in dispositions]
    missing = tuple(r for r in risks if r not in held)
    extra = unknown_refs(held, frozenset(risks))
    return (
        *(
            (
                "risk_dispositions must hold every input risk; missing "
                + ", ".join(missing),
            )
            * bool(missing)
        ),
        *(("risk_dispositions names unknown risks " + ", ".join(extra),) * bool(extra)),
        *(f"risk_dispositions repeats {r}." for r in repeated(held)),
        *(p for d in dispositions for p in disposition_problem(d)),
    )


def root_problems(out: Stage1Output) -> tuple[str, ...]:
    """The non-empty root gate: purpose, a loss, a vulnerability, a constraint."""
    empty = (
        ("purpose", bool(out.scope.purpose.strip())),
        ("losses", bool(out.losses)),
        ("vulnerabilities", bool(out.vulnerabilities)),
        ("system_constraints", bool(out.system_constraints)),
    )
    unlinked = tuple(v.temp_id for v in out.vulnerabilities if not v.loss_refs)
    return (
        *(f"{name} is empty; Step 1 needs it." for name, ok in empty if not ok),
        *(f"vulnerability {v} names no loss." for v in unlinked),
    )


def text_problems(out: Stage1Output) -> tuple[str, ...]:
    """Each statement field of the reply must hold text."""
    return (
        *blank_problems(
            "exclusions.text",
            ((str(i), e.text) for i, e in enumerate(out.scope.exclusions, 1)),
        ),
        *blank_problems(
            "stakeholders.name", ((s.temp_id, s.name) for s in out.stakeholders)
        ),
        *blank_problems(
            "values.description", ((v.temp_id, v.description) for v in out.values)
        ),
        *blank_problems(
            "losses.statement", ((x.temp_id, x.statement) for x in out.losses)
        ),
        *blank_problems(
            "vulnerabilities.condition",
            ((v.temp_id, v.condition) for v in out.vulnerabilities),
        ),
        *blank_problems(
            "system_constraints.text",
            ((c.temp_id, c.text) for c in out.system_constraints),
        ),
        *blank_problems(
            "system_functions.description",
            ((f.temp_id, f.description) for f in out.system_functions),
        ),
    )


def problems(
    out: Stage1Output, known_spans: frozenset[str], risks: Sequence[str]
) -> tuple[str, ...]:
    """Everything a reply must satisfy before it is used."""
    return (
        *span_problems(out, known_spans),
        *text_problems(out),
        *duplicate_problems(out),
        *reference_problems(out),
        *coverage_problems(out, risks),
        *root_problems(out),
    )


# The batched form: the purpose without dispositions, then one reply per batch.


def widened(core: Stage1CoreOutput) -> Stage1Output:
    """`core` as a full reply with no dispositions."""
    held = {name: getattr(core, name) for name in Stage1CoreOutput.model_fields}
    return Stage1Output(**held, risk_dispositions=())


def exclusion_id_problems(
    out: Stage1CoreOutput, risks: Sequence[str]
) -> tuple[str, ...]:
    named = union_ordered(*(e.risk_ids for e in out.scope.exclusions))
    bad = unknown_refs(named, frozenset(risks))
    return (f"scope.exclusions names unknown risks {', '.join(bad)}.",) * bool(bad)


def core_problems(
    out: Stage1CoreOutput, known_spans: frozenset[str], risks: Sequence[str]
) -> tuple[str, ...]:
    """Everything a reply without dispositions must satisfy before it is used."""
    full = widened(out)
    return (
        *span_problems(full, known_spans),
        *text_problems(full),
        *duplicate_problems(full),
        *reference_problems(full),
        *root_problems(full),
        *exclusion_id_problems(out, risks),
    )


def status_problems(
    dispositions: Sequence[RiskDispositionOut], excluded: frozenset[str]
) -> tuple[str, ...]:
    """A batch may not put a risk outside the boundary that no exclusion lists.
    The status of a listed risk is not asked: `settled_exclusions` sets it."""
    return tuple(
        f"{d.risk_id} is not listed in scope.exclusions, so its status must be "
        "expressed."
        for d in dispositions
        if d.status == "outside_boundary" and d.risk_id not in excluded
    )


def settled_exclusions(
    dispositions: Sequence[RiskDispositionOut], exclusions: Sequence[ExclusionOut]
) -> tuple[RiskDispositionOut, ...]:
    """The dispositions with every risk an exclusion lists outside the boundary.
    The scope already decides that status, so the batch reply does not. The
    reason stays the batch's own, else it is the exclusion's."""
    why = {r: e.reason for e in reversed(exclusions) for r in e.risk_ids}
    return tuple(
        d.model_copy(
            update={
                "status": "outside_boundary",
                "loss_refs": (),
                "reason": d.reason or why[d.risk_id],
            }
        )
        if d.risk_id in why
        else d
        for d in dispositions
    )


def batch_problems(
    out: Stage1DispositionsOutput,
    known_spans: frozenset[str],
    batch: Sequence[str],
    losses: Sequence[str],
    excluded: frozenset[str],
) -> tuple[str, ...]:
    """Everything the dispositions of one batch of risks must satisfy."""
    held = out.risk_dispositions
    bad_spans = unknown_refs((s for d in held for s in d.spans), known_spans)
    cited = f"Cite only span ids from the input; {', '.join(bad_spans)} do not exist."
    used = (r for d in held for r in d.loss_refs)
    return (
        *(cited,) * bool(bad_spans),
        *coverage_of(held, batch),
        *dangling_losses(used, losses),
        *status_problems(
            tuple(d for d in held if d.risk_id in batch), excluded & frozenset(batch)
        ),
    )


def dangling_losses(used: Iterable[str], losses: Sequence[str]) -> tuple[str, ...]:
    missing = unknown_refs(used, frozenset(losses))
    return (
        f"risk_dispositions.loss_refs names {', '.join(missing)}, which are not "
        f"established losses. Use only: {', '.join(losses)}.",
    ) * bool(missing)


def merged_batches(
    batches: Sequence[Sequence[str]],
    replies: Sequence[Stage1DispositionsOutput],
    exclusions: Sequence[ExclusionOut] = (),
) -> tuple[RiskDispositionOut, ...]:
    """The dispositions of every batch in input order of the risks, with the
    listed risks outside the boundary."""
    return settled_exclusions(
        tuple(
            d
            for batch, reply in zip(batches, replies, strict=True)
            for d in sorted(
                reply.risk_dispositions, key=lambda x: batch.index(x.risk_id)
            )
        ),
        exclusions,
    )


# The scope-exclusion consistency gate.


def stems(text: str) -> frozenset[str]:
    """The word stems of `text` without short and stop words."""
    return frozenset(
        w[:STEM_LENGTH]
        for w in normalise(text).split()
        if len(w) > 2 and w not in STOP_WORDS
    )


def restates(text: str, name: str) -> bool:
    """Whether `text` carries enough of the stems of the risk `name`."""
    wanted = stems(name)
    shared = len(wanted & stems(text))
    return (
        len(wanted) >= MIN_STEMS
        and shared >= MIN_STEMS
        and shared / len(wanted) >= RESTATES_SHARE
    )


def excluded_risks(out: Stage1Output) -> tuple[str, ...]:
    return tuple(
        d.risk_id for d in out.risk_dispositions if d.status == "outside_boundary"
    )


def exclusion_problems(out: Stage1Output) -> tuple[str, ...]:
    """Outside-boundary risks and the scope exclusions must name each other."""
    listed = union_ordered(r for e in out.scope.exclusions for r in e.risk_ids)
    outside = excluded_risks(out)
    return (*unlisted_problems(outside, listed), *listed_problems(out, listed, outside))


def unlisted_problems(outside: Sequence[str], listed: Sequence[str]) -> tuple[str, ...]:
    return tuple(
        f"{r} is outside the boundary but no scope.exclusions entry lists it "
        "in risk_ids."
        for r in outside
        if r not in listed
    )


def listed_problems(
    out: Stage1Output, listed: Sequence[str], outside: Sequence[str]
) -> tuple[str, ...]:
    known = {d.risk_id for d in out.risk_dispositions}
    return tuple(
        f"scope.exclusions lists {r} but its disposition is not outside_boundary."
        for r in listed
        if r in known and r not in outside
    )


def expressing_losses(out: Stage1Output) -> frozenset[str]:
    """The losses an expressed risk names."""
    return frozenset(
        r for d in out.risk_dispositions if d.status == "expressed" for r in d.loss_refs
    )


def restating_texts(out: Stage1Output) -> Iterable[tuple[str, str]]:
    """(id, text) of each loss and vulnerability no expressed risk accounts for."""
    safe = expressing_losses(out)
    for loss in out.losses:
        if loss.temp_id not in safe:
            yield loss.temp_id, loss.statement
    for vuln in out.vulnerabilities:
        if not safe.issuperset(vuln.loss_refs):
            yield vuln.temp_id, vuln.condition


def restatement_problems(
    out: Stage1Output, names: Mapping[str, str]
) -> tuple[str, ...]:
    return tuple(
        f"{item} restates {risk} ({names[risk]}), which you excluded: "
        "bring the risk inside (expressed) or remove the loss or vulnerability."
        for risk in excluded_risks(out)
        if risk in names
        for item, text in restating_texts(out)
        if restates(text, names[risk])
    )


def scope_problems(out: Stage1Output, names: Mapping[str, str]) -> tuple[str, ...]:
    """What makes the scope contradict the losses, from risk id to risk name."""
    return (*exclusion_problems(out), *restatement_problems(out, names))


# Merges and caps.


def remapped(refs: Iterable[str], remap: Mapping[str, str]) -> tuple[str, ...]:
    return union_ordered(remap.get(r, r) for r in refs)


def merged[T: Identified](
    items: Sequence[T],
    text_of: Callable[[T], str],
    combine: Callable[[Sequence[T]], T],
    threshold: float,
) -> tuple[tuple[T, ...], dict[str, str]]:
    """Merge the items whose texts are alike: the kept items and the map from a
    dropped temp id to the temp id it merged into."""
    groups = cluster(items, text_of, threshold)
    kept = tuple(combine(tuple(items[i] for i in g)) for g in groups)
    remap = {items[i].temp_id: items[g[0]].temp_id for g in groups for i in g[1:]}
    return kept, remap


def combine_loss(group: Sequence[LossOut]) -> LossOut:
    return group[0].model_copy(
        update={
            "value_refs": union_ordered(*(g.value_refs for g in group)),
            "spans": union_ordered(*(g.spans for g in group)),
        }
    )


def combine_vulnerability(group: Sequence[VulnerabilityOut]) -> VulnerabilityOut:
    return group[0].model_copy(
        update={
            "loss_refs": union_ordered(*(g.loss_refs for g in group)),
            "spans": union_ordered(*(g.spans for g in group)),
        }
    )


def combine_first[T: Frozen](group: Sequence[T]) -> T:
    return group[0]


def merge_dispositions(
    items: Sequence[RiskDispositionOut], remap: Mapping[str, str]
) -> tuple[RiskDispositionOut, ...]:
    """One disposition per risk, with the losses renamed by `remap`."""
    by_risk: dict[str, list[RiskDispositionOut]] = {}
    for d in items:
        by_risk.setdefault(d.risk_id, []).append(d)
    return tuple(
        group[0].model_copy(
            update={
                "loss_refs": remapped((r for g in group for r in g.loss_refs), remap),
                "spans": union_ordered(*(g.spans for g in group)),
            }
        )
        for group in by_risk.values()
    )


def collapse_slots(
    items: Sequence[SystemConstraintOut], remap: Mapping[str, str]
) -> tuple[tuple[SystemConstraintOut, ...], tuple[str, ...]]:
    """One constraint per (vulnerability, role), the first in reply order, since
    its id comes from the vulnerability and the role. Returns the kept constraints
    and the temp ids of the distinct statements that lost their slot."""
    kept: dict[tuple[str, str], SystemConstraintOut] = {}
    lost: list[str] = []
    for item in items:
        mapped = item.model_copy(
            update={
                "vulnerability_ref": remap.get(
                    item.vulnerability_ref, item.vulnerability_ref
                )
            }
        )
        held = kept.setdefault((mapped.vulnerability_ref, mapped.role), mapped)
        if held is not mapped and normalise(held.text) != normalise(mapped.text):
            lost.append(item.temp_id)
    return tuple(kept.values()), tuple(lost)


@dataclass(frozen=True)
class Consolidated:
    output: Stage1Output
    capped: tuple[str, ...]


def merged_output(
    out: Stage1Output, limits: Limits
) -> tuple[Stage1Output, tuple[str, ...]]:
    """`out` with duplicate losses, vulnerabilities and constraints merged."""
    losses, loss_map = merged(
        out.losses, lambda x: x.statement, combine_loss, limits.dedup_jaccard
    )
    vulns = tuple(
        v.model_copy(update={"loss_refs": remapped(v.loss_refs, loss_map)})
        for v in out.vulnerabilities
    )
    vulns, vuln_map = merged(
        vulns, lambda x: x.condition, combine_vulnerability, limits.dedup_jaccard
    )
    constraints, lost = collapse_slots(out.system_constraints, vuln_map)
    merged_out = out.model_copy(
        update={
            "losses": losses,
            "vulnerabilities": vulns,
            "system_constraints": constraints,
            "risk_dispositions": merge_dispositions(out.risk_dispositions, loss_map),
        }
    )
    return merged_out, lost


def keep_loss_refs[T: Frozen](
    items: tuple[T, ...], live: frozenset[str]
) -> tuple[T, ...]:
    return tuple(
        i.model_copy(update={"loss_refs": tuple(r for r in i.loss_refs if r in live)})
        for i in items
    )


def prune_losses(out: Stage1Output, limit: int) -> tuple[Stage1Output, int]:
    """Keep the first `limit` losses and drop the references to the rest."""
    keep = tuple(x.temp_id for x in out.losses[:limit])
    live = frozenset(keep)
    return (
        out.model_copy(
            update={
                "losses": out.losses[:limit],
                "risk_dispositions": keep_loss_refs(out.risk_dispositions, live),
                "vulnerabilities": keep_loss_refs(out.vulnerabilities, live),
            }
        ),
        len(out.losses) - len(keep),
    )


def prune_vulnerabilities(out: Stage1Output, limit: int) -> tuple[Stage1Output, int]:
    """Keep the first `limit` vulnerabilities that still name a loss, and the
    constraints of the ones kept."""
    linked = tuple(v for v in out.vulnerabilities if v.loss_refs)[:limit]
    live = frozenset(v.temp_id for v in linked)
    constraints = tuple(
        c for c in out.system_constraints if c.vulnerability_ref in live
    )
    return (
        out.model_copy(
            update={"vulnerabilities": linked, "system_constraints": constraints}
        ),
        len(out.vulnerabilities) - len(linked),
    )


def cap_constraints(out: Stage1Output, limit: int) -> tuple[Stage1Output, int]:
    dropped = max(len(out.system_constraints) - limit, 0)
    return out.model_copy(
        update={"system_constraints": out.system_constraints[:limit]}
    ), dropped


def capped_output(
    out: Stage1Output, limits: Limits
) -> tuple[Stage1Output, tuple[str, ...]]:
    """`out` within the soft caps, and what each cap cut."""
    out, lost_losses = prune_losses(out, limits.max_losses)
    out, lost_vulns = prune_vulnerabilities(out, limits.max_vulnerabilities)
    out, lost_constraints = cap_constraints(out, limits.max_constraints)
    counts = (
        ("losses", lost_losses, limits.max_losses),
        ("vulnerabilities", lost_vulns, limits.max_vulnerabilities),
        ("constraints", lost_constraints, limits.max_constraints),
    )
    return out, tuple(
        f"{name}: {n} beyond the cap of {cap} were not kept"
        for name, n, cap in counts
        if n
    )


def consolidate(out: Stage1Output, limits: Limits) -> Consolidated:
    """Merge natural-key duplicates, then apply the soft caps."""
    merged_out, lost = merged_output(out, limits)
    capped, notes = capped_output(merged_out, limits)
    extra = (
        f"constraints: {len(lost)} further statements for a vulnerability and role "
        "already held were not kept",
    ) * bool(lost)
    return Consolidated(capped, (*notes, *extra))
