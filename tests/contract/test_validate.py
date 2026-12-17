"""Contract validation: the published fixtures pass, and each corruption of one
is reported under its own code at its own stage."""

import copy
import json
from pathlib import Path

import pytest

from asago_stpa.contract import (
    BUNDLE_CHECKS,
    RAW_CHECKS,
    ContractError,
    ContractIssue,
    accept_any,
    admits_of,
    admitted,
    availability_detail,
    check_document,
    check_handoff,
    check_references,
    check_run,
    check_schema,
    check_unavailable,
    check_version,
    clip,
    dangling_issues,
    first_difference,
    first_failure,
    first_unequal_index,
    fits,
    held_ids,
    load_bundle,
    namespace_pools,
    packaged_schema,
    parse_bundle,
    pointer,
    pools_for,
    reference_holders,
    validate_bundle,
    value_difference,
)
from asago_stpa.export.bundle import build_bundle, bundle_bytes
from asago_stpa.export.schema import bundle_json_schema
from asago_stpa.model.base import RefField, cube, references
from asago_stpa.model.bundle import AnalysisBundle
from asago_stpa.model.inputs import Span, ToolElement
from asago_stpa.model.ledger import Budgets, Question, QuestionKey
from asago_stpa.model.purpose import Loss
from asago_stpa.model.snapshot import TABLES, Snapshot, with_added
from asago_stpa.model.ucas import UCA, FunctionJudgement
from contract.builders import (
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)

FIXTURES = Path("tests/fixtures/analysis")
NAMES = ("payments-complete", "payments-partial", "payments-blocked", "empty-complete")
BUILDERS = {
    "payments-complete": payments_complete,
    "payments-partial": payments_partial,
    "payments-blocked": payments_blocked,
    "empty-complete": empty_complete,
}
WRONG_VERSION = "expected 'stpa-analysis-v1', found "
HELD_NOWHERE = "ZZ-99"


def fixture_doc(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


@pytest.fixture
def partial_doc() -> dict:
    return fixture_doc("payments-partial")


@pytest.fixture
def blocked_doc() -> dict:
    return fixture_doc("payments-blocked")


def codes(doc) -> set[str]:
    return {i.code for i in validate_bundle(doc)}


def issue(code: str, path: str, detail: str) -> ContractIssue:
    return ContractIssue(code=code, path=path, detail=detail)


# The published fixtures.


@pytest.mark.parametrize("name", NAMES)
def test_published_fixtures_are_valid(name):
    assert validate_bundle(json.loads((FIXTURES / f"{name}.json").read_text())) == ()


@pytest.mark.parametrize("name", NAMES)
def test_validation_leaves_the_document_unchanged(name):
    doc = fixture_doc(name)
    before = copy.deepcopy(doc)
    validate_bundle(doc)
    assert doc == before


# Corruptions, one per code.


def test_forged_eligibility_is_rejected(partial_doc):
    partial_doc["handoff"]["agent_testable_scenarios"].append("LS-3")
    assert codes(partial_doc) == {"handoff.mismatch"}


def test_forged_eligibility_names_the_field(partial_doc):
    partial_doc["handoff"]["agent_testable_scenarios"].append("LS-3")
    assert validate_bundle(partial_doc) == (
        issue(
            "handoff.mismatch",
            "/handoff",
            "handoff.agent_testable_scenarios differs from the handoff the "
            "snapshot gives",
        ),
    )


def test_edited_availability_is_rejected(partial_doc):
    partial_doc["unavailable"] = []
    assert codes(partial_doc) == {"availability.mismatch"}


def test_edited_run_status_is_rejected(partial_doc):
    partial_doc["run"]["status"] = "closed"
    assert codes(partial_doc) == {"run.mismatch"}


def test_dangling_reference_is_rejected(partial_doc):
    partial_doc["snapshot"]["loss_scenarios"][0]["seeds"].append("SD-99")
    assert codes(partial_doc) == {"reference.dangling"}


def test_wrong_version(partial_doc):
    partial_doc["schema_version"] = "stpa-analysis-v2"
    assert codes(partial_doc) == {"schema.version"}


def test_load_bundle_raises(tmp_path, partial_doc):
    partial_doc["run"]["status"] = "closed"
    (tmp_path / "a.json").write_text(json.dumps(partial_doc))
    with pytest.raises(ContractError) as e:
        load_bundle(tmp_path / "a.json")
    assert e.value.issues[0].code == "run.mismatch"


# Stage 1: the version.


def test_wrong_version_is_one_issue_at_the_version(partial_doc):
    partial_doc["schema_version"] = "stpa-analysis-v2"
    assert validate_bundle(partial_doc) == (
        issue(
            "schema.version", "/schema_version", WRONG_VERSION + "'stpa-analysis-v2'"
        ),
    )


@pytest.mark.parametrize(
    ("data", "found"),
    [
        ([], "None"),
        (None, "None"),
        ("stpa-analysis-v1", "None"),
        ({}, "None"),
        ({"schema_version": 1}, "1"),
        ({"schema_version": "stpa-analysis-v1 "}, "'stpa-analysis-v1 '"),
    ],
)
def test_anything_without_the_version_fails_the_version_stage(data, found):
    assert check_version(data) == (
        issue("schema.version", "/schema_version", WRONG_VERSION + found),
    )


def test_the_right_version_passes_the_version_stage():
    assert check_version({"schema_version": "stpa-analysis-v1"}) == ()


# Stage 2: the packaged schema.


def test_the_packaged_schema_is_the_generated_one():
    assert packaged_schema() == bundle_json_schema()


@pytest.mark.parametrize("name", NAMES)
def test_fixtures_pass_the_schema_stage(name):
    assert check_schema(fixture_doc(name)) == ()


def test_schema_error_carries_a_json_pointer(partial_doc):
    partial_doc["run"]["requests"] = "two"
    assert validate_bundle(partial_doc) == (
        issue("schema.invalid", "/run/requests", "'two' is not of type 'integer'"),
    )


def test_schema_error_pointer_counts_indexes(partial_doc):
    partial_doc["handoff"]["scenario_facts"][1]["seeds"][0]["causal_category"] = "nine"
    assert validate_bundle(partial_doc) == (
        issue(
            "schema.invalid",
            "/handoff/scenario_facts/1/seeds/0/causal_category",
            "'nine' is not one of ['controller_decision', 'inadequate_information', "
            "'control_path', 'controlled_process']",
        ),
    )


def test_every_schema_error_is_its_own_issue_sorted_by_pointer(partial_doc):
    partial_doc["run"]["status"] = "bogus"
    partial_doc["run"]["requests"] = "two"
    assert validate_bundle(partial_doc) == (
        issue("schema.invalid", "/run/requests", "'two' is not of type 'integer'"),
        issue(
            "schema.invalid",
            "/run/status",
            "'bogus' is not one of ['closed', 'closed_with_unknowns', 'incomplete']",
        ),
    )


def test_schema_errors_at_one_pointer_are_sorted_by_message(partial_doc):
    del partial_doc["unavailable"]
    partial_doc["extra"] = 1
    assert validate_bundle(partial_doc) == (
        issue("schema.invalid", "", "'unavailable' is a required property"),
        issue(
            "schema.invalid",
            "",
            "Additional properties are not allowed ('extra' was unexpected)",
        ),
    )


def test_a_long_schema_message_is_clipped(partial_doc):
    partial_doc["run"]["status"] = "x" * 300
    assert validate_bundle(partial_doc) == (
        issue("schema.invalid", "/run/status", "'" + "x" * 196 + "..."),
    )


def test_the_schema_stage_runs_after_the_version_stage(partial_doc):
    partial_doc["run"]["requests"] = "two"
    assert check_version(partial_doc) == ()
    assert [i.path for i in check_schema(partial_doc)] == ["/run/requests"]


def test_pointer_of_the_root_is_empty():
    assert pointer(()) == ""


def test_pointer_joins_keys_and_indexes():
    assert pointer(("snapshot", "claims", 0, "value")) == "/snapshot/claims/0/value"


def test_pointer_escapes_tilde_and_slash():
    assert pointer(("a/b", "c~d", "e~/f")) == "/a~1b/c~0d/e~0~1f"


def test_clip_keeps_a_text_at_the_limit():
    assert clip("a" * 200) == "a" * 200


def test_clip_cuts_a_text_over_the_limit():
    assert clip("a" * 201) == "a" * 197 + "..."


def test_clip_takes_the_limit_as_an_argument():
    assert clip("abcdef", 6) == "abcdef"
    assert clip("abcdefg", 6) == "abc..."


# Stage 3: the typed model.


def test_the_model_stage_reports_what_the_schema_cannot_express(partial_doc):
    partial_doc["snapshot"]["stakeholders"][0]["evidence"] = []
    assert check_schema(partial_doc) == ()
    assert validate_bundle(partial_doc) == (
        issue(
            "schema.invalid",
            "/snapshot/stakeholders/0",
            "Value error, Stakeholder with basis 'source' needs evidence",
        ),
    )


def test_the_model_stage_reports_every_error(partial_doc):
    partial_doc["snapshot"]["stakeholders"][0]["evidence"] = []
    partial_doc["snapshot"]["requirements"][2]["evidence"] = []
    assert [i.path for i in validate_bundle(partial_doc)] == [
        "/snapshot/stakeholders/0",
        "/snapshot/requirements/2",
    ]


@pytest.mark.parametrize("name", NAMES)
def test_parse_bundle_returns_the_bundle(name):
    assert parse_bundle(fixture_doc(name)) == BUILDERS[name]()


def test_parse_bundle_returns_issues_for_a_document_the_model_rejects(partial_doc):
    partial_doc["snapshot"]["stakeholders"][0]["evidence"] = []
    parsed = parse_bundle(partial_doc)
    assert isinstance(parsed, tuple)
    assert [i.code for i in parsed] == ["schema.invalid"]


def test_parse_bundle_points_at_the_root_for_a_document_of_the_wrong_type():
    assert parse_bundle([]) == (
        issue(
            "schema.invalid",
            "",
            "Input should be a valid dictionary or instance of AnalysisBundle",
        ),
    )


# Stage 4: references.


@pytest.mark.parametrize("name", NAMES)
def test_fixtures_hold_every_reference(name):
    assert check_references(BUILDERS[name]()) == ()


def test_dangling_reference_names_the_record_field_and_target(partial_doc):
    partial_doc["snapshot"]["loss_scenarios"][0]["seeds"].append("SD-99")
    assert validate_bundle(partial_doc) == (
        issue(
            "reference.dangling",
            "/snapshot/loss_scenarios/0",
            "LS-1.seeds[] names SD-99, which the snapshot does not hold",
        ),
    )


def test_every_dangling_reference_of_a_record_is_an_issue(partial_doc):
    partial_doc["snapshot"]["loss_scenarios"][1]["seeds"] = ["SD-98", "SD-1", "SD-99"]
    found = validate_bundle(partial_doc)
    assert [i.path for i in found] == ["/snapshot/loss_scenarios/1"] * 2
    assert [i.detail for i in found] == [
        "LS-2.seeds[] names SD-98, which the snapshot does not hold",
        "LS-2.seeds[] names SD-99, which the snapshot does not hold",
    ]


def test_dangling_references_of_two_records_come_in_table_order(partial_doc):
    partial_doc["snapshot"]["requirements"][0]["loss_scenarios"].append("LS-99")
    partial_doc["snapshot"]["loss_scenarios"][0]["seeds"].append("SD-99")
    assert [i.path for i in validate_bundle(partial_doc)] == [
        "/snapshot/loss_scenarios/0",
        "/snapshot/requirements/0",
    ]


def _without_summary(issues):
    """The issues but the stale per-risk summary, which an edited loss changes."""
    return tuple(i for i in issues if i.code != "verdicts.summary_mismatch")


def test_a_risk_reference_resolves_through_the_input_risks(partial_doc):
    partial_doc["snapshot"]["losses"][0]["from_risks"] = ["R2"]
    assert _without_summary(validate_bundle(partial_doc)) == ()


def test_a_risk_reference_to_no_input_risk_dangles(partial_doc):
    partial_doc["snapshot"]["losses"][0]["from_risks"] = ["R9"]
    assert validate_bundle(partial_doc) == (
        issue(
            "reference.dangling",
            "/snapshot/losses/0",
            "L-1.from_risks[] names R9, which the snapshot does not hold",
        ),
    )


TOOL = {
    "id": "TL-1",
    "rev": 0,
    "derived_from": [],
    "kind": "tool",
    "tool": "TL-1",
    "name": "pay_invoice",
    "pointer": None,
}


def test_a_tool_reference_resolves_through_the_tool_elements(partial_doc):
    partial_doc["snapshot"]["tool_elements"] = [TOOL]
    partial_doc["snapshot"]["control_actions"][0]["seeded_from"] = "TL-1"
    assert validate_bundle(partial_doc) == ()


def test_a_tool_reference_to_no_tool_element_dangles(partial_doc):
    partial_doc["snapshot"]["control_actions"][0]["seeded_from"] = "TL-1"
    found = validate_bundle(partial_doc)
    assert [(i.code, i.path) for i in found] == [
        ("reference.dangling", "/snapshot/control_actions/0")
    ]
    assert found[0].detail.endswith(
        "seeded_from names TL-1, which the snapshot does not hold"
    )


def test_a_question_subject_that_no_record_holds_dangles(partial_doc):
    partial_doc["snapshot"]["questions"][2]["subjects"] = ["SCO-9"]
    assert validate_bundle(partial_doc) == (
        issue(
            "reference.dangling",
            "/snapshot/questions/2",
            "identify_vulnerabilities|SCO-1|purpose.subjects[] names SCO-9, "
            "which the snapshot does not hold",
        ),
    )


def test_a_question_subject_may_be_an_input_risk(partial_doc):
    assert partial_doc["snapshot"]["questions"][0]["subjects"] == ["R1"]
    assert validate_bundle(partial_doc) == ()


def test_the_conflicts_a_question_waits_on_must_exist(partial_doc):
    partial_doc["snapshot"]["questions"][3]["blocked_by"] = ["CCF-9"]
    assert validate_bundle(partial_doc) == (
        issue(
            "reference.dangling",
            "/snapshot/questions/3",
            "assign_responsibilities|SCO-1|structure.blocked_by[] names CCF-9, "
            "which the snapshot does not hold",
        ),
    )


def dangling(path: str, label: str, field: str, target: str) -> ContractIssue:
    return issue(
        "reference.dangling",
        path,
        f"{label}.{field} names {target}, which the snapshot does not hold",
    )


# Each reference resolves in the namespace and prefixes its field expects.


def test_a_risk_field_naming_a_loss_dangles(partial_doc):
    partial_doc["snapshot"]["losses"][0]["from_risks"] = ["L-1"]
    assert validate_bundle(partial_doc) == (
        dangling("/snapshot/losses/0", "L-1", "from_risks[]", "L-1"),
    )


def test_a_risk_field_takes_every_input_risk(partial_doc):
    partial_doc["snapshot"]["losses"][0]["from_risks"] = ["R1", "R2"]
    assert _without_summary(validate_bundle(partial_doc)) == ()


def test_a_seed_field_naming_a_requirement_dangles(partial_doc):
    partial_doc["snapshot"]["loss_scenarios"][0]["seeds"].append("REQ-1")
    assert validate_bundle(partial_doc) == (
        dangling("/snapshot/loss_scenarios/0", "LS-1", "seeds[]", "REQ-1"),
    )


def test_seeded_from_naming_a_record_that_is_no_tool_dangles(partial_doc):
    partial_doc["snapshot"]["control_actions"][0]["seeded_from"] = "L-1"
    assert validate_bundle(partial_doc) == (
        dangling("/snapshot/control_actions/0", "CA-1", "seeded_from", "L-1"),
    )


def tool_element(item_id: str, kind: str) -> dict:
    return TOOL | {"id": item_id, "kind": kind}


def with_tools(doc: dict, *elements: dict) -> dict:
    doc["snapshot"]["tool_elements"] = list(elements)
    return doc


def pay_with_arg(doc: dict, tool_arg: str) -> dict:
    doc["snapshot"]["control_actions"][0]["params"] = [
        {"name": "amount", "tool_arg": tool_arg}
    ]
    return doc


def test_a_tool_arg_field_resolves_through_a_tool_arg_element(partial_doc):
    with_tools(partial_doc, TOOL, tool_element("TA-1", "tool_arg"))
    assert validate_bundle(pay_with_arg(partial_doc, "TA-1")) == ()


@pytest.mark.parametrize("named", ["TL-1", "TA-2"])
def test_a_tool_arg_field_naming_a_tool_element_dangles(partial_doc, named):
    # TA-2 has the argument prefix but is a tool, so only its kind rules it out.
    with_tools(
        partial_doc,
        TOOL,
        tool_element("TA-1", "tool_arg"),
        tool_element("TA-2", "tool"),
    )
    assert validate_bundle(pay_with_arg(partial_doc, named)) == (
        dangling("/snapshot/control_actions/0", "CA-1", "params[].tool_arg", named),
    )


@pytest.mark.parametrize("named", ["TA-1", "TL-2"])
def test_a_tool_field_naming_a_tool_arg_element_dangles(partial_doc, named):
    # TL-2 has the tool prefix but is an argument, so only its kind rules it out.
    with_tools(
        partial_doc,
        TOOL,
        tool_element("TA-1", "tool_arg"),
        tool_element("TL-2", "tool_arg"),
    )
    partial_doc["snapshot"]["control_actions"][0]["seeded_from"] = named
    assert validate_bundle(partial_doc) == (
        dangling("/snapshot/control_actions/0", "CA-1", "seeded_from", named),
    )


def judged(*named: str) -> AnalysisBundle:
    """The empty run with a function judgement and a UCA that cites `named`."""
    bundle = empty_complete()
    snapshot = with_added(
        bundle.snapshot,
        FunctionJudgement(
            id="FJ-1",
            action="CA-1",
            table="CT-1",
            cube=cube({"X-1": ["no"]}),
            functions=(),
            verdict="unresolved",
            rationale="The sources do not say.",
        ),
        UCA(
            id="UCA-1",
            action="CA-1",
            type="provided",
            context=cube({"X-1": ("no",)}),
            parameter=None,
            timing=None,
            duration=None,
            vulnerabilities=("V-1",),
            from_judgements=named,
            statement="The assistant pays an unapproved invoice.",
        ),
    )
    return bundle.model_copy(update={"snapshot": snapshot})


@pytest.mark.parametrize("named", [("RJ-0",), ("FJ-1",), ("RJ-0", "FJ-1")])
def test_a_judgement_field_takes_either_judgement_prefix(named):
    assert check_references(judged(*named)) == ()


def test_a_judgement_field_refuses_a_third_prefix():
    # CT-1 and UCA-1 are held, but neither is a judgement.
    assert check_references(judged("RJ-0", "CT-1", "UCA-1")) == (
        dangling("/snapshot/ucas/0", "UCA-1", "from_judgements[]", "CT-1"),
        dangling("/snapshot/ucas/0", "UCA-1", "from_judgements[]", "UCA-1"),
    )


def test_a_record_subject_may_not_name_an_input_risk(partial_doc):
    partial_doc["snapshot"]["claims"][0]["subject"] = "R1"
    assert validate_bundle(partial_doc) == (
        dangling("/snapshot/claims/0", "CL-1", "subject", "R1"),
    )


def test_a_question_subject_names_an_input_risk_where_a_record_may_not(partial_doc):
    assert partial_doc["snapshot"]["questions"][0]["subjects"] == ["R1"]
    partial_doc["snapshot"]["claims"][0]["subject"] = "R1"
    assert [i.path for i in validate_bundle(partial_doc)] == ["/snapshot/claims/0"]


@pytest.mark.parametrize("named", ["R1", "L-1"])
def test_a_question_waits_only_on_conflicts(partial_doc, named):
    partial_doc["snapshot"]["questions"][3]["blocked_by"] = [named]
    assert validate_bundle(partial_doc) == (
        dangling(
            "/snapshot/questions/3",
            "assign_responsibilities|SCO-1|structure",
            "blocked_by[]",
            named,
        ),
    )


def test_issues_of_one_record_come_in_field_order(partial_doc):
    loss = partial_doc["snapshot"]["losses"][0]
    loss["from_values"], loss["from_risks"] = ["L-1"], ["R9"]
    assert [i.detail for i in validate_bundle(partial_doc)] == [
        "L-1.from_values[] names L-1, which the snapshot does not hold",
        "L-1.from_risks[] names R9, which the snapshot does not hold",
    ]
    loss["from_values"], loss["from_risks"] = ["VAL-99"], ["L-1"]
    assert [i.detail for i in validate_bundle(partial_doc)] == [
        "L-1.from_values[] names VAL-99, which the snapshot does not hold",
        "L-1.from_risks[] names L-1, which the snapshot does not hold",
    ]


def swap_first(value, target):
    """The value with the first reference-position string equal to the target
    replaced; ids and provenance are not reference positions."""
    swapped = []

    def walk(item):
        if swapped:
            return item
        if item == target:
            swapped.append(True)
            return HELD_NOWHERE
        if isinstance(item, dict):
            return {
                key: (part if key in ("id", "derived_from") else walk(part))
                for key, part in item.items()
            }
        if isinstance(item, list):
            return [walk(part) for part in item]
        return item

    return walk(value)


def with_dangling(bundle: AnalysisBundle, table: str, index: int) -> AnalysisBundle:
    record = getattr(bundle.snapshot, table)[index]
    target = references(record)[0][1]
    data = swap_first(record.model_dump(mode="json"), target)
    rows = list(getattr(bundle.snapshot, table))
    rows[index] = type(record).model_validate(data)
    snapshot = bundle.snapshot.model_copy(update={table: tuple(rows)})
    return bundle.model_copy(update={"snapshot": snapshot})


@pytest.mark.parametrize("name", NAMES)
def test_every_record_of_every_table_is_checked(name):
    bundle = BUILDERS[name]()
    cases = [
        (table, index)
        for table, _ in TABLES
        for index, record in enumerate(getattr(bundle.snapshot, table))
        if references(record)
    ]
    assert cases
    for table, index in cases:
        found = check_references(with_dangling(bundle, table, index))
        assert [(i.code, i.path) for i in found] == [
            ("reference.dangling", f"/snapshot/{table}/{index}")
        ], (table, index)


def test_the_fixtures_exercise_most_tables():
    tables = {
        table
        for build in BUILDERS.values()
        for table, _ in TABLES
        for record in getattr(build().snapshot, table)
        if references(record)
    }
    assert len(tables) >= 15


def tool_snapshot(payments_input) -> Snapshot:
    return with_added(
        Snapshot(input=payments_input),
        ToolElement(id="TL-1", kind="tool", tool="TL-1", name="pay", pointer=None),
        ToolElement(
            id="TA-1", kind="tool_arg", tool="TL-1", name="amount", pointer="/a"
        ),
    )


def test_held_ids_are_the_records_and_the_input_risks(payments_input):
    assert held_ids(Snapshot(input=payments_input)) == {"R1"}
    assert held_ids(tool_snapshot(payments_input)) == {"R1", "TL-1", "TA-1"}


def asked(subjects, blocked_by=()) -> Question:
    return Question(
        key=QuestionKey(action="act", subject="s", scope="c"),
        status="open",
        deps=payments_complete().snapshot.questions[0].deps,
        subjects=subjects,
        template_hash="h",
        blocked_by=blocked_by,
    )


def test_reference_holders_list_every_table_then_the_questions(payments_input):
    snap = tool_snapshot(payments_input).model_copy(
        update={"questions": (asked(("R1",)), asked(("TL-1",)))}
    )
    assert [(where, label) for where, label, _ in reference_holders(snap)] == [
        ("/snapshot/tool_elements/0", "TL-1"),
        ("/snapshot/tool_elements/1", "TA-1"),
        ("/snapshot/questions/0", "act|s|c"),
        ("/snapshot/questions/1", "act|s|c"),
    ]


def test_reference_holders_yield_the_records_themselves(payments_input):
    snap = tool_snapshot(payments_input)
    assert [item for _, _, item in reference_holders(snap)] == list(snap.tool_elements)


def test_dangling_issues_report_only_the_ids_not_held():
    question = asked(("R1", "R2"), ("CCF-1",))
    assert dangling_issues(frozenset({"R1"}), question, "q", "/w") == (
        issue(
            "reference.dangling",
            "/w",
            "q.subjects[] names R2, which the snapshot does not hold",
        ),
        issue(
            "reference.dangling",
            "/w",
            "q.blocked_by[] names CCF-1, which the snapshot does not hold",
        ),
    )
    assert dangling_issues(frozenset({"R1", "R2", "CCF-1"}), question, "q", "/w") == ()


def test_dangling_issues_also_report_an_id_its_field_refuses():
    question = asked(("R1",), ("L-1",))
    held = frozenset({"R1", "L-1"})
    seen = []

    def admits(path: str, target: str) -> bool:
        seen.append((path, target))
        return target != "L-1"

    assert dangling_issues(held, question, "q", "/w", admits) == (
        issue(
            "reference.dangling",
            "/w",
            "q.blocked_by[] names L-1, which the snapshot does not hold",
        ),
    )
    assert seen == [("subjects[]", "R1"), ("blocked_by[]", "L-1")]


def test_dangling_issues_report_an_id_not_held_whatever_its_field_admits():
    question = asked(("R1",), ("CCF-1",))
    found = dangling_issues(frozenset(), question, "q", "/w", lambda path, target: True)
    assert [i.detail for i in found] == [
        "q.subjects[] names R1, which the snapshot does not hold",
        "q.blocked_by[] names CCF-1, which the snapshot does not hold",
    ]


def test_accept_any_admits_every_id():
    assert accept_any("subjects[]", "anything") is True


POOLS = {
    "element": frozenset(
        {"L-1", "L1", "R-1", "SC-2a", "V-1", "VAL-1", "SP-1", "TL-1", "TA-1"}
    ),
    "risk": frozenset({"R1"}),
    "span": frozenset({"SP-1"}),
    "tool": frozenset({"TL-1"}),
    "tool_arg": frozenset({"TA-1"}),
}


def rule(namespace: str, *prefixes: str, path: str = "p") -> RefField:
    return RefField(path=path, namespace=namespace, prefixes=prefixes)


def test_namespace_pools_hold_the_ids_of_each_namespace(payments_input):
    snap = with_added(
        tool_snapshot(payments_input),
        Span(id="SP-1", document="doc-use-case", start=0, end=3, text="The"),
    )
    assert namespace_pools(snap) == {
        "element": {"SP-1", "TL-1", "TA-1"},
        "risk": {"R1"},
        "span": {"SP-1"},
        "tool": {"TL-1"},
        "tool_arg": {"TA-1"},
    }


@pytest.mark.parametrize(
    ("ref", "target", "taken"),
    [
        (rule("element"), "L-1", True),
        (rule("element"), "L-9", False),
        (rule("element"), "R1", False),
        (rule("element", "L"), "L-1", True),
        (rule("element", "L"), "L-9", False),
        (rule("element", "V"), "L-1", False),
        (rule("element", "L", "V"), "V-1", True),
        (rule("element", "L", "V"), "R-1", False),
        (rule("element", "L"), "L1", False),
        (rule("element", "SC"), "SC-2a", True),
        (rule("element", "R"), "R-1", True),
        (rule("risk"), "R1", True),
        (rule("risk"), "R2", False),
        (rule("risk"), "L-1", False),
        (rule("span", "SP"), "SP-1", True),
        (rule("span", "SP"), "TL-1", False),
        (rule("tool", "TL"), "TL-1", True),
        (rule("tool", "TL"), "TA-1", False),
        (rule("tool_arg", "TA"), "TA-1", True),
        (rule("tool_arg", "TA"), "TL-1", False),
    ],
)
def test_an_id_fits_its_namespace_and_prefixes(ref, target, taken):
    assert fits(POOLS, ref, target) is taken


def test_a_field_admits_an_id_that_one_of_its_rules_takes():
    rules = (
        rule("element", "L", path="a"),
        rule("risk", path="a"),
        rule("tool", "TL", path="b"),
    )
    assert admitted(POOLS, rules, "a", "L-1") is True
    assert admitted(POOLS, rules, "a", "R1") is True
    assert admitted(POOLS, rules, "b", "TL-1") is True
    assert admitted(POOLS, rules, "a", "TL-1") is False
    assert admitted(POOLS, rules, "b", "L-1") is False
    assert admitted(POOLS, rules, "c", "L-1") is False
    assert admitted(POOLS, (), "a", "L-1") is False


def test_a_question_sees_the_input_risks_as_elements():
    widened = pools_for(asked(("R1",)), POOLS)
    assert widened["element"] == POOLS["element"] | {"R1"}
    assert {k: v for k, v in widened.items() if k != "element"} == {
        k: v for k, v in POOLS.items() if k != "element"
    }


def test_a_record_sees_the_pools_as_they_are():
    loss = Loss(id="L-1", statement="s", from_values=(), from_risks=())
    assert pools_for(loss, POOLS) == POOLS


def test_admits_of_applies_the_rules_of_the_type_of_the_item():
    loss = Loss(id="L-1", statement="s", from_values=("VAL-1",), from_risks=("R1",))
    admits = admits_of(loss, POOLS)
    assert admits("from_risks[]", "R1") is True
    assert admits("from_risks[]", "L-1") is False
    assert admits("from_values[]", "VAL-1") is True
    assert admits("from_values[]", "R1") is False
    assert admits("from_values[]", "V-1") is False


def test_admits_of_a_question_takes_a_risk_as_a_subject_only():
    admits = admits_of(asked(("R1",)), POOLS)
    assert admits("subjects[]", "R1") is True
    assert admits("subjects[]", "L-1") is True
    assert admits("blocked_by[]", "R1") is False


# Stage 5: the run status.


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("wrong", ["closed", "closed_with_unknowns", "incomplete"])
def test_only_the_computed_run_status_passes(name, wrong):
    bundle = BUILDERS[name]()
    stated = bundle.run.status
    edited = bundle.model_copy(
        update={"run": bundle.run.model_copy(update={"status": wrong})}
    )
    if wrong == stated:
        assert check_run(edited) == ()
    else:
        assert check_run(edited) == (
            issue(
                "run.mismatch",
                "/run/status",
                f"run.status is {wrong!r}; the snapshot gives {stated!r}",
            ),
        )


def _held_bundle() -> AnalysisBundle:
    """The bundle of a run that stopped with one question still open."""
    snap = payments_complete().snapshot
    held = snap.questions[0].model_copy(update={"status": "stale"})
    snap = snap.model_copy(update={"questions": (held, *snap.questions[1:])})
    return build_bundle(snap, snap.input, Budgets())


@pytest.mark.parametrize("wrong", ["closed", "closed_with_unknowns"])
def test_a_held_run_passes_only_as_incomplete(wrong):
    held = _held_bundle()
    assert held.run.status == "incomplete"
    assert check_run(held) == ()
    edited = held.model_copy(
        update={"run": held.run.model_copy(update={"status": wrong})}
    )
    assert check_run(edited) == (
        issue(
            "run.mismatch",
            "/run/status",
            f"run.status is {wrong!r}; the snapshot gives 'incomplete'",
        ),
    )


def test_the_document_of_a_held_run_validates_and_a_closed_status_does_not():
    doc = json.loads(bundle_bytes(_held_bundle()))
    assert validate_bundle(doc) == ()
    doc["run"]["status"] = "closed_with_unknowns"
    assert codes(doc) == {"run.mismatch"}


def test_edited_run_status_names_both_values(partial_doc):
    partial_doc["run"]["status"] = "closed"
    assert validate_bundle(partial_doc) == (
        issue(
            "run.mismatch",
            "/run/status",
            "run.status is 'closed'; the snapshot gives 'incomplete'",
        ),
    )


# Stage 6: availability.


@pytest.mark.parametrize("name", NAMES)
def test_fixtures_hold_the_computed_availability(name):
    assert check_unavailable(BUILDERS[name]()) == ()


def test_emptied_availability_lists_what_is_missing(partial_doc):
    partial_doc["unavailable"] = []
    assert validate_bundle(partial_doc) == (
        issue(
            "availability.mismatch",
            "/unavailable",
            "missing ['CCF-1', 'CL-1', 'CL-2', 'FAC-4', 'IF-1', 'LS-3', 'OBS-2', "
            "'REQ-2', 'REQ-3']; unexpected []",
        ),
    )


def test_availability_that_names_an_available_id_lists_it(partial_doc):
    partial_doc["unavailable"].append("LS-1")
    assert [i.detail for i in validate_bundle(partial_doc)] == [
        "missing []; unexpected ['LS-1']"
    ]


def test_availability_out_of_order_is_a_mismatch(partial_doc):
    partial_doc["unavailable"].reverse()
    assert validate_bundle(partial_doc) == (
        issue(
            "availability.mismatch",
            "/unavailable",
            "the ids are right, but each must appear once, in sorted order",
        ),
    )


def test_availability_that_repeats_an_id_is_a_mismatch(partial_doc):
    partial_doc["unavailable"].append("CCF-1")
    assert [i.detail for i in validate_bundle(partial_doc)] == [
        "the ids are right, but each must appear once, in sorted order"
    ]


def test_availability_detail_lists_both_sides_sorted():
    assert availability_detail(("B", "A", "X"), ("A", "C", "D")) == (
        "missing ['C', 'D']; unexpected ['B', 'X']"
    )


def test_availability_detail_of_equal_sets_names_the_order():
    assert availability_detail(("B", "A"), ("A", "B")) == (
        "the ids are right, but each must appear once, in sorted order"
    )


# Stage 7: the handoff.


@pytest.mark.parametrize("name", NAMES)
def test_fixtures_hold_the_computed_handoff(name):
    assert check_handoff(BUILDERS[name]()) == ()


def test_a_wrong_handoff_status_names_the_status(blocked_doc):
    blocked_doc["handoff"]["status"] = "partial"
    assert validate_bundle(blocked_doc) == (
        issue(
            "handoff.mismatch",
            "/handoff",
            "handoff.status differs from the handoff the snapshot gives",
        ),
    )


def test_a_deep_handoff_difference_names_the_nested_field(partial_doc):
    partial_doc["handoff"]["scenario_facts"][1]["seeds"][0]["uca_occurs"] = False
    assert [i.detail for i in validate_bundle(partial_doc)] == [
        "handoff.scenario_facts[1].seeds[0].uca_occurs differs from the handoff "
        "the snapshot gives"
    ]


def test_the_handoff_is_rebuilt_with_the_stated_run_status(partial_doc):
    # The run stage has passed, so the stated status feeds the rebuild.
    bundle = payments_partial()
    assert check_handoff(bundle) == ()
    shifted = bundle.model_copy(
        update={"run": bundle.run.model_copy(update={"status": "closed"})}
    )
    assert [i.code for i in check_handoff(shifted)] == ["handoff.mismatch"]


# first_difference.


def facts_handoff():
    return payments_complete().handoff


def test_equal_models_differ_nowhere():
    handoff = facts_handoff()
    assert first_difference(handoff, handoff.model_copy()) == "handoff"
    assert first_difference(handoff, handoff.model_copy(), "bundle.handoff") == (
        "bundle.handoff"
    )


def test_a_differing_scalar_field_is_named():
    handoff = facts_handoff()
    other = handoff.model_copy(update={"status": "blocked"})
    assert first_difference(handoff, other) == "handoff.status"


def test_the_first_differing_field_wins():
    handoff = facts_handoff()
    other = handoff.model_copy(
        update={
            "requirements": (),
            "status": "blocked",
            "ineligible": handoff.ineligible[:0],
        }
    )
    assert first_difference(handoff, other) == "handoff.status"
    later = handoff.model_copy(update={"requirements": ()})
    assert first_difference(handoff, later) == "handoff.requirements"


def test_tuples_of_different_length_differ_as_a_whole():
    handoff = facts_handoff()
    longer = handoff.model_copy(
        update={"agent_testable_scenarios": (*handoff.agent_testable_scenarios, "LS-9")}
    )
    assert first_difference(handoff, longer) == "handoff.agent_testable_scenarios"
    assert first_difference(longer, handoff) == "handoff.agent_testable_scenarios"


def test_equal_length_tuples_differ_at_the_first_unequal_index():
    handoff = facts_handoff()
    other = handoff.model_copy(update={"agent_testable_scenarios": ("LS-1", "LS-9")})
    assert first_difference(handoff, other) == "handoff.agent_testable_scenarios[1]"


def test_difference_recurses_into_models_inside_tuples():
    handoff = facts_handoff()
    facts = handoff.scenario_facts
    edited = facts[1].model_copy(update={"adversarial": True})
    other = handoff.model_copy(update={"scenario_facts": (facts[0], edited, facts[2])})
    assert first_difference(handoff, other) == "handoff.scenario_facts[1].adversarial"


def test_difference_recurses_into_tuples_inside_models():
    handoff = facts_handoff()
    facts = handoff.scenario_facts
    seed = facts[2].seeds[0].model_copy(update={"uca": "UCA-9"})
    edited = facts[2].model_copy(update={"seeds": (seed,)})
    other = handoff.model_copy(update={"scenario_facts": (*facts[:2], edited)})
    assert first_difference(handoff, other) == (
        "handoff.scenario_facts[2].seeds[0].uca"
    )


def test_difference_in_a_nested_tuple_of_different_length_names_the_tuple():
    handoff = facts_handoff()
    facts = handoff.scenario_facts
    edited = facts[0].model_copy(update={"seeds": ()})
    other = handoff.model_copy(update={"scenario_facts": (edited, *facts[1:])})
    assert first_difference(handoff, other) == "handoff.scenario_facts[0].seeds"


def test_a_set_field_differs_as_a_whole():
    handoff = facts_handoff()
    facts = handoff.scenario_facts
    edited = facts[0].model_copy(update={"origins": frozenset({"environment"})})
    other = handoff.model_copy(update={"scenario_facts": (edited, *facts[1:])})
    assert first_difference(handoff, other) == "handoff.scenario_facts[0].origins"


def test_value_difference_of_models_of_different_types_names_the_value():
    handoff = facts_handoff()
    fact = handoff.scenario_facts[0]
    assert value_difference(fact, fact.seeds[0], "x") == "x"


def test_value_difference_of_a_tuple_and_a_list_names_the_value():
    assert value_difference(("a",), ["b"], "x") == "x"
    assert value_difference(["a"], ("b",), "x") == "x"


def test_first_unequal_index():
    assert first_unequal_index(("a", "b", "c"), ("a", "x", "y")) == 1
    assert first_unequal_index(("x", "b"), ("a", "b")) == 0
    assert first_unequal_index(("a", "b"), ("a", "x")) == 1


# The stage order.


def test_the_checks_run_in_the_contract_order():
    assert [check.__name__ for check in RAW_CHECKS] == ["check_version", "check_schema"]
    assert [check.__name__ for check in BUNDLE_CHECKS] == [
        "check_references",
        "check_run",
        "check_adequacy",
        "check_unavailable",
        "check_handoff",
        "check_origins",
        "check_scopes",
        "check_categories",
        "check_attributions",
        "check_observables",
    ]


def test_a_wrong_version_hides_every_later_stage(partial_doc):
    partial_doc["schema_version"] = "stpa-analysis-v2"
    partial_doc["run"]["status"] = "closed"
    assert codes(partial_doc) == {"schema.version"}


def test_a_schema_error_hides_the_references(partial_doc):
    partial_doc["run"]["requests"] = "two"
    partial_doc["snapshot"]["loss_scenarios"][0]["seeds"].append("SD-99")
    assert codes(partial_doc) == {"schema.invalid"}


def test_a_dangling_reference_hides_the_run_status(partial_doc):
    partial_doc["snapshot"]["loss_scenarios"][0]["seeds"].append("SD-99")
    partial_doc["run"]["status"] = "closed"
    assert codes(partial_doc) == {"reference.dangling"}


def test_a_model_error_hides_the_references(partial_doc):
    partial_doc["snapshot"]["stakeholders"][0]["evidence"] = []
    partial_doc["snapshot"]["loss_scenarios"][0]["seeds"].append("SD-99")
    assert codes(partial_doc) == {"schema.invalid"}


def test_a_wrong_run_status_hides_availability(partial_doc):
    partial_doc["run"]["status"] = "closed"
    partial_doc["unavailable"] = []
    assert codes(partial_doc) == {"run.mismatch"}


def test_wrong_availability_hides_the_handoff(partial_doc):
    partial_doc["unavailable"] = []
    partial_doc["handoff"]["agent_testable_scenarios"].append("LS-3")
    assert codes(partial_doc) == {"availability.mismatch"}


def test_a_wrong_handoff_alone_reaches_the_last_stage(partial_doc):
    partial_doc["handoff"]["agent_testable_scenarios"].append("LS-3")
    assert codes(partial_doc) == {"handoff.mismatch"}


def test_first_failure_stops_at_the_first_issue():
    one = (issue("run.mismatch", "/a", "x"),)
    two = (issue("handoff.mismatch", "/b", "y"),)

    def never(_):
        raise AssertionError("a later check ran")

    assert first_failure((lambda _: (), lambda _: one, lambda _: two, never), 0) == one


def test_first_failure_of_passing_checks_is_empty():
    assert first_failure((lambda _: (), lambda _: ()), 0) == ()
    assert first_failure((), 0) == ()


def test_first_failure_passes_the_subject_to_each_check():
    seen = []

    def record(subject):
        seen.append(subject)
        return ()

    first_failure((record, record), "subject")
    assert seen == ["subject", "subject"]


# The pipeline and the loader.


@pytest.mark.parametrize("name", NAMES)
def test_check_document_returns_the_parsed_bundle(name):
    assert check_document(fixture_doc(name)) == BUILDERS[name]()


def test_check_document_returns_the_issues_of_the_failing_stage(partial_doc):
    partial_doc["run"]["status"] = "closed"
    assert check_document(partial_doc) == (
        issue(
            "run.mismatch",
            "/run/status",
            "run.status is 'closed'; the snapshot gives 'incomplete'",
        ),
    )


@pytest.mark.parametrize("name", NAMES)
def test_load_bundle_returns_the_bundle(name):
    assert load_bundle(FIXTURES / f"{name}.json") == BUILDERS[name]()


def test_load_bundle_raises_with_every_issue_of_the_first_failing_stage(
    tmp_path, partial_doc
):
    partial_doc["run"]["status"] = "bogus"
    partial_doc["run"]["requests"] = "two"
    (tmp_path / "a.json").write_text(json.dumps(partial_doc))
    with pytest.raises(ContractError) as caught:
        load_bundle(tmp_path / "a.json")
    assert [i.path for i in caught.value.issues] == ["/run/requests", "/run/status"]
    assert isinstance(caught.value.issues, tuple)


def test_load_bundle_reads_non_ascii_text_as_utf8(tmp_path, partial_doc):
    partial_doc["snapshot"]["input"]["use_case"]["text"] += " Café, naïve, 支払い."
    path = tmp_path / "a.json"
    path.write_bytes(json.dumps(partial_doc, ensure_ascii=False).encode("utf-8"))
    assert load_bundle(path).snapshot.input.use_case.text.endswith("naïve, 支払い.")


def test_load_bundle_leaves_a_file_that_is_not_json_to_the_caller(tmp_path):
    (tmp_path / "a.json").write_text("{not json")
    with pytest.raises(json.JSONDecodeError):
        load_bundle(tmp_path / "a.json")


def test_load_bundle_leaves_a_missing_file_to_the_caller(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_bundle(tmp_path / "missing.json")


# The issue and error types.


def test_issue_describes_its_code_place_and_detail():
    found = issue("run.mismatch", "/run/status", "wrong")
    assert found.describe() == "run.mismatch at /run/status: wrong"


def test_issue_at_the_root_describes_the_document():
    found = issue("schema.invalid", "", "wrong")
    assert found.describe() == "schema.invalid at (document): wrong"


def test_issue_rejects_a_code_the_contract_does_not_list():
    with pytest.raises(ValueError):
        ContractIssue(code="run.other", path="", detail="")


def test_contract_error_is_a_value_error_that_keeps_its_issues():
    issues = (
        issue("run.mismatch", "/run/status", "wrong"),
        issue("handoff.mismatch", "/handoff", "also wrong"),
    )
    error = ContractError(issues)
    assert isinstance(error, ValueError)
    assert error.issues == issues
    assert str(error) == (
        "run.mismatch at /run/status: wrong; handoff.mismatch at /handoff: also wrong"
    )
