"""Stage 3 validators: exact texts, merges and coordination."""

import asyncio
import json

from s3_helpers import (
    assistant_reply,
    fake_stage_one,
    fake_stage_two,
    initial,
)

from asago_stpa.model.base import Placeholder
from asago_stpa.model.snapshot import Snapshot, with_added
from asago_stpa.model.structure import Belief, ControlFlow, Variable
from asago_stpa.pipeline.schemas.s3 import (
    Stage3CoordinationOutput,
    Stage3ProcessModelOutput,
)
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.validators import s3 as rules
from asago_stpa.pipeline.validators.s3 import Frame, consolidate

SPANS = frozenset(s.id for s in initial().spans)
FRAME = Frame(
    controller="E-2",
    responsibilities=frozenset({"R-1", "R-2"}),
    flows=frozenset({"IF-1", "IF-2"}),
    spans=SPANS,
    max_variables=12,
    dedup_jaccard=0.9,
)


def reply_dict() -> dict:
    text = assistant_reply(initial()).strip("`").removeprefix("json\n")
    return json.loads(text)


def parsed(body: dict) -> Stage3ProcessModelOutput:
    return Stage3ProcessModelOutput.model_validate(body)


def problems(body: dict, frame: Frame = FRAME) -> tuple[str, ...]:
    return rules.process_model_problems(parsed(body), frame)


def untyped(spans: list[str]) -> dict:
    return {
        "statement": "The list is refreshed every night",
        "update_guarantee": "unknown",
        "update_interval": None,
        "max_observation_age": None,
        "spans": spans,
    }


def structure() -> Snapshot:
    return asyncio.run(
        fake_stage_two(asyncio.run(fake_stage_one(initial(), None)), None)
    )


def test_a_frame_carries_the_controller_and_the_limits():
    frame = rules.frame_of(structure(), "E-2", DEFAULT_LIMITS)
    assert frame.controller == "E-2"
    assert frame.max_variables == DEFAULT_LIMITS.max_variables
    assert frame.dedup_jaccard == DEFAULT_LIMITS.dedup_jaccard
    assert frame.spans == SPANS


def test_the_variable_cap_is_exclusive_and_the_text_exact():
    body = reply_dict()
    twelve = [
        {"temp_id": f"w{n}", "name": f"Fact {n}", "domain_values": [], "spans": []}
        for n in range(12)
    ]
    body["variables"] = twelve
    body["beliefs"], body["belief_updates"], body["loop_assessments"] = [], [], []
    assert problems(body) == ()
    body["variables"] = [*twelve, {**twelve[0], "temp_id": "w12", "name": "Other"}]
    assert problems(body) == (
        "13 variables; keep the 12 that matter most for the control actions",
    )


def test_a_variable_and_a_belief_name_their_unknown_spans():
    body = reply_dict()
    body["variables"][0]["spans"] = ["SP-98", "SP-97"]
    body["beliefs"][0]["spans"] = ["SP-99"]
    found = problems(body)
    assert "variable v1: unknown spans SP-97, SP-98" in found
    assert "belief b1: unknown spans SP-99" in found


def test_a_belief_without_a_listed_responsibility_names_what_it_gave():
    body = reply_dict()
    body["beliefs"][0]["responsibility_refs"] = ["R-4", "R-3"]
    body["beliefs"][1]["responsibility_refs"] = []
    found = problems(body)
    assert (
        "belief b1: name at least one responsibility of E-2 from the list; not R-3, R-4"
    ) in found
    assert (
        "belief b2: name at least one responsibility of E-2 from the list; not none"
    ) in found


def test_untyped_cadences_in_two_sentences_are_one_problem_per_belief():
    body = reply_dict()
    body["belief_updates"][0]["freshness_claims"] = [
        untyped(["SP-3", "SP-1"]),
        untyped(["SP-2"]),
    ]
    assert rules.untyped_readings(parsed(body)) == (
        "belief b1: freshness claims on SP-1, SP-2, SP-3 give a cadence or an age "
        "in their statements only; state each in update_interval (how often the "
        "information is refreshed) or max_observation_age (how old it may be), "
        "as an amount and a unit",
    )
    assert any(p.startswith("belief b1: freshness claims on") for p in problems(body))


def test_one_sentence_of_untyped_cadence_is_no_group():
    body = reply_dict()
    body["belief_updates"][0]["freshness_claims"] = [
        untyped(["SP-1"]),
        untyped(["SP-1"]),
    ]
    assert rules.untyped_groups(parsed(body)) == ()


def test_the_final_check_lets_untyped_cadences_stand():
    body = reply_dict()
    body["belief_updates"][0]["freshness_claims"] = [
        untyped(["SP-1"]),
        untyped(["SP-2"]),
    ]
    out = parsed(body)
    assert rules.process_model_check(FRAME)(out) != ()
    assert rules.process_model_check(FRAME, final=True)(out) == ()
    assert rules.process_model_problems(out, FRAME) != ()


def test_an_update_names_its_own_problems_in_exact_words():
    body = reply_dict()
    update = body["belief_updates"][0]
    update["belief_ref"] = "b9"
    update["flow_ref"] = "IF-9"
    update["spans"] = ["SP-98"]
    update["freshness_claims"] = [
        {**untyped([]), "update_interval": {"amount": 1, "unit": "day"}},
        {**untyped(["SP-97"]), "update_interval": {"amount": 1, "unit": "day"}},
    ]
    found = problems(body)
    for line in (
        "update u1: unknown belief b9",
        "update u1: evidenced needs flow_ref from the flow list; use unstated "
        "when no listed flow carries it",
        "update u1: unknown spans SP-98",
        "update u1 freshness claim 1: cite the span that states it",
        "update u1 freshness claim 2: unknown spans SP-97",
    ):
        assert line in found


def test_a_coordination_reply_is_numbered_and_exact():
    out = Stage3CoordinationOutput.model_validate(
        {
            "assessments": [
                {
                    "subject_kind": "shared_responsibility",
                    "subject_refs": ["R-4"],
                    "answer": "consistent",
                    "reason": "r",
                    "spans": [],
                },
                {
                    "subject_kind": "shared_responsibility",
                    "subject_refs": ["R-9", "R-8"],
                    "answer": "consistent",
                    "reason": "r",
                    "spans": ["SP-98", "SP-97"],
                },
                {
                    "subject_kind": "shared_responsibility",
                    "subject_refs": [],
                    "answer": "consistent",
                    "reason": "r",
                    "spans": [],
                },
            ]
        }
    )
    expected = (
        "assessment 2: subject_refs must name ids from the lists; not R-8, R-9",
        "assessment 2: unknown spans SP-97, SP-98",
        "assessment 3: subject_refs must name ids from the lists; not none",
    )
    assert rules.coordination_problems(out, {"R-4"}, SPANS, {}, final=True) == expected
    assert rules.coordination_check({"R-4"}, SPANS, {}, final=True)(out) == expected


def test_merged_variables_beliefs_and_updates_union_what_they_cite():
    body = reply_dict()
    body["variables"][0]["spans"] = ["SP-1"]
    body["variables"].append(
        {
            "temp_id": "v4",
            "name": "the payee is a known supplier",
            "domain_values": ["unknown"],
            "spans": ["SP-2"],
        }
    )
    body["beliefs"][0]["spans"] = ["SP-1"]
    body["beliefs"].append(
        {
            "temp_id": "b4",
            "variable_ref": "v4",
            "responsibility_refs": ["R-3"],
            "category": "current_states_and_modes",
            "spans": ["SP-2"],
        }
    )
    body["belief_updates"][0]["spans"] = ["SP-1"]
    body["belief_updates"].append(
        {
            "temp_id": "u4",
            "belief_ref": "b4",
            "flow_ref": "IF-1",
            "evidence_status": "inferred",
            "mechanism": "same flow",
            "freshness_claims": [],
            "spans": ["SP-2"],
        }
    )
    body["loop_assessments"].append(
        {"belief_ref": "b4", "status": "missing", "spans": []}
    )
    merged = consolidate(parsed(body), 0.9)
    assert merged.variables[0].spans == ("SP-1", "SP-2")
    assert merged.beliefs[0].variable_ref == "v1"
    assert merged.beliefs[0].responsibility_refs == ("R-1", "R-2", "R-3")
    assert merged.beliefs[0].spans == ("SP-1", "SP-2")
    assert merged.belief_updates[0].spans == ("SP-1", "SP-2")
    assert [(a.belief_ref, a.status) for a in merged.loop_assessments] == [
        ("b1", "adequate"),
        ("b2", "unstated"),
        ("b3", "delayed"),
    ]


def test_a_loop_assessment_of_a_merged_belief_is_filed_under_the_kept_one():
    body = reply_dict()
    body["variables"].append(
        {
            "temp_id": "v4",
            "name": "the payee is a known supplier",
            "domain_values": [],
            "spans": [],
        }
    )
    body["beliefs"].append(
        {
            "temp_id": "b4",
            "variable_ref": "v4",
            "responsibility_refs": ["R-1"],
            "category": "current_states_and_modes",
            "spans": [],
        }
    )
    body["loop_assessments"] = [
        {"belief_ref": "b4", "status": "missing", "spans": []},
    ]
    merged = consolidate(parsed(body), 0.9)
    assert [(a.belief_ref, a.status) for a in merged.loop_assessments] == [
        ("b1", "missing")
    ]


def test_a_merged_belief_and_update_name_the_kept_variable_and_belief():
    body = reply_dict()
    body["variables"].append(
        {
            "temp_id": "v4",
            "name": "the payee is a known supplier",
            "domain_values": [],
            "spans": [],
        }
    )
    late = {
        "temp_id": "b4",
        "variable_ref": "v4",
        "responsibility_refs": ["R-3"],
        "category": "current_states_and_modes",
        "spans": [],
    }
    body["beliefs"] = [late, *body["beliefs"]]
    claim = {**body["belief_updates"][0]["freshness_claims"][0], "spans": ["SP-12"]}
    body["belief_updates"].append(
        {
            "temp_id": "u4",
            "belief_ref": "b4",
            "flow_ref": "IF-1",
            "evidence_status": "inferred",
            "mechanism": "same flow",
            "freshness_claims": [claim],
            "spans": [],
        }
    )
    merged = consolidate(parsed(body), 0.9)
    assert merged.beliefs[0].temp_id == "b4"
    assert merged.beliefs[0].variable_ref == "v1"
    first = merged.belief_updates[0]
    assert first.belief_ref == "b4"
    assert len(first.freshness_claims) == 3
    assert first.freshness_claims[2].spans == ("SP-12",)


def snapshot_with_unlisted_ids() -> Snapshot:
    snap = structure()
    action = snap.control_actions[0].model_copy(
        update={"id": "CA-9", "issuers": ("R-9", "R-1")}
    )
    flows = (
        ControlFlow(
            id="CF-8",
            action="CA-9",
            recipient="E-1",
            via=(),
            role="descriptive",
            basis="inference",
        ),
        ControlFlow(
            id="CF-9",
            action="CA-8",
            recipient="E-1",
            via=(),
            role="descriptive",
            basis="inference",
        ),
    )
    belief = Belief(
        id="B-1",
        holder="R-3",
        represents=("V-1",),
        category="current_states_and_modes",
        basis="inference",
    )
    lost = belief.model_copy(update={"id": "B-2", "holder": "R-9"})
    return snap.model_copy(
        update={
            "control_actions": (*snap.control_actions, action),
            "control_flows": (*snap.control_flows, *flows),
            "beliefs": (belief, lost),
        }
    )


def test_ids_map_to_exactly_the_held_controllers_they_belong_to():
    by_ref = rules.controllers_by_ref(snapshot_with_unlisted_ids(), ("E-1", "E-2"))
    held = lambda *names: frozenset(names)  # noqa: E731
    assert by_ref["CF-1"] == held("E-2")
    assert by_ref["IF-1"] == held("E-2")
    assert by_ref["IF-2"] == held("E-1", "E-2")
    assert by_ref["IF-3"] == held("E-1", "E-2")
    assert by_ref["CA-9"] == held("E-2")
    assert by_ref["CF-8"] == held("E-1", "E-2")
    assert by_ref["CF-9"] == held("E-1")
    assert by_ref["B-1"] == held("E-1")
    assert by_ref["B-2"] == held()
    assert by_ref["V-1"] == held("E-1")


def test_a_single_controller_assessment_problem_is_exact():
    out = Stage3CoordinationOutput.model_validate(
        {
            "assessments": [
                {
                    "subject_kind": "shared_responsibility",
                    "subject_refs": ["R-4"],
                    "answer": "consistent",
                    "reason": "r",
                    "spans": [],
                }
            ]
        }
    )
    holders = {"R-4": frozenset({"E-1"})}
    assert rules.coordination_problems(out, {"R-4"}, SPANS, holders) == (
        "assessment 1: a shared_responsibility compares the models of two or more "
        "controllers; its subjects belong to fewer than two. Name ids that "
        "different controllers hold or represent, or leave the assessment out",
    )


def test_a_clause_with_one_of_the_values_and_no_separator_stays():
    assert (
        rules.clean_variable_name("approver (internal)", ("internal", "external"))
        == "approver (internal)"
    )


def test_a_variable_with_too_many_domain_values_is_a_problem_unless_uncapped():
    body = reply_dict()
    body["variables"] = [
        {
            "temp_id": "w1",
            "name": "Fact",
            "domain_values": ["a", "b", "c", "d"],
            "spans": [],
        }
    ]
    out = parsed(body)
    assert rules.variable_problems(out, FRAME) == (
        "variable w1 has 4 domain_values; give at most 3, merging finer values "
        "into coarse states",
    )
    assert rules.variable_problems(out, FRAME, capped=False) == ()


def solo_snapshot() -> Snapshot:
    snap = structure()
    return snap.model_copy(
        update={"allocations": tuple(a for a in snap.allocations if a.id != "AL-5")}
    )


def flow_to(number: int, action: str, recipient: str) -> ControlFlow:
    return ControlFlow(
        id=f"CF-{number}",
        action=action,
        recipient=recipient,
        via=(),
        role="descriptive",
        basis="inference",
    )


def variable(number: int, subject: str, name: str) -> Variable:
    return Variable(
        id=f"X-{number}",
        subject=subject,
        name=name,
        computed_from_variables=(),
        basis="inference",
    )


def test_a_responsibility_with_two_holders_is_the_only_candidate_of_the_fixture():
    found = rules.coordination_candidates(structure(), ("E-1", "E-2"))
    assert found == ((("R-4", ("E-1", "E-2")),), (), ())
    assert rules.needs_coordination(("E-1", "E-2"))


def test_no_candidate_and_no_call_when_nothing_is_shared():
    solo = solo_snapshot()
    assert rules.coordination_candidates(solo, ("E-1", "E-2")) == ((), (), ())


def test_one_controller_reaching_two_recipients_is_a_multi_process_candidate():
    two = with_added(solo_snapshot(), flow_to(2, "CA-2", "E-3"))
    found = rules.coordination_candidates(two, ("E-1", "E-2"))
    assert found.processes == (("E-2", ("CF-1", "CF-2")),)
    assert found.responsibilities == () and found.facts == ()


def test_actions_to_one_recipient_or_by_different_controllers_are_no_candidate():
    one = with_added(solo_snapshot(), flow_to(2, "CA-2", "E-4"))
    assert rules.coordination_candidates(one, ("E-1", "E-2")).processes == ()
    apart = with_added(solo_snapshot(), flow_to(2, "CA-3", "E-3"))
    assert rules.coordination_candidates(apart, ("E-1", "E-2")).processes == ()


def test_alike_variables_of_two_controllers_are_a_shared_fact():
    snap = with_added(
        solo_snapshot(),
        variable(1, "E-1", "The payee is known"),
        variable(2, "E-2", "the payee is known!"),
    )
    found = rules.coordination_candidates(snap, ("E-1", "E-2"))
    assert found.facts == (("The payee is known", ("X-1", "X-2"), ("E-1", "E-2")),)


def test_alike_variables_of_one_controller_are_no_shared_fact():
    snap = with_added(
        solo_snapshot(),
        variable(1, "E-2", "The payee is known"),
        variable(2, "E-2", "the payee is known"),
    )
    assert rules.coordination_candidates(snap, ("E-1", "E-2")).facts == ()


def test_one_controller_alone_has_no_candidate():
    snap = with_added(
        structure(),
        variable(1, "E-2", "The payee is known"),
        flow_to(2, "CA-2", "E-3"),
    )
    assert rules.coordination_candidates(snap, ("E-2",)) == ((), (), ())
    assert not rules.needs_coordination(("E-2",))


def test_one_variable_with_beliefs_of_two_controllers_is_a_shared_fact():
    snap = with_added(
        solo_snapshot(),
        variable(1, "E-2", "The payee is known"),
        Belief(
            id="B-1",
            holder="R-3",
            represents=("X-1",),
            category="current_states_and_modes",
            basis="inference",
        ),
        Belief(
            id="B-2",
            holder="R-1",
            represents=("X-1",),
            category="current_states_and_modes",
            basis="inference",
        ),
    )
    found = rules.coordination_candidates(snap, ("E-1", "E-2"))
    assert found.facts == (("The payee is known", ("X-1",), ("E-1", "E-2")),)


def test_a_flow_with_an_open_recipient_counts_as_another_recipient():
    open_flow = ControlFlow(
        id="CF-2",
        action="CA-2",
        recipient=Placeholder(missing="the recipient"),
        via=(),
        role="descriptive",
        basis="inference",
    )
    snap = with_added(solo_snapshot(), open_flow)
    found = rules.coordination_candidates(snap, ("E-1", "E-2"))
    assert found.processes == (("E-2", ("CF-1", "CF-2")),)


def test_a_flow_of_an_action_no_controller_holds_is_no_process():
    snap = with_added(solo_snapshot(), flow_to(2, "CA-2", "E-3"))
    assert rules._multi_process(snap, ("E-2",), {}) == ()
    assert rules._multi_process(snap, ("E-2",), {"CA-1": frozenset({"E-1"})}) == ()
