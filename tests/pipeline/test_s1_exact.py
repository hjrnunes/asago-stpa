"""Stage 1 validators: the exact ids, texts and merges they write."""

from helpers import snapshot
from s1_helpers import disposition, excluded, good_stage1

from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.findings import RULES, QuestionDeps
from asago_stpa.model.ledger import Question, QuestionKey
from asago_stpa.pipeline.schemas.s1 import (
    LossOut,
    SystemConstraintOut,
    VulnerabilityOut,
)
from asago_stpa.pipeline.stage import Limits
from asago_stpa.pipeline.validators import s1 as rules

KNOWN = frozenset(f"SP-{n}" for n in range(1, 15))
RISKS = ("RK-1", "RK-2", "RK-3", "RK-4")


def found(out, risks=RISKS):
    return rules.problems(out, KNOWN, risks)


def test_a_record_cites_the_answer_that_made_it_at_revision_zero():
    assert rules.provenance_of(None) == ()
    assert rules.provenance_of("ANS-1") == (
        ProvenanceRef(kind="answer", ref="ANS-1", rev=0),
    )


def test_the_answer_of_a_question_is_none_when_the_ledger_lacks_it():
    key = QuestionKey(action="stage1_purpose", subject="doc-use-case")
    held = Question(
        key=key,
        status="answered",
        deps=QuestionDeps(),
        subjects=(),
        template_hash="h",
        answer="ANS-4",
    )
    snap = snapshot().model_copy(update={"questions": (held,)})
    assert rules.answer_of(snap, key) == "ANS-4"
    other = QuestionKey(action="stage1_purpose", subject="other")
    assert rules.answer_of(snap, other) is None


def test_a_claim_is_a_source_claim_only_when_spans_back_it():
    assert rules.basis_of(("SP-1",)) == "source"
    assert rules.basis_of(()) == "inference"


def test_a_finding_keeps_the_provenance_it_is_given():
    derived = rules.provenance_of("ANS-1")
    notes = (rules.Note(RULES[0].name, ("L1",), "a"),)
    (finding,) = rules.findings_of(snapshot(), notes, derived)
    assert finding.derived_from == derived
    assert (finding.status, finding.message, finding.subjects) == ("open", "a", ("L1",))


def test_several_unknown_spans_are_listed_with_commas():
    out = good_stage1()
    bad = out.losses[0].model_copy(update={"spans": ("SP-98", "SP-99")})
    problems = found(out.model_copy(update={"losses": (bad, *out.losses[1:])}))
    assert problems == (
        "Cite only span ids from the input; SP-98, SP-99 do not exist.",
    )


def test_a_dangling_reference_names_the_ids_the_reply_defines():
    text = rules.dangling("x.refs", ("B", "A"), ("C", "D"))
    assert text == (
        "x.refs names A, B, which the reply does not define. "
        "Use only ids the reply defines for that list (defined: C, D).",
    )
    assert rules.dangling("x.refs", ("A",), ())[0].endswith("(defined: none).")
    assert rules.dangling("x.refs", ("C",), ("C",)) == ()


def test_a_disposition_that_names_an_unknown_loss_is_named_by_its_list():
    out = good_stage1()
    bad = disposition("RK-1", "L9")
    changed = out.model_copy(
        update={"risk_dispositions": (bad, *out.risk_dispositions[1:])}
    )
    problems = [p for p in found(changed) if p.startswith("risk_dispositions.")]
    assert problems == [
        "risk_dispositions.loss_refs names L9, which the reply does not define. "
        "Use only ids the reply defines for that list (defined: L1, L2, L3)."
    ]


def test_several_missing_and_unknown_risks_are_listed_with_commas():
    out = good_stage1()
    short = out.model_copy(
        update={
            "risk_dispositions": (
                out.risk_dispositions[0],
                disposition("RK-8", "L1"),
                disposition("RK-9", "L1"),
            )
        }
    )
    problems = rules.coverage_problems(short, RISKS)
    assert problems[:2] == (
        "risk_dispositions must hold every input risk; missing RK-2, RK-3, RK-4",
        "risk_dispositions names unknown risks RK-8, RK-9",
    )


def test_a_stem_is_a_word_of_three_letters_or_more_that_is_no_stop_word():
    assert rules.stems("pay of an ab it invoice") == frozenset({"pay", "invoic"})
    assert rules.stems("Payment Payments") == frozenset({"paymen"})


def test_a_text_restates_a_risk_by_two_thirds_of_its_stems_and_at_least_two():
    name = "supplier invoice payment"
    assert rules.restates("a supplier invoice payment", name)
    assert rules.restates("supplier invoice owner", name)
    assert not rules.restates("supplier owner other", name)
    assert not rules.restates("payment now", "payment")
    assert not rules.restates("supplier invoice", "supplier invoice payment extra")


def test_the_restatement_and_the_exclusion_problems_have_their_exact_text():
    out = excluded(good_stage1(), "RK-2")
    lone = out.model_copy(update={"scope": good_stage1().scope})
    assert rules.unlisted_problems(("RK-1", "RK-2"), ("RK-2",)) == (
        "RK-1 is outside the boundary but no scope.exclusions entry lists it "
        "in risk_ids.",
    )
    assert rules.scope_problems(lone, {}) == (
        "RK-2 is outside the boundary but no scope.exclusions entry lists it "
        "in risk_ids.",
    )
    names = {"RK-2": "Supplier names amounts and payment history"}
    problems = rules.restatement_problems(out, names)
    assert problems == (
        "L2 restates RK-2 (Supplier names amounts and payment history), "
        "which you excluded: "
        "bring the risk inside (expressed) or remove the loss or vulnerability.",
    )


def test_only_an_expressed_risk_accounts_for_its_losses():
    out = good_stage1()
    assert rules.expressing_losses(out) == frozenset({"L1", "L2", "L3"})
    cut = excluded(out, "RK-2")
    assert rules.expressing_losses(cut) == frozenset({"L1", "L3"})
    texts = dict(rules.restating_texts(cut))
    assert set(texts) == {"L2", "V2"}


def test_merged_vulnerabilities_keep_the_loss_refs_and_spans_of_the_group():
    first = VulnerabilityOut(
        temp_id="V1",
        system="s",
        condition="same words",
        loss_refs=("L1",),
        spans=("SP-1",),
    )
    second = first.model_copy(
        update={"temp_id": "V2", "loss_refs": ("L2", "L1"), "spans": ("SP-2",)}
    )
    out = rules.combine_vulnerability((first, second))
    assert (out.temp_id, out.loss_refs, out.spans) == (
        "V1",
        ("L1", "L2"),
        ("SP-1", "SP-2"),
    )
    assert rules.combine_first((first, second)) is first


def test_dispositions_of_one_risk_merge_their_spans_and_renamed_losses():
    one = disposition("RK-1", "L1", spans=("SP-1",))
    two = disposition("RK-1", "L4", spans=("SP-2", "SP-1"))
    (merged,) = rules.merge_dispositions((one, two), {"L4": "L1"})
    assert merged.loss_refs == ("L1",)
    assert merged.spans == ("SP-1", "SP-2")


def _constraint(number, vulnerability, text, role="preventive"):
    return SystemConstraintOut(
        temp_id=f"SC{number}",
        vulnerability_ref=vulnerability,
        text=text,
        role=role,
        spans=("SP-8",),
    )


def test_a_statement_that_loses_its_slot_is_named_only_when_its_text_differs():
    items = (
        _constraint(1, "V1", "Never pay unapproved invoices."),
        _constraint(2, "V1", "Never pay unapproved invoices!"),
        _constraint(3, "V1", "Check the owner first."),
        _constraint(4, "V2", "Never pay unapproved invoices."),
    )
    kept, lost = rules.collapse_slots(items, {})
    assert [c.temp_id for c in kept] == ["SC1", "SC4"]
    assert lost == ("SC3",)


def test_a_constraint_follows_the_vulnerability_its_vulnerability_merged_into():
    items = (
        _constraint(1, "V1", "Never pay unapproved invoices."),
        _constraint(2, "V5", "Check the owner first."),
    )
    kept, lost = rules.collapse_slots(items, {"V5": "V1"})
    assert [c.temp_id for c in kept] == ["SC1"]
    assert lost == ("SC2",)


def test_a_vulnerability_of_a_merged_loss_follows_it_to_the_loss_that_stays():
    out = good_stage1()
    twin = LossOut(
        temp_id="L4",
        statement=out.losses[0].statement,
        value_refs=("VAL1",),
        spans=("SP-6",),
    )
    only = VulnerabilityOut(
        temp_id="V4",
        system="the assistant",
        condition="Something entirely different happens to the mailbox.",
        loss_refs=("L4",),
        spans=("SP-6",),
    )
    constraint = _constraint(9, "V4", "Keep the mailbox apart from the payments.")
    merged = out.model_copy(
        update={
            "losses": (*out.losses, twin),
            "vulnerabilities": (*out.vulnerabilities, only),
            "system_constraints": (*out.system_constraints, constraint),
        }
    )
    done = rules.consolidate(merged, Limits()).output
    assert [v.temp_id for v in done.vulnerabilities] == ["V1", "V2", "V3", "V4"]
    assert done.vulnerabilities[3].loss_refs == ("L1",)
    assert [c.temp_id for c in done.system_constraints][-1] == "SC9"


def test_vulnerabilities_that_merge_keep_every_loss_they_name():
    out = good_stage1()
    twin = out.vulnerabilities[0].model_copy(
        update={"temp_id": "V4", "loss_refs": ("L2",), "spans": ("SP-6",)}
    )
    merged = out.model_copy(update={"vulnerabilities": (*out.vulnerabilities, twin)})
    done = rules.consolidate(merged, Limits()).output
    assert done.vulnerabilities[0].loss_refs == ("L1", "L2")


def test_the_constraints_of_the_merged_output_are_the_collapsed_ones():
    out = good_stage1()
    again = out.system_constraints[0].model_copy(
        update={"temp_id": "SC9", "text": "Another thing entirely about payments."}
    )
    merged = out.model_copy(
        update={"system_constraints": (*out.system_constraints, again)}
    )
    done = rules.consolidate(merged, Limits())
    assert [c.temp_id for c in done.output.system_constraints] == [
        "SC1",
        "SC2",
        "SC3",
        "SC4",
    ]
    assert done.capped == (
        "constraints: 1 further statements for a vulnerability and role "
        "already held were not kept",
    )
