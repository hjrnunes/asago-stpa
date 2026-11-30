"""Tests for the belief and path actions of the control-structure step: the
beliefs of each responsibility, the updates that feed them, the path of each
control action, the profile of each controller and the assessment of each
update."""

import json
import re
from collections import Counter
from typing import get_args

import pytest
from contract.builders import payments_complete
from manifest import ACTION_MANIFEST
from method_helpers import apply_edits, apply_one, consequence_of, settle
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES
from pydantic import ValidationError

from asago_stpa.delta import CandidateDelta
from asago_stpa.logic.claim_state import find_conflicts
from asago_stpa.logic.ledger_state import DESTINATION_STEPS
from asago_stpa.method.common import ANSWER_REF
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.method.structure_sources import STRUCTURE_SOURCE_SPECS, _into_holder
from asago_stpa.model.base import (
    Duration,
    EvidenceRef,
    Placeholder,
    ProvenanceRef,
    QuestionDeps,
    cube,
)
from asago_stpa.model.claims import (
    AuthorityValue,
    BindingValue,
    ConfidentialityValue,
    ControlledByValue,
    DecisionRuleValue,
    EffectValue,
    EventRef,
    FreshnessValue,
    ImplementationValue,
    NotAssessableValue,
    UnknownValue,
)
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import (
    Belief,
    BeliefCategory,
    BeliefCondition,
    BeliefUpdate,
    ControlFlow,
    DecisionCondition,
    InformationFlow,
    InformationItem,
    InputCondition,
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
TRACE = "trace_control_paths"
PROFILE = "profile_controllers"
ASSESS = "assess_belief_updates"
PATH_NAMES = (TRACE, PROFILE, ASSESS)
ALL_NAMES = (*NAMES, *PATH_NAMES)
ALL_SPECS = tuple(s for s in STRUCTURE_SOURCE_SPECS if s.name in ALL_NAMES)
EXPECTED_KINDS = {"judgement": 5}
EXPECTED_LABELS = {"transcription": 1, "operationalisation": 3, "ours": 1}
OLD_CODES = {"identify_beliefs": "C8", "identify_belief_updates": "C9"}
PATH_OLD_CODES = {
    TRACE: ("C11",),
    PROFILE: ("C12",),
    ASSESS: ("C13", "assess_source_authority"),
}
CASES = {c.name: c for c in ACTION_MANIFEST if c.name in ALL_NAMES}

HANDBOOK = "STPA Handbook"
THESIS = "Thomas thesis"
FLEMING = "Fleming thesis"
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
        "apply_structure_revisions",
    ),
    "identify_belief_updates": ("identify_beliefs",),
}
FIXTURES = {
    "identify_beliefs": "pay_snapshot_beliefs",
    "identify_belief_updates": "pay_snapshot_held_beliefs",
    TRACE: "pay_snapshot_tool_actions",
    PROFILE: "pay_snapshot_controllers",
    ASSESS: "pay_snapshot_updates",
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


def inadequate_answer(**fields) -> dict:
    """A reply that says the flow which updates the belief falls short, with
    `fields` changed."""
    shown = update_answer(status="demonstrated_inadequate", spans=["SP-5"])
    return {**shown, **fields}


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


RULE = {
    "conditions": {
        "beliefs": [{"belief": "B-1", "values": ["delegated"]}],
        "inputs": [{"flow": "IF-1", "state": "received", "label": None}],
    },
    "outcome": "issue",
}
ROW_DESTINATIONS = {2: "explain_control_path", 4: "check_information_causes"}
CONTROLLERS = ("E-1", "E-2")


def trace_answer(**fields) -> dict:
    """A reply that traces the path of one action, with `fields` changed."""
    return {**sample_of(TRACE), **fields}


def profile_answer(**fields) -> dict:
    return {**sample_of(PROFILE), **fields}


def rule_answer(**fields) -> dict:
    """A reply that names the control flow `CF-1` and gives a decision rule."""
    return profile_answer(refs=["CF-1"], decision_rule={**RULE, **fields})


def authority_answer(**fields) -> dict:
    """A reply with one authority reading, with the fields of that reading changed."""
    sample = sample_of(ASSESS)
    return {**sample, "authority": {**sample["authority"], **fields}}


def reading(**fields) -> dict:
    """One freshness reading, with `fields` changed."""
    return {**sample_of(ASSESS)["freshness_readings"][0], **fields}


def readings_answer(*found: dict, authority: dict | None = None) -> dict:
    return {"kind": "answer", "authority": authority, "freshness_readings": list(found)}


def claim_of(delta: CandidateDelta, attribute: str):
    return next(c for c in delta.claims if c.attribute == attribute)


def classified(snap: Snapshot, span: str, payload: str, answer_id: str = "ANS-1"):
    """`snap` with an accepted answer to the classification of one sentence."""
    record = Answer(
        id=answer_id,
        question=QuestionKey(action="classify_source_spans", subject=span),
        request_id=f"req-{answer_id}",
        content_digest="digest",
        payload_json=payload,
        premises=QuestionDeps(),
    )
    return with_added(snap, record)


def tagged(snap: Snapshot, span: str, *roles: str, answer_id: str = "ANS-1"):
    """`snap` with an answer that gives each role, in turn, to a new entity."""
    numbers = range(1, len(roles) + 1)
    entities = [
        {"handle": f"n{i}", "name": f"part {i}", "kind": "software"} for i in numbers
    ]
    tags = [
        {
            "entity": f"n{i}",
            "role": role,
            "behaviour": "acts",
            "justification": "The sentence says so.",
        }
        for i, role in zip(numbers, roles, strict=True)
    ]
    payload = json.dumps({"kind": "answer", "tags": tags, "entities": entities})
    return classified(snap, span, payload, answer_id)


def marks(snap: Snapshot) -> dict[tuple[str, str], str]:
    """The destination of each profile subject that is only marked."""
    return {
        (s.key, s.scope): s.scheduled_into
        for s in subjects_of(PROFILE, snap)
        if s.scheduled_into
    }


def all_marks(controllers: tuple[str, ...] = CONTROLLERS) -> dict[tuple[str, str], str]:
    return {
        (controller, f"row={row}"): destination
        for controller in controllers
        for row, destination in ROW_DESTINATIONS.items()
    }


def with_evidence(snap: Snapshot, item_id: str, *spans: str) -> Snapshot:
    """`snap` with the record `item_id` revised to cite `spans`."""
    current = get(snap, item_id)
    cited = tuple(span_ref(span) for span in spans)
    update = {"rev": current.rev + 1, "evidence": cited}
    return with_replaced(snap, current.model_copy(update=update))


# The method counts, ownership and manifest.


def test_specs_match_method_counts():
    assert [s.name for s in SPECS] == list(NAMES)
    assert [s.name for s in ALL_SPECS] == list(ALL_NAMES)
    assert [s.name for s in STRUCTURE_SOURCE_SPECS] == [
        *A_NAMES,
        *NAMES,
        *PATH_NAMES,
    ]
    assert Counter(s.kind for s in ALL_SPECS) == EXPECTED_KINDS
    assert Counter(s.label for s in ALL_SPECS) == EXPECTED_LABELS


def test_creates_match_ownership():
    for s in ALL_SPECS:
        assert set(s.creates) == OWNERSHIP_CREATES[s.name]


def test_revises_match_ownership():
    for s in ALL_SPECS:
        assert set(s.revises) == OWNERSHIP_REVISES[s.name]


def test_every_spec_has_a_manifest_row_and_a_fixture():
    rows = [case.name for case in ACTION_MANIFEST]
    assert set(ALL_NAMES) <= set(rows)
    assert all(case.sample for case in CASES.values())
    assert {n: c.snapshot_fixture for n, c in CASES.items()} == FIXTURES


@pytest.mark.parametrize("name", ALL_NAMES)
def test_manifest(name, request):
    case = CASES[name]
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
    shown_by_default = spec.name != "identify_beliefs"
    assert spec.allowed_extensions == (
        ("tool_schema",) if shown_by_default else ("spans", "tool_schema")
    )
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
    order = [s.name for s in ACTION_SPECS]
    positions = [order.index(s.name) for s in SPECS]
    assert positions == sorted(positions)
    assert positions[0] > order.index("apply_structure_revisions")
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
        "identify_belief_updates": {"source", "sink", "spans[]", "flows[]"},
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


FLOW_STATUSES = ["evidenced", "stated_absent", "demonstrated_inadequate"]


@pytest.mark.parametrize("status", FLOW_STATUSES)
@pytest.mark.parametrize("field", ["item", "sink", "spans"])
def test_a_flow_the_reply_names_needs_its_item_sink_and_sentences(status, field):
    answer = named("identify_belief_updates").answer
    omitted = update_answer(status=status)
    del omitted[field]
    blank = update_answer(status=status, **{field: BLANKED[field]})
    for payload in (omitted, blank):
        with pytest.raises(ValidationError):
            answer.validate(payload)


@pytest.mark.parametrize("status", FLOW_STATUSES)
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


def _tracing(snap: Snapshot) -> Snapshot:
    """`snap` where R-1 traces to SC-1a, whose vulnerability V-1 is about X-1, and
    R-2 traces to SC-5a, whose vulnerability V-5 is about X-3."""

    def next_of(item_id: str, **fields):
        record = get(snap, item_id)
        return record.model_copy(update={"rev": record.rev + 1, **fields})

    return with_replaced(
        snap,
        next_of("R-1", traces_to=("SC-1a",)),
        next_of("R-2", traces_to=("SC-5a",)),
        next_of("V-1", about=("X-1",)),
        next_of("V-5", about=("X-3",)),
    )


def test_a_new_variable_of_the_vulnerability_reopens_only_its_responsibility(
    pay_snapshot_beliefs,
):
    snap = _tracing(pay_snapshot_beliefs)
    extra = get(snap, "X-1").model_copy(update={"id": "X-5"})
    vulnerability = get(snap, "V-1")
    linked = vulnerability.model_copy(
        update={"rev": vulnerability.rev + 1, "about": ("X-1", "X-5")}
    )
    after = with_replaced(with_added(snap, extra), linked)
    before_q = subjects_of("identify_beliefs", snap)
    after_q = subjects_of("identify_beliefs", after)
    for old, new in zip(before_q, after_q, strict=True):
        assert (new.deps != old.deps) == (old.key == "R-1")
    assert [(s.key, s.scope, s.scheduled_into) for s in after_q] == [
        (s.key, s.scope, s.scheduled_into) for s in before_q
    ]


def test_a_variable_no_vulnerability_of_the_responsibility_is_about_reopens_nothing(
    pay_snapshot_beliefs,
):
    snap = _tracing(pay_snapshot_beliefs)
    extra = get(snap, "X-1").model_copy(update={"id": "X-5"})
    before = subjects_of("identify_beliefs", snap)
    after = subjects_of("identify_beliefs", with_added(snap, extra))
    assert [s.deps for s in after] == [s.deps for s in before]


def test_the_parts_of_a_variable_of_the_vulnerability_are_read(pay_snapshot_beliefs):
    snap = _tracing(pay_snapshot_beliefs)
    part = get(snap, "X-2")
    renamed = part.model_copy(update={"rev": part.rev + 1, "name": "another name"})
    before = subjects_of("identify_beliefs", snap)
    after = subjects_of("identify_beliefs", with_replaced(snap, renamed))
    for old, new in zip(before, after, strict=True):
        assert (new.deps != old.deps) == (old.key == "R-1")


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
    assert {tuple(collection_names(s)) for s in subjects} == {
        ("information_flows", "information_items", "allocations", "entities")
    }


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


def _another_entity(snap: Snapshot, basis: str) -> Snapshot:
    first = snap.entities[0]
    other = first.model_copy(
        update={"id": "E-99", "name": "A newly named party", "basis": basis}
    )
    return with_added(snap, other)


def test_an_entity_the_sources_name_reopens_every_belief_update(
    pay_snapshot_held_beliefs,
):
    snap = pay_snapshot_held_beliefs
    after = _another_entity(snap, "source")
    assert [
        new.deps != old.deps
        for old, new in zip(
            subjects_of("identify_belief_updates", snap),
            subjects_of("identify_belief_updates", after),
            strict=True,
        )
    ] == [True, True]


def test_an_entity_a_reply_declares_reopens_no_belief_update(
    pay_snapshot_held_beliefs,
):
    snap = pay_snapshot_held_beliefs
    after = _another_entity(snap, "inference")
    assert subjects_of("identify_belief_updates", after) == subjects_of(
        "identify_belief_updates", snap
    )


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
    """The holder believes `X-3` already, so the reply makes only the belief about
    `X-4`, under the next id."""
    spec = named("identify_beliefs")
    applied = apply_one(spec, pay_snapshot_held_beliefs, CASES[spec.name])
    assert [(b.id, b.represents) for b in applied.after.beliefs[1:]] == [
        ("B-2", ("X-3",)),
        ("B-3", ("X-4",)),
    ]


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
    for payload in (None, absent_answer(), inadequate_answer(), UNASSESSED):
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


def test_a_flow_shown_inadequate_creates_the_records_of_a_flow(
    pay_snapshot_held_beliefs,
):
    delta = run(
        "identify_belief_updates", pay_snapshot_held_beliefs, inadequate_answer()
    )
    assert [type(n.record) for n in delta.new] == [
        InformationItem,
        InformationFlow,
        BeliefUpdate,
    ]
    (flow,) = delta.new_of(InformationFlow)
    assert (flow.source, flow.sink) == ("E-1", "E-2")
    assert (flow.role, flow.basis) == ("required", "source")
    assert flow.evidence == (span_ref("SP-5"),)
    (update,) = delta.new_of(BeliefUpdate)
    assert (update.flow, update.belief) == ("n2", "B-1")


def test_a_flow_shown_inadequate_is_stated_so_on_the_flow(pay_snapshot_held_beliefs):
    delta = run(
        "identify_belief_updates", pay_snapshot_held_beliefs, inadequate_answer()
    )
    claim = next(c for c in delta.claims if c.attribute == "implementation")
    assert (claim.id, claim.subject, claim.polarity) == ("n4", "n2", "asserts")
    assert claim.value == ImplementationValue(
        kind="implementation", implementation="demonstrated_inadequate"
    )
    assert claim.status == "known"
    assert claim.scope.items == frozenset({"n2"})
    assert (claim.basis, claim.evidence, claim.rationale) == (
        "source",
        (span_ref("SP-5"),),
        None,
    )
    assert claim.derived_from == (ANSWER_REF, read_of("B-1"))


def test_a_flow_shown_inadequate_still_lets_the_sink_read_its_item(
    pay_snapshot_held_beliefs,
):
    delta = run(
        "identify_belief_updates", pay_snapshot_held_beliefs, inadequate_answer()
    )
    assert [c.attribute for c in delta.claims] == ["implementation", "confidentiality"]
    claim = next(c for c in delta.claims if c.attribute == "confidentiality")
    assert (claim.id, claim.subject, claim.polarity) == ("n5", "n1", "asserts")
    assert claim.value == ConfidentialityValue(kind="confidentiality", level="may_read")
    assert claim.scope.items == frozenset({"E-2"})
    assert (claim.basis, claim.evidence) == ("source", (span_ref("SP-5"),))


def test_an_unassessable_update_records_a_claim_on_the_belief_only(
    pay_snapshot_held_beliefs,
):
    subject = pick("identify_belief_updates", pay_snapshot_held_beliefs, "B-2")
    delta = run(
        "identify_belief_updates", pay_snapshot_held_beliefs, UNASSESSED, subject
    )
    assert delta.new == () and delta.edits == ()
    (gap,) = delta.findings
    assert gap.id == "n2"
    assert (gap.rule, gap.kind, gap.severity) == (
        "structure.feedback_undocumented",
        "coverage_gap",
        "warning",
    )
    assert gap.subjects == ("B-2",) and gap.status == "open"
    assert set(subject.deps.collections) <= set(gap.dependencies.collections)
    assert [n for n, _ in gap.dependencies.collections][-1] == "flows_into_holder:B-2"
    (claim,) = delta.claims
    assert (claim.id, claim.subject, claim.attribute) == ("n1", "B-2", "implementation")
    assert isinstance(claim.value, NotAssessableValue)
    assert claim.value.missing_input.strip()
    assert claim.status == "not_assessable"
    assert (claim.basis, claim.evidence) == ("assumption", ())
    assert claim.rationale and claim.rationale.strip()
    assert claim.derived_from == (ANSWER_REF, read_of("B-2"))


def test_a_flow_into_the_holder_leaves_an_unassessed_update_without_a_feedback_gap(
    pay_snapshot_held_beliefs,
):
    snap = asked_for_update(pay_snapshot_held_beliefs, update_answer(), "B-2")
    belief = next(b for b in snap.beliefs if b.id == "B-2")
    assert _into_holder(snap, belief)
    subject = pick("identify_belief_updates", snap, "B-2")
    delta = run("identify_belief_updates", snap, UNASSESSED, subject)
    assert delta.findings == () and len(delta.claims) == 1


def test_a_flow_shown_or_stated_absent_raises_no_feedback_gap(
    pay_snapshot_held_beliefs,
):
    for answer in (update_answer(), absent_answer(), inadequate_answer()):
        delta = run("identify_belief_updates", pay_snapshot_held_beliefs, answer)
        assert delta.findings == ()


@pytest.mark.parametrize(
    "status",
    ["evidenced", "stated_absent", "demonstrated_inadequate", "not_assessable"],
)
def test_update_consequences_are_deterministic(pay_snapshot_held_beliefs, status):
    payload = {
        "evidenced": update_answer(),
        "stated_absent": absent_answer(),
        "demonstrated_inadequate": inadequate_answer(),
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


def asked_for_update(snap: Snapshot, payload: dict, key: str = "B-1") -> Snapshot:
    """`snap` after the answer `ANS-1` to the question about the belief `key` gave
    `payload`: the records and claims it made cite that answer."""
    subject = pick("identify_belief_updates", snap, key)
    delta = run("identify_belief_updates", snap, payload, subject)
    _, made = settle(snap, delta)
    answer = Answer(
        id="ANS-1",
        question=QuestionKey(action="identify_belief_updates", subject=key),
        request_id="req-1",
        content_digest="digest-1",
        payload_json=json.dumps(payload),
        premises=subject.deps,
    )
    cites = ProvenanceRef(kind="answer", ref="ANS-1", rev=0)
    held = tuple(
        record.model_copy(
            update={
                "derived_from": tuple(
                    cites if ref == ANSWER_REF else ref for ref in record.derived_from
                )
            }
        )
        for record in made
    )
    return with_added(snap, answer, *held)


def asked_again(snap: Snapshot, payload: dict, key: str = "B-1") -> CandidateDelta:
    """The delta of the question about the belief `key` asked again on `snap`."""
    subject = pick("identify_belief_updates", snap, key)
    return run("identify_belief_updates", snap, payload, subject)


def test_an_update_asked_again_with_the_same_flow_makes_no_new_records(
    pay_snapshot_held_beliefs,
):
    snap = asked_for_update(pay_snapshot_held_beliefs, update_answer())
    delta = asked_again(snap, update_answer())
    assert (delta.new, delta.findings) == ((), ())
    assert [edit.id for edit in delta.edits] == ["II-1", "IF-1", "BU-1"]
    assert {tuple(name for name, _ in edit.fields) for edit in delta.edits} == {
        ("derived_from",)
    }


def test_an_update_asked_again_rests_on_the_new_answer(pay_snapshot_held_beliefs):
    snap = asked_for_update(pay_snapshot_held_beliefs, update_answer())
    (item,) = snap.information_items
    assert item.derived_from[0].ref == "ANS-1"
    after = apply_edits(snap, asked_again(snap, update_answer()).edits)
    held = (*after.information_items, *after.information_flows, *after.belief_updates)
    assert [record.rev for record in held] == [0, 0, 0]
    assert {record.derived_from for record in held} == {(ANSWER_REF, read_of("B-1"))}


def test_an_update_asked_again_states_its_claims_on_the_records_it_holds(
    pay_snapshot_held_beliefs,
):
    snap = asked_for_update(pay_snapshot_held_beliefs, update_answer())
    delta = asked_again(snap, update_answer())
    claims = {c.attribute: c for c in delta.claims}
    assert [c.attribute for c in delta.claims] == ["implementation", "confidentiality"]
    assert (claims["implementation"].subject, claims["implementation"].scope.items) == (
        "IF-1",
        frozenset({"IF-1"}),
    )
    assert (
        claims["confidentiality"].subject,
        claims["confidentiality"].scope.items,
    ) == ("II-1", frozenset({"E-2"}))
    assert len({c.id for c in delta.claims}) == 2
    assert {c.derived_from for c in delta.claims} == {(ANSWER_REF, read_of("B-1"))}


def test_an_update_asked_again_as_a_stated_absence_keeps_the_flow(
    pay_snapshot_held_beliefs,
):
    snap = asked_for_update(pay_snapshot_held_beliefs, update_answer())
    delta = asked_again(snap, update_answer(status="stated_absent"))
    assert delta.new == ()
    assert [edit.id for edit in delta.edits] == ["II-1", "IF-1", "BU-1"]
    (claim,) = delta.claims
    assert (claim.subject, claim.attribute) == ("IF-1", "implementation")
    assert claim.value == ImplementationValue(
        kind="implementation", implementation="stated_absent"
    )


def test_an_update_asked_again_as_an_inadequate_flow_keeps_the_flow(
    pay_snapshot_held_beliefs,
):
    snap = asked_for_update(pay_snapshot_held_beliefs, update_answer())
    delta = asked_again(snap, update_answer(status="demonstrated_inadequate"))
    assert delta.new == ()
    assert [edit.id for edit in delta.edits] == ["II-1", "IF-1", "BU-1"]
    claims = {c.attribute: c for c in delta.claims}
    assert [c.attribute for c in delta.claims] == ["implementation", "confidentiality"]
    assert claims["implementation"].subject == "IF-1"
    assert claims["implementation"].value == ImplementationValue(
        kind="implementation", implementation="demonstrated_inadequate"
    )
    assert claims["confidentiality"].subject == "II-1"


@pytest.mark.parametrize(
    "change",
    [{"sink": "E-3"}, {"source": "E-3"}, {"item": "invoice amounts"}, {"spans": []}],
)
def test_an_update_asked_again_with_another_flow_makes_a_new_one(
    pay_snapshot_held_beliefs, change
):
    snap = asked_for_update(pay_snapshot_held_beliefs, update_answer())
    again = update_answer(**change)
    if change == {"spans": []}:
        again = update_answer(spans=["SP-5"])
    delta = asked_again(snap, again)
    assert [type(n.record) for n in delta.new] == [
        InformationItem,
        InformationFlow,
        BeliefUpdate,
    ]
    assert delta.edits == ()


def test_an_update_asked_again_after_an_unassessed_answer_makes_the_flow(
    pay_snapshot_held_beliefs,
):
    snap = asked_for_update(pay_snapshot_held_beliefs, UNASSESSED)
    delta = asked_again(snap, update_answer())
    assert len(delta.new) == 3 and delta.edits == ()


def test_an_update_of_another_belief_is_not_the_one_held(pay_snapshot_held_beliefs):
    snap = asked_for_update(pay_snapshot_held_beliefs, update_answer(), "B-1")
    delta = asked_again(snap, update_answer(), "B-2")
    assert len(delta.new) == 3 and delta.edits == ()


# The shape of the path, profile and assessment specs.

FAN_OUTS = {
    TRACE: "per_responsibility",
    PROFILE: "per_controller",
    ASSESS: "per_responsibility",
}
PATH_CITED = {
    TRACE: [(HANDBOOK, "pp. 27-30"), (THESIS, "section 3.4.1, Figure 22")],
    PROFILE: [(FLEMING, "section 3.2, Table 7")],
    ASSESS: [],
}
PATH_REQUIRES = {
    TRACE: ("identify_control_actions", "allocate_variables", "seed_from_tool_schemas"),
    PROFILE: (
        "assign_responsibilities",
        "classify_source_spans",
        "identify_belief_updates",
        "trace_control_paths",
    ),
    ASSESS: ("identify_belief_updates",),
}
PATH_EXTENSIONS = {
    TRACE: ("tool_schema",),
    PROFILE: ("spans",),
    ASSESS: ("tool_schema",),
}


@pytest.mark.parametrize("name", PATH_NAMES)
def test_each_path_spec_names_its_step_and_old_codes(name):
    spec = named(name)
    assert spec.step == STEP
    assert spec.renamed_from == PATH_OLD_CODES[name]
    assert all(by_name(code) is spec for code in spec.renamed_from)
    assert spec.title and spec.stop_when
    assert len(spec.procedure) >= 3 and all(spec.procedure)


@pytest.mark.parametrize("name", PATH_NAMES)
def test_each_path_spec_asks_its_family(name):
    spec = named(name)
    family = next(f for f in FAMILIES if f.name == spec.family)
    assert name in family.actions
    assert family.fan_out == FAN_OUTS[name]
    assert spec.kind == "judgement"
    assert spec.family == spec.view == (PROFILE if name == PROFILE else FAMILY)
    assert spec.question == f"prompts/templates/questions/{name}.j2"
    assert spec.answer.content.__name__.endswith("Answer")
    assert spec.allowed_extensions == PATH_EXTENSIONS[name]
    assert spec.gates == ()
    assert spec.concepts


def test_path_specs_name_published_sources():
    for name in PATH_NAMES:
        assert [(c.source, c.locator) for c in named(name).sources] == PATH_CITED[name]


def test_path_specs_state_how_they_differ_from_their_sources():
    assert named(TRACE).label == named(PROFILE).label == "operationalisation"
    assert named(ASSESS).label == "ours"
    assert named(TRACE).substitutions and named(ASSESS).substitutions == ()
    (text,) = named(PROFILE).substitutions
    assert {"controller", "actuator", "sensor"} <= set(re.findall(r"[a-z]+", text))


def test_path_specs_require_earlier_actions_in_method_order():
    order = [s.name for s in ACTION_SPECS]
    for name in PATH_NAMES:
        spec = named(name)
        assert set(spec.requires) <= set(order[: order.index(name)])
        assert spec.requires == PATH_REQUIRES[name]


def test_the_path_specs_close_the_structure_sources_in_the_registry():
    order = [s.name for s in ACTION_SPECS]
    assert order.index(TRACE) == len(DEFINE_PURPOSE_SPECS) + len(A_NAMES)
    positions = [order.index(n) for n in (PROFILE, ASSESS)]
    assert positions == sorted(positions)
    assert positions[0] > order.index("apply_structure_revisions")
    assert len({s.name for s in ACTION_SPECS}) == len(ACTION_SPECS)


@pytest.mark.parametrize("name", PATH_NAMES)
def test_path_spec_digests_are_stable_hex_and_distinct(name):
    digest = spec_digest(named(name))
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert spec_digest(named(name)) == digest
    assert len({spec_digest(s) for s in ACTION_SPECS}) == len(ACTION_SPECS)


def test_only_the_trace_narrows_a_reply_field():
    assert {s.name for s in ACTION_SPECS if s.choices is not None} == {TRACE}


def test_the_choices_stay_out_of_the_digest():
    spec = named(TRACE)
    swapped = spec.model_copy(
        update={"choices": lambda snap, subject: (("binding", ("x",)),)}
    )
    assert spec_digest(swapped) == spec_digest(spec)


# The answers of the path, profile and assessment actions.


@pytest.mark.parametrize("name", PATH_NAMES)
def test_path_answers_admit_the_non_answers(name):
    for payload in (
        {"kind": "not_applicable", "reason": "r"},
        {"kind": "unknown", "note": "n"},
        {"kind": "not_assessable", "missing_input": "m"},
        {"kind": "missing_context", "needs": "spans"},
    ):
        assert named(name).answer.validate(payload).kind == payload["kind"]


@pytest.mark.parametrize("name", PATH_NAMES)
def test_path_answers_reject_an_extra_field_and_each_missing_one(name):
    answer = named(name).answer
    sample = sample_of(name)
    with pytest.raises(ValidationError):
        answer.validate({**sample, "extra": 1})
    required = [
        k
        for k, f in answer.content.model_fields.items()
        if k != "kind" and f.is_required()
    ]
    assert required
    for field in required:
        with pytest.raises(ValidationError):
            answer.validate({k: v for k, v in sample.items() if k != field})


def test_path_answer_references_are_the_id_fields():
    expected = {
        TRACE: {
            "recipient",
            "path[]",
            "effects[].variable",
            "carried[].describes[]",
            "spans[]",
        },
        PROFILE: {
            "refs[]",
            "decision_rule.conditions.beliefs[].belief",
            "decision_rule.conditions.inputs[].flow",
        },
        ASSESS: {
            "authority.facts[]",
            "authority.conditions[].variable",
            "authority.spans[]",
            "freshness_readings[].invalidating_events[].ref",
            "freshness_readings[].invalidating_events[].condition[].variable",
            "freshness_readings[].spans[]",
        },
    }
    for name in PATH_NAMES:
        assert {r.path for r in named(name).answer.references()} == expected[name]


def test_the_binding_is_a_plain_string_the_choices_narrow():
    answer = named(TRACE).answer
    assert answer.validate(trace_answer(binding="anything")).binding == "anything"
    with pytest.raises(ValidationError):
        answer.validate({k: v for k, v in trace_answer().items() if k != "binding"})


def test_a_delay_or_withdrawal_names_the_effect_it_concerns():
    answer = named(TRACE).answer
    with pytest.raises(ValidationError, match="effect"):
        answer.validate(trace_answer(effects=[]))
    quiet = trace_answer(
        effects=[], dispatch_delay=None, delay=None, withdrawable=None, carried=[]
    )
    assert answer.validate(quiet).effects == ()


def test_carried_information_names_the_recipient_that_receives_it():
    answer = named(TRACE).answer
    with pytest.raises(ValidationError, match="recipient"):
        answer.validate(trace_answer(recipient=None))
    assert answer.validate(trace_answer(recipient=None, carried=[])).carried == ()


def test_a_trace_names_each_effect_once_and_says_what_it_is():
    answer = named(TRACE).answer
    first = {"variable": "X-4", "result": "the payment settles"}
    with pytest.raises(ValidationError, match="twice"):
        answer.validate(trace_answer(effects=[first, {**first, "result": "r"}]))
    for stray in ({"result": "  "}, {"variable": "X-3", "result": ""}):
        with pytest.raises(ValidationError):
            answer.validate(trace_answer(effects=[{**first, **stray}]))


def test_a_carried_item_has_a_label_and_describes_a_variable():
    answer = named(TRACE).answer
    item = {"item": "payment instruction", "describes": ["X-4"]}
    for stray in ({"item": " "}, {"describes": []}):
        with pytest.raises(ValidationError):
            answer.validate(trace_answer(carried=[{**item, **stray}]))


def test_a_profile_says_either_what_it_found_or_that_there_is_nothing():
    answer = named(PROFILE).answer
    assert answer.validate(profile_answer(refs=[], none=True)).none is True
    for stray in ({"refs": ["E-2"]}, {"decision_rule": RULE}):
        with pytest.raises(ValidationError, match="nothing"):
            answer.validate(profile_answer(**{"refs": [], "none": True, **stray}))


def test_a_decision_rule_names_the_flows_it_governs():
    answer = named(PROFILE).answer
    with pytest.raises(ValidationError, match="control flow"):
        answer.validate(profile_answer(refs=[], decision_rule=RULE))
    assert answer.validate(rule_answer()).decision_rule.outcome == "issue"
    with pytest.raises(ValidationError):
        answer.validate(rule_answer(outcome="skip"))


def test_a_condition_tests_a_belief_or_an_input():
    answer = named(PROFILE).answer
    belief = RULE["conditions"]["beliefs"][0]
    flow = RULE["conditions"]["inputs"][0]
    bad = (
        {"beliefs": [{**belief, "values": []}], "inputs": []},
        {"beliefs": [], "inputs": [{**flow, "state": "contains", "label": None}]},
        {"beliefs": [], "inputs": [{**flow, "state": "received", "label": "paid"}]},
        {"beliefs": [], "inputs": [{**flow, "state": "seen"}]},
    )
    for conditions in bad:
        with pytest.raises(ValidationError):
            answer.validate(rule_answer(conditions=conditions))
    good = {"beliefs": [], "inputs": [{**flow, "state": "contains", "label": "paid"}]}
    assert answer.validate(rule_answer(conditions=good))


def test_an_assessment_may_give_nothing_or_only_one_part():
    answer = named(ASSESS).answer
    assert answer.validate(readings_answer()).freshness_readings == ()
    assert answer.validate(readings_answer(reading())).authority is None
    assert answer.validate(authority_answer()).authority.facts == ("X-2",)


def test_an_authority_reading_names_facts_and_typed_conditions():
    answer = named(ASSESS).answer
    entry = {"variable": "X-1", "values": ["delegated"]}
    for stray in (
        {"facts": []},
        {"level": "maybe"},
        {"observation": "guesses"},
        {"conditions": [{**entry, "values": []}]},
        {"conditions": [entry, {**entry, "values": ["revoked"]}]},
    ):
        with pytest.raises(ValidationError):
            answer.validate(authority_answer(**stray))


def test_a_freshness_reading_gives_each_field_a_typed_value():
    answer = named(ASSESS).answer
    event = {"kind": "state_change", "ref": "X-2", "condition": []}
    for stray in (
        {"update_guarantee": "sometimes"},
        {"validity_point": "later"},
        {"event_window": "maybe"},
        {"revalidation": "ignore"},
        {"max_observation_age": {"amount": 1, "unit": "fortnight"}},
        {"invalidating_events": [{**event, "kind": "rumour"}]},
        {"invalidating_events": [{**event, "condition": [{"variable": "X-1"}]}]},
    ):
        with pytest.raises(ValidationError):
            answer.validate(readings_answer(reading(**stray)))
    assert answer.validate(readings_answer(reading(invalidating_events=None)))
    assert answer.validate(readings_answer(reading(invalidating_events=[])))


# The enumerator: the paths of the control actions.


def collection_digest(subject: Subject, name: str) -> str:
    return dict(subject.deps.collections)[name]


def test_a_path_is_asked_once_per_confirmed_action(pay_snapshot_tool_actions):
    snap = pay_snapshot_tool_actions
    subjects = subjects_of(TRACE, snap)
    assert [(s.key, s.scope) for s in subjects] == [("CA-1", ""), ("CA-2", "")]
    assert [s.subjects for s in subjects] == [("CA-1",), ("CA-2",)]
    assert {s.scheduled_into for s in subjects} == {None}
    assert [s.deps.records for s in subjects] == [(), ()]
    assert [tuple(collection_names(s)) for s in subjects] == [
        ("control_action:CA-1", "entities", "variables", "tool_catalog"),
        ("control_action:CA-2", "entities", "variables", "tool_catalog"),
    ]


def revised_action(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    record = get(snap, item_id)
    return with_replaced(
        snap, record.model_copy(update={"rev": record.rev + 1, **changes})
    )


def test_a_renamed_action_keeps_its_path_and_any_other_change_reopens_it(
    pay_snapshot_tool_actions,
):
    snap = pay_snapshot_tool_actions
    (before,) = (s for s in subjects_of(TRACE, snap) if s.key == "CA-1")
    renamed = revised_action(snap, "CA-1", label="send the weekly summary")
    (after,) = (s for s in subjects_of(TRACE, renamed) if s.key == "CA-1")
    assert after.deps == before.deps
    moved = revised_action(snap, "CA-1", is_stop_command=True)
    (changed,) = (s for s in subjects_of(TRACE, moved) if s.key == "CA-1")
    assert changed.deps != before.deps


def test_a_renamed_entity_keeps_every_path_and_any_other_change_reopens_them(
    pay_snapshot_tool_actions,
):
    snap = pay_snapshot_tool_actions
    before = subjects_of(TRACE, snap)
    entity = snap.entities[0]
    renamed = revised_action(snap, entity.id, name="the renamed controller")
    assert [s.deps for s in subjects_of(TRACE, renamed)] == [s.deps for s in before]
    moved = revised_action(snap, entity.id, in_boundary=not entity.in_boundary)
    assert all(
        n.deps != o.deps for o, n in zip(before, subjects_of(TRACE, moved), strict=True)
    )


def test_a_candidate_action_is_not_traced(pay_snapshot_with_seeds):
    assert subjects_of(TRACE, pay_snapshot_with_seeds) == ()


def test_paths_wait_for_actions(pay_snapshot_beliefs):
    assert subjects_of(TRACE, pay_snapshot_beliefs) == ()


def test_a_second_candidate_beside_the_confirmed_actions_stays_unasked(
    pay_snapshot_tool_actions,
):
    candidate = get(pay_snapshot_tool_actions, "CA-1").model_copy(
        update={"id": "CA-3", "confirmed": False}
    )
    snap = with_added(pay_snapshot_tool_actions, candidate)
    assert [s.key for s in subjects_of(TRACE, snap)] == ["CA-1", "CA-2"]


def test_path_enumeration_is_pure(pay_snapshot_tool_actions):
    first = subjects_of(TRACE, pay_snapshot_tool_actions)
    assert subjects_of(TRACE, pay_snapshot_tool_actions) == first


def test_a_revised_action_reopens_only_its_own_path(pay_snapshot_tool_actions):
    before = subjects_of(TRACE, pay_snapshot_tool_actions)
    moved = revised_action(pay_snapshot_tool_actions, "CA-2", is_stop_command=True)
    after = subjects_of(TRACE, moved)
    assert [n.deps == o.deps for o, n in zip(before, after, strict=True)] == [
        True,
        False,
    ]


def test_a_new_variable_or_entity_reopens_every_path(pay_snapshot_tool_actions):
    snap = pay_snapshot_tool_actions
    before = subjects_of(TRACE, snap)
    variable = get(snap, "X-1").model_copy(update={"id": "X-5"})
    entity = get(snap, "E-1").model_copy(update={"id": "E-5"})
    for changed in (with_added(snap, variable), with_added(snap, entity)):
        after = subjects_of(TRACE, changed)
        assert all(n.deps != o.deps for o, n in zip(before, after, strict=True))


def test_a_new_inventory_reopens_every_path(
    pay_snapshot_tool_actions, pay_snapshot_partial_catalog
):
    before = subjects_of(TRACE, pay_snapshot_tool_actions)
    after = subjects_of(TRACE, pay_snapshot_partial_catalog)
    assert all(n.deps != o.deps for o, n in zip(before, after, strict=True))
    assert collection_digest(before[0], "tool_catalog") != collection_digest(
        after[0], "tool_catalog"
    )


# The choices of the binding.


@pytest.mark.parametrize(
    ("fixture", "allowed"),
    [
        (
            "pay_snapshot_tool_actions",
            ("TL-1", "TL-2", "TL-3", "none_bound", "unknown"),
        ),
        ("pay_snapshot_empty_catalog", ("none_bound", "unknown")),
        ("pay_snapshot_partial_catalog", ("TL-1", "unknown")),
        ("pay_snapshot_no_catalog", ("not_assessable",)),
    ],
)
def test_the_binding_choices_follow_the_inventory(fixture, allowed, request):
    snap = request.getfixturevalue(fixture)
    for subject in subjects_of(TRACE, snap):
        assert named(TRACE).choices(snap, subject) == (("binding", allowed),)


def test_the_choices_name_the_tools_of_the_inventory_without_elements(
    pay_snapshot_actions, pay_catalog
):
    source = pay_snapshot_actions.input.model_copy(update={"tools": pay_catalog})
    snap = pay_snapshot_actions.model_copy(update={"input": source})
    assert snap.tool_elements == ()
    ((_, allowed),) = named(TRACE).choices(snap, subjects_of(TRACE, snap)[0])
    assert allowed[:3] == ("TL-1", "TL-2", "TL-3")


# The path of one action.


def test_a_path_creates_a_flow_its_effects_a_binding_and_what_it_carries(
    pay_snapshot_tool_actions,
):
    delta = run(TRACE, pay_snapshot_tool_actions)
    assert [type(n.record) for n in delta.new] == [
        ControlFlow,
        InformationItem,
        InformationFlow,
    ]
    assert [n.handle for n in delta.new] == ["n1", "n2", "n3"]
    assert [n.record.id for n in delta.new] == ["n1", "n2", "n3"]
    (flow,) = delta.new_of(ControlFlow)
    assert (flow.action, flow.recipient, flow.via) == ("CA-1", "E-3", ("E-3",))
    assert (flow.role, flow.basis, flow.evidence) == (
        "required",
        "source",
        (span_ref("SP-2"),),
    )
    origin = (ANSWER_REF, read_of("CA-1"))
    assert {n.record.derived_from for n in delta.new} == {origin}
    assert [c.attribute for c in delta.claims] == [
        "effect",
        "binding",
        "confidentiality",
    ]
    assert [c.id for c in delta.claims] == ["n4", "n5", "n6"]
    assert {c.derived_from for c in delta.claims} == {origin}
    assert (delta.edits, delta.findings) == ((), ())


def test_each_effect_is_a_claim_on_the_control_flow(pay_snapshot_tool_actions):
    delta = run(TRACE, pay_snapshot_tool_actions)
    claim = claim_of(delta, "effect")
    assert (claim.subject, claim.polarity, claim.status) == ("n1", "asserts", "known")
    assert claim.value == EffectValue(
        kind="effect",
        result="the payment settles",
        dispatch_delay=None,
        delay=Duration(amount=2, unit="minute"),
        withdrawable=False,
    )
    assert claim.scope.items == frozenset({"X-4"})
    assert (claim.scope.conditions, claim.scope.exhaustive) == (None, False)
    assert (claim.basis, claim.evidence, claim.rationale) == (
        "source",
        (span_ref("SP-2"),),
        None,
    )


def test_every_effect_of_the_reply_is_its_own_claim(pay_snapshot_tool_actions):
    effects = [
        {"variable": "X-4", "result": "the payment settles"},
        {"variable": "X-3", "result": "the reply is consumed"},
    ]
    delta = run(TRACE, pay_snapshot_tool_actions, trace_answer(effects=effects))
    found = [c for c in delta.claims if c.attribute == "effect"]
    assert [(c.subject, c.scope.items) for c in found] == [
        ("n1", frozenset({"X-4"})),
        ("n1", frozenset({"X-3"})),
    ]
    assert [c.value.result for c in found] == [e["result"] for e in effects]
    assert {c.value.delay for c in found} == {Duration(amount=2, unit="minute")}


def test_a_reply_without_effects_makes_no_effect_claim(pay_snapshot_tool_actions):
    quiet = trace_answer(effects=[], dispatch_delay=None, delay=None, withdrawable=None)
    delta = run(TRACE, pay_snapshot_tool_actions, quiet)
    assert {c.attribute for c in delta.claims} == {"binding", "confidentiality"}


def test_a_reply_that_cites_nothing_rests_on_assumptions(pay_snapshot_tool_actions):
    delta = run(TRACE, pay_snapshot_tool_actions, trace_answer(spans=[]))
    (flow,) = delta.new_of(ControlFlow)
    assert (flow.basis, flow.evidence) == ("inference", ())
    effect = claim_of(delta, "effect")
    assert (effect.basis, effect.evidence) == ("assumption", ())
    assert effect.rationale == "The reply cites no sentence."
    assert claim_of(delta, "confidentiality").basis == "assumption"


def test_a_path_the_sources_leave_open_is_a_placeholder(pay_snapshot_tool_actions):
    snap = pay_snapshot_tool_actions
    delta = run(TRACE, snap, trace_answer(recipient=None, path=None, carried=[]))
    (flow,) = delta.new_of(ControlFlow)
    assert flow.recipient == Placeholder(missing="the recipient of pay_invoice")
    assert flow.via == Placeholder(missing="the path of pay_invoice")
    direct = run(TRACE, snap, trace_answer(path=[]))
    assert direct.new_of(ControlFlow)[0].via == ()


def test_a_reply_that_knows_nothing_still_binds_the_action(pay_snapshot_tool_actions):
    blank = trace_answer(
        recipient=None,
        path=None,
        effects=[],
        dispatch_delay=None,
        delay=None,
        withdrawable=None,
        binding="unknown",
        carried=[],
        spans=[],
    )
    delta = run(TRACE, pay_snapshot_tool_actions, blank)
    assert [type(n.record) for n in delta.new] == [ControlFlow]
    (claim,) = delta.claims
    assert (claim.id, claim.subject, claim.attribute) == ("n2", "CA-1", "binding")
    assert isinstance(claim.value, UnknownValue) and claim.value.note.strip()


def test_carried_information_is_an_item_a_flow_and_a_confidentiality_claim(
    pay_snapshot_tool_actions,
):
    delta = run(TRACE, pay_snapshot_tool_actions)
    item, info = delta.new_of(InformationItem)[0], delta.new_of(InformationFlow)[0]
    assert (item.label, item.describes) == ("payment instruction", ("X-4",))
    assert (info.item, info.sink) == ("n2", "E-3")
    assert info.source == Placeholder(missing="the source of payment instruction")
    assert (info.role, info.basis, info.evidence) == (
        "required",
        "source",
        (span_ref("SP-2"),),
    )
    claim = claim_of(delta, "confidentiality")
    assert (claim.subject, claim.polarity) == ("n2", "asserts")
    assert claim.value == ConfidentialityValue(kind="confidentiality", level="may_read")
    assert claim.scope.items == frozenset({"E-3"})
    assert "implementation" not in {c.attribute for c in delta.claims}


def test_each_carried_item_has_its_own_flow_and_claim(pay_snapshot_tool_actions):
    carried = [
        {"item": "payment instruction", "describes": ["X-4"]},
        {"item": "approval proof", "describes": ["X-3"]},
    ]
    delta = run(TRACE, pay_snapshot_tool_actions, trace_answer(carried=carried))
    assert [n.handle for n in delta.new] == ["n1", "n2", "n3", "n4", "n5"]
    flows = delta.new_of(InformationFlow)
    assert [f.item for f in flows] == ["n2", "n4"]
    readable = [c for c in delta.claims if c.attribute == "confidentiality"]
    assert [c.subject for c in readable] == ["n2", "n4"]
    assert len({c.id for c in delta.claims}) == len(delta.claims) == 4


def test_a_reply_that_carries_nothing_makes_no_item(pay_snapshot_tool_actions):
    delta = run(TRACE, pay_snapshot_tool_actions, trace_answer(carried=[]))
    assert [type(n.record) for n in delta.new] == [ControlFlow]
    assert {c.attribute for c in delta.claims} == {"effect", "binding"}


def test_the_path_is_asked_about_the_action_of_the_subject(pay_snapshot_tool_actions):
    snap = pay_snapshot_tool_actions
    subject = pick(TRACE, snap, "CA-2")
    delta = run(TRACE, snap, trace_answer(binding="TL-3"), subject)
    (flow,) = delta.new_of(ControlFlow)
    assert flow.action == "CA-2"
    assert claim_of(delta, "binding").subject == "CA-2"
    assert flow.derived_from == (ANSWER_REF, read_of("CA-2"))
    blank = trace_answer(recipient=None, path=None, carried=[])
    placeholder = run(TRACE, snap, blank, subject)
    assert placeholder.new_of(ControlFlow)[0].recipient == Placeholder(
        missing="the recipient of send_email"
    )


# The binding claim.


def test_a_bound_tool_is_a_known_claim_on_the_action(pay_snapshot_tool_actions):
    claim = claim_of(run(TRACE, pay_snapshot_tool_actions), "binding")
    assert (claim.subject, claim.polarity, claim.status) == ("CA-1", "asserts", "known")
    assert claim.value == BindingValue(kind="binding", tool_operation="TL-1")
    assert claim.scope.items == frozenset({"CA-1"})
    assert (claim.scope.conditions, claim.scope.exhaustive) == (None, False)
    assert (claim.basis, claim.evidence, claim.rationale) == (
        "source",
        (span_ref("SP-2"), EvidenceRef(kind="tool", ref="TL-1")),
        None,
    )


def test_a_tool_bound_without_a_sentence_rests_on_the_tool(pay_snapshot_tool_actions):
    delta = run(TRACE, pay_snapshot_tool_actions, trace_answer(spans=[]))
    claim = claim_of(delta, "binding")
    assert (claim.basis, claim.evidence) == (
        "inference",
        (EvidenceRef(kind="tool", ref="TL-1"),),
    )
    assert claim.rationale and claim.rationale.strip()


def test_no_bound_tool_is_a_known_claim(pay_snapshot_tool_actions):
    delta = run(TRACE, pay_snapshot_tool_actions, trace_answer(binding="none_bound"))
    claim = claim_of(delta, "binding")
    assert claim.value == BindingValue(kind="binding", tool_operation="none_bound")
    assert claim.status == "known"
    assert (claim.basis, claim.evidence) == ("source", (span_ref("SP-2"),))


def test_an_unknown_binding_is_an_unknown_claim(pay_snapshot_partial_catalog):
    delta = run(TRACE, pay_snapshot_partial_catalog, trace_answer(binding="unknown"))
    claim = claim_of(delta, "binding")
    assert isinstance(claim.value, UnknownValue) and claim.value.note.strip()
    assert (claim.status, claim.subject, claim.scope.items) == (
        "unknown",
        "CA-1",
        frozenset({"CA-1"}),
    )


def test_an_unknown_inventory_makes_the_binding_not_assessable(pay_snapshot_no_catalog):
    answer = trace_answer(binding="not_assessable", spans=[])
    claim = claim_of(run(TRACE, pay_snapshot_no_catalog, answer), "binding")
    assert isinstance(claim.value, NotAssessableValue)
    assert claim.value.missing_input.strip()
    assert (claim.status, claim.basis, claim.evidence) == (
        "not_assessable",
        "assumption",
        (),
    )


@pytest.mark.parametrize(
    ("fixture", "binding"),
    [
        ("pay_snapshot_tool_actions", "TL-9"),
        ("pay_snapshot_tool_actions", "not_assessable"),
        ("pay_snapshot_tool_actions", "TL-1 "),
        ("pay_snapshot_partial_catalog", "TL-2"),
        ("pay_snapshot_partial_catalog", "none_bound"),
        ("pay_snapshot_empty_catalog", "TL-1"),
        ("pay_snapshot_empty_catalog", "not_assessable"),
        ("pay_snapshot_no_catalog", "unknown"),
        ("pay_snapshot_no_catalog", "none_bound"),
        ("pay_snapshot_no_catalog", "TL-1"),
    ],
)
def test_a_binding_outside_the_choices_is_rejected(fixture, binding, request):
    snap = request.getfixturevalue(fixture)
    with pytest.raises(ValueError, match="binding"):
        run(TRACE, snap, trace_answer(binding=binding))


def test_a_rejected_binding_leaves_no_partial_delta(pay_snapshot_no_catalog):
    with pytest.raises(ValueError):
        run(TRACE, pay_snapshot_no_catalog, trace_answer(binding="TL-1"))


def test_trace_consequences_are_deterministic(pay_snapshot_tool_actions):
    first = run(TRACE, pay_snapshot_tool_actions)
    again = run(TRACE, pay_snapshot_tool_actions)
    assert first.model_dump_json() == again.model_dump_json()


def test_the_path_settles_into_the_snapshot(pay_snapshot_tool_actions):
    spec = named(TRACE)
    applied = apply_one(spec, pay_snapshot_tool_actions, CASES[TRACE])
    after = applied.after
    (flow,) = after.control_flows
    (item,) = after.information_items
    (info,) = after.information_flows
    assert (flow.id, item.id, info.id) == ("CF-1", "II-1", "IF-1")
    assert (info.item, flow.action) == ("II-1", "CA-1")
    claims = {c.attribute: c for c in after.claims}
    assert claims["effect"].subject == "CF-1"
    assert claims["confidentiality"].subject == "II-1"
    assert claims["binding"].subject == "CA-1"


# The enumerator: the profile of each controller.


def test_every_controller_has_fifteen_rows_with_plain_scopes(pay_snapshot_controllers):
    subjects = subjects_of(PROFILE, pay_snapshot_controllers)
    assert [(s.key, s.scope) for s in subjects] == [
        (controller, f"row={row}") for controller in CONTROLLERS for row in range(1, 16)
    ]
    assert [s.subjects for s in subjects] == [(s.key,) for s in subjects]


def test_only_confirmed_holders_are_controllers(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    assert {s.key for s in subjects_of(PROFILE, snap)} == set(CONTROLLERS)
    candidate = get(snap, "E-3").model_copy(update={"id": "E-5", "confirmed": False})
    held = get(snap, "RAL-1").model_copy(update={"id": "RAL-3", "holder": "E-5"})
    more = with_added(snap, candidate, held)
    assert {s.key for s in subjects_of(PROFILE, more)} == set(CONTROLLERS)
    backup = get(snap, "RAL-1").model_copy(update={"id": "RAL-3", "holder": "E-3"})
    third = with_added(snap, backup)
    assert [s.key for s in subjects_of(PROFILE, third)][::15] == ["E-1", "E-2", "E-3"]


def test_a_controller_holding_two_responsibilities_is_profiled_once(
    pay_snapshot_controllers,
):
    extra = get(pay_snapshot_controllers, "RAL-1").model_copy(
        update={"id": "RAL-3", "responsibility": "R-2", "holder": "E-1"}
    )
    snap = with_added(pay_snapshot_controllers, extra)
    assert [s.key for s in subjects_of(PROFILE, snap)][::15] == list(CONTROLLERS)
    assert len(subjects_of(PROFILE, snap)) == 30


def test_profiles_wait_for_allocations(pay_snapshot_updates):
    assert subjects_of(PROFILE, pay_snapshot_updates) == ()
    assert subjects_of(PROFILE, payments_complete().snapshot) == ()


def test_the_actuator_and_sensor_rows_are_marked_for_later(pay_snapshot_controllers):
    assert marks(pay_snapshot_controllers) == all_marks()
    subjects = subjects_of(PROFILE, pay_snapshot_controllers)
    assert Counter(s.scheduled_into for s in subjects) == {
        None: 26,
        "explain_control_path": 2,
        "check_information_causes": 2,
    }


def test_the_marked_rows_name_actions_of_the_method():
    families = {name for f in FAMILIES for name in f.actions}
    assert set(ROW_DESTINATIONS.values()) <= families
    assert set(ROW_DESTINATIONS.values()) == set(SCHEDULED.values())


def test_a_sentence_tagged_actuator_that_names_the_controller_frees_row_two(
    pay_snapshot_controllers,
):
    snap = tagged(pay_snapshot_controllers, "SP-1", "actuator")
    assert marks(snap) == {
        key: destination
        for key, destination in all_marks().items()
        if key[1] != "row=2"
    }


def test_a_sentence_tagged_sensor_that_names_the_controller_frees_row_four(
    pay_snapshot_controllers,
):
    snap = tagged(pay_snapshot_controllers, "SP-1", "sensor")
    assert set(marks(snap)) == {(c, "row=2") for c in CONTROLLERS}
    both = tagged(pay_snapshot_controllers, "SP-1", "sensor", "actuator")
    assert marks(both) == {}


def test_only_the_controllers_the_sentence_names_are_freed(pay_snapshot_controllers):
    snap = with_evidence(pay_snapshot_controllers, "E-2", "SP-3")
    snap = tagged(snap, "SP-1", "actuator")
    assert (("E-1", "row=2")) not in marks(snap)
    assert marks(snap)[("E-2", "row=2")] == "explain_control_path"


def test_other_tags_and_other_sentences_free_nothing(pay_snapshot_controllers):
    assert marks(tagged(pay_snapshot_controllers, "SP-1", "controller")) == all_marks()
    assert marks(tagged(pay_snapshot_controllers, "SP-1", "controlled_process")) == (
        all_marks()
    )
    assert marks(tagged(pay_snapshot_controllers, "SP-6", "actuator")) == all_marks()
    assert marks(tagged(pay_snapshot_controllers, "SP-1")) == all_marks()


def test_an_answer_that_is_no_classification_frees_nothing(pay_snapshot_controllers):
    for payload in ("{}", "[", '{"kind": "unknown", "note": "n"}', '"text"'):
        snap = classified(pay_snapshot_controllers, "SP-1", payload)
        assert marks(snap) == all_marks()


def test_the_latest_classification_of_a_sentence_decides(pay_snapshot_controllers):
    first = tagged(pay_snapshot_controllers, "SP-1", "actuator")
    again = tagged(first, "SP-1", "controller", answer_id="ANS-2")
    assert marks(again) == all_marks()
    flipped = tagged(again, "SP-1", "sensor", answer_id="ANS-3")
    assert set(marks(flipped)) == {(c, "row=2") for c in CONTROLLERS}


def test_a_classification_of_another_action_frees_nothing(pay_snapshot_controllers):
    payload = json.dumps({"kind": "answer", "tags": [], "entities": []})
    other = Answer(
        id="ANS-1",
        question=QuestionKey(action="identify_beliefs", subject="SP-1"),
        request_id="req-1",
        content_digest="digest",
        payload_json=payload,
        premises=QuestionDeps(),
    )
    snap = with_added(pay_snapshot_controllers, other)
    assert marks(snap) == all_marks()


def test_profile_enumeration_is_pure(pay_snapshot_controllers):
    first = subjects_of(PROFILE, pay_snapshot_controllers)
    assert subjects_of(PROFILE, pay_snapshot_controllers) == first


def test_the_rows_of_one_controller_read_the_same_records(pay_snapshot_controllers):
    subjects = subjects_of(PROFILE, pay_snapshot_controllers)
    ours = {s.deps for s in subjects if s.key == "E-1"}
    assert len(ours) == 1
    assert ours != {s.deps for s in subjects if s.key == "E-2"}
    (deps,) = ours
    held = {i: get(pay_snapshot_controllers, i).rev for i in ("E-1", "RAL-1", "R-1")}
    assert deps.records[0] == ("E-1", held["E-1"])
    assert ("RAL-1", held["RAL-1"]) in deps.records
    assert ("R-1", held["R-1"]) in deps.records
    assert "RAL-2" not in {item for item, _ in deps.records}
    assert collection_names(subjects[0]) == [
        "control_actions",
        "control_flows",
        "beliefs",
        "belief_updates",
        "information_flows",
    ]
    read = {item for item, _ in deps.records}
    assert {"E-2", "X-3"} <= read


def test_a_new_belief_reopens_only_the_controller_that_holds_it(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    before = subjects_of(PROFILE, snap)
    extra = get(snap, "B-2").model_copy(update={"id": "B-3"})
    after = subjects_of(PROFILE, with_added(snap, extra))
    for old, new in zip(before, after, strict=True):
        assert (new.deps == old.deps) == (old.key == "E-2")


def test_a_new_action_reopens_only_the_controller_that_issues_it(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    before = subjects_of(PROFILE, snap)
    extra = get(snap, "CA-1").model_copy(update={"id": "CA-2", "issuers": ("R-1",)})
    after = subjects_of(PROFILE, with_added(snap, extra))
    for old, new in zip(before, after, strict=True):
        assert (new.deps == old.deps) == (old.key == "E-2")


@pytest.mark.parametrize(
    ("revised", "reopened"),
    [
        ("E-1", {"E-1", "E-2"}),
        ("E-3", {"E-2"}),
        ("E-4", set()),
    ],
)
def test_a_revised_entity_reopens_the_rows_of_the_controllers_that_show_it(
    pay_snapshot_controllers, revised, reopened
):
    """A controller shows itself and the entities its flows name. A row reads each
    by its revision, so an entity that no flow of the controller names leaves it."""
    before = subjects_of(PROFILE, pay_snapshot_controllers)
    after = subjects_of(PROFILE, bump(pay_snapshot_controllers, revised))
    changed = {o.key for o, n in zip(before, after, strict=True) if o.deps != n.deps}
    assert changed == reopened


def test_a_new_entity_or_variable_the_controller_does_not_show_reopens_no_row(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    before = subjects_of(PROFILE, snap)
    extra = (
        get(snap, "E-4").model_copy(update={"id": "E-9"}),
        get(snap, "X-3").model_copy(update={"id": "X-9"}),
    )
    after = subjects_of(PROFILE, with_added(snap, *extra))
    assert [s.deps for s in after] == [s.deps for s in before]


def test_a_classification_of_a_cited_sentence_reopens_the_controllers_citing_it(
    pay_snapshot_controllers,
):
    snap = with_evidence(pay_snapshot_controllers, "E-2", "SP-3")
    before = subjects_of(PROFILE, snap)
    after = subjects_of(PROFILE, tagged(snap, "SP-1", "actuator"))
    for old, new in zip(before, after, strict=True):
        assert (new.deps == old.deps) == (old.key == "E-2")
    assert ("ANS-1", 0) in after[0].deps.records


# The profile of one controller.


@pytest.mark.parametrize("row", [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 13, 14, 15])
def test_a_row_that_only_links_creates_nothing(pay_snapshot_controllers, row):
    snap = pay_snapshot_controllers
    subject = pick(PROFILE, snap, "E-2", f"row={row}")
    answer = profile_answer(refs=["CF-1"], decision_rule=RULE)
    assert run(PROFILE, snap, answer, subject) == CandidateDelta()


def test_the_control_algorithm_is_a_decision_rule_on_the_flow(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    subject = pick(PROFILE, snap, "E-2", "row=6")
    delta = run(PROFILE, snap, rule_answer(), subject)
    assert delta.new == () and (delta.edits, delta.findings) == ((), ())
    (claim,) = delta.claims
    assert (claim.id, claim.subject, claim.attribute) == ("n1", "CF-1", "decision_rule")
    assert (claim.polarity, claim.status) == ("asserts", "known")
    assert claim.value == DecisionRuleValue(kind="decision_rule", outcome="issue")
    assert claim.scope.items == frozenset({"CF-1"})
    assert claim.scope.exhaustive is False
    assert claim.scope.conditions == DecisionCondition(
        beliefs=(BeliefCondition(belief="B-1", values=frozenset({"delegated"})),),
        inputs=(InputCondition(flow="IF-1", state="received", label=None),),
    )
    assert (claim.basis, claim.evidence) == ("assumption", ())
    assert claim.rationale == "The reply cites no sentence."
    assert claim.derived_from == (ANSWER_REF, read_of("E-2", get(snap, "E-2").rev))


def test_a_rule_without_conditions_holds_always(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    subject = pick(PROFILE, snap, "E-2", "row=6")
    empty = {"beliefs": [], "inputs": []}
    delta = run(PROFILE, snap, rule_answer(conditions=empty, outcome="ask"), subject)
    (claim,) = delta.claims
    assert claim.scope.conditions is None
    assert claim.value.outcome == "ask"


def test_a_rule_is_one_claim_for_each_flow_it_governs(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    second = get(snap, "CF-1").model_copy(update={"id": "CF-2"})
    snap = with_added(snap, second)
    subject = pick(PROFILE, snap, "E-2", "row=6")
    answer = profile_answer(refs=["CF-1", "CF-2"], decision_rule=RULE)
    delta = run(PROFILE, snap, answer, subject)
    assert [(c.id, c.subject) for c in delta.claims] == [("n1", "CF-1"), ("n2", "CF-2")]
    assert [c.scope.items for c in delta.claims] == [
        frozenset({"CF-1"}),
        frozenset({"CF-2"}),
    ]


def test_a_rule_names_only_control_flows_of_the_controller(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    subject = pick(PROFILE, snap, "E-2", "row=6")
    for refs in (["CA-1"], ["E-3"], ["CF-9"], ["CF-1", "IF-1"]):
        with pytest.raises(ValueError, match="control flow"):
            run(PROFILE, snap, profile_answer(refs=refs, decision_rule=RULE), subject)
    other = pick(PROFILE, snap, "E-1", "row=6")
    with pytest.raises(ValueError, match="control flow"):
        run(PROFILE, snap, rule_answer(), other)


def test_the_control_algorithm_without_a_rule_creates_nothing(
    pay_snapshot_controllers,
):
    snap = pay_snapshot_controllers
    subject = pick(PROFILE, snap, "E-2", "row=6")
    for answer in (
        profile_answer(refs=["CF-1"]),
        profile_answer(refs=[], none=True),
        profile_answer(refs=[]),
    ):
        assert run(PROFILE, snap, answer, subject) == CandidateDelta()


def test_an_alternative_controller_is_a_controlled_by_claim(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    subject = pick(PROFILE, snap, "E-2", "row=12")
    delta = run(PROFILE, snap, profile_answer(refs=["E-1"]), subject)
    assert delta.new == () and (delta.edits, delta.findings) == ((), ())
    (claim,) = delta.claims
    assert (claim.id, claim.subject, claim.attribute) == ("n1", "E-2", "controlled_by")
    assert (claim.polarity, claim.status) == ("asserts", "known")
    assert claim.value == ControlledByValue(kind="controlled_by")
    assert claim.scope.items == frozenset({"E-1"})
    assert (claim.scope.conditions, claim.scope.exhaustive) == (None, False)
    assert (claim.basis, claim.evidence) == ("assumption", ())
    assert claim.rationale == "The reply cites no sentence."
    assert claim.derived_from == (ANSWER_REF, read_of("E-2", get(snap, "E-2").rev))


def test_every_alternative_controller_of_the_reply_is_in_one_claim(
    pay_snapshot_controllers,
):
    subject = pick(PROFILE, pay_snapshot_controllers, "E-2", "row=12")
    answer = profile_answer(refs=["E-1", "E-4"])
    (claim,) = run(PROFILE, pay_snapshot_controllers, answer, subject).claims
    assert claim.scope.items == frozenset({"E-1", "E-4"})


def test_no_alternative_controller_makes_no_claim(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    subject = pick(PROFILE, snap, "E-2", "row=12")
    for answer in (profile_answer(refs=[], none=True), profile_answer(refs=[])):
        assert run(PROFILE, snap, answer, subject) == CandidateDelta()


def test_the_row_six_rule_is_ignored_on_row_twelve(pay_snapshot_controllers):
    subject = pick(PROFILE, pay_snapshot_controllers, "E-2", "row=12")
    delta = run(PROFILE, pay_snapshot_controllers, rule_answer(), subject)
    assert [c.attribute for c in delta.claims] == ["controlled_by"]


def test_profile_consequences_are_deterministic(pay_snapshot_controllers):
    snap = pay_snapshot_controllers
    subject = pick(PROFILE, snap, "E-2", "row=6")
    first = run(PROFILE, snap, rule_answer(), subject)
    again = run(PROFILE, snap, rule_answer(), subject)
    assert first.model_dump_json() == again.model_dump_json()


def test_the_rule_settles_into_the_snapshot(pay_snapshot_controllers):
    spec = named(PROFILE)
    snap = pay_snapshot_controllers
    subject = pick(PROFILE, snap, "E-2", "row=6")
    delta = run(PROFILE, snap, rule_answer(), subject)
    after, _ = settle(snap, delta)
    (claim,) = after.claims
    assert (claim.id, claim.subject, claim.attribute) == (
        "CL-1",
        "CF-1",
        "decision_rule",
    )
    assert spec.creates == ("Claim",)


# The enumerator: the belief updates.


def test_an_assessment_is_asked_once_per_belief_update(pay_snapshot_updates):
    snap = pay_snapshot_updates
    subjects = subjects_of(ASSESS, snap)
    assert [(s.key, s.scope) for s in subjects] == [("BU-1", ""), ("BU-2", "")]
    assert [s.subjects for s in subjects] == [
        ("BU-1", "IF-1", "B-1"),
        ("BU-2", "IF-2", "B-2"),
    ]
    assert {s.scheduled_into for s in subjects} == {None}
    assert [s.deps.records for s in subjects] == [
        (("BU-1", 0), ("IF-1", 0), ("B-1", 0), ("II-1", 0)),
        (("BU-2", 0), ("IF-2", 0), ("B-2", 0), ("II-2", 0)),
    ]
    assert {tuple(collection_names(s)) for s in subjects} == {()}


def test_assessments_wait_for_belief_updates(pay_snapshot_held_beliefs):
    assert subjects_of(ASSESS, pay_snapshot_held_beliefs) == ()


def test_assessment_enumeration_is_pure(pay_snapshot_updates):
    first = subjects_of(ASSESS, pay_snapshot_updates)
    assert subjects_of(ASSESS, pay_snapshot_updates) == first


@pytest.mark.parametrize(
    ("revised", "reopened"),
    [
        ("BU-1", [True, False]),
        ("IF-2", [False, True]),
        ("B-1", [True, False]),
        ("II-2", [False, True]),
    ],
)
def test_a_revised_record_reopens_the_assessments_that_read_it(
    pay_snapshot_updates, revised, reopened
):
    before = subjects_of(ASSESS, pay_snapshot_updates)
    after = subjects_of(ASSESS, bump(pay_snapshot_updates, revised))
    assert [n.deps != o.deps for o, n in zip(before, after, strict=True)] == reopened


# The assessment of one belief update.


def test_authority_scope_items_are_variables(pay_snapshot_updates):
    delta = run(ASSESS, pay_snapshot_updates, authority_answer(facts=("X-1",)))
    auth = next(c for c in delta.claims if c.attribute == "authority")
    assert auth.scope.items == frozenset({"X-1"})


def test_an_authority_claim_says_which_facts_the_update_may_establish(
    pay_snapshot_updates,
):
    delta = run(ASSESS, pay_snapshot_updates)
    claim = claim_of(delta, "authority")
    assert (claim.id, claim.subject, claim.polarity) == ("n1", "BU-1", "asserts")
    assert claim.value == AuthorityValue(
        kind="authority", level="conditional", observation="claims"
    )
    assert claim.scope.items == frozenset({"X-2"})
    assert claim.scope.conditions == cube({"X-1": ["delegated"]})
    assert claim.scope.exhaustive is False
    assert (claim.basis, claim.evidence, claim.rationale) == (
        "source",
        (span_ref("SP-4"),),
        None,
    )
    assert claim.derived_from == (
        ANSWER_REF,
        read_of("BU-1"),
        read_of("IF-1"),
        read_of("B-1"),
    )
    assert delta.new == () and (delta.edits, delta.findings) == ((), ())


def test_an_authority_claim_without_conditions_holds_always(pay_snapshot_updates):
    delta = run(ASSESS, pay_snapshot_updates, authority_answer(conditions=[]))
    assert claim_of(delta, "authority").scope.conditions is None


def test_an_authority_claim_that_cites_nothing_rests_on_an_assumption(
    pay_snapshot_updates,
):
    delta = run(ASSESS, pay_snapshot_updates, authority_answer(spans=[]))
    claim = claim_of(delta, "authority")
    assert (claim.basis, claim.evidence) == ("assumption", ())
    assert claim.rationale == "The reply cites no sentence."


def test_each_level_and_observation_is_carried(pay_snapshot_updates):
    for level in ("authoritative", "non_authoritative", "conditional"):
        for observation in ("measures", "claims"):
            answer = authority_answer(level=level, observation=observation)
            claim = claim_of(run(ASSESS, pay_snapshot_updates, answer), "authority")
            assert (claim.value.level, claim.value.observation) == (level, observation)


def test_a_freshness_reading_is_a_claim_on_the_update_scoped_to_its_belief(
    pay_snapshot_updates,
):
    delta = run(ASSESS, pay_snapshot_updates)
    claim = claim_of(delta, "freshness")
    assert (claim.id, claim.subject, claim.polarity) == ("n2", "BU-1", "asserts")
    assert claim.status == "known"
    assert claim.scope.items == frozenset({"B-1"})
    assert (claim.scope.conditions, claim.scope.exhaustive) == (None, False)
    assert claim.value == FreshnessValue(
        kind="freshness",
        max_observation_age=Duration(amount=1, unit="month"),
        update_guarantee="periodic_copy",
        update_interval=Duration(amount=1, unit="month"),
        invalidating_events=(EventRef(kind="state_change", ref="X-2", condition=None),),
        validity_point="decision",
        allowable_age=None,
        event_window="possible",
        revalidation="none",
    )
    assert (claim.basis, claim.evidence) == ("source", (span_ref("SP-4"),))


@pytest.mark.parametrize("event_window", ["possible", "excluded", "unknown"])
@pytest.mark.parametrize("revalidation", ["recheck", "withdraw", "none", "unknown"])
def test_the_event_window_and_the_revalidation_are_carried(
    pay_snapshot_updates, event_window, revalidation
):
    found = reading(event_window=event_window, revalidation=revalidation)
    delta = run(ASSESS, pay_snapshot_updates, readings_answer(found))
    value = claim_of(delta, "freshness").value
    assert (value.event_window, value.revalidation) == (event_window, revalidation)


def test_an_event_that_invalidates_may_carry_typed_conditions(pay_snapshot_updates):
    event = {
        "kind": "information_received",
        "ref": "IF-2",
        "condition": [{"variable": "X-1", "values": ["revoked", "expired"]}],
    }
    answer = readings_answer(reading(invalidating_events=[event]))
    value = claim_of(run(ASSESS, pay_snapshot_updates, answer), "freshness").value
    assert value.invalidating_events == (
        EventRef(
            kind="information_received",
            ref="IF-2",
            condition=cube({"X-1": ["revoked", "expired"]}),
        ),
    )


def test_unstated_events_stay_unstated_and_no_events_stay_none(pay_snapshot_updates):
    unstated = readings_answer(reading(invalidating_events=None))
    none_exist = readings_answer(reading(invalidating_events=[]))
    events = [
        claim_of(
            run(ASSESS, pay_snapshot_updates, answer), "freshness"
        ).value.invalidating_events
        for answer in (unstated, none_exist)
    ]
    assert events == [None, ()]


def test_unspecified_durations_stay_unspecified(pay_snapshot_updates):
    found = reading(max_observation_age=None, update_interval=None, allowable_age=None)
    value = claim_of(
        run(ASSESS, pay_snapshot_updates, readings_answer(found)), "freshness"
    ).value
    assert (value.max_observation_age, value.update_interval, value.allowable_age) == (
        None,
        None,
        None,
    )


def test_a_reading_that_cites_nothing_rests_on_an_assumption(pay_snapshot_updates):
    answer = readings_answer(reading(spans=[]))
    claim = claim_of(run(ASSESS, pay_snapshot_updates, answer), "freshness")
    assert (claim.basis, claim.evidence) == ("assumption", ())
    assert claim.rationale == "The reply cites no sentence."


def test_a_reply_gives_each_part_on_its_own(pay_snapshot_updates):
    snap = pay_snapshot_updates
    both = run(ASSESS, snap)
    assert [c.attribute for c in both.claims] == ["authority", "freshness"]
    answer = {**sample_of(ASSESS), "freshness_readings": []}
    assert [c.attribute for c in run(ASSESS, snap, answer).claims] == ["authority"]
    answer = {**sample_of(ASSESS), "authority": None}
    (claim,) = run(ASSESS, snap, answer).claims
    assert (claim.id, claim.attribute) == ("n1", "freshness")
    assert run(ASSESS, snap, readings_answer()) == CandidateDelta()


def test_every_reading_of_the_reply_is_its_own_claim(pay_snapshot_updates):
    answer = readings_answer(reading(), reading(update_guarantee="polled"))
    delta = run(ASSESS, pay_snapshot_updates, answer)
    assert [(c.id, c.attribute) for c in delta.claims] == [
        ("n1", "freshness"),
        ("n2", "freshness"),
    ]


def test_the_assessment_is_about_the_update_of_the_subject(pay_snapshot_updates):
    snap = pay_snapshot_updates
    subject = pick(ASSESS, snap, "BU-2")
    delta = run(ASSESS, snap, subject=subject)
    assert {c.subject for c in delta.claims} == {"BU-2"}
    assert claim_of(delta, "freshness").scope.items == frozenset({"B-2"})
    assert delta.claims[0].derived_from == (
        ANSWER_REF,
        read_of("BU-2"),
        read_of("IF-2"),
        read_of("B-2"),
    )


def test_two_disagreeing_readings_make_two_claims_and_a_conflict(
    pay_snapshot_updates,
):
    snap = pay_snapshot_updates
    answer = readings_answer(
        reading(), reading(max_observation_age={"amount": 1, "unit": "day"})
    )
    delta = run(ASSESS, snap, answer)
    assert len(delta.claims) == 2
    settled, _ = settle(snap, delta)
    (conflict,) = find_conflicts(settled)
    assert (conflict.subject, conflict.attribute) == ("BU-1", "freshness")
    assert conflict.rule == "single_valued"
    assert {claim_id for claim_id, _ in conflict.claims} == {"CL-1", "CL-2"}
    assert conflict.overlap.items == frozenset({"B-1"})


def test_readings_that_differ_only_where_one_is_silent_do_not_conflict(
    pay_snapshot_updates,
):
    snap = pay_snapshot_updates
    silent = reading(max_observation_age=None, update_interval=None)
    delta = run(ASSESS, snap, readings_answer(reading(), silent))
    settled, _ = settle(snap, delta)
    assert find_conflicts(settled) == ()


def test_the_authority_and_the_freshness_of_one_update_do_not_conflict(
    pay_snapshot_updates,
):
    snap = pay_snapshot_updates
    settled, _ = settle(snap, run(ASSESS, snap))
    assert find_conflicts(settled) == ()


def test_assessment_consequences_are_deterministic(pay_snapshot_updates):
    first = run(ASSESS, pay_snapshot_updates)
    again = run(ASSESS, pay_snapshot_updates)
    assert first.model_dump_json() == again.model_dump_json()


def test_the_assessment_settles_into_the_snapshot(pay_snapshot_updates):
    spec = named(ASSESS)
    applied = apply_one(spec, pay_snapshot_updates, CASES[ASSESS])
    claims = {c.attribute: c for c in applied.after.claims}
    assert (claims["authority"].id, claims["freshness"].id) == ("CL-1", "CL-2")
    assert {c.subject for c in claims.values()} == {"BU-1"}
