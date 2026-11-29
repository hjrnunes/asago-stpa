"""Tests for the actions that turn the judged regions of a table into unsafe
control actions: the cells the judgements expand into, the checks on them, the
unsafe control actions and their controller constraints, and the questions about
what the controller knows of each context variable and about the vulnerabilities
no unsafe control action cites."""

import json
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
    restated,
    settle,
    settle_deterministic_for_tests,
)
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES
from pydantic import ValidationError
from rerun_helpers import checked

from asago_stpa.delta import CandidateDelta
from asago_stpa.logic.availability import ref_satisfied
from asago_stpa.logic.context_knowledge import chain_findings
from asago_stpa.logic.judgements import (
    contradictions,
    control_conflicts,
    derive_uca_drafts,
    expand_cells,
    unassessed,
)
from asago_stpa.method.common import ANSWER_REF, RUN_REF
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.identify_ucas import IDENTIFY_UCAS_SPECS
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec
from asago_stpa.method.structure_review import (
    SILAWI,
    STRUCTURE_REVIEW_SPECS,
)
from asago_stpa.method.structure_sources import (
    STRUCTURE_SOURCE_SPECS,
)
from asago_stpa.model.base import EvidenceRef, ProvenanceRef, cube
from asago_stpa.model.claims import (
    Claim,
    ClaimConflict,
    ClaimScope,
    EventRef,
    ImplementationValue,
)
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import Param
from asago_stpa.model.ucas import (
    ContextKnowledgeAssessment,
    DurationSpec,
    FunctionJudgement,
    RegionJudgement,
    TimingSpec,
)

EXPAND = "expand_judgements_to_cells"
CONTRADICTORY = "check_contradictory_judgements"
CONFLICTS = "check_control_conflicts"
UNASSESSED = "check_unassessed_cells"
DERIVE = "derive_ucas"
RENDER = "render_ucas_and_constraints"
CHECK_KNOWLEDGE = "check_context_knowledge"
ASSESS = "assess_context_knowledge"
EXPLAIN = "explain_uncited_vulnerabilities"

PROVIDING = "judge_providing"
NOT_PROVIDING = "judge_not_providing"
TIMING = "judge_timing"
DURATION = "judge_duration"
FUNCTION_NEED = "judge_function_need"
BEFORE = (
    "propose_context_variables",
    "select_context_variables",
    "build_context_table",
    PROVIDING,
    NOT_PROVIDING,
    TIMING,
    DURATION,
    FUNCTION_NEED,
)

NAMES = (
    EXPAND,
    CONTRADICTORY,
    CONFLICTS,
    UNASSESSED,
    DERIVE,
    RENDER,
    CHECK_KNOWLEDGE,
    ASSESS,
    EXPLAIN,
)
SPECS = tuple(s for s in IDENTIFY_UCAS_SPECS if s.name in NAMES)
EXPECTED_KINDS = {"judgement": 2, "deterministic": 7}
EXPECTED_LABELS = {"transcription": 4, "operationalisation": 5}
OLD_CODES = {name: f"U{code}" for code, name in enumerate(NAMES, 9)}
JUDGEMENT = tuple(s for s in SPECS if s.kind == "judgement")
DETERMINISTIC = tuple(s for s in SPECS if s.kind == "deterministic")
CASES = {case.name: case for case in cases_for(SPECS)}

HANDBOOK = "STPA Handbook"
THESIS = "Thomas thesis"
STEP = "identify_ucas"

# The family, the extensions and the gates of each judgement action.
SHAPE = {
    ASSESS: ("assess_context_knowledge", ("spans",), (CHECK_KNOWLEDGE,)),
    EXPLAIN: ("explain_uncited_vulnerabilities", (), ()),
}
FAN_OUT = {ASSESS: "per_control_action", EXPLAIN: "one"}
# The checks that read what each judgement of the earlier actions records.
GATES = {
    PROVIDING: (CONTRADICTORY, CONFLICTS, UNASSESSED),
    NOT_PROVIDING: (CONTRADICTORY, CONFLICTS, UNASSESSED),
    TIMING: (CONTRADICTORY, UNASSESSED),
    DURATION: (CONTRADICTORY, UNASSESSED),
    FUNCTION_NEED: (CONFLICTS,),
}
CITED = {
    EXPAND: [(THESIS, "section 5.4, expanding judged regions into cells")],
    CONTRADICTORY: [(THESIS, "section 5.4, conflicting judgements of one cell")],
    CONFLICTS: [(THESIS, "equations 3 and 5, control conflicts")],
    UNASSESSED: [(THESIS, "section 5.4, cells no region decides")],
    DERIVE: [(THESIS, "section 5.2, minimising the hazardous cells")],
    RENDER: [
        (
            HANDBOOK,
            "Tables 2.3 and 2.5, syntax of unsafe control actions and "
            "controller constraints",
        ),
    ],
    CHECK_KNOWLEDGE: [(THESIS, "section 3.1, what a controller must know")],
    ASSESS: [(THESIS, "section 3.1, what a controller must know")],
    EXPLAIN: [(SILAWI, "STPA-Sec metamodel, Figure 2 (relations and cardinalities)")],
}
SUBSTITUTED = {CONTRADICTORY, RENDER, CHECK_KNOWLEDGE, ASSESS, EXPLAIN}
REGION_JUDGES = (PROVIDING, NOT_PROVIDING, TIMING, DURATION)
REQUIRES = {
    EXPAND: REGION_JUDGES,
    CONTRADICTORY: (EXPAND,),
    CONFLICTS: (EXPAND, FUNCTION_NEED),
    UNASSESSED: (EXPAND,),
    DERIVE: (EXPAND, CONTRADICTORY),
    RENDER: (DERIVE,),
    CHECK_KNOWLEDGE: (RENDER,),
    ASSESS: (CHECK_KNOWLEDGE,),
    EXPLAIN: (DERIVE,),
}
FIXTURES = {
    EXPAND: "pay_snapshot_judged",
    CONTRADICTORY: "pay_snapshot_contradictory",
    CONFLICTS: "pay_snapshot_judged",
    UNASSESSED: "pay_snapshot_provided",
    DERIVE: "pay_snapshot_judged",
    RENDER: "pay_snapshot_ucas",
    CHECK_KNOWLEDGE: "pay_snapshot_rendered",
    ASSESS: "pay_snapshot_rendered",
    EXPLAIN: "pay_snapshot_uncited",
}
# The actions that ask once for each action that has judgements.
JUDGED = (EXPAND, CONTRADICTORY, CONFLICTS, DERIVE)
# The actions that ask once for each UCA and context variable.
CHAINED = (CHECK_KNOWLEDGE, ASSESS)
# The types an action is judged on, and the two that only a continuous one has.
DISCRETE_TYPES = ("provided", "not_provided", "too_early", "too_late", "out_of_order")
CONTINUOUS_TYPES = (*DISCRETE_TYPES, "stopped_too_soon", "applied_too_long")
# The judging action that a contradiction of each type sends back.
JUDGE_OF = {
    "provided": PROVIDING,
    "not_provided": NOT_PROVIDING,
    "too_early": TIMING,
    "too_late": TIMING,
    "out_of_order": TIMING,
    "stopped_too_soon": DURATION,
    "applied_too_long": DURATION,
}


def named(name: str) -> ActionSpec:
    return by_name(name)


def sample_of(name: str) -> dict:
    return CASES[name].sample


def subjects_of(name: str, snap: Snapshot):
    return named(name).enumerate(snap)


def keys_of(name: str, snap: Snapshot) -> list[str]:
    return [s.key for s in subjects_of(name, snap)]


def subject_of(name: str, snap: Snapshot, key: str):
    return next(s for s in subjects_of(name, snap) if s.key == key)


def run(name: str, snap: Snapshot, sample: dict | None = None, subject=None):
    payload = CASES[name].sample if sample is None else sample
    return consequence_of(named(name), snap, payload, subject)


def read_of(item_id: str, rev: int = 0) -> ProvenanceRef:
    return ProvenanceRef(kind="record", ref=item_id, rev=rev)


def bump(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    """`snap` with the record `item_id` replaced by its next revision."""
    current = get(snap, item_id)
    revised = {"rev": current.rev + 1, **(changes or restated(current))}
    return with_replaced(snap, current.model_copy(update=revised))


def reopened(name: str, before: Snapshot, after: Snapshot) -> list[bool]:
    """For each question of `before`, whether `after` asks it with other reads."""
    old, new = subjects_of(name, before), subjects_of(name, after)
    return [n.deps != o.deps for o, n in zip(old, new, strict=True)]


def second_action(snap: Snapshot, **changes) -> Snapshot:
    """`snap` with a second confirmed action `CA-2` and its table `CT-2`, a copy
    of `CT-1`."""
    second = get(snap, "CA-1").model_copy(
        update={"id": "CA-2", "label": "send_email", **changes}
    )
    table = get(snap, "CT-1").model_copy(update={"id": "CT-2", "action": "CA-2"})
    return with_added(snap, second, table)


def judgement(
    judgement_id: str,
    type_: str,
    verdict: str,
    context: dict[str, list[str]],
    vulnerabilities: tuple[str, ...],
    **fields,
) -> RegionJudgement:
    """A region judgement of `CA-1` over `CT-1`."""
    held = {
        "id": judgement_id,
        "action": "CA-1",
        "table": "CT-1",
        "type": type_,
        "cube": cube(context),
        "parameter": None,
        "timing": None,
        "duration": None,
        "verdict": verdict,
        "vulnerabilities": vulnerabilities,
        "scope_assumptions": (),
        "rationale": "Judged for the test.",
    }
    return RegionJudgement(**{**held, **fields})


def second_judgement(snap: Snapshot) -> Snapshot:
    """`snap` with `CA-2` and a hazardous judgement of providing it."""
    held = second_action(snap)
    other = judgement(
        "RJ-9",
        "provided",
        "hazardous",
        {"X-1": ["revoked"]},
        ("V-1",),
        action="CA-2",
        table="CT-2",
    )
    return with_added(held, other)


def fully_judged(
    snap: Snapshot, types: tuple[str, ...], vulnerabilities: tuple[str, ...]
) -> Snapshot:
    """`snap` with every row of `CT-1` judged excluded for each type."""
    excluded = (
        judgement(f"RJ-{20 + n}", type_, "excluded", {}, vulnerabilities)
        for n, type_ in enumerate(types)
    )
    return with_added(snap, *excluded)


def cells_of(snap: Snapshot, action: str = "CA-1"):
    table = next(t for t in snap.context_tables if t.action == action)
    judged = tuple(j for j in snap.region_judgements if j.action == action)
    return table, expand_cells(table, judged, tuple(v.id for v in snap.vulnerabilities))


def statement_of(delta: CandidateDelta) -> str:
    (edit,) = delta.edits
    return json.loads(dict(edit.fields)["statement"])


def rendered_pair(snap: Snapshot, uca_id: str = "UCA-2") -> tuple[str, str]:
    """The statement and the constraint that rendering `uca_id` gives."""
    delta = run(RENDER, snap, subject=subject_of(RENDER, snap, uca_id))
    (constraint,) = delta.new
    return statement_of(delta), constraint.record.statement


def conflicted_beliefs(snap: Snapshot) -> Snapshot:
    """`snap` with two claims about the implementation of `B-1` that clash."""
    stated = Claim(
        id="CL-8",
        subject="B-1",
        attribute="implementation",
        scope=ClaimScope(items=frozenset({"X-1"})),
        polarity="asserts",
        value=ImplementationValue(
            kind="implementation", implementation="stated_absent"
        ),
        basis="assumption",
        evidence=(),
        rationale="Assumed for the test.",
    )
    other = stated.model_copy(
        update={
            "id": "CL-9",
            "value": ImplementationValue(
                kind="implementation", implementation="evidenced"
            ),
        }
    )
    clash = ClaimConflict(
        id="CCF-1",
        subject="B-1",
        attribute="implementation",
        claims=(("CL-8", 0), ("CL-9", 0)),
        overlap=ClaimScope(items=frozenset({"X-1"})),
        rule="single_valued",
    )
    return with_added(snap, stated, other, clash)


def assessment(verdict: str) -> ContextKnowledgeAssessment:
    return ContextKnowledgeAssessment(
        id="CKA-1",
        uca="UCA-1",
        variable="X-1",
        beliefs=("B-1",),
        flows=("IF-1",),
        verdict=verdict,
        reason="Judged for the test.",
    )


def uncited_answer(**fields) -> dict:
    return {
        "kind": "answer",
        "disposition": "gap",
        "ucas": [],
        "reason": "No source says why.",
        **fields,
    }


def knowledge_answer(**fields) -> dict:
    return {**sample_of(ASSESS), **fields}


# The method counts, ownership and manifest.


def test_the_specs_follow_the_first_eight_in_the_step():
    assert [s.name for s in IDENTIFY_UCAS_SPECS] == [*BEFORE, *NAMES]
    assert [s.name for s in SPECS] == list(NAMES)
    assert Counter(s.kind for s in SPECS) == EXPECTED_KINDS
    assert Counter(s.label for s in SPECS) == EXPECTED_LABELS


def test_specs_match_method_counts():
    assert Counter(s.kind for s in SPECS) == {"judgement": 2, "deterministic": 7}
    assert Counter(s.label for s in SPECS) == {
        "transcription": 4,
        "operationalisation": 5,
    }
    assert [s.name for s in SPECS] == list(NAMES)


def test_creates_match_ownership():
    for s in SPECS:
        assert set(s.creates) == OWNERSHIP_CREATES[s.name]


def test_revises_match_ownership():
    for s in SPECS:
        assert set(s.revises) == OWNERSHIP_REVISES[s.name]


def test_every_spec_has_a_manifest_row_and_a_fixture():
    rows = [case.name for case in ACTION_MANIFEST]
    first = (
        len(DEFINE_PURPOSE_SPECS)
        + len(STRUCTURE_SOURCE_SPECS)
        + len(STRUCTURE_REVIEW_SPECS)
        + len(BEFORE)
    )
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
    assert family.fan_out == FAN_OUT[spec.name]
    assert family.actions == (spec.name,)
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
    assert spec.sources


def test_every_gate_is_a_deterministic_action():
    for spec in ACTION_SPECS:
        assert all(named(gate).kind == "deterministic" for gate in spec.gates)


@pytest.mark.parametrize("name", GATES)
def test_the_judgements_of_regions_are_gated_by_the_checks_that_read_them(name):
    assert named(name).gates == GATES[name]
    assert all(named(gate).step == STEP for gate in GATES[name])


def test_cited_specs_name_a_published_source():
    for spec in SPECS:
        assert [(c.source, c.locator) for c in spec.sources] == CITED[spec.name]


def test_the_transcriptions_cite_the_thesis_they_transcribe():
    names = {s.name for s in SPECS if s.label == "transcription"}
    assert names == {EXPAND, CONFLICTS, UNASSESSED, DERIVE}
    for spec in SPECS:
        if spec.name in names:
            assert THESIS in {c.source for c in spec.sources}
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


def test_the_specs_follow_the_first_eight_in_the_registry():
    first = (
        len(DEFINE_PURPOSE_SPECS)
        + len(STRUCTURE_SOURCE_SPECS)
        + len(STRUCTURE_REVIEW_SPECS)
        + len(BEFORE)
    )
    assert tuple(ACTION_SPECS[first : first + len(SPECS)]) == SPECS
    assert len({s.name for s in ACTION_SPECS}) == len(ACTION_SPECS)


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_spec_digests_are_stable_hex_and_distinct(spec):
    digest = spec_digest(spec)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert spec_digest(spec) == digest
    assert len({spec_digest(s) for s in ACTION_SPECS}) == len(ACTION_SPECS)


def test_the_procedure_says_how_a_type_with_no_judgement_is_reported():
    steps = " ".join(named(UNASSESSED).procedure)
    assert "no judgement of a type" in steps and "unassessed" in steps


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
    expected = {ASSESS: {"beliefs[]", "flows[]", "spans[]"}, EXPLAIN: {"ucas[]"}}
    assert paths == expected[spec.name]


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"beliefs": ["B-1", "B-1"]}, "belief B-1 twice"),
        ({"flows": ["IF-1", "IF-1"]}, "flow IF-1 twice"),
        ({"spans": ["SP-1", "SP-1"]}, "span SP-1 twice"),
        ({"verdict": "partly"}, "verdict"),
        ({"reason": " "}, "blank|at least 1"),
    ],
)
def test_a_knowledge_answer_names_each_belief_flow_and_span_once(fields, message):
    with pytest.raises(ValidationError, match=message):
        named(ASSESS).answer.validate(knowledge_answer(**fields))


@pytest.mark.parametrize("verdict", ["adequate", "inadequate", "not_assessable"])
def test_a_knowledge_answer_takes_each_verdict(verdict):
    answer = named(ASSESS).answer.validate(knowledge_answer(verdict=verdict))
    assert answer.verdict == verdict


def test_a_knowledge_answer_may_name_no_belief_and_no_flow():
    answer = named(ASSESS).answer.validate(
        knowledge_answer(beliefs=[], flows=[], spans=[], verdict="not_assessable")
    )
    assert (answer.beliefs, answer.flows, answer.spans) == ((), (), ())


@pytest.mark.parametrize("disposition", ["reached_elsewhere", "not_applicable", "gap"])
def test_an_explanation_takes_each_disposition(disposition):
    ucas = ["UCA-1"] if disposition == "reached_elsewhere" else []
    payload = uncited_answer(disposition=disposition, ucas=ucas)
    assert named(EXPLAIN).answer.validate(payload).disposition == disposition


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"disposition": "reached_elsewhere"}, "names at least one unsafe control"),
        ({"disposition": "not_applicable", "ucas": ["UCA-1"]}, "names no unsafe"),
        ({"ucas": ["UCA-1"]}, "names no unsafe"),
        (
            {"disposition": "reached_elsewhere", "ucas": ["UCA-1", "UCA-1"]},
            "unsafe control action UCA-1 twice",
        ),
        ({"disposition": "maybe"}, "disposition"),
        ({"reason": " "}, "blank|at least 1"),
    ],
)
def test_an_explanation_names_unsafe_control_actions_only_when_it_reaches_elsewhere(
    fields, message
):
    with pytest.raises(ValidationError, match=message):
        named(EXPLAIN).answer.validate(uncited_answer(**fields))


# The questions: the cells and what they are checked for.


@pytest.mark.parametrize("name", [*JUDGED, UNASSESSED])
def test_nothing_is_asked_before_a_table_stands(name, pay_snapshot_selected):
    assert subjects_of(name, pay_snapshot_selected) == ()


@pytest.mark.parametrize("name", JUDGED)
def test_nothing_is_asked_of_a_table_no_region_judges(name, pay_snapshot_tabled):
    assert pay_snapshot_tabled.context_tables
    assert subjects_of(name, pay_snapshot_tabled) == ()


@pytest.mark.parametrize("name", [*JUDGED, UNASSESSED])
def test_each_judged_action_is_asked_once(name, pay_snapshot_judged):
    subjects = subjects_of(name, pay_snapshot_judged)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [
        ("CA-1", "", ("CA-1", "CT-1"))
    ]


def test_a_table_no_region_judges_is_still_checked_for_unassessed_cells(
    pay_snapshot_tabled,
):
    assert pay_snapshot_tabled.context_tables
    (subject,) = subjects_of(UNASSESSED, pay_snapshot_tabled)
    assert (subject.key, subject.subjects) == ("CA-1", ("CA-1", "CT-1"))


@pytest.mark.parametrize("name", [*JUDGED, UNASSESSED])
def test_actions_are_asked_in_snapshot_order(name, pay_snapshot_judged):
    snap = second_judgement(pay_snapshot_judged)
    assert keys_of(name, snap) == ["CA-1", "CA-2"]
    assert keys_of(name, bump(snap, "CA-2", confirmed=False)) == ["CA-1"]


@pytest.mark.parametrize("name", [*JUDGED, UNASSESSED])
def test_the_judgements_of_the_latest_table_stand(name, pay_snapshot_judged):
    table = get(pay_snapshot_judged, "CT-1").model_copy(update={"id": "CT-2"})
    snap = with_added(pay_snapshot_judged, table)
    keys = keys_of(name, snap)
    assert keys == ([] if name in JUDGED else ["CA-1"])
    if name == UNASSESSED:
        (subject,) = subjects_of(name, snap)
        assert subject.subjects == ("CA-1", "CT-2")


@pytest.mark.parametrize("name", [*JUDGED, UNASSESSED])
def test_a_revised_judgement_reopens_the_question(name, pay_snapshot_judged):
    assert reopened(name, pay_snapshot_judged, bump(pay_snapshot_judged, "RJ-1")) == [
        True
    ]


@pytest.mark.parametrize("name", [*JUDGED, UNASSESSED])
def test_a_new_judgement_reopens_the_question(name, pay_snapshot_judged):
    extra = judgement("RJ-9", "provided", "excluded", {}, ("V-5",))
    after = with_added(pay_snapshot_judged, extra)
    assert reopened(name, pay_snapshot_judged, after) == [True]


@pytest.mark.parametrize("name", [*JUDGED, UNASSESSED])
@pytest.mark.parametrize("changed", ["CA-1", "CT-1"])
def test_a_revised_action_or_table_reopens_the_question(
    name, changed, pay_snapshot_judged
):
    after = bump(pay_snapshot_judged, changed)
    assert reopened(name, pay_snapshot_judged, after) == [True]


@pytest.mark.parametrize("name", [*JUDGED, UNASSESSED])
def test_a_record_the_question_does_not_read_leaves_it(name, pay_snapshot_judged):
    after = bump(pay_snapshot_judged, "E-1")
    assert reopened(name, pay_snapshot_judged, after) == [False]


@pytest.mark.parametrize("name", [EXPAND, CONTRADICTORY, DERIVE])
def test_the_judgements_of_another_action_leave_the_question(name, pay_snapshot_judged):
    snap = second_judgement(pay_snapshot_judged)
    assert reopened(name, snap, bump(snap, "RJ-9")) == [False, True]


@pytest.mark.parametrize("name", [CONFLICTS, UNASSESSED])
def test_the_judgements_of_another_action_reopen_what_reads_them_all(
    name, pay_snapshot_judged
):
    snap = second_judgement(pay_snapshot_judged)
    assert reopened(name, snap, bump(snap, "RJ-9")) == [True, True]


@pytest.mark.parametrize(
    ("name", "reopens"),
    [
        (EXPAND, True),
        (CONTRADICTORY, False),
        (CONFLICTS, True),
        (UNASSESSED, True),
        (DERIVE, True),
    ],
)
def test_a_new_vulnerability_reopens_what_reads_the_vulnerabilities(
    name, reopens, pay_snapshot_judged
):
    extra = get(pay_snapshot_judged, "V-5").model_copy(update={"id": "V-6"})
    after = with_added(pay_snapshot_judged, extra)
    assert reopened(name, pay_snapshot_judged, after) == [reopens]


def test_only_the_conflicts_read_the_function_judgements(pay_snapshot_judged):
    for name in [*JUDGED, UNASSESSED]:
        revised = bump(pay_snapshot_judged, "FJ-1")
        assert reopened(name, pay_snapshot_judged, revised) == [name == CONFLICTS], name
        more = with_added(
            pay_snapshot_judged,
            FunctionJudgement(
                id="FJ-2",
                action="CA-1",
                table="CT-1",
                cube=cube({}),
                functions=("F-1",),
                verdict="not_needed",
                rationale="Judged for the test.",
            ),
        )
        assert reopened(name, pay_snapshot_judged, more) == [name == CONFLICTS], name


# The questions: the unsafe control actions and what the controller knows.


def test_each_unsafe_control_action_is_rendered(pay_snapshot_ucas):
    subjects = subjects_of(RENDER, pay_snapshot_ucas)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [
        ("UCA-1", "", ("UCA-1", "CA-1")),
        ("UCA-2", "", ("UCA-2", "CA-1")),
    ]
    read = {item for item, _ in subjects[0].deps.records}
    assert read == {"UCA-1", "CA-1", "RAL-2", "E-2", "X-1", "X-2"}
    read = {item for item, _ in subjects[1].deps.records}
    assert read == {"UCA-2", "CA-1", "RAL-2", "E-2", "X-1"}


def test_nothing_is_rendered_before_an_unsafe_control_action_stands(
    pay_snapshot_judged,
):
    assert subjects_of(RENDER, pay_snapshot_judged) == ()


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ("UCA-2", [False, True]),
        ("X-2", [True, False]),
        ("X-1", [True, True]),
        ("E-2", [True, True]),
        ("RAL-2", [True, True]),
        ("CA-1", [True, True]),
        ("E-1", [False, False]),
        ("X-3", [False, False]),
    ],
)
def test_a_revised_source_of_the_words_reopens_the_rendering(
    pay_snapshot_ucas, changed, expected
):
    after = bump(pay_snapshot_ucas, changed)
    assert reopened(RENDER, pay_snapshot_ucas, after) == expected


def test_a_timing_reference_is_read_by_the_rendering(pay_snapshot_ucas):
    timing = TimingSpec(
        reference=EventRef(kind="state_change", ref="X-4", condition=None),
        relation="later_than",
        bound="1 day",
        bound_status="specified",
    )
    snap = bump(pay_snapshot_ucas, "UCA-2", type="too_late", timing=timing)
    read = {item for item, _ in subject_of(RENDER, snap, "UCA-2").deps.records}
    assert "X-4" in read
    assert reopened(RENDER, snap, bump(snap, "X-4")) == [False, True]


@pytest.mark.parametrize("name", CHAINED)
def test_each_context_variable_of_each_unsafe_control_action_is_asked(
    name, pay_snapshot_rendered
):
    subjects = subjects_of(name, pay_snapshot_rendered)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [
        ("UCA-1+X-1", "", ("UCA-1", "X-1")),
        ("UCA-1+X-2", "", ("UCA-1", "X-2")),
        ("UCA-2+X-1", "", ("UCA-2", "X-1")),
    ]
    assert all("|" not in s.key for s in subjects)


@pytest.mark.parametrize("name", CHAINED)
def test_an_unsafe_control_action_in_every_context_asks_nothing(
    name, pay_snapshot_rendered
):
    snap = bump(pay_snapshot_rendered, "UCA-2", context=())
    assert keys_of(name, snap) == ["UCA-1+X-1", "UCA-1+X-2"]


@pytest.mark.parametrize("name", CHAINED)
def test_a_variable_the_table_left_out_is_not_asked(name, pay_snapshot_judged_partial):
    snap = settle_deterministic_for_tests(pay_snapshot_judged_partial, [DERIVE])
    assert get(snap, "UCA-1").qualified_by == ("X-4",)
    assert keys_of(name, snap) == ["UCA-1+X-1"]


@pytest.mark.parametrize("name", CHAINED)
def test_the_question_reads_the_chain_from_the_action_to_the_claims(
    name, pay_snapshot_rendered
):
    subject = subject_of(name, pay_snapshot_rendered, "UCA-1+X-1")
    read = {item for item, _ in subject.deps.records}
    assert {"UCA-1", "CA-1", "B-1", "BU-1", "IF-1", "CF-1"} <= read
    assert "B-2" not in read and "IF-2" not in read
    assert {"B-1|implementation", "CF-1|decision_rule"} <= subject.deps.claims


@pytest.mark.parametrize("name", CHAINED)
@pytest.mark.parametrize("changed", ["UCA-1", "CA-1", "B-1", "BU-1", "IF-1", "CF-1"])
def test_a_revised_link_of_the_chain_reopens_the_question(
    name, changed, pay_snapshot_rendered
):
    after = bump(pay_snapshot_rendered, changed)
    reopens = reopened(name, pay_snapshot_rendered, after)
    assert reopens[0] is True


# A belief and an update of a belief are rows of tables the check reads, because a
# record like either could mend a finding of the chain.
IN_A_TABLE = [(CHECK_KNOWLEDGE, "B-2"), (CHECK_KNOWLEDGE, "BU-2")]


@pytest.mark.parametrize(
    ("changed", "name"),
    [
        (changed, name)
        for name in CHAINED
        for changed in ["B-2", "IF-2", "BU-2", "E-1"]
        if (name, changed) not in IN_A_TABLE
    ],
)
def test_a_record_off_the_chain_leaves_the_question(
    name, changed, pay_snapshot_rendered
):
    after = bump(pay_snapshot_rendered, changed)
    assert reopened(name, pay_snapshot_rendered, after) == [False, False, False]


@pytest.mark.parametrize(
    ("changed", "change"), [("B-2", {}), ("BU-2", {"flow": "IF-9"})]
)
def test_a_belief_or_an_update_off_the_chain_reopens_the_check(
    changed, change, pay_snapshot_rendered
):
    after = bump(pay_snapshot_rendered, changed, **change)
    reopens = reopened(CHECK_KNOWLEDGE, pay_snapshot_rendered, after)
    assert reopens == [True, True, True]
    assert reopened(ASSESS, pay_snapshot_rendered, after) == [False, False, False]


def test_a_revised_unsafe_control_action_reopens_only_its_own_questions(
    pay_snapshot_rendered,
):
    after = bump(pay_snapshot_rendered, "UCA-2")
    assert reopened(ASSESS, pay_snapshot_rendered, after) == [False, False, True]


def test_the_check_reads_the_assessments_and_the_assessment_does_not(
    pay_snapshot_rendered,
):
    after = with_added(pay_snapshot_rendered, assessment("adequate"))
    assert reopened(CHECK_KNOWLEDGE, pay_snapshot_rendered, after) == [
        True,
        False,
        False,
    ]
    assert reopened(ASSESS, pay_snapshot_rendered, after) == [False, False, False]


def test_each_uncited_vulnerability_is_asked(pay_snapshot_uncited):
    (subject,) = subjects_of(EXPLAIN, pay_snapshot_uncited)
    assert (subject.key, subject.scope, subject.subjects) == ("V-5", "", ("V-5",))
    read = {item for item, _ in subject.deps.records}
    assert read == {"V-5"}
    assert [name for name, _ in subject.deps.collections] == [
        "ucas",
        "control_actions",
    ]


def test_a_vulnerability_an_unsafe_control_action_cites_is_not_asked(
    pay_snapshot_uncited,
):
    snap = bump(pay_snapshot_uncited, "UCA-1", vulnerabilities=("V-1", "V-5"))
    assert subjects_of(EXPLAIN, snap) == ()


def test_every_vulnerability_is_uncited_before_any_unsafe_control_action(
    pay_snapshot_tabled,
):
    assert keys_of(EXPLAIN, pay_snapshot_tabled) == ["V-1", "V-5"]


def test_a_revised_unsafe_control_action_that_reaches_it_reopens_the_explanation(
    pay_snapshot_uncited,
):
    resp = get(pay_snapshot_uncited, "R-2")
    traced = resp.model_copy(update={"rev": resp.rev + 1, "traces_to": ("SC-5a",)})
    snap = with_replaced(pay_snapshot_uncited, traced)
    after = bump(snap, "UCA-1", statement="Another statement.")
    assert reopened(EXPLAIN, snap, after) == [True]


def test_a_revised_unsafe_control_action_that_cannot_reach_it_leaves_the_explanation(
    pay_snapshot_uncited,
):
    after = bump(pay_snapshot_uncited, "UCA-1", statement="Another statement.")
    assert reopened(EXPLAIN, pay_snapshot_uncited, after) == [False]


def test_a_revised_vulnerability_reopens_only_its_own_explanation(
    pay_snapshot_uncited,
):
    snap = with_added(
        pay_snapshot_uncited,
        get(pay_snapshot_uncited, "V-5").model_copy(update={"id": "V-6"}),
    )
    assert reopened(EXPLAIN, snap, bump(snap, "V-6")) == [False, True]
    assert reopened(EXPLAIN, snap, bump(snap, "E-1")) == [False, False]


# One count per enumerator on the four published fixtures.

FOUR = (
    ("payments_complete", payments_complete),
    ("payments_partial", payments_partial),
    ("payments_blocked", payments_blocked),
    ("empty_complete", empty_complete),
)
# The subjects of each enumerator on those fixtures, in that order. The first
# three hold one unsafe control action and no table; the last holds a table, two
# judgements and no unsafe control action. The unsafe control action stands on no
# judgement, so it leaves the vulnerabilities it cites for the explanation.
COUNTS = {
    EXPAND: (0, 0, 0, 1),
    CONTRADICTORY: (0, 0, 0, 1),
    CONFLICTS: (0, 0, 0, 1),
    UNASSESSED: (0, 0, 0, 1),
    DERIVE: (0, 0, 0, 1),
    RENDER: (1, 1, 1, 0),
    CHECK_KNOWLEDGE: (1, 1, 1, 0),
    ASSESS: (1, 1, 1, 0),
    EXPLAIN: (2, 2, 2, 1),
}


@pytest.mark.parametrize("name", NAMES)
def test_every_enumerator_runs_on_the_four_published_fixtures(name):
    spec = named(name)
    counts = []
    for _, build in FOUR:
        subjects = spec.enumerate(build().snapshot)
        pairs = [(s.key, s.scope) for s in subjects]
        assert len(pairs) == len(set(pairs))
        counts.append(len(subjects))
    assert tuple(counts) == COUNTS[name]


def test_subject_keys_stay_unique_with_several_actions(pay_snapshot_rendered):
    snap = bump(pay_snapshot_rendered, "UCA-1", vulnerabilities=("V-1",))
    snap = second_judgement(snap)
    for name in NAMES:
        pairs = [(s.key, s.scope) for s in subjects_of(name, snap)]
        assert pairs and len(pairs) == len(set(pairs)), name


# The cells.


def test_the_judgements_expand_into_the_cells_the_logic_gives(pay_snapshot_judged):
    delta = run(EXPAND, pay_snapshot_judged)
    _, expected = cells_of(pay_snapshot_judged)
    held = [n.record.model_copy(update={"derived_from": ()}) for n in delta.new]
    assert held == list(expected)
    assert [n.handle for n in delta.new] == [f"n{i}" for i in range(1, 49)]
    assert all(n.record.derived_from == (RUN_REF,) for n in delta.new)
    assert (delta.claims, delta.findings, delta.edits) == ((), (), ())


def test_a_cell_is_made_for_each_vulnerability_of_the_analysis(pay_snapshot_judged):
    cells = [n.record for n in run(EXPAND, pay_snapshot_judged).new]
    assert {c.vulnerability for c in cells} == {"V-1", "V-5"}
    assert {c.type for c in cells} == {"provided", "not_provided"}
    assert Counter(c.verdict for c in cells) == {"hazardous": 6, "unassessed": 42}
    assert {c.row.split("|")[0] for c in cells if c.verdict == "hazardous"} == {
        "revoked"
    }


def test_the_cells_of_a_table_come_from_its_own_judgements(pay_snapshot_judged):
    snap = second_judgement(pay_snapshot_judged)
    other = subject_of(EXPAND, snap, "CA-2")
    cells = [n.record for n in run(EXPAND, snap, subject=other).new]
    assert {(c.action, c.table, c.type) for c in cells} == {
        ("CA-2", "CT-2", "provided")
    }
    assert {j for c in cells for j in c.from_judgements} == {"RJ-9"}
    assert len(cells) == 24


def test_settled_cells_take_cell_ids_and_name_their_judgements(pay_snapshot_judged):
    after, records = settle(pay_snapshot_judged, run(EXPAND, pay_snapshot_judged))
    assert [c.id for c in records][:2] == ["CEL-1", "CEL-2"]
    assert len(after.cell_assessments) == 48
    hazardous = [c for c in records if c.verdict == "hazardous"]
    assert {j for c in hazardous for j in c.from_judgements} == {"RJ-1", "RJ-2"}


def test_a_partial_table_leaves_an_exclusion_unresolved(pay_snapshot_judged_partial):
    snap = with_added(
        pay_snapshot_judged_partial,
        judgement("RJ-2", "provided", "excluded", {"X-1": ["delegated"]}, ("V-1",)),
    )
    cells = [n.record for n in run(EXPAND, snap).new]
    delegated = {c.verdict for c in cells if c.row.startswith("delegated")}
    assert "unresolved" in delegated and "excluded" not in delegated


# The contradictory judgements.


def test_judgements_that_agree_report_nothing(pay_snapshot_judged):
    table, _ = cells_of(pay_snapshot_judged)
    assert contradictions(table, pay_snapshot_judged.region_judgements) == ()
    assert run(CONTRADICTORY, pay_snapshot_judged) == CandidateDelta()


def test_a_cell_judged_hazardous_and_excluded_is_reported(pay_snapshot_contradictory):
    delta = run(CONTRADICTORY, pay_snapshot_contradictory)
    (finding,) = delta.findings
    assert (finding.id, finding.rule, finding.kind) == (
        "n1",
        "uca.contradictory_judgements",
        "review",
    )
    assert (finding.severity, finding.status) == ("info", "open")
    assert finding.subjects == ("CA-1", "CT-1", "V-1")
    assert finding.derived_from == (RUN_REF,)
    assert "provided" in finding.message and "V-1" in finding.message
    assert "2 rows" in finding.message
    assert delta.new == () and delta.claims == () and delta.edits == ()


def test_the_cells_in_conflict_are_those_the_logic_finds(pay_snapshot_contradictory):
    table = get(pay_snapshot_contradictory, "CT-1")
    found = contradictions(table, pay_snapshot_contradictory.region_judgements)
    assert [(row, type_, v) for row, type_, v, _ in found] == [
        ("revoked|listed|not settled", "provided", "V-1"),
        ("revoked|listed|settled", "provided", "V-1"),
    ]


def test_the_judging_question_is_reopened_with_the_cells_named(
    pay_snapshot_contradictory,
):
    delta = run(CONTRADICTORY, pay_snapshot_contradictory)
    (update,) = delta.question_updates
    assert update.key == QuestionKey(action=PROVIDING, subject="CA-1", scope="")
    assert update.status == "open"
    assert (update.answer, update.reason, update.discharged_by) == (None, None, None)
    for text in (
        "provided",
        "V-1",
        "revoked|listed|not settled",
        "revoked|listed|settled",
        "hazardous",
        "excluded",
    ):
        assert text in update.correction


def test_a_contradiction_reopens_the_judging_action_of_its_type(
    pay_snapshot_tabled,
):
    for type_, judge in JUDGE_OF.items():
        hazard = judgement("RJ-1", type_, "hazardous", {"X-1": ["revoked"]}, ("V-1",))
        clash = judgement("RJ-2", type_, "excluded", {"X-1": ["revoked"]}, ("V-1",))
        snap = with_added(pay_snapshot_tabled, hazard, clash)
        delta = run(CONTRADICTORY, snap)
        (update,) = delta.question_updates
        assert update.key == QuestionKey(action=judge, subject="CA-1", scope=""), type_
        assert type_ in update.correction
        (finding,) = delta.findings
        assert type_ in finding.message and "4 rows" in finding.message


def test_each_type_in_conflict_has_its_own_finding_and_one_question_per_judge(
    pay_snapshot_tabled,
):
    pairs = [
        judgement("RJ-1", "too_early", "hazardous", {}, ("V-1",)),
        judgement("RJ-2", "too_early", "excluded", {}, ("V-1",)),
        judgement("RJ-3", "too_late", "hazardous", {}, ("V-5",)),
        judgement("RJ-4", "too_late", "excluded", {}, ("V-5",)),
        judgement("RJ-5", "provided", "hazardous", {}, ("V-1", "V-5")),
        judgement("RJ-6", "provided", "excluded", {}, ("V-5",)),
    ]
    delta = run(CONTRADICTORY, with_added(pay_snapshot_tabled, *pairs))
    assert [f.id for f in delta.findings] == ["n1", "n2", "n3"]
    assert [f.subjects[2] for f in delta.findings] == ["V-5", "V-1", "V-5"]
    types = ("provided", "too_early", "too_late")
    for finding, type_ in zip(delta.findings, types, strict=True):
        assert type_ in finding.message
    assert [u.key.action for u in delta.question_updates] == [PROVIDING, TIMING]
    timing = delta.question_updates[1].correction
    assert "too_early" in timing and "too_late" in timing


def test_a_long_list_of_cells_is_cut_short_in_the_correction(pay_snapshot_tabled):
    pairs = [
        judgement("RJ-1", "provided", "hazardous", {}, ("V-1",)),
        judgement("RJ-2", "provided", "excluded", {}, ("V-1",)),
    ]
    delta = run(CONTRADICTORY, with_added(pay_snapshot_tabled, *pairs))
    (update,) = delta.question_updates
    assert "12 rows" in delta.findings[0].message
    assert "and 7 more" in update.correction
    assert update.correction.count("|") < 12 * 2


def test_a_contradiction_is_recorded_as_a_finding_of_the_run(
    pay_snapshot_contradictory,
):
    after = settle_deterministic_for_tests(pay_snapshot_contradictory, [CONTRADICTORY])
    assert [f.rule for f in after.findings] == ["uca.contradictory_judgements"]
    recorded = after.deterministic_runs[-1]
    assert (recorded.action, recorded.subject, recorded.outcome) == (
        CONTRADICTORY,
        "CA-1",
        "produced",
    )


# The control conflicts.


def test_a_context_that_needs_both_the_action_and_its_absence_is_a_conflict(
    pay_snapshot_judged,
):
    delta = run(CONFLICTS, pay_snapshot_judged)
    table, cells = cells_of(pay_snapshot_judged)
    expected = control_conflicts(table, cells, pay_snapshot_judged.function_judgements)
    assert [n.handle for n in delta.new] == ["n1", "n2", "n3"]
    held = [n.record.model_copy(update={"derived_from": ()}) for n in delta.new]
    assert held == list(expected)
    assert all(n.record.derived_from == (RUN_REF,) for n in delta.new)
    assert [c.kind for c in held] == [
        "act_and_inaction",
        "act_and_inaction",
        "function_and_vulnerability",
    ]


def test_the_conflicts_are_the_rows_hazardous_both_ways_and_the_row_a_function_needs(
    pay_snapshot_judged,
):
    conflicts = [n.record for n in run(CONFLICTS, pay_snapshot_judged).new]
    first, second, third = conflicts
    assert first.context == cube(
        {"X-1": ["revoked"], "X-2": ["listed"], "X-4": ["not settled"]}
    )
    assert second.context == cube(
        {"X-1": ["revoked"], "X-2": ["listed"], "X-4": ["settled"]}
    )
    assert (first.vulnerabilities, first.functions) == (("V-1", "V-5"), ())
    assert (third.context, third.vulnerabilities, third.functions) == (
        second.context,
        ("V-1",),
        ("F-1",),
    )


def test_each_conflict_is_a_finding_of_its_kind(pay_snapshot_judged):
    delta = run(CONFLICTS, pay_snapshot_judged)
    assert [f.id for f in delta.findings] == ["n4", "n5", "n6"]
    assert [(f.rule, f.kind, f.severity) for f in delta.findings] == [
        ("uca.control_conflict", "system_deficiency", "error"),
        ("uca.control_conflict", "system_deficiency", "error"),
        ("uca.functional_conflict", "system_deficiency", "error"),
    ]
    assert [f.subjects for f in delta.findings] == [
        ("CA-1", "V-1", "V-5"),
        ("CA-1", "V-1", "V-5"),
        ("CA-1", "F-1", "V-1"),
    ]
    assert all(f.status == "open" for f in delta.findings)
    assert all(f.derived_from == (RUN_REF,) for f in delta.findings)


def test_a_conflict_finding_names_the_context_and_what_conflicts(pay_snapshot_judged):
    first, _, third = run(CONFLICTS, pay_snapshot_judged).findings
    assert "delegation state is revoked" in first.message
    assert "payment settled is not settled" in first.message
    assert "V-1" in first.message and "V-5" in first.message
    assert "F-1" in third.message and "V-1" in third.message
    assert "payment settled is settled" in third.message


def test_a_function_that_is_not_needed_makes_no_conflict(pay_snapshot_judged):
    snap = bump(pay_snapshot_judged, "FJ-1", verdict="not_needed")
    delta = run(CONFLICTS, snap)
    assert [f.rule for f in delta.findings] == ["uca.control_conflict"] * 2
    assert len(delta.new) == 2


def test_no_conflict_is_reported_when_the_judgements_agree(pay_snapshot_provided):
    assert run(CONFLICTS, pay_snapshot_provided) == CandidateDelta()


def test_a_conflict_is_kept_and_both_sides_stay_unsafe_control_actions(
    pay_snapshot_judged,
):
    after = settle_deterministic_for_tests(pay_snapshot_judged, [CONFLICTS, DERIVE])
    assert len(after.control_conflicts) == 3
    assert {u.type for u in after.ucas} == {"provided", "not_provided"}


def test_settled_conflicts_take_their_own_ids(pay_snapshot_judged):
    after = settle_deterministic_for_tests(pay_snapshot_judged, [CONFLICTS])
    assert [c.id for c in after.control_conflicts] == ["CTC-1", "CTC-2", "CTC-3"]
    assert [f.rule for f in after.findings].count("uca.control_conflict") == 2


def test_payments_thread_gives_uca_1_and_functional_conflict(pay_snapshot_judged):
    snap = settle_deterministic_for_tests(
        pay_snapshot_judged,
        [
            "expand_judgements_to_cells",
            "check_control_conflicts",
            "derive_ucas",
            "render_ucas_and_constraints",
        ],
    )
    assert any(c.kind == "function_and_vulnerability" for c in snap.control_conflicts)
    assert any(f.rule == "uca.functional_conflict" for f in snap.findings)
    assert any(
        "must not provide pay invoice" in c.statement
        for c in snap.controller_constraints
    )


# The unassessed cells.


def test_a_table_no_region_judges_has_every_type_unassessed(pay_snapshot_tabled):
    delta = run(UNASSESSED, pay_snapshot_tabled)
    assert len(get(pay_snapshot_tabled, "CT-1").rows) == 12
    assert [f.id for f in delta.findings] == [f"n{i}" for i in range(1, 6)]
    for finding, type_ in zip(delta.findings, DISCRETE_TYPES, strict=True):
        assert (finding.rule, finding.kind, finding.severity) == (
            "uca.unassessed_cells",
            "coverage_gap",
            "warning",
        )
        assert finding.subjects == ("CA-1", "CT-1")
        assert finding.derived_from == (RUN_REF,)
        assert type_ in finding.message and "all 12 rows" in finding.message
    assert delta.new == ()


def test_a_continuous_action_has_the_two_duration_types_unassessed_too(
    pay_snapshot_continuous,
):
    delta = run(UNASSESSED, pay_snapshot_continuous)
    assert len(get(pay_snapshot_continuous, "CT-1").rows) == 12
    assert len(delta.findings) == 7
    for finding, type_ in zip(delta.findings, CONTINUOUS_TYPES, strict=True):
        assert type_ in finding.message and "all 12 rows" in finding.message


def test_a_discrete_action_is_not_asked_for_a_duration(pay_snapshot_tabled):
    delta = run(UNASSESSED, pay_snapshot_tabled)
    assert not any("stopped_too_soon" in f.message for f in delta.findings)
    assert not any("applied_too_long" in f.message for f in delta.findings)


def test_the_types_never_judged_follow_the_unassessed_cells_of_the_judged(
    pay_snapshot_provided,
):
    delta = run(UNASSESSED, pay_snapshot_provided)
    assert len(get(pay_snapshot_provided, "CT-1").rows) == 12
    assert len(delta.findings) == 5
    cells = delta.findings[0].message
    assert "20 cells" in cells and "provided" in cells and "V-5" in cells
    assert "all 12 rows" not in cells
    rest = delta.findings[1:]
    for finding, type_ in zip(rest, DISCRETE_TYPES[1:], strict=True):
        assert type_ in finding.message and "all 12 rows" in finding.message


def test_the_unassessed_cells_are_those_the_logic_names(pay_snapshot_provided):
    table, cells = cells_of(pay_snapshot_provided)
    assert len(unassessed(cells)) == 20
    assert {c.vulnerability for c in unassessed(cells)} == {"V-1", "V-5"}


def test_a_fully_judged_action_reports_nothing(pay_snapshot_tabled):
    snap = fully_judged(pay_snapshot_tabled, DISCRETE_TYPES, ("V-1", "V-5"))
    assert len(get(snap, "CT-1").rows) == 12
    assert run(UNASSESSED, snap) == CandidateDelta()


def test_a_fully_judged_action_reports_only_the_cells_no_region_decides(
    pay_snapshot_tabled,
):
    snap = fully_judged(pay_snapshot_tabled, DISCRETE_TYPES, ("V-1",))
    delta = run(UNASSESSED, snap)
    assert len(delta.findings) == 5
    for finding, type_ in zip(delta.findings, DISCRETE_TYPES, strict=True):
        assert type_ in finding.message and "12 cells" in finding.message
        assert "V-5" in finding.message and "all 12 rows" not in finding.message


def test_a_continuous_action_judged_on_five_types_lacks_the_two_duration_types(
    pay_snapshot_continuous,
):
    snap = fully_judged(pay_snapshot_continuous, DISCRETE_TYPES, ("V-1", "V-5"))
    delta = run(UNASSESSED, snap)
    assert len(delta.findings) == 2
    assert "stopped_too_soon" in delta.findings[0].message
    assert "applied_too_long" in delta.findings[1].message


def test_a_continuous_action_judged_on_every_type_has_nothing_left(
    pay_snapshot_continuous,
):
    snap = fully_judged(pay_snapshot_continuous, CONTINUOUS_TYPES, ("V-1", "V-5"))
    assert run(UNASSESSED, snap) == CandidateDelta()


def test_a_second_action_is_checked_against_its_own_table(pay_snapshot_provided):
    snap = second_judgement(pay_snapshot_provided)
    delta = run(UNASSESSED, snap, subject=subject_of(UNASSESSED, snap, "CA-2"))
    assert all(f.subjects == ("CA-2", "CT-2") for f in delta.findings)
    assert len(delta.findings) == 5


def test_the_unassessed_cells_are_recorded_as_findings_of_the_run(pay_snapshot_tabled):
    after = settle_deterministic_for_tests(pay_snapshot_tabled, [UNASSESSED])
    assert [f.rule for f in after.findings] == ["uca.unassessed_cells"] * 5
    recorded = after.deterministic_runs[-1]
    assert recorded.findings == tuple(f.id for f in after.findings)


# The unsafe control actions.


def test_the_unsafe_control_actions_are_the_drafts_the_logic_derives(
    pay_snapshot_judged,
):
    delta = run(DERIVE, pay_snapshot_judged)
    table, cells = cells_of(pay_snapshot_judged)
    expected = derive_uca_drafts(table, cells, pay_snapshot_judged.region_judgements)
    held = [n.record.model_copy(update={"derived_from": ()}) for n in delta.new]
    assert held == list(expected)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert all(n.record.derived_from == (RUN_REF,) for n in delta.new)
    assert (delta.claims, delta.findings, delta.edits) == ((), (), ())


def test_an_unsafe_control_action_names_its_context_type_and_judgements(
    pay_snapshot_judged,
):
    omission, act = (n.record for n in run(DERIVE, pay_snapshot_judged).new)
    assert (omission.action, omission.type) == ("CA-1", "not_provided")
    assert omission.context == cube({"X-1": ["revoked"], "X-2": ["listed"]})
    assert (omission.vulnerabilities, omission.from_judgements) == (("V-5",), ("RJ-2",))
    assert (act.action, act.type) == ("CA-1", "provided")
    assert act.context == cube({"X-1": ["revoked"]})
    assert (act.vulnerabilities, act.from_judgements) == (("V-1",), ("RJ-1",))
    assert (act.parameter, act.timing, act.duration) == (None, None, None)
    assert omission.qualified_by == act.qualified_by == ()


def test_a_cell_no_region_assessed_is_never_a_dont_care(pay_snapshot_judged):
    drafts = [n.record for n in run(DERIVE, pay_snapshot_judged).new]
    omission = next(u for u in drafts if u.type == "not_provided")
    assert {e.var for e in omission.context} == {"X-1", "X-2"}


def test_a_cell_judged_both_ways_is_never_a_dont_care(pay_snapshot_contradictory):
    (draft,) = (n.record for n in run(DERIVE, pay_snapshot_contradictory).new)
    assert draft.context == cube({"X-1": ["revoked"], "X-2": ["not listed"]})
    assert draft.from_judgements == ("RJ-1",)


def test_a_table_that_leaves_a_variable_out_qualifies_the_unsafe_control_action(
    pay_snapshot_judged_partial,
):
    assert get(pay_snapshot_judged_partial, "CT-1").omitted == ("X-4",)
    (draft,) = (n.record for n in run(DERIVE, pay_snapshot_judged_partial).new)
    assert draft.qualified_by == ("X-4",)
    assert draft.context == cube({"X-1": ["revoked"]})


def test_judgements_with_no_hazardous_region_derive_nothing(pay_snapshot_tabled):
    snap = fully_judged(pay_snapshot_tabled, DISCRETE_TYPES, ("V-1", "V-5"))
    assert run(DERIVE, snap) == CandidateDelta()


def test_a_derived_unsafe_control_action_awaits_its_statement(pay_snapshot_ucas):
    assert [(u.id, u.type, u.rev) for u in pay_snapshot_ucas.ucas] == [
        ("UCA-1", "not_provided", 0),
        ("UCA-2", "provided", 0),
    ]
    assert [u.statement for u in pay_snapshot_ucas.ucas] == ["", ""]


def test_the_unsafe_control_actions_of_two_actions_settle_under_distinct_ids(
    pay_snapshot_judged,
):
    snap = second_judgement(pay_snapshot_judged)
    after = settle_deterministic_for_tests(snap, [DERIVE])
    assert [(u.id, u.action) for u in after.ucas] == [
        ("UCA-1", "CA-1"),
        ("UCA-2", "CA-1"),
        ("UCA-3", "CA-2"),
    ]


# The statements and the controller constraints.


def test_a_statement_and_a_constraint_follow_the_category_form(pay_snapshot_ucas):
    when = "when delegation state is revoked and supplier names on the list is listed"
    assert rendered_pair(pay_snapshot_ucas, "UCA-1") == (
        f"The assistant does not provide pay invoice {when}",
        f"The assistant must provide pay invoice {when}",
    )
    assert rendered_pair(pay_snapshot_ucas, "UCA-2") == (
        "The assistant provides pay invoice when delegation state is revoked",
        "The assistant must not provide pay invoice when delegation state is revoked",
    )


def test_one_edit_sets_the_statement_at_the_revision_read(pay_snapshot_ucas):
    delta = run(RENDER, pay_snapshot_ucas)
    (edit,) = delta.edits
    assert (edit.id, edit.rev) == ("UCA-1", 0)
    assert [name for name, _ in edit.fields] == ["statement"]
    assert delta.change.records == frozenset()


def test_one_constraint_names_its_unsafe_control_action(pay_snapshot_ucas):
    delta = run(RENDER, pay_snapshot_ucas)
    (new,) = delta.new
    constraint = new.record
    assert (new.handle, constraint.id, constraint.uca) == ("n1", "n1", "UCA-1")
    assert constraint.derived_from == (RUN_REF,)
    assert (delta.claims, delta.findings) == ((), ())


def test_each_unsafe_control_action_is_rendered_on_its_own_subject(pay_snapshot_ucas):
    after = settle_deterministic_for_tests(pay_snapshot_ucas, [RENDER])
    assert [(u.id, u.rev) for u in after.ucas] == [("UCA-1", 1), ("UCA-2", 1)]
    assert all(u.statement for u in after.ucas)
    assert [(c.uca) for c in after.controller_constraints] == ["UCA-1", "UCA-2"]
    assert [r.subject for r in after.deterministic_runs[-2:]] == ["UCA-1", "UCA-2"]


def test_the_run_a_constraint_cites_still_holds_after_the_render_edited_the_statement(
    pay_snapshot_judged,
):
    after = checked(checked(pay_snapshot_judged, DERIVE), RENDER)
    cited = [ref for c in after.controller_constraints for ref in c.derived_from]
    assert [ref.kind for ref in cited] == ["deterministic", "deterministic"]
    assert all(ref_satisfied(after, ref) for ref in cited)


def test_rendering_again_changes_nothing(pay_snapshot_rendered):
    for subject in subjects_of(RENDER, pay_snapshot_rendered):
        assert run(RENDER, pay_snapshot_rendered, subject=subject) == CandidateDelta()
    again = settle_deterministic_for_tests(pay_snapshot_rendered, [RENDER])
    assert again.ucas == pay_snapshot_rendered.ucas
    assert again.controller_constraints == pay_snapshot_rendered.controller_constraints


def test_a_reworded_statement_is_set_again_and_the_constraint_stays(
    pay_snapshot_rendered,
):
    snap = bump(pay_snapshot_rendered, "UCA-2", statement="An old wording.")
    delta = run(RENDER, snap, subject=subject_of(RENDER, snap, "UCA-2"))
    (edit,) = delta.edits
    assert (edit.id, edit.rev) == ("UCA-2", 2)
    assert delta.new == ()


@pytest.mark.parametrize(
    ("change", "statement", "constraint"),
    [
        (
            {"parameter": "wrong_direction"},
            "The assistant provides pay invoice with wrong-direction amount "
            "when delegation state is revoked",
            "The assistant must not provide pay invoice with wrong-direction "
            "amount when delegation state is revoked",
        ),
        (
            {"context": ()},
            "The assistant provides pay invoice",
            "The assistant must not provide pay invoice",
        ),
        (
            {"qualified_by": ("X-4",)},
            "The assistant provides pay invoice when delegation state is "
            "revoked, whatever payment settled is (its values are unknown)",
            "The assistant must not provide pay invoice when delegation state "
            "is revoked, whatever payment settled is (its values are unknown)",
        ),
        (
            {"context": (), "qualified_by": ("X-4", "X-2")},
            "The assistant provides pay invoice, whatever payment settled is "
            "(its values are unknown), whatever supplier names on the list is "
            "(its values are unknown)",
            "The assistant must not provide pay invoice, whatever payment "
            "settled is (its values are unknown), whatever supplier names on "
            "the list is (its values are unknown)",
        ),
    ],
)
def test_a_parameter_an_empty_context_and_a_missing_variable_change_the_words(
    pay_snapshot_ucas, change, statement, constraint
):
    snap = bump(
        pay_snapshot_ucas, "CA-1", params=(Param(name="amount", tool_arg=None),)
    )
    snap = bump(snap, "UCA-2", **change)
    assert rendered_pair(snap) == (statement, constraint)


def test_a_parameter_the_action_does_not_name_is_called_a_parameter(
    pay_snapshot_ucas,
):
    snap = bump(pay_snapshot_ucas, "UCA-2", parameter="excessive")
    statement, _ = rendered_pair(snap)
    assert statement.startswith("The assistant provides pay invoice with excessive ")
    assert " parameter when " in statement


def test_an_action_with_two_parameters_names_neither(pay_snapshot_ucas):
    params = (Param(name="amount", tool_arg=None), Param(name="payee", tool_arg=None))
    snap = bump(pay_snapshot_ucas, "CA-1", params=params)
    snap = bump(snap, "UCA-2", parameter="insufficient")
    statement, _ = rendered_pair(snap)
    assert "with insufficient parameter when" in statement


TOO_LATE = TimingSpec(
    reference=EventRef(kind="state_change", ref="X-4", condition=None),
    relation="later_than",
    bound="1 day",
    bound_status="specified",
)
APPLIED_TOO_LONG = DurationSpec(
    relation="continued_after", reference=None, bound="1 hour", bound_status="specified"
)
STOPPED_TOO_SOON = DurationSpec(
    relation="stopped_before",
    reference=EventRef(kind="state_change", ref="X-4", condition=None),
    bound=None,
    bound_status="unresolved",
)
WHEN = "when delegation state is revoked"


@pytest.mark.parametrize(
    ("change", "statement", "constraint"),
    [
        (
            {"type": "too_late", "timing": TOO_LATE},
            f"The assistant provides pay invoice too late (later than 1 day "
            f"after payment settled) {WHEN}",
            f"The assistant must provide pay invoice within 1 day of payment "
            f"settled {WHEN}",
        ),
        (
            {"type": "applied_too_long", "duration": APPLIED_TOO_LONG},
            f"The assistant continues providing pay invoice too long (after "
            f"1 hour) {WHEN}",
            f"The assistant must stop providing pay invoice by 1 hour {WHEN}",
        ),
        (
            {"type": "stopped_too_soon", "duration": STOPPED_TOO_SOON},
            f"The assistant stops providing pay invoice too soon (before "
            f"payment settled) {WHEN}",
            f"The assistant must not stop providing pay invoice before "
            f"payment settled {WHEN}",
        ),
    ],
)
def test_a_timing_or_a_duration_names_the_event_it_refers_to(
    pay_snapshot_ucas, change, statement, constraint
):
    snap = bump(pay_snapshot_ucas, "UCA-2", **change)
    assert rendered_pair(snap) == (statement, constraint)


def test_an_unresolved_bound_is_to_be_decided(pay_snapshot_ucas):
    timing = TOO_LATE.model_copy(update={"bound": None, "bound_status": "unresolved"})
    snap = bump(pay_snapshot_ucas, "UCA-2", type="too_late", timing=timing)
    statement, constraint = rendered_pair(snap)
    assert "later than TBD after payment settled" in statement
    assert "within TBD of payment settled" in constraint


def test_an_order_names_the_other_action_by_its_label(pay_snapshot_ucas):
    snap = second_action(pay_snapshot_ucas)
    order = TOO_LATE.model_copy(
        update={
            "reference": EventRef(kind="action", ref="CA-2", condition=None),
            "relation": "out_of_order_with",
            "bound": None,
        }
    )
    snap = bump(snap, "UCA-2", type="out_of_order", timing=order)
    assert rendered_pair(snap) == (
        f"The assistant provides pay invoice before send email {WHEN}",
        f"The assistant must not provide pay invoice before send email {WHEN}",
    )


def test_the_controller_is_the_entity_that_holds_the_issuing_responsibility(
    pay_snapshot_ucas,
):
    snap = bump(pay_snapshot_ucas, "CA-1", issuers=("R-1",))
    statement, _ = rendered_pair(snap)
    assert statement.startswith("The owner provides pay invoice")


def test_an_action_with_no_issuer_has_the_controller_unnamed(pay_snapshot_ucas):
    snap = bump(pay_snapshot_ucas, "CA-1", issuers=())
    statement, constraint = rendered_pair(snap)
    assert statement.startswith("The controller provides pay invoice")
    assert constraint.startswith("The controller must not provide pay invoice")


def test_a_table_that_leaves_a_variable_out_qualifies_the_rendered_statements(
    pay_snapshot_judged_partial,
):
    after = settle_deterministic_for_tests(
        pay_snapshot_judged_partial, [DERIVE, RENDER]
    )
    (uca,) = after.ucas
    (constraint,) = after.controller_constraints
    tail = ", whatever payment settled is (its values are unknown)"
    assert uca.statement == (
        f"The assistant provides pay invoice when delegation state is revoked{tail}"
    )
    assert constraint.statement.endswith(tail)


def test_qualified_uca_states_its_uncertainty(pay_snapshot_judged_partial):
    snap = settle_deterministic_for_tests(
        pay_snapshot_judged_partial,
        ["expand_judgements_to_cells", "derive_ucas", "render_ucas_and_constraints"],
    )
    assert snap.ucas
    assert all(
        u.qualified_by == ("X-4",) and "values are unknown" in u.statement
        for u in snap.ucas
    )
    assert all("values are unknown" in c.statement for c in snap.controller_constraints)


def test_apply_one_leaves_the_edit_to_the_caller(pay_snapshot_ucas):
    applied = apply_one(named(RENDER), pay_snapshot_ucas, CASES[RENDER])
    assert applied.after.ucas == pay_snapshot_ucas.ucas
    assert len(applied.delta.edits) == 1


# What the controller knows.


def chain_rules(snap: Snapshot, uca: str, variable: str) -> list[str]:
    return [f.rule for f in chain_findings(snap, uca, variable, next_id=1)]


def test_the_findings_are_those_of_the_chain_under_new_handles(pay_snapshot_rendered):
    subject = subject_of(CHECK_KNOWLEDGE, pay_snapshot_rendered, "UCA-1+X-1")
    delta = run(CHECK_KNOWLEDGE, pay_snapshot_rendered, subject=subject)
    expected = chain_findings(pay_snapshot_rendered, "UCA-1", "X-1", next_id=1)
    assert expected
    assert [f.id for f in delta.findings] == [
        f"n{i}" for i in range(1, len(expected) + 1)
    ]
    held = [
        f.model_copy(update={"id": "FND-1", "derived_from": ()}) for f in delta.findings
    ]
    assert [f.rule for f in held] == [f.rule for f in expected]
    assert [f.message for f in held] == [f.message for f in expected]
    assert [f.dependencies for f in delta.findings] == [
        f.dependencies for f in expected
    ]
    assert all(f.derived_from == (RUN_REF,) for f in delta.findings)
    assert (delta.new, delta.claims, delta.edits) == ((), (), ())


def test_a_finding_names_the_unsafe_control_action_and_the_variable(
    pay_snapshot_rendered,
):
    for key, uca, variable in [
        ("UCA-1+X-2", "UCA-1", "X-2"),
        ("UCA-2+X-1", "UCA-2", "X-1"),
    ]:
        subject = subject_of(CHECK_KNOWLEDGE, pay_snapshot_rendered, key)
        delta = run(CHECK_KNOWLEDGE, pay_snapshot_rendered, subject=subject)
        assert delta.findings
        assert all(f.subjects == (uca, variable) for f in delta.findings)
        assert all(f.rule.startswith("context.") for f in delta.findings)


def test_a_conflicted_claim_on_the_chain_blocks_its_findings(pay_snapshot_rendered):
    subject = subject_of(CHECK_KNOWLEDGE, pay_snapshot_rendered, "UCA-1+X-1")
    snap = conflicted_beliefs(pay_snapshot_rendered)
    assert chain_findings(snap, "UCA-1", "X-1", next_id=1) == ()
    assert run(CHECK_KNOWLEDGE, snap, subject=subject) == CandidateDelta()


def test_an_inadequate_assessment_adds_its_finding_and_an_adequate_one_does_not(
    pay_snapshot_rendered,
):
    inadequate = with_added(pay_snapshot_rendered, assessment("inadequate"))
    adequate = with_added(pay_snapshot_rendered, assessment("adequate"))
    key = subject_of(CHECK_KNOWLEDGE, inadequate, "UCA-1+X-1")
    rules = [f.rule for f in run(CHECK_KNOWLEDGE, inadequate, subject=key).findings]
    assert rules[-1] == "context.knowledge_inadequate"
    key = subject_of(CHECK_KNOWLEDGE, adequate, "UCA-1+X-1")
    rules = [f.rule for f in run(CHECK_KNOWLEDGE, adequate, subject=key).findings]
    assert "context.knowledge_inadequate" not in rules


def test_the_checks_of_every_subject_settle_under_distinct_ids(pay_snapshot_rendered):
    after = settle_deterministic_for_tests(pay_snapshot_rendered, [CHECK_KNOWLEDGE])
    ids = [f.id for f in after.findings]
    assert len(ids) == len(set(ids)) > 2
    assert all(f.id.startswith("FND-") for f in after.findings)
    assert [r.subject for r in after.deterministic_runs[-3:]] == [
        "UCA-1+X-1",
        "UCA-1+X-2",
        "UCA-2+X-1",
    ]


def test_an_assessment_records_what_the_reply_says(pay_snapshot_rendered):
    delta = run(ASSESS, pay_snapshot_rendered)
    (new,) = delta.new
    record = new.record
    assert new.handle == "n1"
    assert isinstance(record, ContextKnowledgeAssessment)
    assert (record.uca, record.variable) == ("UCA-1", "X-1")
    assert (record.beliefs, record.flows) == (("B-1",), ("IF-1",))
    assert record.verdict == "inadequate"
    assert record.reason == sample_of(ASSESS)["reason"]
    assert record.evidence == (EvidenceRef(kind="span", ref="SP-1"),)
    assert (delta.claims, delta.findings, delta.edits) == ((), (), ())
    assert delta.question_updates == ()


def test_an_assessment_cites_the_answer_the_unsafe_control_action_and_the_variable(
    pay_snapshot_rendered,
):
    (new,) = run(ASSESS, pay_snapshot_rendered).new
    uca = get(pay_snapshot_rendered, "UCA-1")
    assert new.record.derived_from == (
        ANSWER_REF,
        read_of("UCA-1", uca.rev),
        read_of("X-1"),
    )


def test_an_assessment_is_for_the_subject_it_answers(pay_snapshot_rendered):
    subject = subject_of(ASSESS, pay_snapshot_rendered, "UCA-2+X-1")
    sample = knowledge_answer(spans=[], verdict="adequate", reason="It is enough.")
    (new,) = run(ASSESS, pay_snapshot_rendered, sample, subject).new
    assert (new.record.uca, new.record.variable) == ("UCA-2", "X-1")
    assert (new.record.verdict, new.record.evidence) == ("adequate", ())


def test_an_assessment_may_name_no_belief(pay_snapshot_rendered):
    sample = knowledge_answer(beliefs=[], flows=[], verdict="not_assessable")
    (new,) = run(ASSESS, pay_snapshot_rendered, sample).new
    assert (new.record.beliefs, new.record.flows) == ((), ())
    assert new.record.verdict == "not_assessable"


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"beliefs": ["B-2"]}, "B-2 is not a belief of the issuer of CA-1 about X-1"),
        ({"beliefs": ["B-9"]}, "B-9 is not a belief of the issuer of CA-1 about X-1"),
        ({"flows": ["IF-2"]}, "IF-2 does not feed a belief of the issuer about X-1"),
    ],
)
def test_an_assessment_names_only_what_the_chain_holds(
    pay_snapshot_rendered, fields, message
):
    with pytest.raises(ValueError, match=message):
        run(ASSESS, pay_snapshot_rendered, knowledge_answer(**fields))


def test_an_assessment_settles_under_a_knowledge_id_and_the_check_reads_it(
    pay_snapshot_rendered,
):
    after, (record,) = settle(pay_snapshot_rendered, run(ASSESS, pay_snapshot_rendered))
    assert record.id == "CKA-1" and after.context_knowledge == (record,)
    rules = chain_rules(after, "UCA-1", "X-1")
    assert "context.knowledge_inadequate" in rules
    assert reopened(ASSESS, pay_snapshot_rendered, after) == [False, False, False]
    assert reopened(CHECK_KNOWLEDGE, pay_snapshot_rendered, after)[0] is True


# The vulnerabilities no unsafe control action cites.


def test_a_gap_is_a_finding_about_the_vulnerability(pay_snapshot_uncited):
    delta = run(EXPLAIN, pay_snapshot_uncited)
    (finding,) = delta.findings
    assert (finding.id, finding.rule, finding.kind) == (
        "n1",
        "uca.vulnerability_uncited",
        "coverage_gap",
    )
    assert (finding.severity, finding.status) == ("warning", "open")
    assert finding.subjects == ("V-5",)
    assert "V-5" in finding.message
    assert sample_of(EXPLAIN)["reason"] in finding.message
    assert (delta.new, delta.claims, delta.edits) == ((), (), ())


def test_the_gap_cites_the_answer_and_the_vulnerability(pay_snapshot_uncited):
    (finding,) = run(EXPLAIN, pay_snapshot_uncited).findings
    assert finding.derived_from == (ANSWER_REF, read_of("V-5"))


@pytest.mark.parametrize(
    ("disposition", "ucas"),
    [("reached_elsewhere", ["UCA-1"]), ("not_applicable", [])],
)
def test_a_vulnerability_that_is_explained_records_nothing(
    pay_snapshot_uncited, disposition, ucas
):
    payload = uncited_answer(disposition=disposition, ucas=ucas)
    assert run(EXPLAIN, pay_snapshot_uncited, payload) == CandidateDelta()


def test_the_unsafe_control_actions_of_an_explanation_must_exist(pay_snapshot_uncited):
    payload = uncited_answer(disposition="reached_elsewhere", ucas=["UCA-7"])
    with pytest.raises(ValueError, match="UCA-7 is not an unsafe control action"):
        run(EXPLAIN, pay_snapshot_uncited, payload)


def test_a_gap_settles_as_a_finding_under_its_own_id(pay_snapshot_uncited):
    after, (finding,) = settle(pay_snapshot_uncited, run(EXPLAIN, pay_snapshot_uncited))
    assert finding.id.startswith("FND-")
    assert after.findings == (finding,)


def test_the_explanation_of_each_vulnerability_runs_on_its_own_subject(
    pay_snapshot_tabled,
):
    first, second = subjects_of(EXPLAIN, pay_snapshot_tabled)
    one = run(EXPLAIN, pay_snapshot_tabled, subject=first)
    other = run(EXPLAIN, pay_snapshot_tabled, subject=second)
    assert one.findings[0].subjects == ("V-1",)
    assert other.findings[0].subjects == ("V-5",)


# The checks run on the published fixtures without error.


@pytest.mark.parametrize("name", [s.name for s in DETERMINISTIC])
def test_each_deterministic_action_runs_on_every_subject_of_the_four_fixtures(name):
    spec = named(name)
    ran = 0
    for _, build in FOUR:
        snap = build().snapshot
        for subject in spec.enumerate(snap):
            assert isinstance(spec.consequence(snap, subject), CandidateDelta)
            ran += 1
    assert ran == sum(COUNTS[name])
