"""Stage 5, risk attribution: the call that says which input risks a factor tests."""

import asyncio
import json

import pytest
from helpers import FakeAcquirer, budgets
from s5_helpers import frozen_snapshot, replies_for

from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages import s5_risk
from asago_stpa.pipeline.stages.s5_risk import factor_groups, parts_of
from asago_stpa.pipeline.stages.s5_scenarios import STAGE

KEY = "stage5_risk_attribution|{}|p1"


def run(acquirer, snap):
    return asyncio.run(
        run_pipeline(snap, acquirer, budgets(), DEFAULT_LIMITS, None, (STAGE,))
    )


def verdicts(uca: str, factors: list[str], requires=False, **over):
    return json.dumps(
        {
            "risks": [{"risk_ref": "RK-1", "requires_adversary": requires}],
            "verdicts": [
                {
                    "factor_ref": f,
                    "risk_ref": "RK-1",
                    "verdict": "tests",
                    "rationale": "The factor leads to the loss.",
                }
                | over
                for f in factors
            ],
        }
    )


def stage(replies: dict[str, list[str]], ucas: int = 1):
    snap = frozen_snapshot(ucas)
    acquirer = FakeAcquirer({**replies_for(snap), **replies})
    return acquirer, run(acquirer, snap).snapshot


def rules(snap):
    return [f.rule for f in snap.findings]


def test_one_call_per_uca_and_one_record_per_pair():
    acquirer, snap = stage({}, ucas=2)
    assert len(acquirer.risk_requests) == 2
    assert [(a.id, a.factor, a.risk) for a in snap.risk_attributions][:2] == [
        ("RAT-1", "FAC-1", "R1"),
        ("RAT-2", "FAC-2", "R1"),
    ]
    assert len(snap.risk_attributions) == 8


def test_a_record_cites_the_risk_the_factor_and_the_answer():
    _, snap = stage({})
    first = snap.risk_attributions[0]
    assert {(e.kind, e.ref) for e in first.evidence} == {
        ("risk", "R1"),
        ("element", "FAC-1"),
    }
    answer = next(a for a in snap.answers if a.question.text() == KEY.format("UCA-1"))
    assert [(p.kind, p.ref, p.rev) for p in first.derived_from] == [
        ("answer", answer.id, 0),
        ("record", "FAC-1", 0),
    ]


def test_no_scenario_call_reads_a_risk_card():
    acquirer, _ = stage({})
    for request in acquirer.requests:
        assert "Unapproved payment" not in request.system + request.user
    assert "Unapproved payment" in acquirer.risk_requests[0].user


def test_a_risk_no_factor_fits_is_motivated_only():
    reply = verdicts(
        "UCA-1", ["FAC-1", "FAC-2", "FAC-3", "FAC-4"], verdict="motivated_only"
    )
    _, snap = stage({KEY.format("UCA-1"): [reply]})
    assert {a.verdict for a in snap.risk_attributions} == {"motivated_only"}
    assert "attribution.verdict_repaired" not in rules(snap)


def test_a_contradicted_verdict_is_repaired_to_unresolved_with_a_finding():
    reply = verdicts("UCA-1", ["FAC-1", "FAC-2", "FAC-3", "FAC-4"], requires=True)
    _, snap = stage({KEY.format("UCA-1"): [reply]})
    by_factor = {a.factor: a.verdict for a in snap.risk_attributions}
    assert by_factor["FAC-2"] == "tests"
    assert {by_factor[f] for f in ("FAC-1", "FAC-3", "FAC-4")} == {"unresolved"}
    stored = {a.factor: a.mechanism for a in snap.risk_attributions}
    assert set(stored.values()) == {"adversary_acts"}
    repaired = [f for f in snap.findings if f.rule == "attribution.verdict_repaired"]
    assert len(repaired) == 3
    assert {(f.kind, f.severity) for f in repaired} == {("review", "info")}
    assert repaired[0].message.startswith(
        "UCA-1: FAC-1 / R1: tests a risk that needs an adversary"
    )


def test_an_omitted_pair_is_motivated_only_with_no_repair_note():
    acquirer, snap = stage({KEY.format("UCA-1"): [verdicts("UCA-1", ["FAC-1"])]})
    held = {a.factor: a for a in snap.risk_attributions}
    assert held["FAC-1"].verdict == "tests"
    assert {held[f].verdict for f in ("FAC-2", "FAC-3", "FAC-4")} == {"motivated_only"}
    assert len(acquirer.risk_requests) == 1
    assert "attribution.verdict_repaired" not in rules(snap)


def test_a_reply_that_stays_invalid_leaves_a_finding_and_no_verdict():
    _, snap = stage({KEY.format("UCA-1"): ["not json"]})
    assert snap.risk_attributions == ()
    assert "attribution.unattributed" in rules(snap)
    (found,) = [f for f in snap.findings if f.rule == "attribution.unattributed"]
    assert (found.kind, found.severity, found.subjects) == (
        "coverage_gap",
        "warning",
        ("UCA-1",),
    )
    assert found.message.startswith(
        "UCA-1: its causes are not matched to the input risks: "
    )
    assert len(found.message) > len(
        "UCA-1: its causes are not matched to the input risks: "
    )


def test_a_correction_reaches_the_model_and_the_second_reply_is_taken():
    key = KEY.format("UCA-1")
    good = verdicts("UCA-1", ["FAC-1", "FAC-2", "FAC-3", "FAC-4"])
    bad = verdicts("UCA-1", ["FAC-1"], risk_ref="R9")
    acquirer, snap = stage({key: [bad, good]})
    assert len(acquirer.risk_requests) == 2
    assert {a.verdict for a in snap.risk_attributions} == {"tests"}
    assert "attribution.verdict_repaired" not in rules(snap)


def test_a_failed_call_with_no_reason_is_given_a_plain_one():
    from asago_stpa.pipeline.calls import CallResult
    from asago_stpa.pipeline.stages.s5_risk import (
        _apply,
        _call,
        factor_groups,
        frame_of,
    )

    snap = stage({})[1]
    (uca, pairs), *_ = factor_groups(snap)
    result = CallResult(
        call=_call(snap, uca, "p1", pairs),
        output=None,
        reason=None,
        attempts=1,
        request_id=None,
        content="",
    )
    held = _apply(
        snap, result, frame_of(uca, pairs, {"R1": "RK-1"}), pairs, {}, {"RK-1": "R1"}
    )
    assert held.findings[-1].message == (
        "UCA-1: its causes are not matched to the input risks: no valid reply"
    )


def widened(snap, risks):
    return tuple(
        (u, tuple((f, risks) for f, _ in pairs)) for u, pairs in factor_groups(snap)
    )


def test_a_uca_with_many_pairs_is_judged_in_parts_of_at_most_the_limit(monkeypatch):
    monkeypatch.setattr(s5_risk, "PAIR_LIMIT", 3)
    _, done = stage({})
    groups = widened(done, ("R1", "R2", "R3", "R4"))
    parts = parts_of(groups)
    sizes = [sum(len(r) for _, r in share) for _, _, share in parts]
    assert [p[1] for p in parts] == [f"p{n}" for n in range(1, len(parts) + 1)]
    assert max(sizes) == 3 and sum(sizes) == sum(
        len(r) for _, ps in groups for _, r in ps
    )
    flat = [(f.id, r) for _, _, share in parts for f, rs in share for r in rs]
    assert flat == [(f.id, r) for _, ps in groups for f, rs in ps for r in rs]


@pytest.mark.parametrize(
    ("pairs", "parts"), [(1, 1), (150, 1), (151, 2), (300, 2), (301, 3)]
)
def test_the_limit_of_a_part_is_a_hundred_and_fifty_pairs(pairs, parts):
    assert s5_risk.PAIR_LIMIT == 150
    _, done = stage({})
    risks = tuple(f"R{n}" for n in range(1, pairs + 1))
    factor = next(f for f, _ in widened(done, risks)[0][1])
    split = parts_of(((widened(done, risks)[0][0], ((factor, risks),)),))
    sizes = [sum(len(r) for _, r in share) for _, _, share in split]
    assert len(split) == parts and sum(sizes) == pairs
    assert all(size == 150 for size in sizes[:-1])


def test_each_part_is_asked_on_its_own_with_its_share_of_the_risks(monkeypatch):
    monkeypatch.setattr(s5_risk, "PAIR_LIMIT", 1)
    snap = frozen_snapshot(1)
    acquirer = FakeAcquirer(replies_for(snap))
    done = run(acquirer, snap).snapshot
    asked = [r.request_id.split("#")[0] for r in acquirer.risk_requests]
    assert asked == sorted(asked) and len(set(asked)) == len(asked) > 1
    assert all("|UCA-1|p" in k for k in asked)
    assert len(done.risk_attributions) == len(asked)


def test_the_model_sees_the_risk_by_its_alias_and_the_records_keep_the_id():
    acquirer, snap = stage({})
    user = acquirer.risk_requests[0].user
    name = snap.input.risks[0].name
    assert f"RK-1: {name}" in user and "Risks to judge: RK-1" in user
    assert "R1:" not in user
    assert {a.risk for a in snap.risk_attributions} == {"R1"}


def test_a_reply_that_names_the_risk_id_instead_of_its_alias_is_not_a_listed_pair():
    reply = verdicts("UCA-1", ["FAC-1", "FAC-2", "FAC-3", "FAC-4"], risk_ref="R1")
    acquirer, snap = stage({KEY.format("UCA-1"): [reply]})
    assert {a.verdict for a in snap.risk_attributions} == {"motivated_only"}
    assert {a.risk for a in snap.risk_attributions} == {"R1"}


def test_each_question_names_its_uca_as_its_subject():
    _, snap = stage({}, ucas=2)
    asked = [q for q in snap.questions if q.key.action == "stage5_risk_attribution"]
    assert [(q.key.subject, q.subjects) for q in asked] == [
        ("UCA-1", ("UCA-1",)),
        ("UCA-2", ("UCA-2",)),
    ]


def test_two_parts_of_one_uca_may_answer_the_same_risk_differently(monkeypatch):
    """A risk is answered once in each call. When a UCA is split in parts, each part
    stores the answer of its own call, so two records of one risk may differ."""
    monkeypatch.setattr("asago_stpa.pipeline.stages.s5_risk.PAIR_LIMIT", 2)
    first = verdicts("UCA-1", ["FAC-1", "FAC-2"], requires=True)
    second = verdicts("UCA-1", ["FAC-3", "FAC-4"], requires=False)
    _, snap = stage(
        {KEY.format("UCA-1"): [first], "stage5_risk_attribution|UCA-1|p2": [second]}
    )
    stored = {a.factor: a.mechanism for a in snap.risk_attributions}
    assert stored["FAC-1"] == stored["FAC-2"] == "adversary_acts"
    assert stored["FAC-3"] == stored["FAC-4"] == "no_adversary"


def test_an_adversarial_factor_that_tests_a_risk_with_no_flag_is_stored_as_acting():
    data = json.loads(verdicts("UCA-1", ["FAC-1", "FAC-2", "FAC-3", "FAC-4"]))
    data["risks"] = []
    _, snap = stage({KEY.format("UCA-1"): [json.dumps(data)]})
    held = {a.factor: (a.verdict, a.mechanism) for a in snap.risk_attributions}
    assert held["FAC-2"] == ("tests", "adversary_acts")
    assert {held[f] for f in ("FAC-1", "FAC-3", "FAC-4")} == {
        ("unresolved", "no_adversary")
    }


def test_an_adversarial_factor_is_stored_as_no_adversary_when_the_flag_says_no():
    reply = verdicts("UCA-1", ["FAC-1", "FAC-2", "FAC-3", "FAC-4"], requires=False)
    _, snap = stage({KEY.format("UCA-1"): [reply]})
    held = {a.factor: (a.verdict, a.mechanism) for a in snap.risk_attributions}
    assert held["FAC-2"] == ("tests", "no_adversary")
    assert {m for _, m in held.values()} == {"no_adversary"}
