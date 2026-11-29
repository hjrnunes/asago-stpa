"""Tests for the actions that choose the context variables of a control action,
build its context table and judge each region of the table: the candidate
variables, their selection, the table, the judgements of providing, not
providing, timing and duration, and the need of a system function."""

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

from asago_stpa.delta import CandidateDelta
from asago_stpa.logic.candidates import context_variable_candidates
from asago_stpa.logic.cubes import contains
from asago_stpa.logic.judgements import expand_cells
from asago_stpa.method.common import ANSWER_REF, RUN_REF
from asago_stpa.method.define_purpose import (
    DEFINE_PURPOSE_SPECS,
    UNSTATED_DOMAIN,
)
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.identify_ucas import IDENTIFY_UCAS_SPECS
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.method.structure_review import (
    STRUCTURE_ASSESS_SPECS,
    STRUCTURE_CHECK_SPECS,
    STRUCTURE_REVIEW_SPECS,
)
from asago_stpa.method.structure_sources import (
    STRUCTURE_BELIEF_SPECS,
    STRUCTURE_BUILD_SPECS,
    STRUCTURE_SOURCE_SPECS,
)
from asago_stpa.model.base import (
    CubeEntry,
    EvidenceRef,
    ProvenanceRef,
    deps_digest,
)
from asago_stpa.model.claims import (
    Claim,
    ClaimConflict,
    ClaimResolution,
    ClaimScope,
    DomainValue,
    UnknownValue,
)
from asago_stpa.model.purpose import SystemFunction
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import (
    Belief,
    ContextSelection,
    Param,
    Variable,
)
from asago_stpa.model.ucas import ContextTable, FunctionJudgement, RegionJudgement

PROPOSE = "propose_context_variables"
SELECT = "select_context_variables"
BUILD = "build_context_table"
PROVIDING = "judge_providing"
NOT_PROVIDING = "judge_not_providing"
TIMING = "judge_timing"
DURATION = "judge_duration"
FUNCTION_NEED = "judge_function_need"
# The checks of the cells that read what the judgements record.
CONTRADICTORY = "check_contradictory_judgements"
CONFLICTS = "check_control_conflicts"
UNASSESSED = "check_unassessed_cells"

NAMES = (
    PROPOSE,
    SELECT,
    BUILD,
    PROVIDING,
    NOT_PROVIDING,
    TIMING,
    DURATION,
    FUNCTION_NEED,
)
SPECS = tuple(s for s in IDENTIFY_UCAS_SPECS if s.name in NAMES)
EXPECTED_KINDS = {"judgement": 6, "deterministic": 2}
EXPECTED_LABELS = {"transcription": 3, "operationalisation": 5}
OLD_CODES = {name: f"U{code}" for code, name in enumerate(NAMES, 1)}
JUDGEMENT = tuple(s for s in SPECS if s.kind == "judgement")
DETERMINISTIC = tuple(s for s in SPECS if s.kind == "deterministic")
CASES = {case.name: case for case in cases_for(SPECS)}

HANDBOOK = "STPA Handbook"
THESIS = "Thomas thesis"
STEP = "identify_ucas"
FAMILY = "judge_control_actions"
EXTENSIONS = ("loss_statements", "tool_schema", "spans")
# The view of the question that selects the context variables shows the
# sentences unasked.
SELECT_EXTENSIONS = ("loss_statements", "tool_schema")
CONTEXT_CITATION = (THESIS, "sections 3.1 and 3.2, context variables")

# The family, the extensions and the gates of each judgement action.
SHAPE = {
    SELECT: (FAMILY, SELECT_EXTENSIONS, (BUILD,)),
    PROVIDING: (FAMILY, EXTENSIONS, (CONTRADICTORY, CONFLICTS, UNASSESSED)),
    NOT_PROVIDING: (FAMILY, EXTENSIONS, (CONTRADICTORY, CONFLICTS, UNASSESSED)),
    TIMING: (FAMILY, EXTENSIONS, (CONTRADICTORY, UNASSESSED)),
    DURATION: (FAMILY, EXTENSIONS, (CONTRADICTORY, UNASSESSED)),
    FUNCTION_NEED: (FAMILY, EXTENSIONS, (CONFLICTS,)),
}
CITED = {
    PROPOSE: [CONTEXT_CITATION, (HANDBOOK, "p. 46, belief categories")],
    SELECT: [
        CONTEXT_CITATION,
        (HANDBOOK, "pp. 34 to 41, identifying unsafe control actions"),
    ],
    BUILD: [(THESIS, "section 4.2, context tables")],
    PROVIDING: [
        (THESIS, "section 3.3.1 and Table 6, providing a control action"),
        (HANDBOOK, "p. 41, parameter values"),
    ],
    NOT_PROVIDING: [(THESIS, "section 3.3.2, not providing a control action")],
    TIMING: [
        (THESIS, "Table 6, too early, too late and out of order"),
        (HANDBOOK, "Tables 2.3 and 2.5, timing and order"),
    ],
    DURATION: [
        (HANDBOOK, "p. 36, item 4, stopped too soon and applied too long"),
        (THESIS, "footnote 8, stop commands"),
    ],
    FUNCTION_NEED: [(THESIS, "section 4.5, function need")],
}
SUBSTITUTED = set(NAMES) - {PROVIDING, NOT_PROVIDING, FUNCTION_NEED}
REQUIRES = {
    PROPOSE: (
        "derive_system_constraints",
        "allocate_variables",
        "identify_beliefs",
        "trace_control_paths",
        "apply_structure_revisions",
        "assess_coordination",
    ),
    SELECT: (PROPOSE,),
    BUILD: (SELECT,),
    PROVIDING: (BUILD,),
    NOT_PROVIDING: (BUILD,),
    TIMING: (BUILD,),
    DURATION: (BUILD,),
    FUNCTION_NEED: (BUILD, "identify_system_functions"),
}
FIXTURES = {
    PROPOSE: "pay_snapshot_controllers",
    SELECT: "pay_snapshot_domained",
    BUILD: "pay_snapshot_unknown_domain",
    PROVIDING: "pay_snapshot_tabled",
    NOT_PROVIDING: "pay_snapshot_tabled",
    TIMING: "pay_snapshot_tabled",
    DURATION: "pay_snapshot_continuous",
    FUNCTION_NEED: "pay_snapshot_tabled",
}

# The actions that judge the regions of one table, by the type they record, the
# fields their regions add, and the fixture whose table they judge.
REGION_JUDGES = (PROVIDING, NOT_PROVIDING, TIMING, DURATION)
TIMING_SPEC = {
    "reference": {"kind": "state_change", "ref": "X-4", "condition": None},
    "relation": "later_than",
    "bound": "1 day",
    "bound_status": "specified",
}
DURATION_SPEC = {
    "relation": "continued_after",
    "reference": None,
    "bound": "1 hour",
    "bound_status": "specified",
}
EXTRA_FIELDS = {
    PROVIDING: {},
    NOT_PROVIDING: {},
    TIMING: {"type": "too_late", "timing": TIMING_SPEC},
    DURATION: {"type": "applied_too_long", "duration": DURATION_SPEC},
}
RECORDED_TYPE = {
    PROVIDING: "provided",
    NOT_PROVIDING: "not_provided",
    TIMING: "too_late",
    DURATION: "applied_too_long",
}
JUDGED_ON = {name: FIXTURES[name] for name in REGION_JUDGES}


def named(name: str) -> ActionSpec:
    return by_name(name)


def sample_of(name: str) -> dict:
    return CASES[name].sample


def subjects_of(name: str, snap: Snapshot):
    return named(name).enumerate(snap)


def keys_of(name: str, snap: Snapshot) -> list[str]:
    return [s.key for s in subjects_of(name, snap)]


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


def claim_of(claim_id: str, variable: str, items: set[str], **fields) -> Claim:
    defaults = {
        "id": claim_id,
        "subject": variable,
        "attribute": "domain",
        "scope": ClaimScope(items=frozenset(items), exhaustive=True),
        "polarity": "asserts",
        "value": DomainValue(kind="domain"),
        "basis": "assumption",
        "evidence": (),
        "rationale": "Proposed for the test.",
    }
    return Claim(**{**defaults, **fields})


def in_conflict(snap: Snapshot, variable: str, attribute: str) -> Snapshot:
    """`snap` with a conflict `CCF-9` on the attribute of the variable."""
    conflict = ClaimConflict(
        id="CCF-9",
        subject=variable,
        attribute=attribute,
        claims=(("CL-8", 0), ("CL-9", 0)),
        overlap=ClaimScope(items=frozenset({"settled"})),
        rule="single_valued",
    )
    return with_added(snap, conflict)


def settled(snap: Snapshot) -> Snapshot:
    """`snap` with a resolution of its conflict `CCF-9`."""
    resolution = ClaimResolution(
        id="RES-9",
        conflict="CCF-9",
        against=(("CL-8", 0), ("CL-9", 0)),
        outcome="withdraw",
        keep=(),
        new_claims=(),
        reason="The owner chose.",
        resolved_by="tester",
    )
    return with_added(snap, resolution)


def crowded(snap: Snapshot, sizes: dict[str, int]) -> Snapshot:
    """`snap` with a domain of the given size for each variable of `sizes` and a
    selection of those variables for `CA-1`."""
    claims = tuple(
        claim_of(f"CL-{number}", variable, {f"v{i:02}" for i in range(size)})
        for number, (variable, size) in enumerate(sizes.items(), 1)
    )
    selection = ContextSelection(id="CSN-1", action="CA-1", variables=tuple(sizes))
    return with_added(snap, *claims, selection)


def second_action(snap: Snapshot, **changes) -> Snapshot:
    """`snap` with a second confirmed action `CA-2`."""
    second = get(snap, "CA-1").model_copy(
        update={"id": "CA-2", "label": "send_email", **changes}
    )
    return with_added(snap, second)


def table_for(snap: Snapshot, action: str, table_id: str) -> Snapshot:
    """`snap` with the table `table_id` of `action`, a copy of `CT-1`."""
    table = get(snap, "CT-1").model_copy(update={"id": table_id, "action": action})
    return with_added(snap, table)


def selection_answer(selected: list[str], new: tuple = ()) -> dict:
    return {"kind": "answer", "selected": selected, "new": list(new)}


def new_variable(handle: str = "n1", /, **fields) -> dict:
    return {
        "handle": handle,
        "name": "invoice approval",
        "domain": ["approved", "not approved"],
        "spans": [],
        **fields,
    }


def region(**fields) -> dict:
    return {
        "verdict": "hazardous",
        "context": [{"var": "X-1", "values": ["revoked"]}],
        "vulnerabilities": ["V-1"],
        "scope_assumptions": [],
        "rationale": "A revoked delegation leaves no approval behind it.",
        **fields,
    }


def regions(*items: dict) -> dict:
    return {"kind": "answer", "regions": list(items)}


def judged_region(name: str, **fields) -> dict:
    return region(**{**EXTRA_FIELDS[name], **fields})


def function_region(**fields) -> dict:
    return {
        "verdict": "needed",
        "context": [{"var": "X-1", "values": ["delegated"]}],
        "functions": ["F-1"],
        "rationale": "Paying approved invoices needs the action here.",
        **fields,
    }


def judged_snapshot(name: str, request) -> Snapshot:
    return request.getfixturevalue(JUDGED_ON[name])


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
    rows = [case.name for case in ACTION_MANIFEST]
    first = (
        len(DEFINE_PURPOSE_SPECS)
        + len(STRUCTURE_SOURCE_SPECS)
        + len(STRUCTURE_REVIEW_SPECS)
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


def test_the_family_holds_the_judgement_actions_in_method_order():
    family = next(f for f in FAMILIES if f.name == FAMILY)
    assert family.fan_out == "per_control_action"
    assert list(family.actions) == [s.name for s in JUDGEMENT]


def test_cited_specs_name_a_published_source():
    for spec in SPECS:
        assert [(c.source, c.locator) for c in spec.sources] == CITED[spec.name]


def test_the_transcriptions_cite_the_thesis_they_transcribe():
    names = {s.name for s in SPECS if s.label == "transcription"}
    assert names == {PROVIDING, NOT_PROVIDING, FUNCTION_NEED}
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


def test_the_specs_follow_the_structure_review_in_the_registry():
    first = (
        len(DEFINE_PURPOSE_SPECS)
        + len(STRUCTURE_SOURCE_SPECS)
        + len(STRUCTURE_REVIEW_SPECS)
    )
    assert tuple(ACTION_SPECS[:first]) == (
        *DEFINE_PURPOSE_SPECS,
        *STRUCTURE_BUILD_SPECS,
        *STRUCTURE_CHECK_SPECS,
        *STRUCTURE_BELIEF_SPECS,
        *STRUCTURE_ASSESS_SPECS,
    )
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
    region_paths = {"regions[].context[].var", "regions[].vulnerabilities[]"}
    expected = {
        SELECT: {"selected[]", "new[].spans[]"},
        PROVIDING: region_paths,
        NOT_PROVIDING: region_paths,
        TIMING: region_paths
        | {
            "regions[].timing.reference.ref",
            "regions[].timing.reference.condition[].var",
        },
        DURATION: region_paths
        | {
            "regions[].duration.reference.ref",
            "regions[].duration.reference.condition[].var",
        },
        FUNCTION_NEED: {"regions[].context[].var", "regions[].functions[]"},
    }
    assert paths == expected[spec.name]


def test_a_region_context_is_a_cube_of_the_model():
    answer = named(PROVIDING).answer.validate(sample_of(PROVIDING))
    entry = answer.regions[0].context[0]
    assert entry == CubeEntry(var="X-1", values=frozenset({"revoked"}))


@pytest.mark.parametrize(
    ("selected", "new", "message"),
    [
        (["n1", "X-1"], [], "n1, which new does not declare"),
        (["X-1"], [new_variable()], 'write selected: .*"X-1", "n1"'),
        (["n1", "n2"], [new_variable("n1")], "n2, which new does not declare"),
        (["X-1", "X-1"], [], "twice"),
        (["n1"], [new_variable("n1"), new_variable("n1")], "n1 twice"),
        ([], [], "at least 1 item"),
    ],
)
def test_a_selection_names_each_new_variable_by_its_handle(selected, new, message):
    with pytest.raises(ValidationError, match=message):
        named(SELECT).answer.validate(selection_answer(selected, new))


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"domain": []}, "at least 1 item"),
        ({"domain": ["a", "a"]}, "distinct"),
        ({"domain": ["a|b"]}, "row separator"),
        ({"domain": ["  "]}, "blank"),
        ({"name": " "}, "blank|at least 1"),
        ({"handle": "x1"}, "pattern"),
    ],
)
def test_a_new_variable_has_a_name_and_a_usable_domain(fields, message):
    payload = selection_answer(["n1"], [new_variable("n1", **fields)])
    if "handle" in fields:
        payload["selected"] = [fields["handle"]]
    with pytest.raises(ValidationError, match=message):
        named(SELECT).answer.validate(payload)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"context": [{"var": "X-1", "values": ["a"]}] * 2}, "twice"),
        ({"context": [{"var": "X-1", "values": []}]}, "names no value"),
        ({"vulnerabilities": []}, "hazardous region names at least one"),
        ({"verdict": "excluded", "vulnerabilities": []}, "excluded region names"),
        ({"verdict": "unresolved"}, "unresolved region names no"),
        ({"vulnerabilities": ["V-1", "V-1"]}, "vulnerability V-1 twice"),
        ({"rationale": " "}, "blank|at least 1"),
        ({"scope_assumptions": [" "]}, "blank|at least 1"),
    ],
)
@pytest.mark.parametrize("name", REGION_JUDGES)
def test_a_region_is_judged_over_a_context_and_the_vulnerabilities_it_names(
    name, fields, message
):
    payload = regions(judged_region(name, **fields))
    with pytest.raises(ValidationError, match=message):
        named(name).answer.validate(payload)


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_a_judgement_names_at_least_one_region(name):
    with pytest.raises(ValidationError, match="at least 1 item"):
        named(name).answer.validate(regions())


def test_an_empty_context_stands_for_every_row():
    answer = named(PROVIDING).answer.validate(regions(region(context=[])))
    assert answer.regions[0].context == ()


def test_only_providing_a_control_action_has_a_parameter():
    admitted = named(PROVIDING).answer.validate(regions(region(parameter="excessive")))
    assert admitted.regions[0].parameter == "excessive"
    with pytest.raises(ValidationError):
        named(PROVIDING).answer.validate(regions(region(parameter="large")))
    for name in (NOT_PROVIDING, TIMING, DURATION):
        with pytest.raises(ValidationError):
            named(name).answer.validate(
                regions(judged_region(name, parameter="excessive"))
            )


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        (TIMING, "stopped_too_soon"),
        (TIMING, "provided"),
        (DURATION, "too_late"),
        (DURATION, "provided"),
    ],
)
def test_a_timing_or_duration_region_has_only_its_own_types(name, kind):
    payload = regions(judged_region(name, type=kind))
    with pytest.raises(ValidationError):
        named(name).answer.validate(payload)


@pytest.mark.parametrize("kind", ["too_early", "too_late", "out_of_order"])
def test_a_timing_region_takes_each_timing_type(kind):
    payload = regions(judged_region(TIMING, type=kind))
    assert named(TIMING).answer.validate(payload).regions[0].type == kind


@pytest.mark.parametrize(
    ("kind", "relation", "fits"),
    [
        ("stopped_too_soon", "stopped_before", True),
        ("stopped_too_soon", "continued_after", False),
        ("applied_too_long", "continued_after", True),
        ("applied_too_long", "stopped_before", False),
    ],
)
def test_a_duration_type_goes_with_its_relation(kind, relation, fits):
    duration = {**DURATION_SPEC, "relation": relation}
    payload = regions(judged_region(DURATION, type=kind, duration=duration))
    if fits:
        assert named(DURATION).answer.validate(payload)
    else:
        with pytest.raises(ValidationError, match="needs the relation"):
            named(DURATION).answer.validate(payload)


@pytest.mark.parametrize(
    ("bound", "status"),
    [("1 day", "unresolved"), (None, "specified"), ("  ", "specified")],
)
@pytest.mark.parametrize("name", [TIMING, DURATION])
def test_a_bound_is_stated_only_when_it_is_specified(name, bound, status):
    spec_field = "timing" if name == TIMING else "duration"
    spec = {**EXTRA_FIELDS[name][spec_field], "bound": bound, "bound_status": status}
    payload = regions(judged_region(name, **{spec_field: spec}))
    with pytest.raises(ValidationError, match="bound"):
        named(name).answer.validate(payload)


def test_a_duration_with_no_reference_states_its_bound():
    duration = {**DURATION_SPEC, "bound": None, "bound_status": "unresolved"}
    payload = regions(judged_region(DURATION, duration=duration))
    with pytest.raises(ValidationError, match="no reference"):
        named(DURATION).answer.validate(payload)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"functions": []}, "at least 1 item"),
        ({"functions": ["F-1", "F-1"]}, "twice"),
        ({"context": [{"var": "X-1", "values": []}]}, "names no value"),
        ({"verdict": "possible"}, "verdict"),
        ({"rationale": " "}, "blank|at least 1"),
    ],
)
def test_a_function_region_names_its_functions_and_a_context(fields, message):
    payload = regions(function_region(**fields))
    with pytest.raises(ValidationError, match=message):
        named(FUNCTION_NEED).answer.validate(payload)


# The questions: the candidates of each action.


def test_a_proposal_is_asked_for_each_confirmed_action(pay_snapshot_controllers):
    subjects = subjects_of(PROPOSE, pay_snapshot_controllers)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [("CA-1", "", ("CA-1",))]


def test_a_candidate_action_is_not_asked_about(pay_snapshot_with_seeds):
    assert all(not a.confirmed for a in pay_snapshot_with_seeds.control_actions)
    for name in (PROPOSE, SELECT):
        assert subjects_of(name, pay_snapshot_with_seeds) == ()


def test_each_confirmed_action_is_asked_in_snapshot_order(pay_snapshot_controllers):
    snap = second_action(pay_snapshot_controllers)
    candidate = get(snap, "CA-2").model_copy(update={"id": "CA-3", "confirmed": False})
    snap = with_added(snap, candidate)
    for name in (PROPOSE, SELECT):
        assert keys_of(name, snap) == ["CA-1", "CA-2"]


@pytest.mark.parametrize(
    "changed", ["CA-1", "B-1", "CF-1", "X-4", "R-2", "V-1", "SC-1a"]
)
def test_a_revised_source_of_the_candidates_reopens_the_proposal(
    pay_snapshot_controllers, changed
):
    after = bump(pay_snapshot_controllers, changed)
    assert reopened(PROPOSE, pay_snapshot_controllers, after) == [True]


def test_a_record_the_candidates_do_not_come_from_leaves_the_proposal(
    pay_snapshot_controllers,
):
    after = bump(pay_snapshot_controllers, "E-1")
    assert reopened(PROPOSE, pay_snapshot_controllers, after) == [False]


def test_a_revised_action_reopens_only_its_own_proposal(pay_snapshot_controllers):
    before = second_action(pay_snapshot_controllers)
    assert reopened(PROPOSE, before, bump(before, "CA-2")) == [False, True]


def test_a_selection_is_asked_with_the_candidates_it_reads(pay_snapshot_domained):
    (subject,) = subjects_of(SELECT, pay_snapshot_domained)
    assert (subject.key, subject.scope, subject.subjects) == ("CA-1", "", ("CA-1",))
    read = {item for item, _ in subject.deps.records}
    assert read == {"CA-1", "X-1", "X-2", "X-4"}


@pytest.mark.parametrize("changed", ["X-1", "X-2", "X-4", "CA-1"])
def test_a_revised_candidate_reopens_the_selection(pay_snapshot_domained, changed):
    after = bump(pay_snapshot_domained, changed)
    assert reopened(SELECT, pay_snapshot_domained, after) == [True]


def test_a_variable_that_is_no_candidate_leaves_the_selection(pay_snapshot_domained):
    after = bump(pay_snapshot_domained, "X-3")
    assert reopened(SELECT, pay_snapshot_domained, after) == [False]


def test_a_new_candidate_reopens_the_selection(
    pay_snapshot_controllers, pay_snapshot_traced
):
    (before,) = subjects_of(SELECT, pay_snapshot_controllers)
    (after,) = subjects_of(SELECT, pay_snapshot_traced)
    assert {r for r, _ in after.deps.records} - {r for r, _ in before.deps.records} == {
        "X-3"
    }
    assert before.deps != after.deps


def test_a_domain_claim_on_a_candidate_reopens_the_selection(pay_snapshot_domained):
    after = with_added(
        pay_snapshot_domained, claim_of("CL-9", "X-1", {"delegated", "revoked"})
    )
    assert reopened(SELECT, pay_snapshot_domained, after) == [True]


def test_a_domain_claim_on_another_variable_leaves_the_selection(
    pay_snapshot_domained,
):
    after = with_added(pay_snapshot_domained, claim_of("CL-9", "X-3", {"received"}))
    assert reopened(SELECT, pay_snapshot_domained, after) == [False]


def test_a_resolution_of_a_domain_conflict_on_a_candidate_reopens_the_selection(
    pay_snapshot_domained,
):
    before = in_conflict(pay_snapshot_domained, "X-1", "domain")
    assert reopened(SELECT, before, settled(before)) == [True]


@pytest.mark.parametrize(
    ("variable", "attribute"), [("X-3", "domain"), ("X-1", "freshness")]
)
def test_a_resolution_of_another_conflict_leaves_the_selection(
    pay_snapshot_domained, variable, attribute
):
    before = in_conflict(pay_snapshot_domained, variable, attribute)
    assert reopened(SELECT, before, settled(before)) == [False]


# The questions: the table.


def test_no_table_is_built_before_a_selection(pay_snapshot_domained):
    assert subjects_of(BUILD, pay_snapshot_domained) == ()


def test_a_table_is_built_for_each_action_with_a_selection(pay_snapshot_selected):
    snap = second_action(pay_snapshot_selected)
    (subject,) = subjects_of(BUILD, snap)
    assert (subject.key, subject.scope, subject.subjects) == (
        "CA-1",
        "",
        ("CA-1", "CSN-1"),
    )


def test_a_candidate_action_with_a_selection_builds_no_table(pay_snapshot_selected):
    snap = bump(pay_snapshot_selected, "CA-1", confirmed=False)
    assert subjects_of(BUILD, snap) == ()


def test_the_table_is_built_from_the_latest_selection(pay_snapshot_selected):
    later = ContextSelection(id="CSN-2", action="CA-1", variables=("X-1",))
    (subject,) = subjects_of(BUILD, with_added(pay_snapshot_selected, later))
    assert subject.subjects == ("CA-1", "CSN-2")
    assert {r for r, _ in subject.deps.records} == {"CA-1", "CSN-2", "X-1"}


def test_a_new_selection_reopens_the_table(pay_snapshot_selected):
    later = ContextSelection(id="CSN-2", action="CA-1", variables=("X-1", "X-2"))
    after = with_added(pay_snapshot_selected, later)
    assert reopened(BUILD, pay_snapshot_selected, after) == [True]


def test_a_domain_claim_on_a_selected_variable_reopens_the_table(
    pay_snapshot_selected,
):
    after = with_added(pay_snapshot_selected, claim_of("CL-9", "X-4", {"paid"}))
    assert reopened(BUILD, pay_snapshot_selected, after) == [True]


def test_a_domain_claim_on_an_unselected_variable_leaves_the_table(
    pay_snapshot_selected,
):
    after = with_added(pay_snapshot_selected, claim_of("CL-9", "X-3", {"received"}))
    assert reopened(BUILD, pay_snapshot_selected, after) == [False]


def test_a_resolution_of_a_domain_conflict_on_a_selected_variable_reopens_the_table(
    pay_snapshot_selected,
):
    before = in_conflict(pay_snapshot_selected, "X-4", "domain")
    assert reopened(BUILD, before, settled(before)) == [True]


@pytest.mark.parametrize(
    ("variable", "attribute"), [("X-3", "domain"), ("X-4", "freshness")]
)
def test_a_resolution_of_another_conflict_leaves_the_table(
    pay_snapshot_selected, variable, attribute
):
    before = in_conflict(pay_snapshot_selected, variable, attribute)
    assert reopened(BUILD, before, settled(before)) == [False]


def test_a_revised_selected_variable_reopens_the_table(pay_snapshot_selected):
    assert reopened(
        BUILD, pay_snapshot_selected, bump(pay_snapshot_selected, "X-2")
    ) == [True]


# The questions: the judgements.


@pytest.mark.parametrize("name", [PROVIDING, NOT_PROVIDING, TIMING, FUNCTION_NEED])
def test_nothing_is_judged_before_the_table_stands(name, pay_snapshot_selected):
    assert subjects_of(name, pay_snapshot_selected) == ()


@pytest.mark.parametrize("name", [PROVIDING, NOT_PROVIDING, TIMING])
def test_each_action_with_a_table_is_judged(name, pay_snapshot_tabled):
    subjects = subjects_of(name, pay_snapshot_tabled)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [
        ("CA-1", "", ("CA-1", "CT-1"))
    ]


@pytest.mark.parametrize("name", [PROVIDING, NOT_PROVIDING, TIMING])
def test_actions_are_judged_in_snapshot_order(name, pay_snapshot_tabled):
    snap = table_for(second_action(pay_snapshot_tabled), "CA-2", "CT-2")
    assert keys_of(name, snap) == ["CA-1", "CA-2"]
    assert keys_of(name, bump(snap, "CA-2", confirmed=False)) == ["CA-1"]


@pytest.mark.parametrize("name", [PROVIDING, NOT_PROVIDING, TIMING])
def test_an_action_is_judged_against_its_latest_table(name, pay_snapshot_tabled):
    snap = table_for(pay_snapshot_tabled, "CA-1", "CT-2")
    (subject,) = subjects_of(name, snap)
    assert subject.subjects == ("CA-1", "CT-2")
    assert {r for r, _ in subject.deps.records} == {"CA-1", "CT-2", "X-1", "X-2", "X-4"}


@pytest.mark.parametrize("name", [PROVIDING, NOT_PROVIDING, TIMING, DURATION])
def test_a_new_table_reopens_the_judgement(name, request):
    before = judged_snapshot(name, request)
    after = table_for(before, "CA-1", "CT-2")
    assert reopened(name, before, after) == [True]


@pytest.mark.parametrize("name", [PROVIDING, NOT_PROVIDING, TIMING, DURATION])
@pytest.mark.parametrize("changed", ["V-1", "CA-1"])
def test_a_revised_input_reopens_the_judgement(name, changed, request):
    before = judged_snapshot(name, request)
    assert reopened(name, before, bump(before, changed)) == [True]


@pytest.mark.parametrize("name", [PROVIDING, NOT_PROVIDING, TIMING, DURATION])
def test_a_record_the_judgement_does_not_read_leaves_it(name, request):
    before = judged_snapshot(name, request)
    after = bump(before, "E-1")
    assert reopened(name, before, after) == [False]


def test_duration_is_judged_only_for_continuous_actions(
    pay_snapshot_tabled, pay_snapshot_continuous
):
    assert subjects_of(DURATION, pay_snapshot_tabled) == ()
    (subject,) = subjects_of(DURATION, pay_snapshot_continuous)
    assert (subject.key, subject.subjects) == ("CA-1", ("CA-1", "CT-1"))


def test_a_stop_command_is_judged_as_an_action_of_its_own(pay_snapshot_continuous):
    stop = {
        "label": "stop_payments",
        "temporality": "discrete",
        "is_stop_command": True,
    }
    snap = table_for(second_action(pay_snapshot_continuous, **stop), "CA-2", "CT-2")
    assert keys_of(PROVIDING, snap) == ["CA-1", "CA-2"]
    assert keys_of(DURATION, snap) == ["CA-1"]
    continuous = bump(snap, "CA-2", temporality="continuous")
    assert keys_of(DURATION, continuous) == ["CA-1", "CA-2"]


def test_an_unconfirmed_continuous_action_is_not_judged(pay_snapshot_continuous):
    snap = bump(pay_snapshot_continuous, "CA-1", confirmed=False)
    assert subjects_of(DURATION, snap) == ()


def test_function_need_is_asked_for_each_action_and_function(pay_snapshot_tabled):
    (subject,) = subjects_of(FUNCTION_NEED, pay_snapshot_tabled)
    assert (subject.key, subject.scope, subject.subjects) == (
        "CA-1+F-1",
        "",
        ("CA-1", "CT-1", "F-1"),
    )
    assert "|" not in subject.key
    table = next(r for r in pay_snapshot_tabled.context_tables)
    shown = {v for v, _ in table.columns} | set(table.omitted)
    assert shown
    assert {r for r, _ in subject.deps.records} == {"CA-1", "CT-1", "F-1", *shown}


def test_function_need_pairs_every_action_with_every_function(pay_snapshot_tabled):
    second = SystemFunction(
        id="F-2", statement="Tell the owner.", from_goals=("VAL-1",)
    )
    snap = table_for(second_action(pay_snapshot_tabled), "CA-2", "CT-2")
    snap = with_added(snap, second)
    assert keys_of(FUNCTION_NEED, snap) == [
        "CA-1+F-1",
        "CA-1+F-2",
        "CA-2+F-1",
        "CA-2+F-2",
    ]
    subjects = subjects_of(FUNCTION_NEED, snap)
    assert len({(s.key, s.scope) for s in subjects}) == 4


def test_function_need_is_not_asked_without_a_function(pay_snapshot_tabled):
    snap = pay_snapshot_tabled.model_copy(update={"system_functions": ()})
    assert subjects_of(FUNCTION_NEED, snap) == ()


def test_a_revised_function_reopens_only_its_own_question(pay_snapshot_tabled):
    second = SystemFunction(
        id="F-2", statement="Tell the owner.", from_goals=("VAL-1",)
    )
    before = with_added(pay_snapshot_tabled, second)
    assert reopened(FUNCTION_NEED, before, bump(before, "F-2")) == [False, True]


@pytest.mark.parametrize("changed", ["CA-1", "CT-1", "F-1"])
def test_a_revised_input_reopens_the_function_question(pay_snapshot_tabled, changed):
    after = bump(pay_snapshot_tabled, changed)
    assert reopened(FUNCTION_NEED, pay_snapshot_tabled, after) == [True]


# One count per enumerator on the four published fixtures.

FOUR = (
    ("payments_complete", payments_complete),
    ("payments_partial", payments_partial),
    ("payments_blocked", payments_blocked),
    ("empty_complete", empty_complete),
)
# The subjects of each enumerator on those fixtures, in that order. Each holds
# one confirmed action; only `empty_complete` holds a table, and none holds a
# selection, a continuous action or a function.
COUNTS = {
    PROPOSE: (1, 1, 1, 1),
    SELECT: (1, 1, 1, 1),
    BUILD: (0, 0, 0, 0),
    PROVIDING: (0, 0, 0, 1),
    NOT_PROVIDING: (0, 0, 0, 1),
    TIMING: (0, 0, 0, 1),
    DURATION: (0, 0, 0, 0),
    FUNCTION_NEED: (0, 0, 0, 0),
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


def test_the_empty_fixture_is_judged_against_its_own_table():
    snap = empty_complete().snapshot
    (subject,) = subjects_of(PROVIDING, snap)
    assert (subject.key, subject.subjects) == ("CA-1", ("CA-1", "CT-1"))


def test_subject_keys_stay_unique_with_several_actions_and_functions(
    pay_snapshot_continuous,
):
    second = SystemFunction(
        id="F-2", statement="Tell the owner.", from_goals=("VAL-1",)
    )
    snap = table_for(second_action(pay_snapshot_continuous), "CA-2", "CT-2")
    snap = with_added(snap, second)
    for name in NAMES:
        pairs = [(s.key, s.scope) for s in subjects_of(name, snap)]
        assert pairs and len(pairs) == len(set(pairs)), name


# The proposal.


def test_the_proposal_records_the_candidates_as_the_outputs_of_its_run(
    pay_snapshot_controllers,
):
    subject = subjects_of(PROPOSE, pay_snapshot_controllers)[0]
    delta = run(PROPOSE, pay_snapshot_controllers)
    (recorded,) = delta.runs
    assert delta == CandidateDelta(runs=(recorded,))
    assert (recorded.id, recorded.action) == ("n1", PROPOSE)
    assert (recorded.subject, recorded.scope) == ("CA-1", "")
    assert recorded.deps == subject.deps
    assert recorded.input_digest == deps_digest(subject.deps)
    assert (recorded.outcome, recorded.findings) == ("produced", ())
    assert recorded.outputs == ("X-1", "X-2", "X-4")
    assert recorded.outputs == context_variable_candidates(
        pay_snapshot_controllers, "CA-1"
    )


def test_the_proposal_gathers_the_belief_the_path_and_the_trace(pay_snapshot_traced):
    (recorded,) = run(PROPOSE, pay_snapshot_traced).runs
    assert recorded.outputs == ("X-1", "X-2", "X-3", "X-4")


def test_the_proposal_names_the_variables_of_the_previous_actions(
    pay_snapshot_controllers,
):
    history = Belief(
        id="B-3",
        holder="R-2",
        represents=("X-3",),
        category="previous_actions",
        basis="inference",
    )
    snap = with_added(pay_snapshot_controllers, history)
    (recorded,) = run(PROPOSE, snap).runs
    assert "X-3" in recorded.outputs
    assert recorded.outputs == context_variable_candidates(snap, "CA-1")


def test_the_proposal_of_an_action_with_no_candidate_is_a_run_with_no_output(
    pay_snapshot_actions,
):
    (recorded,) = run(PROPOSE, pay_snapshot_actions).runs
    assert (recorded.outcome, recorded.outputs) == ("no_output", ())


def test_the_proposal_of_each_action_runs_on_its_own_subject(pay_snapshot_controllers):
    snap = second_action(pay_snapshot_controllers, issuer=None)
    first, second = subjects_of(PROPOSE, snap)
    assert run(PROPOSE, snap, subject=first).runs[0].outputs == ("X-1", "X-2", "X-4")
    (other,) = run(PROPOSE, snap, subject=second).runs
    assert (other.subject, other.outcome, other.outputs) == ("CA-2", "no_output", ())


def test_the_run_of_the_proposal_is_recorded_like_any_deterministic_run(
    pay_snapshot_controllers,
):
    after = settle_deterministic_for_tests(pay_snapshot_controllers, [PROPOSE])
    (recorded,) = after.deterministic_runs
    assert recorded.id == "DR-1"
    assert recorded.outputs == ("X-1", "X-2", "X-4")


# The selection.


def test_the_selection_and_the_new_variable_come_under_handles_the_reply_leaves_free(
    pay_snapshot_domained,
):
    delta = run(SELECT, pay_snapshot_domained)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    variable, selection = (n.record for n in delta.new)
    assert isinstance(variable, Variable) and isinstance(selection, ContextSelection)
    assert (selection.id, selection.action) == ("n2", "CA-1")
    assert selection.variables == ("X-1", "n1", "X-4")
    (claim,) = delta.claims
    assert (claim.id, claim.subject) == ("n3", "n1")


def test_the_handles_of_the_selection_and_the_claims_follow_the_highest_declared(
    pay_snapshot_domained,
):
    payload = selection_answer(
        ["n3", "X-1", "n2"],
        [new_variable("n2", name="first"), new_variable("n3", name="second")],
    )
    delta = run(SELECT, pay_snapshot_domained, payload)
    assert [n.handle for n in delta.new] == ["n2", "n3", "n4"]
    assert delta.new[-1].record.variables == ("n3", "X-1", "n2")
    assert [(c.id, c.subject) for c in delta.claims] == [("n5", "n2"), ("n6", "n3")]
    assert [n.record.name for n in delta.new[:2]] == ["first", "second"]


def test_a_selection_of_existing_variables_creates_no_variable(
    pay_snapshot_domained,
):
    payload = selection_answer(["X-4", "X-1"])
    delta = run(SELECT, pay_snapshot_domained, payload)
    (selection,) = delta.new_of(ContextSelection)
    assert (selection.id, selection.variables) == ("n1", ("X-4", "X-1"))
    assert len(delta.new) == 1 and delta.claims == ()


def test_a_new_variable_is_a_system_variable_with_its_domain_as_an_assumption(
    pay_snapshot_domained,
):
    delta = run(SELECT, pay_snapshot_domained)
    (variable,) = delta.new_of(Variable)
    assert (variable.subject, variable.name) == ("system", "invoice approval")
    assert (variable.basis, variable.evidence) == ("inference", ())
    assert variable.computed_from_variables == ()
    (claim,) = delta.claims
    assert claim.attribute == "domain" and claim.polarity == "asserts"
    assert claim.value == DomainValue(kind="domain")
    assert claim.scope == ClaimScope(
        items=frozenset({"approved", "not approved"}), exhaustive=True
    )
    assert (claim.basis, claim.evidence) == ("assumption", ())
    assert claim.rationale == UNSTATED_DOMAIN


def test_a_new_variable_that_cites_spans_rests_on_the_sources(pay_snapshot_domained):
    payload = selection_answer(["n1"], [new_variable(spans=["SP-1", "SP-2"])])
    delta = run(SELECT, pay_snapshot_domained, payload)
    (variable,) = delta.new_of(Variable)
    (claim,) = delta.claims
    cited = (EvidenceRef(kind="span", ref="SP-1"), EvidenceRef(kind="span", ref="SP-2"))
    assert (variable.basis, variable.evidence) == ("source", cited)
    assert (claim.basis, claim.evidence, claim.rationale) == ("source", cited, None)


def test_the_records_of_a_selection_cite_the_answer_and_the_action(
    pay_snapshot_domained,
):
    delta = run(SELECT, pay_snapshot_domained)
    origin = (ANSWER_REF, read_of("CA-1"))
    assert all(n.record.derived_from == origin for n in delta.new)
    assert all(c.derived_from == origin for c in delta.claims)


@pytest.mark.parametrize("variable", ["X-3", "X-9"])
def test_a_selection_may_not_name_a_variable_that_is_no_candidate(
    pay_snapshot_domained, variable
):
    with pytest.raises(ValueError, match=f"{variable} is not a candidate"):
        run(SELECT, pay_snapshot_domained, selection_answer([variable]))


def test_the_selection_of_a_second_action_is_for_that_action(pay_snapshot_domained):
    snap = second_action(pay_snapshot_domained)
    subject = subjects_of(SELECT, snap)[1]
    delta = run(SELECT, snap, selection_answer(["X-2"]), subject)
    (selection,) = delta.new_of(ContextSelection)
    assert selection.action == "CA-2"


def test_settling_a_selection_gives_the_variable_the_next_id(pay_snapshot_domained):
    delta = run(SELECT, pay_snapshot_domained)
    after, records = settle(pay_snapshot_domained, delta)
    (selection,) = after.context_selections
    assert selection.variables == ("X-1", "X-5", "X-4")
    assert get(after, "X-5").subject == "system"
    assert [c.subject for c in after.claims if c.attribute == "domain"][-1] == "X-5"
    assert len(records) == 3


# The table.


def build(snap: Snapshot, subject: Subject | None = None) -> CandidateDelta:
    return run(BUILD, snap, subject=subject)


def table_of(delta: CandidateDelta) -> ContextTable:
    (table,) = delta.new_of(ContextTable)
    return table


def test_a_table_of_domains_that_fit_is_exhaustive(pay_snapshot_selected):
    delta = build(pay_snapshot_selected)
    table = table_of(delta)
    assert (table.id, table.action, table.coverage) == ("n1", "CA-1", "exhaustive")
    assert table.columns == (
        ("X-1", ("delegated", "revoked", "unknown")),
        ("X-2", ("listed", "not listed")),
        ("X-4", ("not settled", "settled")),
    )
    assert len(table.rows) == 12 and table.omitted == ()
    assert len(set(table.rows)) == 12
    assert delta.findings == () and delta.runs == ()
    assert table.derived_from == (RUN_REF,)


def test_a_table_orders_its_columns_as_the_selection_does(pay_snapshot_domained):
    selection = ContextSelection(id="CSN-1", action="CA-1", variables=("X-4", "X-1"))
    table = table_of(build(with_added(pay_snapshot_domained, selection)))
    assert [variable for variable, _ in table.columns] == ["X-4", "X-1"]


def test_a_domain_no_source_states_is_left_out_and_reported(
    pay_snapshot_unknown_domain,
):
    delta = build(pay_snapshot_unknown_domain)
    table = table_of(delta)
    assert table.omitted == ("X-4",)
    assert [variable for variable, _ in table.columns] == ["X-1", "X-2"]
    assert len(table.rows) == 6 and table.coverage == "exhaustive"
    (finding,) = delta.findings
    assert (finding.id, finding.rule, finding.kind) == (
        "n2",
        "uca.domain_unknown",
        "coverage_gap",
    )
    assert (finding.severity, finding.status) == ("warning", "open")
    assert finding.subjects == ("CA-1", "X-4")
    assert finding.derived_from == (RUN_REF,)
    assert "X-4" in finding.message and "CA-1" in finding.message


def test_the_omitted_variable_has_no_column_after_the_action_runs(
    pay_snapshot_unknown_domain,
):
    snap = settle_deterministic_for_tests(pay_snapshot_unknown_domain, [BUILD])
    table = snap.context_tables[-1]
    assert table.omitted == ("X-4",) and "X-4" not in {c for c, _ in table.columns}
    assert any(f.rule == "uca.domain_unknown" for f in snap.findings)


def test_unknown_domain_variable_is_an_explicit_omission(pay_snapshot_unknown_domain):
    snap = settle_deterministic_for_tests(
        pay_snapshot_unknown_domain, ["build_context_table"]
    )
    t = snap.context_tables[-1]
    assert t.omitted == ("X-4",) and "X-4" not in {c for c, _ in t.columns}
    assert any(f.rule == "uca.domain_unknown" for f in snap.findings)


def test_each_variable_without_a_domain_is_reported_once(pay_snapshot_controllers):
    selection = ContextSelection(
        id="CSN-1", action="CA-1", variables=("X-2", "X-3", "X-4")
    )
    snap = with_added(
        pay_snapshot_controllers, claim_of("CL-1", "X-2", {"listed"}), selection
    )
    delta = build(snap)
    assert table_of(delta).omitted == ("X-3", "X-4")
    assert [f.subjects for f in delta.findings] == [("CA-1", "X-3"), ("CA-1", "X-4")]
    assert [f.id for f in delta.findings] == ["n2", "n3"]


def test_a_selection_with_no_domain_at_all_builds_a_table_of_no_column(
    pay_snapshot_controllers,
):
    selection = ContextSelection(id="CSN-1", action="CA-1", variables=("X-3", "X-4"))
    delta = build(with_added(pay_snapshot_controllers, selection))
    table = table_of(delta)
    assert (table.columns, table.rows, table.coverage) == ((), ((),), "exhaustive")
    assert table.omitted == ("X-3", "X-4") and len(delta.findings) == 2


@pytest.mark.parametrize("value", [UnknownValue(kind="unknown", note="not stated")])
def test_a_claim_that_says_the_domain_is_unknown_gives_no_column(
    pay_snapshot_controllers, value
):
    claim = claim_of("CL-1", "X-4", {"settled"}, value=value)
    selection = ContextSelection(id="CSN-1", action="CA-1", variables=("X-4",))
    delta = build(with_added(pay_snapshot_controllers, claim, selection))
    assert table_of(delta).omitted == ("X-4",)


def test_a_claim_that_denies_values_gives_no_column(pay_snapshot_controllers):
    claim = claim_of("CL-1", "X-4", {"settled"}, polarity="denies")
    selection = ContextSelection(id="CSN-1", action="CA-1", variables=("X-4",))
    delta = build(with_added(pay_snapshot_controllers, claim, selection))
    assert table_of(delta).omitted == ("X-4",)


def conflicting_domains(snap: Snapshot, keep: tuple[str, ...]) -> Snapshot:
    """Two domain claims of `X-4` that clash, settled by keeping `keep`."""
    first = claim_of("CL-1", "X-4", {"settled", "not settled"})
    second = claim_of("CL-2", "X-4", {"paid", "unpaid"})
    conflict = ClaimConflict(
        id="CCF-1",
        subject="X-4",
        attribute="domain",
        claims=(("CL-1", 0), ("CL-2", 0)),
        overlap=ClaimScope(items=frozenset({"settled"})),
        rule="exhaustive",
    )
    resolution = ClaimResolution(
        id="RES-1",
        conflict="CCF-1",
        against=(("CL-1", 0), ("CL-2", 0)),
        outcome="keep",
        keep=keep,
        new_claims=(),
        reason="The owner chose.",
        resolved_by="tester",
    )
    selection = ContextSelection(id="CSN-1", action="CA-1", variables=("X-4",))
    held = with_added(snap, first, second, conflict, selection)
    return with_added(held, resolution) if keep else held


def test_the_domain_is_what_the_active_claims_assert(pay_snapshot_controllers):
    open_conflict = conflicting_domains(pay_snapshot_controllers, ())
    (_, values) = table_of(build(open_conflict)).columns[0]
    assert values == ("not settled", "paid", "settled", "unpaid")
    settled = conflicting_domains(pay_snapshot_controllers, ("CL-1",))
    (_, values) = table_of(build(settled)).columns[0]
    assert values == ("not settled", "settled")


def test_a_table_of_the_budget_is_exhaustive(pay_snapshot_controllers):
    snap = crowded(pay_snapshot_controllers, {"X-1": 16, "X-3": 16})
    delta = build(snap)
    table = table_of(delta)
    assert (table.coverage, len(table.rows)) == ("exhaustive", 256)
    assert delta.findings == ()


def test_a_table_past_the_budget_covers_pairs_and_is_never_exhaustive(
    pay_snapshot_covering,
):
    delta = build(pay_snapshot_covering)
    table = table_of(delta)
    assert table.coverage == "covering"
    assert 0 < len(table.rows) <= 256
    (finding,) = delta.findings
    assert (finding.id, finding.rule, finding.kind) == (
        "n2",
        "uca.table_covering",
        "coverage_gap",
    )
    assert (finding.severity, finding.subjects) == ("warning", ("CA-1",))
    assert finding.derived_from == (RUN_REF,)
    assert "uncovered pairs: 0" in finding.message


def test_a_covering_table_shows_every_pair_of_values(pay_snapshot_covering):
    table = table_of(build(pay_snapshot_covering))
    positions = range(len(table.columns))
    for i in positions:
        for j in positions:
            if i < j:
                shown = {(row[i], row[j]) for row in table.rows}
                wanted = {
                    (a, b) for a in table.columns[i][1] for b in table.columns[j][1]
                }
                assert shown == wanted


def test_a_table_that_the_budget_cuts_short_counts_the_pairs_it_leaves(
    pay_snapshot_controllers,
):
    snap = crowded(pay_snapshot_controllers, {"X-1": 17, "X-3": 17})
    delta = build(snap)
    table = table_of(delta)
    assert (table.coverage, len(table.rows)) == ("covering", 256)
    (finding,) = delta.findings
    assert finding.rule == "uca.table_covering"
    assert "uncovered pairs: 33" in finding.message


def test_a_covering_table_reports_after_the_gaps_of_its_domains(
    pay_snapshot_controllers,
):
    crowd = crowded(pay_snapshot_controllers, {"X-1": 17, "X-3": 17})
    held = bump(crowd, "CSN-1", variables=("X-1", "X-3", "X-4"))
    delta = build(held)
    assert table_of(delta).omitted == ("X-4",)
    assert [f.rule for f in delta.findings] == [
        "uca.domain_unknown",
        "uca.table_covering",
    ]
    assert [f.id for f in delta.findings] == ["n2", "n3"]


def test_a_domain_with_a_value_that_holds_the_row_separator_is_left_out(
    pay_snapshot_controllers,
):
    claim = claim_of("CL-1", "X-4", {"a|b", "c"})
    selection = ContextSelection(id="CSN-1", action="CA-1", variables=("X-4",))
    delta = build(with_added(pay_snapshot_controllers, claim, selection))
    assert table_of(delta).omitted == ("X-4",)
    (finding,) = delta.findings
    assert (finding.rule, finding.subjects) == ("uca.domain_unknown", ("CA-1", "X-4"))
    assert "'|'" in finding.message


def test_the_table_of_each_action_is_built_from_its_own_selection(
    pay_snapshot_selected,
):
    snap = second_action(pay_snapshot_selected)
    selection = ContextSelection(id="CSN-2", action="CA-2", variables=("X-2",))
    held = with_added(snap, selection)
    subjects = subjects_of(BUILD, held)
    assert [s.key for s in subjects] == ["CA-1", "CA-2"]
    table = table_of(build(held, subjects[1]))
    assert (table.action, table.columns) == (
        "CA-2",
        (("X-2", ("listed", "not listed")),),
    )


def test_the_tables_of_two_actions_settle_under_distinct_ids(pay_snapshot_selected):
    snap = second_action(pay_snapshot_selected)
    held = with_added(
        snap, ContextSelection(id="CSN-2", action="CA-2", variables=("X-2",))
    )
    after = settle_deterministic_for_tests(held, [BUILD])
    assert [(t.id, t.action) for t in after.context_tables] == [
        ("CT-1", "CA-1"),
        ("CT-2", "CA-2"),
    ]
    assert [r.subject for r in after.deterministic_runs] == ["CA-1", "CA-2"]


# The judgements of regions.


def region_records(name: str, snap: Snapshot, sample: dict, subject=None):
    delta = run(name, snap, sample, subject)
    kind = FunctionJudgement if name == FUNCTION_NEED else RegionJudgement
    return delta, delta.new_of(kind)


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_each_region_becomes_one_judgement_of_the_asked_type(name, request):
    snap = judged_snapshot(name, request)
    sample = regions(
        judged_region(name),
        judged_region(name, verdict="unresolved", vulnerabilities=[]),
    )
    delta, found = region_records(name, snap, sample)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert [j.id for j in found] == ["n1", "n2"]
    assert {j.type for j in found} == {RECORDED_TYPE[name]}
    assert {(j.action, j.table) for j in found} == {("CA-1", "CT-1")}
    assert [j.verdict for j in found] == ["hazardous", "unresolved"]
    assert delta.claims == () and delta.findings == () and delta.edits == ()


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_a_judgement_keeps_what_the_region_says(name, request):
    snap = judged_snapshot(name, request)
    sample = regions(
        judged_region(
            name,
            verdict="excluded",
            scope_assumptions=["The owner approved it."],
            rationale="Nothing goes wrong here.",
        )
    )
    _, (found,) = region_records(name, snap, sample)
    assert found.verdict == "excluded"
    assert found.vulnerabilities == ("V-1",)
    assert found.scope_assumptions == ("The owner approved it.",)
    assert found.rationale == "Nothing goes wrong here."
    assert found.cube == (CubeEntry(var="X-1", values=frozenset({"revoked"})),)


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_a_judgement_cites_the_answer_the_action_and_the_table(name, request):
    snap = judged_snapshot(name, request)
    _, (found,) = region_records(name, snap, regions(judged_region(name)))
    assert found.derived_from == (
        ANSWER_REF,
        read_of("CA-1", 1 if name == DURATION else 0),
        read_of("CT-1"),
    )


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_the_cube_of_a_judgement_is_sorted_by_variable(name, request):
    snap = judged_snapshot(name, request)
    context = [
        {"var": "X-4", "values": ["settled", "not settled"]},
        {"var": "X-1", "values": ["unknown", "revoked"]},
    ]
    sample = regions(judged_region(name, context=context))
    _, (found,) = region_records(name, snap, sample)
    assert [entry.var for entry in found.cube] == ["X-1", "X-4"]
    assert found.cube[0].values == frozenset({"unknown", "revoked"})


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_a_region_of_no_context_judges_every_row(name, request):
    snap = judged_snapshot(name, request)
    _, (found,) = region_records(name, snap, regions(judged_region(name, context=[])))
    assert found.cube == ()


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_a_region_names_only_the_columns_of_the_table(name, request):
    snap = judged_snapshot(name, request)
    context = [{"var": "X-3", "values": ["received"]}]
    with pytest.raises(ValueError, match="X-3 is not a column of CT-1"):
        run(name, snap, regions(judged_region(name, context=context)))


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_a_region_names_only_the_values_of_the_column(name, request):
    snap = judged_snapshot(name, request)
    context = [{"var": "X-1", "values": ["revoked", "lapsed"]}]
    with pytest.raises(ValueError, match="'lapsed' is not a value of X-1 in CT-1"):
        run(name, snap, regions(judged_region(name, context=context)))


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_a_judgement_of_the_second_action_judges_its_own_table(name, request):
    held = judged_snapshot(name, request)
    snap = table_for(second_action(held, temporality="continuous"), "CA-2", "CT-2")
    snap = bump(
        snap, "CT-2", columns=(("X-1", ("delegated",)),), rows=(("delegated",),)
    )
    subject = subjects_of(name, snap)[1]
    assert subject.subjects == ("CA-2", "CT-2")
    sample = regions(
        judged_region(name, context=[{"var": "X-1", "values": ["delegated"]}])
    )
    _, (found,) = region_records(name, snap, sample, subject)
    assert (found.action, found.table) == ("CA-2", "CT-2")
    context = [{"var": "X-4", "values": ["settled"]}]
    with pytest.raises(ValueError, match="X-4 is not a column of CT-2"):
        run(name, snap, regions(judged_region(name, context=context)), subject)


@pytest.mark.parametrize("name", REGION_JUDGES)
def test_a_judgement_is_valid_against_its_table(name, request):
    snap = judged_snapshot(name, request)
    sample = regions(
        judged_region(name),
        judged_region(
            name,
            context=[
                {"var": "X-1", "values": ["delegated"]},
                {"var": "X-2", "values": ["listed"]},
            ],
        ),
    )
    after, records = settle(snap, run(name, snap, sample))
    table = get(after, "CT-1")
    assert isinstance(table, ContextTable)
    names = tuple(variable for variable, _ in table.columns)
    for judgement in records:
        assert judgement.table == table.id and judgement.action == table.action
        assert any(contains(judgement.cube, names, row) for row in table.rows)
        assert (
            RegionJudgement.model_validate_json(judgement.model_dump_json())
            == judgement
        )


def test_providing_judgements_expand_into_the_cells_of_the_table(pay_snapshot_tabled):
    sample = regions(
        region(),
        region(
            verdict="excluded",
            context=[
                {"var": "X-1", "values": ["delegated"]},
                {"var": "X-2", "values": ["listed"]},
            ],
            scope_assumptions=["The owner approved the invoice."],
        ),
    )
    after, _ = settle(pay_snapshot_tabled, run(PROVIDING, pay_snapshot_tabled, sample))
    table = get(after, "CT-1")
    cells = expand_cells(table, after.region_judgements, ("V-1",))
    assert Counter(c.verdict for c in cells) == {
        "hazardous": 4,
        "excluded": 2,
        "unassessed": 6,
    }
    assert {c.row.split("|")[0] for c in cells if c.verdict == "hazardous"} == {
        "revoked"
    }


def test_a_parameter_belongs_to_an_action_that_has_parameters(pay_snapshot_tabled):
    sample = regions(region(parameter="excessive"))
    with pytest.raises(ValueError, match="CA-1 has no parameter"):
        run(PROVIDING, pay_snapshot_tabled, sample)
    param = Param(name="amount", tool_arg=None)
    snap = bump(pay_snapshot_tabled, "CA-1", params=(param,))
    _, (found,) = region_records(PROVIDING, snap, sample)
    assert found.parameter == "excessive"
    _, (plain,) = region_records(PROVIDING, snap, regions(region()))
    assert plain.parameter is None


def test_no_judgement_but_providing_has_a_parameter(request):
    for name in (NOT_PROVIDING, TIMING, DURATION):
        snap = judged_snapshot(name, request)
        _, (found,) = region_records(name, snap, regions(judged_region(name)))
        assert found.parameter is None


def test_the_timing_judgement_keeps_its_type_and_its_spec(pay_snapshot_tabled):
    sample = regions(
        judged_region(TIMING, type="too_early"),
        judged_region(TIMING, type="out_of_order"),
        judged_region(TIMING),
    )
    _, found = region_records(TIMING, pay_snapshot_tabled, sample)
    assert [j.type for j in found] == ["too_early", "out_of_order", "too_late"]
    timing = found[2].timing
    assert timing is not None
    assert (timing.relation, timing.bound, timing.bound_status) == (
        "later_than",
        "1 day",
        "specified",
    )
    assert (timing.reference.kind, timing.reference.ref) == ("state_change", "X-4")
    assert all(j.duration is None for j in found)


def test_the_duration_judgement_keeps_its_type_and_its_spec(pay_snapshot_continuous):
    stopped = {**DURATION_SPEC, "relation": "stopped_before", "bound": None}
    stopped["bound_status"] = "unresolved"
    stopped["reference"] = {"kind": "action", "ref": "CA-1", "condition": None}
    sample = regions(
        judged_region(DURATION, type="stopped_too_soon", duration=stopped),
        judged_region(DURATION),
    )
    _, found = region_records(DURATION, pay_snapshot_continuous, sample)
    assert [j.type for j in found] == ["stopped_too_soon", "applied_too_long"]
    first, second = (j.duration for j in found)
    assert first is not None and second is not None
    assert (first.relation, first.reference, first.bound_status) == (
        "stopped_before",
        found[0].duration.reference,
        "unresolved",
    )
    assert (second.reference, second.bound) == (None, "1 hour")
    assert all(j.timing is None for j in found)


def test_the_judgement_of_not_providing_records_no_timing_and_no_duration(
    pay_snapshot_tabled,
):
    _, (found,) = region_records(NOT_PROVIDING, pay_snapshot_tabled, regions(region()))
    assert (found.timing, found.duration, found.type) == (None, None, "not_provided")


# The function judgements.


def test_a_function_region_becomes_a_function_judgement(pay_snapshot_tabled):
    sample = regions(
        function_region(),
        function_region(verdict="not_needed", context=[]),
        function_region(verdict="unresolved", rationale="No source says."),
    )
    delta, found = region_records(FUNCTION_NEED, pay_snapshot_tabled, sample)
    assert [n.handle for n in delta.new] == ["n1", "n2", "n3"]
    assert [j.verdict for j in found] == ["needed", "not_needed", "unresolved"]
    assert {(j.action, j.table, j.functions) for j in found} == {
        ("CA-1", "CT-1", ("F-1",))
    }
    assert found[0].cube == (CubeEntry(var="X-1", values=frozenset({"delegated"})),)
    assert found[1].cube == ()
    assert found[2].rationale == "No source says."
    assert found[0].derived_from == (
        ANSWER_REF,
        read_of("CA-1"),
        read_of("CT-1"),
        read_of("F-1"),
    )


def test_a_function_region_may_not_name_a_function_other_than_the_one_asked(
    pay_snapshot_tabled,
):
    other = SystemFunction(id="F-2", statement="Tell the owner.", from_goals=("VAL-1",))
    snap = with_added(pay_snapshot_tabled, other)
    sample = regions(function_region(functions=["F-2"]))
    with pytest.raises(ValueError, match="F-2 is not the function CA-1\\+F-1 asks"):
        run(FUNCTION_NEED, snap, sample)
    asked = subjects_of(FUNCTION_NEED, snap)[1]
    _, (found,) = region_records(FUNCTION_NEED, snap, sample, asked)
    assert found.functions == ("F-2",)


def test_a_function_region_names_only_the_columns_and_values_of_the_table(
    pay_snapshot_tabled,
):
    outside = [{"var": "X-3", "values": ["received"]}]
    with pytest.raises(ValueError, match="X-3 is not a column of CT-1"):
        run(
            FUNCTION_NEED,
            pay_snapshot_tabled,
            regions(function_region(context=outside)),
        )
    lapsed = [{"var": "X-1", "values": ["lapsed"]}]
    with pytest.raises(ValueError, match="'lapsed' is not a value of X-1 in CT-1"):
        run(
            FUNCTION_NEED, pay_snapshot_tabled, regions(function_region(context=lapsed))
        )


def test_the_function_judgement_is_valid_against_its_table(pay_snapshot_tabled):
    after, records = settle(
        pay_snapshot_tabled,
        run(FUNCTION_NEED, pay_snapshot_tabled, sample_of(FUNCTION_NEED)),
    )
    (judgement,) = records
    table = get(after, "CT-1")
    names = tuple(variable for variable, _ in table.columns)
    assert judgement.id == "FJ-1"
    assert any(contains(judgement.cube, names, row) for row in table.rows)
    assert (
        FunctionJudgement.model_validate_json(judgement.model_dump_json()) == judgement
    )
