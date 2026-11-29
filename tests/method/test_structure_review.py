"""Tests for the control-structure assessment and review actions: the loop
conditions, the enforcement of each constraint, the coordination subjects, the
check of the structure, its review and the revisions the review asks for."""

import json
import re
from collections import Counter

import pytest
from contract.builders import payments_complete, payments_partial
from manifest import ACTION_MANIFEST, cases_for
from method_helpers import (
    apply_one,
    consequence_of,
    restated,
    settle_deterministic_for_tests,
)
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES
from pydantic import ValidationError

from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.logic.checks import check_structure
from asago_stpa.logic.coordination import KINDS, coordination_subjects
from asago_stpa.method.common import ANSWER_REF, RUN_REF
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.method.structure_review import STRUCTURE_REVIEW_SPECS
from asago_stpa.model.base import EvidenceRef, ProvenanceRef, QuestionDeps, deps_digest
from asago_stpa.model.claims import Claim, ClaimScope, EffectValue
from asago_stpa.model.findings import RULES
from asago_stpa.model.ledger import Answer, DeterministicRun, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import Belief, ControlFlow

NAMES = (
    "assess_loop_conditions",
    "assess_constraint_enforcement",
    "enumerate_coordination_subjects",
    "assess_coordination",
    "check_structure",
    "review_control_structure",
    "apply_structure_revisions",
)
SPECS = tuple(s for s in STRUCTURE_REVIEW_SPECS if s.name in NAMES)
EXPECTED_KINDS = {"judgement": 4, "deterministic": 3}
EXPECTED_LABELS = {"transcription": 1, "operationalisation": 6}
OLD_CODES = {name: f"C{code}" for code, name in enumerate(NAMES, 15)}
JUDGEMENT = tuple(s for s in SPECS if s.kind == "judgement")
DETERMINISTIC = tuple(s for s in SPECS if s.kind == "deterministic")
CASES = {case.name: case for case in cases_for(SPECS)}

HANDBOOK = "STPA Handbook"
FLEMING = "Fleming thesis"
SILAWI = "Silawi et al. 2024"
STEP = "model_control_structure"
ENUMERATE = "enumerate_coordination_subjects"
REVISIONS = "apply_structure_revisions"
REVIEW_TIPS = "p. 34, tips for reviewing a control structure"

# The family, the extensions and the gates of each judgement action.
SHAPE = {
    "assess_loop_conditions": ("assess_loop_conditions", ("spans",), (ENUMERATE,)),
    "assess_constraint_enforcement": (
        "assess_loop_conditions",
        (),
        (ENUMERATE,),
    ),
    "assess_coordination": (
        "assess_coordination",
        ("other_controllers", "spans"),
        (),
    ),
    "review_control_structure": ("review_control_structure", (), (REVISIONS,)),
}
CITED = {
    "assess_loop_conditions": [
        (FLEMING, "section 3.3.1, completeness criteria for individual control loops")
    ],
    "assess_constraint_enforcement": [(FLEMING, "section 3.3.2, equations 34 and 35")],
    "enumerate_coordination_subjects": [
        (FLEMING, "section 3.3.2, equation 35"),
        (FLEMING, "section 3.3.3, equations 39 and 40"),
    ],
    "assess_coordination": [
        (FLEMING, "section 3.3.2, equation 35"),
        (FLEMING, "section 3.3.3, equations 39 and 40"),
        (FLEMING, "section 3.3.3, controllers of several processes"),
    ],
    "check_structure": [
        (SILAWI, "STPA-Sec metamodel, Figure 2 (relations and cardinalities)")
    ],
    "review_control_structure": [(HANDBOOK, REVIEW_TIPS)],
    "apply_structure_revisions": [(HANDBOOK, REVIEW_TIPS)],
}
SUBSTITUTED = set(NAMES) - {"assess_coordination"}
REQUIRES = {
    "assess_loop_conditions": (
        "identify_vulnerability_variables",
        "allocate_variables",
        "identify_belief_updates",
        "trace_control_paths",
    ),
    "assess_constraint_enforcement": (
        "derive_system_constraints",
        "identify_control_actions",
        "trace_control_paths",
        "apply_structure_revisions",
    ),
    "enumerate_coordination_subjects": (
        "assign_responsibilities",
        "identify_beliefs",
        "trace_control_paths",
    ),
    "assess_coordination": (
        "assess_loop_conditions",
        "assess_constraint_enforcement",
        "enumerate_coordination_subjects",
    ),
    "check_structure": (
        "assign_responsibilities",
        "identify_responsibility_constraints",
        "identify_control_actions",
        "trace_control_paths",
    ),
    "review_control_structure": ("check_structure",),
    "apply_structure_revisions": ("review_control_structure",),
}
FIXTURES = {
    "assess_loop_conditions": "pay_snapshot_loops",
    "assess_constraint_enforcement": "pay_snapshot_controllers",
    "enumerate_coordination_subjects": "pay_snapshot_two_holders",
    "assess_coordination": "pay_snapshot_two_holders",
    "check_structure": "pay_snapshot_responsibilities",
    "review_control_structure": "pay_snapshot_controllers",
    "apply_structure_revisions": "pay_snapshot_reviewed",
}


def named(name: str) -> ActionSpec:
    return by_name(name)


def sample_of(name: str) -> dict:
    return CASES[name].sample


def subjects_of(name: str, snap: Snapshot):
    return named(name).enumerate(snap)


def pick(name: str, snap: Snapshot, key: str) -> Subject:
    return next(s for s in subjects_of(name, snap) if s.key == key)


def run(name: str, snap: Snapshot, sample: dict | None = None, subject=None):
    payload = CASES[name].sample if sample is None else sample
    return consequence_of(named(name), snap, payload, subject)


def read_of(item_id: str, rev: int = 0) -> ProvenanceRef:
    return ProvenanceRef(kind="record", ref=item_id, rev=rev)


def span_ref(span_id: str) -> EvidenceRef:
    return EvidenceRef(kind="span", ref=span_id)


def bump(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    """`snap` with the record `item_id` replaced by its next revision."""
    current = get(snap, item_id)
    revised = {"rev": current.rev + 1, **(changes or restated(current))}
    return with_replaced(snap, current.model_copy(update=revised))


def collection_of(subject: Subject, name: str) -> str:
    return dict(subject.deps.collections)[name]


def enforcement_answer(**fields) -> dict:
    return {
        "kind": "answer",
        "status": "no_action",
        "actions": [],
        "reason": "no enforcing action",
        "spans": [],
        **fields,
    }


def coordination_answer(**fields) -> dict:
    return {
        "kind": "answer",
        "answer": "inconsistent",
        "reason": "the two holders can act against each other",
        "spans": [],
        **fields,
    }


def review_tip(tip: str, ok: bool, edits=(), note: str = "") -> dict:
    return {"tip": tip, "ok": ok, "edits": list(edits), "note": note}


def review_answer(*tips: dict) -> dict:
    return {"kind": "answer", "tips": list(tips)}


def relabel(element: str = "CA-1", field: str = "label", value: str = "pay_it") -> dict:
    return {"element": element, "field": field, "value": value}


def reviewed_by(snap: Snapshot, payload: dict, answer_id: str = "ANS-2", **premises):
    """`snap` with one more review answer, bound against `premises`."""
    answer = Answer(
        id=answer_id,
        question=QuestionKey(
            action="review_control_structure", subject="control_structure"
        ),
        request_id=f"req-{answer_id}",
        content_digest=f"digest-{answer_id}",
        payload_json=json.dumps(payload),
        premises=QuestionDeps(**premises),
    )
    return with_added(snap, answer)


@pytest.fixture
def pay_snapshot_all_kinds(pay_snapshot_loops: Snapshot) -> Snapshot:
    """One subject of each kind: the assistant `E-2` also holds `R-1`, `B-3`
    shares `X-1` with `B-1`, the flow `CF-2` gives `CA-1` a second process
    and an effect of `CF-1` on `X-1` meets `V-1`."""
    snap = pay_snapshot_loops
    serving = get(snap, "R-2").model_copy(update={"rev": 1, "serves": ("F-1",)})
    snap = with_replaced(snap, serving)
    second = get(snap, "RAL-2").model_copy(
        update={"id": "RAL-3", "responsibility": "R-1"}
    )
    belief = Belief(
        id="B-3",
        holder="R-1",
        represents=("X-1",),
        category="current_states_and_modes",
        basis="inference",
    )
    flow = get(snap, "CF-1")
    assert isinstance(flow, ControlFlow)
    other = flow.model_copy(update={"id": "CF-2", "recipient": "E-4"})
    effect = Claim(
        id="CL-9",
        subject="CF-1",
        attribute="effect",
        scope=ClaimScope(items=frozenset({"X-1"}), exhaustive=False),
        polarity="asserts",
        value=EffectValue(kind="effect", result="the invoice is paid"),
        basis="assumption",
        evidence=(),
        rationale="Proposed for the test.",
    )
    return with_added(snap, second, belief, other, effect)


# The method counts, ownership and manifest.


def test_specs_match_method_counts():
    assert [s.name for s in SPECS] == list(NAMES)
    assert [s.name for s in STRUCTURE_REVIEW_SPECS] == list(NAMES)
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
    assert set(NAMES) <= set(rows)
    assert all(case.snapshot_fixture for case in CASES.values())
    assert all(CASES[s.name].sample for s in JUDGEMENT)
    assert all(CASES[s.name].sample is None for s in DETERMINISTIC)
    assert {n: c.snapshot_fixture for n, c in CASES.items()} == FIXTURES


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
    assert spec.step == STEP
    assert spec.renamed_from == (OLD_CODES[spec.name],)
    assert by_name(OLD_CODES[spec.name]) is spec
    assert spec.title and spec.stop_when
    assert len(spec.procedure) >= 1 and all(spec.procedure)


def test_titles_are_distinct_sentences():
    titles = [s.title for s in ACTION_SPECS]
    assert len(set(titles)) == len(titles)
    assert not any(title.endswith(".") for title in titles)


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_judgement_specs_belong_to_their_family(spec):
    family_name, extensions, gates = SHAPE[spec.name]
    family = next(f for f in FAMILIES if f.name == family_name)
    assert spec.name in family.actions
    assert spec.family == spec.view == family_name
    assert spec.question == f"prompts/templates/questions/{spec.name}.j2"
    assert spec.answer.content.__name__.endswith("Answer")
    assert spec.allowed_extensions == extensions
    assert spec.gates == gates
    assert spec.concepts


@pytest.mark.parametrize("spec", DETERMINISTIC, ids=lambda s: s.name)
def test_the_deterministic_specs_have_no_model_fields_but_cite_their_source(spec):
    assert (spec.family, spec.view, spec.question, spec.answer) == (
        None,
        None,
        None,
        None,
    )
    assert (spec.concepts, spec.allowed_extensions, spec.gates) == ((), (), ())
    assert spec.label == "operationalisation" and spec.sources


def test_every_gate_is_a_deterministic_action():
    for spec in SPECS:
        assert all(named(gate).kind == "deterministic" for gate in spec.gates)


def test_the_families_hold_the_judgement_actions_in_method_order():
    held = [
        a for f in FAMILIES if f.name in {s.family for s in SPECS} for a in f.actions
    ]
    assert held == [s.name for s in JUDGEMENT]


def test_cited_specs_name_a_published_source():
    for spec in SPECS:
        assert [(c.source, c.locator) for c in spec.sources] == CITED[spec.name]


def test_the_one_transcription_cites_the_thesis_it_transcribes():
    (spec,) = (s for s in SPECS if s.label == "transcription")
    assert spec.name == "assess_coordination"
    assert {c.source for c in spec.sources} == {FLEMING}
    assert spec.substitutions == ()


def test_only_the_operationalisations_state_a_substitution():
    assert {s.name for s in SPECS if s.substitutions} == SUBSTITUTED
    assert all(s.label == "operationalisation" for s in SPECS if s.name in SUBSTITUTED)


def test_requires_name_earlier_actions_in_method_order():
    order = [s.name for s in ACTION_SPECS]
    for spec in SPECS:
        earlier = order[: order.index(spec.name)]
        assert set(spec.requires) <= set(earlier)
        assert spec.requires == REQUIRES[spec.name]


def test_the_specs_follow_the_structure_sources_in_the_registry():
    order = [s.name for s in ACTION_SPECS]
    check = order.index("check_structure")
    assert order[check : check + 3] == [
        "check_structure",
        "review_control_structure",
        "apply_structure_revisions",
    ]
    assert order.index("assess_loop_conditions") > order.index("identify_beliefs")
    assert len({s.name for s in ACTION_SPECS}) == len(ACTION_SPECS)


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_spec_digests_are_stable_hex_and_distinct(spec):
    digest = spec_digest(spec)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert spec_digest(spec) == digest
    assert len({spec_digest(s) for s in ACTION_SPECS}) == len(ACTION_SPECS)


# The answers.


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_answers_admit_the_non_answers(spec):
    for payload in (
        {"kind": "not_applicable", "reason": "r"},
        {"kind": "unknown", "note": "n"},
        {"kind": "not_assessable", "missing_input": "m"},
        {"kind": "missing_context", "needs": "spans"},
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
        "assess_loop_conditions": {
            "conditions[].satisfied_by[]",
            "conditions[].spans[]",
        },
        "assess_constraint_enforcement": {"actions[]", "spans[]"},
        "assess_coordination": {"spans[]"},
        "review_control_structure": {"tips[].edits[].element"},
    }
    assert paths == expected[spec.name]


def test_a_condition_is_assessed_once():
    reading = sample_of("assess_loop_conditions")["conditions"][0]
    with pytest.raises(ValidationError, match="twice"):
        named("assess_loop_conditions").answer.validate(
            {"kind": "answer", "conditions": [reading, reading]}
        )


@pytest.mark.parametrize(
    ("status", "satisfied_by"),
    [("satisfied", []), ("not_satisfied", ["R-2"]), ("not_assessable", ["R-2"])],
)
def test_only_a_satisfied_condition_names_what_satisfies_it(status, satisfied_by):
    reading = {"condition": "goal", "status": status, "satisfied_by": satisfied_by}
    with pytest.raises(ValidationError, match="satisfied"):
        named("assess_loop_conditions").answer.validate(
            {"kind": "answer", "conditions": [reading]}
        )


def test_the_conditions_are_the_four_of_the_loop():
    schema = named("assess_loop_conditions").answer.json_schema()
    text = json.dumps(schema)
    for condition in ("goal", "action", "model", "observability"):
        assert f'"{condition}"' in text


@pytest.mark.parametrize(
    "fields",
    [
        {"status": "enforced", "actions": []},
        {"status": "no_action", "actions": ["CA-1"]},
        {"status": "not_assessable", "actions": ["CA-1"]},
    ],
)
def test_only_an_enforced_constraint_names_its_actions(fields):
    with pytest.raises(ValidationError, match="enforced"):
        named("assess_constraint_enforcement").answer.validate(
            enforcement_answer(**fields)
        )


def test_an_enforcement_reason_is_not_blank():
    with pytest.raises(ValidationError):
        named("assess_constraint_enforcement").answer.validate(
            enforcement_answer(reason="  ")
        )


def test_a_coordination_reason_is_not_blank():
    with pytest.raises(ValidationError):
        named("assess_coordination").answer.validate(coordination_answer(reason=" "))


@pytest.mark.parametrize(
    ("tips", "message"),
    [
        (
            [review_tip("no_vague_labels", True), review_tip("no_vague_labels", True)],
            "twice",
        ),
        ([review_tip("no_vague_labels", False)], "edit or a note"),
        (
            [review_tip("no_vague_labels", True, [relabel()])],
            "ok tip",
        ),
        (
            [
                review_tip("no_vague_labels", False, [relabel()]),
                review_tip("functional_labels", False, [relabel(value="other")]),
            ],
            "twice",
        ),
    ],
)
def test_a_review_names_each_tip_and_each_element_once(tips, message):
    with pytest.raises(ValidationError, match=message):
        named("review_control_structure").answer.validate(review_answer(*tips))


@pytest.mark.parametrize(
    "edit",
    [relabel(field="issuer"), relabel(field="rev"), relabel(value=" ")],
)
def test_a_review_edit_names_an_editable_field_and_a_value(edit):
    tip = review_tip("no_vague_labels", False, [edit])
    with pytest.raises(ValidationError):
        named("review_control_structure").answer.validate(review_answer(tip))


# The questions.


def test_loop_questions_are_the_vulnerability_variables(pay_snapshot_loops):
    subjects = subjects_of("assess_loop_conditions", pay_snapshot_loops)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [
        ("X-1", "", ("X-1",)),
        ("X-4", "", ("X-4",)),
    ]


def test_no_vulnerability_variable_asks_no_loop_question(pay_snapshot_controllers):
    assert subjects_of("assess_loop_conditions", pay_snapshot_controllers) == ()


def test_a_variable_no_vulnerability_names_asks_nothing(pay_snapshot_loops):
    snap = bump(pay_snapshot_loops, "V-5", about=())
    keys = [s.key for s in subjects_of("assess_loop_conditions", snap)]
    assert keys == ["X-1"]


def test_a_revised_variable_reopens_only_its_own_loop_question(pay_snapshot_loops):
    before = subjects_of("assess_loop_conditions", pay_snapshot_loops)
    after = subjects_of("assess_loop_conditions", bump(pay_snapshot_loops, "X-1"))
    assert [n.deps != o.deps for o, n in zip(before, after, strict=True)] == [
        True,
        False,
    ]


@pytest.mark.parametrize("name", ["V-1", "CA-1", "CF-1", "B-1"])
def test_a_revised_input_reopens_every_loop_question(pay_snapshot_loops, name):
    before = subjects_of("assess_loop_conditions", pay_snapshot_loops)
    after = subjects_of("assess_loop_conditions", bump(pay_snapshot_loops, name))
    assert [n.deps != o.deps for o, n in zip(before, after, strict=True)] == [
        True,
        True,
    ]


def test_enforcement_questions_are_the_system_constraints(pay_snapshot_controllers):
    subjects = subjects_of("assess_constraint_enforcement", pay_snapshot_controllers)
    assert [(s.key, s.subjects) for s in subjects] == [
        (key, (key,)) for key in ("SC-1a", "SC-1b", "SC-5a", "SC-5b")
    ]


def test_a_revised_constraint_reopens_only_its_own_question(pay_snapshot_controllers):
    name = "assess_constraint_enforcement"
    before = subjects_of(name, pay_snapshot_controllers)
    after = subjects_of(name, bump(pay_snapshot_controllers, "SC-1b"))
    assert [n.deps != o.deps for o, n in zip(before, after, strict=True)] == [
        False,
        True,
        False,
        False,
    ]


def test_a_revised_action_reopens_every_enforcement_question(pay_snapshot_controllers):
    name = "assess_constraint_enforcement"
    before = subjects_of(name, pay_snapshot_controllers)
    after = subjects_of(name, bump(pay_snapshot_controllers, "CA-1"))
    assert all(n.deps != o.deps for o, n in zip(before, after, strict=True))


def test_the_enumeration_is_one_subject(pay_snapshot_two_holders):
    (subject,) = subjects_of(ENUMERATE, pay_snapshot_two_holders)
    assert (subject.key, subject.scope, subject.subjects) == ("coordination", "", ())


def test_a_new_allocation_reopens_the_enumeration_and_the_coordination_questions(
    pay_snapshot_controllers, pay_snapshot_two_holders
):
    (before,) = subjects_of(ENUMERATE, pay_snapshot_controllers)
    (after,) = subjects_of(ENUMERATE, pay_snapshot_two_holders)
    assert before.deps != after.deps
    asked = subjects_of("assess_coordination", pay_snapshot_two_holders)
    for subject in asked:
        assert dict(subject.deps.collections)["allocations"] == collection_of(
            after, "allocations"
        )


def test_the_enumeration_reads_what_the_coordination_questions_read(
    pay_snapshot_two_holders,
):
    (enumeration,) = subjects_of(ENUMERATE, pay_snapshot_two_holders)
    (asked,) = subjects_of("assess_coordination", pay_snapshot_two_holders)
    assert set(enumeration.deps.collections) <= set(asked.deps.collections)


def test_coordination_questions_come_from_subjects(pay_snapshot_two_holders):
    subjects = by_name("assess_coordination").enumerate(pay_snapshot_two_holders)
    assert any(s.scope == "shared_responsibility" for s in subjects)


def test_a_coordination_question_is_keyed_by_its_ids_and_scoped_by_its_kind(
    pay_snapshot_two_holders,
):
    (subject,) = subjects_of("assess_coordination", pay_snapshot_two_holders)
    assert (subject.key, subject.scope, subject.subjects) == (
        "R-1",
        "shared_responsibility",
        ("R-1",),
    )
    assert ("R-1", 0) in subject.deps.records


def test_every_kind_of_coordination_subject_is_asked(pay_snapshot_all_kinds):
    found = coordination_subjects(pay_snapshot_all_kinds)
    asked = subjects_of("assess_coordination", pay_snapshot_all_kinds)
    assert {c.kind for c in found} == set(KINDS)
    assert [(s.scope, s.subjects) for s in asked] == [
        (c.kind, c.subjects) for c in found
    ]
    assert len({(s.key, s.scope) for s in asked}) == len(asked)
    assert all("|" not in s.key for s in asked)


def test_a_multi_id_subject_joins_its_ids_in_the_key(pay_snapshot_all_kinds):
    asked = subjects_of("assess_coordination", pay_snapshot_all_kinds)
    triple = next(s for s in asked if s.scope == "action_function_vulnerability")
    assert (triple.key, triple.subjects) == ("CA-1+F-1+V-1", ("CA-1", "F-1", "V-1"))
    assert {("CA-1", 0), ("V-1", 1)} <= set(triple.deps.records)


def test_coordination_scopes_equal_the_logic_kinds_on_the_payments_bundle():
    snap = payments_complete().snapshot
    scopes = sorted(s.scope for s in subjects_of("assess_coordination", snap))
    assert scopes == sorted(c.kind for c in coordination_subjects(snap))


def test_the_enumeration_run_leaves_the_questions_as_they_were(
    pay_snapshot_two_holders,
):
    before = subjects_of("assess_coordination", pay_snapshot_two_holders)
    after = settle_deterministic_for_tests(pay_snapshot_two_holders, [ENUMERATE])
    (recorded,) = after.deterministic_runs
    assert (recorded.action, recorded.subject, recorded.outcome) == (
        ENUMERATE,
        "coordination",
        "produced",
    )
    assert recorded.outputs == tuple(s.key for s in before) == ("R-1",)
    assert subjects_of("assess_coordination", after) == before


def test_the_enumeration_delta_holds_one_run_under_n1_and_nothing_else(
    pay_snapshot_two_holders,
):
    (subject,) = subjects_of(ENUMERATE, pay_snapshot_two_holders)
    delta = run(ENUMERATE, pay_snapshot_two_holders)
    expected = DeterministicRun(
        id="n1",
        action=ENUMERATE,
        subject="coordination",
        scope="",
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="produced",
        outputs=("R-1",),
        findings=(),
    )
    assert delta == CandidateDelta(runs=(expected,))


def test_the_enumeration_run_lists_the_key_of_every_kind_of_subject_in_order(
    pay_snapshot_all_kinds,
):
    asked = subjects_of("assess_coordination", pay_snapshot_all_kinds)
    after = settle_deterministic_for_tests(pay_snapshot_all_kinds, [ENUMERATE])
    (recorded,) = after.deterministic_runs
    assert recorded.outcome == "produced"
    assert recorded.outputs == tuple(s.key for s in asked)
    assert len(recorded.outputs) == len(coordination_subjects(pay_snapshot_all_kinds))
    assert len(recorded.outputs) > 1
    assert recorded.findings == ()


def test_the_enumeration_run_of_a_structure_with_no_subject_is_no_output(
    pay_snapshot_controllers,
):
    assert subjects_of("assess_coordination", pay_snapshot_controllers) == ()
    after = settle_deterministic_for_tests(pay_snapshot_controllers, [ENUMERATE])
    (recorded,) = after.deterministic_runs
    assert (recorded.outcome, recorded.outputs, recorded.findings) == (
        "no_output",
        (),
        (),
    )


def test_the_review_is_one_question_over_the_records_the_reviewer_sees(
    pay_snapshot_controllers,
):
    (subject,) = subjects_of("review_control_structure", pay_snapshot_controllers)
    assert (subject.key, subject.scope, subject.subjects) == (
        "control_structure",
        "",
        (),
    )
    held = {item for item, _ in subject.deps.records}
    assert {"E-1", "R-1", "RAL-1", "CA-1", "CF-1"} <= held
    assert not held & {"X-1", "B-1", "II-1", "IF-1", "BU-1", "V-1", "SC-1a"}
    tables = {name for name, _ in subject.deps.collections}
    assert "variables" in tables
    assert not tables & {
        "beliefs",
        "information_items",
        "information_flows",
        "belief_updates",
    }


def test_a_revised_record_reopens_the_review_and_a_new_belief_or_loss_does_not(
    pay_snapshot_controllers,
):
    (before,) = subjects_of("review_control_structure", pay_snapshot_controllers)
    (revised,) = subjects_of(
        "review_control_structure", bump(pay_snapshot_controllers, "E-3")
    )
    belief = get(pay_snapshot_controllers, "B-2").model_copy(update={"id": "B-9"})
    (added,) = subjects_of(
        "review_control_structure", with_added(pay_snapshot_controllers, belief)
    )
    loss = get(pay_snapshot_controllers, "L-1").model_copy(update={"id": "L-9"})
    (unseen,) = subjects_of(
        "review_control_structure", with_added(pay_snapshot_controllers, loss)
    )
    assert revised.deps != before.deps
    assert added.deps == before.deps
    assert unseen.deps == before.deps


def test_the_revisions_are_one_question(pay_snapshot_reviewed):
    (subject,) = subjects_of(REVISIONS, pay_snapshot_reviewed)
    assert (subject.key, subject.scope, subject.subjects) == (
        "structure_revisions",
        "",
        (),
    )
    assert ("CA-1", 0) in subject.deps.records


def test_a_later_review_answer_reopens_the_revisions(pay_snapshot_reviewed):
    (before,) = subjects_of(REVISIONS, pay_snapshot_reviewed)
    later = reviewed_by(pay_snapshot_reviewed, review_answer())
    (after,) = subjects_of(REVISIONS, later)
    assert after.deps != before.deps


def test_the_check_is_one_question_over_the_structure(pay_snapshot_controllers):
    (subject,) = subjects_of("check_structure", pay_snapshot_controllers)
    assert (subject.key, subject.scope, subject.subjects) == (
        "control_structure",
        "",
        (),
    )
    names = {name for name, _ in subject.deps.collections}
    assert {
        "entities",
        "responsibilities",
        "allocations",
        "control_actions",
        "control_flows",
        "loop_assessments",
        "constraint_assessments",
        "coordination_assessments",
    } <= names


def test_a_new_assessment_reopens_the_check(pay_snapshot_loops):
    (before,) = subjects_of("check_structure", pay_snapshot_loops)
    delta = run("assess_loop_conditions", pay_snapshot_loops)
    assessment = delta.new[0].record.model_copy(update={"id": "LA-1"})
    (after,) = subjects_of(
        "check_structure", with_added(pay_snapshot_loops, assessment)
    )
    assert after.deps != before.deps


@pytest.mark.parametrize("name", NAMES)
def test_the_enumerators_are_pure(name, request):
    snap = request.getfixturevalue(FIXTURES[name])
    assert subjects_of(name, snap) == subjects_of(name, snap)


# The loop conditions.


def test_each_condition_becomes_an_assessment_under_its_handle(pay_snapshot_loops):
    delta = run("assess_loop_conditions", pay_snapshot_loops)
    first, second = (n.record for n in delta.new)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert (first.id, first.variable, first.condition, first.status) == (
        "n1",
        "X-1",
        "goal",
        "satisfied",
    )
    assert (first.satisfied_by, first.evidence) == (("R-2",), (span_ref("SP-1"),))
    assert (second.id, second.condition, second.status) == (
        "n2",
        "model",
        "not_satisfied",
    )
    assert (second.satisfied_by, second.evidence) == ((), ())


def test_an_assessment_is_about_the_variable_asked(pay_snapshot_loops):
    subject = pick("assess_loop_conditions", pay_snapshot_loops, "X-4")
    delta = run("assess_loop_conditions", pay_snapshot_loops, subject=subject)
    assert {n.record.variable for n in delta.new} == {"X-4"}
    assert delta.findings == () and delta.edits == ()


def test_a_loop_answer_with_no_condition_creates_nothing(pay_snapshot_loops):
    delta = run(
        "assess_loop_conditions",
        pay_snapshot_loops,
        {"kind": "answer", "conditions": []},
    )
    assert delta == CandidateDelta()


def test_loop_assessments_cite_the_answer_and_the_variable(pay_snapshot_loops):
    delta = run("assess_loop_conditions", pay_snapshot_loops)
    for new in delta.new:
        assert new.record.derived_from == (ANSWER_REF, read_of("X-1"))


# The enforcement of a constraint.


def test_no_action_with_source_is_a_deficiency(pay_snapshot_controllers):
    spec = named("assess_constraint_enforcement")
    first = spec.enumerate(pay_snapshot_controllers)[0]
    delta = consequence_of(
        spec,
        pay_snapshot_controllers,
        enforcement_answer(status="no_action", spans=["SP-1"]),
        first,
    )
    (new,) = delta.new
    assert type(new.record).__name__ == "ConstraintActionAssessment"
    finding = delta.findings[0]
    assert (finding.rule, finding.kind) == (
        "structure.constraint_unenforced",
        "system_deficiency",
    )
    assert finding.severity == "error" and finding.status == "open"
    undocumented = consequence_of(
        spec, pay_snapshot_controllers, enforcement_answer(spans=[]), first
    )
    assert (undocumented.findings[0].rule, undocumented.findings[0].kind) == (
        "structure.enforcement_undocumented",
        "coverage_gap",
    )
    assert undocumented.findings[0].severity == "warning"


def test_the_assessment_and_its_finding_hold_distinct_handles(pay_snapshot_controllers):
    delta = run(
        "assess_constraint_enforcement",
        pay_snapshot_controllers,
        enforcement_answer(spans=["SP-1"]),
    )
    (new,) = delta.new
    (finding,) = delta.findings
    assert (new.handle, new.record.id, finding.id) == ("n1", "n1", "n2")
    assert finding.subjects == ("SC-1a",)
    assert "SC-1a" in finding.message and "no enforcing action" in finding.message
    assert finding.derived_from == (ANSWER_REF, read_of("SC-1a"))
    assert new.record.derived_from == finding.derived_from
    assert new.record.evidence == (span_ref("SP-1"),)


@pytest.mark.parametrize(
    "fields",
    [
        {"status": "enforced", "actions": ["CA-1"], "spans": ["SP-1"]},
        {"status": "not_assessable"},
    ],
)
def test_an_enforced_or_unassessed_constraint_raises_no_finding(
    pay_snapshot_controllers, fields
):
    delta = run(
        "assess_constraint_enforcement",
        pay_snapshot_controllers,
        enforcement_answer(**fields),
    )
    (new,) = delta.new
    assert delta.findings == ()
    assert (new.record.status, new.record.actions) == (
        fields["status"],
        tuple(fields.get("actions", ())),
    )


def test_each_constraint_keeps_its_own_assessment(pay_snapshot_controllers):
    subject = pick("assess_constraint_enforcement", pay_snapshot_controllers, "SC-5b")
    delta = run(
        "assess_constraint_enforcement",
        pay_snapshot_controllers,
        subject=subject,
    )
    (new,) = delta.new
    assert new.record.constraint == "SC-5b"


# The coordination.


@pytest.mark.parametrize("answer", ["consistent", "not_assessable"])
def test_a_consistent_or_unassessed_subject_raises_no_finding(
    pay_snapshot_two_holders, answer
):
    delta = run(
        "assess_coordination",
        pay_snapshot_two_holders,
        coordination_answer(answer=answer),
    )
    (new,) = delta.new
    assert delta.findings == ()
    assert new.record.answer == answer


def test_an_inconsistent_subject_raises_a_deficiency(pay_snapshot_two_holders):
    delta = run(
        "assess_coordination",
        pay_snapshot_two_holders,
        coordination_answer(spans=["SP-2"]),
    )
    (new,) = delta.new
    (finding,) = delta.findings
    record = new.record
    assert (new.handle, finding.id) == ("n1", "n2")
    assert (record.subject_kind, record.subjects) == ("shared_responsibility", ("R-1",))
    assert record.evidence == (span_ref("SP-2"),)
    assert (finding.rule, finding.kind, finding.severity) == (
        "coordination.models_inconsistent",
        "system_deficiency",
        "error",
    )
    assert finding.subjects == ("R-1",)
    assert "act against each other" in finding.message
    assert record.derived_from == finding.derived_from == (ANSWER_REF, read_of("R-1"))


def test_each_kind_of_subject_is_assessed_under_its_kind(pay_snapshot_all_kinds):
    for subject in subjects_of("assess_coordination", pay_snapshot_all_kinds):
        delta = run("assess_coordination", pay_snapshot_all_kinds, subject=subject)
        (new,) = delta.new
        assert (new.record.subject_kind, new.record.subjects) == (
            subject.scope,
            subject.subjects,
        )


# The check of the structure.


@pytest.mark.parametrize(
    "build",
    [
        lambda: payments_complete().snapshot,
        lambda: payments_partial().snapshot,
        lambda: payments_complete().snapshot.model_copy(
            update={"risk_dispositions": ()}
        ),
    ],
    ids=["complete", "partial", "no_dispositions"],
)
def test_the_check_reports_what_its_function_reports(build):
    snap = build()
    found = check_structure(snap)
    reported = [
        f
        for subject in subjects_of("check_structure", snap)
        for f in consequence_of(named("check_structure"), snap, None, subject).findings
    ]
    assert found
    assert Counter((f.rule, tuple(sorted(f.subjects))) for f in reported) == Counter(
        (f.rule, tuple(sorted(f.subjects))) for f in found
    )


def test_the_check_reports_the_unallocated_responsibilities(
    pay_snapshot_responsibilities,
):
    delta = run("check_structure", pay_snapshot_responsibilities)
    assert [(f.rule, f.subjects) for f in delta.findings] == [
        ("structure.responsibility_unallocated", ("R-1",)),
        ("structure.responsibility_unallocated", ("R-2",)),
    ]
    assert all(f.derived_from == (RUN_REF,) for f in delta.findings)
    assert delta.new == () and delta.edits == ()


def test_the_check_reports_a_dangling_reference_as_a_blocking_error(
    pay_snapshot_controllers,
):
    snap = bump(pay_snapshot_controllers, "CA-1", issuers=("R-99",))
    delta = run("check_structure", snap)
    dangling = [f for f in delta.findings if f.rule == "structure.dangling_reference"]
    assert dangling and all(f.severity == "error" for f in dangling)
    assert [(f.rule, f.subjects) for f in delta.findings] == [
        (f.rule, f.subjects) for f in check_structure(snap)
    ]
    rule = next(r for r in RULES if r.name == "structure.dangling_reference")
    assert rule.blocking


def test_a_clean_structure_gives_no_finding_and_no_record(pay_snapshot_controllers):
    assert check_structure(pay_snapshot_controllers) == ()
    assert run("check_structure", pay_snapshot_controllers) == CandidateDelta()


# The review.


def test_a_note_without_an_edit_is_a_review_finding(pay_snapshot_controllers):
    delta = run("review_control_structure", pay_snapshot_controllers)
    (finding,) = delta.findings
    assert (finding.id, finding.rule, finding.kind, finding.severity) == (
        "n1",
        "structure.review_note",
        "review",
        "info",
    )
    assert finding.subjects == ()
    assert finding.message == (
        "every_process_controlled: The mail system has no controller."
    )
    assert finding.derived_from == (ANSWER_REF,)
    assert delta.new == ()


def test_the_edits_stay_pending_in_the_answer(pay_snapshot_controllers):
    delta = run("review_control_structure", pay_snapshot_controllers)
    assert delta.edits == () and delta.change.records == frozenset()


def test_a_satisfied_tip_and_a_tip_with_edits_raise_no_finding(
    pay_snapshot_controllers,
):
    answer = review_answer(
        review_tip("functional_labels", True),
        review_tip("no_vague_labels", False, [relabel()], "too vague"),
        review_tip("no_conflicts_or_gaps", True, note="No conflict found."),
    )
    delta = run("review_control_structure", pay_snapshot_controllers, answer)
    assert delta == CandidateDelta()


def test_each_note_is_a_finding_under_its_own_handle(pay_snapshot_controllers):
    answer = review_answer(
        review_tip("functional_labels", False, note="E-3 is named for a host."),
        review_tip("needed_actions_and_feedback", False, note="No feedback to E-1."),
    )
    delta = run("review_control_structure", pay_snapshot_controllers, answer)
    assert [(f.id, f.message) for f in delta.findings] == [
        ("n1", "functional_labels: E-3 is named for a host."),
        ("n2", "needed_actions_and_feedback: No feedback to E-1."),
    ]


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (relabel(element="CA-99"), "not a record the review can revise"),
        (relabel(element="X-1", field="name"), "not a record the review can revise"),
        (relabel(element="E-1", field="label"), "has no field label"),
        (
            relabel(element="RAL-1", field="share", value="everyone"),
            "does not fit RAL-1.share",
        ),
    ],
)
def test_a_review_edit_must_fit_a_record_of_the_structure(
    pay_snapshot_controllers, edit, message
):
    answer = review_answer(review_tip("no_vague_labels", False, [edit]))
    with pytest.raises(ValueError, match=message):
        run("review_control_structure", pay_snapshot_controllers, answer)


@pytest.mark.parametrize(
    "edit",
    [
        relabel(element="E-1", field="name", value="the owner"),
        relabel(element="R-1", field="statement", value="Approve invoices."),
        relabel(element="RAL-1", field="share", value="shared"),
        relabel(element="CA-1", field="label", value="pay_it"),
        relabel(element="CF-1", field="recipient", value="E-4"),
    ],
)
def test_a_review_may_edit_each_kind_of_record_of_the_structure(
    pay_snapshot_controllers, edit
):
    answer = review_answer(review_tip("no_vague_labels", False, [edit]))
    assert run("review_control_structure", pay_snapshot_controllers, answer)


def test_a_recipient_named_by_the_name_of_an_entity_is_refused(
    pay_snapshot_controllers,
):
    # Live run 13: the review renamed E-3 and then gave the new name as the
    # recipient of four flows, which left them dangling.
    entity = get(pay_snapshot_controllers, "E-3")
    answer = review_answer(
        review_tip(
            "functional_labels",
            False,
            [relabel(element="E-3", field="name", value="invoice payment function")],
        ),
        review_tip(
            "every_process_controlled",
            False,
            [
                relabel(
                    element="CF-1", field="recipient", value="invoice payment function"
                )
            ],
        ),
    )
    with pytest.raises(ValueError, match="no entity of the structure"):
        run("review_control_structure", pay_snapshot_controllers, answer)
    named = bump(pay_snapshot_controllers, entity.id, name="invoice payment function")
    with pytest.raises(ValueError, match=f"name of {entity.id}, give the id"):
        run("review_control_structure", named, answer)


def test_a_recipient_that_names_no_entity_blocks_the_edit_instead_of_applying_it(
    pay_snapshot_reviewed,
):
    answer = review_answer(
        review_tip(
            "every_process_controlled",
            False,
            [relabel(element="CF-1", field="recipient", value="E-99")],
        )
    )
    snap = reviewed_by(pay_snapshot_reviewed, answer, answer_id="ANS-9")
    delta = run("apply_structure_revisions", snap)
    assert delta.edits == ()
    (found,) = delta.findings
    assert found.rule == "structure.dangling_reference"
    assert "no entity of the snapshot" in found.message


# The revisions.


def test_a_pending_edit_is_applied_at_the_revision_it_was_read(pay_snapshot_reviewed):
    delta = run("apply_structure_revisions", pay_snapshot_reviewed)
    assert delta.edits == (
        Edit(id="CA-1", rev=0, fields=(("label", '"pay_approved_invoice"'),)),
    )
    assert delta.change.records == frozenset({"CA-1"})
    assert delta.findings == () and delta.new == ()


def test_an_edit_in_effect_is_not_applied_again(pay_snapshot_reviewed):
    snap = bump(pay_snapshot_reviewed, "CA-1", label="pay_approved_invoice")
    delta = run("apply_structure_revisions", snap)
    assert delta == CandidateDelta()


def test_the_edit_applies_to_the_next_revision(pay_snapshot_reviewed):
    delta = run("apply_structure_revisions", pay_snapshot_reviewed)
    (edit,) = delta.edits
    current = get(pay_snapshot_reviewed, edit.id)
    assert current.rev == edit.rev
    changed = current.model_copy(
        update={"rev": current.rev + 1, **{k: json.loads(v) for k, v in edit.fields}}
    )
    after = with_replaced(pay_snapshot_reviewed, changed)
    assert get(after, "CA-1").label == "pay_approved_invoice"
    assert get(after, "CA-1").rev == 1


def test_a_record_that_moved_on_blocks_the_edit(pay_snapshot_reviewed):
    snap = bump(pay_snapshot_reviewed, "CA-1", label="pay_elsewhere")
    delta = run("apply_structure_revisions", snap)
    (finding,) = delta.findings
    assert delta.edits == ()
    assert (finding.id, finding.rule, finding.kind, finding.severity) == (
        "n1",
        "structure.dangling_reference",
        "document_error",
        "error",
    )
    assert finding.subjects == ("CA-1",)
    assert "revision 1" in finding.message and "revision 0" in finding.message
    assert finding.derived_from == (RUN_REF,)
    rule = next(r for r in RULES if r.name == finding.rule)
    assert rule.blocking


def test_an_edit_of_a_vanished_record_blocks(pay_snapshot_reviewed):
    snap = pay_snapshot_reviewed.model_copy(update={"control_actions": ()})
    (finding,) = run("apply_structure_revisions", snap).findings
    assert (finding.rule, finding.subjects) == (
        "structure.dangling_reference",
        ("CA-1",),
    )
    assert "CA-1" in finding.message


def test_an_element_the_answer_did_not_read_applies_at_its_current_revision(
    pay_snapshot_controllers,
):
    answer = review_answer(review_tip("no_vague_labels", False, [relabel()], "vague"))
    snap = reviewed_by(bump(pay_snapshot_controllers, "CA-1"), answer)
    (edit,) = run("apply_structure_revisions", snap).edits
    assert (edit.id, edit.rev) == ("CA-1", 1)


def test_the_latest_review_answer_decides(pay_snapshot_reviewed):
    answer = review_answer(
        review_tip(
            "functional_labels",
            False,
            [relabel(element="E-3", field="name", value="payment service")],
        )
    )
    snap = reviewed_by(pay_snapshot_reviewed, answer)
    (edit,) = run("apply_structure_revisions", snap).edits
    assert (edit.id, edit.fields) == ("E-3", (("name", '"payment service"'),))


def test_a_non_answer_or_no_answer_applies_nothing(
    pay_snapshot_reviewed, pay_snapshot_controllers
):
    declined = reviewed_by(
        pay_snapshot_reviewed, {"kind": "not_applicable", "reason": "nothing to review"}
    )
    assert run("apply_structure_revisions", declined) == CandidateDelta()
    assert (
        run("apply_structure_revisions", pay_snapshot_controllers) == CandidateDelta()
    )


# Provenance, determinism and the validation checks.


@pytest.mark.parametrize(
    "name",
    ["assess_loop_conditions", "assess_constraint_enforcement", "assess_coordination"],
)
def test_assessments_cite_the_answer_then_their_subjects(name, request):
    snap = request.getfixturevalue(FIXTURES[name])
    subject = subjects_of(name, snap)[0]
    delta = run(name, snap, subject=subject)
    expected = (
        ANSWER_REF,
        *(read_of(item) for item in subject.subjects),
    )
    assert delta.new and all(n.record.derived_from == expected for n in delta.new)


@pytest.mark.parametrize("name", NAMES)
def test_consequences_are_deterministic(name, request):
    snap = request.getfixturevalue(FIXTURES[name])
    first = run(name, snap)
    again = run(name, snap)
    assert first.model_dump_json() == again.model_dump_json()


def test_the_spans_a_reply_cites_exist_in_the_snapshot(pay_snapshot_controllers):
    held = {span.id for span in pay_snapshot_controllers.spans}
    assert {"SP-1", "SP-2"} <= held
