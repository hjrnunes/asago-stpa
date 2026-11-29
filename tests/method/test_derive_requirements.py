"""Tests for the actions of the requirements step and for the check of claim
conflicts: the requirements that prevent the loss scenarios of each unsafe control
action, how each can be observed, the trace of the requirements and the conflicts
among the claims of one subject and attribute."""

import re
from collections import Counter

import pytest
from contract.builders import (
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)
from manifest import ACTION_MANIFEST, cases_for
from method_helpers import (
    apply_one,
    consequence_of,
    rule_claim,
    settle,
    settle_deterministic_for_tests,
)
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES
from pydantic import ValidationError

from asago_stpa.delta import CandidateDelta
from asago_stpa.logic.checks import SEVERITIES
from asago_stpa.logic.claim_state import find_conflicts
from asago_stpa.logic.trace import trace_requirements as traced_requirements
from asago_stpa.method.common import ANSWER_REF, RUN_REF
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.derive_requirements import (
    CLAIM_CONFLICT_SPEC,
    REQUIREMENT_SPECS,
)
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.identify_loss_scenarios import LOSS_SCENARIO_SPECS
from asago_stpa.method.identify_ucas import IDENTIFY_UCAS_SPECS
from asago_stpa.method.registry import ACTION_SPECS, by_name
from asago_stpa.method.spec import ActionSpec, Subject, spec_digest
from asago_stpa.method.structure_review import STRUCTURE_REVIEW_SPECS
from asago_stpa.method.structure_sources import STRUCTURE_SOURCE_SPECS
from asago_stpa.model.base import ProvenanceRef, deps_digest
from asago_stpa.model.claims import ClaimConflict, ClaimResolution
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.requirements import ObservabilityAssessment, Requirement
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.ucas import ControlConflict

DERIVE = "derive_requirements_for_ucas"
OBSERVABILITY = "assess_requirement_observability"
TRACE = "trace_requirements"
CONFLICTS = "check_claim_conflicts"

NAMES = (DERIVE, OBSERVABILITY, TRACE)
SPECS = REQUIREMENT_SPECS
JUDGEMENT = tuple(s for s in SPECS if s.kind == "judgement")
ALL = (*SPECS, CLAIM_CONFLICT_SPEC)
CASES = {case.name: case for case in cases_for(ALL)}
# Where the three specs start in the registry: after every earlier step.
FIRST = (
    len(DEFINE_PURPOSE_SPECS)
    + len(STRUCTURE_SOURCE_SPECS)
    + len(STRUCTURE_REVIEW_SPECS)
    + len(IDENTIFY_UCAS_SPECS)
    + len(LOSS_SCENARIO_SPECS)
)

HANDBOOK = "STPA Handbook"
THESIS = "Thomas thesis"
POH = "Poh thesis"
STEP = "derive_requirements"
FAMILY = "derive_requirements"
EXTENSIONS = ("spans", "tool_schema")
OLD_CODES = {DERIVE: "R1", OBSERVABILITY: "R2", TRACE: "R3"}
GATES = {DERIVE: (TRACE,), OBSERVABILITY: (TRACE,), TRACE: ()}
REQUIRES = {
    DERIVE: ("assemble_scenarios",),
    OBSERVABILITY: (DERIVE,),
    TRACE: (DERIVE, OBSERVABILITY),
}
CITED = {
    DERIVE: [
        (POH, "section 3.3.1, the requirements"),
        (THESIS, "section 4.3, the requirements"),
        (HANDBOOK, "p. 41, controller constraints"),
        (THESIS, "section 3.4.1, issue versus effect"),
    ],
    OBSERVABILITY: [],
    TRACE: [(THESIS, "equations 3 and 5, control conflicts")],
}
FIXTURES = {
    DERIVE: "pay_snapshot_scenarios",
    OBSERVABILITY: "pay_snapshot_requirements",
    TRACE: "pay_snapshot_requirements",
    CONFLICTS: "pay_snapshot_clashing",
}
# The key of the one question that traces every requirement.
TRACE_KEY = "requirements"
# The key of the question about one pair of subject and attribute.
FRESHNESS = "BU-1|freshness"
RULE = "CF-1|decision_rule"
ACCESS = "IF-1|access"


def named(name: str) -> ActionSpec:
    return by_name(name)


def sample_of(name: str) -> dict:
    return CASES[name].sample


def subjects_of(name: str, snap: Snapshot) -> tuple[Subject, ...]:
    return named(name).enumerate(snap)


def keys_of(name: str, snap: Snapshot) -> list[tuple[str, str]]:
    return [(s.key, s.scope) for s in subjects_of(name, snap)]


def triples_of(name: str, snap: Snapshot) -> list[tuple[str, str, tuple[str, ...]]]:
    return [(s.key, s.scope, s.subjects) for s in subjects_of(name, snap)]


def subject_of(name: str, snap: Snapshot, key: str) -> Subject:
    return next(s for s in subjects_of(name, snap) if s.key == key)


def run(name: str, snap: Snapshot, sample: dict | None = None, subject=None):
    payload = CASES[name].sample if sample is None else sample
    return consequence_of(named(name), snap, payload, subject)


def requirement_answer(**fields) -> dict:
    """An answer with the first requirement of the sample, `fields` changed."""
    item = {**sample_of(DERIVE)["requirements"][0], **fields}
    return {"kind": "answer", "requirements": [item]}


def observed(**fields) -> dict:
    return {**sample_of(OBSERVABILITY), **fields}


def bump(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    """snap with the record item_id replaced by its next revision."""
    current = get(snap, item_id)
    return with_replaced(
        snap, current.model_copy(update={"rev": current.rev + 1, **changes})
    )


def reopened(name: str, before: Snapshot, after: Snapshot) -> list[bool]:
    """For each question of before, whether after asks it with other reads."""
    old, new = subjects_of(name, before), subjects_of(name, after)
    return [n.deps != o.deps for o, n in zip(old, new, strict=True)]


def read_of(snap: Snapshot, item_id: str) -> ProvenanceRef:
    return ProvenanceRef(kind="record", ref=item_id, rev=get(snap, item_id).rev)


def held_by(subject: Subject) -> set[str]:
    return {item for item, _ in subject.deps.records}


def pair_of(subject: Subject) -> tuple[str, str]:
    element, _, attribute = subject.key.partition("|")
    return element, attribute


# The method counts, ownership and manifest.


def test_specs_match_method_counts():
    assert [s.name for s in SPECS] == list(NAMES)
    assert Counter(s.kind for s in SPECS) == {"judgement": 2, "deterministic": 1}
    assert Counter(s.label for s in SPECS) == {"operationalisation": 2, "ours": 1}
    assert (CLAIM_CONFLICT_SPEC.name, CLAIM_CONFLICT_SPEC.kind) == (
        CONFLICTS,
        "deterministic",
    )
    assert CLAIM_CONFLICT_SPEC.label == "ours"


def test_creates_match_ownership():
    for s in ALL:
        assert set(s.creates) == OWNERSHIP_CREATES[s.name]


def test_revises_match_ownership():
    for s in ALL:
        assert set(s.revises) == OWNERSHIP_REVISES[s.name]


def test_every_spec_has_a_manifest_row_and_a_fixture():
    rows = [case.name for case in ACTION_MANIFEST]
    assert rows[FIRST : FIRST + len(ALL)] == [*NAMES, CONFLICTS]
    assert CASES[DERIVE].sample and CASES[OBSERVABILITY].sample
    assert CASES[TRACE].sample is None and CASES[CONFLICTS].sample is None
    assert {n: c.snapshot_fixture for n, c in CASES.items()} == FIXTURES


@pytest.mark.parametrize("case", cases_for(ALL), ids=lambda c: c.name)
def test_manifest(case, request):
    spec = by_name(case.name)
    answer_fields = (
        set(spec.answer.content.model_fields) - {"kind"} if spec.answer else set()
    )
    assert answer_fields == set(case.answer_fields)
    snap = request.getfixturevalue(case.snapshot_fixture)
    assert case.consequence(apply_one(spec, snap, case))


def test_issue_to_effect_requirement(pay_snapshot_scenarios):
    delta = consequence_of(
        named(DERIVE),
        pay_snapshot_scenarios,
        requirement_answer(covers="issue_to_effect"),
    )
    assert delta.new_of(Requirement)[0].covers == "issue_to_effect"


@pytest.mark.parametrize("covers", ["at_issue", "issue_to_effect"])
@pytest.mark.parametrize("direction", ["required", "forbidden"])
def test_a_requirement_takes_each_direction_and_each_coverage(
    pay_snapshot_scenarios, direction, covers
):
    answer = requirement_answer(direction=direction, covers=covers)
    (made,) = run(DERIVE, pay_snapshot_scenarios, answer).new_of(Requirement)
    assert (made.direction, made.covers) == (direction, covers)


def test_a_requirement_of_the_published_payments_scenario():
    snap = payments_complete().snapshot
    answer = {
        "kind": "answer",
        "requirements": [
            {
                "statement": "Payments outside the delegation are refused",
                "direction": "forbidden",
                "covers": "issue_to_effect",
                "loss_scenarios": ["LS-3"],
            }
        ],
    }
    (made,) = run(DERIVE, snap, answer).new_of(Requirement)
    assert (made.covers, made.loss_scenarios) == ("issue_to_effect", ("LS-3",))


# The shape of each spec.


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_each_spec_names_its_step_and_old_code(spec):
    assert spec.step == STEP
    assert spec.renamed_from == (OLD_CODES[spec.name],)
    assert by_name(OLD_CODES[spec.name]) is spec
    assert spec.title and spec.stop_when
    assert all(spec.procedure)


def test_the_claim_check_belongs_to_every_step_and_has_no_old_code():
    spec = CLAIM_CONFLICT_SPEC
    assert (spec.step, spec.renamed_from) == ("all", ())
    assert spec.title and spec.stop_when and all(spec.procedure)
    assert (spec.family, spec.view, spec.question, spec.answer) == (None,) * 4
    assert (spec.concepts, spec.allowed_extensions) == ((), ())
    assert (spec.creates, spec.revises, spec.requires, spec.gates) == (
        ("ClaimConflict", "Finding"),
        (),
        (),
        (),
    )


def test_no_other_spec_answers_to_these_codes():
    holders = [
        s.name for s in ACTION_SPECS if set(s.renamed_from) & set(OLD_CODES.values())
    ]
    assert holders == list(NAMES)


def test_titles_are_distinct_and_end_without_a_period():
    titles = [s.title for s in ACTION_SPECS]
    assert len(set(titles)) == len(titles)
    assert not any(title.endswith(".") for title in titles)


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_judgement_specs_belong_to_the_requirements_family(spec):
    # The view of the observability question shows the sentences unasked, so that
    # spec offers the schemas of the tools only.
    family = next(f for f in FAMILIES if f.name == FAMILY)
    assert spec.name in family.actions
    assert spec.family == spec.view == FAMILY
    assert spec.question == f"prompts/templates/questions/{spec.name}.j2"
    assert spec.allowed_extensions == tuple(
        kind for kind in EXTENSIONS if kind in spec.allowed_extensions
    )
    assert spec.concepts


def test_the_family_holds_the_judgement_actions_in_method_order():
    family = next(f for f in FAMILIES if f.name == FAMILY)
    assert (family.fan_out, family.actions) == (
        "per_requirement_cluster",
        (DERIVE, OBSERVABILITY),
    )


def test_the_trace_has_no_model_fields_but_cites_its_source():
    spec = named(TRACE)
    assert (spec.family, spec.view, spec.question, spec.answer) == (None,) * 4
    assert (spec.concepts, spec.allowed_extensions) == ((), ())
    assert spec.sources


def test_each_action_of_the_step_names_the_checks_that_gate_it():
    assert {s.name: s.gates for s in SPECS} == GATES


def test_every_gate_is_a_deterministic_action():
    for spec in SPECS:
        assert all(named(gate).kind == "deterministic" for gate in spec.gates)


def test_each_spec_cites_a_published_source_and_a_locator():
    for spec in SPECS:
        assert [(c.source, c.locator) for c in spec.sources] == CITED[spec.name]
    assert CLAIM_CONFLICT_SPEC.sources == ()


def test_the_ours_labelled_actions_cite_nothing():
    ours = [s for s in ALL if s.label == "ours"]
    assert [s.name for s in ours] == [OBSERVABILITY, CONFLICTS]
    assert all(s.sources == () for s in ours)


def test_clustering_by_unsafe_control_action_is_a_substitution():
    assert "unsafe control action" in " ".join(named(DERIVE).substitutions)
    assert "compare" in " ".join(named(TRACE).substitutions)
    assert named(OBSERVABILITY).substitutions == ()


def test_requires_name_earlier_actions_in_method_order():
    order = [s.name for s in ACTION_SPECS]
    for spec in SPECS:
        earlier = order[: order.index(spec.name)]
        assert set(spec.requires) <= set(earlier)
        assert spec.requires == REQUIRES[spec.name]


def test_the_specs_close_the_registry():
    assert tuple(ACTION_SPECS[FIRST : FIRST + len(SPECS)]) == SPECS
    assert ACTION_SPECS[-1] is CLAIM_CONFLICT_SPEC
    assert len(ACTION_SPECS) == FIRST + len(SPECS) + 1
    assert len({s.name for s in ACTION_SPECS}) == len(ACTION_SPECS)


@pytest.mark.parametrize("spec", ALL, ids=lambda s: s.name)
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
    for field in set(sample) - {"kind"}:
        with pytest.raises(ValidationError):
            spec.answer.validate({k: v for k, v in sample.items() if k != field})


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_answer_references_are_the_id_fields(spec):
    paths = {ref.path for ref in spec.answer.references()}
    expected = {
        DERIVE: {"requirements[].loss_scenarios[]"},
        OBSERVABILITY: {"spans[]"},
    }
    assert paths == expected[spec.name]


def test_an_answer_may_name_no_requirement():
    answer = named(DERIVE).answer.validate({"kind": "answer", "requirements": []})
    assert answer.requirements == ()


@pytest.mark.parametrize(
    "fields",
    [
        {"statement": ""},
        {"statement": " "},
        {"direction": "never"},
        {"covers": "at_effect"},
        {"loss_scenarios": []},
        {"loss_scenarios": ["LS-1", "LS-1"]},
    ],
)
def test_a_requirement_is_well_formed(fields):
    with pytest.raises(ValidationError):
        named(DERIVE).answer.validate(requirement_answer(**fields))


def test_a_requirement_may_name_several_scenarios():
    answer = named(DERIVE).answer.validate(
        requirement_answer(loss_scenarios=["LS-1", "LS-2"])
    )
    assert answer.requirements[0].loss_scenarios == ("LS-1", "LS-2")


@pytest.mark.parametrize(
    "kind", ["attempt", "outcome", "reply", "state", "result", "unknown"]
)
def test_an_assessment_takes_each_kind_of_evidence(kind):
    assert named(OBSERVABILITY).answer.validate(observed(evidence_kind=kind))


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"observation_role": "proxy", "source_outcome": None}, "stands in for"),
        ({"observation_role": "proxy", "source_outcome": " "}, "source_outcome"),
        ({"observation_role": "source"}, "only a proxy"),
        ({"observation_role": None}, "only a proxy"),
        ({"evidence_kind": "rumour"}, "evidence_kind"),
        ({"observation_role": "witness"}, "observation_role"),
        ({"spans": ["SP-3", "SP-3"]}, "sentence SP-3 twice"),
        ({"completion": " "}, "completion"),
        ({"residual": ""}, "residual"),
    ],
)
def test_an_assessment_is_well_formed(fields, message):
    with pytest.raises(ValidationError, match=message):
        named(OBSERVABILITY).answer.validate(observed(**fields))


@pytest.mark.parametrize(
    "fields",
    [
        {"observation_role": "source", "source_outcome": None},
        {"observation_role": None, "source_outcome": None},
        {"completion": None, "residual": None},
        {"spans": []},
        {"spans": ["SP-3", "SP-4"]},
    ],
)
def test_an_assessment_may_leave_the_optional_fields_empty(fields):
    assert named(OBSERVABILITY).answer.validate(observed(**fields))


# The questions about the requirements of each unsafe control action.


def test_each_unsafe_control_action_with_refined_scenarios_is_asked_once(
    pay_snapshot_scenarios,
):
    assert triples_of(DERIVE, pay_snapshot_scenarios) == [
        ("UCA-1", "", ("UCA-1", "LS-1", "LS-2")),
        ("UCA-2", "", ("UCA-2", "LS-4")),
    ]


def test_nothing_is_asked_before_a_scenario_is_refined(pay_snapshot_causes):
    assert subjects_of(DERIVE, pay_snapshot_causes) == ()


def test_a_scenario_that_is_not_refined_joins_no_cluster(pay_snapshot_scenarios):
    snap = bump(pay_snapshot_scenarios, "LS-4", status="open", reason="r")
    assert keys_of(DERIVE, snap) == [("UCA-1", "")]
    assert triples_of(DERIVE, pay_snapshot_scenarios)[0][2] == (
        "UCA-1",
        "LS-1",
        "LS-2",
    )


def test_an_unsafe_control_action_with_no_seeds_is_not_asked(pay_snapshot_scenarios):
    third = get(pay_snapshot_scenarios, "UCA-2").model_copy(update={"id": "UCA-3"})
    snap = with_added(pay_snapshot_scenarios, third)
    assert [key for key, _ in keys_of(DERIVE, snap)] == ["UCA-1", "UCA-2"]


def test_a_question_about_a_cluster_reads_what_the_requirements_rest_on(
    pay_snapshot_scenarios,
):
    snap = pay_snapshot_scenarios
    first, second = subjects_of(DERIVE, snap)
    assert held_by(first) == {
        "UCA-1",
        "SD-1",
        "SD-2",
        "LS-1",
        "LS-2",
        "FAC-1",
        "FAC-2",
        "FAC-3",
        "FAC-4",
        "CC-1",
    }
    assert held_by(second) == {"UCA-2", "SD-7", "LS-4", "FAC-6", "CC-2"}
    assert first.deps.claims == second.deps.claims == {"CF-1|effect"}


def test_what_a_cluster_reads_reopens_its_question_and_nothing_else_does(
    pay_snapshot_scenarios,
):
    snap = pay_snapshot_scenarios
    for item_id, expected in (
        ("UCA-1", [True, False]),
        ("SD-2", [True, False]),
        ("LS-2", [True, False]),
        ("FAC-1", [True, False]),
        ("CC-1", [True, False]),
        ("LS-4", [False, True]),
        ("CC-2", [False, True]),
        ("LS-3", [False, False]),
        ("FAC-5", [False, False]),
        ("SD-1", [True, False]),
        ("E-4", [False, False]),
    ):
        assert reopened(DERIVE, snap, bump(snap, item_id)) == expected, item_id


def test_a_scenario_that_comes_to_stand_refined_reopens_its_cluster(
    pay_snapshot_scenarios,
):
    snap = pay_snapshot_scenarios
    after = bump(snap, "LS-3", status="refined", reason=None)
    assert reopened(DERIVE, snap, after) == [True, False]
    assert triples_of(DERIVE, after)[0][2] == ("UCA-1", "LS-1", "LS-2", "LS-3")


def test_the_requirements_an_answer_makes_do_not_reopen_its_own_question(
    pay_snapshot_scenarios,
):
    snap = pay_snapshot_scenarios
    after, _ = settle(snap, run(DERIVE, snap))
    assert reopened(DERIVE, snap, after) == [False, False]


def test_every_requirement_of_the_answer_is_made(pay_snapshot_scenarios):
    snap = pay_snapshot_scenarios
    delta = run(DERIVE, snap)
    first, second = delta.new_of(Requirement)
    assert (first.id, second.id) == ("n1", "n2")
    assert (first.direction, first.covers) == ("forbidden", "issue_to_effect")
    assert (second.direction, second.covers) == ("required", "at_issue")
    assert first.loss_scenarios == ("LS-1", "LS-2")
    assert second.loss_scenarios == ("LS-2",)
    assert first.statement.startswith("A payment that the owner's approval")
    assert (delta.claims, delta.edits, delta.findings, delta.runs) == ((), (), (), ())


def test_a_requirement_rests_on_inference_and_cites_the_answer_and_what_it_read(
    pay_snapshot_scenarios,
):
    snap = pay_snapshot_scenarios
    for made in run(DERIVE, snap).new_of(Requirement):
        assert (made.role, made.basis, made.evidence) == ("required", "inference", ())
        assert made.derived_from == (
            ANSWER_REF,
            read_of(snap, "UCA-1"),
            read_of(snap, "LS-1"),
            read_of(snap, "LS-2"),
        )


def test_the_second_cluster_cites_its_own_scenario(pay_snapshot_scenarios):
    snap = pay_snapshot_scenarios
    subject = subject_of(DERIVE, snap, "UCA-2")
    answer = requirement_answer(loss_scenarios=["LS-4"])
    (made,) = run(DERIVE, snap, answer, subject).new_of(Requirement)
    assert made.loss_scenarios == ("LS-4",)
    assert made.derived_from == (
        ANSWER_REF,
        read_of(snap, "UCA-2"),
        read_of(snap, "LS-4"),
    )


@pytest.mark.parametrize("stray", ["LS-3", "LS-4", "LS-9"])
def test_a_requirement_names_only_refined_scenarios_of_its_cluster(
    pay_snapshot_scenarios, stray
):
    answer = requirement_answer(loss_scenarios=["LS-1", stray])
    with pytest.raises(ValueError, match=f"{stray} is not a refined loss scenario"):
        run(DERIVE, pay_snapshot_scenarios, answer)


def test_an_answer_with_no_requirement_records_nothing(pay_snapshot_scenarios):
    answer = {"kind": "answer", "requirements": []}
    assert run(DERIVE, pay_snapshot_scenarios, answer) == CandidateDelta()


# The questions about how each requirement can be observed.


def test_each_requirement_is_asked_once_with_its_scenarios(pay_snapshot_requirements):
    assert triples_of(OBSERVABILITY, pay_snapshot_requirements) == [
        ("REQ-1", "", ("REQ-1", "LS-1", "LS-2")),
        ("REQ-2", "", ("REQ-2", "LS-4")),
    ]


def test_nothing_is_asked_before_a_requirement_stands(pay_snapshot_scenarios):
    assert subjects_of(OBSERVABILITY, pay_snapshot_scenarios) == ()


def test_a_question_about_a_requirement_reads_its_scenarios_and_the_action(
    pay_snapshot_requirements,
):
    first, second = subjects_of(OBSERVABILITY, pay_snapshot_requirements)
    feedback = {"BU-1", "IF-1"}
    assert held_by(first) == {"REQ-1", "LS-1", "LS-2", "UCA-1", "CA-1"} | feedback
    assert held_by(second) == {"REQ-2", "LS-4", "UCA-2", "CA-1"} | feedback
    claims = {"CF-1|effect", "CA-1|binding", "BU-1|freshness"}
    assert first.deps.claims == second.deps.claims == claims


def test_what_a_requirement_reads_reopens_its_question_and_nothing_else_does(
    pay_snapshot_requirements,
):
    snap = pay_snapshot_requirements
    for item_id, expected in (
        ("REQ-1", [True, False]),
        ("LS-1", [True, False]),
        ("UCA-1", [True, False]),
        ("CA-1", [True, True]),
        ("BU-1", [True, True]),
        ("IF-1", [True, True]),
        ("BU-2", [False, False]),
        ("REQ-2", [False, True]),
        ("LS-4", [False, True]),
        ("UCA-2", [False, True]),
        ("SD-1", [False, False]),
        ("FAC-1", [False, False]),
        ("E-4", [False, False]),
    ):
        assert reopened(OBSERVABILITY, snap, bump(snap, item_id)) == expected, item_id


def test_an_assessment_does_not_reopen_its_own_question(pay_snapshot_requirements):
    snap = pay_snapshot_requirements
    after, _ = settle(snap, run(OBSERVABILITY, snap))
    assert reopened(OBSERVABILITY, snap, after) == [False, False]


def test_an_assessment_records_what_the_answer_says_of_its_requirement(
    pay_snapshot_requirements,
):
    snap = pay_snapshot_requirements
    delta = run(OBSERVABILITY, snap)
    (made,) = delta.new_of(ObservabilityAssessment)
    assert made.model_dump(exclude={"derived_from"}) == {
        "id": "n1",
        "rev": 0,
        "requirement": "REQ-1",
        "evidence_kind": "state",
        "completion": "The bank statement lists the payment as booked.",
        "observation_role": "proxy",
        "source_outcome": "The supplier holds the money.",
        "residual": "A booked line does not show who the supplier is.",
    }
    assert made.derived_from == (
        ANSWER_REF,
        read_of(snap, "REQ-1"),
        read_of(snap, "LS-1"),
        read_of(snap, "LS-2"),
    )
    assert (delta.claims, delta.edits, delta.findings, delta.runs) == ((), (), (), ())


def test_the_sentences_an_assessment_cites_stay_in_the_answer():
    assert "spans" in named(OBSERVABILITY).answer.content.model_fields
    assert "spans" not in ObservabilityAssessment.model_fields
    assert "evidence" not in ObservabilityAssessment.model_fields


def test_an_assessment_of_the_source_names_no_outcome(pay_snapshot_requirements):
    answer = observed(observation_role="source", source_outcome=None)
    (made,) = run(OBSERVABILITY, pay_snapshot_requirements, answer).new_of(
        ObservabilityAssessment
    )
    assert (made.observation_role, made.source_outcome) == ("source", None)


def test_an_assessment_of_the_second_requirement_names_it(pay_snapshot_requirements):
    snap = pay_snapshot_requirements
    subject = subject_of(OBSERVABILITY, snap, "REQ-2")
    (made,) = run(OBSERVABILITY, snap, subject=subject).new_of(ObservabilityAssessment)
    assert made.requirement == "REQ-2"
    assert made.derived_from[1:] == (read_of(snap, "REQ-2"), read_of(snap, "LS-4"))


# The trace of the requirements.


def test_the_trace_is_asked_once_over_every_requirement(pay_snapshot_requirements):
    snap = pay_snapshot_requirements
    (subject,) = subjects_of(TRACE, snap)
    assert (subject.key, subject.scope, subject.subjects) == (TRACE_KEY, "", ())
    held = held_by(subject)
    assert {"REQ-1", "REQ-2", "LS-1", "LS-4", "SD-1", "SD-7", "UCA-1", "UCA-2"} <= held
    assert "FAC-1" not in held and "CC-1" not in held and "CA-1" not in held


def test_the_trace_is_asked_even_when_there_is_no_requirement(pay_snapshot_causes):
    assert keys_of(TRACE, pay_snapshot_causes) == [(TRACE_KEY, "")]


def test_the_trace_runs_again_when_what_it_follows_changes(pay_snapshot_requirements):
    snap = pay_snapshot_requirements
    for item_id in ("REQ-1", "LS-2", "SD-1", "UCA-2"):
        assert reopened(TRACE, snap, bump(snap, item_id)) == [True], item_id
    for item_id in ("FAC-1", "CC-1", "E-4"):
        assert reopened(TRACE, snap, bump(snap, item_id)) == [False], item_id


def test_a_control_conflict_reopens_the_trace_and_reaches_the_requirement(
    pay_snapshot_requirements,
):
    snap = pay_snapshot_requirements
    clash = ControlConflict(
        id="CTC-1",
        kind="act_and_inaction",
        action="CA-1",
        context=(),
        vulnerabilities=("V-5",),
        functions=(),
    )
    more = with_added(snap, clash)
    assert reopened(TRACE, snap, more) == [True]
    assert dict(traced_requirements(more)) == {"REQ-1": ("CTC-1",), "REQ-2": ()}
    assert run(TRACE, more).runs[0].outputs == ("REQ-1", "REQ-2")


def test_the_run_records_the_requirements_it_traced_and_creates_no_record(
    pay_snapshot_requirements,
):
    snap = pay_snapshot_requirements
    (subject,) = subjects_of(TRACE, snap)
    delta = run(TRACE, snap)
    (held,) = delta.runs
    assert held == DeterministicRun(
        id="n1",
        action=TRACE,
        subject=TRACE_KEY,
        scope="",
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="produced",
        outputs=("REQ-1", "REQ-2"),
        findings=(),
    )
    assert held.outputs == tuple(req for req, _ in traced_requirements(snap))
    assert (delta.new, delta.claims, delta.edits, delta.findings) == ((), (), (), ())


def test_a_trace_of_no_requirement_records_a_run_with_no_output(
    pay_snapshot_scenarios,
):
    (held,) = run(TRACE, pay_snapshot_scenarios).runs
    assert (held.outcome, held.outputs) == ("no_output", ())


def test_the_trace_gives_the_same_delta_twice(pay_snapshot_requirements):
    first = run(TRACE, pay_snapshot_requirements)
    second = run(TRACE, pay_snapshot_requirements)
    assert first.model_dump_json() == second.model_dump_json()


# The check of claim conflicts: its questions.


def test_each_pair_with_active_claims_is_asked_once(pay_snapshot_clashing):
    assert triples_of(CONFLICTS, pay_snapshot_clashing) == [
        (FRESHNESS, "", ("BU-1",)),
        (RULE, "", ("CF-1",)),
        (ACCESS, "", ("IF-1",)),
        ("X-1|domain", "", ("X-1",)),
        ("X-2|domain", "", ("X-2",)),
        ("X-4|domain", "", ("X-4",)),
    ]


def test_every_pair_is_taken_from_the_claims_of_the_snapshot(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    pairs = [pair_of(s) for s in subjects_of(CONFLICTS, snap)]
    assert len(pairs) == len(set(pairs))
    assert set(pairs) == {(c.subject, c.attribute) for c in snap.claims}


def test_a_pair_is_asked_once_however_many_claims_it_has(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    pairs = [pair_of(s) for s in subjects_of(CONFLICTS, snap)]
    assert pairs.count(("BU-1", "freshness")) == 1
    assert len(pairs) == len(snap.claims) - 2


def test_a_question_reads_the_active_claims_of_its_pair(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    first = subject_of(CONFLICTS, snap, FRESHNESS)
    other = subject_of(CONFLICTS, snap, RULE)
    assert held_by(first) == {"CL-5", "CL-6"}
    assert held_by(other) == {"CL-7", "CL-8"}
    assert first.deps.claims == {"BU-1|freshness"}
    assert other.deps.claims == {"CF-1|decision_rule"}


def test_a_changed_claim_reopens_the_question_of_its_pair_alone(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    for item_id, expected in (
        ("CL-5", [True, False, False, False, False, False]),
        ("CL-8", [False, True, False, False, False, False]),
        ("CL-4", [False, False, True, False, False, False]),
        ("E-4", [False] * 6),
    ):
        assert reopened(CONFLICTS, snap, bump(snap, item_id)) == expected, item_id


def _resolution(*claims: str) -> ClaimResolution:
    """A resolution that withdraws the claims of the freshness of `BU-1`."""
    return ClaimResolution(
        id="RES-1",
        conflict="CCF-1",
        against=tuple((claim, 0) for claim in claims),
        outcome="withdraw",
        keep=(),
        new_claims=(),
        reason="Judged for the test.",
        resolved_by="owner",
    )


def test_a_withdrawn_claim_is_no_longer_read(pay_snapshot_clashing):
    snap = with_added(pay_snapshot_clashing, _resolution("CL-5"))
    subject = subject_of(CONFLICTS, snap, FRESHNESS)
    assert held_by(subject) == {"CL-6"}
    assert run(CONFLICTS, snap, subject=subject) == CandidateDelta()


def test_a_pair_whose_claims_are_all_withdrawn_is_not_asked(pay_snapshot_clashing):
    snap = with_added(pay_snapshot_clashing, _resolution("CL-5", "CL-6"))
    assert (FRESHNESS, "") not in keys_of(CONFLICTS, snap)
    assert len(subjects_of(CONFLICTS, snap)) == 5


def test_nothing_is_asked_when_there_are_no_claims():
    assert subjects_of(CONFLICTS, payments_complete().snapshot) == ()


# The check of claim conflicts: its consequence.


def test_a_subject_keeps_only_the_conflicts_of_its_pair(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    everything = find_conflicts(snap)
    assert {(c.subject, c.attribute) for c in everything} == {
        ("BU-1", "freshness"),
        ("CF-1", "decision_rule"),
    }
    for subject in subjects_of(CONFLICTS, snap):
        found = run(CONFLICTS, snap, subject=subject).new_of(ClaimConflict)
        assert {(c.subject, c.attribute) for c in found} <= {pair_of(subject)}
        assert [(c.id, c.claims, c.overlap, c.rule) for c in found] == [
            (c.id, c.claims, c.overlap, c.rule)
            for c in everything
            if (c.subject, c.attribute) == pair_of(subject)
        ]


def test_the_filter_drops_the_conflicts_of_every_other_pair(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    everything = find_conflicts(snap)
    assert len(everything) == 2
    for key, claims in (
        (FRESHNESS, (("CL-5", 0), ("CL-6", 0))),
        (RULE, (("CL-7", 0), ("CL-8", 0))),
    ):
        subject = subject_of(CONFLICTS, snap, key)
        (found,) = run(CONFLICTS, snap, subject=subject).new_of(ClaimConflict)
        assert found.claims == claims


def test_every_claim_of_a_conflict_is_on_the_pair_of_its_subject(
    pay_snapshot_clashing,
):
    snap = pay_snapshot_clashing
    seen = 0
    for subject in subjects_of(CONFLICTS, snap):
        for found in run(CONFLICTS, snap, subject=subject).new_of(ClaimConflict):
            for claim_id, rev in found.claims:
                claim = get(snap, claim_id)
                assert (claim.subject, claim.attribute) == pair_of(subject)
                assert claim.rev == rev
            seen += 1
    assert seen == 2


def test_the_subjects_together_find_every_conflict_once(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    found = [
        c
        for subject in subjects_of(CONFLICTS, snap)
        for c in run(CONFLICTS, snap, subject=subject).new_of(ClaimConflict)
    ]
    assert [c.id for c in found] == [c.id for c in find_conflicts(snap)]


def test_a_conflict_cites_the_run(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    subject = subject_of(CONFLICTS, snap, FRESHNESS)
    (found,) = run(CONFLICTS, snap, subject=subject).new_of(ClaimConflict)
    assert (found.id, found.rule, found.derived_from) == (
        "CCF-1",
        "single_valued",
        (RUN_REF,),
    )


def test_one_blocking_finding_follows_each_new_conflict(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    kind = "coverage_gap"
    for key in (FRESHNESS, RULE):
        subject = subject_of(CONFLICTS, snap, key)
        delta = run(CONFLICTS, snap, subject=subject)
        (found,) = delta.new_of(ClaimConflict)
        (finding,) = delta.findings
        assert finding.id == "n1"
        assert (finding.rule, finding.kind, finding.status) == (
            "claims.conflicting",
            kind,
            "open",
        )
        assert finding.severity == dict(SEVERITIES)[kind]
        assert finding.subjects == (key.partition("|")[0],)
        assert finding.dependencies == subject.deps
        assert finding.derived_from == (RUN_REF,)
        assert found.id in finding.message
        assert all(claim_id in finding.message for claim_id, _ in found.claims)
        assert (delta.claims, delta.edits, delta.runs) == ((), (), ())


def test_a_pair_without_a_conflict_adds_nothing(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    for key in (ACCESS, "X-1|domain"):
        subject = subject_of(CONFLICTS, snap, key)
        assert run(CONFLICTS, snap, subject=subject) == CandidateDelta()


def test_the_finding_count_follows_the_conflict_count_when_a_pair_clashes_twice(
    pay_snapshot_clashing,
):
    snap = with_added(
        pay_snapshot_clashing,
        rule_claim("CL-9", "CF-1", "ask"),
    )
    subject = subject_of(CONFLICTS, snap, RULE)
    delta = run(CONFLICTS, snap, subject=subject)
    conflicts = delta.new_of(ClaimConflict)
    assert len(conflicts) >= 1
    assert len(delta.findings) == len(conflicts)
    assert [f.id for f in delta.findings] == [
        f"n{i}" for i in range(1, len(conflicts) + 1)
    ]


def test_a_recorded_conflict_is_not_recorded_again(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    after = settle_deterministic_for_tests(snap, [CONFLICTS])
    assert [c.id for c in after.claim_conflicts] == ["CCF-1", "CCF-2"]
    assert [f.rule for f in after.findings] == ["claims.conflicting"] * 2
    assert [r.action for r in after.deterministic_runs].count(CONFLICTS) == 6
    for subject in subjects_of(CONFLICTS, after):
        assert run(CONFLICTS, after, subject=subject) == CandidateDelta()


def test_the_conflicts_a_run_records_do_not_reopen_its_questions(
    pay_snapshot_clashing,
):
    snap = pay_snapshot_clashing
    after = settle_deterministic_for_tests(snap, [CONFLICTS])
    assert reopened(CONFLICTS, snap, after) == [False] * 6


def test_the_published_snapshot_records_its_conflict_already():
    snap = payments_partial().snapshot
    (subject,) = subjects_of(CONFLICTS, snap)
    assert run(CONFLICTS, snap, subject=subject) == CandidateDelta()


def test_the_published_snapshot_conflicts_on_the_freshness_of_one_flow():
    snap = payments_partial().snapshot.model_copy(update={"claim_conflicts": ()})
    assert not [f for f in snap.findings if f.rule == "claims.conflicting"]
    (subject,) = subjects_of(CONFLICTS, snap)
    assert (subject.key, subject.scope, subject.subjects) == (
        "IF-1|freshness",
        "",
        ("IF-1",),
    )
    delta = run(CONFLICTS, snap, subject=subject)
    (found,) = delta.new_of(ClaimConflict)
    assert (found.subject, found.attribute) == ("IF-1", "freshness")
    assert found.claims == (("CL-1", 0), ("CL-2", 0))
    assert len(delta.findings) == 1
    assert delta.findings[0].rule == "claims.conflicting"


def test_the_check_gives_the_same_delta_twice(pay_snapshot_clashing):
    snap = pay_snapshot_clashing
    for subject in subjects_of(CONFLICTS, snap):
        first = run(CONFLICTS, snap, subject=subject)
        second = run(CONFLICTS, snap, subject=subject)
        assert first.model_dump_json() == second.model_dump_json()


# Provenance.


def test_every_record_a_judgement_makes_cites_the_answer_and_what_it_read(
    pay_snapshot_scenarios, pay_snapshot_requirements
):
    for name, snap in (
        (DERIVE, pay_snapshot_scenarios),
        (OBSERVABILITY, pay_snapshot_requirements),
    ):
        subject = subjects_of(name, snap)[0]
        for made in run(name, snap).new:
            cited = made.record.derived_from
            assert cited[0] == ANSWER_REF
            assert [p.ref for p in cited[1:]] == list(subject.subjects)


# The enumerators stay pure.


@pytest.mark.parametrize("name", [*NAMES, CONFLICTS])
def test_an_enumerator_is_pure_and_its_deps_are_stable(name, request):
    snap = request.getfixturevalue(FIXTURES[name])
    first, second = subjects_of(name, snap), subjects_of(name, snap)
    assert first == second
    assert all(s.deps == t.deps for s, t in zip(first, second, strict=True))
    assert first


# One count per enumerator on the four published fixtures.

FOUR = (
    ("payments_complete", payments_complete),
    ("payments_partial", payments_partial),
    ("payments_blocked", payments_blocked),
    ("empty_complete", empty_complete),
)
# The subjects of each enumerator on those fixtures, in that order.
COUNTS = {
    DERIVE: (1, 1, 1, 0),
    OBSERVABILITY: (2, 3, 3, 0),
    TRACE: (1, 1, 1, 1),
    CONFLICTS: (0, 1, 1, 0),
}


@pytest.mark.parametrize("name", [*NAMES, CONFLICTS])
def test_every_enumerator_runs_on_the_four_published_fixtures(name):
    spec = named(name)
    counts = []
    for _, build in FOUR:
        subjects = spec.enumerate(build().snapshot)
        pairs = [(s.key, s.scope) for s in subjects]
        assert len(pairs) == len(set(pairs))
        counts.append(len(subjects))
    assert tuple(counts) == COUNTS[name]


def test_the_trace_runs_on_every_published_fixture_and_lists_its_requirements():
    spec = named(TRACE)
    seen = []
    for _, build in FOUR:
        snap = build().snapshot
        (subject,) = spec.enumerate(snap)
        (held,) = spec.consequence(snap, subject).runs
        assert held.outputs == tuple(r.id for r in snap.requirements)
        seen.append((held.outcome, len(held.outputs)))
    assert seen == [
        ("produced", 2),
        ("produced", 3),
        ("produced", 3),
        ("no_output", 0),
    ]


def test_the_check_on_the_published_fixtures_finds_what_the_logic_finds():
    spec = named(CONFLICTS)
    for _, build in FOUR:
        snap = build().snapshot
        found = []
        for subject in spec.enumerate(snap):
            found.extend(spec.consequence(snap, subject).new_of(ClaimConflict))
        assert [c.id for c in found] == [c.id for c in find_conflicts(snap)]


def test_a_requirement_is_derived_for_the_cluster_of_every_published_fixture():
    spec = named(DERIVE)
    for _, build in FOUR:
        snap = build().snapshot
        for subject in spec.enumerate(snap):
            refined = {s.id for s in snap.loss_scenarios if s.status == "refined"}
            assert set(subject.subjects[1:]) <= refined
            assert isinstance(get(snap, subject.key).id, str)
