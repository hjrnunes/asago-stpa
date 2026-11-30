"""Tests for the action spec format, answer schemas, families and registry."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Literal, get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from asago_stpa.delta import CandidateDelta, Edit, NewRecord, QuestionUpdate
from asago_stpa.logic.ledger_state import Change
from asago_stpa.method import registry
from asago_stpa.method import spec as spec_module
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.derive_requirements import (
    CLAIM_CONFLICT_SPEC,
    REQUIREMENT_SPECS,
)
from asago_stpa.method.families import FAMILIES, Family
from asago_stpa.method.identify_loss_scenarios import LOSS_SCENARIO_SPECS
from asago_stpa.method.identify_ucas import IDENTIFY_UCAS_SPECS
from asago_stpa.method.registry import (
    ACTION_SPECS,
    by_name,
    digest_of,
    find_spec,
    method_digest,
)
from asago_stpa.method.replies import (
    AnswerSchema,
    Handle,
    HandleOr,
    MissingContext,
    NonAnswer,
    NotApplicable,
    NotAssessable,
    Unknown,
)
from asago_stpa.method.spec import (
    DIGEST_FIELDS,
    PACKAGE_DIR,
    ActionSpec,
    Citation,
    Subject,
    spec_digest,
)
from asago_stpa.method.structure_review import (
    STRUCTURE_ASSESS_SPECS,
    STRUCTURE_CHECK_SPECS,
)
from asago_stpa.method.structure_sources import (
    STRUCTURE_BELIEF_SPECS,
    STRUCTURE_BUILD_SPECS,
)
from asago_stpa.model.base import (
    Frozen,
    LossId,
    QuestionDeps,
    Record,
    SpanId,
    reference_fields,
)
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.purpose import Loss, Scope

TEMPLATE = "prompts/templates/questions/define_scope.j2"


class DummyAnswer(Frozen):
    kind: Literal["answer"]
    losses: tuple[LossId, ...]


class OtherAnswer(Frozen):
    kind: Literal["answer"]
    spans: tuple[SpanId, ...]


def one_subject(snap) -> tuple[Subject, ...]:
    return (Subject(key="s", subjects=(), deps=QuestionDeps()),)


def judgement_consequence(snap, subject, answer) -> CandidateDelta:
    return CandidateDelta()


def deterministic_consequence(snap, subject) -> CandidateDelta:
    return CandidateDelta()


def make_spec(**overrides) -> ActionSpec:
    """A valid judgement spec; `overrides` replace any field."""
    fields = {
        "name": "define_scope",
        "title": "Fix the scope of the analysis",
        "renamed_from": (),
        "step": "define_purpose",
        "family": "define_purpose",
        "kind": "judgement",
        "label": "transcription",
        "sources": (Citation(source="STPA Handbook", locator="chapter 2"),),
        "substitutions": (),
        "procedure": ("Read the use case.", "State the purpose."),
        "enumerate": one_subject,
        "view": "purpose",
        "concepts": ("scope",),
        "allowed_extensions": (),
        "question": TEMPLATE,
        "answer": AnswerSchema(content=DummyAnswer),
        "consequence": judgement_consequence,
        "creates": ("Scope",),
        "revises": (),
        "requires": (),
        "gates": (),
        "stop_when": "The enumerator yields no new subject.",
    }
    return ActionSpec(**(fields | overrides))


DETERMINISTIC = {
    "kind": "deterministic",
    "family": None,
    "view": None,
    "question": None,
    "answer": None,
    "consequence": deterministic_consequence,
}


def make_deterministic(**overrides) -> ActionSpec:
    return make_spec(**(DETERMINISTIC | overrides))


# Families.

EXPECTED_FAMILIES = (
    (
        "define_purpose",
        "one",
        (
            "define_scope",
            "identify_stakeholders",
            "identify_stakeholder_values",
            "derive_losses_from_values",
            "relate_risks_to_losses",
            "identify_system_functions",
        ),
    ),
    (
        "identify_vulnerabilities",
        "one",
        (
            "identify_vulnerabilities",
            "review_vulnerability_wording",
            "derive_system_constraints",
        ),
    ),
    (
        "identify_variables",
        "per_vulnerability_group",
        ("identify_vulnerability_variables", "decompose_variables"),
    ),
    ("read_sources", "per_span_batch", ("classify_source_spans",)),
    (
        "assign_responsibilities",
        "one",
        (
            "assign_responsibilities",
            "identify_responsibility_constraints",
            "identify_control_actions",
            "allocate_variables",
        ),
    ),
    (
        "identify_beliefs_and_updates",
        "per_responsibility",
        (
            "identify_beliefs",
            "identify_belief_updates",
            "trace_control_paths",
            "assess_belief_updates",
        ),
    ),
    ("profile_controllers", "per_controller", ("profile_controllers",)),
    (
        "assess_loop_conditions",
        "per_vulnerability_group",
        ("assess_loop_conditions", "assess_constraint_enforcement"),
    ),
    ("assess_coordination", "per_subject_batch", ("assess_coordination",)),
    ("review_control_structure", "one", ("review_control_structure",)),
    (
        "judge_control_actions",
        "per_control_action",
        (
            "select_context_variables",
            "judge_providing",
            "judge_not_providing",
            "judge_timing",
            "judge_duration",
            "judge_function_need",
        ),
    ),
    (
        "assess_context_knowledge",
        "per_control_action",
        ("assess_context_knowledge",),
    ),
    (
        "explain_uncited_vulnerabilities",
        "one",
        ("explain_uncited_vulnerabilities",),
    ),
    (
        "explain_controller_causes",
        "per_class1_seed",
        (
            "explain_controller_decision",
            "explain_belief_update",
            "consider_attacked_algorithm",
        ),
    ),
    (
        "explain_information_causes",
        "per_class2_seed",
        (
            "explain_misleading_information",
            "check_information_causes",
            "consider_attacked_information",
        ),
    ),
    (
        "explain_path_and_process_causes",
        "per_uca",
        ("explain_control_path", "explain_process_behaviour"),
    ),
    (
        "assemble_scenarios",
        "per_uca",
        ("identify_other_causes", "assemble_scenarios"),
    ),
    (
        "derive_requirements",
        "per_requirement_cluster",
        ("derive_requirements_for_ucas", "assess_requirement_observability"),
    ),
)

FAN_OUTS = {
    "one",
    "per_vulnerability_group",
    "per_span_batch",
    "per_responsibility",
    "per_controller",
    "per_subject_batch",
    "per_control_action",
    "per_class1_seed",
    "per_class2_seed",
    "per_uca",
    "per_requirement_cluster",
}


def test_eighteen_families_by_name():
    assert [f.name for f in FAMILIES] == [
        "define_purpose",
        "identify_vulnerabilities",
        "identify_variables",
        "read_sources",
        "assign_responsibilities",
        "identify_beliefs_and_updates",
        "profile_controllers",
        "assess_loop_conditions",
        "assess_coordination",
        "review_control_structure",
        "judge_control_actions",
        "assess_context_knowledge",
        "explain_uncited_vulnerabilities",
        "explain_controller_causes",
        "explain_information_causes",
        "explain_path_and_process_causes",
        "assemble_scenarios",
        "derive_requirements",
    ]
    assert sum(len(f.actions) for f in FAMILIES) == 45


def test_families_hold_their_actions_and_fan_out_in_order():
    assert [(f.name, f.fan_out, f.actions) for f in FAMILIES] == list(EXPECTED_FAMILIES)


def test_no_action_repeats_across_families():
    actions = [a for f in FAMILIES for a in f.actions]
    assert len(actions) == len(set(actions)) == 45


def test_fan_out_has_eleven_literals_and_each_is_used():
    allowed = set(get_args(Family.model_fields["fan_out"].annotation))
    assert allowed == FAN_OUTS
    assert {f.fan_out for f in FAMILIES} == FAN_OUTS


def test_family_rejects_an_unknown_fan_out():
    with pytest.raises(ValidationError):
        Family(name="fam", fan_out="per_everything", actions=("a_b",))


def test_family_rejects_an_extra_field_and_is_frozen():
    with pytest.raises(ValidationError):
        Family(name="fam", fan_out="one", actions=(), extra=1)
    with pytest.raises(ValidationError):
        FAMILIES[0].name = "other"


# Answer schemas.

NON_ANSWERS = (
    {"kind": "not_applicable", "reason": "r"},
    {"kind": "unknown", "note": "n"},
    {"kind": "not_assessable", "missing_input": "m"},
    {"kind": "missing_context", "needs": "spans"},
)


def test_answer_schema_holds_the_union():
    s = AnswerSchema(content=DummyAnswer)
    for payload in (*NON_ANSWERS, {"kind": "answer", "losses": ["L-1"]}):
        assert s.validate(payload).kind == payload["kind"]
    assert [f.path for f in s.references()] == ["losses[]"]
    spec = make_spec(answer=s)
    assert spec.answer is s


def test_answer_schema_returns_the_typed_member():
    s = AnswerSchema(content=DummyAnswer)
    assert s.validate({"kind": "answer", "losses": ["L-1", "L-2"]}) == DummyAnswer(
        kind="answer", losses=("L-1", "L-2")
    )
    assert s.validate({"kind": "unknown", "note": "n"}) == Unknown(
        kind="unknown", note="n"
    )
    assert isinstance(s.validate(NON_ANSWERS[0]), NotApplicable)
    assert isinstance(s.validate(NON_ANSWERS[2]), NotAssessable)
    assert isinstance(s.validate(NON_ANSWERS[3]), MissingContext)


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "not_assessable"},
        {"kind": "not_applicable"},
        {"kind": "unknown"},
        {"kind": "missing_context"},
        {"kind": "answer"},
        {"kind": "maybe"},
        {"losses": []},
        {"kind": "answer", "losses": [], "extra": 1},
        {"kind": "unknown", "note": "n", "extra": 1},
        {"kind": "unknown", "note": 3},
    ],
)
def test_answer_schema_rejects_malformed_payloads(payload):
    with pytest.raises(ValidationError):
        AnswerSchema(content=DummyAnswer).validate(payload)


def test_non_answer_is_the_three_non_answers():
    assert set(get_args(NonAnswer)) == {NotApplicable, Unknown, NotAssessable}


def test_answer_schema_json_schema_names_the_five_kinds():
    schema = AnswerSchema(content=DummyAnswer).json_schema()
    kinds = set(schema["discriminator"]["mapping"])
    assert kinds == {
        "answer",
        "not_applicable",
        "unknown",
        "not_assessable",
        "missing_context",
    }
    assert len(schema["oneOf"]) == 5


def test_answer_schema_adapter_is_the_union_over_the_content_model():
    adapter = AnswerSchema(content=OtherAnswer).adapter()
    assert adapter.validate_python({"kind": "answer", "spans": ["SP-1"]}) == (
        OtherAnswer(kind="answer", spans=("SP-1",))
    )


def test_answer_schema_content_needs_an_answer_kind():
    class NoKind(Frozen):
        losses: tuple[LossId, ...]

    class WrongKind(Frozen):
        kind: Literal["other"]

    class Plain(BaseModel):
        kind: Literal["answer"]

    with pytest.raises(ValidationError):
        AnswerSchema(content=NoKind)
    with pytest.raises(ValidationError):
        AnswerSchema(content=WrongKind)
    assert AnswerSchema(content=Plain).content is Plain


def test_answer_schema_is_frozen_and_rejects_extras():
    s = AnswerSchema(content=DummyAnswer)
    with pytest.raises(ValidationError):
        s.content = OtherAnswer
    with pytest.raises(ValidationError):
        AnswerSchema(content=DummyAnswer, extra=1)


class HandleAnswer(Frozen):
    kind: Literal["answer"]
    losses: tuple[HandleOr[LossId], ...]
    spans: tuple[SpanId, ...]


def test_handle_or_keeps_the_reference_and_admits_a_handle():
    s = AnswerSchema(content=HandleAnswer)
    assert [f.path for f in s.references()] == ["losses[]", "spans[]"]
    assert [f.namespace for f in reference_fields(HandleAnswer)] == [
        "element",
        "span",
    ]
    answer = s.validate({"kind": "answer", "losses": ["L-1", "n1"], "spans": []})
    assert answer.losses == ("L-1", "n1")


@pytest.mark.parametrize("value", ["n1", "n9", "n10", "n123"])
def test_a_handle_is_n_and_a_positive_number(value):
    assert TypeAdapter(Handle).validate_python(value) == value


@pytest.mark.parametrize("value", ["n", "n0", "n01", "N1", "x1", "n1a", "L-1", ""])
def test_other_strings_are_not_handles(value):
    with pytest.raises(ValidationError):
        TypeAdapter(Handle).validate_python(value)


def test_non_answers_are_frozen_and_reject_extras():
    with pytest.raises(ValidationError):
        Unknown(kind="unknown", note="n", extra=1)
    with pytest.raises(ValidationError):
        NotApplicable(kind="not_applicable", reason="r").reason = "x"


# Subject and delta.


def test_subject_scheduled_into_defaults_to_none():
    s = Subject(key="k", subjects=(), deps=QuestionDeps())
    assert s.scheduled_into is None
    assert s.scope == ""


def test_subject_keeps_its_scheduling_destination():
    s = Subject(
        key="k",
        scope="category=actuators",
        subjects=("E-1",),
        deps=QuestionDeps(),
        scheduled_into="explain_control_path",
    )
    assert s.scheduled_into == "explain_control_path"
    assert s.scope == "category=actuators"
    assert s.subjects == ("E-1",)


def test_subject_requires_subjects_and_deps():
    with pytest.raises(ValidationError):
        Subject(key="k", deps=QuestionDeps())
    with pytest.raises(ValidationError):
        Subject(key="k", subjects=())


def test_candidate_delta_defaults_are_empty():
    d = CandidateDelta()
    assert (d.request_id, d.content_digest, d.base_rev) == ("", "", 0)
    assert d.request is None
    assert d.change == Change()
    for name in ("answers", "new", "claims", "edits", "question_updates"):
        assert getattr(d, name) == ()
    assert d.findings == ()
    assert d.runs == ()
    assert d.new_of(Scope) == ()


def scope_record(id_: str) -> Scope:
    return Scope(
        id=id_,
        purpose="pay invoices",
        properties=(),
        system="assistant",
        inside=(),
        environment=(),
        exclusions=(),
    )


def loss_record(id_: str) -> Loss:
    return Loss(id=id_, statement="funds lost", from_values=(), from_risks=())


def test_new_of_selects_new_records_by_type_in_order():
    d = CandidateDelta(
        new=(
            NewRecord(handle="n1", record=scope_record("n1")),
            NewRecord(handle="n2", record=loss_record("n2")),
            NewRecord(handle="n3", record=scope_record("n3")),
        )
    )
    assert [r.id for r in d.new_of(Scope)] == ["n1", "n3"]
    assert [r.id for r in d.new_of(Loss)] == ["n2"]
    assert [r.id for r in d.new_of(Record)] == ["n1", "n2", "n3"]
    assert d.new_of(Scope) == tuple(scope_record(f"n{i}") for i in (1, 3))


def test_new_record_dumps_the_fields_of_its_record_type():
    d = CandidateDelta(new=(NewRecord(handle="n1", record=scope_record("n1")),))
    assert '"purpose":"pay invoices"' in d.model_dump_json()
    assert d.model_dump_json() == d.model_dump_json()


def test_edit_and_question_update_defaults():
    e = Edit(id="V-1", rev=0, fields=(("condition", '"x"'),))
    assert (e.id, e.rev, e.fields) == ("V-1", 0, (("condition", '"x"'),))
    key = QuestionKey(action="define_scope", subject="s")
    u = QuestionUpdate(key=key, status="open")
    assert u.answer is None
    assert u.reason is None
    assert u.correction is None
    assert u.discharged_by is None
    assert QuestionUpdate(key=key, status="answered", discharged_by="k").discharged_by


def test_candidate_delta_is_frozen_and_rejects_extras():
    with pytest.raises(ValidationError):
        CandidateDelta().base_rev = 1
    with pytest.raises(ValidationError):
        CandidateDelta(extra=1)


# ActionSpec validators.


def test_a_valid_judgement_spec_has_no_choices_hook():
    s = make_spec()
    assert s.choices is None
    assert s.kind == "judgement"


def test_a_spec_rebuilds_equal_from_its_own_fields():
    s = make_spec()
    assert ActionSpec(**{k: getattr(s, k) for k in type(s).model_fields}) == s


def test_the_choices_hook_is_kept():
    def hook(snap, subject):
        return (("binding", ("none_bound", "unknown")),)

    assert make_spec(choices=hook).choices is hook


def test_spec_fields_are_the_documented_set():
    assert set(ActionSpec.model_fields) == {
        "name",
        "title",
        "renamed_from",
        "step",
        "family",
        "kind",
        "label",
        "sources",
        "substitutions",
        "procedure",
        "enumerate",
        "view",
        "concepts",
        "allowed_extensions",
        "question",
        "answer",
        "consequence",
        "creates",
        "revises",
        "requires",
        "gates",
        "stop_when",
        "choices",
        "dedupes",
        "locate",
        "not_applicable",
    }


@pytest.mark.parametrize("missing", ["family", "view", "question", "answer"])
def test_a_judgement_spec_needs_family_view_question_and_answer(missing):
    with pytest.raises(ValidationError) as caught:
        make_spec(**{missing: None})
    (error,) = caught.value.errors()
    assert f"a judgement action needs {missing}" in error["msg"]


def test_a_judgement_spec_names_every_missing_field():
    with pytest.raises(ValidationError) as caught:
        make_spec(family=None, answer=None)
    assert "needs family, answer" in caught.value.errors()[0]["msg"]


@pytest.mark.parametrize(
    "given",
    [
        {"family": "define_purpose"},
        {"view": "purpose"},
        {"question": TEMPLATE},
        {"answer": AnswerSchema(content=DummyAnswer)},
    ],
)
def test_a_deterministic_spec_has_none_of_them(given):
    with pytest.raises(ValidationError) as caught:
        make_deterministic(**given)
    (error,) = caught.value.errors()
    assert f"a deterministic action has no {next(iter(given))}" in error["msg"]


def test_a_deterministic_spec_names_every_field_it_sets():
    with pytest.raises(ValidationError) as caught:
        make_deterministic(family="define_purpose", question=TEMPLATE)
    assert "has no family, question" in caught.value.errors()[0]["msg"]


def test_a_deterministic_spec_with_none_of_them_is_valid():
    s = make_deterministic()
    assert (s.family, s.view, s.question, s.answer) == (None, None, None, None)


def test_deterministic_specs_enumerate_too():
    with pytest.raises(ValidationError):
        make_spec(
            kind="deterministic",
            enumerate=None,
            family=None,
            view=None,
            question=None,
            answer=None,
        )


def test_every_spec_needs_a_callable_enumerator_and_consequence():
    with pytest.raises(ValidationError):
        make_spec(enumerate=None)
    with pytest.raises(ValidationError):
        make_spec(enumerate="not callable")
    with pytest.raises(ValidationError):
        make_spec(consequence=None)


def test_a_spec_needs_at_least_one_procedure_step():
    with pytest.raises(ValidationError):
        make_spec(procedure=())
    assert make_spec(procedure=("Do it.",)).procedure == ("Do it.",)


@pytest.mark.parametrize("label", ["transcription", "operationalisation"])
def test_a_sourced_label_needs_sources(label):
    with pytest.raises(ValidationError) as caught:
        make_spec(label=label, sources=())
    (error,) = caught.value.errors()
    assert f"label {label} needs at least one source" in error["msg"]
    assert make_spec(label=label).sources


def test_an_ours_spec_needs_no_sources_and_may_have_some():
    assert make_spec(label="ours", sources=()).sources == ()
    assert make_spec(label="ours").sources


def test_label_kind_and_step_are_closed_vocabularies():
    with pytest.raises(ValidationError):
        make_spec(label="invented")
    with pytest.raises(ValidationError):
        make_spec(kind="hybrid")
    with pytest.raises(ValidationError):
        make_spec(step="define_everything")
    assert make_spec(step="all").step == "all"


def test_spec_is_frozen_and_rejects_extras():
    with pytest.raises(ValidationError):
        make_spec().title = "other"
    with pytest.raises(ValidationError):
        make_spec(extra=1)


def test_a_citation_names_a_source_and_a_locator():
    c = Citation(source="STPA Handbook", locator="p. 27")
    assert (c.source, c.locator) == ("STPA Handbook", "p. 27")


def name_of_length(lengths: tuple[int, ...]) -> str:
    return "_".join("a" * n for n in lengths)


@pytest.mark.parametrize(
    "name",
    [
        "define_scope",
        "assess_belief_updates",
        "explain_information_causes_now",
        name_of_length((10, 10, 10, 7)),
        name_of_length((19, 20)),
    ],
)
def test_valid_names_are_accepted(name):
    assert len(name) <= 40
    assert make_spec(name=name).name == name


@pytest.mark.parametrize(
    "name",
    [
        "scope",
        "define_the_full_system_scope",
        "Define_scope",
        "define_Scope",
        "define-scope",
        "define_scope2",
        "_define_scope",
        "define_scope_",
        "define__scope",
        "define_scope\n",
        "",
        "assess_the_very_long_action_name_here",
        "assess_extraordinarily_comprehensive_responsibilities",
        name_of_length((10, 10, 10, 8)),
        name_of_length((20, 20)),
    ],
)
def test_malformed_names_are_rejected(name):
    with pytest.raises(ValidationError):
        make_spec(name=name)


def test_long_names_are_rejected():
    with pytest.raises(ValidationError):
        make_spec(name="assess_the_very_long_action_name_here")


# spec_digest.


def hex64(value: str) -> bool:
    return len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def write_template(root: Path, text: bytes, path: str = TEMPLATE) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text)


@pytest.fixture
def package_root(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "pkg"
    root.mkdir()
    monkeypatch.setattr(spec_module, "PACKAGE_DIR", root)
    return root


def test_the_package_dir_is_the_installed_package():
    assert PACKAGE_DIR.name == "asago_stpa"
    assert (PACKAGE_DIR / "method" / "spec.py").is_file()
    assert PACKAGE_DIR.is_absolute()


def test_digest_is_sixty_four_hex_characters_and_stable():
    d = spec_digest(make_spec())
    assert hex64(d)
    assert spec_digest(make_spec()) == d
    assert hex64(spec_digest(make_deterministic()))


def test_digest_ignores_callables_and_the_choices_hook(package_root):
    base = make_spec()
    changed = base.model_copy(
        update={
            "enumerate": lambda snap: (),
            "consequence": lambda *args: CandidateDelta(),
            "choices": lambda snap, subj: (("x", ("y",)),),
        }
    )
    assert spec_digest(changed) == spec_digest(base)
    with_hook = make_spec(choices=lambda snap, subj: (("a", ("b",)),))
    assert spec_digest(with_hook) == spec_digest(base)


CHANGES = {
    "name": "define_other",
    "title": "Another title",
    "renamed_from": ("old_name",),
    "step": "identify_ucas",
    "family": "other_family",
    "kind": "deterministic",
    "label": "ours",
    "sources": (Citation(source="STPA Handbook", locator="chapter 3"),),
    "substitutions": ("Uses a fixed form.",),
    "procedure": ("Read the use case.", "State the purpose.", "Check it."),
    "view": "other_view",
    "concepts": ("scope", "purpose"),
    "allowed_extensions": ("spans",),
    "not_applicable": True,
    "question": "prompts/templates/questions/other.j2",
    "answer": AnswerSchema(content=OtherAnswer),
    "creates": ("Scope", "Loss"),
    "revises": ("Scope",),
    "requires": ("define_scope",),
    "gates": ("check_things",),
    "stop_when": "Nothing is left.",
}


@pytest.mark.parametrize("field", DIGEST_FIELDS + ("answer",))
def test_digest_follows_every_data_field(field, package_root):
    base = make_spec()
    changed = base.model_copy(update={field: CHANGES[field]})
    assert spec_digest(changed) != spec_digest(base)


def test_digest_fields_and_the_other_fields_cover_the_spec():
    # The callables never enter the digest; the answer enters as its schema; the
    # flag says how the engine treats a repeated reply, not what is asked.
    other = {"enumerate", "locate", "consequence", "choices", "answer", "dedupes"}
    assert set(ActionSpec.model_fields) == set(DIGEST_FIELDS) | other
    assert not set(DIGEST_FIELDS) & other


def test_digest_follows_the_title_and_the_procedure():
    base = make_spec()
    assert spec_digest(base.model_copy(update={"title": "x"})) != spec_digest(base)
    longer = base.model_copy(update={"procedure": (*base.procedure, "Check it.")})
    assert spec_digest(longer) != spec_digest(base)


def test_digest_follows_the_answer_schema_content():
    a = make_spec(answer=AnswerSchema(content=DummyAnswer))
    b = make_spec(answer=AnswerSchema(content=OtherAnswer))
    assert spec_digest(a) != spec_digest(b)
    assert spec_digest(a) == spec_digest(make_spec(answer=a.answer))


def test_digest_follows_the_template_bytes(package_root):
    spec = make_spec()
    d0 = spec_digest(spec)
    write_template(package_root, b"A")
    d1 = spec_digest(spec)
    write_template(package_root, b"B")
    d2 = spec_digest(spec)
    write_template(package_root, b"A")
    assert spec_digest(spec) == d1
    assert len({d0, d1, d2}) == 3


def test_an_absent_template_hashes_the_path_string(package_root):
    a = make_spec(question="prompts/templates/questions/one.j2")
    b = make_spec(question="prompts/templates/questions/two.j2")
    assert spec_digest(a) != spec_digest(b)
    assert spec_digest(a) == spec_digest(a)


def test_an_absent_template_digest_does_not_depend_on_the_package_path(
    tmp_path, monkeypatch
):
    digests = []
    for name in ("first-copy", "second-copy-elsewhere"):
        root = tmp_path / name / "src" / "asago_stpa"
        root.mkdir(parents=True)
        monkeypatch.setattr(spec_module, "PACKAGE_DIR", root)
        digests.append(spec_digest(make_spec()))
    assert digests[0] == digests[1]


def test_a_present_template_digest_does_not_depend_on_the_package_path(
    tmp_path, monkeypatch
):
    digests = []
    for name in ("first-copy", "second-copy-elsewhere"):
        root = tmp_path / name
        write_template(root, b"same bytes")
        monkeypatch.setattr(spec_module, "PACKAGE_DIR", root)
        digests.append(spec_digest(make_spec()))
    assert digests[0] == digests[1]


def test_the_template_resolves_against_the_package_not_the_working_directory(
    package_root, tmp_path, monkeypatch
):
    elsewhere = tmp_path / "cwd"
    write_template(elsewhere, b"working directory copy")
    monkeypatch.chdir(elsewhere)
    d = spec_digest(make_spec())
    write_template(elsewhere, b"changed working directory copy")
    assert spec_digest(make_spec()) == d


def test_a_template_outside_the_package_is_never_read(package_root, tmp_path):
    outside = tmp_path / "outside.j2"
    outside.write_bytes(b"A")
    for question in (str(outside), "../outside.j2"):
        spec = make_spec(question=question)
        d = spec_digest(spec)
        outside.write_bytes(b"B")
        assert spec_digest(spec) == d
        outside.write_bytes(b"A")


def test_a_deterministic_spec_hashes_no_template(package_root):
    spec = make_deterministic()
    d = spec_digest(spec)
    write_template(package_root, b"A")
    assert spec_digest(spec) == d


def test_a_directory_at_the_template_path_hashes_the_path_string(package_root):
    spec = make_spec()
    d0 = spec_digest(spec)
    (package_root / TEMPLATE).mkdir(parents=True)
    assert spec_digest(spec) == d0


DIGEST_SCRIPT = """
from asago_stpa.delta import CandidateDelta
from asago_stpa.method.spec import ActionSpec, spec_digest
spec = ActionSpec(
    **{fields!r},
    enumerate=lambda snap: (),
    consequence=lambda snap, subject: CandidateDelta(),
)
print(spec_digest(spec))
"""

PLAIN_FIELDS = {
    "name": "check_things",
    "title": "Check the things",
    "renamed_from": (),
    "step": "all",
    "family": None,
    "kind": "deterministic",
    "label": "ours",
    "sources": (),
    "substitutions": (),
    "procedure": ("Check.",),
    "view": None,
    "concepts": (),
    "allowed_extensions": (),
    "question": None,
    "answer": None,
    "creates": (),
    "revises": (),
    "requires": (),
    "gates": (),
    "stop_when": "Nothing is new.",
}


def test_the_digest_is_the_same_in_separate_processes():
    script = DIGEST_SCRIPT.format(fields=PLAIN_FIELDS)
    printed = set()
    for seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        run = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        printed.add(run.stdout.strip())
    local = make_spec(**PLAIN_FIELDS, consequence=deterministic_consequence)
    assert printed == {spec_digest(local)}


# Registry.


def test_the_registry_holds_the_step_tuples_in_method_order():
    steps = (
        DEFINE_PURPOSE_SPECS,
        STRUCTURE_BUILD_SPECS,
        STRUCTURE_CHECK_SPECS,
        STRUCTURE_BELIEF_SPECS,
        STRUCTURE_ASSESS_SPECS,
        IDENTIFY_UCAS_SPECS,
        LOSS_SCENARIO_SPECS,
        REQUIREMENT_SPECS,
        (CLAIM_CONFLICT_SPEC,),
    )
    assert ACTION_SPECS == tuple(spec for step in steps for spec in step)
    names = [spec.name for spec in ACTION_SPECS]
    assert len(names) == len(set(names))


def test_by_name_rejects_an_unknown_name():
    with pytest.raises(KeyError, match="no_such_action"):
        by_name("no_such_action")


def test_find_spec_resolves_a_name_and_its_old_names():
    spec = make_spec(renamed_from=("old_scope", "older_scope"))
    other = make_spec(name="identify_stakeholders")
    specs = (spec, other)
    assert find_spec(specs, "define_scope") is spec
    assert find_spec(specs, "old_scope") is spec
    assert find_spec(specs, "older_scope") is spec
    assert find_spec(specs, "identify_stakeholders") is other


def test_find_spec_prefers_a_current_name_over_an_old_one():
    reused = make_spec(name="identify_stakeholders", renamed_from=("define_scope",))
    current = make_spec()
    assert find_spec((reused, current), "define_scope") is current
    assert find_spec((current, reused), "define_scope") is current


def test_find_spec_rejects_a_name_nobody_holds():
    with pytest.raises(KeyError, match="no_such_action"):
        find_spec((make_spec(),), "no_such_action")


def test_by_name_reads_the_registry(monkeypatch):
    spec = make_spec(renamed_from=("old_scope",))
    monkeypatch.setattr(registry, "ACTION_SPECS", (spec,))
    assert by_name("define_scope") is spec
    assert by_name("old_scope") is spec


def test_method_digest_is_stable_and_hex():
    d = method_digest()
    assert hex64(d)
    assert method_digest() == d


def test_digest_of_follows_the_specs_their_order_and_the_families():
    a = make_spec()
    b = make_spec(name="identify_stakeholders")
    base = digest_of((a, b), FAMILIES)
    assert digest_of((a, b), FAMILIES) == base
    assert digest_of((b, a), FAMILIES) != base
    assert digest_of((a,), FAMILIES) != base
    assert digest_of((a, b.model_copy(update={"title": "x"})), FAMILIES) != base
    assert digest_of((a, b), FAMILIES[:-1]) != base
    assert digest_of((), ()) != digest_of((a,), ())


def test_method_digest_follows_the_registry_and_the_families():
    assert method_digest() == digest_of(ACTION_SPECS, FAMILIES)
