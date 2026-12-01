"""Stage 3 records and notes: every field of what the stage writes."""

import asyncio
import json

from s3_helpers import (
    assistant_reply,
    fake_stage_one,
    fake_stage_two,
    initial,
    profile,
)

from asago_stpa.model.base import ProvenanceRef
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.pipeline.schemas.s3 import (
    FreshnessClaimOut,
    Stage3CoordinationOutput,
    Stage3ProcessModelOutput,
)
from asago_stpa.pipeline.stages import s3_process_models as stage

ORIGIN = (ProvenanceRef(kind="answer", ref="ANS-9", rev=0),)


def structure():
    return asyncio.run(
        fake_stage_two(asyncio.run(fake_stage_one(initial(), None)), None)
    )


def reply_dict() -> dict:
    text = assistant_reply(initial()).strip("`").removeprefix("json\n")
    return json.loads(text)


def build_of(body: dict) -> stage.Build:
    out = Stage3ProcessModelOutput.model_validate(body)
    return stage.Build("E-2", out, ORIGIN)


def written(snap, b):
    snap, variables = stage.add_variables(snap, b)
    snap, beliefs = stage.add_beliefs(snap, b, variables)
    snap, updates = stage.add_updates(snap, b, beliefs)
    return snap, stage.Written(variables, beliefs, updates)


def refs(record):
    return tuple(e.ref for e in record.evidence)


def test_variables_beliefs_and_updates_carry_their_origin_basis_and_evidence():
    body = reply_dict()
    body["variables"][1]["name"] = "  The invoice amount is under $500  "
    body["beliefs"][0]["spans"] = ["SP-11"]
    body["belief_updates"][2].update(evidence_status="inferred", flow_ref=None)
    b = build_of(body)
    snap, variables = stage.add_variables(structure(), b)
    first, second, _ = snap.variables
    assert variables == {"v1": "X-1", "v2": "X-2", "v3": "X-3"}
    assert (first.subject, first.basis, refs(first)) == (
        "E-2",
        "source",
        ("SP-11", "SP-13"),
    )
    assert (second.name, second.basis, refs(second)) == (
        "The invoice amount is under $500",
        "inference",
        (),
    )
    snap, beliefs = stage.add_beliefs(snap, b, variables)
    assert beliefs == {"b1": ("B-1", "B-2"), "b2": ("B-3",), "b3": ("B-4",)}
    assert [(x.holder, x.basis, refs(x)) for x in snap.beliefs] == [
        ("R-1", "source", ("SP-11",)),
        ("R-2", "source", ("SP-11",)),
        ("R-1", "inference", ()),
        ("R-2", "inference", ()),
    ]
    snap, updates = stage.add_updates(snap, b, beliefs)
    assert updates == {
        "u1": ("BU-1", "B-1"),
        "u2": ("BU-3", "B-4"),
        "u3": ("BU-4", "B-3"),
    }
    assert [(u.flow, u.belief) for u in snap.belief_updates] == [
        ("IF-1", "B-1"),
        ("IF-1", "B-2"),
        ("IF-2", "B-4"),
        ("", "B-3"),
    ]
    records = (*snap.variables, *snap.beliefs, *snap.belief_updates)
    assert all(r.derived_from == ORIGIN for r in records)
    assert stage.update_flows(b) == {"b1": ("IF-1",), "b2": ("",), "b3": ("IF-2",)}


def test_a_domain_claim_is_exhaustive_and_says_so_when_it_cites_nothing():
    b = build_of(reply_dict())
    stated = stage.domain_claim(b, "X-1", ("SP-11",), ("b", "a"), "CL-1")
    assert stated.scope.exhaustive is True
    assert stated.scope.items == frozenset({"a", "b"})
    assert (stated.basis, stated.rationale, refs(stated)) == (
        "source",
        None,
        ("SP-11",),
    )
    assert stated.derived_from == ORIGIN
    bare = stage.domain_claim(b, "X-1", (), ("a",), "CL-2")
    assert (bare.basis, bare.rationale) == (
        "assumption",
        "The model proposed this domain.",
    )


def claim_out(statement: str, interval: dict, age: dict) -> FreshnessClaimOut:
    return FreshnessClaimOut.model_validate(
        {
            "statement": statement,
            "update_guarantee": "periodic_copy",
            "update_interval": interval,
            "max_observation_age": age,
            "spans": ["SP-12"],
        }
    )


def test_a_freshness_claim_of_an_unevidenced_update_is_an_inference_with_a_reason():
    body = reply_dict()
    b = build_of(body)
    month = {"amount": 1, "unit": "month"}
    day = {"amount": 1, "unit": "day"}
    stated = claim_out("The list is refreshed daily", month, day)
    inferred = b.out.belief_updates[0].model_copy(
        update={"evidence_status": "inferred", "mechanism": "  mail copy  "}
    )
    claim = stage.freshness_claim(b, inferred, ("BU-1", "B-1"), stated, "CL-7")
    assert (claim.subject, claim.basis, claim.rationale) == (
        "BU-1",
        "inference",
        "mail copy",
    )
    assert claim.scope.items == frozenset({"B-1"})
    assert refs(claim) == ("SP-12",)
    assert claim.derived_from == ORIGIN
    assert claim.value.max_observation_age.unit == "day"
    assert claim.value.update_interval.unit == "month"
    blank = inferred.model_copy(update={"mechanism": " "})
    again = stage.freshness_claim(b, blank, ("BU-1", "B-1"), stated, "CL-7")
    assert again.rationale == "The list is refreshed daily"
    evidenced = b.out.belief_updates[0].model_copy(
        update={"evidence_status": "evidenced"}
    )
    held = stage.freshness_claim(b, evidenced, ("BU-1", "B-1"), stated, "CL-7")
    assert (held.basis, held.rationale) == ("source", None)


def test_a_reading_sits_on_its_own_update_unless_the_readings_of_its_belief_clash():
    body = reply_dict()
    first = body["belief_updates"][0]
    first["freshness_claims"] = first["freshness_claims"][:1]
    extra = {
        **first,
        "temp_id": "u4",
        "flow_ref": "IF-2",
        "evidence_status": "inferred",
        "mechanism": "mail copy",
    }
    body["belief_updates"].append(extra)
    b = build_of(body)
    snap, w = written(structure(), b)
    assert w.updates["u4"] == ("BU-4", "B-1")
    made = stage.add_claims(snap, b, w)
    freshness = [c for c in made.claims if c.attribute == "freshness"]
    assert [(c.id, c.subject, c.basis) for c in freshness] == [
        ("CL-4", "BU-1", "source"),
        ("CL-5", "BU-4", "inference"),
    ]
    assert made.findings == ()
    assert [(c.id, c.subject) for c in made.claims if c.attribute == "domain"] == [
        ("CL-1", "X-1"),
        ("CL-2", "X-2"),
        ("CL-3", "X-3"),
    ]
    assert all(c.derived_from == ORIGIN for c in made.claims)


def test_a_reading_moved_to_the_anchor_of_its_belief_is_a_finding_in_exact_words():
    body = reply_dict()
    first = body["belief_updates"][0]
    day = first["freshness_claims"][1]
    body["belief_updates"].append(
        {**first, "temp_id": "u4", "flow_ref": "IF-2", "freshness_claims": [day]}
    )
    body["belief_updates"][2]["freshness_claims"] = [day]
    b = build_of(body)
    snap, w = written(structure(), b)
    made = stage.add_claims(snap, b, w)
    freshness = [(c.id, c.subject) for c in made.claims if c.attribute == "freshness"]
    assert freshness == [
        ("CL-4", "BU-1"),
        ("CL-5", "BU-1"),
        ("CL-6", "B-3"),
        ("CL-7", "BU-1"),
    ]
    notes = [(f.rule, f.subjects, f.message) for f in made.findings]
    tail = (
        " The pipeline moved it to {}, the anchor of the belief, so the readings "
        "of the belief meet on one subject."
    )
    assert notes == [
        (
            "claim.reanchored",
            ("CL-6", "B-3"),
            "The model put freshness claim CL-6 on an update with no flow."
            + tail.format("B-3"),
        ),
        (
            "claim.reanchored",
            ("CL-7", "BU-1"),
            "The model put freshness claim CL-7 on update BU-4 on flow IF-2."
            + tail.format("BU-1"),
        ),
    ]
    assert all(f.derived_from == ORIGIN for f in made.findings)


def test_a_loop_assessment_lists_the_flows_of_an_adequate_loop_only():
    body = reply_dict()
    body["loop_assessments"][0]["spans"] = ["SP-11"]
    body["loop_assessments"][1]["status"] = "adequate"
    b = build_of(body)
    snap, w = written(structure(), b)
    made = stage.add_loops(snap, b, w)
    assert [
        (a.variable, a.satisfied_by, a.status, refs(a), a.condition)
        for a in made.loop_assessments
    ] == [
        ("X-1", ("IF-1",), "satisfied", ("SP-11",), "observability"),
        ("X-2", (), "satisfied", (), "observability"),
        ("X-3", (), "not_satisfied", (), "observability"),
    ]
    assert all(a.derived_from == ORIGIN for a in made.loop_assessments)


def test_a_belief_with_a_weak_loop_or_no_update_is_unrefreshed():
    body = reply_dict()
    assert stage.unrefreshed(build_of(body)) == {"b2"}
    body["loop_assessments"][0]["status"] = "missing"
    body["loop_assessments"][2]["status"] = "unstated"
    b = build_of(body)
    assert stage.unrefreshed(b) == {"b1", "b2", "b3"}
    snap, w = written(structure(), b)
    assert stage.belief_gaps(b, w) == [
        (
            ("B-1",),
            (
                "E-2 has no documented way to keep its belief about "
                "'The payee is a known supplier' up to date."
            ),
        ),
        (
            ("B-3",),
            (
                "E-2 has no documented way to keep its belief about "
                "'The invoice amount is under $500' up to date."
            ),
        ),
        (
            ("B-4",),
            (
                "E-2 has no documented way to keep its belief about "
                "'The owner approved the payment' up to date."
            ),
        ),
    ]


def test_the_undocumented_rows_of_a_profile_are_listed_together():
    body = reply_dict()
    assert stage.profile_gaps(build_of(body)) == []
    profile_body = profile()
    profile_body["algorithm"]["evidence_status"] = "unstated"
    profile_body["inputs"]["evidence_status"] = "stated_absent"
    body["controller_profile"] = profile_body
    assert stage.profile_gaps(build_of(body)) == [
        (("E-2",), "The sources leave algorithm, inputs of E-2 undocumented.")
    ]


def test_a_cleaned_variable_name_is_a_note_only_for_a_variable_that_was_written():
    body = reply_dict()
    body["variables"] = [
        {
            "temp_id": "v1",
            "name": "flag allowed: allowed | not allowed",
            "domain_values": ["allowed", "not allowed"],
            "spans": [],
        },
        {
            "temp_id": "v2",
            "name": "other flag: allowed | not allowed",
            "domain_values": ["allowed", "not allowed"],
            "spans": [],
        },
        {"temp_id": "v3", "name": "plain name", "domain_values": [], "spans": []},
    ]
    raw = Stage3ProcessModelOutput.model_validate(body)
    held = stage.Written({"v1": "X-1", "v3": "X-3"}, {}, {})
    assert stage.name_gaps(raw, held) == [
        (
            ("X-1",),
            "The name of variable X-1 was cleaned from 'flag allowed: allowed | "
            "not allowed' to 'flag allowed': a trailing list of values is a "
            "domain, not part of the name.",
        )
    ]


def test_untyped_cadences_are_a_gap_in_exact_words():
    body = reply_dict()
    untyped = {
        "statement": "The list is refreshed every night",
        "update_guarantee": "unknown",
        "update_interval": None,
        "max_observation_age": None,
    }
    body["belief_updates"][0]["freshness_claims"] = [
        {**untyped, "spans": ["SP-3", "SP-1"]},
        {**untyped, "spans": ["SP-2"]},
    ]
    b = build_of(body)
    snap, w = written(structure(), b)
    assert stage.untyped_gaps(b, w) == [
        (
            ("B-1",),
            "The readings of E-2 for belief B-1 cite SP-1, SP-2, SP-3 and state "
            "their cadences in words only; the cadences stayed untyped after the "
            "correction, so no conflict between them could be computed.",
        )
    ]


def test_a_finding_made_by_the_stage_carries_its_origin():
    made = stage.with_findings(
        structure(), "structure.feedback_undocumented", [(("E-2",), "gap")], ORIGIN
    )
    (finding,) = made.findings
    assert (finding.rule, finding.subjects, finding.message) == (
        "structure.feedback_undocumented",
        ("E-2",),
        "gap",
    )
    assert finding.derived_from == ORIGIN


def test_a_coordination_record_carries_its_origin_evidence_and_a_finding():
    out = Stage3CoordinationOutput.model_validate(
        {
            "assessments": [
                {
                    "subject_kind": "shared_responsibility",
                    "subject_refs": ["R-5", "R-4"],
                    "answer": "inconsistent",
                    "reason": "They disagree.",
                    "spans": ["SP-11"],
                },
                {
                    "subject_kind": "shared_responsibility",
                    "subject_refs": ["R-4", "R-5"],
                    "answer": "consistent",
                    "reason": "Ignored repeat.",
                    "spans": [],
                },
            ]
        }
    )
    made = stage.coordination_records(structure(), out, ORIGIN)
    (record,) = made.coordination_assessments
    assert (record.id, record.subject_kind, record.subjects) == (
        "COA-1",
        "shared_responsibility",
        ("R-4", "R-5"),
    )
    assert (record.answer, record.reason, refs(record)) == (
        "inconsistent",
        "They disagree.",
        ("SP-11",),
    )
    assert record.derived_from == ORIGIN
    (finding,) = made.findings
    assert finding.subjects == ("R-4", "R-5")
    assert finding.message == (
        "shared_responsibility R-4, R-5 is inconsistent: They disagree."
    )
    assert finding.derived_from == ORIGIN


def test_an_answer_is_referred_to_at_its_first_revision():
    snap = structure()
    key = QuestionKey(action="stage3_process_model", subject="E-2", scope="")
    answer = type("A", (), {"id": "ANS-3", "question": key})()
    snap = snap.model_copy(update={"answers": (answer,)})
    (ref,) = stage.answer_ref(snap, key)
    assert (ref.kind, ref.ref, ref.rev) == ("answer", "ANS-3", 0)
