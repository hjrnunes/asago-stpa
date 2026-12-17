"""Stage 1 for a long risk list: the core reply, then one reply per batch."""

from helpers import FakeAcquirer
from s1_helpers import (
    disposition,
    good_stage1,
    payments_snapshot,
    run_stages,
    stages_with,
)

from asago_stpa.inputs.risks import load_risks
from asago_stpa.model.snapshot import Snapshot
from asago_stpa.pipeline.schemas.s1 import (
    ExclusionOut,
    Stage1CoreOutput,
    Stage1DispositionsOutput,
)
from asago_stpa.pipeline.stages.s1_dispositions import (
    CORE_KEY,
    RISK_DISPOSITION_BATCH_SIZE,
    batch_key,
    batches,
)
from asago_stpa.pipeline.stages.s1_purpose import STAGE
from asago_stpa.pipeline.status import completed_stages
from asago_stpa.pipeline.validators import s1 as rules

STAGES = stages_with(STAGE)
CORE = CORE_KEY.text()
SPANS = frozenset(f"SP-{n}" for n in range(1, 15))


def risk_cards(count: int):
    raw = {
        "risks": [
            {
                "risk_id": f"R{n}",
                "risk_name": f"Topic {n}",
                "risk_description": f"Something goes wrong in area {n}.",
                "evidence": [
                    {
                        "text": "Anyone can write in.",
                        "document": "use-case",
                        "section": "intro",
                    }
                ],
            }
            for n in range(1, count + 1)
        ]
    }
    return load_risks(raw)[0]


def long_snapshot(count: int) -> Snapshot:
    snap = payments_snapshot()
    return snap.model_copy(
        update={"input": snap.input.model_copy(update={"risks": risk_cards(count)})}
    )


def core_reply() -> str:
    full = good_stage1()
    held = {n: getattr(full, n) for n in Stage1CoreOutput.model_fields}
    return Stage1CoreOutput(**held).model_dump_json()


def batch_reply(risks, loss="L1", skip=()) -> str:
    return Stage1DispositionsOutput(
        risk_dispositions=tuple(disposition(r, loss) for r in risks if r not in skip)
    ).model_dump_json()


def aliases(first: int, last: int) -> tuple[str, ...]:
    return tuple(f"RK-{n}" for n in range(first, last + 1))


def scripted(count: int, **overrides) -> tuple[dict, tuple]:
    groups = batches(aliases(1, count))
    replies = {CORE: [core_reply()]}
    for n, group in enumerate(groups, 1):
        replies[batch_key(n).text()] = [batch_reply(group)]
    replies.update(overrides)
    return replies, groups


def test_a_list_within_the_batch_size_takes_the_single_call_path():
    acquirer = FakeAcquirer(
        {"stage1_purpose|doc-use-case|": [good_stage1().model_dump_json()]}
    )
    result = run_stages(acquirer, STAGES)
    assert [r.children[0] for r in acquirer.requests] == [
        "stage1_purpose|doc-use-case|"
    ]
    assert "every one needs a disposition" in acquirer.requests[0].user
    assert 1 in completed_stages(result.snapshot)


def test_a_list_at_the_batch_size_is_not_split():
    snap = long_snapshot(RISK_DISPOSITION_BATCH_SIZE)
    risks = aliases(1, RISK_DISPOSITION_BATCH_SIZE)
    out = good_stage1().model_copy(
        update={"risk_dispositions": tuple(disposition(r, "L1") for r in risks)}
    )
    acquirer = FakeAcquirer({"stage1_purpose|doc-use-case|": [out.model_dump_json()]})
    run_stages(acquirer, STAGES, snap=snap)
    assert len(acquirer.requests) == 1


def test_batches_are_ordered_even_and_at_most_the_size():
    held = batches(aliases(1, 150))
    assert [len(b) for b in held] == [50, 50, 50]
    assert held[0][0] == "RK-1" and held[2][-1] == "RK-150"
    held = batches(aliases(1, 151))
    assert [len(b) for b in held] == [38, 38, 38, 37]
    assert sum(held, ()) == aliases(1, 151)


def test_a_long_list_asks_the_core_then_one_call_per_batch():
    snap = long_snapshot(150)
    replies, groups = scripted(150)
    acquirer = FakeAcquirer(replies)
    result = run_stages(acquirer, STAGES, snap=snap)
    asked = [r.children[0] for r in acquirer.requests]
    assert asked[0] == CORE and sorted(asked[1:]) == [
        batch_key(n).text() for n in (1, 2, 3)
    ]
    core = acquirer.requests[0]
    assert "do not write risk_dispositions" in core.system
    assert "RK-150: Topic 150" in core.user and "area 150" not in core.user
    by_key = {r.children[0]: r for r in acquirer.requests}
    first = by_key[batch_key(1).text()].user
    assert "RK-50: Topic 50." in first and "RK-51:" not in first
    assert "L1: Money leaves the account" in first
    assert result.requests == 4 and 1 in completed_stages(result.snapshot)


def test_the_batches_merge_in_input_order():
    snap = long_snapshot(150)
    groups = batches(aliases(1, 150))
    shuffled = tuple(reversed(groups[1]))
    replies, _ = scripted(150, **{batch_key(2).text(): [batch_reply(shuffled)]})
    result = run_stages(FakeAcquirer(replies), STAGES, snap=snap)
    held = result.snapshot.risk_dispositions
    assert [d.risk for d in held] == [f"R{n}" for n in range(1, 151)]
    assert [d.id for d in held][:2] == ["RD-1", "RD-2"]
    assert all(d.losses == ("L-1",) for d in held)
    assert result.snapshot.losses[0].from_risks == tuple(f"R{n}" for n in range(1, 151))


def test_a_batch_that_misses_a_risk_is_asked_again_alone():
    snap = long_snapshot(150)
    groups = batches(aliases(1, 150))
    key = batch_key(2).text()
    replies, _ = scripted(
        150, **{key: [batch_reply(groups[1], skip=("RK-77",)), batch_reply(groups[1])]}
    )
    acquirer = FakeAcquirer(replies)
    result = run_stages(acquirer, STAGES, snap=snap)
    again = [r for r in acquirer.requests if r.children[0] == key]
    assert len(again) == 2 and "missing RK-77" in again[1].user
    assert [r.children[0] for r in acquirer.requests].count(CORE) == 1
    assert result.requests == 5
    assert len(result.snapshot.risk_dispositions) == 150


def test_a_batch_that_stays_invalid_stops_the_stage():
    snap = long_snapshot(150)
    groups = batches(aliases(1, 150))
    key = batch_key(3).text()
    replies, _ = scripted(150, **{key: [batch_reply(groups[2], skip=("RK-120",))]})
    result = run_stages(FakeAcquirer(replies), STAGES, snap=snap)
    assert 1 not in completed_stages(result.snapshot)
    assert result.snapshot.risk_dispositions == ()


def test_a_core_that_names_an_unknown_excluded_risk_is_rejected():
    full = good_stage1()
    core = Stage1CoreOutput(
        **{n: getattr(full, n) for n in Stage1CoreOutput.model_fields}
    )
    exclusion = core.scope.exclusions
    assert rules.core_problems(core, SPANS, ("RK-1",)) == ()
    bad = core.scope.model_copy(
        update={
            "exclusions": (
                *exclusion,
                _exclusion("RK-9"),
            )
        }
    )
    problems = rules.core_problems(
        core.model_copy(update={"scope": bad}), SPANS, ("RK-1",)
    )
    assert problems == ("scope.exclusions names unknown risks RK-9.",)


def _exclusion(risk: str):
    return ExclusionOut(
        text="Out", reason="Not in scope.", risk_ids=(risk,), spans=("SP-2",)
    )


def test_a_batch_follows_the_exclusions_and_the_established_losses():
    batch = ("RK-1", "RK-2")
    out = Stage1DispositionsOutput(
        risk_dispositions=(
            disposition("RK-1", "L9"),
            disposition("RK-2", status="outside_boundary", reason="Out of scope."),
        )
    )
    found = rules.batch_problems(out, SPANS, batch, ("L1", "L2"), frozenset())
    assert any("L9" in p and "L1, L2" in p for p in found)
    assert (
        "RK-2 is not listed in scope.exclusions, so its status must be expressed."
        in found
    )
    held = rules.batch_problems(out, SPANS, batch, ("L1", "L9"), frozenset({"RK-2"}))
    assert held == ()


def test_a_batch_may_not_name_a_risk_of_another_batch():
    out = Stage1DispositionsOutput(
        risk_dispositions=(disposition("RK-1", "L1"), disposition("RK-9", "L1"))
    )
    found = rules.batch_problems(out, SPANS, ("RK-1",), ("L1",), frozenset())
    assert found == ("risk_dispositions names unknown risks RK-9",)


def test_a_batch_may_leave_the_status_of_a_listed_risk_to_the_scope():
    out = Stage1DispositionsOutput(risk_dispositions=(disposition("RK-1", "L1"),))
    found = rules.batch_problems(out, SPANS, ("RK-1",), ("L1",), frozenset({"RK-1"}))
    assert found == ()


def test_a_listed_risk_is_outside_the_boundary_whatever_the_batch_said():
    exclusions = (
        ExclusionOut(
            text="Out",
            reason="Not in scope.",
            risk_ids=("RK-1", "RK-3"),
            spans=("SP-2",),
        ),
    )
    merged = rules.merged_batches(
        (("RK-1", "RK-2", "RK-3"),),
        (
            Stage1DispositionsOutput(
                risk_dispositions=(
                    disposition("RK-1", "L1"),
                    disposition("RK-2", "L1"),
                    disposition("RK-3", status="outside_boundary", reason="Mine."),
                )
            ),
        ),
        exclusions,
    )
    first, second, third = merged
    assert (first.status, first.loss_refs, first.reason) == (
        "outside_boundary",
        (),
        "Not in scope.",
    )
    assert (second.status, second.loss_refs) == ("expressed", ("L1",))
    assert (third.status, third.reason) == ("outside_boundary", "Mine.")


def test_a_long_list_settles_listed_risks_without_asking_again():
    snap = long_snapshot(150)
    core = Stage1CoreOutput.model_validate_json(core_reply())
    scope = core.scope.model_copy(update={"exclusions": (_exclusion("RK-3"),)})
    held = core.model_copy(update={"scope": scope}).model_dump_json()
    replies, _ = scripted(150, **{CORE: [held]})
    acquirer = FakeAcquirer(replies)
    result = run_stages(acquirer, STAGES, snap=snap)
    assert result.requests == 4 and 1 in completed_stages(result.snapshot)
    third = result.snapshot.risk_dispositions[2]
    assert (third.risk, third.status, third.losses) == ("R3", "outside_boundary", ())
