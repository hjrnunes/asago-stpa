"""A malformed function need never costs the regions of its action, and a column
written with its label reads as the id it starts with."""

from helpers import FakeAcquirer
from s4_helpers import cond, frozen, judgement, region, replies, run_stage

from asago_stpa.pipeline.schemas.s4 import FunctionNeedOut, Stage4ActionJudgement
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.validators.s4 import (
    JudgeFacts,
    apply_need_gates,
    check_judgement,
    need_rejection,
    strip_context_labels,
)

DOMAINS = {"X-1": ("no", "yes"), "X-6": ("1", "2", "3", "4")}


def need(*refs, context=None, verdict="needed") -> FunctionNeedOut:
    return FunctionNeedOut(
        context=context or (cond("X-1", "no"),),
        function_refs=refs,
        verdict=verdict,
        rationale="because",
    )


GOOD = need("F-1")
BAD = (
    need("F-1", context=(cond("X-9", "no"),)),
    need("F-1", context=(cond("X-1", "maybe"),)),
    need("F-1", context=(cond("X-1"),)),
    need("F-7"),
    need(),
)


def facts(final: bool) -> JudgeFacts:
    return JudgeFacts(
        action="CA-1",
        continuous=False,
        columns=tuple(DOMAINS.items()),
        vulnerabilities=("V-1",),
        functions=("F-1",),
        events=("CA-2",),
        spans=("SP-1",),
        final=final,
    )


def test_a_blank_rationale_is_strict_then_dropped_alone_on_the_last_attempt():
    blank = need("F-1").model_copy(update={"rationale": "  "})
    out = reply_of(GOOD, blank)
    assert any(
        "function_needs.rationale" in p for p in check_judgement(out, facts(False))
    )
    assert check_judgement(out, facts(True)) == ()
    kept, rejected = apply_need_gates(out.function_needs, DOMAINS, ("F-1",))
    assert kept == (GOOD,) and len(out.regions) == 5
    assert [r.label for r in rejected] == ["function_needs[1]"]
    assert rejected[0].reason == "its rationale is blank"


def reply_of(*needs):
    return Stage4ActionJudgement.model_validate_json(
        judgement("CA-1", (region("not_provided"),), needs)
    )


def test_a_label_after_a_known_column_reads_as_the_column():
    out = Stage4ActionJudgement(
        regions=(region("not_provided", (cond("X-6 help center can answer", "1"),)),),
        function_needs=(need("F-1", context=(cond("X-1 identified contact", "no"),)),),
    )
    read, pairs = strip_context_labels(out, DOMAINS)
    assert read.regions[0].context[0].variable_ref == "X-6"
    assert read.function_needs[0].context[0].variable_ref == "X-1"
    assert pairs == (
        ("X-6 help center can answer", "X-6"),
        ("X-1 identified contact", "X-1"),
    )
    assert not [p for p in check_judgement(out, facts(final=False)) if "column" in p]


def test_a_label_after_an_unknown_column_stays_and_fails():
    out = Stage4ActionJudgement(
        regions=(region("not_provided", (cond("X-9 some label", "1"),)),),
        function_needs=(),
    )
    read, pairs = strip_context_labels(out, DOMAINS)
    assert read == out and pairs == ()
    problems = check_judgement(out, facts(final=False))
    assert any("X-9 some label is not a column" in p for p in problems)


def test_each_malformed_need_costs_a_correction_but_not_the_last_attempt():
    for bad in BAD:
        out = reply_of(GOOD, bad)
        asked = check_judgement(out, facts(final=False))
        assert asked and all(p.startswith("function_needs[1]") for p in asked)
        assert check_judgement(out, facts(final=True)) == ()


def test_the_gate_drops_only_the_malformed_needs_and_says_why():
    kept, rejected = apply_need_gates((GOOD, *BAD), DOMAINS, ("F-1",))
    assert kept == (GOOD,)
    assert [r.label for r in rejected] == [f"function_needs[{i}]" for i in range(1, 6)]
    assert [need_rejection(b, DOMAINS, ("F-1",)) for b in BAD] == [
        r.reason for r in rejected
    ]
    assert "X-9 is not a column" in rejected[0].reason
    assert "no value 'maybe'" in rejected[1].reason
    assert "lists no value" in rejected[2].reason
    assert rejected[3].reason == "F-7 is not a system function"
    assert "names at least one function" in rejected[4].reason


def test_a_not_needed_need_with_no_function_stands():
    free = need(verdict="not_needed")
    assert need_rejection(free, DOMAINS, ("F-1",)) is None


def test_a_malformed_need_on_every_attempt_keeps_the_regions_and_the_good_need():
    bad = judgement("CA-1", (region("not_provided"),), (GOOD, BAD[3]))
    key = "stage4_judge_action|CA-1|"
    acquirer = FakeAcquirer(replies({key: [bad, bad, bad]}))
    snap = run_stage(acquirer, snap=frozen(), limits=DEFAULT_LIMITS).snapshot
    assert [u.type for u in snap.ucas if u.action == "CA-1"] == ["not_provided"]
    assert [f.functions for f in snap.function_judgements if f.action == "CA-1"] == [
        ("F-1",)
    ]
    notes = [f for f in snap.findings if f.rule == "uca.gate_rejected"]
    assert any("function_needs[1]" in f.message and "F-7" in f.message for f in notes)
