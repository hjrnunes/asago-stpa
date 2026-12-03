"""Tests for the trace closure, producer eligibility and the handoff."""

import pytest
from contract.builders import (
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)
from logic_helpers import (
    deps_v,
    key,
    make_unavailable,
    offered,
    offered_split,
    question_changed,
    question_row,
    ref,
    resolution,
    revised,
    with_questions,
)

from asago_stpa.logic.availability import unavailable_ids
from asago_stpa.logic.eligibility import (
    ScenarioSplit,
    build_handoff,
    closure,
    fingerprint,
    fingerprints,
    handoff_status,
    label_key,
    requirement_ineligibility,
    scenario_facts,
    scenario_ineligibility,
    split_scenarios,
)
from asago_stpa.logic.eligibility import tested_risks as risks_tested
from asago_stpa.model.base import EvidenceRef, Placeholder
from asago_stpa.model.bundle import (
    Fingerprint,
    Handoff,
    Ineligible,
    ScenarioFacts,
    SeedFact,
)
from asago_stpa.model.purpose import SystemConstraint
from asago_stpa.model.requirements import Requirement
from asago_stpa.model.scenarios import RiskAttribution
from asago_stpa.model.snapshot import Snapshot, all_records, get, with_added

BUILDERS = (payments_complete, payments_partial, payments_blocked, empty_complete)
OBSERVABILITY_KEY = key("assess_requirement_observability", "REQ-1", "requirements")
FLOWS = "the flows the decision read"
PATH = "the path the action took"


def ineligible_by_id(handoff: Handoff) -> dict[str, Ineligible]:
    return {item.id: item for item in handoff.ineligible}


def requirement(req_id: str, *scenarios: str) -> Requirement:
    """A grounded requirement that covers `scenarios`."""
    return Requirement(
        id=req_id,
        loss_scenarios=scenarios,
        statement="The assistant must ask first.",
        direction="required",
        covers="at_issue",
        basis="source",
        evidence=(EvidenceRef(kind="span", ref="SP-1"),),
    )


# Status routing.


def test_status_routing(snap_open_and_not_applicable):
    h = build_handoff(snap_open_and_not_applicable, "closed_with_unknowns")
    assert h.status == "complete"
    assert (offered(h), h.open, h.not_applicable) == (
        ("LS-1",),
        ("LS-2",),
        ("LS-3",),
    )
    assert "REQ-2" not in h.requirements


def test_a_requirement_over_an_open_scenario_lists_it_as_a_dependency(
    snap_open_and_not_applicable,
):
    h = build_handoff(snap_open_and_not_applicable, "closed_with_unknowns")
    assert h.requirements == ()
    assert [(i.id, i.kind) for i in h.ineligible] == [
        ("REQ-1", "requirement"),
        ("REQ-2", "requirement"),
    ]
    for item in h.ineligible:
        assert item.ineligible_dependencies == ("LS-2",)
        assert (item.conflicts, item.stale_questions, item.open_questions) == (
            (),
            (),
            (),
        )


def test_a_requirement_is_offered_when_every_scenario_it_covers_is_offered(
    snap_open_and_not_applicable,
):
    snap = with_added(snap_open_and_not_applicable, requirement("REQ-3", "LS-1"))
    h = build_handoff(snap, "closed_with_unknowns")
    assert h.requirements == ("REQ-3",)
    assert "REQ-3" not in ineligible_by_id(h)


def test_every_requirement_of_the_complete_fixture_is_offered(complete_snapshot):
    h = build_handoff(complete_snapshot, "closed_with_unknowns")
    assert h.requirements == ("REQ-1", "REQ-2")
    assert h.ineligible == ()


def test_a_requirement_with_a_missing_scenario_is_withheld(complete_snapshot):
    snap = with_added(complete_snapshot, requirement("REQ-3", "LS-1", "LS-9"))
    h = build_handoff(snap, "closed")
    assert "REQ-3" not in h.requirements
    assert ineligible_by_id(h)["REQ-3"].ineligible_dependencies == ("LS-9",)


def test_a_requirement_that_covers_nothing_is_offered(complete_snapshot):
    snap = with_added(complete_snapshot, requirement("REQ-3"))
    assert "REQ-3" in build_handoff(snap, "closed").requirements


def test_an_unavailable_scenario_beats_its_status(snap_open_and_not_applicable):
    snap = make_unavailable(snap_open_and_not_applicable, "FAC-3")
    snap = make_unavailable(snap, "FAC-4")
    h = build_handoff(snap, "incomplete")
    assert (offered(h), h.open, h.not_applicable) == (("LS-1",), (), ())
    assert [i.id for i in h.ineligible if i.kind == "loss_scenario"] == ["LS-2", "LS-3"]


def test_a_refined_scenario_that_is_unavailable_is_withheld(complete_snapshot):
    snap = make_unavailable(complete_snapshot, "FAC-2")
    h = build_handoff(snap, "incomplete")
    assert offered(h) == ("LS-2", "LS-3")
    assert ineligible_by_id(h)["LS-1"].ineligible_dependencies == ("FAC-2",)


def test_unavailable_observability_blocks_requirement(snap_obs_from_stale_answer):
    h = build_handoff(snap_obs_from_stale_answer, "incomplete")
    assert "REQ-1" in {i.id for i in h.ineligible}


def test_the_withheld_requirement_names_its_observability_and_stale_question(
    snap_obs_from_stale_answer,
):
    h = build_handoff(snap_obs_from_stale_answer, "incomplete")
    assert h.requirements == ("REQ-2",)
    assert offered(h) == ("LS-1", "LS-2", "LS-3")
    assert ineligible_by_id(h)["REQ-1"] == Ineligible(
        id="REQ-1",
        kind="requirement",
        conflicts=(),
        stale_questions=("assess_requirement_observability|REQ-1|requirements",),
        open_questions=(),
        ineligible_dependencies=("OBS-1",),
    )


def test_an_available_requirement_with_an_unavailable_assessment_is_withheld(
    complete_snapshot,
):
    item = requirement_ineligibility(
        complete_snapshot, "REQ-1", frozenset({"LS-1", "LS-2"}), frozenset({"OBS-1"})
    )
    assert item is not None and item.ineligible_dependencies == ("OBS-1",)


def test_handoff_status_values():
    assert handoff_status("closed", 0, "adequate") == "complete"
    assert handoff_status("incomplete", 0, "adequate") == "blocked"
    assert handoff_status("incomplete", 2, "adequate") == "partial"


@pytest.mark.parametrize(
    "adequacy", ["no_system_under_test", "no_actions_under_test", "no_scenarios"]
)
@pytest.mark.parametrize("run", ["closed", "closed_with_unknowns", "incomplete"])
def test_an_inadequate_run_is_always_blocked(run, adequacy):
    assert handoff_status(run, 4, adequacy) == "blocked"


@pytest.mark.parametrize(
    "run,offered,expected",
    [
        ("closed", 0, "complete"),
        ("closed", 3, "complete"),
        ("closed_with_unknowns", 0, "complete"),
        ("closed_with_unknowns", 5, "complete"),
        ("incomplete", 0, "blocked"),
        ("incomplete", 1, "partial"),
        ("incomplete", 2, "partial"),
    ],
)
def test_handoff_status_for_every_run_status(run, offered, expected):
    assert handoff_status(run, offered, "adequate") == expected


def test_the_handoff_status_counts_the_offered_scenarios(complete_snapshot):
    snap = make_unavailable(complete_snapshot, "FAC-2")
    h = build_handoff(snap, "incomplete")
    assert h.status == "partial" and len(offered(h)) == 2
    assert build_handoff(snap, "closed").status == "complete"
    none_left = make_unavailable(make_unavailable(snap, "FAC-3"), "FAC-4")
    assert build_handoff(none_left, "incomplete").status == "blocked"


def test_a_snapshot_without_scenarios_hands_off_nothing(payments_input):
    snap = Snapshot(input=payments_input)
    assert build_handoff(snap, "closed") == Handoff(
        status="blocked",
        agent_testable_scenarios=(),
        downstream_fault_scenarios=(),
        bypass_scenarios=(),
        open=(),
        not_applicable=(),
        requirements=(),
        scenario_facts=(),
        ineligible=(),
    )
    assert build_handoff(snap, "incomplete").status == "blocked"


def test_handoff_tuples_come_sorted_by_id(complete_snapshot):
    snap = complete_snapshot.model_copy(
        update={
            "loss_scenarios": tuple(reversed(complete_snapshot.loss_scenarios)),
            "requirements": tuple(reversed(complete_snapshot.requirements)),
        }
    )
    h = build_handoff(snap, "closed")
    assert offered(h) == ("LS-1", "LS-2", "LS-3")
    assert h.requirements == ("REQ-1", "REQ-2")
    assert [f.loss_scenario for f in h.scenario_facts] == ["LS-1", "LS-2", "LS-3"]
    broken = make_unavailable(make_unavailable(snap, "FAC-2"), "FAC-4")
    withheld = build_handoff(broken, "incomplete").ineligible
    assert [i.id for i in withheld] == ["LS-1", "LS-3", "REQ-1", "REQ-2"]


def test_open_and_not_applicable_ids_come_sorted(complete_snapshot):
    snap = revised(complete_snapshot, "LS-1", status="open")
    snap = revised(snap, "LS-2", status="open")
    snap = revised(snap, "LS-3", status="not_applicable")
    reordered = snap.model_copy(
        update={"loss_scenarios": tuple(reversed(snap.loss_scenarios))}
    )
    h = build_handoff(reordered, "closed")
    assert (offered(h), h.open, h.not_applicable) == (
        (),
        ("LS-1", "LS-2"),
        ("LS-3",),
    )


# Splitting scenarios and withholding items.


def test_split_scenarios_sorts_each_group(snap_open_and_not_applicable):
    snap = snap_open_and_not_applicable
    reordered = snap.model_copy(
        update={"loss_scenarios": tuple(reversed(snap.loss_scenarios))}
    )
    split = split_scenarios(reordered, frozenset())
    assert split == ScenarioSplit(
        agent_testable=("LS-1",),
        downstream_fault=(),
        bypass=(),
        open=("LS-2",),
        not_applicable=("LS-3",),
        ineligible=(),
    )


def test_split_scenarios_withholds_what_the_unavailable_set_reaches(complete_snapshot):
    split = split_scenarios(complete_snapshot, frozenset({"FAC-4"}))
    assert offered_split(split) == ("LS-1", "LS-2")
    assert [i.id for i in split.ineligible] == ["LS-3"]


def test_scenario_ineligibility_is_none_for_a_free_scenario(complete_snapshot):
    assert scenario_ineligibility(complete_snapshot, "LS-1", frozenset()) is None
    assert (
        scenario_ineligibility(complete_snapshot, "LS-1", frozenset({"FAC-4"})) is None
    )


def test_scenario_ineligibility_follows_the_unavailable_set_it_is_given(
    complete_snapshot,
):
    direct = scenario_ineligibility(complete_snapshot, "LS-1", frozenset({"FAC-1"}))
    assert direct == Ineligible(
        id="LS-1",
        kind="loss_scenario",
        conflicts=(),
        stale_questions=(),
        open_questions=(),
        ineligible_dependencies=("FAC-1",),
    )
    far = scenario_ineligibility(complete_snapshot, "LS-1", frozenset({"X-1"}))
    assert far is not None and far.ineligible_dependencies == ()
    itself = scenario_ineligibility(complete_snapshot, "LS-1", frozenset({"LS-1"}))
    assert itself is not None and itself.ineligible_dependencies == ()


def test_requirement_ineligibility_lists_the_scenarios_not_offered(complete_snapshot):
    both = frozenset({"LS-1", "LS-2"})
    assert (
        requirement_ineligibility(complete_snapshot, "REQ-1", both, frozenset()) is None
    )
    one = requirement_ineligibility(
        complete_snapshot, "REQ-1", frozenset({"LS-1"}), frozenset()
    )
    assert one == Ineligible(
        id="REQ-1",
        kind="requirement",
        conflicts=(),
        stale_questions=(),
        open_questions=(),
        ineligible_dependencies=("LS-2",),
    )
    none = requirement_ineligibility(
        complete_snapshot, "REQ-1", frozenset(), frozenset()
    )
    assert none is not None and none.ineligible_dependencies == ("LS-1", "LS-2")


def test_requirement_ineligibility_merges_both_kinds_of_dependency(complete_snapshot):
    item = requirement_ineligibility(
        complete_snapshot, "REQ-1", frozenset({"LS-1"}), frozenset({"OBS-1"})
    )
    assert item is not None and item.ineligible_dependencies == ("LS-2", "OBS-1")


# What the withheld item reports.


def test_the_withheld_scenario_reports_the_open_conflict(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    item = scenario_ineligibility(snap, "LS-3", unavailable_ids(snap))
    assert item == Ineligible(
        id="LS-3",
        kind="loss_scenario",
        conflicts=("CCF-1",),
        stale_questions=(),
        open_questions=(),
        ineligible_dependencies=("FAC-4",),
    )


def test_a_resolved_conflict_withholds_nothing(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    snap = with_added(snap, resolution(snap, "keep", keep=["CL-1"]))
    assert "LS-3" not in unavailable_ids(snap)
    h = build_handoff(snap, "incomplete")
    assert h.ineligible == ()
    assert offered(h) == ("LS-1", "LS-2", "LS-3")


def withheld_scenario(snap: Snapshot, ls_id: str = "LS-3") -> Ineligible:
    item = scenario_ineligibility(snap, ls_id, unavailable_ids(snap))
    assert item is not None
    return item


def withheld_requirement(snap: Snapshot, req_id: str) -> Ineligible:
    offered = frozenset(item.id for item in snap.loss_scenarios)
    item = requirement_ineligibility(snap, req_id, offered, unavailable_ids(snap))
    assert item is not None
    return item


def test_questions_split_by_status(snap_factor_in_conflict_without_provenance):
    snap = snap_factor_in_conflict_without_provenance
    rows = [
        question_row(
            key("a_stale", "FAC-4"), deps_v(1), status="stale", subjects=("FAC-4",)
        ),
        question_row(
            key("b_open", "LS-3"), deps_v(1), status="open", subjects=("LS-3",)
        ),
        question_row(
            key("c_scheduled", "IF-1"),
            deps_v(1),
            status="scheduled",
            subjects=("IF-1",),
        ),
        question_row(
            key("d_deferred", "SD-3"), deps_v(1), status="deferred", subjects=("SD-3",)
        ),
        question_row(
            key("e_blocked", "CL-1"),
            deps_v(1),
            status="blocked_conflict",
            subjects=("CL-1",),
        ),
    ]
    item = withheld_scenario(with_questions(snap, *snap.questions, *rows))
    assert item.stale_questions == ("a_stale|FAC-4|claims",)
    assert item.open_questions == (
        "b_open|LS-3|claims",
        "c_scheduled|IF-1|claims",
        "d_deferred|SD-3|claims",
        "e_blocked|CL-1|claims",
    )


@pytest.mark.parametrize(
    "status", ["answered", "not_applicable", "unknown", "not_assessable"]
)
def test_a_finished_question_is_not_reported(
    snap_factor_in_conflict_without_provenance, status
):
    snap = snap_factor_in_conflict_without_provenance
    row = question_row(
        key("done", "LS-3"), deps_v(1), status=status, subjects=("LS-3",)
    )
    item = withheld_scenario(with_questions(snap, *snap.questions, row))
    assert (item.stale_questions, item.open_questions) == ((), ())


def test_a_question_outside_the_closure_is_not_reported(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    rows = [
        question_row(
            key("elsewhere", "LS-1"), deps_v(1), status="open", subjects=("LS-1",)
        ),
        question_row(key("nowhere", "X"), deps_v(1), status="stale", subjects=()),
    ]
    item = withheld_scenario(with_questions(snap, *snap.questions, *rows))
    assert (item.stale_questions, item.open_questions) == ((), ())


def test_questions_come_sorted(snap_factor_in_conflict_without_provenance):
    snap = snap_factor_in_conflict_without_provenance
    rows = [
        question_row(
            key("z_open", "LS-3"), deps_v(1), status="open", subjects=("LS-3",)
        ),
        question_row(
            key("a_open", "LS-3"), deps_v(1), status="open", subjects=("LS-3",)
        ),
        question_row(
            key("z_stale", "LS-3"), deps_v(1), status="stale", subjects=("LS-3",)
        ),
        question_row(
            key("a_stale", "LS-3"), deps_v(1), status="stale", subjects=("LS-3",)
        ),
    ]
    item = withheld_scenario(with_questions(snap, *snap.questions, *rows))
    assert item.open_questions == ("a_open|LS-3|claims", "z_open|LS-3|claims")
    assert item.stale_questions == ("a_stale|LS-3|claims", "z_stale|LS-3|claims")


def test_a_question_is_found_through_its_answer(snap_obs_from_stale_answer):
    snap = question_changed(
        snap_obs_from_stale_answer, OBSERVABILITY_KEY, subjects=("SCO-1",)
    )
    item = withheld_requirement(snap, "REQ-1")
    assert item.stale_questions == (OBSERVABILITY_KEY.text(),)


def test_a_question_without_an_answer_is_found_through_its_subject_only(
    snap_obs_from_stale_answer,
):
    snap = question_changed(
        snap_obs_from_stale_answer,
        OBSERVABILITY_KEY,
        subjects=("SCO-1",),
        answer=None,
    )
    assert withheld_requirement(snap, "REQ-1").stale_questions == ()
    own = question_changed(snap_obs_from_stale_answer, OBSERVABILITY_KEY, answer=None)
    assert withheld_requirement(own, "REQ-1").stale_questions == (
        OBSERVABILITY_KEY.text(),
    )


def test_an_answer_and_a_subject_in_the_closure_report_a_question_once(
    snap_obs_from_stale_answer,
):
    item = withheld_requirement(snap_obs_from_stale_answer, "REQ-1")
    assert item.stale_questions == (OBSERVABILITY_KEY.text(),)


# The closure.


def test_closure_runs_through_references_claims_and_conflicts(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    reached = closure(snap, "LS-3")
    assert {"LS-3", "FAC-4", "IF-1", "CL-1", "CL-2", "CCF-1", "SD-3", "V-1"} <= reached
    assert not {"LS-1", "LS-2", "REQ-2", "FAC-1"} & reached


def test_closure_runs_through_observability_and_back(complete_snapshot):
    reached = closure(complete_snapshot, "REQ-1")
    assert {"REQ-1", "OBS-1", "LS-1", "LS-2", "FAC-1"} <= reached
    assert not {"REQ-2", "OBS-2", "LS-3"} & reached


def test_closure_runs_through_provenance(snap_answered_twice):
    assert closure(snap_answered_twice, "CL-1") == {"CL-1", "ANS-1", "BU-1"}
    assert closure(snap_answered_twice, "CL-2") == {"CL-2", "ANS-2", "BU-1"}
    assert "ANS-2" not in closure(snap_answered_twice, "CL-1")


def test_closure_holds_the_item_and_stops_at_a_leaf(complete_snapshot):
    assert closure(complete_snapshot, "SCO-1") == {"SCO-1"}
    assert closure(complete_snapshot, "no-such-item") == {"no-such-item"}


def test_closure_counts_the_item_toward_the_bound(payments_input):
    snap = Snapshot(input=payments_input)
    assert closure(snap, "X-1") == {"X-1"}


def test_closure_does_not_run_from_a_target_to_what_depends_on_it(complete_snapshot):
    reached = closure(complete_snapshot, "FAC-4")
    assert "LS-3" not in reached and "IF-1" in reached


def test_closure_crosses_a_chain_as_long_as_the_graph(
    snap_factor_in_conflict_without_provenance,
):
    snap = snap_factor_in_conflict_without_provenance
    previous = "IF-1"
    for n in range(1, 41):
        item = f"SC-{n}a"
        snap = with_added(
            snap,
            SystemConstraint(
                id=item,
                vulnerabilities=(),
                form="prevent",
                statement="A link in the chain.",
                derived_from=(ref("record", previous, 0),),
            ),
        )
        previous = item
    assert "CCF-1" in closure(snap, previous)
    assert "SC-1a" in closure(snap, previous)


def test_an_open_conflict_blocks_exactly_the_work_that_depends_on_it():
    p = payments_partial().snapshot
    c = payments_complete().snapshot
    claims = {claim_id for claim_id, _ in get(p, "CCF-1").claims}
    for item in unavailable_ids(p) - unavailable_ids(c):
        assert item in claims or item == "CCF-1" or "CCF-1" in closure(p, item), item
    gone = unavailable_ids(p)
    for record in all_records(p):
        assert ("CCF-1" in closure(p, record.id)) == (record.id in gone), record.id


def test_a_loss_scenario_is_ineligible_exactly_when_its_closure_meets_the_unavailable():
    p = payments_partial().snapshot
    gone = unavailable_ids(p)
    h = build_handoff(p, "incomplete")
    withheld = {i.id for i in h.ineligible}
    for scenario in p.loss_scenarios:
        meets = bool((closure(p, scenario.id) | {scenario.id}) & gone)
        assert (scenario.id in withheld) == meets, scenario.id
    assert withheld >= {"LS-3"} and not withheld & {"LS-1", "LS-2"}
    for req_id in h.requirements:
        assert set(get(p, req_id).loss_scenarios) <= set(offered(h))


def test_the_status_of_the_partial_handoff_follows_what_it_offers():
    p = payments_partial().snapshot
    assert build_handoff(p, "incomplete").status == "partial"
    assert build_handoff(p, "closed").status == "complete"


# Scenario facts.


def test_scenario_facts_of_the_adversarial_scenario(complete_snapshot):
    assert scenario_facts(complete_snapshot, "LS-1") == ScenarioFacts(
        loss_scenario="LS-1",
        seeds=(
            SeedFact(
                seed="SD-2",
                uca="UCA-1",
                uca_type="provided",
                uca_occurs=True,
                causal_category="inadequate_information",
            ),
        ),
        origins=frozenset({"adversarial", "agent_flaw"}),
        adversarial=True,
        placeholders=(FLOWS, PATH),
        tested_risks=(),
        fingerprints=(
            Fingerprint(
                action_label="pay_invoice",
                uca_type="provided",
                causal_category="inadequate_information",
                locus_kind="Entity",
                origin="agent_flaw",
            ),
            Fingerprint(
                action_label="pay_invoice",
                uca_type="provided",
                causal_category="inadequate_information",
                locus_kind="InformationFlow",
                origin="adversarial",
            ),
        ),
    )


def test_scenario_facts_of_the_environment_scenario(complete_snapshot):
    facts = scenario_facts(complete_snapshot, "LS-3")
    assert facts.seeds == (
        SeedFact(
            seed="SD-3",
            uca="UCA-1",
            uca_type="provided",
            uca_occurs=False,
            causal_category="control_path",
        ),
    )
    assert facts.origins == {"environment"} and facts.adversarial is False


def test_scenario_facts_read_every_factor_including_the_alternatives(complete_snapshot):
    snap = revised(
        complete_snapshot,
        "LS-3",
        requires=("FAC-3",),
        alternatives=(("FAC-1",), ("FAC-4", "FAC-2")),
    )
    facts = scenario_facts(snap, "LS-3")
    assert facts.origins == {"adversarial", "agent_flaw", "environment"}
    assert facts.adversarial is True


def test_scenario_facts_count_alternatives_alone(complete_snapshot):
    snap = revised(complete_snapshot, "LS-2", requires=(), alternatives=(("FAC-1",),))
    facts = scenario_facts(snap, "LS-2")
    assert facts.origins == {"adversarial"} and facts.adversarial is True


def test_scenario_facts_list_each_seed_in_id_order(complete_snapshot):
    snap = revised(complete_snapshot, "LS-3", seeds=("SD-3", "SD-1", "SD-2"))
    facts = scenario_facts(snap, "LS-3")
    assert [seed.seed for seed in facts.seeds] == ["SD-1", "SD-2", "SD-3"]
    assert [seed.causal_category for seed in facts.seeds] == [
        "controller_decision",
        "inadequate_information",
        "control_path",
    ]
    assert [seed.uca_occurs for seed in facts.seeds] == [True, True, False]


def test_scenario_facts_name_only_the_placeholders_a_seed_holds(complete_snapshot):
    flows_known = revised(complete_snapshot, "SD-1", flows=("IF-1",))
    assert scenario_facts(flows_known, "LS-2").placeholders == (PATH,)
    path_known = revised(complete_snapshot, "SD-1", path=("E-2",))
    assert scenario_facts(path_known, "LS-2").placeholders == (FLOWS,)
    both_known = revised(flows_known, "SD-1", path=("E-2",))
    assert scenario_facts(both_known, "LS-2").placeholders == ()


def test_scenario_facts_sort_and_merge_the_placeholders_of_every_seed(
    complete_snapshot,
):
    snap = revised(
        complete_snapshot,
        "SD-1",
        flows=Placeholder(missing="zz flows"),
        path=Placeholder(missing="aa path"),
    )
    snap = revised(snap, "LS-2", seeds=("SD-1", "SD-2"))
    facts = scenario_facts(snap, "LS-2")
    assert facts.placeholders == ("aa path", FLOWS, PATH, "zz flows")


def test_scenario_facts_state_a_shared_placeholder_once(complete_snapshot):
    snap = revised(complete_snapshot, "LS-2", seeds=("SD-1", "SD-2", "SD-3"))
    assert scenario_facts(snap, "LS-2").placeholders == (FLOWS, PATH)


def test_scenario_facts_skip_ids_the_snapshot_lacks_or_types_differently(
    complete_snapshot,
):
    snap = revised(
        complete_snapshot,
        "LS-1",
        seeds=("SD-2", "SD-99", "L-1"),
        requires=("FAC-1", "FAC-99", "V-1"),
    )
    facts = scenario_facts(snap, "LS-1")
    assert [seed.seed for seed in facts.seeds] == ["SD-2"]
    assert facts.origins == {"adversarial"}


# The published fixtures.


@pytest.mark.parametrize("builder", BUILDERS)
def test_the_handoff_matches_the_published_fixture(builder):
    bundle = builder()
    assert build_handoff(bundle.snapshot, bundle.run.status) == bundle.handoff


@pytest.mark.parametrize("builder", BUILDERS)
def test_two_recomputations_dump_equal(builder):
    bundle = builder()
    first = build_handoff(bundle.snapshot, bundle.run.status)
    second = build_handoff(bundle.snapshot, bundle.run.status)
    assert first.model_dump_json() == second.model_dump_json()


@pytest.mark.parametrize("builder", BUILDERS)
def test_every_handoff_tuple_is_sorted_and_counted(builder):
    bundle = builder()
    h = build_handoff(bundle.snapshot, bundle.run.status)
    for ids in (offered(h), h.open, h.not_applicable, h.requirements):
        assert list(ids) == sorted(ids)
    assert [i.id for i in h.ineligible] == sorted(i.id for i in h.ineligible)
    assert [f.loss_scenario for f in h.scenario_facts] == list(offered(h))
    assert len(h.scenario_facts) == len(offered(h))
    assert h.status == handoff_status(
        bundle.run.status, len(offered(h)), bundle.run.adequacy
    )


def test_the_partial_fixture_withholds_the_branch_that_reads_the_conflict():
    bundle = payments_partial()
    h = build_handoff(bundle.snapshot, "incomplete")
    assert h.status == "partial"
    assert {i.id for i in h.ineligible} == {"LS-3", "REQ-2", "REQ-3"}
    assert "CCF-1" in ineligible_by_id(h)["LS-3"].conflicts
    assert (offered(h), h.requirements) == (("LS-1", "LS-2"), ("REQ-1",))


def test_the_blocked_fixture_offers_nothing():
    bundle = payments_blocked()
    h = build_handoff(bundle.snapshot, "incomplete")
    assert h.status == "blocked"
    assert (offered(h), h.requirements, h.scenario_facts) == ((), (), ())
    assert [i.id for i in h.ineligible] == [
        "LS-1",
        "LS-2",
        "LS-3",
        "REQ-1",
        "REQ-2",
        "REQ-3",
    ]


# Fingerprints and tested risks.


@pytest.mark.parametrize(
    ("label", "key"),
    [
        ("Pay Invoice", "pay invoice"),
        ("  pay,   invoice! ", "pay invoice"),
        ("pay-invoice", "pay invoice"),
        ("Pay_Invoice", "pay_invoice"),
    ],
)
def test_a_label_key_ignores_case_punctuation_and_spacing(label, key):
    assert label_key(label) == key


def test_a_fingerprint_names_the_structure_and_no_id_of_the_run(complete_snapshot):
    factor = next(f for f in complete_snapshot.causal_factors if f.id == "FAC-4")
    assert fingerprint(complete_snapshot, factor) == Fingerprint(
        action_label="pay_invoice",
        uca_type="provided",
        causal_category="control_path",
        locus_kind="InformationFlow",
        origin="environment",
    )


def test_fingerprints_are_distinct_and_sorted(complete_snapshot):
    factors = complete_snapshot.causal_factors
    found = fingerprints(complete_snapshot, (*factors, *factors))
    assert len(found) == len(set(found)) == 4
    keys = [tuple(p.model_dump().values()) for p in found]
    assert keys == sorted(keys)


def test_the_tested_risks_of_a_scenario_are_those_a_factor_of_it_tests(
    complete_snapshot,
):
    def attribution(n, factor, verdict):
        return RiskAttribution(
            id=f"RAT-{n}",
            factor=factor,
            risk="R1" if n < 3 else "R2",
            verdict=verdict,
            mechanism="no_adversary",
            rationale="The factor leads to that loss.",
            evidence=(),
        )

    snap = with_added(
        complete_snapshot,
        attribution(1, "FAC-1", "tests"),
        attribution(2, "FAC-3", "tests"),
        attribution(3, "FAC-2", "motivated_only"),
    )
    assert scenario_facts(snap, "LS-1").tested_risks == ("R1",)
    assert scenario_facts(snap, "LS-3").tested_risks == ()
    both = risks_tested(snap, snap.causal_factors)
    assert both == ("R1",)
