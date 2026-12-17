import asyncio
import json
from pathlib import Path

import pytest
from s3_helpers import (
    assistant_reply,
    coordination_reply,
    fake_stage_one,
    fake_stage_two,
    initial,
    owner_reply,
)

from asago_stpa.model import structure as model_structure
from asago_stpa.model.snapshot import Snapshot, all_records, with_added
from asago_stpa.model.structure import Variable
from asago_stpa.pipeline.schemas.s3 import (
    Stage3CoordinationOutput,
    Stage3ProcessModelOutput,
)
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.validators.s3 import (
    Frame,
    clean_variable_name,
    collapsed,
    consolidate,
    controllers_by_ref,
    controllers_of,
    coordination_candidates,
    coordination_problems,
    demoted,
    needs_coordination,
    process_model_problems,
    self_conflicting,
    unbacked_updates,
    update_problems,
)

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


def problems(body: dict) -> tuple[str, ...]:
    return process_model_problems(parsed(body), FRAME)


def test_a_reply_shaped_like_a_model_reply_has_no_problems():
    assert problems(reply_dict()) == ()


def test_more_variables_than_the_cap_is_a_problem_to_correct():
    body = reply_dict()
    body["variables"] = [
        {"temp_id": f"w{n}", "name": f"Fact {n}", "domain_values": [], "spans": []}
        for n in range(13)
    ]
    body["beliefs"], body["belief_updates"], body["loop_assessments"] = [], [], []
    assert any("13 variables" in p for p in problems(body))


def test_a_repeated_temp_id_is_a_problem():
    body = reply_dict()
    body["variables"][1]["temp_id"] = "v1"
    assert "temp_id v1 is used twice" in problems(body)


def test_a_belief_needs_a_known_variable_and_a_responsibility_of_the_controller():
    body = reply_dict()
    body["beliefs"][0]["variable_ref"] = "v9"
    body["beliefs"][1]["responsibility_refs"] = ["R-3"]
    body["beliefs"][2]["responsibility_refs"] = []
    found = problems(body)
    assert "belief b1: unknown variable v9" in found
    assert sum("name at least one responsibility" in p for p in found) == 2


def test_a_flow_backed_update_needs_a_listed_flow_and_a_mechanism():
    body = reply_dict()
    body["belief_updates"][0]["flow_ref"] = "IF-9"
    body["belief_updates"][1]["mechanism"] = " "
    found = problems(body)
    assert any("update u1: evidenced needs flow_ref" in p for p in found)
    assert "update u2: describe the mechanism" in found


def test_an_unstated_update_needs_no_flow():
    assert problems(reply_dict()) == ()


def test_a_freshness_claim_must_cite_a_known_span():
    body = reply_dict()
    body["belief_updates"][0]["freshness_claims"][0]["spans"] = []
    body["belief_updates"][0]["freshness_claims"][1]["spans"] = ["SP-99"]
    found = problems(body)
    assert "update u1 freshness claim 1: cite the span that states it" in found
    assert "update u1 freshness claim 2: unknown spans SP-99" in found


def test_a_loop_assessment_names_a_known_belief():
    body = reply_dict()
    body["loop_assessments"][0]["belief_ref"] = "b9"
    assert "loop assessment: unknown belief b9" in problems(body)


def test_alike_variables_merge_and_their_beliefs_and_updates_follow():
    body = reply_dict()
    body["variables"].append(
        {
            "temp_id": "v4",
            "name": "the payee is a known supplier",
            "domain_values": ["unknown"],
            "spans": [],
        }
    )
    body["beliefs"].append(
        {
            "temp_id": "b4",
            "variable_ref": "v4",
            "responsibility_refs": ["R-2"],
            "category": "current_states_and_modes",
            "spans": [],
        }
    )
    body["belief_updates"].append(
        {
            "temp_id": "u4",
            "belief_ref": "b4",
            "flow_ref": "IF-1",
            "evidence_status": "inferred",
            "mechanism": "same flow",
            "freshness_claims": [],
            "spans": [],
        }
    )
    merged = consolidate(parsed(body), 0.9)
    assert [v.temp_id for v in merged.variables] == ["v1", "v2", "v3"]
    assert merged.variables[0].domain_values == (
        "known supplier",
        "not a known supplier",
        "unknown",
    )
    assert [b.temp_id for b in merged.beliefs] == ["b1", "b2", "b3"]
    assert merged.beliefs[0].responsibility_refs == ("R-1", "R-2")
    first = merged.belief_updates[0]
    assert (first.belief_ref, first.flow_ref) == ("b1", "IF-1")
    assert len(first.freshness_claims) == 2
    assert len(merged.belief_updates) == 3


def test_one_loop_assessment_stays_for_each_belief():
    body = reply_dict()
    body["loop_assessments"].append(
        {"belief_ref": "b1", "status": "missing", "spans": []}
    )
    merged = consolidate(parsed(body), 0.9)
    assert [(a.belief_ref, a.status) for a in merged.loop_assessments][0] == (
        "b1",
        "adequate",
    )
    assert len(merged.loop_assessments) == 3


def test_consolidating_a_clean_reply_changes_nothing():
    out = parsed(reply_dict())
    assert consolidate(out, DEFAULT_LIMITS.dedup_jaccard) == out


def test_the_owner_reply_has_no_problems_for_the_owner():
    frame = Frame("E-1", frozenset({"R-3"}), frozenset({"IF-3"}), SPANS, 12, 0.9)
    out = Stage3ProcessModelOutput.model_validate_json(owner_reply())
    assert process_model_problems(out, frame) == ()


def test_the_controllers_are_the_holders_of_issuing_responsibilities():
    snap = asyncio.run(
        fake_stage_two(asyncio.run(fake_stage_one(initial(), None)), None)
    )
    assert controllers_of(snap) == ("E-1", "E-2")
    assert needs_coordination(("E-1", "E-2"))
    assert not needs_coordination(("E-2",))


def test_a_coordination_reply_names_known_subjects_and_spans():
    out = Stage3CoordinationOutput.model_validate_json(coordination_reply())
    holders = {"R-4": frozenset({"E-1", "E-2"})}
    assert coordination_problems(out, {"R-4"}, SPANS, holders) == ()
    assert coordination_problems(out, {"R-9"}, SPANS, holders) != ()


def one_assessment(kind: str, refs: list[str]) -> Stage3CoordinationOutput:
    body = json.loads(coordination_reply())
    body["assessments"][0].update(subject_kind=kind, subject_refs=refs)
    return Stage3CoordinationOutput.model_validate(body)


def test_a_shared_assessment_over_one_controllers_records_is_a_problem():
    holders = {"R-4": frozenset({"E-1"}), "R-5": frozenset({"E-2"})}
    known = set(holders)
    one = one_assessment("shared_responsibility", ["R-4"])
    assert "fewer than two" in coordination_problems(one, known, SPANS, holders)[0]
    assert coordination_problems(one, known, SPANS, holders, final=True) == ()
    two = one_assessment("shared_responsibility", ["R-4", "R-5"])
    assert coordination_problems(two, known, SPANS, holders) == ()


def test_a_kind_that_judges_one_controller_needs_only_one():
    holders = {"R-4": frozenset({"E-1"})}
    out = one_assessment("multi_process", ["R-4"])
    assert coordination_problems(out, {"R-4"}, SPANS, holders) == ()


def test_the_controllers_of_a_variable_are_those_whose_beliefs_represent_it():
    snap = structure()
    by_ref = controllers_by_ref(snap, ("E-1", "E-2"))
    assert by_ref["R-4"] == frozenset({"E-1", "E-2"})
    assert by_ref["E-1"] == frozenset({"E-1"})
    for belief in snap.beliefs:
        assert by_ref[belief.id] <= frozenset({"E-1", "E-2"})


def structure() -> Snapshot:
    return asyncio.run(
        fake_stage_two(asyncio.run(fake_stage_one(initial(), None)), None)
    )


def test_controllers_that_share_a_variable_name_need_coordination():
    snap = structure()
    solo = snap.model_copy(
        update={"allocations": tuple(a for a in snap.allocations if a.id != "AL-5")}
    )
    shared = with_added(
        solo,
        Variable(
            id="X-1",
            subject="E-1",
            name="The payee is known",
            computed_from_variables=(),
            basis="inference",
        ),
        Variable(
            id="X-2",
            subject="E-2",
            name="the payee is known!",
            computed_from_variables=(),
            basis="inference",
        ),
    )
    found = coordination_candidates(shared, ("E-1", "E-2"))
    assert [ids for _, ids, _ in found.facts] == [("X-1", "X-2")]


ALLOWED = ("allowed", "not allowed")
REQUIRED = ("required", "not required")


@pytest.mark.parametrize(
    ("name", "values", "expected"),
    [
        ("flag change allowed: allowed | not allowed", ALLOWED, "flag change allowed"),
        ("supplier list (required / not required)", REQUIRED, "supplier list"),
        ("filing type: regulated vs not regulated", ("regulated",), "filing type"),
        (
            "request origin (values: verified, not verified)",
            ("verified", "not verified"),
            "request origin",
        ),
        (
            "request origin (verified, not verified)",
            ("verified", "not verified"),
            "request origin",
        ),
        ("payment amount (EUR)", (), "payment amount (EUR)"),
        ("owner approval status", ALLOWED, "owner approval status"),
        (
            "approver identity (internal/external)",
            ALLOWED,
            "approver identity (internal/external)",
        ),
        (
            "approver identity (internal/external)",
            (),
            "approver identity (internal/external)",
        ),
        (
            "approver identity (internal/external)",
            ("internal", "external"),
            "approver identity",
        ),
        (
            "approval pending (see policy | notes)",
            ALLOWED,
            "approval pending (see policy | notes)",
        ),
        ("(allowed | not allowed)", ALLOWED, "(allowed | not allowed)"),
    ],
)
def test_a_variable_name_loses_a_trailing_list_of_its_own_values(
    name, values, expected
):
    assert clean_variable_name(name, values) == expected


def test_a_control_action_and_a_flow_map_to_their_controllers():
    snap = structure()
    by_ref = controllers_by_ref(snap, ("E-1", "E-2"))
    for action in snap.control_actions:
        assert by_ref[action.id] <= frozenset({"E-1", "E-2"})
        assert by_ref[action.id]
    for flow in snap.control_flows:
        assert by_ref[flow.id] >= by_ref[flow.action]


def test_a_subject_with_unknown_controllers_is_not_rejected_on_the_count():
    holders = {"R-4": frozenset({"E-1"})}
    out = one_assessment("shared_responsibility", ["R-4", "CA-1"])
    assert coordination_problems(out, {"R-4", "CA-1"}, SPANS, holders) == ()
    mapped = {**holders, "CA-1": frozenset({"E-1"})}
    problems = coordination_problems(out, {"R-4", "CA-1"}, SPANS, mapped)
    assert "fewer than two" in problems[0]
    both = {**holders, "CA-1": frozenset({"E-2"})}
    assert coordination_problems(out, {"R-4", "CA-1"}, SPANS, both) == ()


def test_a_span_among_the_refs_does_not_disable_the_controller_count():
    holders = {"R-4": frozenset({"E-1"}), "SP-1": frozenset()}
    out = one_assessment("shared_process_model", ["R-4", "SP-1"])
    problems = coordination_problems(out, set(holders), SPANS, holders)
    assert "fewer than two" in problems[0]
    assert coordination_problems(out, set(holders), SPANS, holders, final=True) == ()


def test_a_two_holder_assessment_that_cites_a_span_passes():
    holders = {"R-4": frozenset({"E-1", "E-2"}), "SP-1": frozenset()}
    out = one_assessment("shared_responsibility", ["R-4", "SP-1"])
    assert coordination_problems(out, set(holders), SPANS, holders) == ()


def test_every_span_of_the_snapshot_belongs_to_no_controller():
    snap = structure()
    by_ref = controllers_by_ref(snap, ("E-1", "E-2"))
    assert snap.spans
    assert all(by_ref[s.id] == frozenset() for s in snap.spans)


def widen(values: list[str]) -> dict:
    body = reply_dict()
    body["variables"][0]["domain_values"] = values
    return body


def test_more_domain_values_than_the_cap_is_a_problem_naming_the_cap():
    found = problems(widen(["a", "b", "c", "d"]))
    assert any("4 domain_values; give at most 3" in p for p in found)


def test_two_or_three_domain_values_pass():
    assert problems(widen(["a", "b"])) == ()
    assert problems(widen(["a", "b", "c"])) == ()


def test_the_final_attempt_keeps_a_wide_variable_without_a_problem():
    body = widen(["a", "b", "c", "d"])
    assert process_model_problems(parsed(body), FRAME, final=True) == ()
    assert parsed(body).variables[0].domain_values == ("a", "b", "c", "d")


def test_a_belief_update_with_a_source_ref_is_rejected_by_the_schema():
    body = reply_dict()
    body["belief_updates"][0]["source_ref"] = "SP-1"
    with pytest.raises(ValueError, match="source_ref"):
        parsed(body)


def test_the_coordination_schema_drops_action_function_vulnerability():
    body = {
        "assessments": [
            {
                "subject_kind": "action_function_vulnerability",
                "subject_refs": ["CA-1"],
                "assessment": "x",
                "spans": [],
            }
        ]
    }
    with pytest.raises(ValueError, match="subject_kind"):
        Stage3CoordinationOutput.model_validate(body)
    record = Path(model_structure.__file__).read_text()
    assert "action_function_vulnerability" in record


def test_a_span_id_in_subject_refs_is_known_and_unowned():
    snap = structure()
    holders = controllers_by_ref(snap, ("E-1", "E-2"))
    known = {r.id for r in all_records(snap)}
    assert "SP-1" in known and holders["SP-1"] == frozenset()


def unbacked(body: dict, flow: str | None = "IF-9", status: str = "evidenced") -> dict:
    body["belief_updates"][0]["flow_ref"] = flow
    body["belief_updates"][0]["evidence_status"] = status
    return body


def test_an_update_without_a_listed_flow_is_a_problem_until_the_final_attempt():
    for status in ("evidenced", "inferred"):
        body = unbacked(reply_dict(), status=status)
        found = problems(body)
        assert any(f"{status} needs flow_ref from the flow list" in p for p in found)
        assert process_model_problems(parsed(body), FRAME, final=True) == ()


def test_the_unbacked_updates_are_found_and_demoted_to_unstated():
    body = unbacked(reply_dict())
    out = parsed(body)
    assert unbacked_updates(out, FRAME.flows) == ("u1",)
    kept = demoted(out, FRAME.flows)
    first = kept.belief_updates[0]
    assert out.belief_updates[0].mechanism != ""
    assert (first.evidence_status, first.flow_ref, first.mechanism) == (
        "unstated",
        None,
        "",
    )
    assert kept.belief_updates[1:] == out.belief_updates[1:]
    assert problems(kept.model_dump()) == ()
    assert unbacked_updates(parsed(reply_dict()), FRAME.flows) == ()


def test_update_problems_asks_for_a_flow_unless_told_it_is_the_final_attempt():
    out = parsed(unbacked(reply_dict()))
    assert update_problems(out, FRAME)
    assert update_problems(out, FRAME, final=True) == ()


def conflicting(status: str, guarantees: tuple[str, ...], **extra: object) -> dict:
    body = reply_dict()
    update = body["belief_updates"][0]
    base = update["freshness_claims"][0]
    update["evidence_status"] = status
    update["freshness_claims"] = [
        {
            **base,
            "update_guarantee": g,
            "update_interval": None,
            "max_observation_age": None,
            **extra,
        }
        for g in guarantees
    ]
    return body


def test_contradicting_inferred_claims_on_one_update_are_a_problem_to_correct():
    for status in ("inferred", "unstated", "evidenced"):
        body = conflicting(status, ("on_change", "none"))
        (found,) = [p for p in problems(body) if p.startswith("update u1:")]
        assert "contradict" in found and "one consistent" in found
        assert not [
            p
            for p in process_model_problems(parsed(body), FRAME, final=True)
            if "contradict" in p
        ]


def test_the_final_attempt_keeps_the_first_of_contradicting_inferred_claims():
    out = parsed(conflicting("inferred", ("on_change", "none", "on_change")))
    kept, found = collapsed(out)
    claims = kept.belief_updates[0].freshness_claims
    assert [c.update_guarantee for c in claims] == ["on_change", "on_change"]
    assert [u.temp_id for u in found] == ["u1"]
    assert kept.belief_updates[1:] == out.belief_updates[1:]


def test_agreeing_claims_on_one_update_are_kept():
    for status, guarantees in (
        ("inferred", ("on_change", "on_change")),
        ("evidenced", ("on_change", "on_change")),
    ):
        out = parsed(conflicting(status, guarantees))
        assert not self_conflicting(out.belief_updates[0])
        kept, found = collapsed(out)
        assert kept == out and found == ()
        assert not [p for p in problems(out.model_dump()) if "contradict" in p]


def test_contradicting_claims_on_separate_updates_are_not_collapsed():
    body = conflicting("inferred", ("on_change",))
    other = json.loads(json.dumps(body["belief_updates"][0]))
    other["temp_id"] = "u9"
    other["flow_ref"] = "IF-2"
    other["freshness_claims"][0]["update_guarantee"] = "none"
    body["belief_updates"].append(other)
    out = parsed(body)
    assert collapsed(out) == (out, ())
    assert not [p for p in problems(body) if "contradict" in p]


def test_the_final_attempt_collapses_four_evidenced_source_readings_of_one_update():
    out = parsed(conflicting("evidenced", ("on_change", "none", "polled", "unknown")))
    assert self_conflicting(out.belief_updates[0])
    kept, found = collapsed(out)
    claims = kept.belief_updates[0].freshness_claims
    # "unknown" asserts nothing, so it does not clash with the first reading.
    assert [c.update_guarantee for c in claims] == ["on_change", "unknown"]
    assert [u.temp_id for u in found] == ["u1"]


def test_evidenced_claims_that_differ_in_a_typed_cadence_are_kept():
    body = conflicting("evidenced", ("periodic_copy", "periodic_copy"))
    claims = body["belief_updates"][0]["freshness_claims"]
    claims[0]["update_interval"] = {"amount": 1, "unit": "month"}
    claims[1]["update_interval"] = {"amount": 1, "unit": "day"}
    out = parsed(body)
    assert collapsed(out) == (out, ())
    assert not [p for p in problems(body) if "contradict" in p]


def test_evidenced_contradictions_on_separate_updates_are_not_collapsed():
    body = conflicting("evidenced", ("on_change",))
    other = json.loads(json.dumps(body["belief_updates"][0]))
    other["temp_id"] = "u9"
    other["flow_ref"] = "IF-2"
    other["freshness_claims"][0]["update_guarantee"] = "none"
    body["belief_updates"].append(other)
    out = parsed(body)
    assert collapsed(out) == (out, ())


def test_inferred_claims_that_differ_in_a_typed_cadence_are_kept():
    body = conflicting("inferred", ("periodic_copy", "periodic_copy"))
    claims = body["belief_updates"][0]["freshness_claims"]
    claims[0]["update_interval"] = {"amount": 1, "unit": "month"}
    claims[1]["update_interval"] = {"amount": 1, "unit": "day"}
    out = parsed(body)
    assert collapsed(out) == (out, ())
    assert not [p for p in problems(body) if "contradict" in p]
    claims[0]["update_interval"] = None
    claims[0]["max_observation_age"] = {"amount": 1, "unit": "day"}
    claims[1]["update_interval"] = None
    claims[1]["update_guarantee"] = "none"
    assert collapsed(parsed(body))[0] == parsed(body)
