"""Tests for the first seven control-structure actions: sources to variable
allocation."""

import json
import re
from collections import Counter

import pytest
from manifest import ACTION_MANIFEST, cases_for
from method_helpers import (
    apply_edits,
    apply_one,
    consequence_of,
    restated,
    settle,
    settle_deterministic_for_tests,
)
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES
from pydantic import ValidationError
from structure_inputs import catalog_of

from asago_stpa.core import apply
from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.inputs.spans import segment
from asago_stpa.inputs.tools import load_catalog, seed_from_tool_schemas, tool_elements
from asago_stpa.method.common import ANSWER_REF, RUN_REF
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.method.structure_sources import (
    STRUCTURE_BUILD_SPECS,
    STRUCTURE_SOURCE_SPECS,
)
from asago_stpa.model.base import EvidenceRef, ProvenanceRef, QuestionDeps
from asago_stpa.model.inputs import ToolCatalog, ToolElement
from asago_stpa.model.ledger import Answer, Question, QuestionKey
from asago_stpa.model.snapshot import (
    Snapshot,
    with_added,
    with_recited,
    with_replaced,
)
from asago_stpa.model.structure import (
    ControlAction,
    Entity,
    Responsibility,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
)

NAMES = (
    "segment_sources",
    "classify_source_spans",
    "seed_from_tool_schemas",
    "assign_responsibilities",
    "identify_responsibility_constraints",
    "identify_control_actions",
    "allocate_variables",
)
SPECS = tuple(s for s in STRUCTURE_SOURCE_SPECS if s.name in NAMES)
EXPECTED_KINDS = {"judgement": 5, "deterministic": 2}
EXPECTED_LABELS = {"transcription": 3, "operationalisation": 2, "ours": 2}
OLD_CODES = {name: f"C{code}" for code, name in enumerate(NAMES, 1)}
JUDGEMENT = tuple(s for s in SPECS if s.kind == "judgement")
DETERMINISTIC = tuple(s for s in SPECS if s.kind == "deterministic")
CASES = {case.name: case for case in cases_for(SPECS)}

HANDBOOK = "STPA Handbook"
FLEMING = "Fleming thesis"
POH = "Poh thesis"
THESIS = "Thomas thesis"
STEP = "model_control_structure"
FAMILY = "assign_responsibilities"

# The family, the extensions and the gates of each judgement action.
SHAPE = {
    "classify_source_spans": ("read_sources", (), ()),
    "assign_responsibilities": (FAMILY, ("spans",), ()),
    "identify_responsibility_constraints": (FAMILY, ("spans",), ()),
    "identify_control_actions": (FAMILY, ("spans",), ()),
    "allocate_variables": (FAMILY, ("spans",), ()),
}
CITED = {
    "segment_sources": [],
    "classify_source_spans": [
        (FLEMING, "section 3.2, Table 6"),
        (FLEMING, "p. 60, behaviour of each role"),
    ],
    "seed_from_tool_schemas": [],
    "assign_responsibilities": [(HANDBOOK, "pp. 27-28, responsibilities")],
    "identify_responsibility_constraints": [(POH, "section 3.3.2")],
    "identify_control_actions": [(HANDBOOK, "p. 28, control actions")],
    "allocate_variables": [
        (THESIS, "section 3.2"),
        (HANDBOOK, "p. 28, zooming in"),
    ],
}
SUBSTITUTED = {"identify_responsibility_constraints", "allocate_variables"}
REQUIRES = {
    "segment_sources": (),
    "classify_source_spans": ("segment_sources",),
    "seed_from_tool_schemas": (),
    "assign_responsibilities": (
        "derive_system_constraints",
        "identify_system_functions",
        "classify_source_spans",
        "seed_from_tool_schemas",
    ),
    "identify_responsibility_constraints": ("assign_responsibilities",),
    "identify_control_actions": ("assign_responsibilities", "seed_from_tool_schemas"),
    "allocate_variables": ("decompose_variables", "assign_responsibilities"),
}
FIXTURES = {
    "segment_sources": "pay_snapshot_unsegmented",
    "classify_source_spans": "pay_snapshot_start",
    "seed_from_tool_schemas": "pay_snapshot_tools",
    "assign_responsibilities": "pay_snapshot_candidates",
    "identify_responsibility_constraints": "pay_snapshot_responsibilities",
    "identify_control_actions": "pay_snapshot_with_seeds",
    "allocate_variables": "pay_snapshot_allocation",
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


def source_pairs(snap: Snapshot):
    documents = (snap.input.use_case, *snap.input.supporting_sources)
    return tuple((d.id, d.digest) for d in documents)


def collection_names(subject: Subject) -> list[str]:
    return [name for name, _ in subject.deps.collections]


def collection_of(subject: Subject, name: str) -> str:
    return dict(subject.deps.collections)[name]


def with_catalog(snap: Snapshot, catalog: ToolCatalog | None) -> Snapshot:
    return snap.model_copy(
        update={"input": snap.input.model_copy(update={"tools": catalog})}
    )


def spans_of(snap: Snapshot) -> list[tuple]:
    return [(s.id, s.document, s.start, s.end, s.text) for s in snap.spans]


def span_ref(span_id: str) -> EvidenceRef:
    return EvidenceRef(kind="span", ref=span_id)


def read_of(item_id: str, rev: int = 0) -> ProvenanceRef:
    return ProvenanceRef(kind="record", ref=item_id, rev=rev)


def bump(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    """`snap` with the record `item_id` replaced by its next revision."""
    current = next(
        r
        for table in (
            snap.system_constraints,
            snap.responsibilities,
            snap.control_actions,
            snap.entities,
            snap.variables,
        )
        for r in table
        if r.id == item_id
    )
    revised = {"rev": current.rev + 1, **(changes or restated(current))}
    return with_replaced(snap, current.model_copy(update=revised))


def confirm_answer(tool: str, **item) -> dict:
    """A reply whose one action confirms the candidate seeded from `tool`."""
    action = {
        "handle": "n1",
        "label": "send_email",
        "temporality": "discrete",
        "is_stop_command": False,
        "confirms": tool,
        "spans": ["SP-2"],
        **item,
    }
    return {"kind": "answer", "actions": [action]}


def new_action_answer(*items: dict) -> dict:
    return {"kind": "answer", "actions": list(items)}


def action_item(handle: str, label: str, **fields) -> dict:
    return {
        "handle": handle,
        "label": label,
        "temporality": "discrete",
        "is_stop_command": False,
        "confirms": None,
        "spans": [],
        **fields,
    }


# The method counts, ownership and manifest.


def test_specs_match_method_counts():
    assert [s.name for s in SPECS] == list(NAMES)
    assert [s.name for s in STRUCTURE_SOURCE_SPECS[: len(NAMES)]] == list(NAMES)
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
    first = len(DEFINE_PURPOSE_SPECS)
    assert rows[first : first + len(NAMES)] == list(NAMES)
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
def test_the_deterministic_specs_have_no_model_fields(spec):
    assert (spec.family, spec.view, spec.question, spec.answer) == (
        None,
        None,
        None,
        None,
    )
    assert (spec.concepts, spec.allowed_extensions, spec.gates) == ((), (), ())
    assert spec.label == "ours" and spec.sources == ()
    assert spec.revises == ()


def test_every_gate_is_a_deterministic_action():
    for spec in SPECS:
        assert all(named(gate).kind == "deterministic" for gate in spec.gates)


def test_cited_specs_name_a_published_source():
    for spec in SPECS:
        assert [(c.source, c.locator) for c in spec.sources] == CITED[spec.name]
        assert (spec.label == "ours") == (not spec.sources)


def test_the_transcriptions_cite_the_literature_they_transcribe():
    labels = {s.name: s.label for s in SPECS}
    assert [n for n, label in labels.items() if label == "transcription"] == [
        "classify_source_spans",
        "assign_responsibilities",
        "identify_control_actions",
    ]
    assert {c.source for c in named("classify_source_spans").sources} == {FLEMING}
    for name in ("assign_responsibilities", "identify_control_actions"):
        assert {c.source for c in named(name).sources} == {HANDBOOK}


def test_only_the_operationalisations_state_a_substitution():
    assert {s.name for s in SPECS if s.substitutions} == SUBSTITUTED
    assert all(s.label == "operationalisation" for s in SPECS if s.name in SUBSTITUTED)


def test_requires_name_earlier_actions_in_method_order():
    order = [s.name for s in ACTION_SPECS]
    for spec in SPECS:
        earlier = order[: order.index(spec.name)]
        assert set(spec.requires) <= set(earlier)
        assert spec.requires == REQUIRES[spec.name]


def test_the_specs_follow_define_purpose_in_the_registry():
    through = len(DEFINE_PURPOSE_SPECS) + len(STRUCTURE_BUILD_SPECS)
    assert tuple(ACTION_SPECS[:through]) == (
        *DEFINE_PURPOSE_SPECS,
        *STRUCTURE_BUILD_SPECS,
    )
    first = len(DEFINE_PURPOSE_SPECS)
    assert tuple(ACTION_SPECS[first : first + len(SPECS)]) == SPECS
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
        "classify_source_spans": set(),
        "assign_responsibilities": {
            "responsibilities[].traces_to[]",
            "responsibilities[].serves[]",
            "responsibilities[].holders[].entity",
        },
        "identify_responsibility_constraints": {"constraints[].spans[]"},
        "identify_control_actions": {"actions[].confirms", "actions[].spans[]"},
        "allocate_variables": {"subject"},
    }
    assert paths == expected[spec.name]


def test_a_tag_names_an_entity_the_reply_declares():
    answer = named("classify_source_spans").answer
    sample = sample_of("classify_source_spans")
    stray = {**sample, "tags": [{**sample["tags"][0], "entity": "n9"}]}
    with pytest.raises(ValidationError, match="declare"):
        answer.validate(stray)
    twice = {**sample, "entities": [sample["entities"][0]] * 2}
    with pytest.raises(ValidationError, match="twice"):
        answer.validate(twice)
    unknown = {**sample, "tags": [{**sample["tags"][0], "role": "mediator"}]}
    with pytest.raises(ValidationError):
        answer.validate(unknown)


def test_a_tag_may_name_an_entity_more_than_once():
    answer = named("classify_source_spans").answer
    sample = sample_of("classify_source_spans")
    tags = [sample["tags"][0], {**sample["tags"][0], "role": "actuator"}]
    assert len(answer.validate({**sample, "tags": tags}).tags) == 2


def test_the_assignment_declares_each_handle_once():
    answer = named("assign_responsibilities").answer
    sample = sample_of("assign_responsibilities")
    entity = sample["entities"][0]
    clash = {**sample, "entities": [entity, {**entity, "name": "auditor"}]}
    with pytest.raises(ValidationError, match="entity handle n3 is declared twice"):
        answer.validate(clash)
    first = sample["responsibilities"][0]
    twice = {**sample, "responsibilities": [first, first]}
    with pytest.raises(ValidationError, match="responsibility handle n1 is declared"):
        answer.validate(twice)


def test_a_holder_names_a_held_entity_or_a_declared_one():
    answer = named("assign_responsibilities").answer
    sample = sample_of("assign_responsibilities")
    first, second = sample["responsibilities"]
    for stray in ("n9", "n1"):
        holders = [{"entity": stray, "share": "sole"}]
        payload = {
            **sample,
            "responsibilities": [{**first, "holders": holders}, second],
        }
        with pytest.raises(ValidationError, match="declare"):
            answer.validate(payload)
    unknown = [{"entity": "E-1", "share": "owner"}]
    with pytest.raises(ValidationError):
        answer.validate(
            {**sample, "responsibilities": [{**first, "holders": unknown}, second]}
        )


def test_a_responsibility_may_have_no_holder():
    answer = named("assign_responsibilities").answer
    sample = sample_of("assign_responsibilities")
    first, second = sample["responsibilities"]
    orphan = {**sample, "responsibilities": [{**first, "holders": []}, second]}
    assert answer.validate(orphan).responsibilities[0].holders == ()


def test_the_actions_declare_each_handle_once():
    answer = named("identify_control_actions").answer
    twice = new_action_answer(action_item("n1", "a"), action_item("n1", "b"))
    with pytest.raises(ValidationError, match="twice"):
        answer.validate(twice)
    with pytest.raises(ValidationError):
        answer.validate(new_action_answer(action_item("n1", "a", temporality="hourly")))


def test_a_variable_goes_to_an_entity_or_stays_at_system_level():
    answer = named("allocate_variables").answer
    assert answer.validate({"kind": "answer", "subject": "system"}).subject == "system"
    assert answer.validate({"kind": "answer", "subject": "E-4"}).subject == "E-4"


# Enumerators.


def test_segmentation_asks_once_per_source_document(pay_snapshot_unsegmented):
    snap = pay_snapshot_unsegmented
    subjects = subjects_of("segment_sources", snap)
    documents = (snap.input.use_case, *snap.input.supporting_sources)
    assert [s.key for s in subjects] == [d.id for d in documents]
    assert [s.key for s in subjects] == ["doc-use-case", "doc-procedures"]
    assert [s.subjects for s in subjects] == [(d.id,) for d in documents]
    assert {s.scope for s in subjects} == {""}
    for subject, document in zip(subjects, documents, strict=True):
        assert subject.deps == QuestionDeps(sources=((document.id, document.digest),))


def test_segmentation_reopens_only_the_document_that_changed(pay_snapshot_unsegmented):
    snap = pay_snapshot_unsegmented
    (note,) = snap.input.supporting_sources
    edited = note.model_copy(update={"text": note.text + " One more sentence."})
    changed = snap.model_copy(
        update={
            "input": snap.input.model_copy(update={"supporting_sources": (edited,)})
        }
    )
    before = subjects_of("segment_sources", snap)
    after = subjects_of("segment_sources", changed)
    assert after[0].deps == before[0].deps
    assert after[1].deps != before[1].deps


def test_classification_waits_for_spans(pay_snapshot_unsegmented):
    assert subjects_of("classify_source_spans", pay_snapshot_unsegmented) == ()


def test_classification_asks_per_span(pay_snapshot_start):
    snap = pay_snapshot_start
    subjects = subjects_of("classify_source_spans", snap)
    assert [s.key for s in subjects] == [span.id for span in snap.spans]
    assert [s.subjects for s in subjects] == [(span.id,) for span in snap.spans]
    assert {s.scope for s in subjects} == {""}
    assert subjects[0].deps == QuestionDeps(
        records=(("SP-1", 0),), sources=source_pairs(snap)
    )
    assert subjects[-1].deps.records == ((snap.spans[-1].id, 0),)


def test_classification_reads_the_latest_scope(pay_snapshot_scope):
    snap = pay_snapshot_scope
    subjects = subjects_of("classify_source_spans", snap)
    assert {s.deps.records[1:] for s in subjects} == {(("SCO-1", 0),)}
    later = snap.scopes[0].model_copy(update={"id": "SCO-2", "rev": 3})
    newest = subjects_of("classify_source_spans", with_added(snap, later))
    assert {s.deps.records[1:] for s in newest} == {(("SCO-2", 3),)}


def test_seeding_waits_for_a_catalog(pay_snapshot_start):
    assert pay_snapshot_start.input.tools is None
    assert subjects_of("seed_from_tool_schemas", pay_snapshot_start) == ()


@pytest.mark.parametrize("completeness", ["complete", "partial"])
def test_seeding_skips_an_empty_catalog(pay_snapshot_start, completeness):
    empty = load_catalog({"tools": []}, completeness)
    snap = with_catalog(pay_snapshot_start, empty)
    assert subjects_of("seed_from_tool_schemas", snap) == ()


def test_seeding_asks_once_per_tool_in_catalog_order(pay_snapshot_tools):
    snap = pay_snapshot_tools
    subjects = subjects_of("seed_from_tool_schemas", snap)
    assert [s.key for s in subjects] == ["TL-1", "TL-2", "TL-3"]
    assert [s.subjects for s in subjects] == [("TL-1",), ("TL-2",), ("TL-3",)]
    assert {s.scope for s in subjects} == {""}
    assert {s.deps.records for s in subjects} == {()}
    assert {s.deps.sources for s in subjects} == {source_pairs(snap)}
    assert {tuple(collection_names(s)) for s in subjects} == {("tool",)}
    assert len({collection_of(s, "tool") for s in subjects}) == 3


def test_seeding_reopens_only_the_tool_that_changed(pay_snapshot_tools, pay_catalog):
    reread = list(pay_catalog.tools)
    reread[1] = reread[1].model_copy(update={"description": "Reads the mailbox."})
    changed = pay_catalog.model_copy(update={"tools": tuple(reread)})
    before = subjects_of("seed_from_tool_schemas", pay_snapshot_tools)
    after = subjects_of(
        "seed_from_tool_schemas", with_catalog(pay_snapshot_tools, changed)
    )
    assert [a.deps == b.deps for a, b in zip(after, before, strict=True)] == [
        True,
        False,
        True,
    ]


def test_assignment_waits_for_a_constraint(pay_snapshot_vulns):
    assert subjects_of("assign_responsibilities", pay_snapshot_vulns) == ()


def test_assignment_asks_per_system_constraint(pay_snapshot_candidates):
    snap = pay_snapshot_candidates
    subjects = subjects_of("assign_responsibilities", snap)
    assert [s.key for s in subjects] == ["SC-1a", "SC-1b", "SC-5a", "SC-5b"]
    assert [s.subjects for s in subjects] == [(s.key,) for s in subjects]
    assert {s.scope for s in subjects} == {""}
    assert subjects[0].deps.records == (("SC-1a", 0), ("SC-1b", 0))
    assert subjects[2].deps.records == (("SC-5a", 0), ("SC-5b", 0))
    assert subjects[0].deps.sources == source_pairs(snap)
    assert collection_names(subjects[0]) == [
        "system_functions",
        "entities",
        "tool_elements",
    ]


def test_assignment_reopens_when_the_functions_or_entities_change(
    pay_snapshot_constraints, pay_snapshot_functions, pay_snapshot_candidates
):
    bare, with_function, with_entities = (
        pick("assign_responsibilities", snap, "SC-1a")
        for snap in (
            pay_snapshot_constraints,
            pay_snapshot_functions,
            pay_snapshot_candidates,
        )
    )
    assert collection_of(with_function, "system_functions") != collection_of(
        bare, "system_functions"
    )
    assert collection_of(with_function, "entities") == collection_of(bare, "entities")
    assert collection_of(with_entities, "entities") != collection_of(
        with_function, "entities"
    )
    assert collection_of(with_entities, "system_functions") == collection_of(
        with_function, "system_functions"
    )


def test_assignment_reopens_when_the_tool_elements_change(
    pay_snapshot_responsibilities, pay_snapshot_with_seeds
):
    before = pick("assign_responsibilities", pay_snapshot_responsibilities, "SC-1a")
    after = pick("assign_responsibilities", pay_snapshot_with_seeds, "SC-1a")
    assert collection_of(after, "tool_elements") != collection_of(
        before, "tool_elements"
    )


def test_assignment_reopens_only_the_revised_constraint(pay_snapshot_candidates):
    snap = bump(pay_snapshot_candidates, "SC-1a")
    before = subjects_of("assign_responsibilities", pay_snapshot_candidates)
    after = subjects_of("assign_responsibilities", snap)
    assert after[0].deps.records == (("SC-1a", 1), ("SC-1b", 0))
    assert [a.deps == b.deps for a, b in zip(after, before, strict=True)] == [
        False,
        False,
        True,
        True,
    ]


def test_responsibility_constraints_wait_for_a_responsibility(pay_snapshot_candidates):
    assert (
        subjects_of("identify_responsibility_constraints", pay_snapshot_candidates)
        == ()
    )


def test_responsibility_constraints_ask_per_responsibility(
    pay_snapshot_responsibilities,
):
    snap = pay_snapshot_responsibilities
    subjects = subjects_of("identify_responsibility_constraints", snap)
    assert [s.key for s in subjects] == ["R-1", "R-2"]
    assert [s.subjects for s in subjects] == [("R-1",), ("R-2",)]
    assert {s.scope for s in subjects} == {""}
    assert subjects[0].deps == QuestionDeps(
        records=(("R-1", 0),), sources=source_pairs(snap)
    )


def test_responsibility_constraints_read_the_constraints_the_responsibility_traces_to(
    pay_snapshot_responsibilities,
):
    snap = pay_snapshot_responsibilities
    traced = snap.responsibilities[1].model_copy(update={"traces_to": ("SC-1a",)})
    snap = snap.model_copy(
        update={"responsibilities": (snap.responsibilities[0], traced)}
    )
    second = subjects_of("identify_responsibility_constraints", snap)[1]
    assert second.deps.records == (("R-2", 0), ("SC-1a", 0))
    assert second.deps.collections == ()


def test_responsibility_constraints_reopen_for_the_revised_responsibility(
    pay_snapshot_responsibilities,
):
    snap = bump(pay_snapshot_responsibilities, "R-2")
    before = subjects_of("identify_responsibility_constraints", snap)
    after = subjects_of(
        "identify_responsibility_constraints", pay_snapshot_responsibilities
    )
    assert before[0].deps == after[0].deps
    assert before[1].deps.records == (("R-2", 1),)


def test_actions_wait_for_a_responsibility(pay_snapshot_candidates):
    assert subjects_of("identify_control_actions", pay_snapshot_candidates) == ()


def test_actions_ask_per_responsibility_and_read_what_their_view_shows_of_it(
    pay_snapshot_responsibilities, pay_snapshot_with_seeds
):
    snap = pay_snapshot_with_seeds
    subjects = subjects_of("identify_control_actions", snap)
    assert [s.key for s in subjects] == ["R-1", "R-2"]
    assert [s.subjects for s in subjects] == [("R-1",), ("R-2",)]
    assert subjects[0].deps.records[0] == ("R-1", 0)
    assert subjects[0].deps.sources == source_pairs(snap)
    assert collection_names(subjects[0]) == ["allocations", "tool_elements"]
    bare = subjects_of("identify_control_actions", pay_snapshot_responsibilities)
    assert collection_of(bare[0], "tool_elements") != collection_of(
        subjects[0], "tool_elements"
    )


def test_actions_read_the_holder_of_the_responsibility(pay_snapshot_with_seeds):
    holder = pay_snapshot_with_seeds.entities[0].id
    allocation = ResponsibilityAllocation(
        id="RAL-1", responsibility="R-1", holder=holder, share="sole", basis="inference"
    )
    snap = pay_snapshot_with_seeds.model_copy(update={"allocations": (allocation,)})
    first = subjects_of("identify_control_actions", snap)[0]
    assert (holder, pay_snapshot_with_seeds.entities[0].rev) in first.deps.records
    after = subjects_of("identify_control_actions", bump(snap, holder))[0]
    assert after.deps != first.deps
    other = subjects_of("identify_control_actions", snap)[1]
    assert holder not in {item for item, _ in other.deps.records}


def test_actions_stay_as_they_are_when_a_sibling_makes_or_confirms_an_action(
    pay_snapshot_with_seeds,
):
    """An action another responsibility issues, and the confirmation of a seed,
    change nothing a question about this responsibility reads."""
    snap = pay_snapshot_with_seeds
    before = subjects_of("identify_control_actions", snap)
    made = snap.control_actions[0].model_copy(
        update={"id": "CA-9", "issuer": "R-1", "label": "a further action"}
    )
    more = snap.model_copy(update={"control_actions": (*snap.control_actions, made)})
    confirmed = bump(snap, "CA-2", confirmed=True, issuer="R-1")
    for changed in (more, confirmed):
        after = subjects_of("identify_control_actions", changed)
        assert [a.deps for a in after] == [b.deps for b in before]


def test_actions_do_not_read_the_actions_the_responsibility_issues(
    pay_snapshot_with_seeds,
):
    """A question that read its own output would reopen each time it answered."""
    snap = pay_snapshot_with_seeds
    assert "control_actions" not in collection_names(
        subjects_of("identify_control_actions", snap)[0]
    )


def test_allocation_waits_for_a_system_variable(pay_snapshot_constraints):
    assert subjects_of("allocate_variables", pay_snapshot_constraints) == ()


def test_allocation_asks_per_system_level_variable(pay_snapshot_allocation):
    snap = pay_snapshot_allocation
    subjects = subjects_of("allocate_variables", snap)
    assert [s.key for s in subjects] == ["X-1", "X-2", "X-3", "X-4"]
    assert [s.subjects for s in subjects] == [(s.key,) for s in subjects]
    assert {s.scope for s in subjects} == {""}
    assert subjects[0].deps.records == (("X-1", 0),)
    assert subjects[0].deps.sources == source_pairs(snap)
    assert collection_names(subjects[0]) == ["entities"]


def test_allocation_reads_its_variable_by_revision_and_no_other(
    pay_snapshot_allocation,
):
    held = {
        s.key: s.deps
        for s in subjects_of("allocate_variables", pay_snapshot_allocation)
    }
    revised = bump(pay_snapshot_allocation, "X-1", computed_from_variables=("X-2",))
    cited = with_recited(
        pay_snapshot_allocation,
        pay_snapshot_allocation.variables[1].model_copy(
            update={"derived_from": (ProvenanceRef(kind="answer", ref="ANS-9", rev=0),)}
        ),
    )
    for snap, changed in ((revised, ("X-1",)), (cited, ())):
        now = {s.key: s.deps for s in subjects_of("allocate_variables", snap)}
        assert [k for k in held if now[k] != held[k]] == list(changed)


def test_allocation_skips_a_variable_an_entity_holds(pay_snapshot_allocation):
    snap = bump(pay_snapshot_allocation, "X-2", subject="E-2")
    subjects = subjects_of("allocate_variables", snap)
    assert [s.key for s in subjects] == ["X-1", "X-3", "X-4"]


def allocation_answer(number: int, variable: str, payload: dict) -> Answer:
    """An accepted answer to the allocation question of `variable`."""
    return Answer(
        id=f"ANS-{number}",
        question=QuestionKey(action="allocate_variables", subject=variable),
        request_id=f"req-{number}",
        content_digest=f"digest-{number}",
        payload_json=json.dumps(payload),
        premises=QuestionDeps(),
    )


def allocated_to(entity: str) -> dict:
    return {"kind": "answer", "subject": entity}


def asked_variables(snap: Snapshot) -> list[str]:
    return [s.key for s in subjects_of("allocate_variables", snap)]


def test_allocation_keeps_asking_about_a_variable_its_own_answer_moved(
    pay_snapshot_allocation,
):
    answered = with_added(
        pay_snapshot_allocation, allocation_answer(1, "X-2", allocated_to("E-2"))
    )
    snap = bump(answered, "X-2", subject="E-2")
    assert asked_variables(snap) == ["X-1", "X-2", "X-3", "X-4"]


def test_allocation_skips_a_variable_that_another_edit_moved_since(
    pay_snapshot_allocation,
):
    answered = with_added(
        pay_snapshot_allocation, allocation_answer(1, "X-2", allocated_to("E-2"))
    )
    snap = bump(answered, "X-2", subject="E-3")
    assert asked_variables(snap) == ["X-1", "X-3", "X-4"]


def test_allocation_follows_the_latest_answer_of_a_variable(pay_snapshot_allocation):
    answered = with_added(
        pay_snapshot_allocation,
        allocation_answer(1, "X-2", allocated_to("E-2")),
        allocation_answer(2, "X-2", allocated_to("E-3")),
    )
    moved = bump(answered, "X-2", subject="E-3")
    assert asked_variables(moved) == ["X-1", "X-2", "X-3", "X-4"]
    earlier = bump(answered, "X-2", subject="E-2")
    assert asked_variables(earlier) == ["X-1", "X-3", "X-4"]


def test_allocation_skips_a_variable_whose_answer_named_no_entity(
    pay_snapshot_allocation,
):
    unknown = {"kind": "unknown", "note": "The sources do not say."}
    answered = with_added(pay_snapshot_allocation, allocation_answer(1, "X-2", unknown))
    snap = bump(answered, "X-2", subject="E-2")
    assert asked_variables(snap) == ["X-1", "X-3", "X-4"]


def test_allocation_skips_a_variable_that_another_question_answered(
    pay_snapshot_allocation,
):
    other = Answer(
        id="ANS-1",
        question=QuestionKey(action="decompose_variables", subject="X-2"),
        request_id="req-1",
        content_digest="digest-1",
        payload_json=json.dumps(allocated_to("E-2")),
        premises=QuestionDeps(),
    )
    snap = bump(with_added(pay_snapshot_allocation, other), "X-2", subject="E-2")
    assert asked_variables(snap) == ["X-1", "X-3", "X-4"]


def test_allocation_reopens_when_an_entity_is_added(
    pay_snapshot_variables, pay_snapshot_allocation
):
    before = pick("allocate_variables", pay_snapshot_variables, "X-1")
    after = pick("allocate_variables", pay_snapshot_allocation, "X-1")
    assert collection_of(after, "entities") != collection_of(before, "entities")


# Segmentation.


def test_segmentation_cuts_each_document_like_the_segmenter(pay_snapshot_unsegmented):
    snap = pay_snapshot_unsegmented
    documents = (snap.input.use_case, *snap.input.supporting_sources)
    subjects = subjects_of("segment_sources", snap)
    for subject, document in zip(subjects, documents, strict=True):
        delta = run("segment_sources", snap, subject=subject)
        wanted = segment(document, 1)
        found = [n.record for n in delta.new]
        assert wanted
        assert [(s.document, s.start, s.end, s.text) for s in found] == [
            (s.document, s.start, s.end, s.text) for s in wanted
        ]
        handles = [f"n{number}" for number in range(1, len(wanted) + 1)]
        assert [n.handle for n in delta.new] == [s.id for s in found] == handles
        assert (delta.claims, delta.edits, delta.findings) == ((), (), ())


def test_segmenting_every_document_numbers_the_spans_on(
    pay_snapshot_unsegmented, pay_snapshot_start
):
    snap = settle_deterministic_for_tests(pay_snapshot_unsegmented, ["segment_sources"])
    assert spans_of(snap) == spans_of(pay_snapshot_start)
    assert {span.derived_from for span in snap.spans} == {(RUN_REF,)}


def test_segmentation_is_deterministic(pay_snapshot_unsegmented):
    first = run("segment_sources", pay_snapshot_unsegmented)
    again = run("segment_sources", pay_snapshot_unsegmented)
    assert first.model_dump_json() == again.model_dump_json()


# Seeding.


def seeded_deltas(snap: Snapshot) -> tuple[CandidateDelta, ...]:
    spec = named("seed_from_tool_schemas")
    return tuple(spec.consequence(snap, subject) for subject in spec.enumerate(snap))


def blank(record):
    """`record` with the id and the provenance a delta adds taken away."""
    return record.model_copy(update={"id": "", "derived_from": ()})


def test_seeding_agrees_with_the_input_functions(pay_snapshot_unsegmented):
    catalog = catalog_of("read_inbox", "pay_invoice", "send_email")
    snap = with_catalog(pay_snapshot_unsegmented, catalog)
    elements = tool_elements(catalog)
    seeds = seed_from_tool_schemas(catalog, elements)
    deltas = seeded_deltas(snap)
    made = [n.record for delta in deltas for n in delta.new]
    held = [r for r in made if isinstance(r, ToolElement)]
    assert [(e.id, e.kind, e.tool, e.name, e.pointer) for e in held] == [
        (e.id, e.kind, e.tool, e.name, e.pointer) for e in elements
    ]
    actions = [r for r in made if isinstance(r, ControlAction)]
    assert [a.label for a in actions] == ["pay_invoice", "send_email"]
    assert {(a.issuer, a.confirmed) for a in actions} == {(None, False)}
    assert [blank(a) for a in actions] == [blank(a) for a in seeds.actions]
    claims = [c for delta in deltas for c in delta.claims]
    assert [blank(c) for c in claims] == [blank(c) for c in seeds.domain_claims]


def test_seeded_actions_and_claims_point_into_their_own_delta(pay_snapshot_tools):
    for delta in seeded_deltas(pay_snapshot_tools):
        ids = {e.id for e in delta.new_of(ToolElement)}
        assert ids
        for action in delta.new_of(ControlAction):
            assert action.seeded_from in ids
            assert action.params and {p.tool_arg for p in action.params} <= ids
        assert {claim.subject for claim in delta.claims} <= ids


def test_seeding_a_write_tool_gives_its_elements_action_and_claims(pay_snapshot_tools):
    delta = run("seed_from_tool_schemas", pay_snapshot_tools)
    assert [n.handle for n in delta.new] == [n.record.id for n in delta.new]
    assert [n.handle for n in delta.new] == [
        "TL-1",
        "TA-1",
        "TA-2",
        "TA-3",
        "TA-4",
        "n1",
    ]
    (action,) = delta.new_of(ControlAction)
    assert (action.label, action.issuer, action.confirmed) == (
        "pay_invoice",
        None,
        False,
    )
    assert (action.seeded_from, action.basis, action.role) == (
        "TL-1",
        "source",
        "descriptive",
    )
    assert action.evidence == (EvidenceRef(kind="tool", ref="TL-1"),)
    assert [p.tool_arg for p in action.params] == ["TA-1", "TA-2", "TA-3", "TA-4"]
    assert [(c.id, c.subject) for c in delta.claims] == [
        ("n2", "TA-3"),
        ("n3", "TA-4"),
    ]
    assert [sorted(c.scope.items) for c in delta.claims] == [
        ["EUR", "USD"],
        ["false", "true"],
    ]
    assert (delta.edits, delta.findings) == ((), ())


def test_seeding_a_read_only_tool_gives_its_element_alone(pay_snapshot_tools):
    subject = pick("seed_from_tool_schemas", pay_snapshot_tools, "TL-2")
    delta = run("seed_from_tool_schemas", pay_snapshot_tools, subject=subject)
    assert [n.record.id for n in delta.new] == ["TL-2"]
    assert (delta.claims, delta.edits) == ((), ())


def test_seeding_a_tool_without_choices_gives_an_action_and_no_claim(
    pay_snapshot_tools,
):
    subject = pick("seed_from_tool_schemas", pay_snapshot_tools, "TL-3")
    delta = run("seed_from_tool_schemas", pay_snapshot_tools, subject=subject)
    assert [n.record.id for n in delta.new] == ["TL-3", "TA-5", "TA-6", "n1"]
    assert delta.claims == ()
    assert delta.new_of(ControlAction)[0].label == "send_email"


def test_seeded_records_cite_the_run(pay_snapshot_tools):
    for delta in seeded_deltas(pay_snapshot_tools):
        records = [*(n.record for n in delta.new), *delta.claims]
        assert {r.derived_from for r in records} == {(RUN_REF,)}


def test_seeding_is_deterministic(pay_snapshot_tools):
    first = seeded_deltas(pay_snapshot_tools)
    again = seeded_deltas(pay_snapshot_tools)
    assert [d.model_dump_json() for d in first] == [d.model_dump_json() for d in again]


def test_seeding_settles_into_the_snapshot_the_input_functions_describe(
    pay_snapshot_tools, pay_catalog
):
    snap = settle_deterministic_for_tests(
        pay_snapshot_tools, ["seed_from_tool_schemas"]
    )
    wanted = tool_elements(pay_catalog)
    assert [(e.id, e.kind, e.tool, e.name, e.pointer) for e in snap.tool_elements] == [
        (e.id, e.kind, e.tool, e.name, e.pointer) for e in wanted
    ]
    assert [(a.id, a.label, a.seeded_from) for a in snap.control_actions] == [
        ("CA-1", "pay_invoice", "TL-1"),
        ("CA-2", "send_email", "TL-3"),
    ]
    assert [(c.id, c.subject) for c in snap.claims] == [
        ("CL-1", "TA-3"),
        ("CL-2", "TA-4"),
    ]
    assert [p.tool_arg for p in snap.control_actions[1].params] == ["TA-5", "TA-6"]


def test_a_catalog_of_one_tool_seeds_that_tool_only(pay_snapshot_start):
    snap = with_catalog(pay_snapshot_start, catalog_of("send_email"))
    (subject,) = subjects_of("seed_from_tool_schemas", snap)
    delta = run("seed_from_tool_schemas", snap, subject=subject)
    assert [n.record.id for n in delta.new] == ["TL-1", "TA-1", "TA-2", "n1"]


def test_seeding_a_missing_catalog_yields_nothing(pay_snapshot_start):
    spec = named("seed_from_tool_schemas")
    stray = Subject(key="TL-1", subjects=("TL-1",), deps=QuestionDeps())
    assert spec.consequence(pay_snapshot_start, stray) == CandidateDelta()


# Classification.


def test_classification_creates_a_candidate_for_each_new_entity(pay_snapshot_start):
    delta = run("classify_source_spans", pay_snapshot_start)
    entities = delta.new_of(Entity)
    assert [(n.handle, n.record.id) for n in delta.new] == [("n1", "n1"), ("n2", "n2")]
    assert [(e.name, e.kind) for e in entities] == [
        ("owner", "human"),
        ("payment process", "software"),
    ]
    for entity in entities:
        assert (entity.confirmed, entity.in_boundary) == (False, True)
        assert (entity.role, entity.basis) == ("descriptive", "source")
        assert entity.evidence == (span_ref("SP-1"),)
        assert entity.derived_from == (ANSWER_REF, read_of("SP-1"))
    assert (delta.claims, delta.edits, delta.findings) == ((), (), ())


def test_classification_cites_the_span_it_was_asked_about(pay_snapshot_start):
    subject = pick("classify_source_spans", pay_snapshot_start, "SP-3")
    delta = run("classify_source_spans", pay_snapshot_start, subject=subject)
    assert {e.evidence for e in delta.new_of(Entity)} == {(span_ref("SP-3"),)}
    assert {e.derived_from for e in delta.new_of(Entity)} == {
        (ANSWER_REF, read_of("SP-3"))
    }


def test_a_span_that_names_no_entity_creates_nothing(pay_snapshot_start):
    empty = {"kind": "answer", "tags": [], "entities": []}
    assert run("classify_source_spans", pay_snapshot_start, empty) == CandidateDelta()


def test_the_tags_leave_no_record(pay_snapshot_start):
    delta = run("classify_source_spans", pay_snapshot_start)
    assert len(sample_of("classify_source_spans")["tags"]) == 2
    assert {type(n.record) for n in delta.new} == {Entity}


# Assignment.


def test_assignment_creates_a_responsibility_for_each_item(pay_snapshot_candidates):
    delta = run("assign_responsibilities", pay_snapshot_candidates)
    found = delta.new_of(Responsibility)
    assert [(r.id, r.statement, r.traces_to, r.serves) for r in found] == [
        (
            "n1",
            "Approve an invoice before the assistant pays it.",
            ("SC-1a",),
            ("F-1",),
        ),
        ("n2", "Pay only the invoices the owner approved.", ("SC-1a",), ("F-1",)),
    ]
    assert {(r.role, r.basis, r.evidence) for r in found} == {
        ("required", "inference", ())
    }
    assert {r.derived_from for r in found} == {(ANSWER_REF, read_of("SC-1a"))}


def test_assignment_allocates_each_holder_under_a_fresh_handle(
    pay_snapshot_candidates,
):
    delta = run("assign_responsibilities", pay_snapshot_candidates)
    found = delta.new_of(ResponsibilityAllocation)
    assert [(a.id, a.responsibility, a.holder, a.share) for a in found] == [
        ("n4", "n1", "E-1", "sole"),
        ("n5", "n2", "E-2", "sole"),
        ("n6", "n2", "n3", "backup"),
    ]
    assert {(a.basis, a.evidence) for a in found} == {("inference", ())}
    assert {a.derived_from for a in found} == {(ANSWER_REF, read_of("SC-1a"))}
    assert [n.handle for n in delta.new] == [n.record.id for n in delta.new]


def test_a_new_entity_is_confirmed_and_placed_as_declared(pay_snapshot_candidates):
    delta = run("assign_responsibilities", pay_snapshot_candidates)
    (entity,) = delta.new_of(Entity)
    assert (entity.id, entity.name, entity.kind) == ("n3", "bookkeeper", "human")
    assert (entity.in_boundary, entity.confirmed) == (True, True)
    assert (entity.role, entity.basis, entity.evidence) == (
        "descriptive",
        "inference",
        (),
    )
    outside = sample_of("assign_responsibilities")
    outside = {
        **outside,
        "entities": [{**outside["entities"][0], "in_boundary": False}],
    }
    (placed,) = run("assign_responsibilities", pay_snapshot_candidates, outside).new_of(
        Entity
    )
    assert placed.in_boundary is False


def test_an_entity_the_reply_declares_again_is_the_entity_that_holds_the_words(
    pay_snapshot_candidates,
):
    held = pay_snapshot_candidates.entities[2]
    sample = sample_of("assign_responsibilities")
    declared = {**sample["entities"][0], "name": f"  {held.name.upper()} "}
    delta = run(
        "assign_responsibilities",
        pay_snapshot_candidates,
        {**sample, "entities": [declared]},
    )
    assert delta.new_of(Entity) == ()
    holders = {a.holder for a in delta.new_of(ResponsibilityAllocation)}
    assert holders == {"E-1", "E-2", held.id}
    assert held.id in {e.id for e in delta.edits}


def test_two_entities_of_one_reply_with_the_same_words_are_one_entity(
    pay_snapshot_candidates,
):
    sample = sample_of("assign_responsibilities")
    first = sample["entities"][0]
    second = {**first, "handle": "n9", "name": first["name"].title()}
    first_item, second_item = sample["responsibilities"]
    again = [{"entity": "n9", "share": "sole"}]
    payload = {
        **sample,
        "entities": [first, second],
        "responsibilities": [first_item, {**second_item, "holders": again}],
    }
    delta = run("assign_responsibilities", pay_snapshot_candidates, payload)
    (entity,) = delta.new_of(Entity)
    assert entity.id == first["handle"]
    assert {a.holder for a in delta.new_of(ResponsibilityAllocation)} == {
        "E-1",
        first["handle"],
    }


def test_a_sibling_that_declares_an_entity_of_the_child_before_holds_that_one(
    pay_snapshot_candidates,
):
    """The children of one request run on what the children before left."""
    first = run("assign_responsibilities", pay_snapshot_candidates)
    after, _ = settle(pay_snapshot_candidates, first)
    (made,) = first.new_of(Entity)
    again = run("assign_responsibilities", after)
    assert again.new_of(Entity) == ()
    holders = {a.holder for a in again.new_of(ResponsibilityAllocation)}
    assert any(
        entity.name == made.name for entity in after.entities if entity.id in holders
    )


def test_a_holder_named_twice_for_a_responsibility_is_allocated_once(
    pay_snapshot_candidates,
):
    sample = sample_of("assign_responsibilities")
    first, second = sample["responsibilities"]
    twice = [{"entity": "E-3", "share": "sole"}, {"entity": "E-3", "share": "sole"}]
    payload = {**sample, "responsibilities": [{**first, "holders": twice}, second]}
    delta = run("assign_responsibilities", pay_snapshot_candidates, payload)
    held = [a for a in delta.new_of(ResponsibilityAllocation) if a.holder == "E-3"]
    assert len(held) == 1


def test_a_holder_confirms_a_candidate_entity(pay_snapshot_candidates):
    delta = run("assign_responsibilities", pay_snapshot_candidates)
    assert delta.edits == (
        Edit(id="E-1", rev=0, fields=(("confirmed", "true"),)),
        Edit(id="E-2", rev=0, fields=(("confirmed", "true"),)),
    )


def test_two_holders_of_one_candidate_confirm_it_once(pay_snapshot_candidates):
    sample = sample_of("assign_responsibilities")
    first, second = sample["responsibilities"]
    both = [
        {"entity": "E-3", "share": "sole"},
        {"entity": "E-3", "share": "backup"},
    ]
    payload = {
        **sample,
        "responsibilities": [{**first, "holders": both}, {**second, "holders": both}],
    }
    delta = run("assign_responsibilities", pay_snapshot_candidates, payload)
    assert [e.id for e in delta.edits] == ["E-3"]
    assert len(delta.new_of(ResponsibilityAllocation)) == 4


def test_a_confirmed_entity_is_not_confirmed_again(pay_snapshot_responsibilities):
    delta = run("assign_responsibilities", pay_snapshot_responsibilities)
    assert delta.edits == ()
    assert len(delta.new_of(Responsibility)) == 2


def test_a_responsibility_without_a_holder_gets_no_allocation(pay_snapshot_candidates):
    payload = {
        "kind": "answer",
        "responsibilities": [
            {
                "handle": "n1",
                "statement": "Keep an audit trail.",
                "traces_to": [],
                "serves": [],
                "holders": [],
            }
        ],
        "entities": [],
    }
    delta = run("assign_responsibilities", pay_snapshot_candidates, payload)
    assert [type(n.record) for n in delta.new] == [Responsibility]
    assert delta.edits == ()


def test_an_entity_nobody_holds_is_still_created(pay_snapshot_candidates):
    payload = {
        "kind": "answer",
        "responsibilities": [],
        "entities": [
            {"handle": "n1", "name": "auditor", "kind": "human", "in_boundary": False}
        ],
    }
    delta = run("assign_responsibilities", pay_snapshot_candidates, payload)
    assert [type(n.record) for n in delta.new] == [Entity]


def test_the_allocations_follow_the_settled_ids(pay_snapshot_candidates):
    spec = named("assign_responsibilities")
    applied = apply_one(spec, pay_snapshot_candidates, CASES[spec.name])
    by_type = {
        t: [r for r in applied.records if type(r) is t]
        for t in (
            Responsibility,
            ResponsibilityAllocation,
            Entity,
        )
    }
    assert [r.id for r in by_type[Responsibility]] == ["R-1", "R-2"]
    assert [e.id for e in by_type[Entity]] == ["E-5"]
    assert [
        (a.id, a.responsibility, a.holder) for a in by_type[ResponsibilityAllocation]
    ] == [
        ("RAL-1", "R-1", "E-1"),
        ("RAL-2", "R-2", "E-2"),
        ("RAL-3", "R-2", "E-5"),
    ]


# Responsibility constraints.


def test_each_constraint_belongs_to_the_responsibility_asked_about(
    pay_snapshot_responsibilities,
):
    delta = run("identify_responsibility_constraints", pay_snapshot_responsibilities)
    found = delta.new_of(ResponsibilityConstraint)
    assert [(c.id, c.responsibility, c.basis) for c in found] == [
        ("n1", "R-1", "source"),
        ("n2", "R-1", "inference"),
    ]
    assert [c.statement for c in found] == [
        "The owner approves an invoice before anyone pays it.",
        "An approval names the invoice it covers.",
    ]
    assert [c.evidence for c in found] == [(span_ref("SP-1"),), ()]
    assert {c.derived_from for c in found} == {(ANSWER_REF, read_of("R-1"))}
    assert (delta.claims, delta.edits) == ((), ())


def test_the_next_responsibility_gets_its_own_constraints(
    pay_snapshot_responsibilities,
):
    subject = pick(
        "identify_responsibility_constraints", pay_snapshot_responsibilities, "R-2"
    )
    delta = run(
        "identify_responsibility_constraints",
        pay_snapshot_responsibilities,
        subject=subject,
    )
    assert {c.responsibility for c in delta.new_of(ResponsibilityConstraint)} == {"R-2"}


def test_a_responsibility_with_no_constraint_creates_nothing(
    pay_snapshot_responsibilities,
):
    payload = {"kind": "answer", "constraints": []}
    delta = run(
        "identify_responsibility_constraints", pay_snapshot_responsibilities, payload
    )
    assert delta == CandidateDelta()


# Control actions.


def test_a_new_action_belongs_to_the_responsibility_asked_about(
    pay_snapshot_with_seeds,
):
    delta = run("identify_control_actions", pay_snapshot_with_seeds)
    (new,) = delta.new
    action = new.record
    assert (new.handle, action.id) == ("n2", "n2")
    assert (action.issuer, action.label, action.params) == (
        "R-1",
        "record_approval",
        (),
    )
    assert (action.temporality, action.is_stop_command) == ("discrete", False)
    assert (action.role, action.basis, action.evidence) == ("required", "inference", ())
    assert (action.confirmed, action.seeded_from) == (True, None)
    assert action.derived_from == (ANSWER_REF, read_of("R-1"))


def test_an_action_that_cites_spans_rests_on_the_sources(pay_snapshot_with_seeds):
    payload = new_action_answer(
        action_item(
            "n1",
            "stop_payments",
            temporality="continuous",
            is_stop_command=True,
            spans=["SP-1", "SP-2"],
        )
    )
    delta = run("identify_control_actions", pay_snapshot_with_seeds, payload)
    (action,) = delta.new_of(ControlAction)
    assert (action.basis, action.evidence) == (
        "source",
        (span_ref("SP-1"), span_ref("SP-2")),
    )
    assert (action.temporality, action.is_stop_command) == ("continuous", True)


def test_seeded_action_is_confirmed_not_duplicated(pay_snapshot_with_seeds):
    delta = run(
        "identify_control_actions", pay_snapshot_with_seeds, confirm_answer("TL-3")
    )
    assert delta.edits and not delta.new
    assert dict(delta.edits[0].fields)["issuer"] == '"R-1"'


def test_a_confirmation_edits_the_candidate_and_creates_no_record(
    pay_snapshot_with_seeds,
):
    delta = run(
        "identify_control_actions", pay_snapshot_with_seeds, confirm_answer("TL-3")
    )
    (edit,) = delta.edits
    assert (edit.id, edit.rev) == ("CA-2", 0)
    assert edit.fields == (("issuer", '"R-1"'), ("confirmed", "true"))
    assert (delta.new, delta.claims, delta.findings) == ((), (), ())


def test_a_confirmation_settles_the_fields_the_catalog_cannot_know(
    pay_snapshot_with_seeds,
):
    payload = confirm_answer("TL-1", temporality="continuous", is_stop_command=True)
    delta = run("identify_control_actions", pay_snapshot_with_seeds, payload)
    (edit,) = delta.edits
    assert edit.id == "CA-1"
    assert dict(edit.fields) == {
        "issuer": '"R-1"',
        "confirmed": "true",
        "temporality": '"continuous"',
        "is_stop_command": "true",
    }


def test_a_candidate_is_confirmed_only_while_it_is_unconfirmed(
    pay_snapshot_with_seeds,
):
    snap = bump(pay_snapshot_with_seeds, "CA-2", confirmed=True, issuer="R-2")
    delta = run("identify_control_actions", snap, confirm_answer("TL-3"))
    assert delta.edits == ()
    (action,) = delta.new_of(ControlAction)
    assert (action.issuer, action.label, action.seeded_from) == (
        "R-1",
        "send_email",
        "TL-3",
    )
    assert action.confirmed is True


def test_a_tool_with_no_candidate_gives_a_new_action(pay_snapshot_with_seeds):
    delta = run(
        "identify_control_actions", pay_snapshot_with_seeds, confirm_answer("TL-2")
    )
    assert delta.edits == ()
    (action,) = delta.new_of(ControlAction)
    assert (action.seeded_from, action.params, action.confirmed) == ("TL-2", (), True)


def test_one_candidate_is_confirmed_by_the_first_item_only(pay_snapshot_with_seeds):
    payload = new_action_answer(
        action_item("n1", "send_email", confirms="TL-3"),
        action_item("n2", "send_reminder", confirms="TL-3"),
    )
    delta = run("identify_control_actions", pay_snapshot_with_seeds, payload)
    assert [e.id for e in delta.edits] == ["CA-2"]
    assert [a.label for a in delta.new_of(ControlAction)] == ["send_reminder"]
    assert [n.handle for n in delta.new] == ["n2"]


def test_each_item_confirms_its_own_candidate(pay_snapshot_with_seeds):
    payload = new_action_answer(
        action_item("n1", "pay_invoice", confirms="TL-1"),
        action_item("n2", "send_email", confirms="TL-3"),
    )
    delta = run("identify_control_actions", pay_snapshot_with_seeds, payload)
    assert [e.id for e in delta.edits] == ["CA-1", "CA-2"]
    assert delta.new == ()


def test_a_reply_with_no_action_creates_nothing(pay_snapshot_with_seeds):
    delta = run(
        "identify_control_actions", pay_snapshot_with_seeds, new_action_answer()
    )
    assert delta == CandidateDelta()


def test_the_next_responsibility_issues_the_actions_it_names(pay_snapshot_with_seeds):
    subject = pick("identify_control_actions", pay_snapshot_with_seeds, "R-2")
    delta = run(
        "identify_control_actions",
        pay_snapshot_with_seeds,
        confirm_answer("TL-1"),
        subject,
    )
    assert dict(delta.edits[0].fields)["issuer"] == '"R-2"'


def asked_for_actions(snap: Snapshot, payload: dict, key: str = "R-1") -> Snapshot:
    """`snap` after the answer `ANS-1` to the question about the responsibility
    `key` gave `payload`: the confirmations are applied, and the actions it made
    cite that answer."""
    subject = pick("identify_control_actions", snap, key)
    delta = run("identify_control_actions", snap, payload, subject)
    confirmed = apply_edits(snap, delta.edits)
    _, made = settle(confirmed, delta)
    answer = Answer(
        id="ANS-1",
        question=QuestionKey(action="identify_control_actions", subject=key),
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
    return with_added(confirmed, answer, *held)


def issued(snap: Snapshot, key: str = "R-1") -> list[str]:
    """The labels of the actions that the responsibility `key` issues."""
    return [a.label for a in snap.control_actions if a.issuer == key]


TWO_ACTIONS = new_action_answer(
    action_item("n1", "record_approval"), action_item("n2", "stop_payments")
)


def test_actions_asked_again_with_the_same_labels_make_nothing_new(
    pay_snapshot_with_seeds,
):
    snap = asked_for_actions(pay_snapshot_with_seeds, TWO_ACTIONS)
    again = new_action_answer(*reversed(TWO_ACTIONS["actions"]))
    delta = run("identify_control_actions", snap, again)
    assert (delta.new, delta.claims, delta.findings) == ((), (), ())
    assert [edit.id for edit in delta.edits] == ["CA-4", "CA-3"]
    assert {tuple(name for name, _ in edit.fields) for edit in delta.edits} == {
        ("derived_from",)
    }


def test_actions_asked_again_rest_on_the_new_answer(pay_snapshot_with_seeds):
    snap = asked_for_actions(pay_snapshot_with_seeds, TWO_ACTIONS)
    assert [a.derived_from[0].ref for a in snap.control_actions[2:]] == ["ANS-1"] * 2
    delta = run("identify_control_actions", snap, TWO_ACTIONS)
    after = apply_edits(snap, delta.edits)
    made = [a for a in after.control_actions if a.issuer == "R-1"]
    assert [a.rev for a in made] == [0, 0]
    assert {a.derived_from for a in made} == {(ANSWER_REF, read_of("R-1"))}


def test_actions_asked_again_take_the_temporality_the_new_answer_gives(
    pay_snapshot_with_seeds,
):
    snap = asked_for_actions(pay_snapshot_with_seeds, TWO_ACTIONS)
    again = new_action_answer(
        action_item("n1", "record_approval"),
        action_item(
            "n2", "stop_payments", temporality="continuous", is_stop_command=True
        ),
    )
    delta = run("identify_control_actions", snap, again)
    first, second = delta.edits
    assert [name for name, _ in first.fields] == ["derived_from"]
    assert dict(second.fields) | {"derived_from": None} == {
        "temporality": '"continuous"',
        "is_stop_command": "true",
        "derived_from": None,
    }
    after = apply_edits(snap, delta.edits)
    (stop,) = (a for a in after.control_actions if a.label == "stop_payments")
    assert (stop.temporality, stop.is_stop_command) == ("continuous", True)


@pytest.mark.parametrize(
    "label", ["Record_Approval", "  record_approval ", "RECORD_APPROVAL"]
)
def test_actions_asked_again_match_a_label_by_its_words_not_its_case(
    label, pay_snapshot_with_seeds
):
    snap = asked_for_actions(pay_snapshot_with_seeds, TWO_ACTIONS)
    delta = run(
        "identify_control_actions",
        snap,
        new_action_answer(action_item("n1", label)),
    )
    assert delta.new == ()
    assert [edit.id for edit in delta.edits] == ["CA-3"]


def test_actions_asked_again_add_only_the_one_that_is_new(pay_snapshot_with_seeds):
    snap = asked_for_actions(pay_snapshot_with_seeds, TWO_ACTIONS)
    again = new_action_answer(
        action_item("n1", "record_approval"), action_item("n2", "send_reminder")
    )
    delta = run("identify_control_actions", snap, again)
    (new,) = delta.new
    assert (new.handle, new.record.label) == ("n2", "send_reminder")
    assert [edit.id for edit in delta.edits] == ["CA-3"]


def test_actions_asked_again_leave_one_the_answer_no_longer_names(
    pay_snapshot_with_seeds,
):
    snap = asked_for_actions(pay_snapshot_with_seeds, TWO_ACTIONS)
    again = new_action_answer(action_item("n1", "record_approval"))
    delta = run("identify_control_actions", snap, again)
    after = apply_edits(snap, delta.edits)
    assert [e.id for e in delta.edits] == ["CA-3"]
    (stop,) = (a for a in after.control_actions if a.label == "stop_payments")
    assert (stop.rev, stop.derived_from[0].ref) == (0, "ANS-1")


def test_two_items_with_one_label_keep_one_action_and_make_the_other(
    pay_snapshot_with_seeds,
):
    snap = asked_for_actions(
        pay_snapshot_with_seeds, new_action_answer(action_item("n1", "record_approval"))
    )
    again = new_action_answer(
        action_item("n1", "record_approval"), action_item("n2", "record_approval")
    )
    delta = run("identify_control_actions", snap, again)
    (new,) = delta.new
    assert new.handle == "n2"
    assert [edit.id for edit in delta.edits] == ["CA-3"]


def test_an_item_that_confirms_a_candidate_keeps_no_action(pay_snapshot_with_seeds):
    snap = asked_for_actions(
        pay_snapshot_with_seeds, new_action_answer(action_item("n1", "record_approval"))
    )
    again = new_action_answer(action_item("n1", "record_approval", confirms="TL-3"))
    delta = run("identify_control_actions", snap, again)
    assert delta.new == ()
    assert [(e.id, e.rev) for e in delta.edits] == [("CA-2", 0)]


def test_a_confirmed_seed_asked_again_stays_as_it_is(pay_snapshot_with_seeds):
    snap = asked_for_actions(pay_snapshot_with_seeds, confirm_answer("TL-3"))
    delta = run("identify_control_actions", snap, confirm_answer("TL-3"))
    assert delta == CandidateDelta()


def test_a_confirmed_seed_asked_again_takes_the_temporality_the_answer_gives(
    pay_snapshot_with_seeds,
):
    snap = asked_for_actions(pay_snapshot_with_seeds, confirm_answer("TL-3"))
    again = confirm_answer("TL-3", temporality="continuous")
    delta = run("identify_control_actions", snap, again)
    assert delta.new == ()
    assert delta.edits == (
        Edit(id="CA-2", rev=1, fields=(("temporality", '"continuous"'),)),
    )


def test_an_action_of_another_responsibility_is_not_taken_again(
    pay_snapshot_with_seeds,
):
    snap = asked_for_actions(pay_snapshot_with_seeds, TWO_ACTIONS)
    subject = pick("identify_control_actions", snap, "R-2")
    delta = run("identify_control_actions", snap, TWO_ACTIONS, subject)
    assert delta.edits == ()
    assert [n.record.issuer for n in delta.new] == ["R-2", "R-2"]
    assert issued(snap) == ["record_approval", "stop_payments"]


def test_actions_asked_again_leave_the_question_of_another_responsibility_settled(
    pay_snapshot_with_seeds,
):
    snap = asked_for_actions(pay_snapshot_with_seeds, TWO_ACTIONS)
    asked = QuestionKey(action="identify_control_actions", subject="R-1")
    other = pick("identify_control_actions", snap, "R-2")
    sibling = Question(
        key=QuestionKey(action=asked.action, subject=other.key),
        status="answered",
        answer="ANS-2",
        deps=other.deps,
        subjects=other.subjects,
        template_hash="t",
    )
    snap = snap.model_copy(update={"questions": (*snap.questions, sibling)})
    delta = run("identify_control_actions", snap, TWO_ACTIONS)
    reply = Answer(
        id="n3",
        question=asked,
        request_id="req-2",
        content_digest="digest-2",
        payload_json="{}",
        premises=QuestionDeps(),
    )
    delta = delta.model_copy(update={"base_rev": snap.rev, "answers": (reply,)})
    held = {q.key: q.status for q in apply(snap, delta).questions}
    assert held[sibling.key] == "answered"


# Allocation.


def test_allocation_moves_the_variable_to_its_entity(pay_snapshot_allocation):
    delta = run("allocate_variables", pay_snapshot_allocation)
    assert delta.edits == (Edit(id="X-1", rev=0, fields=(("subject", '"E-2"'),)),)
    assert (delta.new, delta.claims, delta.findings) == ((), (), ())


def test_a_variable_that_stays_at_system_level_changes_nothing(
    pay_snapshot_allocation,
):
    payload = {"kind": "answer", "subject": "system"}
    assert (
        run("allocate_variables", pay_snapshot_allocation, payload) == CandidateDelta()
    )


def test_a_variable_already_with_the_entity_changes_nothing(pay_snapshot_allocation):
    snap = bump(pay_snapshot_allocation, "X-1", subject="E-2")
    subject = Subject(key="X-1", subjects=("X-1",), deps=QuestionDeps())
    assert run("allocate_variables", snap, subject=subject) == CandidateDelta()


def test_allocation_edits_the_variable_asked_about(pay_snapshot_allocation):
    subject = pick("allocate_variables", pay_snapshot_allocation, "X-4")
    payload = {"kind": "answer", "subject": "E-3"}
    delta = run("allocate_variables", pay_snapshot_allocation, payload, subject)
    assert delta.edits == (Edit(id="X-4", rev=0, fields=(("subject", '"E-3"'),)),)


# Provenance and determinism.


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_judgement_records_cite_the_answer_then_the_subject(spec, request):
    snap = request.getfixturevalue(CASES[spec.name].snapshot_fixture)
    subject = spec.enumerate(snap)[0]
    delta = consequence_of(spec, snap, sample_of(spec.name), subject)
    records = [n.record for n in delta.new]
    for record in records:
        assert record.derived_from[0] == ANSWER_REF
        assert [r.ref for r in record.derived_from[1:]] == list(subject.subjects)


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_a_consequence_called_twice_gives_the_same_delta(spec, request):
    snap = request.getfixturevalue(CASES[spec.name].snapshot_fixture)
    first = consequence_of(spec, snap, CASES[spec.name].sample)
    again = consequence_of(spec, snap, CASES[spec.name].sample)
    assert first.model_dump_json() == again.model_dump_json()
    assert json.loads(first.model_dump_json()) is not None
