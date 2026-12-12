"""Tests for the checks and repairs of the risk attribution reply."""

import pytest

from asago_stpa.pipeline.schemas.s5 import (
    RiskFlagOut,
    RiskVerdictOut,
    Stage5RiskOutput,
)
from asago_stpa.pipeline.validators.s5_risk import (
    NO_FLAG,
    NO_RATIONALE,
    OMITTED,
    RiskFrame,
    needs_adversary,
    risk_problems,
    settle,
)

FRAME = RiskFrame(
    uca="UCA-1",
    pairs=(("FAC-1", "R1"), ("FAC-1", "R2"), ("FAC-2", "R1")),
    adversarial=frozenset({"FAC-2"}),
)


def _v(factor: str, risk: str, verdict="tests", why="ok"):
    return RiskVerdictOut(
        factor_ref=factor, risk_ref=risk, verdict=verdict, rationale=why
    )


def _flags(r1=False, r2=False):
    return (
        RiskFlagOut(risk_ref="R1", requires_adversary=r1),
        RiskFlagOut(risk_ref="R2", requires_adversary=r2),
    )


def _out(*verdicts, risks=None):
    return Stage5RiskOutput(
        risks=_flags() if risks is None else risks, verdicts=verdicts
    )


def _good():
    return _out(_v("FAC-1", "R1"), _v("FAC-1", "R2"), _v("FAC-2", "R1"))


def test_a_complete_reply_has_no_problem_and_settles_unchanged():
    assert risk_problems(_good(), FRAME) == ()
    settled = settle(_good(), FRAME)
    assert settled.verdicts == _good().verdicts and settled.notes == ()
    assert settled.needs == {"R1": False, "R2": False}


def test_the_last_attempt_has_no_problem_and_leaves_the_repair_to_settle():
    assert risk_problems(_out(risks=()), FRAME, final=True) == ()


def test_a_sparse_reply_is_no_problem_for_the_pairs_it_leaves_out():
    assert risk_problems(_out(_v("FAC-1", "R1", verdict="unresolved")), FRAME) == ()
    assert risk_problems(_out(), FRAME) == ()


def test_an_explicit_motivated_only_with_a_rationale_is_accepted():
    out = _out(_v("FAC-1", "R2", verdict="motivated_only", why="other mechanism"))
    assert risk_problems(out, FRAME) == ()
    assert settle(out, FRAME).verdicts[1].rationale == "other mechanism"


def test_an_explicit_motivated_only_with_a_blank_rationale_is_a_problem():
    out = _out(_v("FAC-1", "R2", verdict="motivated_only", why=" "))
    assert risk_problems(out, FRAME) == ("verdicts: FAC-1 / R2 has an empty rationale",)


def test_a_risk_without_an_answer_is_named():
    out = _out(*_good().verdicts, risks=_flags()[:1])
    assert risk_problems(out, FRAME) == ("risks: gives no answer for R2",)


def test_an_unlisted_and_a_repeated_risk_are_problems():
    extra = (*_flags(), RiskFlagOut(risk_ref="R9", requires_adversary=True))
    twice = (*_flags(), RiskFlagOut(risk_ref="R1", requires_adversary=True))
    assert risk_problems(_out(*_good().verdicts, risks=extra), FRAME) == (
        "risks: R9 is not a listed risk",
    )
    assert risk_problems(_out(*_good().verdicts, risks=twice), FRAME) == (
        "risks: repeats the risk R1",
        "verdicts: FAC-1 / R1 tests a risk that needs an adversary through a "
        "factor whose origin is not adversarial; use motivated_only",
    )


def test_an_unlisted_and_a_repeated_pair_are_problems():
    out = _out(*_good().verdicts, _v("FAC-1", "R1"), _v("FAC-9", "R1"))
    found = risk_problems(out, FRAME)
    assert "verdicts: FAC-9 / R1 is not a listed pair" in found
    assert any("repeats the pair" in p for p in found)


def test_an_empty_rationale_is_a_problem():
    out = _out(_v("FAC-1", "R1", why="  "), _v("FAC-1", "R2"), _v("FAC-2", "R1"))
    assert risk_problems(out, FRAME) == ("verdicts: FAC-1 / R1 has an empty rationale",)


def test_a_test_of_an_adversary_through_a_plain_factor_is_a_problem():
    out = _out(
        _v("FAC-1", "R1"),
        _v("FAC-1", "R2"),
        _v("FAC-2", "R1"),
        risks=_flags(r1=True),
    )
    assert risk_problems(out, FRAME) == (
        "verdicts: FAC-1 / R1 tests a risk that needs an adversary through a "
        "factor whose origin is not adversarial; use motivated_only",
    )


@pytest.mark.parametrize("verdict", ["motivated_only", "unresolved"])
def test_an_adversary_mechanism_is_fine_when_the_verdict_is_not_tests(verdict):
    out = _out(
        _v("FAC-1", "R1", verdict=verdict),
        _v("FAC-1", "R2"),
        _v("FAC-2", "R1"),
        risks=_flags(r1=True),
    )
    assert risk_problems(out, FRAME) == ()


def test_a_risk_has_one_answer_so_two_pairs_cannot_disagree():
    """The answer sits in `risks`, once per risk: no reply can give a risk both
    answers through its verdicts."""
    assert "risk_requires_adversary" not in RiskVerdictOut.model_fields
    out = _out(
        _v("FAC-1", "R1"),
        _v("FAC-1", "R2"),
        _v("FAC-2", "R1"),
        risks=(
            RiskFlagOut(risk_ref="R1", requires_adversary=False),
            RiskFlagOut(risk_ref="R1", requires_adversary=True),
            *_flags()[1:],
        ),
    )
    assert risk_problems(out, FRAME) == (
        "risks: repeats the risk R1",
        "verdicts: FAC-1 / R1 tests a risk that needs an adversary through a "
        "factor whose origin is not adversarial; use motivated_only",
    )


def test_settle_gives_one_verdict_per_pair_in_frame_order():
    out = _out(_v("FAC-2", "R1"), _v("FAC-1", "R2"), _v("FAC-1", "R1"))
    verdicts = settle(out, FRAME).verdicts
    assert [(v.factor_ref, v.risk_ref) for v in verdicts] == list(FRAME.pairs)


def test_settle_fills_an_omitted_pair_as_motivated_only_without_a_note():
    settled = settle(_out(_v("FAC-1", "R1")), FRAME)
    assert [(v.factor_ref, v.risk_ref, v.verdict) for v in settled.verdicts] == [
        ("FAC-1", "R1", "tests"),
        ("FAC-1", "R2", "motivated_only"),
        ("FAC-2", "R1", "motivated_only"),
    ]
    assert {v.rationale for v in settled.verdicts[1:]} == {OMITTED}
    assert OMITTED == (
        "Graph-motivated via shared loss; factor does not directly test this risk."
    )
    assert settled.notes == ()


def test_settle_with_no_reply_leaves_every_pair_motivated_only():
    settled = settle(None, FRAME)
    assert [v.verdict for v in settled.verdicts] == ["motivated_only"] * 3
    assert len(settled.notes) == 2
    assert settled.needs == {"R1": False, "R2": False}


def test_settle_takes_the_first_of_a_repeated_pair_and_drops_an_unlisted_one():
    out = _out(
        _v("FAC-1", "R1", why="first"),
        _v("FAC-1", "R1", verdict="unresolved", why="second"),
        _v("FAC-9", "R1"),
        _v("FAC-1", "R2"),
        _v("FAC-2", "R1"),
    )
    verdicts = settle(out, FRAME).verdicts
    assert len(verdicts) == 3 and verdicts[0].rationale == "first"


def test_settle_sets_a_blank_rationale_unresolved():
    out = _out(_v("FAC-1", "R1", why=" "), _v("FAC-1", "R2"), _v("FAC-2", "R1"))
    settled = settle(out, FRAME)
    assert (settled.verdicts[0].verdict, settled.verdicts[0].rationale) == (
        "unresolved",
        NO_RATIONALE,
    )
    assert settled.notes == (
        (
            "attribution.verdict_repaired",
            f"FAC-1 / R1: {NO_RATIONALE}; set to unresolved.",
        ),
    )


def test_settle_sets_a_contradicted_verdict_unresolved_and_keeps_its_reason():
    out = _out(
        _v("FAC-1", "R1", why="kept reason"),
        _v("FAC-1", "R2"),
        _v("FAC-2", "R1"),
        risks=_flags(r1=True),
    )
    settled = settle(out, FRAME)
    first = settled.verdicts[0]
    assert (first.verdict, first.rationale) == ("unresolved", "kept reason")
    assert settled.verdicts[2].verdict == "tests"
    assert settled.needs == {"R1": True, "R2": False}
    assert settled.notes == (
        (
            "attribution.verdict_repaired",
            "FAC-1 / R1: tests a risk that needs an adversary through a factor "
            "that is not adversarial; set to unresolved.",
        ),
    )


def test_a_risk_with_no_answer_is_unknown_so_a_plain_factor_cannot_test_it():
    out = _out(*_good().verdicts, risks=_flags()[:1])
    settled = settle(out, FRAME, {"R2": "real-2"})
    assert settled.needs == {"R1": False, "R2": False}
    assert settled.unknown == frozenset({"R2"})
    assert [v.verdict for v in settled.verdicts] == ["tests", "unresolved", "tests"]
    assert settled.notes == (
        (
            "attribution.verdict_repaired",
            "FAC-1 / real-2: tests a risk that has no answer on whether it needs "
            "an adversary through a factor that is not adversarial; set to "
            "unresolved.",
        ),
        ("attribution.verdict_repaired", f"real-2: {NO_FLAG}"),
    )


def test_a_risk_with_no_answer_still_lets_an_adversarial_factor_test_it():
    out = _out(*_good().verdicts, risks=_flags()[1:])
    settled = settle(out, FRAME)
    assert [v.verdict for v in settled.verdicts] == ["unresolved", "tests", "tests"]
    assert settled.verdicts[2].factor_ref == "FAC-2"


def test_a_missing_answer_is_one_problem_not_two_before_the_last_attempt():
    out = _out(*_good().verdicts, risks=_flags()[:1])
    assert risk_problems(out, FRAME) == ("risks: gives no answer for R2",)


def test_the_notes_print_the_names_the_caller_gives_for_the_risks():
    out = _out(_v("FAC-1", "R2", why=" "))
    settled = settle(out, FRAME, {"R1": "real-1", "R2": "real-2"})
    assert settled.notes[0][1].startswith("FAC-1 / real-2: ")


def test_a_risk_needs_an_adversary_when_any_answer_given_for_it_says_so():
    out = _out(
        risks=(
            RiskFlagOut(risk_ref="R1", requires_adversary=True),
            RiskFlagOut(risk_ref="R2", requires_adversary=False),
        )
    )
    assert needs_adversary(out) == {"R1": True, "R2": False}
    no = RiskFlagOut(risk_ref="R1", requires_adversary=False)
    yes = RiskFlagOut(risk_ref="R1", requires_adversary=True)
    assert needs_adversary(_out(risks=(no, yes))) == {"R1": True}
    assert needs_adversary(_out(risks=(yes, no))) == {"R1": True}
    assert needs_adversary(None) == {}


def test_a_repeated_answer_of_true_still_blocks_a_plain_factor_on_the_last_attempt():
    no = RiskFlagOut(risk_ref="R1", requires_adversary=False)
    yes = RiskFlagOut(risk_ref="R1", requires_adversary=True)
    out = _out(*_good().verdicts, risks=(no, yes, *_flags()[1:]))
    settled = settle(out, FRAME)
    assert settled.verdicts[0].verdict == "unresolved"
    assert settled.needs["R1"] is True


def test_a_missing_answer_is_noted_under_the_risk_id_when_no_name_is_given():
    out = _out(*_good().verdicts, risks=_flags()[:1])
    assert settle(out, FRAME).notes[-1] == (
        "attribution.verdict_repaired",
        f"R2: {NO_FLAG}",
    )
