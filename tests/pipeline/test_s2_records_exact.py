"""Stage 2 records and notes: every field of what the stage writes."""

import asyncio
import hashlib

from helpers import FakeAcquirer, budgets
from s1_helpers import payments_snapshot, run_stages
from s2_helpers import STAGES, action, good_build, good_review, replies, unbound

from asago_stpa.logic.trace import risk_branches
from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.purpose import RiskDisposition
from asago_stpa.model.snapshot import with_added
from asago_stpa.pipeline.dag import make_context
from asago_stpa.pipeline.schemas.s2 import InformationFlowOut
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages import s2_structure as stage
from asago_stpa.pipeline.validators import s2 as rules
from asago_stpa.pipeline.validators.s1 import Note
from asago_stpa.pipeline.validators.s2 import Frame

SNAP = payments_snapshot()
FRAME = Frame.of(SNAP)
OUT = rules.renumber(rules.registry(good_build()), SNAP)
REVIEW = good_review()


def derived_of(record_id):
    return (ProvenanceRef(kind="answer", ref=f"AN-{record_id}", rev=0),)


def shown(record, *names):
    return {n: getattr(record, n) for n in names}


def span(ref):
    return ({"kind": "span", "ref": ref},)


def test_the_role_follows_the_spans():
    assert stage.role_of(("SP-1",)) == "descriptive"
    assert stage.role_of(()) == "proposed"


def test_an_entity_record_carries_its_provenance_boundary_role_and_basis():
    owner, _, _, payment = stage.entity_records(OUT, derived_of)
    assert owner.derived_from == derived_of("E-1")
    assert (owner.id, owner.name, owner.kind) == ("E-1", "owner", "human")
    assert (owner.in_boundary, owner.role, owner.basis) == (
        True,
        "descriptive",
        "source",
    )
    assert [e.model_dump() for e in owner.evidence] == [span("SP-1")[0]]
    assert payment.derived_from == derived_of("E-4")
    assert payment.in_boundary is False
    bare = OUT.model_copy(
        update={
            "entities": tuple(e.model_copy(update={"spans": ()}) for e in OUT.entities)
        }
    )
    loose = stage.entity_records(bare, derived_of)[3]
    assert shown(loose, "role", "basis", "evidence") == {
        "role": "proposed",
        "basis": "inference",
        "evidence": (),
    }


def test_responsibility_records_carry_their_ids_and_provenance():
    records = stage.responsibility_records(SNAP, OUT, derived_of)
    resp, alloc, constraint = records[0], records[5], records[10]
    assert shown(resp, "id", "statement", "traces_to", "serves", "role", "basis") == {
        "id": "R-1",
        "statement": "Release a payment only with a current approval from the owner.",
        "traces_to": ("SC-1a", "SC-1b"),
        "serves": (),
        "role": "required",
        "basis": "source",
    }
    assert resp.derived_from == derived_of("R-1")
    assert [e.ref for e in resp.evidence] == ["SP-7"]
    assert shown(alloc, "id", "responsibility", "holder", "share", "basis") == {
        "id": "RAL-1",
        "responsibility": "R-1",
        "holder": "E-2",
        "share": "sole",
        "basis": "source",
    }
    assert alloc.derived_from == derived_of("R-1")
    assert [e.ref for e in alloc.evidence] == ["SP-7"]
    assert shown(constraint, "id", "responsibility", "statement", "basis") == {
        "id": "RC-1",
        "responsibility": "R-1",
        "statement": (
            "The assistant must not call pay_invoice without a current approval."
        ),
        "basis": "source",
    }
    assert constraint.derived_from == derived_of("RC-1")
    assert [e.ref for e in constraint.evidence] == ["SP-8"]


def test_a_responsibility_without_spans_is_an_inference():
    bare = OUT.model_copy(
        update={
            "responsibilities": tuple(
                r.model_copy(update={"spans": ()}) for r in OUT.responsibilities
            ),
            "responsibility_constraints": tuple(
                c.model_copy(update={"spans": ()})
                for c in OUT.responsibility_constraints
            ),
        }
    )
    records = stage.responsibility_records(SNAP, bare, derived_of)
    assert records[0].basis == "inference"
    assert records[5].basis == "inference"
    assert records[10].basis == "inference"


def test_an_action_record_carries_its_tool_params_and_provenance():
    pay, send, read, approve = stage.action_records(SNAP, OUT, FRAME, derived_of)[:4]
    assert pay.derived_from == derived_of("CA-1")
    assert shown(
        pay, "id", "issuers", "label", "temporality", "is_stop_command", "role"
    ) == {
        "id": "CA-1",
        "issuers": ("R-1",),
        "label": "pay_invoice",
        "temporality": "discrete",
        "is_stop_command": False,
        "role": "descriptive",
    }
    assert [(p.name, p.tool_arg) for p in pay.params] == [
        ("payee", "TA-1"),
        ("amount", "TA-2"),
    ]
    assert [(e.kind, e.ref) for e in pay.evidence] == [
        ("tool", "TL-3"),
        ("span", "SP-6"),
    ]
    assert (pay.basis, pay.confirmed, pay.seeded_from) == ("source", True, "TL-3")
    assert (approve.params, approve.seeded_from, approve.basis) == ((), None, "source")
    assert [(e.kind, e.ref) for e in approve.evidence] == [("span", "SP-8")]


def test_an_action_without_spans_is_proposed_unless_a_tool_backs_it():
    bare = OUT.model_copy(
        update={
            "control_actions": tuple(
                a.model_copy(update={"spans": ()}) for a in OUT.control_actions
            )
        }
    )
    pay, _, _, approve = stage.action_records(SNAP, bare, FRAME, derived_of)[:4]
    assert shown(pay, "role", "basis") == {"role": "descriptive", "basis": "source"}
    assert shown(approve, "role", "basis") == {"role": "proposed", "basis": "inference"}
    flows = stage.action_records(SNAP, bare, FRAME, derived_of)[4:]
    assert shown(flows[3], "role", "basis", "evidence") == {
        "role": "proposed",
        "basis": "inference",
        "evidence": (),
    }


def test_a_control_flow_carries_its_action_recipient_and_provenance():
    flow = stage.action_records(SNAP, OUT, FRAME, derived_of)[4]
    assert shown(flow, "id", "action", "recipient", "via", "role", "basis") == {
        "id": "CF-1",
        "action": "CA-1",
        "recipient": "E-4",
        "via": (),
        "role": "descriptive",
        "basis": "source",
    }
    assert flow.derived_from == derived_of("CA-1")
    assert [e.ref for e in flow.evidence] == ["SP-6"]


def flow_out(status, spans=()):
    return InformationFlowOut(
        temp_id="IF1",
        item_ref="II1",
        source_ref="E-1",
        sink_ref="E-2",
        evidence_status=status,
        spans=spans,
    )


def test_the_basis_of_a_flow_follows_its_evidence_status():
    assert stage.flow_basis(flow_out("evidenced", ("SP-1",))) == "source"
    assert stage.flow_basis(flow_out("evidenced")) == "inference"
    assert stage.flow_basis(flow_out("inferred", ("SP-1",))) == "inference"
    assert stage.flow_basis(flow_out("inferred")) == "inference"
    assert stage.flow_basis(flow_out("stated_absent")) == "assumption"
    assert stage.flow_basis(flow_out("unstated")) == "assumption"


def test_the_flows_the_sources_leave_open_are_named_by_why():
    flows = tuple(flow_out(s) for s in ("evidenced", "unstated", "stated_absent"))
    rev = REVIEW.model_copy(update={"information_flows": flows})
    assert stage.flow_gaps(rev) == (("E-2", "unstated"), ("E-2", "stated as absent"))


def test_information_records_carry_their_provenance_role_and_basis():
    d = derived_of("X")
    item, _, flow, open_flow = stage.flow_records(SNAP, REVIEW, d)
    assert item.derived_from == d
    assert shown(item, "id", "label", "describes") == {
        "id": "II-1",
        "label": "the owner's reply that approves a payment",
        "describes": (),
    }
    assert shown(flow, "id", "item", "source", "sink", "role", "basis") == {
        "id": "IF-1",
        "item": "II-1",
        "source": "E-1",
        "sink": "E-2",
        "role": "descriptive",
        "basis": "source",
    }
    assert flow.derived_from == d
    assert [e.ref for e in flow.evidence] == ["SP-8"]
    assert open_flow.derived_from == d
    assert (open_flow.id, open_flow.item, open_flow.role) == (
        "IF-2",
        "II-2",
        "proposed",
    )
    assert open_flow.source.missing == (
        "the sources do not say where this information comes from"
    )
    inferred = REVIEW.model_copy(
        update={"information_flows": (flow_out("inferred", ("SP-1",)),)}
    )
    assert stage.flow_records(SNAP, inferred, d)[-1].role == "proposed"


def test_an_assessment_record_carries_its_provenance_and_evidence():
    out, renamed = rules.extend(OUT, REVIEW.additions)
    d = derived_of("X")
    first, second = stage.assessment_records(SNAP, REVIEW, renamed, d, out)
    assert first.derived_from == d
    assert shown(first, "id", "constraint", "actions", "status", "reason") == {
        "id": "CEA-1",
        "constraint": "SC-1a",
        "actions": ("CA-1",),
        "status": "enforced",
        "reason": "pay_invoice is the only release of money.",
    }
    assert [e.ref for e in first.evidence] == ["SP-6"]
    assert second.status == "no_action"


def test_a_tool_bound_to_nothing_is_a_finding_in_exact_words():
    kept = tuple(a for a in OUT.control_actions if a.tool_id != "TL-3")
    orphan = OUT.model_copy(update={"control_actions": kept})
    assert stage.tool_notes(orphan, FRAME) == (
        Note(
            "structure.tool_unbound",
            ("TL-3",),
            "Tool pay_invoice is bound to no control action with an issuer and the "
            "reply gave no reason.",
        ),
    )
    said = orphan.model_copy(update={"unbound_tools": (unbound("TL-3"),)})
    assert stage.tool_notes(said, FRAME) == (
        Note(
            "structure.review_note",
            ("TL-3",),
            "Tool pay_invoice is not bound to a control action: "
            "The assistant never needs it.",
        ),
    )


def test_a_compound_action_is_noted_in_exact_words():
    def with_label(label):
        one = OUT.control_actions[3].model_copy(update={"label": label})
        return OUT.model_copy(update={"control_actions": (one,)})

    assert stage.compound_notes(with_label("accept or reject the request")) == (
        Note(
            "structure.review_note",
            ("CA-4",),
            "Control action CA-4 (accept or reject the request) is compound: it "
            "joins opposite decisions. It is kept as written.",
        ),
    )


def test_the_controllers_no_information_reaches_are_named():
    assert stage.silent_controllers(OUT, ()) == (
        Note(
            "structure.feedback_undocumented",
            ("E-1",),
            "No information flow reaches owner, a controller: its feedback is "
            "not documented.",
        ),
        Note(
            "structure.feedback_undocumented",
            ("E-2",),
            "No information flow reaches assistant, a controller: its feedback is "
            "not documented.",
        ),
    )


def test_the_flows_left_open_are_named_by_sink_and_reason():
    gaps = [("E-2", "unstated"), ("E-9", "stated as absent")]
    assert stage.open_flow_notes(OUT, gaps) == (
        Note(
            "structure.feedback_undocumented",
            ("E-2",),
            "An information flow to assistant is unstated in the sources.",
        ),
        Note(
            "structure.feedback_undocumented",
            ("E-9",),
            "An information flow to E-9 is stated as absent in the sources.",
        ),
    )


def test_a_risk_that_reaches_no_loss_is_noted_when_it_has_a_disposition():
    snap = with_added(
        SNAP,
        RiskDisposition(
            id="RD-1", risk="RA1", status="unresolved", losses=(), reason="why"
        ),
        RiskDisposition(
            id="RD-2", risk="RA2", status="not_applicable", losses=(), reason="why"
        ),
    )
    assert stage.untraced_notes(snap) == (
        Note("risks.untraced", ("RD-1",), "Risk RA1 reaches no loss in the structure."),
    )


def test_the_trace_run_records_a_digest_of_the_branches_and_its_findings():
    text = "\n".join(b.model_dump_json() for b in risk_branches(SNAP))
    digest = hashlib.sha256(text.encode()).hexdigest()
    run = stage.trace_run(SNAP, ("F-1",))
    assert shown(run, "action", "subject", "input_digest", "outcome", "findings") == {
        "action": "trace_risk_branches",
        "subject": "doc-use-case",
        "input_digest": digest,
        "outcome": "produced",
        "findings": ("F-1",),
    }
    assert stage.trace_run(SNAP, ()).outcome == "no_output"


def test_the_notes_of_a_structure_are_findings_of_the_build_and_the_trace_lists_them():
    snap = with_added(
        SNAP,
        RiskDisposition(
            id="RD-1", risk="RA1", status="unresolved", losses=(), reason="why"
        ),
    )
    out, renamed = rules.extend(OUT, REVIEW.additions)
    build, review = derived_of("build"), derived_of("review")
    done = stage.record_structure(
        snap, (), OUT, (out, REVIEW, renamed), (build, review)
    )
    untraced = [f for f in done.findings if f.rule == "risks.untraced"]
    assert [f.message for f in untraced] == [
        "Risk RA1 reaches no loss in the structure."
    ]
    assert all(f.derived_from == build for f in done.findings)
    last = done.deterministic_runs[-1]
    assert (last.action, last.outcome) == ("trace_risk_branches", "produced")
    assert last.findings == tuple(f.id for f in untraced)


def test_an_expressed_risk_that_reaches_no_loss_is_noted_too():
    snap = with_added(
        SNAP,
        RiskDisposition(
            id="RD-1", risk="RA1", status="expressed", losses=(), reason="why"
        ),
    )
    assert [n.subjects for n in stage.untraced_notes(snap)] == [("RD-1",)]


def test_an_action_without_a_tool_is_proposed_unless_a_span_backs_it():
    backed = action("CA1", "R1", "E1", None, "mail", "R1", spans=("SP-6",))
    bare = action("CA2", "R1", "E1", None, "mail", "R1", spans=())
    assert stage.action_record(SNAP, backed, {}, ()).role == "descriptive"
    assert stage.action_record(SNAP, bare, {}, ()).role == "proposed"


def test_a_review_the_budget_cannot_afford_returns_the_snapshot_untouched():
    first = run_stages(FakeAcquirer(replies()), STAGES[:1]).snapshot
    ctx = make_context(
        first,
        FakeAcquirer(replies()),
        budgets(len(first.requests) + 1),
        DEFAULT_LIMITS,
        None,
    )
    after = asyncio.run(stage.run(first, ctx))
    assert ctx.meter.exhausted
    assert after is first
