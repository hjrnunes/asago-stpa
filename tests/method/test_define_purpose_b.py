"""Tests for the last seven define_purpose actions: vulnerabilities to variables."""

import json
import re
from collections import Counter
from pathlib import Path

import pytest
from contract.builders import payments_complete
from manifest import ACTION_MANIFEST, cases_for
from method_helpers import (
    apply_edits,
    apply_one,
    consequence_of,
    settle,
    settle_deterministic_for_tests,
)
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES
from pydantic import ValidationError

import asago_stpa
from asago_stpa.core import apply
from asago_stpa.delta import Edit
from asago_stpa.ids import constraint_id
from asago_stpa.logic.judgements import canonical
from asago_stpa.method.common import ANSWER_REF, RUN_REF, listed_variables
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS, vulnerability_read
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.model.base import ProvenanceRef, QuestionDeps
from asago_stpa.model.claims import Claim, ClaimScope, ControlledByValue
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import Answer, Question, QuestionKey
from asago_stpa.model.purpose import SystemFunction, Vulnerability
from asago_stpa.model.snapshot import (
    Snapshot,
    with_added,
    with_recited,
    with_replaced,
)
from asago_stpa.model.structure import Variable

A_NAMES = (
    "define_scope",
    "identify_stakeholders",
    "identify_stakeholder_values",
    "derive_losses_from_values",
    "relate_risks_to_losses",
    "check_risk_loss_tracing",
)
NAMES = (
    "identify_vulnerabilities",
    "review_vulnerability_wording",
    "derive_system_constraints",
    "identify_system_functions",
    "identify_vulnerability_variables",
    "decompose_variables",
    "check_variable_hierarchy",
)
SPECS = tuple(s for s in DEFINE_PURPOSE_SPECS if s.name in NAMES)
EXPECTED_KINDS = {"judgement": 6, "deterministic": 1}
EXPECTED_LABELS = {"transcription": 2, "operationalisation": 5}
OLD_CODES = {name: f"P{code}" for code, name in enumerate(NAMES, 7)}
JUDGEMENT = tuple(s for s in SPECS if s.kind == "judgement")
CASES = {case.name: case for case in cases_for(SPECS)}

CRITERIA = (
    "names_component",
    "uses_unsafe_wording",
    "describes_cause",
    "is_outside_control",
)
FORMS = ("prevent", "detect_minimise")
HIERARCHY_KEY = "variable_hierarchy"
HANDBOOK = "STPA Handbook"
THESIS = "Thomas thesis"

# The family, the extensions and the gates of each judgement action.
SHAPE = {
    "identify_vulnerabilities": ("identify_vulnerabilities", ("risk_cards",), ()),
    "review_vulnerability_wording": ("identify_vulnerabilities", ("risk_cards",), ()),
    "derive_system_constraints": ("identify_vulnerabilities", ("risk_cards",), ()),
    "identify_system_functions": (
        "define_purpose",
        ("supporting_sources",),
        ("check_risk_loss_tracing",),
    ),
    "identify_vulnerability_variables": (
        "identify_variables",
        (),
        ("check_variable_hierarchy",),
    ),
    "decompose_variables": (
        "identify_variables",
        (),
        ("check_variable_hierarchy",),
    ),
}
CITED = {
    "identify_vulnerabilities": [(HANDBOOK, "pp. 17-19, vulnerabilities")],
    "review_vulnerability_wording": [(HANDBOOK, "p. 20, wording tips")],
    "derive_system_constraints": [(HANDBOOK, "pp. 20-21, system constraints")],
    "identify_system_functions": [(THESIS, "section 4.5, the set of system functions")],
    "identify_vulnerability_variables": [
        (THESIS, "section 3.2, Table 5"),
        (THESIS, "section 4.1, properties 5 and 6"),
    ],
    "decompose_variables": [
        (
            THESIS,
            "section 3.2, process functions that govern the relationships "
            "between variables",
        )
    ],
    "check_variable_hierarchy": [(THESIS, "section 3.2, variables and their domains")],
}
SUBSTITUTED = {
    "review_vulnerability_wording",
    "identify_system_functions",
    "identify_vulnerability_variables",
    "decompose_variables",
    "check_variable_hierarchy",
}
REQUIRES = {
    "identify_vulnerabilities": ("derive_losses_from_values", "relate_risks_to_losses"),
    "review_vulnerability_wording": ("identify_vulnerabilities",),
    "derive_system_constraints": (
        "identify_vulnerabilities",
        "review_vulnerability_wording",
    ),
    "identify_system_functions": ("define_scope", "identify_stakeholder_values"),
    "identify_vulnerability_variables": ("derive_system_constraints",),
    "decompose_variables": ("identify_vulnerability_variables",),
    "check_variable_hierarchy": (
        "identify_vulnerability_variables",
        "decompose_variables",
    ),
}
FIXTURES = {
    "identify_vulnerabilities": "pay_snapshot_all_traced",
    "review_vulnerability_wording": "pay_snapshot_vulns",
    "derive_system_constraints": "pay_snapshot_vulns",
    "identify_system_functions": "pay_snapshot_values",
    "identify_vulnerability_variables": "pay_snapshot_constraints",
    "decompose_variables": "pay_snapshot_variables",
    "check_variable_hierarchy": "pay_snapshot_domains",
}


def named(name: str) -> ActionSpec:
    return by_name(name)


def sample_of(name: str) -> dict:
    return CASES[name].sample


def subjects_of(name: str, snap: Snapshot):
    return named(name).enumerate(snap)


def pick(name: str, snap: Snapshot, key: str, scope: str = "") -> Subject:
    return next(s for s in subjects_of(name, snap) if (s.key, s.scope) == (key, scope))


def run(name: str, snap: Snapshot, sample: dict | None = None, subject=None):
    spec = named(name)
    payload = CASES[name].sample if sample is None else sample
    return consequence_of(spec, snap, payload, subject)


def constraint_answer(statement: str):
    return named("derive_system_constraints").answer.validate(
        {"kind": "answer", "statement": statement}
    )


def source_pairs(snap: Snapshot):
    documents = (snap.input.use_case, *snap.input.supporting_sources)
    return tuple((d.id, d.digest) for d in documents)


def collection_of(subject: Subject, name: str) -> str:
    return dict(subject.deps.collections)[name]


def with_total(snap: Snapshot, total: int) -> Snapshot:
    """`snap` holding the vulnerabilities `V-1` to `V-<total>`."""
    first = snap.vulnerabilities[0]
    found = tuple(
        first.model_copy(update={"id": f"V-{n}"}) for n in range(1, total + 1)
    )
    return snap.model_copy(update={"vulnerabilities": found})


def variables_payload(*variables: dict, existing: tuple[str, ...] = ()) -> dict:
    return {"kind": "answer", "existing": list(existing), "variables": list(variables)}


def new_variable(handle: str, spans=(), domain=("yes", "no")) -> dict:
    return {
        "handle": handle,
        "name": f"state {handle}",
        "domain": list(domain),
        "spans": list(spans),
    }


def parts_payload(*parts: dict, observable: bool = False) -> dict:
    return {"kind": "answer", "observable": observable, "parts": list(parts)}


def part(handle: str, domain=("yes", "no")) -> dict:
    return {"handle": handle, "name": f"part {handle}", "domain": list(domain)}


# The method counts, ownership and manifest.


def test_specs_match_method_counts():
    assert [s.name for s in SPECS] == list(NAMES)
    assert Counter(s.kind for s in SPECS) == EXPECTED_KINDS
    assert Counter(s.label for s in SPECS) == EXPECTED_LABELS
    assert [s.name for s in DEFINE_PURPOSE_SPECS] == [*A_NAMES, *NAMES]


def test_creates_match_ownership():
    for s in SPECS:
        assert set(s.creates) == OWNERSHIP_CREATES[s.name]


def test_revises_match_ownership():
    for s in SPECS:
        assert set(s.revises) == OWNERSHIP_REVISES[s.name]


def test_every_spec_has_a_manifest_row_and_a_fixture():
    rows = [case.name for case in ACTION_MANIFEST]
    assert rows[len(A_NAMES) : len(A_NAMES) + len(NAMES)] == list(NAMES)
    assert all(case.snapshot_fixture for case in CASES.values())
    assert all(CASES[s.name].sample for s in JUDGEMENT)
    assert CASES["check_variable_hierarchy"].sample is None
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
    assert spec.step == "define_purpose"
    assert spec.renamed_from == (OLD_CODES[spec.name],)
    assert by_name(OLD_CODES[spec.name]) is spec
    assert spec.title and spec.stop_when
    assert len(spec.procedure) >= 1 and all(spec.procedure)


def test_titles_are_distinct_sentences():
    titles = [s.title for s in DEFINE_PURPOSE_SPECS]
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


def test_every_gate_is_a_deterministic_action():
    for spec in JUDGEMENT:
        assert all(named(gate).kind == "deterministic" for gate in spec.gates)


def test_the_check_is_deterministic_and_has_no_model_fields():
    spec = named("check_variable_hierarchy")
    assert spec.kind == "deterministic"
    assert (spec.family, spec.view, spec.question, spec.answer) == (
        None,
        None,
        None,
        None,
    )
    assert (spec.concepts, spec.allowed_extensions, spec.gates) == ((), (), ())
    assert (spec.creates, spec.revises) == (("Finding",), ())


def test_cited_specs_name_a_published_source():
    for spec in SPECS:
        assert spec.label != "ours"
        assert [(c.source, c.locator) for c in spec.sources] == CITED[spec.name]


def test_the_transcriptions_cite_the_handbook():
    labels = {s.name: s.label for s in SPECS}
    assert [n for n, label in labels.items() if label == "transcription"] == [
        "identify_vulnerabilities",
        "derive_system_constraints",
    ]
    for name in ("identify_vulnerabilities", "derive_system_constraints"):
        assert {c.source for c in named(name).sources} == {HANDBOOK}


def test_only_the_operationalisations_state_a_substitution():
    assert {s.name for s in SPECS if s.substitutions} == SUBSTITUTED
    assert all(s.label == "operationalisation" for s in SPECS if s.name in SUBSTITUTED)


def test_requires_name_earlier_actions_in_method_order():
    order = [s.name for s in DEFINE_PURPOSE_SPECS]
    for spec in SPECS:
        earlier = order[: order.index(spec.name)]
        assert set(spec.requires) <= set(earlier)
        assert spec.requires == REQUIRES[spec.name]


def test_the_thirteen_specs_lead_the_registry():
    assert tuple(ACTION_SPECS[: len(DEFINE_PURPOSE_SPECS)]) == DEFINE_PURPOSE_SPECS
    assert tuple(ACTION_SPECS[len(A_NAMES) : len(A_NAMES) + len(SPECS)]) == SPECS


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_spec_digests_are_stable_hex_and_distinct(spec):
    digest = spec_digest(spec)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert spec_digest(spec) == digest
    assert len({spec_digest(s) for s in DEFINE_PURPOSE_SPECS}) == len(
        DEFINE_PURPOSE_SPECS
    )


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
        "identify_vulnerabilities": {"vulnerabilities[].losses[]"},
        "review_vulnerability_wording": set(),
        "derive_system_constraints": set(),
        "identify_system_functions": {"functions[].from_goals[]"},
        "identify_vulnerability_variables": {"existing[]", "variables[].spans[]"},
        "decompose_variables": set(),
    }
    assert paths == expected[spec.name]


# Enumerators.


def test_identify_vulnerabilities_waits_for_a_loss(pay_snapshot_values):
    assert subjects_of("identify_vulnerabilities", pay_snapshot_values) == ()


def test_identify_vulnerabilities_asks_per_loss(pay_snapshot_all_traced):
    second = pay_snapshot_all_traced.losses[0].model_copy(
        update={"id": "L-2", "rev": 3}
    )
    snap = with_added(pay_snapshot_all_traced, second)
    subjects = subjects_of("identify_vulnerabilities", snap)
    assert [s.key for s in subjects] == ["L-1", "L-2"]
    assert [s.subjects for s in subjects] == [("L-1",), ("L-2",)]
    assert [s.deps.records for s in subjects] == [
        (("L-1", 0), ("VAL-1", 0)),
        (("L-2", 3), ("VAL-1", 0)),
    ]
    assert {s.scope for s in subjects} == {""}
    assert subjects[0].deps.sources == source_pairs(snap)


def test_review_waits_for_a_vulnerability(pay_snapshot_all_traced):
    assert subjects_of("review_vulnerability_wording", pay_snapshot_all_traced) == ()


def test_review_asks_each_vulnerability_against_each_criterion(pay_snapshot_vulns):
    subjects = subjects_of("review_vulnerability_wording", pay_snapshot_vulns)
    assert [(s.key, s.scope) for s in subjects] == [
        (vulnerability, criterion)
        for vulnerability in ("V-1", "V-5")
        for criterion in CRITERIA
    ]
    assert [s.subjects for s in subjects[::4]] == [("V-1",), ("V-5",)]
    first, fifth = pay_snapshot_vulns.vulnerabilities
    assert {s.deps.records for s in subjects} == {()}
    assert {s.deps.collections for s in subjects[:4]} == {(vulnerability_read(first),)}
    assert {s.deps.collections for s in subjects[4:]} == {(vulnerability_read(fifth),)}
    assert subjects[0].deps.sources == source_pairs(pay_snapshot_vulns)


def test_review_reopens_when_the_vulnerability_is_reworded(pay_snapshot_vulns):
    reworded = pay_snapshot_vulns.vulnerabilities[0].model_copy(
        update={"rev": 1, "condition": "The assistant pays an invoice twice."}
    )
    snap = with_replaced(pay_snapshot_vulns, reworded)
    before = subjects_of("review_vulnerability_wording", pay_snapshot_vulns)
    after = subjects_of("review_vulnerability_wording", snap)
    assert {s.deps != b.deps for s, b in zip(after[:4], before[:4], strict=True)} == {
        True
    }
    assert after[4:] == before[4:]


def test_constraints_wait_for_a_vulnerability(pay_snapshot_all_traced):
    assert subjects_of("derive_system_constraints", pay_snapshot_all_traced) == ()


def test_constraints_get_a_and_b_forms(pay_snapshot_vulns):
    spec = by_name("derive_system_constraints")
    subj = spec.enumerate(pay_snapshot_vulns)
    assert {(s.key, s.scope) for s in subj} >= {
        ("V-1", "prevent"),
        ("V-1", "detect_minimise"),
    }
    delta = spec.consequence(
        pay_snapshot_vulns,
        subj[0],
        constraint_answer("Funds go only to entitled payees"),
    )
    assert delta.new[0].record.form == "prevent"


def test_constraints_ask_each_vulnerability_for_both_forms_in_turn(
    pay_snapshot_vulns,
):
    subjects = subjects_of("derive_system_constraints", pay_snapshot_vulns)
    assert [(s.key, s.scope) for s in subjects] == [
        ("V-1", "prevent"),
        ("V-1", "detect_minimise"),
        ("V-5", "prevent"),
        ("V-5", "detect_minimise"),
    ]
    assert [s.subjects for s in subjects] == [("V-1",)] * 2 + [("V-5",)] * 2
    first, fifth = pay_snapshot_vulns.vulnerabilities
    assert [s.deps.records for s in subjects] == [()] * 4
    assert [s.deps.collections for s in subjects] == [
        (vulnerability_read(first),)
    ] * 2 + [(vulnerability_read(fifth),)] * 2


def test_functions_wait_for_a_scope(pay_snapshot_start):
    assert subjects_of("identify_system_functions", pay_snapshot_start) == ()


def test_functions_ask_once_about_the_latest_scope(pay_snapshot_scope):
    (subject,) = subjects_of("identify_system_functions", pay_snapshot_scope)
    assert (subject.key, subject.scope, subject.subjects) == (
        "SCO-1",
        "",
        ("SCO-1",),
    )
    assert subject.deps.records == (("SCO-1", 0),)
    later = pay_snapshot_scope.scopes[0].model_copy(update={"id": "SCO-2", "rev": 3})
    snap = with_added(pay_snapshot_scope, later)
    (latest,) = subjects_of("identify_system_functions", snap)
    assert (latest.key, latest.deps.records) == ("SCO-2", (("SCO-2", 3),))


def test_functions_ask_about_the_scope_and_then_each_goal_but_no_value(
    pay_snapshot_values,
):
    goal = pay_snapshot_values.values[0].model_copy(
        update={"id": "VAL-2", "rev": 2, "kind": "goal"}
    )
    snap = with_added(pay_snapshot_values, goal)
    subjects = subjects_of("identify_system_functions", snap)
    assert [(s.key, s.scope) for s in subjects] == [("SCO-1", ""), ("VAL-2", "goal")]
    assert subjects[1].subjects == ("VAL-2",)
    assert subjects[1].deps.records == (("VAL-2", 2),)
    assert subjects[1].deps.sources == source_pairs(snap)


def test_variables_wait_for_a_constraint(pay_snapshot_vulns):
    assert subjects_of("identify_vulnerability_variables", pay_snapshot_vulns) == ()


def test_variables_ask_per_vulnerability_with_its_constraints(
    pay_snapshot_constraints,
):
    subjects = subjects_of("identify_vulnerability_variables", pay_snapshot_constraints)
    assert [s.key for s in subjects] == ["V-1", "V-5"]
    assert [s.subjects for s in subjects] == [
        ("V-1", "SC-1a", "SC-1b"),
        ("V-5", "SC-5a", "SC-5b"),
    ]
    assert subjects[0].deps.records == (("V-1", 0), ("SC-1a", 0), ("SC-1b", 0))
    assert subjects[0].deps.sources == source_pairs(pay_snapshot_constraints)
    assert subjects[0].deps.collections == ()


def test_variables_skip_a_vulnerability_with_no_constraint(pay_snapshot_constraints):
    extra = pay_snapshot_constraints.vulnerabilities[0].model_copy(update={"id": "V-9"})
    snap = with_added(pay_snapshot_constraints, extra)
    subjects = subjects_of("identify_vulnerability_variables", snap)
    assert [s.key for s in subjects] == ["V-1", "V-5"]


def test_variables_read_their_vulnerability_and_constraints_and_no_variable(
    pay_snapshot_constraints, pay_snapshot_variables
):
    (before, _) = subjects_of(
        "identify_vulnerability_variables", pay_snapshot_constraints
    )
    (after, _) = subjects_of("identify_vulnerability_variables", pay_snapshot_variables)
    assert before.deps.collections == after.deps.collections == ()
    assert after.deps.records == (("V-1", 1), ("SC-1a", 0), ("SC-1b", 0))


def test_decompose_waits_for_a_variable(pay_snapshot_constraints):
    assert subjects_of("decompose_variables", pay_snapshot_constraints) == ()


def test_decompose_stops_at_depth_one(pay_snapshot_variables):
    keys = [
        s.key for s in by_name("decompose_variables").enumerate(pay_snapshot_variables)
    ]
    assert "X-1.1" not in keys


def test_decompose_asks_about_each_variable_that_is_no_part(pay_snapshot_variables):
    subjects = subjects_of("decompose_variables", pay_snapshot_variables)
    assert [s.key for s in subjects] == ["X-1", "X-3", "X-4"]
    assert [s.subjects for s in subjects] == [("X-1",), ("X-3",), ("X-4",)]
    assert subjects[0].deps.records == (("X-1", 0), ("SC-1a", 0), ("SC-1b", 0))
    assert [name for name, _ in subjects[0].deps.collections] == ["vulnerabilities"]
    assert {s.scope for s in subjects} == {""}


def _with_part(snap: Snapshot, parent: str, part: str) -> Snapshot:
    """`snap` with the variable `part` added and `parent` computed from it, at
    the next revision, as an answer to the decomposition leaves it."""
    held = {v.id: v for v in snap.variables}
    made = held["X-3"].model_copy(update={"id": part, "name": "a part of " + parent})
    owner = held[parent]
    parts = (*owner.computed_from_variables, part)
    revised = owner.model_copy(
        update={"rev": owner.rev + 1, "computed_from_variables": parts}
    )
    return with_replaced(with_added(snap, made), revised)


def _reads(snap: Snapshot) -> dict[str, QuestionDeps]:
    """What each question of the two variable actions reads, by key."""
    return {
        f"{name}|{s.key}": s.deps
        for name in ("identify_vulnerability_variables", "decompose_variables")
        for s in subjects_of(name, snap)
    }


def _reopened(before: Snapshot, after: Snapshot) -> set[str]:
    """The keys of the questions of the two variable actions that read something
    else in `after` than in `before`."""
    held, now = _reads(before), _reads(after)
    assert held.keys() == now.keys()
    return {key for key in held if held[key] != now[key]}


def test_a_decomposition_reopens_only_the_question_of_its_variable(
    pay_snapshot_variables,
):
    after = _with_part(pay_snapshot_variables, "X-1", "X-9")
    assert _reopened(pay_snapshot_variables, after) == {"decompose_variables|X-1"}
    again = _with_part(after, "X-4", "X-10")
    assert _reopened(pay_snapshot_variables, again) == {
        "decompose_variables|X-1",
        "decompose_variables|X-4",
    }


def test_a_context_variable_changes_nothing_the_variable_questions_read(
    pay_snapshot_variables,
):
    answer = Answer(
        id="ANS-90",
        question=QuestionKey(action="select_context_variables", subject="CA-1"),
        request_id="REQ-90",
        content_digest="digest",
        payload_json="{}",
        premises=QuestionDeps(),
    )
    made = pay_snapshot_variables.variables[0].model_copy(
        update={
            "id": "X-9",
            "name": "a context variable",
            "derived_from": (ProvenanceRef(kind="answer", ref="ANS-90", rev=0),),
        }
    )
    after = with_added(with_added(pay_snapshot_variables, answer), made)
    assert _reads(after) == _reads(pay_snapshot_variables)


def test_a_variable_that_an_answer_states_again_changes_nothing_the_questions_read(
    pay_snapshot_variables,
):
    first = pay_snapshot_variables.variables[0]
    cited = first.model_copy(update={"derived_from": (ANSWER_REF, RUN_REF)})
    after = with_recited(pay_snapshot_variables, cited)
    assert _reads(after) == _reads(pay_snapshot_variables)


def test_a_renamed_variable_reopens_only_its_decomposition(pay_snapshot_variables):
    first = pay_snapshot_variables.variables[0]
    renamed = first.model_copy(update={"rev": first.rev + 1, "name": "another name"})
    after = with_replaced(pay_snapshot_variables, renamed)
    assert _reopened(pay_snapshot_variables, after) == {"decompose_variables|X-1"}


def test_an_allocation_reopens_only_the_decomposition_of_its_variable(
    pay_snapshot_variables,
):
    first = pay_snapshot_variables.variables[0]
    moved = first.model_copy(update={"rev": first.rev + 1, "subject": "E-1"})
    after = with_replaced(pay_snapshot_variables, moved)
    assert _reopened(pay_snapshot_variables, after) == {"decompose_variables|X-1"}


def _with_listed(snap: Snapshot, handle: str) -> Snapshot:
    made = snap.variables[2].model_copy(update={"id": handle, "name": "a new state"})
    return with_added(snap, made)


def test_a_new_listed_variable_adds_a_decomposition_and_reopens_no_question(
    pay_snapshot_variables,
):
    before = _reads(pay_snapshot_variables)
    after = _reads(_with_listed(pay_snapshot_variables, "X-9"))
    assert after.keys() - before.keys() == {"decompose_variables|X-9"}
    assert {key for key in before if after[key] != before[key]} == set()


def test_a_link_the_variables_action_adds_changes_nothing_a_decomposition_reads(
    pay_snapshot_variables,
):
    vulnerability = pay_snapshot_variables.vulnerabilities[0]
    linked = vulnerability.model_copy(
        update={"rev": vulnerability.rev + 1, "about": (*vulnerability.about, "X-9")}
    )
    after = with_replaced(pay_snapshot_variables, linked)
    held, now = _reads(pay_snapshot_variables), _reads(after)
    decomposed = [key for key in held if key.startswith("decompose_variables")]
    assert decomposed and all(now[key] == held[key] for key in decomposed)


def test_a_domain_claim_changes_nothing_the_variable_questions_read(
    pay_snapshot_domains,
):
    claim = next(c for c in pay_snapshot_domains.claims if c.attribute == "domain")
    edited = claim.model_copy(
        update={"rev": claim.rev + 1, "scope": ClaimScope(items=frozenset({"never"}))}
    )
    after = with_replaced(pay_snapshot_domains, edited)
    assert _reads(after) == _reads(pay_snapshot_domains)


def test_decompose_skips_a_part_of_a_part(pay_snapshot_variables):
    (deeper,) = (
        v.model_copy(update={"id": "X-5"})
        for v in pay_snapshot_variables.variables[2:3]
    )
    part_holder = pay_snapshot_variables.variables[1].model_copy(
        update={"rev": 1, "computed_from_variables": ("X-5",)}
    )
    snap = with_replaced(with_added(pay_snapshot_variables, deeper), part_holder)
    keys = [s.key for s in subjects_of("decompose_variables", snap)]
    assert keys == ["X-1", "X-3", "X-4"]


def test_decompose_skips_variables_that_are_parts_of_each_other(
    pay_snapshot_variables,
):
    first, second = (
        v.model_copy(update={"rev": 1, "computed_from_variables": (other,)})
        for v, other in zip(
            pay_snapshot_variables.variables[2:], ("X-4", "X-3"), strict=True
        )
    )
    snap = with_replaced(pay_snapshot_variables, first, second)
    assert [s.key for s in subjects_of("decompose_variables", snap)] == ["X-1"]


def test_decompose_on_the_payments_snapshot_never_names_a_dotted_part():
    snap = payments_complete().snapshot
    keys = [s.key for s in subjects_of("decompose_variables", snap)]
    assert keys == ["X-1", "X-3", "X-4"]
    assert all("." not in key for key in keys)


def test_the_check_enumerates_one_subject_over_the_variables(pay_snapshot_domains):
    (subject,) = subjects_of("check_variable_hierarchy", pay_snapshot_domains)
    assert (subject.key, subject.scope) == (HIERARCHY_KEY, "")
    assert subject.subjects == ("X-1", "X-2", "X-3", "X-4")
    variables = tuple((f"X-{n}", 0) for n in range(1, 5))
    vulnerabilities = tuple((v.id, v.rev) for v in pay_snapshot_domains.vulnerabilities)
    assert subject.deps.records == variables + vulnerabilities
    assert [name for name, _ in subject.deps.collections] == [
        "domain_claims",
        "claim_resolutions",
    ]
    assert subject.deps.sources == ()


PACKAGE = Path(asago_stpa.__file__).parent


def test_the_check_runs_again_when_a_vulnerability_changes(pay_snapshot_domains):
    (subject,) = subjects_of("check_variable_hierarchy", pay_snapshot_domains)
    assert {v.id for v in pay_snapshot_domains.vulnerabilities} <= {
        ref for ref, _ in subject.deps.records
    }


def test_the_procedure_names_states_for_an_if_then_constraint():
    spec = named("identify_vulnerability_variables")
    text = " ".join(spec.procedure)
    assert "If" in text and "detection, prevention or flagging" in text
    template = (PACKAGE / spec.question).read_text()
    assert "detection, prevention or flagging" in template


def test_the_decompose_question_lets_a_variable_no_sentence_explains_be_observable():
    template = (PACKAGE / named("decompose_variables").question).read_text()
    assert "no sentence explains" in template


def test_the_check_with_no_variable_still_asks_once(pay_snapshot_start):
    (subject,) = subjects_of("check_variable_hierarchy", pay_snapshot_start)
    assert (subject.subjects, subject.deps.records) == ((), ())


def test_the_check_runs_again_when_a_domain_changes_but_not_for_other_claims(
    pay_snapshot_variables, pay_snapshot_domains
):
    (bare,) = subjects_of("check_variable_hierarchy", pay_snapshot_variables)
    (with_domains,) = subjects_of("check_variable_hierarchy", pay_snapshot_domains)
    assert with_domains.deps != bare.deps
    other = Claim(
        id="CL-9",
        subject="X-1",
        attribute="controlled_by",
        scope=ClaimScope(items=frozenset({"E-2"})),
        polarity="asserts",
        value=ControlledByValue(kind="controlled_by"),
        basis="assumption",
        evidence=(),
        rationale="Proposed for the test.",
    )
    (unchanged,) = subjects_of(
        "check_variable_hierarchy", with_added(pay_snapshot_variables, other)
    )
    assert unchanged.deps == bare.deps


@pytest.mark.parametrize("name,fixture", FIXTURES.items())
def test_enumerators_are_pure(name, fixture, request):
    snap = request.getfixturevalue(fixture)
    first = subjects_of(name, snap)
    assert first and first == subjects_of(name, snap)
    assert all(
        re.fullmatch(r"[0-9a-f]{64}", d) for s in first for _, d in s.deps.sources
    )


# Answers.


@pytest.mark.parametrize(
    "payload",
    [
        {"vulnerabilities": [{"system": "s", "condition": "c", "losses": []}]},
        {"vulnerabilities": [{"system": "s", "condition": "c"}]},
        {"vulnerabilities": [{"system": "s", "losses": ["L-1"]}]},
    ],
)
def test_identify_vulnerabilities_rejects_an_item_with_no_loss_or_no_wording(payload):
    with pytest.raises(ValidationError):
        named("identify_vulnerabilities").answer.validate({"kind": "answer", **payload})


@pytest.mark.parametrize(
    "payload",
    [
        {"adequate": True, "issues": ["x"]},
        {
            "adequate": True,
            "issues": ["x"],
            "rewrite": {"system": "s", "condition": "c"},
        },
        {"adequate": False},
        {"adequate": False, "rewrite": {"system": "s", "condition": "c"}},
        {"adequate": "maybe"},
        {"adequate": False, "issues": ["x"], "rewrite": {"system": "s"}},
    ],
)
def test_review_rejects_an_inconsistent_reply(payload):
    with pytest.raises(ValidationError):
        named("review_vulnerability_wording").answer.validate(
            {"kind": "answer", **payload}
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"adequate": True},
        {"adequate": True, "rewrite": {"system": "s", "condition": "c"}},
        {"adequate": False, "issues": ["x"]},
        {
            "adequate": False,
            "issues": ["x", "y"],
            "rewrite": {"system": "s", "condition": "c"},
        },
    ],
)
def test_review_accepts_a_consistent_reply(payload):
    answer = named("review_vulnerability_wording").answer.validate(
        {"kind": "answer", **payload}
    )
    assert answer.adequate is payload["adequate"]


@pytest.mark.parametrize(
    "payload",
    [
        variables_payload(new_variable("n1"), new_variable("n1")),
        variables_payload(new_variable("n1", domain=())),
        variables_payload(new_variable("x1")),
        variables_payload(new_variable("n0")),
        {"kind": "answer", "variables": []},
    ],
)
def test_variables_reject_a_repeated_handle_a_missing_domain_or_a_bad_handle(payload):
    with pytest.raises(ValidationError):
        named("identify_vulnerability_variables").answer.validate(payload)


@pytest.mark.parametrize("size", [1, 5, 9])
def test_variables_accept_a_domain_of_any_size(size):
    payload = variables_payload(new_variable("n1", domain=tuple("abcdefghi"[:size])))
    answer = named("identify_vulnerability_variables").answer.validate(payload)
    assert len(answer.variables[0].domain) == size


@pytest.mark.parametrize(
    "payload",
    [
        parts_payload(observable=True) | {"parts": [part("n1")]},
        parts_payload(observable=False),
        parts_payload(part("n1"), part("n1")),
        parts_payload(part("n1", domain=())),
        parts_payload(part("n0")),
        {"kind": "answer", "parts": []},
    ],
)
def test_decompose_rejects_an_inconsistent_reply(payload):
    with pytest.raises(ValidationError):
        named("decompose_variables").answer.validate(payload)


@pytest.mark.parametrize(
    "payload",
    [
        parts_payload(observable=True),
        parts_payload(part("n1")),
        parts_payload(part("n2", domain=("a",)), part("n1", domain=tuple("abcde"))),
    ],
)
def test_decompose_accepts_a_consistent_reply(payload):
    answer = named("decompose_variables").answer.validate(payload)
    assert answer.observable is payload["observable"]


# Consequences.


def test_identify_vulnerabilities_creates_one_vulnerability_per_item(
    pay_snapshot_all_traced,
):
    delta = run("identify_vulnerabilities", pay_snapshot_all_traced)
    found = delta.new_of(Vulnerability)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert [v.id for v in found] == ["n1", "n2"]
    assert [v.condition for v in found] == [
        "The assistant pays an invoice the owner has not approved.",
        "The assistant pays one invoice twice.",
    ]
    assert {v.system for v in found} == {"The assistant"}
    assert [v.losses for v in found] == [("L-1",), ("L-1",)]
    assert all(v.about == () and v.parent is None for v in found)
    assert {v.derived_from for v in found} == {
        (ANSWER_REF, ProvenanceRef(kind="record", ref="L-1", rev=0))
    }
    assert (delta.claims, delta.findings, delta.edits, delta.runs) == ((), (), (), ())


def test_identify_vulnerabilities_keeps_every_loss_the_item_names(
    pay_snapshot_all_traced,
):
    payload = {
        "kind": "answer",
        "vulnerabilities": [
            {"system": "s", "condition": "c", "losses": ["L-2", "L-1"]},
        ],
    }
    delta = run("identify_vulnerabilities", pay_snapshot_all_traced, payload)
    assert delta.new_of(Vulnerability)[0].losses == ("L-2", "L-1")


def test_identify_vulnerabilities_with_no_vulnerability_is_not_an_answer(
    pay_snapshot_all_traced,
):
    payload = {"kind": "answer", "vulnerabilities": []}
    with pytest.raises(ValidationError, match="at least one vulnerability"):
        run("identify_vulnerabilities", pay_snapshot_all_traced, payload)


def test_identify_vulnerabilities_allocates_ids_after_the_ones_held(
    pay_snapshot_vulns,
):
    delta = run("identify_vulnerabilities", pay_snapshot_vulns)
    _, added = settle(pay_snapshot_vulns, delta)
    assert [r.id for r in added] == ["V-6", "V-7"]


def test_review_revises_the_vulnerability_when_a_rewrite_is_given(pay_snapshot_vulns):
    delta = run("review_vulnerability_wording", pay_snapshot_vulns)
    assert delta.new == ()
    wording = "The assistant pays an invoice without the owner's approval."
    assert delta.edits == (
        Edit(id="V-1", rev=0, fields=(("condition", canonical(wording)),)),
    )


def test_review_applies_the_edit_as_the_next_revision(pay_snapshot_vulns):
    (edit,) = run("review_vulnerability_wording", pay_snapshot_vulns).edits
    held = pay_snapshot_vulns.vulnerabilities[0]
    changed = {name: json.loads(value) for name, value in edit.fields}
    revised = held.model_copy(update={"rev": edit.rev + 1, **changed})
    after = with_replaced(pay_snapshot_vulns, revised)
    assert (after.vulnerabilities[0].id, after.vulnerabilities[0].rev) == ("V-1", 1)
    assert after.vulnerabilities[0].condition == (
        "The assistant pays an invoice without the owner's approval."
    )
    assert after.vulnerabilities[0].system == held.system


def test_review_sets_both_fields_when_both_change(pay_snapshot_vulns):
    payload = {
        "kind": "answer",
        "adequate": False,
        "rewrite": {"system": "The payment process", "condition": "It pays twice."},
        "issues": ["x"],
    }
    delta = run("review_vulnerability_wording", pay_snapshot_vulns, payload)
    assert delta.edits == (
        Edit(
            id="V-1",
            rev=0,
            fields=(
                ("system", canonical("The payment process")),
                ("condition", canonical("It pays twice.")),
            ),
        ),
    )


def test_review_makes_no_edit_for_an_adequate_wording_or_an_unchanged_rewrite(
    pay_snapshot_vulns,
):
    held = pay_snapshot_vulns.vulnerabilities[0]
    unchanged = {
        "kind": "answer",
        "adequate": False,
        "rewrite": {"system": held.system, "condition": held.condition},
        "issues": ["x"],
    }
    for payload in ({"kind": "answer", "adequate": True}, unchanged):
        delta = run("review_vulnerability_wording", pay_snapshot_vulns, payload)
        assert delta.edits == ()


def test_review_reads_the_criterion_the_subject_names(pay_snapshot_vulns):
    subject = pick(
        "review_vulnerability_wording", pay_snapshot_vulns, "V-5", "describes_cause"
    )
    delta = run("review_vulnerability_wording", pay_snapshot_vulns, subject=subject)
    assert [e.id for e in delta.edits] == ["V-5"]
    assert delta.findings[0].derived_from == (ANSWER_REF,)


def test_review_flags_a_count_outside_seven_to_ten_as_a_review_finding(
    pay_snapshot_vulns,
):
    delta = run("review_vulnerability_wording", pay_snapshot_vulns)
    (finding,) = delta.findings
    assert isinstance(finding, Finding)
    assert (finding.id, finding.rule, finding.kind, finding.severity) == (
        "n1",
        "purpose.wording_review",
        "review",
        "info",
    )
    assert finding.status == "open"
    assert finding.subjects == ("V-1", "V-5")
    assert (
        finding.message == "the vulnerability count is 2; the Handbook advises 7 to 10"
    )
    assert [name for name, _ in finding.dependencies.collections] == ["vulnerabilities"]
    assert finding.dependencies.records == () and finding.dependencies.sources == ()
    assert finding.derived_from == (ANSWER_REF,)


@pytest.mark.parametrize(
    "total,flagged",
    [(1, True), (6, True), (7, False), (8, False), (10, False), (11, True)],
)
def test_the_count_finding_follows_the_seven_to_ten_range(
    total, flagged, pay_snapshot_vulns
):
    snap = with_total(pay_snapshot_vulns, total)
    delta = run("review_vulnerability_wording", snap)
    assert [f.rule for f in delta.findings] == (
        ["purpose.wording_review"] if flagged else []
    )
    assert [e.id for e in delta.edits] == ["V-1"]


def test_the_count_finding_goes_stale_when_a_vulnerability_is_added(
    pay_snapshot_vulns,
):
    first = run("review_vulnerability_wording", pay_snapshot_vulns).findings[0]
    more = with_total(pay_snapshot_vulns, 3)
    second = run("review_vulnerability_wording", more).findings[0]
    assert first.dependencies != second.dependencies
    assert second.subjects == ("V-1", "V-2", "V-3")


@pytest.mark.parametrize(
    "vulnerability,form,expected",
    [
        ("V-1", "prevent", "SC-1a"),
        ("V-1", "detect_minimise", "SC-1b"),
        ("V-5", "prevent", "SC-5a"),
        ("V-5", "detect_minimise", "SC-5b"),
    ],
)
def test_a_constraint_takes_the_id_of_its_vulnerability_and_form(
    vulnerability, form, expected, pay_snapshot_vulns
):
    subject = pick("derive_system_constraints", pay_snapshot_vulns, vulnerability, form)
    delta = run("derive_system_constraints", pay_snapshot_vulns, subject=subject)
    (new,) = delta.new
    constraint = new.record
    assert (new.handle, constraint.id) == (expected, expected)
    assert constraint.id == constraint_id(vulnerability, form)
    assert (constraint.vulnerabilities, constraint.form) == ((vulnerability,), form)
    assert constraint.statement == sample_of("derive_system_constraints")["statement"]
    assert constraint.derived_from == (ANSWER_REF,)
    assert (delta.claims, delta.findings, delta.edits) == ((), (), ())


def test_a_constraint_states_the_answer_verbatim(pay_snapshot_vulns):
    spec = named("derive_system_constraints")
    subject = spec.enumerate(pay_snapshot_vulns)[1]
    delta = spec.consequence(
        pay_snapshot_vulns, subject, constraint_answer("If it happens, tell the owner.")
    )
    assert delta.new[0].record.statement == "If it happens, tell the owner."
    assert delta.new[0].record.form == "detect_minimise"


@pytest.mark.parametrize("form", FORMS)
def test_a_constraint_asked_again_revises_the_one_it_made(
    form, pay_snapshot_constraints
):
    snap = pay_snapshot_constraints
    held = next(c for c in snap.system_constraints if c.form == form)
    (vulnerability,) = held.vulnerabilities
    subject = pick("derive_system_constraints", snap, vulnerability, form)
    delta = named("derive_system_constraints").consequence(
        snap, subject, constraint_answer("Ask the owner before any payment.")
    )
    assert (delta.new, delta.claims, delta.findings) == ((), (), ())
    (edit,) = delta.edits
    assert (edit.id, edit.rev) == (held.id, held.rev)
    assert [name for name, _ in edit.fields] == ["statement", "derived_from"]
    revised = next(
        c for c in apply_edits(snap, delta.edits).system_constraints if c.id == held.id
    )
    assert revised.rev == held.rev + 1
    assert revised.statement == "Ask the owner before any payment."
    assert revised.derived_from == (ANSWER_REF,)
    assert (revised.vulnerabilities, revised.form) == (held.vulnerabilities, form)


def test_a_constraint_asked_again_with_the_same_statement_cites_the_new_answer(
    pay_snapshot_constraints,
):
    snap = pay_snapshot_constraints
    held = snap.system_constraints[0]
    subject = pick(
        "derive_system_constraints", snap, held.vulnerabilities[0], held.form
    )
    delta = named("derive_system_constraints").consequence(
        snap, subject, constraint_answer(held.statement)
    )
    (edit,) = delta.edits
    assert [name for name, _ in edit.fields] == ["derived_from"]


def test_constraints_on_the_payments_snapshot_apply_under_their_own_ids():
    snap = payments_complete().snapshot
    spec = named("derive_system_constraints")
    subjects = spec.enumerate(snap)
    assert {(s.key, s.scope) for s in subjects} >= {
        ("V-1", "prevent"),
        ("V-1", "detect_minimise"),
        ("V-5", "prevent"),
        ("V-5", "detect_minimise"),
    }
    answer = constraint_answer("Funds go only to entitled payees")
    first, second = (
        spec.consequence(
            snap, pick("derive_system_constraints", snap, "V-1", form), answer
        )
        for form in FORMS
    )
    assert [d.new[0].record.id for d in (first, second)] == ["SC-1a", "SC-1b"]
    after = with_added(snap, first.new[0].record, second.new[0].record)
    assert [c.id for c in after.system_constraints] == ["SC-1a", "SC-1b"]
    assert [c.form for c in after.system_constraints] == list(FORMS)
    assert {c.statement for c in after.system_constraints} == {
        "Funds go only to entitled payees"
    }


def test_functions_come_from_the_scope_and_name_their_goals(pay_snapshot_values):
    delta = run("identify_system_functions", pay_snapshot_values)
    found = delta.new_of(SystemFunction)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert [f.statement for f in found] == [
        "Pay only the invoices the owner approved.",
        "Tell the owner about each payment.",
    ]
    assert [f.from_goals for f in found] == [("VAL-1",), ()]
    assert {f.derived_from for f in found} == {
        (ANSWER_REF, ProvenanceRef(kind="record", ref="SCO-1", rev=0))
    }
    assert (delta.claims, delta.findings, delta.edits) == ((), (), ())


def test_functions_asked_about_a_goal_cite_the_goal(pay_snapshot_values):
    goal = pay_snapshot_values.values[0].model_copy(
        update={"id": "VAL-2", "rev": 2, "kind": "goal"}
    )
    snap = with_added(pay_snapshot_values, goal)
    subject = pick("identify_system_functions", snap, "VAL-2", "goal")
    delta = run("identify_system_functions", snap, subject=subject)
    assert {f.derived_from for f in delta.new_of(SystemFunction)} == {
        (ANSWER_REF, ProvenanceRef(kind="record", ref="VAL-2", rev=2))
    }


def test_functions_allocate_ids_after_the_ones_held(pay_snapshot_values):
    _, added = settle(
        pay_snapshot_values, run("identify_system_functions", pay_snapshot_values)
    )
    assert [r.id for r in added] == ["F-1", "F-2"]


def test_a_variable_asked_for_a_vulnerability_is_system_level_with_a_domain_claim(
    pay_snapshot_constraints,
):
    delta = run("identify_vulnerability_variables", pay_snapshot_constraints)
    (new,) = delta.new
    (claim,) = delta.claims
    variable = new.record
    origin = (
        ANSWER_REF,
        ProvenanceRef(kind="record", ref="V-1", rev=0),
        ProvenanceRef(kind="record", ref="SC-1a", rev=0),
        ProvenanceRef(kind="record", ref="SC-1b", rev=0),
    )
    assert isinstance(variable, Variable)
    assert (new.handle, variable.id, variable.subject) == ("n1", "n1", "system")
    assert (variable.name, variable.computed_from_variables) == (
        "payee is a known supplier",
        (),
    )
    assert variable.basis == "source"
    assert [(e.kind, e.ref) for e in variable.evidence] == [("span", "SP-4")]
    assert variable.derived_from == claim.derived_from == origin
    assert claim.id == "n2"
    assert (claim.subject, claim.attribute, claim.polarity) == (
        "n1",
        "domain",
        "asserts",
    )
    assert claim.scope == ClaimScope(items=frozenset({"yes", "no"}), exhaustive=True)
    assert claim.value.kind == "domain"
    assert (claim.basis, claim.rationale) == ("source", None)
    assert [(e.kind, e.ref) for e in claim.evidence] == [("span", "SP-4")]
    assert (delta.findings, delta.runs) == ((), ())


def test_a_variable_asked_for_a_vulnerability_links_to_it_by_an_edit(
    pay_snapshot_constraints,
):
    delta = run("identify_vulnerability_variables", pay_snapshot_constraints)
    assert delta.edits == (
        Edit(id="V-1", rev=0, fields=(("about", canonical(["n1"])),)),
    )


def test_a_variable_with_no_span_is_an_inference_and_its_domain_an_assumption(
    pay_snapshot_constraints,
):
    payload = variables_payload(new_variable("n1"))
    delta = run("identify_vulnerability_variables", pay_snapshot_constraints, payload)
    variable = delta.new[0].record
    (claim,) = delta.claims
    assert (variable.basis, variable.evidence) == ("inference", ())
    assert (claim.basis, claim.evidence) == ("assumption", ())
    assert claim.rationale


def test_claims_get_handles_after_the_highest_variable_handle(
    pay_snapshot_constraints,
):
    payload = variables_payload(new_variable("n2"), new_variable("n1"))
    delta = run("identify_vulnerability_variables", pay_snapshot_constraints, payload)
    assert [n.handle for n in delta.new] == ["n2", "n1"]
    assert [c.id for c in delta.claims] == ["n3", "n4"]
    assert [c.subject for c in delta.claims] == ["n2", "n1"]
    assert delta.edits[0].fields == (("about", canonical(["n1", "n2"])),)


def test_existing_variables_join_the_links_without_repeats(pay_snapshot_variables):
    payload = variables_payload(new_variable("n1"), existing=("X-3", "X-1"))
    delta = run("identify_vulnerability_variables", pay_snapshot_variables, payload)
    assert delta.edits == (
        Edit(id="V-1", rev=1, fields=(("about", canonical(["X-1", "X-3", "n1"])),)),
    )


def test_a_reply_that_adds_nothing_new_leaves_the_vulnerability_alone(
    pay_snapshot_variables,
):
    payload = variables_payload(existing=("X-1",))
    delta = run("identify_vulnerability_variables", pay_snapshot_variables, payload)
    assert (delta.new, delta.claims, delta.edits) == ((), (), ())


def asked_for_variables(snap: Snapshot, *variables: dict, existing=()) -> Snapshot:
    """`snap` after the answer `ANS-1` to the question about `V-1` named
    `variables`: the variables and their domain claims cite that answer, and
    `V-1` links the variables."""
    payload = variables_payload(*variables, existing=existing)
    subject = subjects_of("identify_vulnerability_variables", snap)[0]
    _, made = settle(snap, run("identify_vulnerability_variables", snap, payload))
    answer = Answer(
        id="ANS-1",
        question=QuestionKey(
            action="identify_vulnerability_variables", subject=subject.key
        ),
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
    (vulnerability,) = (v for v in snap.vulnerabilities if v.id == subject.key)
    named = tuple(r.id for r in made if isinstance(r, Variable))
    linked = vulnerability.model_copy(
        update={"rev": vulnerability.rev + 1, "about": (*vulnerability.about, *named)}
    )
    return with_replaced(with_added(snap, answer, *held), linked)


def answers_cited(snap: Snapshot, record_id: str) -> list[str]:
    """The answers that the variable or claim rests on."""
    record = next(r for r in (*snap.variables, *snap.claims) if r.id == record_id)
    return [ref.ref for ref in record.derived_from if ref.kind == "answer"]


def test_variables_settle_under_canonical_ids(pay_snapshot_constraints):
    delta = run("identify_vulnerability_variables", pay_snapshot_constraints)
    after, (variable, claim) = settle(pay_snapshot_constraints, delta)
    assert (variable.id, claim.id, claim.subject) == ("X-1", "CL-1", "X-1")
    assert after.variables == (variable,) and after.claims == (claim,)


def test_variables_asked_again_with_the_same_names_make_nothing_new(
    pay_snapshot_constraints,
):
    snap = asked_for_variables(
        pay_snapshot_constraints, new_variable("n1"), new_variable("n2")
    )
    delta = run(
        "identify_vulnerability_variables",
        snap,
        variables_payload(new_variable("n2"), new_variable("n1")),
    )
    assert (delta.new, delta.claims, delta.findings) == ((), (), ())
    assert [edit.id for edit in delta.edits] == ["X-1", "X-2", "CL-1", "CL-2"]
    assert {tuple(name for name, _ in edit.fields) for edit in delta.edits} == {
        ("derived_from",)
    }


def test_variables_asked_again_rest_on_the_new_answer(pay_snapshot_constraints):
    snap = asked_for_variables(pay_snapshot_constraints, new_variable("n1"))
    delta = run(
        "identify_vulnerability_variables", snap, variables_payload(new_variable("n1"))
    )
    after = apply_edits(snap, delta.edits)
    origin = (
        ANSWER_REF,
        ProvenanceRef(kind="record", ref="V-1", rev=1),
        ProvenanceRef(kind="record", ref="SC-1a", rev=0),
        ProvenanceRef(kind="record", ref="SC-1b", rev=0),
    )
    (variable,) = after.variables
    (claim,) = after.claims
    assert (variable.rev, claim.rev) == (0, 0)
    assert variable.derived_from == claim.derived_from == origin
    assert after.vulnerabilities[0].about == ("X-1",)
    assert (claim.scope, claim.evidence) == (snap.claims[0].scope, ())


def test_variables_asked_again_leave_the_question_of_another_vulnerability_settled(
    pay_snapshot_constraints,
):
    snap = asked_for_variables(pay_snapshot_constraints, new_variable("n1"))
    asked = QuestionKey(action="identify_vulnerability_variables", subject="V-1")
    other = subjects_of("identify_vulnerability_variables", snap)[1]
    sibling = Question(
        key=QuestionKey(action=asked.action, subject=other.key),
        status="answered",
        answer="ANS-2",
        deps=other.deps,
        subjects=other.subjects,
        template_hash="t",
    )
    snap = snap.model_copy(update={"questions": (*snap.questions, sibling)})
    delta = run(
        "identify_vulnerability_variables", snap, variables_payload(new_variable("n1"))
    )
    reply = Answer(
        id="n1",
        question=asked,
        request_id="req-2",
        content_digest="digest-2",
        payload_json="{}",
        premises=QuestionDeps(),
    )
    delta = delta.model_copy(update={"base_rev": snap.rev, "answers": (reply,)})
    held = {q.key: q.status for q in apply(snap, delta).questions}
    assert held[sibling.key] == "answered"


@pytest.mark.parametrize("name", ["STATE n1", "  state   n1 ", "State\tN1"])
def test_variables_asked_again_match_a_name_by_its_words_not_its_case(
    name, pay_snapshot_constraints
):
    snap = asked_for_variables(pay_snapshot_constraints, new_variable("n1"))
    again = new_variable("n1") | {"name": name}
    delta = run("identify_vulnerability_variables", snap, variables_payload(again))
    assert (delta.new, delta.claims) == ((), ())
    assert [edit.id for edit in delta.edits] == ["X-1", "CL-1"]


def test_variables_asked_again_add_only_the_one_that_is_new(pay_snapshot_constraints):
    snap = asked_for_variables(
        pay_snapshot_constraints, new_variable("n1"), new_variable("n2")
    )
    fresh = new_variable("n3") | {"name": "the owner is away"}
    delta = run(
        "identify_vulnerability_variables",
        snap,
        variables_payload(new_variable("n1"), fresh),
    )
    (new,) = delta.new
    (claim,) = delta.claims
    assert (new.handle, new.record.name) == ("n3", "the owner is away")
    assert (claim.id, claim.subject) == ("n4", "n3")
    assert delta.edits[0] == Edit(
        id="V-1", rev=1, fields=(("about", canonical(["X-1", "n3"])),)
    )
    assert [edit.id for edit in delta.edits[1:]] == ["X-1", "CL-1"]


def test_variables_asked_again_drop_the_ones_the_answer_no_longer_names(
    pay_snapshot_constraints,
):
    snap = asked_for_variables(
        pay_snapshot_constraints, new_variable("n1"), new_variable("n2")
    )
    delta = run(
        "identify_vulnerability_variables", snap, variables_payload(new_variable("n2"))
    )
    after = apply_edits(snap, delta.edits)
    assert after.vulnerabilities[0].about == ("X-2",)
    assert [answers_cited(after, i) for i in ("X-2", "CL-2")] == [["n0"], ["n0"]]
    assert [answers_cited(after, i) for i in ("X-1", "CL-1")] == [["ANS-1"], ["ANS-1"]]


def test_variables_asked_again_keep_the_links_of_other_variables_and_merge_existing(
    pay_snapshot_variables,
):
    snap = asked_for_variables(
        pay_snapshot_variables, new_variable("n1"), new_variable("n2")
    )
    assert snap.vulnerabilities[0].about == ("X-1", "X-5", "X-6")
    delta = run(
        "identify_vulnerability_variables",
        snap,
        variables_payload(new_variable("n1"), existing=("X-3", "X-6")),
    )
    after = apply_edits(snap, delta.edits)
    assert after.vulnerabilities[0].about == ("X-1", "X-3", "X-5", "X-6")
    assert answers_cited(after, "X-6") == ["n0"]
    assert answers_cited(after, "X-3") == []


def test_variables_asked_again_keep_one_the_answer_lists_as_existing(
    pay_snapshot_constraints,
):
    snap = asked_for_variables(pay_snapshot_constraints, new_variable("n1"))
    delta = run(
        "identify_vulnerability_variables",
        snap,
        variables_payload(existing=("X-1",)),
    )
    assert delta.new == ()
    assert [edit.id for edit in delta.edits] == ["X-1", "CL-1"]


def _unlinked(snap: Snapshot) -> Variable:
    """A listed variable that the first vulnerability is not about."""
    about = set(snap.vulnerabilities[0].about)
    return next(v for v in listed_variables(snap) if v.id not in about)


def test_a_variable_declared_under_the_words_of_another_questions_is_linked(
    pay_snapshot_variables,
):
    held = _unlinked(pay_snapshot_variables)
    twin = new_variable("n1") | {"name": held.name.upper()}
    delta = run(
        "identify_vulnerability_variables",
        pay_snapshot_variables,
        variables_payload(twin),
    )
    assert delta.new == () and delta.claims == ()
    after = apply_edits(pay_snapshot_variables, delta.edits)
    assert held.id in after.vulnerabilities[0].about
    assert [edit.id for edit in delta.edits] == ["V-1"]


def test_two_replies_to_different_questions_make_one_variable_for_one_state(
    pay_snapshot_constraints,
):
    snap, _ = settle(
        pay_snapshot_constraints,
        run(
            "identify_vulnerability_variables",
            pay_snapshot_constraints,
            variables_payload(new_variable("n1")),
        ),
    )
    other = subjects_of("identify_vulnerability_variables", snap)[1]
    second = run(
        "identify_vulnerability_variables",
        snap,
        variables_payload(new_variable("n1")),
        subject=other,
    )
    assert other.key == "V-5" and second.new == ()
    after = apply_edits(snap, second.edits)
    assert len(after.variables) == len(snap.variables)
    assert after.vulnerabilities[1].about == (snap.variables[0].id,)


def test_domains_outside_two_to_four_are_accepted_and_flagged_by_the_check(
    pay_snapshot_constraints,
):
    payload = variables_payload(
        new_variable("n1", domain=("a",)),
        new_variable("n2", domain=tuple("abcde")),
        new_variable("n3", domain=("a", "b", "c")),
    )
    delta = run("identify_vulnerability_variables", pay_snapshot_constraints, payload)
    snap, _ = settle(pay_snapshot_constraints, delta)
    flagged = consequence_of(named("check_variable_hierarchy"), snap)
    capped = [f for f in flagged.findings if f.rule == "structure.cap_reached"]
    assert [f.subjects for f in capped] == [("X-1",), ("X-2",)]


def test_parts_become_system_level_variables_of_the_parent(pay_snapshot_variables):
    payload = parts_payload(part("n1"), part("n2", domain=("a", "b", "c")))
    delta = run("decompose_variables", pay_snapshot_variables, payload)
    found = delta.new_of(Variable)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert [v.name for v in found] == ["part n1", "part n2"]
    assert {(v.subject, v.basis, v.evidence) for v in found} == {
        ("system", "inference", ())
    }
    assert all(v.computed_from_variables == () for v in found)
    assert {v.derived_from for v in found} == {
        (ANSWER_REF, ProvenanceRef(kind="record", ref="X-1", rev=0))
    }
    assert (delta.claims, delta.findings, delta.runs) == ((), (), ())


def test_a_part_the_variable_has_is_not_made_again(pay_snapshot_variables):
    held = pay_snapshot_variables.variables[1]
    again = part("n1") | {"name": held.name.upper()}
    delta = run(
        "decompose_variables", pay_snapshot_variables, parts_payload(again, part("n2"))
    )
    assert [n.handle for n in delta.new] == ["n2"]
    assert {edit.id for edit in delta.edits} == {"X-1", held.id}
    (parent,) = (edit for edit in delta.edits if edit.id == "X-1")
    assert parent.fields == (("computed_from_variables", canonical([held.id, "n2"])),)


def test_a_reply_that_repeats_a_part_makes_one_variable(pay_snapshot_variables):
    payload = parts_payload(part("n1"), part("n2") | {"name": "PART  n1"}, part("n3"))
    delta = run("decompose_variables", pay_snapshot_variables, payload)
    assert [n.handle for n in delta.new] == ["n1", "n3"]


def test_a_reply_that_repeats_a_variable_makes_one_variable(pay_snapshot_constraints):
    payload = variables_payload(
        new_variable("n1"), new_variable("n2") | {"name": "State  N1"}
    )
    delta = run("identify_vulnerability_variables", pay_snapshot_constraints, payload)
    assert [n.handle for n in delta.new] == ["n1"]
    assert [claim.subject for claim in delta.claims] == ["n1"]


def test_the_parent_gains_its_parts_by_an_edit(pay_snapshot_variables):
    payload = parts_payload(part("n1"), part("n2"))
    delta = run("decompose_variables", pay_snapshot_variables, payload)
    (parent,) = (e for e in delta.edits if e.id == "X-1")
    assert parent == Edit(
        id="X-1",
        rev=0,
        fields=(("computed_from_variables", canonical(["X-2", "n1", "n2"])),),
    )
    (kept,) = (e for e in delta.edits if e.id == "X-2")
    assert [name for name, _ in kept.fields] == ["derived_from"]


def test_a_variable_with_no_part_gets_its_first_by_an_edit(pay_snapshot_variables):
    subject = pick("decompose_variables", pay_snapshot_variables, "X-3")
    delta = run(
        "decompose_variables",
        pay_snapshot_variables,
        parts_payload(part("n1")),
        subject,
    )
    assert delta.edits == (
        Edit(id="X-3", rev=0, fields=(("computed_from_variables", canonical(["n1"])),)),
    )


def test_an_observable_variable_adds_nothing(pay_snapshot_variables):
    delta = run(
        "decompose_variables", pay_snapshot_variables, parts_payload(observable=True)
    )
    assert (delta.new, delta.claims, delta.findings) == ((), (), ())
    (kept,) = delta.edits
    assert (kept.id, [name for name, _ in kept.fields]) == ("X-2", ["derived_from"])


def test_a_decomposed_part_is_never_asked_about_in_turn(pay_snapshot_variables):
    delta = run("decompose_variables", pay_snapshot_variables)
    after, (part_variable,) = settle(pay_snapshot_variables, delta)
    parent = after.variables[0].model_copy(
        update={"rev": 1, "computed_from_variables": ("X-2", part_variable.id)}
    )
    snap = with_replaced(after, parent)
    keys = [s.key for s in subjects_of("decompose_variables", snap)]
    assert part_variable.id == "X-5" and keys == ["X-1", "X-3", "X-4"]


def test_the_check_raises_a_finding_for_each_cap_that_cuts(pay_snapshot_domains):
    delta = consequence_of(named("check_variable_hierarchy"), pay_snapshot_domains)
    assert [(f.id, f.rule, f.severity) for f in delta.findings] == [
        ("n1", "structure.cap_reached", "warning"),
        ("n2", "structure.cap_reached", "warning"),
    ]
    assert [f.subjects for f in delta.findings] == [("X-3",), ("X-4",)]
    assert {f.derived_from for f in delta.findings} == {(RUN_REF,)}
    assert delta.new == () and delta.edits == ()


def test_the_check_flags_a_chain_deeper_than_one(pay_snapshot_variables):
    deeper = pay_snapshot_variables.variables[2].model_copy(update={"id": "X-5"})
    holder = pay_snapshot_variables.variables[1].model_copy(
        update={"rev": 1, "computed_from_variables": ("X-5",)}
    )
    snap = with_replaced(with_added(pay_snapshot_variables, deeper), holder)
    delta = consequence_of(named("check_variable_hierarchy"), snap)
    assert [(f.rule, f.subjects) for f in delta.findings] == [
        ("structure.cap_reached", ("X-1",))
    ]
    assert "more than 1 level(s) deep" in delta.findings[0].message


def test_the_check_finds_nothing_when_no_cap_cuts(pay_snapshot_variables):
    delta = consequence_of(named("check_variable_hierarchy"), pay_snapshot_variables)
    assert delta.findings == () and delta.new == ()


def test_settling_the_check_records_a_produced_run(pay_snapshot_domains):
    snap = settle_deterministic_for_tests(
        pay_snapshot_domains, ["check_variable_hierarchy"]
    )
    assert [f.id for f in snap.findings] == ["FND-1", "FND-2"]
    (run_record,) = snap.deterministic_runs
    assert (run_record.action, run_record.subject, run_record.outcome) == (
        "check_variable_hierarchy",
        HIERARCHY_KEY,
        "produced",
    )
    assert run_record.findings == ("FND-1", "FND-2")


@pytest.mark.parametrize("name", [n for n in NAMES if n != "check_variable_hierarchy"])
def test_a_consequence_gives_the_same_delta_for_the_same_snapshot(name, request):
    snap = request.getfixturevalue(FIXTURES[name])
    assert run(name, snap).model_dump_json() == run(name, snap).model_dump_json()


# Applying the consequences.


def test_the_chain_applies_in_method_order(pay_snapshot_all_traced):
    snap = pay_snapshot_all_traced
    for name in NAMES[:-1]:
        case = CASES[name]
        applied = apply_one(named(name), snap, case)
        assert case.consequence(applied), name
        snap = applied.after
    assert [v.id for v in snap.vulnerabilities] == ["V-1", "V-2"]
    assert [c.vulnerabilities for c in snap.system_constraints] == [("V-1",)]
    assert len(snap.system_functions) == 2 and len(snap.claims) == 1
    assert [v.id for v in snap.variables] == ["X-1", "X-2"]
    assert [f.rule for f in snap.findings] == ["purpose.wording_review"]
    checked = settle_deterministic_for_tests(snap, ["check_variable_hierarchy"])
    assert [(f.rule, f.subjects) for f in checked.findings] == [
        ("purpose.wording_review", ("V-1", "V-2")),
        ("structure.vulnerability_unlinked", ("V-1",)),
        ("structure.vulnerability_unlinked", ("V-2",)),
    ]
