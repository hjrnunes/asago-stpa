"""Tests for the belief actions of the control-structure step: the beliefs of
each responsibility and the updates that feed them."""

import re
from collections import Counter
from typing import get_args

import pytest
from contract.builders import payments_complete
from manifest import ACTION_MANIFEST, cases_for
from method_helpers import apply_one, consequence_of
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES
from pydantic import ValidationError

from asago_stpa.delta import CandidateDelta
from asago_stpa.logic.ledger_state import DESTINATION_STEPS
from asago_stpa.method.common import ANSWER_REF
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.method.structure_sources import STRUCTURE_SOURCE_SPECS
from asago_stpa.model.base import EvidenceRef, Placeholder, ProvenanceRef
from asago_stpa.model.claims import (
    ConfidentialityValue,
    ImplementationValue,
    NotAssessableValue,
)
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import (
    Belief,
    BeliefCategory,
    BeliefUpdate,
    InformationFlow,
    InformationItem,
)

A_NAMES = (
    "segment_sources",
    "classify_source_spans",
    "seed_from_tool_schemas",
    "assign_responsibilities",
    "identify_responsibility_constraints",
    "identify_control_actions",
    "allocate_variables",
)
NAMES = ("identify_beliefs", "identify_belief_updates")
SPECS = tuple(s for s in STRUCTURE_SOURCE_SPECS if s.name in NAMES)
EXPECTED_KINDS = {"judgement": 2}
EXPECTED_LABELS = {"operationalisation": 1, "transcription": 1}
OLD_CODES = {"identify_beliefs": "C8", "identify_belief_updates": "C9"}
CASES = {case.name: case for case in cases_for(SPECS)}

HANDBOOK = "STPA Handbook"
STEP = "model_control_structure"
FAMILY = "identify_beliefs_and_updates"

CATEGORIES = (
    "current_states_and_modes",
    "previous_states",
    "capabilities",
    "dynamic_behaviour",
    "previous_actions",
    "predictions",
    "other_processes",
    "other_controllers",
    "actuators",
    "sensors",
)
# The categories this step only marks, and the action that asks each one later.
SCHEDULED = {
    "actuators": "explain_control_path",
    "sensors": "check_information_causes",
}
CITED = {
    "identify_beliefs": [
        (HANDBOOK, "p. 46, belief categories"),
        (HANDBOOK, "Table 2.2"),
    ],
    "identify_belief_updates": [(HANDBOOK, "p. 29"), (HANDBOOK, "Table 2.2")],
}
REQUIRES = {
    "identify_beliefs": (
        "assign_responsibilities",
        "identify_control_actions",
        "decompose_variables",
        "allocate_variables",
    ),
    "identify_belief_updates": ("identify_beliefs",),
}
FIXTURES = {
    "identify_beliefs": "pay_snapshot_beliefs",
    "identify_belief_updates": "pay_snapshot_held_beliefs",
}


def named(name: str) -> ActionSpec:
    return by_name(name)


def sample_of(name: str) -> dict:
    return CASES[name].sample


def subjects_of(name: str, snap: Snapshot) -> tuple[Subject, ...]:
    return named(name).enumerate(snap)


def pick(name: str, snap: Snapshot, key: str, scope: str = "") -> Subject:
    return next(s for s in subjects_of(name, snap) if (s.key, s.scope) == (key, scope))


def run(name: str, snap: Snapshot, sample: dict | None = None, subject=None):
    payload = CASES[name].sample if sample is None else sample
    return consequence_of(named(name), snap, payload, subject)


def collection_names(subject: Subject) -> list[str]:
    return [name for name, _ in subject.deps.collections]


def span_ref(span_id: str) -> EvidenceRef:
    return EvidenceRef(kind="span", ref=span_id)


def read_of(item_id: str, rev: int = 0) -> ProvenanceRef:
    return ProvenanceRef(kind="record", ref=item_id, rev=rev)


def bump(snap: Snapshot, item_id: str) -> Snapshot:
    """`snap` with the record `item_id` replaced by its next revision."""
    current = get(snap, item_id)
    return with_replaced(snap, current.model_copy(update={"rev": current.rev + 1}))


def with_records(snap: Snapshot, *item_ids: str) -> Snapshot:
    """`snap` with these records of the payments bundle added."""
    bundle = payments_complete().snapshot
    return with_added(snap, *(get(bundle, item_id) for item_id in item_ids))


def update_answer(**fields) -> dict:
    """An evidenced reply, with `fields` changed."""
    return {**sample_of("identify_belief_updates"), **fields}


def absent_answer(**fields) -> dict:
    """A reply that states no flow updates the belief, with `fields` changed."""
    stated = update_answer(status="stated_absent", source=None, spans=["SP-5"])
    return {**stated, **fields}


UNASSESSED = {"kind": "answer", "status": "not_assessable"}


def marking(snap: Snapshot) -> list[tuple[str, str, str | None]]:
    """The key, scope and destination of each belief subject."""
    return [
        (s.key, s.scope, s.scheduled_into)
        for s in subjects_of("identify_beliefs", snap)
    ]


def expected_marking(holders: tuple[str, ...]) -> list[tuple[str, str, str | None]]:
    return [
        (holder, f"category={category}", SCHEDULED.get(category))
        for holder in holders
        for category in CATEGORIES
    ]


# The method counts, ownership and manifest.


def test_specs_match_method_counts():
    assert [s.name for s in SPECS] == list(NAMES)
    assert [s.name for s in STRUCTURE_SOURCE_SPECS] == [*A_NAMES, *NAMES]
    assert Counter(s.kind for s in SPECS) == EXPECTED_KINDS
    assert Counter(s.label for s in SPECS) == EXPECTED_LABELS


def test_creates_match_ownership():
    for s in SPECS:
        assert set(s.creates) == OWNERSHIP_CREATES[s.name]


def test_revises_match_ownership():
    for s in SPECS:
        assert set(s.revises) == OWNERSHIP_REVISES[s.name]


def test_every_spec_has_a_manifest_row_and_a_fixture():
    rows = [case.name for case in ACTION_MANIFEST]
    first = len(DEFINE_PURPOSE_SPECS) + len(A_NAMES)
    assert rows[first : first + len(NAMES)] == list(NAMES)
    assert all(case.sample for case in CASES.values())
    assert {n: c.snapshot_fixture for n, c in CASES.items()} == FIXTURES


@pytest.mark.parametrize("case", cases_for(SPECS), ids=lambda c: c.name)
def test_manifest(case, request):
    spec = by_name(case.name)
    answer_fields = set(spec.answer.content.model_fields) - {"kind"}
    assert answer_fields == set(case.answer_fields)
    snap = request.getfixturevalue(case.snapshot_fixture)
    assert case.consequence(apply_one(spec, snap, case))


# The shape of each spec.


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_each_spec_names_its_step_and_old_code(spec):
    assert spec.step == STEP
    assert spec.renamed_from == (OLD_CODES[spec.name],)
    assert by_name(OLD_CODES[spec.name]) is spec
    assert spec.title and spec.stop_when
    assert len(spec.procedure) >= 3 and all(spec.procedure)


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_the_specs_ask_the_model_once_per_responsibility_family(spec):
    family = next(f for f in FAMILIES if f.name == FAMILY)
    assert spec.name in family.actions
    assert family.fan_out == "per_responsibility"
    assert spec.kind == "judgement"
    assert spec.family == spec.view == FAMILY
    assert spec.question == f"prompts/templates/questions/{spec.name}.j2"
    assert spec.answer.content.__name__.endswith("Answer")
    assert spec.allowed_extensions == ("spans", "tool_schema")
    assert spec.gates == ()
    assert spec.concepts


def test_cited_specs_name_a_published_source():
    for spec in SPECS:
        assert [(c.source, c.locator) for c in spec.sources] == CITED[spec.name]


def test_only_the_operationalisation_states_a_substitution():
    assert {s.name for s in SPECS if s.substitutions} == {"identify_beliefs"}
    assert named("identify_beliefs").label == "operationalisation"
    assert named("identify_belief_updates").label == "transcription"
    (text,) = named("identify_beliefs").substitutions
    assert "actuator" in text and "sensor" in text and "Handbook" in text


def test_requires_name_earlier_actions_in_method_order():
    order = [s.name for s in ACTION_SPECS]
    for spec in SPECS:
        earlier = order[: order.index(spec.name)]
        assert set(spec.requires) <= set(earlier)
        assert spec.requires == REQUIRES[spec.name]


def test_the_specs_follow_the_first_seven_in_the_registry():
    assert tuple(ACTION_SPECS) == (*DEFINE_PURPOSE_SPECS, *STRUCTURE_SOURCE_SPECS)
    first = len(DEFINE_PURPOSE_SPECS) + len(A_NAMES)
    assert tuple(ACTION_SPECS[first : first + len(SPECS)]) == SPECS
    assert len({s.name for s in ACTION_SPECS}) == len(ACTION_SPECS)


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_spec_digests_are_stable_hex_and_distinct(spec):
    digest = spec_digest(spec)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert spec_digest(spec) == digest
    assert len({spec_digest(s) for s in ACTION_SPECS}) == len(ACTION_SPECS)


# The answers.


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_answers_admit_the_non_answers(spec):
    for payload in (
        {"kind": "not_applicable", "reason": "r"},
        {"kind": "unknown", "note": "n"},
        {"kind": "not_assessable", "missing_input": "m"},
        {"kind": "missing_context", "needs": "spans"},
    ):
        assert spec.answer.validate(payload).kind == payload["kind"]


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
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


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_answer_references_are_the_id_fields(spec):
    paths = {ref.path for ref in spec.answer.references()}
    expected = {
        "identify_beliefs": {"beliefs[].represents[]"},
        "identify_belief_updates": {"source", "sink", "spans[]"},
    }
    assert paths == expected[spec.name]


def test_the_beliefs_declare_each_handle_once():
    answer = named("identify_beliefs").answer
    first, second = sample_of("identify_beliefs")["beliefs"]
    with pytest.raises(ValidationError, match="twice"):
        answer.validate(
            {"kind": "answer", "beliefs": [first, {**second, "handle": "n1"}]}
        )
    assert (
        len(answer.validate({"kind": "answer", "beliefs": [first, second]}).beliefs)
        == 2
    )


def test_a_belief_represents_a_variable_and_lists_its_values():
    answer = named("identify_beliefs").answer
    (first, _) = sample_of("identify_beliefs")["beliefs"]
    for stray in ({"represents": []}, {"values": []}):
        with pytest.raises(ValidationError):
            answer.validate({"kind": "answer", "beliefs": [{**first, **stray}]})
    with pytest.raises(ValidationError):
        answer.validate({"kind": "answer", "beliefs": [{**first, "handle": "B-1"}]})


def test_a_category_with_nothing_to_believe_gives_an_empty_answer():
    answer = named("identify_beliefs").answer
    assert answer.validate({"kind": "answer", "beliefs": []}).beliefs == ()


BLANKED = {"item": "  ", "sink": None, "spans": []}


@pytest.mark.parametrize("status", ["evidenced", "stated_absent"])
@pytest.mark.parametrize("field", ["item", "sink", "spans"])
def test_a_flow_the_reply_names_needs_its_item_sink_and_sentences(status, field):
    answer = named("identify_belief_updates").answer
    omitted = update_answer(status=status)
    del omitted[field]
    blank = update_answer(status=status, **{field: BLANKED[field]})
    for payload in (omitted, blank):
        with pytest.raises(ValidationError):
            answer.validate(payload)


@pytest.mark.parametrize("status", ["evidenced", "stated_absent"])
def test_a_flow_may_leave_its_source_unnamed(status):
    answer = named("identify_belief_updates").answer
    payload = update_answer(status=status)
    del payload["source"]
    assert answer.validate(payload).source is None
    assert answer.validate(update_answer(status=status)).source == "E-1"


def test_an_unassessable_update_names_nothing_else():
    answer = named("identify_belief_updates").answer
    assert answer.validate(UNASSESSED).status == "not_assessable"
    for stray in (
        {"source": "E-1"},
        {"item": "x"},
        {"sink": "E-2"},
        {"spans": ["SP-1"]},
    ):
        with pytest.raises(ValidationError):
            answer.validate({**UNASSESSED, **stray})


def test_the_status_is_one_of_three_outcomes():
    answer = named("identify_belief_updates").answer
    with pytest.raises(ValidationError):
        answer.validate(update_answer(status="partial"))


# The enumerators: the beliefs.


def test_beliefs_are_asked_per_responsibility_and_category(pay_snapshot_beliefs):
    subjects = subjects_of("identify_beliefs", pay_snapshot_beliefs)
    assert len(subjects) == 20
    assert [(s.key, s.scope) for s in subjects] == [
        (holder, f"category={category}")
        for holder in ("R-1", "R-2")
        for category in CATEGORIES
    ]
    assert [s.subjects for s in subjects] == [(s.key,) for s in subjects]


def test_the_categories_are_the_ten_of_the_model():
    assert get_args(BeliefCategory) == CATEGORIES


def test_actuator_and_sensor_beliefs_are_marked_on_the_subjects(pay_snapshot_beliefs):
    for snap in (payments_complete().snapshot, pay_snapshot_beliefs):
        assert marking(snap) == expected_marking(("R-1", "R-2"))


def test_each_holder_has_ten_subjects_with_distinct_scopes():
    snap = payments_complete().snapshot
    subjects = subjects_of("identify_beliefs", snap)
    for holder in {s.key for s in subjects}:
        scopes = [s.scope for s in subjects if s.key == holder]
        assert len(scopes) == len(set(scopes)) == 10
        assert all(re.fullmatch(r"category=[a-z_]+", scope) for scope in scopes)
    marked = {s.scope: s.scheduled_into for s in subjects}
    assert marked["category=actuators"] == "explain_control_path"
    assert marked["category=sensors"] == "check_information_causes"
    assert Counter(marked.values()) == {
        None: 8,
        "explain_control_path": 1,
        "check_information_causes": 1,
    }


def test_the_destinations_are_actions_of_the_method():
    families = {name: f.actions for f in FAMILIES for name in f.actions}
    for destination in SCHEDULED.values():
        assert destination in dict(DESTINATION_STEPS)
        assert destination in families
    assert "explain_control_path" in next(
        f.actions for f in FAMILIES if f.name == "explain_path_and_process_causes"
    )
    assert "check_information_causes" in next(
        f.actions for f in FAMILIES if f.name == "explain_information_causes"
    )


def test_belief_enumeration_is_pure(pay_snapshot_beliefs):
    first = subjects_of("identify_beliefs", pay_snapshot_beliefs)
    assert subjects_of("identify_beliefs", pay_snapshot_beliefs) == first
    snap = payments_complete().snapshot
    assert subjects_of("identify_beliefs", snap) == subjects_of(
        "identify_beliefs", snap
    )


def test_beliefs_wait_for_responsibilities(pay_snapshot_start):
    assert subjects_of("identify_beliefs", pay_snapshot_start) == ()


def test_a_belief_question_reads_its_responsibility_actions_and_variables(
    pay_snapshot_beliefs,
):
    snap = pay_snapshot_beliefs
    subjects = subjects_of("identify_beliefs", snap)
    first, last = subjects[0], subjects[-1]
    assert first.deps.records == (("R-1", 0),)
    assert last.deps.records == (("R-2", 0),)
    assert collection_names(first) == ["control_actions", "variables"]
    documents = (snap.input.use_case, *snap.input.supporting_sources)
    assert first.deps.sources == tuple((d.id, d.digest) for d in documents)
    ours = {s.deps for s in subjects if s.key == "R-1"}
    assert len(ours) == 1
    assert ours != {s.deps for s in subjects if s.key == "R-2"}


def test_a_new_action_reopens_only_the_questions_of_its_issuer(pay_snapshot_beliefs):
    before = subjects_of("identify_beliefs", pay_snapshot_beliefs)
    after = subjects_of("identify_beliefs", with_records(pay_snapshot_beliefs, "CA-1"))
    for old, new in zip(before, after, strict=True):
        assert (new.deps == old.deps) == (old.key == "R-1")


def test_a_new_variable_reopens_every_question(pay_snapshot_beliefs):
    extra = get(pay_snapshot_beliefs, "X-1").model_copy(update={"id": "X-5"})
    before = subjects_of("identify_beliefs", pay_snapshot_beliefs)
    after = subjects_of("identify_beliefs", with_added(pay_snapshot_beliefs, extra))
    assert all(new.deps != old.deps for old, new in zip(before, after, strict=True))
    assert [(s.key, s.scope, s.scheduled_into) for s in after] == [
        (s.key, s.scope, s.scheduled_into) for s in before
    ]


def test_a_revised_responsibility_reopens_only_its_own_questions(pay_snapshot_beliefs):
    before = subjects_of("identify_beliefs", pay_snapshot_beliefs)
    after = subjects_of("identify_beliefs", bump(pay_snapshot_beliefs, "R-2"))
    for old, new in zip(before, after, strict=True):
        assert (new.deps == old.deps) == (old.key == "R-1")
    assert {s.deps.records for s in after if s.key == "R-2"} == {(("R-2", 1),)}


# The enumerators: the belief updates.


def test_updates_are_asked_once_per_belief(pay_snapshot_held_beliefs):
    snap = pay_snapshot_held_beliefs
    subjects = subjects_of("identify_belief_updates", snap)
    assert [s.key for s in subjects] == ["B-1", "B-2"]
    assert [s.subjects for s in subjects] == [("B-1",), ("B-2",)]
    assert {s.scope for s in subjects} == {""}
    assert {s.scheduled_into for s in subjects} == {None}
    assert [s.deps.records for s in subjects] == [(("B-1", 0),), (("B-2", 0),)]
    assert {tuple(collection_names(s)) for s in subjects} == {("information_flows",)}


def test_updates_wait_for_beliefs(pay_snapshot_beliefs):
    assert subjects_of("identify_belief_updates", pay_snapshot_beliefs) == ()


def test_update_enumeration_is_pure(pay_snapshot_held_beliefs):
    snap = pay_snapshot_held_beliefs
    first = subjects_of("identify_belief_updates", snap)
    assert subjects_of("identify_belief_updates", snap) == first


def test_a_flow_about_a_variable_reopens_the_beliefs_that_represent_it(
    pay_snapshot_held_beliefs,
):
    snap = pay_snapshot_held_beliefs
    before = subjects_of("identify_belief_updates", snap)
    carrying_x2 = with_records(snap, "II-1", "IF-1")
    after = subjects_of("identify_belief_updates", carrying_x2)
    assert [new.deps == old.deps for old, new in zip(before, after, strict=True)] == [
        False,
        True,
    ]


def test_a_flow_about_other_variables_reopens_nothing(pay_snapshot_held_beliefs):
    snap = pay_snapshot_held_beliefs
    before = subjects_of("identify_belief_updates", snap)
    carrying_x3 = with_records(snap, "II-2", "IF-2")
    after = subjects_of("identify_belief_updates", carrying_x3)
    assert [new.deps == old.deps for old, new in zip(before, after, strict=True)] == [
        True,
        False,
    ]


def test_a_revised_belief_reopens_only_its_own_question(pay_snapshot_held_beliefs):
    before = subjects_of("identify_belief_updates", pay_snapshot_held_beliefs)
    after = subjects_of(
        "identify_belief_updates", bump(pay_snapshot_held_beliefs, "B-2")
    )
    assert [new.deps == old.deps for old, new in zip(before, after, strict=True)] == [
        True,
        False,
    ]
    assert after[1].deps.records == (("B-2", 1),)


# The beliefs.


def test_each_belief_is_held_by_the_responsibility_asked_about(pay_snapshot_beliefs):
    subject = pick(
        "identify_beliefs", pay_snapshot_beliefs, "R-2", "category=other_controllers"
    )
    delta = run("identify_beliefs", pay_snapshot_beliefs, subject=subject)
    found = delta.new_of(Belief)
    assert [(b.id, b.holder, b.represents, b.category) for b in found] == [
        ("n1", "R-2", ("X-3",), "other_controllers"),
        ("n2", "R-2", ("X-4",), "other_controllers"),
    ]
    assert {(b.basis, b.evidence) for b in found} == {("inference", ())}
    assert {b.derived_from for b in found} == {(ANSWER_REF, read_of("R-2"))}
    assert [n.handle for n in delta.new] == [n.record.id for n in delta.new]
    assert (delta.claims, delta.edits, delta.findings) == ((), (), ())


@pytest.mark.parametrize("category", CATEGORIES)
def test_a_belief_takes_the_category_of_its_question(pay_snapshot_beliefs, category):
    subject = pick(
        "identify_beliefs", pay_snapshot_beliefs, "R-1", f"category={category}"
    )
    delta = run("identify_beliefs", pay_snapshot_beliefs, subject=subject)
    assert {b.category for b in delta.new_of(Belief)} == {category}


def test_the_values_of_a_belief_stay_in_the_answer(pay_snapshot_beliefs):
    assert "values" not in Belief.model_fields
    assert len(sample_of("identify_beliefs")["beliefs"][0]["values"]) == 2
    delta = run("identify_beliefs", pay_snapshot_beliefs)
    assert "received" not in delta.model_dump_json()


def test_a_category_that_gives_nothing_to_believe_creates_nothing(pay_snapshot_beliefs):
    empty = {"kind": "answer", "beliefs": []}
    assert run("identify_beliefs", pay_snapshot_beliefs, empty) == CandidateDelta()


def test_beliefs_settle_into_the_snapshot(pay_snapshot_beliefs):
    spec = named("identify_beliefs")
    applied = apply_one(spec, pay_snapshot_beliefs, CASES[spec.name])
    assert [(b.id, b.holder, b.represents) for b in applied.after.beliefs] == [
        ("B-1", "R-1", ("X-3",)),
        ("B-2", "R-1", ("X-4",)),
    ]


def test_new_beliefs_take_ids_after_the_beliefs_held(pay_snapshot_held_beliefs):
    spec = named("identify_beliefs")
    applied = apply_one(spec, pay_snapshot_held_beliefs, CASES[spec.name])
    assert [b.id for b in applied.after.beliefs] == ["B-1", "B-2", "B-3", "B-4"]


def test_belief_consequences_are_deterministic(pay_snapshot_beliefs):
    subject = pick(
        "identify_beliefs", pay_snapshot_beliefs, "R-1", "category=predictions"
    )
    first = run("identify_beliefs", pay_snapshot_beliefs, subject=subject)
    again = run("identify_beliefs", pay_snapshot_beliefs, subject=subject)
    assert first.model_dump_json() == again.model_dump_json()


# The belief updates.


def test_an_evidenced_update_creates_an_item_a_flow_and_an_update(
    pay_snapshot_held_beliefs,
):
    delta = run("identify_belief_updates", pay_snapshot_held_beliefs)
    (item,) = delta.new_of(InformationItem)
    (flow,) = delta.new_of(InformationFlow)
    (update,) = delta.new_of(BeliefUpdate)
    assert [n.handle for n in delta.new] == ["n1", "n2", "n3"]
    assert [n.record.id for n in delta.new] == ["n1", "n2", "n3"]
    assert (item.label, item.describes) == ("supplier names", ("X-1", "X-2"))
    assert (flow.item, flow.source, flow.sink) == ("n1", "E-1", "E-2")
    assert (flow.role, flow.basis, flow.evidence) == (
        "required",
        "source",
        (span_ref("SP-4"),),
    )
    assert (update.flow, update.belief) == ("n2", "B-1")
    origin = (ANSWER_REF, read_of("B-1"))
    assert {r.derived_from for r in (item, flow, update)} == {origin}
    assert delta.edits == () and delta.findings == ()


def test_an_evidenced_update_makes_an_implementation_claim_on_its_flow(
    pay_snapshot_held_beliefs,
):
    delta = run("identify_belief_updates", pay_snapshot_held_beliefs)
    claim = next(c for c in delta.claims if c.attribute == "implementation")
    assert (claim.id, claim.subject, claim.polarity) == ("n4", "n2", "asserts")
    assert claim.value == ImplementationValue(
        kind="implementation", implementation="evidenced"
    )
    assert claim.status == "known"
    assert claim.scope.items == frozenset({"n2"})
    assert (claim.scope.conditions, claim.scope.exhaustive) == (None, False)
    assert (claim.basis, claim.evidence, claim.rationale) == (
        "source",
        (span_ref("SP-4"),),
        None,
    )
    assert claim.derived_from == (ANSWER_REF, read_of("B-1"))


def test_an_evidenced_update_makes_a_confidentiality_claim_on_its_item(
    pay_snapshot_held_beliefs,
):
    delta = run("identify_belief_updates", pay_snapshot_held_beliefs)
    claim = next(c for c in delta.claims if c.attribute == "confidentiality")
    assert (claim.id, claim.subject, claim.polarity) == ("n5", "n1", "asserts")
    assert claim.value == ConfidentialityValue(kind="confidentiality", level="may_read")
    assert claim.scope.items == frozenset({"E-2"})
    assert (claim.basis, claim.evidence) == ("source", (span_ref("SP-4"),))
    assert [c.attribute for c in delta.claims] == ["implementation", "confidentiality"]


def test_every_implementation_claim_is_scoped_to_its_own_element(
    pay_snapshot_held_beliefs,
):
    for payload in (None, absent_answer(), UNASSESSED):
        delta = run("identify_belief_updates", pay_snapshot_held_beliefs, payload)
        (claim,) = (c for c in delta.claims if c.attribute == "implementation")
        assert claim.scope.items == frozenset({claim.subject})


def test_an_update_without_a_named_source_has_a_placeholder_source(
    pay_snapshot_held_beliefs,
):
    delta = run(
        "identify_belief_updates",
        pay_snapshot_held_beliefs,
        update_answer(source=None),
    )
    (flow,) = delta.new_of(InformationFlow)
    assert flow.source == Placeholder(missing="the source of supplier names")
    assert len(delta.claims) == 2


def test_an_update_describes_the_variables_of_the_belief_asked_about(
    pay_snapshot_held_beliefs,
):
    subject = pick("identify_belief_updates", pay_snapshot_held_beliefs, "B-2")
    delta = run("identify_belief_updates", pay_snapshot_held_beliefs, subject=subject)
    (item,) = delta.new_of(InformationItem)
    (update,) = delta.new_of(BeliefUpdate)
    assert item.describes == ("X-3",)
    assert update.belief == "B-2"
    assert {r.derived_from for r in delta.new_of(BeliefUpdate)} == {
        (ANSWER_REF, read_of("B-2"))
    }


def test_a_stated_absence_creates_a_flow_the_claim_denies(pay_snapshot_held_beliefs):
    delta = run("identify_belief_updates", pay_snapshot_held_beliefs, absent_answer())
    assert [type(n.record) for n in delta.new] == [
        InformationItem,
        InformationFlow,
        BeliefUpdate,
    ]
    (flow,) = delta.new_of(InformationFlow)
    assert flow.source == Placeholder(missing="the source of supplier names")
    assert (flow.sink, flow.role, flow.basis) == ("E-2", "required", "source")
    assert flow.evidence == (span_ref("SP-5"),)
    (claim,) = delta.claims
    assert (claim.id, claim.subject, claim.attribute) == ("n4", "n2", "implementation")
    assert claim.value == ImplementationValue(
        kind="implementation", implementation="stated_absent"
    )
    assert (claim.polarity, claim.basis, claim.evidence) == (
        "asserts",
        "source",
        (span_ref("SP-5"),),
    )


def test_a_stated_absence_may_name_the_source_that_does_not_send(
    pay_snapshot_held_beliefs,
):
    payload = absent_answer(source="E-1")
    delta = run("identify_belief_updates", pay_snapshot_held_beliefs, payload)
    (flow,) = delta.new_of(InformationFlow)
    assert flow.source == "E-1"


def test_a_stated_absence_makes_no_confidentiality_claim(pay_snapshot_held_beliefs):
    delta = run("identify_belief_updates", pay_snapshot_held_beliefs, absent_answer())
    assert {c.attribute for c in delta.claims} == {"implementation"}


def test_an_unassessable_update_records_a_claim_on_the_belief_only(
    pay_snapshot_held_beliefs,
):
    subject = pick("identify_belief_updates", pay_snapshot_held_beliefs, "B-2")
    delta = run(
        "identify_belief_updates", pay_snapshot_held_beliefs, UNASSESSED, subject
    )
    assert delta.new == () and (delta.edits, delta.findings) == ((), ())
    (claim,) = delta.claims
    assert (claim.id, claim.subject, claim.attribute) == ("n1", "B-2", "implementation")
    assert isinstance(claim.value, NotAssessableValue)
    assert claim.value.missing_input.strip()
    assert claim.status == "not_assessable"
    assert (claim.basis, claim.evidence) == ("assumption", ())
    assert claim.rationale and claim.rationale.strip()
    assert claim.derived_from == (ANSWER_REF, read_of("B-2"))


@pytest.mark.parametrize("status", ["evidenced", "stated_absent", "not_assessable"])
def test_update_consequences_are_deterministic(pay_snapshot_held_beliefs, status):
    payload = {
        "evidenced": update_answer(),
        "stated_absent": absent_answer(),
        "not_assessable": UNASSESSED,
    }[status]
    first = run("identify_belief_updates", pay_snapshot_held_beliefs, payload)
    again = run("identify_belief_updates", pay_snapshot_held_beliefs, payload)
    assert first.model_dump_json() == again.model_dump_json()


def test_the_update_settles_into_the_snapshot(pay_snapshot_held_beliefs):
    spec = named("identify_belief_updates")
    applied = apply_one(spec, pay_snapshot_held_beliefs, CASES[spec.name])
    after = applied.after
    (item,) = after.information_items
    (flow,) = after.information_flows
    (update,) = after.belief_updates
    assert (item.id, flow.id, update.id) == ("II-1", "IF-1", "BU-1")
    assert (flow.item, update.flow, update.belief) == ("II-1", "IF-1", "B-1")
    claims = {c.attribute: c for c in after.claims}
    assert claims["implementation"].subject == "IF-1"
    assert claims["confidentiality"].subject == "II-1"
