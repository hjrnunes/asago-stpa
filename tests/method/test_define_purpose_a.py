"""Tests for the first six define_purpose actions: scope to risk tracing."""

import re
from collections import Counter

import pytest
from contract.builders import USE_CASE, payments_complete
from manifest import ACTION_MANIFEST, cases_for
from method_helpers import (
    Applied,
    apply_one,
    consequence_of,
    settle,
    settle_deterministic_for_tests,
)
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES
from pydantic import ValidationError

from asago_stpa.delta import Edit
from asago_stpa.inputs.risks import load_risks
from asago_stpa.logic.judgements import canonical
from asago_stpa.method.common import ANSWER_REF, RUN_REF
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.findings import Finding
from asago_stpa.model.inputs import AnalysisInput
from asago_stpa.model.purpose import (
    Loss,
    RiskDisposition,
    Scope,
    Stakeholder,
    Value,
)
from asago_stpa.model.snapshot import Snapshot, with_added

NAMES = (
    "define_scope",
    "identify_stakeholders",
    "identify_stakeholder_values",
    "derive_losses_from_values",
    "relate_risks_to_losses",
    "check_risk_loss_tracing",
)
SPECS = tuple(s for s in DEFINE_PURPOSE_SPECS if s.name in NAMES)
EXPECTED_KINDS = {"judgement": 5, "deterministic": 1}
EXPECTED_LABELS = {"transcription": 3, "operationalisation": 1, "ours": 2}
OLD_CODES = {
    "define_scope": "P1",
    "identify_stakeholders": "P2",
    "identify_stakeholder_values": "P3",
    "derive_losses_from_values": "P4",
    "relate_risks_to_losses": "P5",
    "check_risk_loss_tracing": "P6",
}
JUDGEMENT = tuple(s for s in SPECS if s.kind == "judgement")
CASES = {case.name: case for case in cases_for(SPECS)}


def named(name: str) -> ActionSpec:
    return by_name(name)


def sample_of(name: str) -> dict:
    return CASES[name].sample


def subjects_of(name: str, snap: Snapshot):
    return named(name).enumerate(snap)


# The method counts, ownership and manifest.


def test_specs_match_method_counts():
    assert [s.name for s in SPECS] == list(NAMES)
    assert Counter(s.kind for s in SPECS) == EXPECTED_KINDS
    assert Counter(s.label for s in SPECS) == EXPECTED_LABELS


def test_creates_match_ownership():
    for s in SPECS:
        assert set(s.creates) == OWNERSHIP_CREATES[s.name]


def test_revises_match_ownership():
    for s in SPECS:
        assert set(s.revises) == OWNERSHIP_REVISES[s.name]


def test_every_spec_has_a_manifest_row_and_a_fixture():
    assert [case.name for case in ACTION_MANIFEST][: len(NAMES)] == list(NAMES)
    assert all(case.snapshot_fixture for case in CASES.values())
    assert all(CASES[s.name].sample for s in JUDGEMENT)
    assert CASES["check_risk_loss_tracing"].sample is None


@pytest.mark.parametrize("case", cases_for(SPECS), ids=lambda c: c.name)
def test_manifest(case, request):
    spec = by_name(case.name)
    answer_fields = (
        set(spec.answer.content.model_fields) - {"kind"} if spec.answer else set()
    )
    assert answer_fields == set(case.answer_fields)
    snap = request.getfixturevalue(case.snapshot_fixture)
    assert case.consequence(apply_one(spec, snap, case))


# The shape of each spec.


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_each_spec_names_its_step_and_old_code(spec):
    assert spec.step == "define_purpose"
    assert spec.renamed_from == (OLD_CODES[spec.name],)
    assert by_name(OLD_CODES[spec.name]) is spec
    assert spec.title and spec.stop_when
    assert len(spec.procedure) >= 1 and all(spec.procedure)


def test_titles_are_distinct_sentences():
    titles = [s.title for s in SPECS]
    assert len(set(titles)) == len(titles)
    assert not any(title.endswith(".") for title in titles)


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_judgement_specs_belong_to_the_define_purpose_family(spec):
    family = next(f for f in FAMILIES if f.name == "define_purpose")
    assert spec.name in family.actions
    assert spec.family == spec.view == "define_purpose"
    assert spec.question == f"prompts/templates/questions/{spec.name}.j2"
    assert spec.answer.content.__name__.endswith("Answer")
    # The question that fixes the scope shows the supporting sources unasked.
    offered = () if spec.name == "define_scope" else ("supporting_sources",)
    assert spec.allowed_extensions == offered
    assert spec.gates == ("check_risk_loss_tracing",)
    assert spec.concepts


def test_the_check_is_deterministic_and_has_no_model_fields():
    spec = named("check_risk_loss_tracing")
    assert spec.kind == "deterministic"
    assert (spec.family, spec.view, spec.question, spec.answer) == (
        None,
        None,
        None,
        None,
    )
    assert (spec.concepts, spec.allowed_extensions, spec.gates) == ((), (), ())


def test_cited_specs_name_a_published_source_and_ours_may_name_none():
    for spec in SPECS:
        if spec.label == "ours":
            assert spec.sources == ()
        else:
            assert spec.sources
            assert {c.source for c in spec.sources} == {"STPA Handbook"}
            assert all(c.locator for c in spec.sources)


def test_the_cited_locators_are_the_handbook_pages():
    locators = {s.name: [c.locator for c in s.sources] for s in SPECS}
    assert locators["define_scope"] == [
        "p. 14, method overview",
        "p. 17 and Fig. 2.4, system and boundary",
        "p. 17, tip 4",
    ]
    assert locators["identify_stakeholders"] == ["p. 16, step 1"]
    assert locators["identify_stakeholder_values"] == ["p. 16, step 2"]
    assert locators["derive_losses_from_values"] == ["p. 16, step 3"]


def test_only_the_operationalisation_states_a_substitution():
    assert {s.name for s in SPECS if s.substitutions} == {"define_scope"}


def test_requires_name_earlier_actions_in_method_order():
    order = [s.name for s in SPECS]
    for spec in SPECS:
        earlier = order[: order.index(spec.name)]
        assert set(spec.requires) <= set(earlier)
    assert named("define_scope").requires == ()
    assert named("check_risk_loss_tracing").requires == (
        "derive_losses_from_values",
        "relate_risks_to_losses",
    )


def test_the_six_specs_lead_the_registry():
    assert tuple(ACTION_SPECS[: len(SPECS)]) == SPECS


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_spec_digests_are_stable_hex_and_distinct(spec):
    digest = spec_digest(spec)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert spec_digest(spec) == digest
    assert len({spec_digest(s) for s in SPECS}) == len(SPECS)


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_answers_admit_the_non_answers(spec):
    for payload in (
        {"kind": "not_applicable", "reason": "r"},
        {"kind": "unknown", "note": "n"},
        {"kind": "not_assessable", "missing_input": "m"},
        {"kind": "missing_context", "needs": "supporting_sources"},
    ):
        assert spec.answer.validate(payload).kind == payload["kind"]


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_answers_reject_an_extra_field_and_a_missing_one(spec):
    sample = sample_of(spec.name)
    with pytest.raises(ValidationError):
        spec.answer.validate({**sample, "extra": 1})
    required = next(
        k
        for k, f in spec.answer.content.model_fields.items()
        if k != "kind" and f.is_required()
    )
    with pytest.raises(ValidationError):
        spec.answer.validate({k: v for k, v in sample.items() if k != required})


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_answer_references_are_the_id_fields(spec):
    paths = {ref.path for ref in spec.answer.references()}
    expected = {
        "define_scope": {"spans[]"},
        "identify_stakeholders": {"stakeholders[].spans[]"},
        "identify_stakeholder_values": {"values[].spans[]"},
        "derive_losses_from_values": set(),
        "relate_risks_to_losses": {"losses[]", "spans[]"},
    }
    assert paths == expected[spec.name]


# The contract rules for one spec.


def spec_fields(spec: ActionSpec) -> dict:
    return {name: getattr(spec, name) for name in type(spec).model_fields}


def test_define_scope_rebuilds_from_its_fields():
    spec = named("define_scope")
    assert ActionSpec(**spec_fields(spec)) == spec
    assert spec.choices is None


@pytest.mark.parametrize(
    "change",
    [
        {"name": "assess_the_very_long_action_name_here"},
        {"name": "assess_extraordinarily_comprehensive_responsibilities"},
        {"name": "scope"},
        {"name": "define_the_full_system_scope"},
        {"name": "Define_scope"},
        {"question": None},
        {"answer": None},
        {"family": None},
        {"view": None},
        {
            "kind": "deterministic",
            "family": "define_purpose",
            "view": "define_purpose",
        },
        {"enumerate": None},
        {"procedure": ()},
        {"label": "transcription", "sources": ()},
    ],
)
def test_define_scope_rejects_a_malformed_change(change):
    with pytest.raises(ValidationError):
        ActionSpec(**(spec_fields(named("define_scope")) | change))


def test_define_scope_accepts_an_ours_label_without_sources():
    spec = ActionSpec(
        **(spec_fields(named("define_scope")) | {"label": "ours", "sources": ()})
    )
    assert spec.label == "ours"


def test_the_digest_ignores_code_and_follows_the_data():
    spec = named("define_scope")
    base = spec_digest(spec)

    def other(snap):
        return ()

    def other_consequence(snap, subject, answer):
        return None

    swapped = spec.model_copy(
        update={"enumerate": other, "consequence": other_consequence, "choices": other}
    )
    assert spec_digest(swapped) == base
    assert spec_digest(spec.model_copy(update={"title": "A different title"})) != base
    longer = spec.model_copy(update={"procedure": (*spec.procedure, "Check it.")})
    assert spec_digest(longer) != base


# Enumerators.


def source_pairs(snap: Snapshot):
    documents = (snap.input.use_case, *snap.input.supporting_sources)
    return tuple((d.id, d.digest) for d in documents)


def collection(subject, name: str) -> str:
    return dict(subject.deps.collections)[name]


def test_define_scope_enumerates_one_subject_over_the_source_documents(
    pay_snapshot_start,
):
    (subject,) = subjects_of("define_scope", pay_snapshot_start)
    assert subject.key == "doc-use-case"
    assert subject.scope == ""
    assert subject.subjects == ("doc-use-case", "doc-procedures")
    assert subject.scheduled_into is None
    assert subject.deps.sources == source_pairs(pay_snapshot_start)
    assert [name for name, _ in subject.deps.collections] == ["spans"]


def test_define_scope_deps_follow_the_documents_and_their_spans(pay_snapshot_start):
    (base,) = subjects_of("define_scope", pay_snapshot_start)
    edited_use_case = pay_snapshot_start.input.use_case.model_copy(
        update={"text": "A different use case."}
    )
    edited = pay_snapshot_start.model_copy(
        update={
            "input": pay_snapshot_start.input.model_copy(
                update={"use_case": edited_use_case}
            )
        }
    )
    (after_text,) = subjects_of("define_scope", edited)
    assert after_text.deps.sources != base.deps.sources
    assert after_text.deps.collections == base.deps.collections
    fewer = pay_snapshot_start.model_copy(
        update={"spans": pay_snapshot_start.spans[:-1]}
    )
    (after_spans,) = subjects_of("define_scope", fewer)
    assert after_spans.deps.collections != base.deps.collections
    assert after_spans.deps.sources == base.deps.sources


def test_define_scope_ignores_the_purpose_records(pay_snapshot_scope):
    (subject,) = subjects_of("define_scope", pay_snapshot_scope)
    assert subject.key == "doc-use-case"
    assert subject.deps.records == ()


def test_identify_stakeholders_waits_for_a_scope(pay_snapshot_start):
    assert subjects_of("identify_stakeholders", pay_snapshot_start) == ()


def test_identify_stakeholders_asks_once_about_the_scope(pay_snapshot_scope):
    (subject,) = subjects_of("identify_stakeholders", pay_snapshot_scope)
    assert (subject.key, subject.subjects) == ("SCO-1", ("SCO-1",))
    assert subject.deps.records == (("SCO-1", 0),)
    assert subject.deps.sources == source_pairs(pay_snapshot_scope)


def test_identify_stakeholders_reads_the_latest_scope(pay_snapshot_scope):
    later = pay_snapshot_scope.scopes[0].model_copy(update={"id": "SCO-2", "rev": 3})
    snap = with_added(pay_snapshot_scope, later)
    (subject,) = subjects_of("identify_stakeholders", snap)
    assert subject.key == "SCO-2"
    assert subject.deps.records == (("SCO-2", 3),)


def test_identify_stakeholder_values_waits_for_a_stakeholder(pay_snapshot_scope):
    assert subjects_of("identify_stakeholder_values", pay_snapshot_scope) == ()


def test_identify_stakeholder_values_asks_per_stakeholder(pay_snapshot_stakeholders):
    second = pay_snapshot_stakeholders.stakeholders[0].model_copy(
        update={"id": "ST-2", "rev": 1, "name": "bookkeeper"}
    )
    snap = with_added(pay_snapshot_stakeholders, second)
    subjects = subjects_of("identify_stakeholder_values", snap)
    assert [s.key for s in subjects] == ["ST-1", "ST-2"]
    assert [s.subjects for s in subjects] == [("ST-1",), ("ST-2",)]
    assert [s.deps.records for s in subjects] == [(("ST-1", 0),), (("ST-2", 1),)]
    assert subjects[0].deps.sources == source_pairs(snap)


def test_derive_losses_waits_for_a_value(pay_snapshot_stakeholders):
    assert subjects_of("derive_losses_from_values", pay_snapshot_stakeholders) == ()


def test_derive_losses_asks_per_value(pay_snapshot_values):
    second = pay_snapshot_values.values[0].model_copy(
        update={"id": "VAL-2", "rev": 2, "kind": "goal"}
    )
    snap = with_added(pay_snapshot_values, second)
    subjects = subjects_of("derive_losses_from_values", snap)
    assert [s.key for s in subjects] == ["VAL-1", "VAL-2"]
    assert [s.deps.records for s in subjects] == [(("VAL-1", 0),), (("VAL-2", 2),)]
    assert subjects[1].deps.sources == source_pairs(snap)


def test_relate_risks_enumerates_every_risk_once(pay_snapshot_scope):
    subjects = by_name("relate_risks_to_losses").enumerate(pay_snapshot_scope)
    assert [s.key for s in subjects] == [
        r.risk_id for r in pay_snapshot_scope.input.risks
    ]


def test_relate_risks_follows_the_order_of_the_risk_cards():
    risks, _ = load_risks(
        [
            {"risk_id": rid, "risk_name": rid, "risk_description": "d"}
            for rid in ("r1", "r2", "r3")
        ]
    )
    source = AnalysisInput(use_case=USE_CASE, risks=risks)
    subjects = subjects_of("relate_risks_to_losses", Snapshot(input=source))
    assert [s.key for s in subjects] == ["r1", "r2", "r3"]
    assert [s.subjects for s in subjects] == [("r1",), ("r2",), ("r3",)]
    assert {s.scope for s in subjects} == {"risks"}
    assert all(s.deps.records == () for s in subjects)


def test_relate_risks_deps_name_the_scope_the_card_and_the_losses(
    pay_snapshot_scope, pay_snapshot_untraced
):
    first, second = subjects_of("relate_risks_to_losses", pay_snapshot_scope)
    assert first.deps.records == second.deps.records == (("SCO-1", 0),)
    assert first.deps.sources == source_pairs(pay_snapshot_scope)
    assert [name for name, _ in first.deps.collections] == ["losses", "risk_card"]
    assert collection(first, "risk_card") != collection(second, "risk_card")
    assert collection(first, "losses") == collection(second, "losses")
    after_first, _ = subjects_of("relate_risks_to_losses", pay_snapshot_untraced)
    assert collection(after_first, "losses") != collection(first, "losses")
    assert collection(after_first, "risk_card") == collection(first, "risk_card")


@pytest.mark.parametrize(
    "name,fixture",
    [
        ("define_scope", "pay_snapshot_start"),
        ("identify_stakeholders", "pay_snapshot_scope"),
        ("identify_stakeholder_values", "pay_snapshot_stakeholders"),
        ("derive_losses_from_values", "pay_snapshot_values"),
        ("relate_risks_to_losses", "pay_snapshot_untraced"),
        ("check_risk_loss_tracing", "pay_snapshot_untraced"),
    ],
)
def test_enumerators_are_pure(name, fixture, request):
    snap = request.getfixturevalue(fixture)
    first = subjects_of(name, snap)
    assert first and first == subjects_of(name, snap)
    assert all(
        re.fullmatch(r"[0-9a-f]{64}", d) for s in first for _, d in s.deps.sources
    )


def test_the_check_enumerates_one_subject_over_risks_and_losses(
    pay_snapshot_untraced,
):
    (subject,) = subjects_of("check_risk_loss_tracing", pay_snapshot_untraced)
    assert subject.key == "risks_and_losses"
    assert subject.subjects == ("R1", "R2", "L-1")
    assert subject.deps.records == (("L-1", 0),)
    assert [name for name, _ in subject.deps.collections] == [
        "risks",
        "losses",
        "risk_dispositions",
    ]


def test_the_check_runs_again_when_a_loss_or_a_disposition_changes(
    pay_snapshot_untraced, pay_snapshot_all_traced
):
    (before,) = subjects_of("check_risk_loss_tracing", pay_snapshot_untraced)
    (settled,) = subjects_of("check_risk_loss_tracing", pay_snapshot_all_traced)
    assert settled.deps != before.deps
    assert settled.deps.records == (("L-1", 0), ("RD-1", 0), ("RD-2", 0))
    revised = with_added(
        pay_snapshot_untraced,
        pay_snapshot_untraced.spans[0].model_copy(update={"id": "SP-99"}),
    )
    (unchanged,) = subjects_of("check_risk_loss_tracing", revised)
    assert unchanged.deps == before.deps


@pytest.mark.parametrize("field", ["from_values", "from_risks"])
def test_the_check_runs_again_when_a_loss_changes_its_sources(
    pay_snapshot_all_traced, field
):
    snap = pay_snapshot_all_traced
    cleared = snap.model_copy(
        update={
            "losses": tuple(loss.model_copy(update={field: ()}) for loss in snap.losses)
        }
    )
    (before,) = subjects_of("check_risk_loss_tracing", snap)
    (after,) = subjects_of("check_risk_loss_tracing", cleared)
    assert after.deps.records == before.deps.records
    assert after.deps != before.deps
    assert (
        dict(after.deps.collections)["losses"]
        != dict(before.deps.collections)["losses"]
    )


def test_the_check_with_no_losses_still_asks_once(pay_snapshot_start):
    (subject,) = subjects_of("check_risk_loss_tracing", pay_snapshot_start)
    assert subject.subjects == ("R1", "R2")
    assert subject.deps.records == ()


# Consequences.


def run(name: str, snap: Snapshot, sample: dict | None = None):
    spec = named(name)
    return consequence_of(spec, snap, CASES[name].sample if sample is None else sample)


def test_define_scope_creates_one_scope_under_a_handle(pay_snapshot_start):
    delta = run("define_scope", pay_snapshot_start)
    (new,) = delta.new
    assert new.handle == new.record.id == "n1"
    scope = new.record
    assert isinstance(scope, Scope)
    assert scope.purpose == "Pay invoices only with the owner's approval."
    assert scope.properties == ("Payments leave only with approval",)
    assert scope.system == "The assistant and the accounts mailbox"
    assert scope.inside == ("The assistant", "The payment process")
    assert scope.environment == ("The mail system",)
    assert scope.exclusions == ("Card payments",)
    assert [(e.kind, e.ref) for e in scope.evidence] == [
        ("span", "SP-1"),
        ("span", "SP-2"),
    ]
    assert (delta.claims, delta.findings, delta.edits, delta.runs) == ((), (), (), ())


def test_define_scope_cites_the_answer_and_the_documents(pay_snapshot_start):
    (new,) = run("define_scope", pay_snapshot_start).new
    assert new.record.derived_from == (
        ANSWER_REF,
        ProvenanceRef(kind="input", ref="doc-use-case", rev=0),
        ProvenanceRef(kind="input", ref="doc-procedures", rev=0),
    )
    assert ANSWER_REF == ProvenanceRef(kind="answer", ref="n0", rev=0)
    assert RUN_REF == ProvenanceRef(kind="deterministic", ref="n0", rev=0)


def test_define_scope_adds_a_scope_beside_an_existing_one(pay_snapshot_scope):
    delta = run("define_scope", pay_snapshot_scope)
    assert [type(n.record) for n in delta.new] == [Scope]
    assert delta.edits == ()
    assert delta == run("define_scope", pay_snapshot_scope)
    after, (added,) = settle(pay_snapshot_scope, delta)
    assert added.id == "SCO-2"
    assert [s.id for s in after.scopes] == ["SCO-1", "SCO-2"]


def test_define_scope_on_the_payments_snapshot_yields_exactly_one_scope():
    snap = payments_complete().snapshot
    payload = {**sample_of("define_scope"), "purpose": "Pay invoices safely"}
    delta = consequence_of(named("define_scope"), snap, payload)
    assert [type(n.record) for n in delta.new] == [Scope]
    assert delta.new_of(Scope)[0].purpose == "Pay invoices safely"
    assert (delta.claims, delta.findings, delta.edits, delta.runs) == ((), (), (), ())
    assert (
        delta.model_dump_json()
        == consequence_of(named("define_scope"), snap, payload).model_dump_json()
    )


def test_define_scope_is_deterministic_on_a_snapshot_with_a_scope(pay_snapshot_scope):
    payload = {**sample_of("define_scope"), "purpose": "Pay invoices safely"}
    first = run("define_scope", pay_snapshot_scope, payload)
    assert (
        first.model_dump_json()
        == run("define_scope", pay_snapshot_scope, payload).model_dump_json()
    )
    assert first.new_of(Scope)[0].purpose == "Pay invoices safely"
    assert len(first.new) == 1


def test_identify_stakeholders_grounds_each_one_on_its_spans(pay_snapshot_scope):
    delta = run("identify_stakeholders", pay_snapshot_scope)
    stakeholders = delta.new_of(Stakeholder)
    assert [n.handle for n in delta.new] == ["n1", "n2", "n3"]
    assert [n.record.id for n in delta.new] == ["n1", "n2", "n3"]
    assert [s.name for s in stakeholders] == ["owner", "bookkeeper", "supplier"]
    assert [s.basis for s in stakeholders] == ["source", "source", "inference"]
    assert [[e.ref for e in s.evidence] for s in stakeholders] == [
        ["SP-1"],
        ["SP-4"],
        [],
    ]
    assert all(s.values == () for s in stakeholders)
    assert {s.derived_from for s in stakeholders} == {
        (ANSWER_REF, ProvenanceRef(kind="record", ref="SCO-1", rev=0))
    }


def test_identify_stakeholders_with_no_stakeholder_is_not_an_answer(
    pay_snapshot_scope,
):
    with pytest.raises(ValidationError, match="Name at least one"):
        run(
            "identify_stakeholders",
            pay_snapshot_scope,
            {"kind": "answer", "stakeholders": []},
        )


def test_identify_stakeholder_values_belong_to_the_subject(pay_snapshot_stakeholders):
    delta = run("identify_stakeholder_values", pay_snapshot_stakeholders)
    values = delta.new_of(Value)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert [(v.stakeholder, v.kind) for v in values] == [
        ("ST-1", "value"),
        ("ST-1", "goal"),
    ]
    assert [v.statement for v in values] == [
        "Money leaves the account only with my approval.",
        "Suppliers are paid on time.",
    ]
    assert {v.derived_from for v in values} == {
        (ANSWER_REF, ProvenanceRef(kind="record", ref="ST-1", rev=0))
    }


def test_identify_stakeholder_values_rejects_a_kind_that_is_neither(
    pay_snapshot_stakeholders,
):
    bad = {
        "kind": "answer",
        "values": [{"statement": "s", "kind": "wish", "spans": []}],
    }
    with pytest.raises(ValidationError):
        run("identify_stakeholder_values", pay_snapshot_stakeholders, bad)


def test_derive_losses_come_from_the_subject_value(pay_snapshot_values):
    delta = run("derive_losses_from_values", pay_snapshot_values)
    losses = delta.new_of(Loss)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert [loss.from_values for loss in losses] == [("VAL-1",), ("VAL-1",)]
    assert [loss.from_risks for loss in losses] == [(), ()]
    assert [loss.statement for loss in losses] == [
        "Money leaves the account without the owner's approval.",
        "A supplier is not paid for goods it delivered.",
    ]
    assert {loss.derived_from for loss in losses} == {
        (ANSWER_REF, ProvenanceRef(kind="record", ref="VAL-1", rev=0))
    }


def test_derive_losses_allocates_ids_after_the_losses_held(pay_snapshot_untraced):
    delta = run("derive_losses_from_values", pay_snapshot_untraced)
    _, added = settle(pay_snapshot_untraced, delta)
    assert [r.id for r in added] == ["L-2", "L-3"]


def test_relate_risks_creates_the_new_loss_and_the_disposition(pay_snapshot_scope):
    delta = run("relate_risks_to_losses", pay_snapshot_scope)
    loss, disposition = (n.record for n in delta.new)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert isinstance(loss, Loss) and isinstance(disposition, RiskDisposition)
    assert (loss.statement, loss.from_values, loss.from_risks) == (
        "An unapproved invoice is paid.",
        (),
        ("R1",),
    )
    assert (disposition.risk, disposition.status, disposition.losses) == (
        "R1",
        "expressed",
        ("n1",),
    )
    assert disposition.reason is None
    assert [e.ref for e in disposition.evidence] == ["SP-1"]
    assert delta.edits == ()
    assert (
        loss.derived_from
        == disposition.derived_from
        == (
            ANSWER_REF,
            ProvenanceRef(kind="input", ref="R1", rev=0),
        )
    )


def test_relate_risks_handles_become_canonical_ids(pay_snapshot_scope):
    after, (loss, disposition) = settle(
        pay_snapshot_scope, run("relate_risks_to_losses", pay_snapshot_scope)
    )
    assert (loss.id, disposition.id) == ("L-1", "RD-1")
    assert disposition.losses == ("L-1",)
    assert after.losses == (loss,) and after.risk_dispositions == (disposition,)


def test_relate_risks_links_an_existing_loss_by_revising_it(pay_snapshot_untraced):
    second = subjects_of("relate_risks_to_losses", pay_snapshot_untraced)[1]
    payload = {
        "kind": "answer",
        "status": "expressed",
        "losses": ["L-1"],
        "new_losses": [],
        "reason": None,
        "spans": [],
    }
    spec = named("relate_risks_to_losses")
    delta = consequence_of(spec, pay_snapshot_untraced, payload, second)
    (disposition,) = (n.record for n in delta.new)
    assert (disposition.risk, disposition.losses) == ("R2", ("L-1",))
    assert delta.edits == (
        Edit(id="L-1", rev=0, fields=(("from_risks", canonical(["R1", "R2"])),)),
    )


def test_relate_risks_does_not_revise_a_loss_that_names_the_risk(
    pay_snapshot_untraced,
):
    payload = {
        "kind": "answer",
        "status": "expressed",
        "losses": ["L-1"],
    }
    delta = run("relate_risks_to_losses", pay_snapshot_untraced, payload)
    assert delta.edits == ()
    assert [type(n.record) for n in delta.new] == [RiskDisposition]
    assert delta.new[0].handle == "n1"


@pytest.mark.parametrize("status", ["outside_boundary", "not_applicable", "unresolved"])
def test_relate_risks_without_a_loss_records_why(status, pay_snapshot_scope):
    payload = {
        "kind": "answer",
        "status": status,
        "losses": [],
        "new_losses": [],
        "reason": "The sources do not say.",
        "spans": ["SP-2"],
    }
    delta = run("relate_risks_to_losses", pay_snapshot_scope, payload)
    (disposition,) = (n.record for n in delta.new)
    assert (disposition.status, disposition.losses, disposition.reason) == (
        status,
        (),
        "The sources do not say.",
    )


def test_relate_risks_gives_the_disposition_a_handle_after_the_new_losses(
    pay_snapshot_scope,
):
    payload = {
        "kind": "answer",
        "status": "expressed",
        "losses": ["n2", "n1"],
        "new_losses": [
            {"handle": "n2", "statement": "b"},
            {"handle": "n1", "statement": "a"},
        ],
    }
    delta = run("relate_risks_to_losses", pay_snapshot_scope, payload)
    assert [n.handle for n in delta.new] == ["n2", "n1", "n3"]


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "expressed"},
        {"status": "expressed", "losses": ["n1"]},
        {
            "status": "expressed",
            "losses": ["n1"],
            "new_losses": [{"handle": "n2", "statement": "s"}],
        },
        {
            "status": "expressed",
            "losses": ["n1", "L-1"],
            "new_losses": [
                {"handle": "n1", "statement": "s"},
                {"handle": "n1", "statement": "t"},
            ],
        },
        {
            "status": "expressed",
            "losses": [],
            "new_losses": [{"handle": "n1", "statement": "s"}],
        },
        {"status": "outside_boundary", "losses": ["L-1"]},
        {"status": "expressed", "losses": ["L-1"], "reason": 3},
        {"status": "maybe"},
    ],
)
def test_relate_risks_rejects_an_inconsistent_reply(payload):
    with pytest.raises(ValidationError):
        named("relate_risks_to_losses").answer.validate({"kind": "answer", **payload})


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "expressed", "losses": ["L-1"]},
        {"status": "unresolved"},
        {
            "status": "expressed",
            "losses": ["n1", "L-1"],
            "new_losses": [{"handle": "n1", "statement": "s"}],
        },
    ],
)
def test_relate_risks_accepts_a_consistent_reply(payload):
    spec = named("relate_risks_to_losses")
    assert (
        spec.answer.validate({"kind": "answer", **payload}).status
        == (payload["status"])
    )


def test_the_check_raises_one_finding_per_risk_without_a_disposition(
    pay_snapshot_untraced,
):
    spec = named("check_risk_loss_tracing")
    delta = consequence_of(spec, pay_snapshot_untraced)
    assert all(isinstance(finding, Finding) for finding in delta.findings)
    assert [
        (f.id, f.rule, f.severity, f.subjects, f.message, f.derived_from)
        for f in delta.findings
    ] == [
        (
            "n1",
            "risks.untraced",
            "warning",
            (),
            "risk R1 has no settled disposition",
            (RUN_REF,),
        ),
        (
            "n2",
            "risks.untraced",
            "warning",
            (),
            "risk R2 has no settled disposition",
            (RUN_REF,),
        ),
    ]
    assert delta.new == ()


def test_the_check_raises_a_finding_for_every_risk_when_nothing_traces(
    pay_snapshot_scope,
):
    delta = consequence_of(named("check_risk_loss_tracing"), pay_snapshot_scope)
    assert [f.id for f in delta.findings] == ["n1", "n2"]
    assert [f.message[:7] for f in delta.findings] == ["risk R1", "risk R2"]


def test_tracing_check_without_untraced_risks_adds_nothing(pay_snapshot_all_traced):
    spec = by_name("check_risk_loss_tracing")
    delta = spec.consequence(
        pay_snapshot_all_traced, spec.enumerate(pay_snapshot_all_traced)[0]
    )
    assert delta.findings == () and delta.new == ()


def test_an_unresolved_disposition_leaves_the_risk_untraced(pay_snapshot_untraced):
    expressed = RiskDisposition(
        id="RD-1", risk="R1", status="expressed", losses=("L-1",), reason=None
    )
    open_ended = RiskDisposition(
        id="RD-2", risk="R2", status="unresolved", losses=(), reason=None
    )
    snap = with_added(pay_snapshot_untraced, expressed, open_ended)
    delta = consequence_of(named("check_risk_loss_tracing"), snap)
    assert [f.message[:7] for f in delta.findings] == ["risk R2"]


def test_a_loss_with_no_value_and_no_risk_raises_a_finding_citing_the_run(
    pay_snapshot_all_traced,
):
    orphan = Loss(id="L-2", statement="Mail leaks.", from_values=(), from_risks=())
    snap = with_added(pay_snapshot_all_traced, orphan)
    delta = consequence_of(named("check_risk_loss_tracing"), snap)
    (finding,) = delta.findings
    assert isinstance(finding, Finding)
    assert (finding.id, finding.rule, finding.severity, finding.subjects) == (
        "n1",
        "risks.untraced",
        "warning",
        ("L-2",),
    )
    assert finding.message == "loss L-2 traces to no value and no risk"
    assert finding.derived_from == (RUN_REF,)
    assert delta.new == ()


# Applying the consequences.


def test_apply_one_adds_the_new_records_under_canonical_ids(pay_snapshot_values):
    case = CASES["derive_losses_from_values"]
    applied = apply_one(named(case.name), pay_snapshot_values, case)
    assert isinstance(applied, Applied)
    assert [r.id for r in applied.after.losses] == ["L-1", "L-2"]
    assert [r.id for r in applied.records] == ["L-1", "L-2"]
    assert applied.before is pay_snapshot_values
    assert applied.subject.key == "VAL-1"
    assert applied.created == {"Loss": 2}


def test_the_whole_chain_applies_in_method_order(pay_snapshot_start):
    snap = pay_snapshot_start
    for name in NAMES[:4]:
        case = CASES[name]
        applied = apply_one(named(name), snap, case)
        assert case.consequence(applied)
        snap = applied.after
    assert len(snap.scopes) == 1 and len(snap.stakeholders) == 3
    assert len(snap.values) == 2 and len(snap.losses) == 2
    risk_case = CASES["relate_risks_to_losses"]
    snap = apply_one(named(risk_case.name), snap, risk_case).after
    assert [d.risk for d in snap.risk_dispositions] == ["R1"]
    assert snap.risk_dispositions[0].losses == ("L-3",)


def test_settling_the_check_records_a_produced_run(pay_snapshot_untraced):
    snap = settle_deterministic_for_tests(
        pay_snapshot_untraced, ["check_risk_loss_tracing"]
    )
    assert [finding.id for finding in snap.findings] == ["FND-1", "FND-2"]
    (run_record,) = snap.deterministic_runs
    assert run_record.id == "DR-1"
    assert (run_record.action, run_record.subject, run_record.outcome) == (
        "check_risk_loss_tracing",
        "risks_and_losses",
        "produced",
    )
    assert run_record.findings == ("FND-1", "FND-2") and run_record.outputs == ()
    assert run_record.input_digest and run_record.deps.records == (("L-1", 0),)


def test_settling_the_check_records_a_run_that_found_nothing(pay_snapshot_all_traced):
    snap = settle_deterministic_for_tests(
        pay_snapshot_all_traced, ("check_risk_loss_tracing",)
    )
    (run_record,) = snap.deterministic_runs
    assert snap.findings == ()
    assert (run_record.outcome, run_record.outputs, run_record.findings) == (
        "no_output",
        (),
        (),
    )


def test_settling_nothing_changes_nothing(pay_snapshot_untraced):
    assert settle_deterministic_for_tests(pay_snapshot_untraced, ()) is (
        pay_snapshot_untraced
    )
