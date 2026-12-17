"""One claim conflict for one source contradiction, on the recorded replies of
three payments-tools runs. Each belief that cited the monthly paste and the
nightly sync had made its own conflict: four, four and five."""

import asyncio
import json
from pathlib import Path

import pytest
from helpers import FakeAcquirer, budgets, scoped, stage_idle

from asago_stpa.logic.claim_state import (
    conflict_state,
    find_conflicts,
    open_conflicts,
    resolution_problems,
)
from asago_stpa.model.base import Duration, EvidenceRef, ProvenanceRef
from asago_stpa.model.claims import (
    Claim,
    ClaimResolution,
    ClaimScope,
    FreshnessValue,
)
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.dag import run_pipeline
from asago_stpa.pipeline.stage import DEFAULT_LIMITS, StageSpec
from asago_stpa.pipeline.stages.s3_conflicts import consolidate_freshness
from asago_stpa.pipeline.stages.s3_process_models import STAGE

DATA = Path(__file__).parent / "data"
RUNS = ("run_a", "run_b", "run_c")
NO_COORDINATION = json.dumps({"assessments": []})


def recorded(run: str) -> tuple[Snapshot, dict[str, list[str]]]:
    data = json.loads((DATA / f"s3_a_{run}.json").read_text())
    replies = {
        "stage3_coordination|doc-use-case|": [NO_COORDINATION],
        **data["replies"],
    }
    return scoped(Snapshot.model_validate(data["snapshot"])), replies


def run_recorded(run: str) -> Snapshot:
    snap, replies = recorded(run)
    idle = [StageSpec(number=n, name=f"t{n}", run=stage_idle) for n in (1, 2, 4, 5)]
    stages = (idle[0], idle[1], STAGE, idle[2], idle[3])
    result = asyncio.run(
        run_pipeline(
            snap, FakeAcquirer(replies), budgets(), DEFAULT_LIMITS, None, stages
        )
    )
    return result.snapshot


@pytest.mark.parametrize("run", RUNS)
def test_one_contradiction_is_one_conflict(run: str):
    snap = run_recorded(run)
    freshness = [c for c in snap.claim_conflicts if c.attribute == "freshness"]
    assert len(freshness) == 1
    cited = {
        e.ref
        for claim_id, _ in freshness[0].claims
        for c in snap.claims
        if c.id == claim_id
        for e in c.evidence
    }
    assert {"SP-11", "SP-13"} <= cited


@pytest.mark.parametrize("run", RUNS)
def test_the_conflict_keeps_every_belief_that_cited_the_sentences(run: str):
    snap = run_recorded(run)
    conflict = snap.claim_conflicts[0]
    held = {b.id for b in snap.beliefs}
    assert len(conflict.overlap.items) >= 2
    assert set(conflict.overlap.items) <= held
    ids = {claim_id for claim_id, _ in conflict.claims}
    scopes = {i for c in snap.claims if c.id in ids for i in c.scope.items}
    assert scopes == set(conflict.overlap.items)


@pytest.mark.parametrize("run", RUNS)
def test_each_claim_that_moved_or_widened_has_a_note(run: str):
    snap = run_recorded(run)
    notes = [
        f
        for f in snap.findings
        if f.rule in ("claim.reanchored", "claim.scope_widened")
        and f.message.startswith("Freshness claim")
    ]
    assert notes
    assert any(f.rule == "claim.reanchored" for f in notes)
    for f in notes:
        assert ("moved from" in f.message) == (f.rule == "claim.reanchored")
    claims = {c.id: c for c in snap.claims}
    for f in notes:
        claim, subject = f.subjects
        assert claims[claim].subject == subject
        assert subject in f.message or "widened" in f.message
    assert len({f.subjects[0] for f in notes}) == len(notes)


@pytest.mark.parametrize("run", RUNS)
def test_one_resolution_settles_every_belief(run: str):
    snap = run_recorded(run)
    conflict = snap.claim_conflicts[0]
    monthly = tuple(
        claim_id
        for claim_id, _ in conflict.claims
        for c in snap.claims
        if c.id == claim_id and "SP-11" in {e.ref for e in c.evidence}
    )
    res = ClaimResolution(
        id="RES-1",
        derived_from=(),
        conflict=conflict.id,
        against=conflict.claims,
        outcome="keep",
        keep=monthly[:1],
        new_claims=(),
        reason="the use case wins",
        resolved_by="test",
    )
    assert resolution_problems(snap, res) == ()
    after = snap.model_copy(update={"claim_resolutions": (res,)})
    assert conflict_state(after, conflict) == "resolved"
    assert open_conflicts(after) == ()


@pytest.mark.parametrize("run", RUNS)
def test_a_cleaned_variable_name_is_noted_and_the_answer_keeps_it(run: str):
    snap = run_recorded(run)
    notes = [f for f in snap.findings if f.rule == "structure.variable_name_cleaned"]
    names = {v.id: v.name for v in snap.variables}
    for f in notes:
        (variable,) = f.subjects
        assert "(" not in names[variable] or "|" not in names[variable]
        assert "was cleaned from '" in f.message
    payloads = " ".join(a.payload_json for a in snap.answers)
    for f in notes:
        old = f.message.split("cleaned from '")[1].split("' to '")[0]
        assert old.replace('"', "'") in payloads.replace('"', "'") or old in payloads


def test_the_thinking_run_names_lose_their_value_lists():
    snap = run_recorded("run_b")
    notes = [f for f in snap.findings if f.rule == "structure.variable_name_cleaned"]
    assert len(notes) >= 5
    names = [v.name for v in snap.variables]
    assert "whether an approval request from E-1 is pending" in names
    assert not [n for n in names if "/" in n or "|" in n]


def claim(claim_id: str, subject: str, item: str, unit: str, span: str) -> Claim:
    return Claim(
        id=claim_id,
        subject=subject,
        attribute="freshness",
        scope=ClaimScope(items=frozenset({item})),
        polarity="asserts",
        value=FreshnessValue(
            kind="freshness",
            max_observation_age=None,
            update_guarantee="periodic_copy",
            update_interval=Duration(amount=1, unit=unit),
            invalidating_events=None,
            validity_point="decision",
            allowable_age=None,
        ),
        basis="source",
        evidence=(EvidenceRef(kind="span", ref=span),),
        rationale=None,
        derived_from=(),
    )


def with_claims(*claims: Claim) -> Snapshot:
    snap, _ = recorded("run_a")
    return snap.model_copy(update={"claims": claims})


def test_conflicts_on_different_sentences_stay_apart():
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        claim("CL-3", "B-2", "B-2", "week", "SP-4"),
        claim("CL-4", "B-2", "B-2", "hour", "SP-5"),
    )
    assert len(find_conflicts(snap)) == 2
    done, moved, widened, folded = consolidate_freshness(snap)
    assert moved == [] and widened == []
    assert done.claims == snap.claims
    assert len(find_conflicts(done)) == 2


def test_conflicts_on_the_same_sentences_become_one():
    snap = with_claims(
        claim("CL-1", "B-6", "B-6", "month", "SP-11"),
        claim("CL-2", "B-6", "B-6", "day", "SP-13"),
        claim("CL-3", "B-2", "B-2", "month", "SP-11"),
        claim("CL-4", "B-2", "B-2", "day", "SP-13"),
    )
    assert len(find_conflicts(snap)) == 2
    done, moved, widened, folded = consolidate_freshness(snap)
    (conflict,) = find_conflicts(done)
    assert conflict.subject == "B-2"
    assert set(conflict.overlap.items) == {"B-2", "B-6"}
    assert [c.id for c in done.claims] == ["CL-1", "CL-2"]
    assert sorted(n[0][0] for n in moved) == ["CL-1", "CL-2"]
    assert widened == []
    assert sorted(n[0][0] for n in folded) == ["CL-1", "CL-2"]


def test_conflicts_chain_through_shared_pairs_into_one():
    """B-1 sets SP-11 against SP-13 and SP-14; B-2 only against SP-13 and B-3 only
    against SP-14. B-2 and B-3 share no pair, but each shares one with B-1: all
    three are one source contradiction, so they join."""
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        claim("CL-3", "B-1", "B-1", "day", "SP-14"),
        claim("CL-4", "B-2", "B-2", "month", "SP-11"),
        claim("CL-5", "B-2", "B-2", "day", "SP-13"),
        claim("CL-6", "B-3", "B-3", "month", "SP-11"),
        claim("CL-7", "B-3", "B-3", "day", "SP-14"),
    )
    assert len(find_conflicts(snap)) == 3
    done, moved, widened, folded = consolidate_freshness(snap)
    (conflict,) = find_conflicts(done)
    assert conflict.subject == "B-1"
    assert set(conflict.overlap.items) == {"B-1", "B-2", "B-3"}
    assert [c.id for c in done.claims] == ["CL-1", "CL-2", "CL-3"]
    assert (len(moved), len(widened), len(folded)) == (0, 3, 4)


def test_conflicts_that_share_one_sentence_but_no_pair_stay_apart():
    """B-4 sets SP-13 against SP-20: it shares the sentence SP-13 with the group
    above but no clashing pair, so it is another contradiction."""
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        claim("CL-3", "B-2", "B-2", "month", "SP-11"),
        claim("CL-4", "B-2", "B-2", "day", "SP-13"),
        claim("CL-5", "B-4", "B-4", "day", "SP-13"),
        claim("CL-6", "B-4", "B-4", "week", "SP-20"),
    )
    done, _, _, _ = consolidate_freshness(snap)
    subjects = sorted(c.subject for c in find_conflicts(done))
    assert subjects == ["B-1", "B-4"]
    kept = {c.id: c for c in done.claims}
    assert kept["CL-5"].subject == "B-4" and kept["CL-6"].subject == "B-4"


def strings(value: object):
    """Every string value of a dumped snapshot."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


@pytest.mark.parametrize("run", RUNS)
def test_the_card_holds_one_claim_for_each_distinct_reading(run: str):
    snap = run_recorded(run)
    (conflict,) = [c for c in snap.claim_conflicts if c.attribute == "freshness"]
    by_id = {c.id: c for c in snap.claims}
    readings = [
        (
            c.value.model_dump_json(),
            tuple(sorted(e.ref for e in c.evidence)),
            c.basis,
        )
        for c in (by_id[i] for i, _ in conflict.claims)
    ]
    assert len(readings) == len(set(readings))


@pytest.mark.parametrize("run", RUNS)
def test_every_fold_has_one_note_and_no_claim_reference_dangles(run: str):
    snap = run_recorded(run)
    ids = {c.id for c in snap.claims}
    folded = [f for f in snap.findings if f.rule == "claim.folded"]
    assert folded
    for f in folded:
        assert f.subjects[0] in ids
        assert "folded into " + f.subjects[0] in f.message
    gone = {f.message.split()[2] for f in folded}
    assert not gone & ids
    body = snap.model_dump(mode="json")
    assert not gone & set(strings({**body, "findings": []}))
    assert not gone & {s for f in snap.findings for s in f.subjects}
    assert len(gone) == len(folded)


@pytest.mark.parametrize("run", RUNS)
def test_one_keep_on_the_canonical_claim_resolves_the_card(run: str):
    snap = run_recorded(run)
    conflict = snap.claim_conflicts[0]
    monthly = [
        i
        for i, _ in conflict.claims
        for c in snap.claims
        if c.id == i and "SP-11" in {e.ref for e in c.evidence}
    ]
    assert monthly
    res = ClaimResolution(
        id="RES-1",
        derived_from=(),
        conflict=conflict.id,
        against=conflict.claims,
        outcome="keep",
        keep=monthly[:1],
        new_claims=(),
        reason="the use case wins",
        resolved_by="test",
    )
    after = snap.model_copy(update={"claim_resolutions": (res,)})
    assert resolution_problems(snap, res) == ()
    assert open_conflicts(after) == ()
    held = {i for i in conflict.overlap.items}
    kept = next(c for c in snap.claims if c.id == monthly[0])
    assert set(kept.scope.items) == held


def test_the_same_reading_on_three_beliefs_folds_into_the_lowest_claim():
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        claim("CL-3", "B-2", "B-2", "month", "SP-11"),
        claim("CL-4", "B-2", "B-2", "day", "SP-13"),
        claim("CL-5", "B-3", "B-3", "month", "SP-11"),
        claim("CL-6", "B-3", "B-3", "day", "SP-13"),
    )
    done, moved, widened, folded = consolidate_freshness(snap)
    assert [c.id for c in done.claims] == ["CL-1", "CL-2"]
    assert all(c.scope.items == {"B-1", "B-2", "B-3"} for c in done.claims)
    assert sorted(n[0][0] for n in folded) == ["CL-1"] * 2 + ["CL-2"] * 2
    assert all(n[0][0] not in {"CL-3", "CL-4", "CL-5", "CL-6"} for n in moved + widened)
    (conflict,) = find_conflicts(done)
    assert [i for i, _ in conflict.claims] == ["CL-1", "CL-2"]


def test_readings_with_different_values_never_fold():
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        claim("CL-3", "B-2", "B-2", "month", "SP-11"),
        claim("CL-4", "B-2", "B-2", "week", "SP-13"),
    )
    done, _, _, folded = consolidate_freshness(snap)
    assert [c.id for c in done.claims] == ["CL-1", "CL-2", "CL-4"]
    assert [n[0][0] for n in folded] == ["CL-1"]
    (week,) = [c for c in done.claims if c.id == "CL-4"]
    assert week.value.update_interval.unit == "week"


def test_references_to_a_folded_claim_point_to_the_claim_it_folded_into():
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        claim("CL-3", "B-2", "B-2", "month", "SP-11"),
        claim("CL-4", "B-2", "B-2", "day", "SP-13"),
    )
    seed = snap.findings[:0]
    finding = snap.model_copy(update={"findings": seed})
    cited = ProvenanceRef(kind="claim", ref="CL-3", rev=0)
    other = ProvenanceRef(kind="claim", ref="CL-1", rev=0)
    claims = list(finding.claims)
    claims[3] = claims[3].model_copy(update={"derived_from": (cited, other)})
    finding = finding.model_copy(update={"claims": tuple(claims)})
    done, _, _, _ = consolidate_freshness(finding)
    (kept,) = [c for c in done.claims if c.id == "CL-2"]
    assert kept.derived_from == (ProvenanceRef(kind="claim", ref="CL-1", rev=0),)


def test_a_claim_a_resolution_names_stays():
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        claim("CL-3", "B-2", "B-2", "month", "SP-11"),
        claim("CL-4", "B-2", "B-2", "day", "SP-13"),
    )
    (conflict,) = [c for c in find_conflicts(snap) if c.subject == "B-1"][:1]
    res = ClaimResolution(
        id="RES-1",
        derived_from=(),
        conflict=conflict.id,
        against=(("CL-3", 0), ("CL-4", 0)),
        outcome="keep",
        keep=("CL-3",),
        new_claims=(),
        reason="held",
        resolved_by="test",
    )
    held = snap.model_copy(update={"claim_resolutions": (res,)})
    done, _, _, folded = consolidate_freshness(held)
    assert "CL-3" in {c.id for c in done.claims}
    assert "CL-3" not in {n[0][0] for n in folded}


def test_a_single_conflict_that_repeats_a_reading_folds_it_too():
    scope = ClaimScope(items=frozenset({"B-1", "B-2"}))
    wider = claim("CL-3", "B-1", "B-1", "month", "SP-11").model_copy(
        update={"scope": scope}
    )
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        wider,
    )
    done, moved, widened, folded = consolidate_freshness(snap)
    assert [c.id for c in done.claims] == ["CL-1", "CL-2"]
    assert (moved, widened) == ([], [])
    assert [n[0][0] for n in folded] == ["CL-1"]
    first = done.claims[0]
    assert set(first.scope.items) == {"B-1", "B-2"}
    assert len(find_conflicts(done)) == 1


def test_a_folded_claims_differing_rationale_stays_in_its_finding():
    said = "The sentence gives the cadence as a fixed interval."
    snap = with_claims(
        claim("CL-1", "B-1", "B-1", "month", "SP-11"),
        claim("CL-2", "B-1", "B-1", "day", "SP-13"),
        claim("CL-3", "B-2", "B-2", "month", "SP-11").model_copy(
            update={"rationale": said}
        ),
        claim("CL-4", "B-2", "B-2", "day", "SP-13"),
    )
    done, _, _, folded = consolidate_freshness(snap)
    assert [c.id for c in done.claims] == ["CL-1", "CL-2"]
    kept = {c.id: c for c in done.claims}
    assert kept["CL-1"].rationale is None
    texts = {n[0][0]: n[1] for n in folded}
    assert said in texts["CL-1"]
    assert "rationale" not in texts["CL-2"]


def test_a_folded_claim_with_the_same_rationale_adds_no_text():
    said = "The sentence gives the cadence as a fixed interval."
    both = [
        claim(i, "B-1", "B-1", "month", "SP-11").model_copy(update={"rationale": said})
        for i in ("CL-1", "CL-3")
    ]
    snap = with_claims(both[0], claim("CL-2", "B-1", "B-1", "day", "SP-13"), both[1])
    _, _, _, folded = consolidate_freshness(snap)
    assert [n[0][0] for n in folded] == ["CL-1"]
    assert "rationale" not in folded[0][1]
