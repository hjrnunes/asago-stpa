"""Stage 5 prompts: one call analyses one unsafe control action.

The user prompt holds the frozen slice for that action only: the action, its
seeds, its controller constraint, the controller's beliefs, flows and claims, and
the sentences those records cite. The system prompt holds the Handbook
obligations and the reply format.
"""

import json
from collections.abc import Callable, Iterable
from typing import Any

from asago_stpa.logic.claim_state import standings
from asago_stpa.logic.confidentiality import LeakPath, leak_paths
from asago_stpa.logic.fsm import (
    CausalChainHint,
    backward_causal_chains,
    reachability,
    witness_for,
)
from asago_stpa.logic.ownership import agent_owned_loci
from asago_stpa.logic.taint import direct_untrusted_flows, indirect_untrusted_flows
from asago_stpa.model.base import Duration, Record
from asago_stpa.model.claims import Claim, FreshnessValue
from asago_stpa.model.snapshot import Snapshot, find, get
from asago_stpa.model.structure import (
    Belief,
    BeliefUpdate,
    ControlAction,
    ControlFlow,
    Entity,
    InformationFlow,
    InformationItem,
    Responsibility,
)
from asago_stpa.model.ucas import UCA
from asago_stpa.pipeline.prompts.render import render
from asago_stpa.pipeline.prompts.s2 import render_agent_test
from asago_stpa.pipeline.prompts.s5_places import (
    cited_spans,
    scoped_places,
    source_records,
)
from asago_stpa.pipeline.validators.s5 import Slice
from asago_stpa.pipeline.validators.s5 import beliefs_of as _beliefs
from asago_stpa.pipeline.validators.s5 import issuers_of as _issuers
from asago_stpa.pipeline.validators.s5 import updates_of as _updates
from asago_stpa.vocabulary.load import render_observables

SYSTEM = render(
    "s5_uca_system.j2",
    vocabulary=render_agent_test(),
    observables=render_observables(),
)


def _named(snap: Snapshot, ref: object) -> str:
    """A ref with the name or label of the record it points at: "E-2 mailbox"."""
    if not isinstance(ref, str):
        return "unknown"
    record = find(snap, ref)
    text = getattr(record, "name", None) or getattr(record, "label", None)
    return f"{ref} {text}" if text else ref


def _text(snap: Snapshot, ref: object) -> str:
    """The name or label of the record a ref points at; the ref when it has none."""
    record = find(snap, ref) if isinstance(ref, str) else None
    text = getattr(record, "name", None) or getattr(record, "label", None)
    return text or (ref if isinstance(ref, str) else "unknown")


def _tagged(snap: Snapshot, ref: object) -> str:
    """A ref the way a sentence names it: "accounts mailbox (E-3)"."""
    text = _text(snap, ref)
    return f"{text} ({ref})" if isinstance(ref, str) and text != ref else text


def _named_all(snap: Snapshot, refs: Iterable[str]) -> str:
    return ", ".join(_named(snap, r) for r in refs)


def _line(record: Record, text: str) -> str:
    return f"{record.id}: {text}"


def _cube(snap: Snapshot, uca: UCA) -> str:
    parts = []
    for entry in uca.context:
        var = get(snap, entry.var)
        parts.append(
            f"{entry.var} ({getattr(var, 'name', '?')}) in {sorted(entry.values)}"
        )
    return "; ".join(parts) or "no context variable"


def _vulnerabilities(snap: Snapshot, uca: UCA) -> list[str]:
    return [
        _line(v, v.condition)
        for v in snap.vulnerabilities
        if v.id in uca.vulnerabilities
    ]


def _constraint(snap: Snapshot, uca: UCA) -> str:
    texts = (c.statement for c in snap.controller_constraints if c.uca == uca.id)
    return " ".join(texts) or "none"


def _stance(occurs: bool) -> str:
    return "the UCA occurs" if occurs else "the UCA is prevented"


def _seed_lines(snap: Snapshot, uca: UCA) -> list[str]:
    seeds = sorted(
        (s for s in snap.seeds if s.derived_from_uca == uca.id), key=lambda s: s.id
    )
    return [f"{s.causal_category} ({_stance(s.uca_occurs)})" for s in seeds]


def _duty_lines(snap: Snapshot, uca: UCA) -> list[str]:
    issuers = set(_issuers(snap, uca))
    return [_line(r, r.statement) for r in snap.responsibilities if r.id in issuers]


def _belief_lines(snap: Snapshot, uca: UCA) -> list[str]:
    return [
        _line(b, f"{b.category} of {_named_all(snap, b.represents)}")
        for b in _beliefs(snap, uca)
    ]


def _untrusted_lines(snap: Snapshot, flows: Iterable[InformationFlow]) -> list[str]:
    return [
        f"{f.id}: {_text(snap, f.item)} "
        f"({_named(snap, f.source)} -> {_named(snap, f.sink)})"
        for f in flows
    ]


_BREACH = {
    "sensitivity_breach": "too sensitive for the recipient",
    "cross_scope_breach": "data of a scope the recipient may not see",
    "both": "too sensitive and of a scope the recipient may not see",
}


def _leak_line(snap: Snapshot, p: LeakPath) -> str:
    return (
        f"{p.source_flow}: {p.item_id} {p.item_label} "
        f"({p.sensitivity}, {p.scope.replace('_', ' ')}; from "
        f"{_named(snap, p.source_entity)}) -> {p.sink_action} to "
        f"{_named(snap, p.sink_recipient)}: {_BREACH[p.violation_kind]}"
    )


def _leak_lines(snap: Snapshot, uca: UCA) -> list[str]:
    return [_leak_line(snap, p) for p in leak_paths(snap, uca)]


def _chain_line(h: CausalChainHint) -> str:
    taint = ""
    if h.taint_channels:
        taint = f"; outsider content reaches it by {', '.join(h.taint_channels)}"
    return (
        f"{h.writer_action} {h.writer_label} ({h.writer_scope}) writes "
        f"{h.variable} ({h.variable_name}) = {', '.join(h.written_values)}, "
        f"before {h.reader_action} reads it{taint}"
    )


def _witness_lines(snap: Snapshot, uca: UCA) -> list[str]:
    run = witness_for(snap, uca, reachability(snap))
    if not run:
        return []
    steps = ", then ".join(f"{a} {get(snap, a).label}" for a in run)
    return [
        f"Shortest run of actions from the start of a session to the state this "
        f"context names: {steps}, then {uca.action} (the actions the model "
        f"records as writing that state)"
    ]


def _chain_lines(snap: Snapshot, uca: UCA) -> list[str]:
    hints = [_chain_line(h) for h in backward_causal_chains(snap, uca)]
    return _witness_lines(snap, uca) + hints


def _flow_lines(snap: Snapshot, uca: UCA) -> list[str]:
    flows = {f.id: f for f in snap.information_flows}
    lines = []
    for u in _updates(snap, _beliefs(snap, uca)):
        flow = flows.get(u.flow)
        where = (
            f"{_named(snap, flow.source)} -> {_named(snap, flow.sink)}" if flow else "?"
        )
        item = _text(snap, flow.item) if flow else "?"
        lines.append(f"{u.id}: {u.flow} ({item}; {where}) updates {u.belief}")
    return lines


def _duration(d: Duration | None) -> str | None:
    return None if d is None else f"{d.amount} {d.unit}"


def _freshness_fields(v: FreshnessValue) -> list[str]:
    fields = {
        "update_interval": _duration(v.update_interval),
        "max_observation_age": _duration(v.max_observation_age),
        "allowable_age": _duration(v.allowable_age),
        "validity_point": None if v.validity_point == "decision" else v.validity_point,
        "event_window": None if v.event_window == "unknown" else v.event_window,
        "revalidation": None if v.revalidation == "unknown" else v.revalidation,
    }
    guarantee = [] if v.update_guarantee == "unknown" else [v.update_guarantee]
    return guarantee + [f"{k}={x}" for k, x in fields.items() if x]


def _subject(snap: Snapshot, ref: str) -> str:
    record = find(snap, ref)
    if isinstance(record, BeliefUpdate):
        return f"{ref} (updates {_named(snap, record.belief)})"
    return _named(snap, ref)


def _spans_of(c: Claim) -> str:
    cited = [e.ref for e in c.evidence if e.kind == "span"]
    return f" ({', '.join(cited)})" if cited else ""


def _claim_text(snap: Snapshot, c: Claim) -> str | None:
    """A claim in plain words, without its id. None when it says nothing."""
    if isinstance(c.value, FreshnessValue):
        said = _freshness_fields(c.value)
        head = "Freshness" if c.polarity == "asserts" else "No such freshness"
        text = ", ".join(said) or c.rationale or ""
        return (
            f"{head} of {_subject(snap, c.subject)}: {text}{_spans_of(c)}"
            if text
            else None
        )
    value = json.dumps(
        c.value.model_dump(mode="json", exclude_none=True), sort_keys=True
    )
    return (
        f"{_subject(snap, c.subject)} {c.attribute} {c.polarity} {value}{_spans_of(c)}"
    )


def _claims_of(snap: Snapshot, uca: UCA) -> tuple[Claim, ...]:
    active = {cid for cid, state in standings(snap) if state == "active"}
    subjects = _claim_subjects(snap, uca)
    return tuple(
        c
        for c in snap.claims
        if c.id in active and c.subject in subjects and c.attribute != "domain"
    )


def _claim_subjects(snap: Snapshot, uca: UCA) -> set[str]:
    """What the claims shown may be about: the action, the beliefs, their updates
    and flows, and the context variables."""
    beliefs = _beliefs(snap, uca)
    updates = _updates(snap, beliefs)
    return {
        uca.action,
        *(b.id for b in beliefs),
        *(u.id for u in updates),
        *(u.flow for u in updates),
        *(e.var for e in uca.context),
    }


def _spans_cited(snap: Snapshot, uca: UCA, limit: int = 40) -> tuple[str, ...]:
    records = source_records(snap, uca, _claims_of(snap, uca))
    return cited_spans(records, limit)


def _sentence_lines(snap: Snapshot, uca: UCA, limit: int) -> list[str]:
    cited = set(_spans_cited(snap, uca, limit))
    chosen = [s for s in snap.spans if s.id in cited] or list(snap.spans[:limit])
    return [f"{s.id} ({s.document}): {s.text}" for s in chosen]


_LABELS: tuple[tuple[type[Record], Callable[[Snapshot, Any], str]], ...] = (
    (
        Entity,
        lambda s, r: (
            f"{r.name} ({r.kind}, {'inside' if r.in_boundary else 'outside'} boundary)"
        ),
    ),
    (ControlAction, lambda s, r: r.label),
    (
        ControlFlow,
        lambda s, r: (
            f"control path of {_tagged(s, r.action)} to {_tagged(s, r.recipient)}"
        ),
    ),
    (
        InformationFlow,
        lambda s, r: (
            f"{_tagged(s, r.item)} from {_tagged(s, r.source)} to {_tagged(s, r.sink)}"
        ),
    ),
    (InformationItem, lambda s, r: r.label),
    (Responsibility, lambda s, r: r.statement),
    (Belief, lambda s, r: f"belief about {_named_all(s, r.represents)}"),
    (
        BeliefUpdate,
        lambda s, r: (
            f"updates belief {r.belief} ({_belief_about(s, r.belief)}) via {r.flow}"
        ),
    ),
)


def _belief_about(snap: Snapshot, ref: str) -> str:
    record = find(snap, ref)
    names = getattr(record, "represents", ())
    return ", ".join(_text(snap, x) for x in names) or "no variable"


def _label(snap: Snapshot, record: Record) -> str:
    say = next((f for kind, f in _LABELS if isinstance(record, kind)), None)
    return f"{record.id}: {say(snap, record)}" if say else record.id


_SHOWN_ABOVE = (Responsibility, Belief, BeliefUpdate)


AGENT_TAG = "[agent]"
EXTERNAL_TAG = "[external]"


def _owner(locus: str, owned: frozenset[str]) -> str:
    return AGENT_TAG if locus in owned else EXTERNAL_TAG


def _listed_above(above: list[tuple[str, str]]) -> list[str]:
    """The ids shown above, grouped under their tag, as one line; none when empty."""
    groups = [
        f"{tag} {', '.join(i for i, t in above if t == tag)}"
        for tag in (AGENT_TAG, EXTERNAL_TAG)
        if any(t == tag for _, t in above)
    ]
    return [f"Listed above, also places: {'; '.join(groups)}"] if groups else []


def _loci_lines(snap: Snapshot, uca: UCA) -> list[str]:
    """One line for each place, except the duties, beliefs and updates that the
    controller and flow blocks above already list: those come as one line of ids."""
    places = scoped_places(snap, uca)
    owned = agent_owned_loci(snap)
    lines = [
        f"{_label(snap, r)} {_owner(r.id, owned)}"
        for r in places
        if not isinstance(r, _SHOWN_ABOVE)
    ]
    above = [(r.id, _owner(r.id, owned)) for r in places if isinstance(r, _SHOWN_ABOVE)]
    return [*lines, *_listed_above(above)]


def _claim_lines(snap: Snapshot, uca: UCA) -> list[str]:
    texts = (_claim_text(snap, c) for c in _claims_of(snap, uca))
    return [t for t in texts if t]


def user_prompt(snap: Snapshot, sl: Slice, span_limit: int = 40) -> str:
    """The prompt for one UCA: its slice of the frozen snapshot."""
    uca = get(snap, sl.uca)
    action = get(snap, uca.action)
    return render(
        "s5_uca_user.j2",
        uca=uca,
        action=action,
        cube=_cube(snap, uca),
        constraint=_constraint(snap, uca),
        vulns=_vulnerabilities(snap, uca),
        seeds=_seed_lines(snap, uca),
        duties=_duty_lines(snap, uca),
        beliefs=_belief_lines(snap, uca),
        flows=_flow_lines(snap, uca),
        untrusted_direct=_untrusted_lines(snap, direct_untrusted_flows(snap, uca)),
        untrusted_indirect=_untrusted_lines(snap, indirect_untrusted_flows(snap, uca)),
        leaks=_leak_lines(snap, uca),
        causal_chains=_chain_lines(snap, uca),
        claims=_claim_lines(snap, uca),
        loci=_loci_lines(snap, uca),
        sentences=_sentence_lines(snap, uca, span_limit),
    )
