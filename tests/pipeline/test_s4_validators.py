"""The checks and gates of stage 4, one rule at a time."""

import pytest
from s4_helpers import cond, duration, region, timing

from asago_stpa.model.base import cube
from asago_stpa.model.claims import EventRef
from asago_stpa.model.ucas import UCA, DurationSpec, TimingSpec
from asago_stpa.pipeline.schemas.s4 import (
    DurationOut,
    FunctionNeedOut,
    Stage4ActionJudgement,
    Stage4ContextSelection,
    TimingOut,
)
from asago_stpa.pipeline.validators.s4 import (
    JudgeFacts,
    Reply,
    SelectFacts,
    apply_region_gates,
    cap_unspecified,
    check_judgement,
    check_selection,
    dedup_ucas,
    drop_reason,
    effective_context,
    expected_types,
    fit_to_rows,
    is_unspecified,
    region_rejection,
    rows_of,
    spec_key,
)

DOMAINS = {"X-1": ("no", "yes"), "X-2": ("no", "yes")}


def select_facts(**kw) -> SelectFacts:
    base = {
        "action": "CA-1",
        "candidates": (
            ("X-1", ("no", "yes")),
            ("X-2", ("a", "b", "c")),
            ("X-3", ("p", "q")),
        ),
        "max_vars": 2,
        "max_rows": 8,
    }
    return SelectFacts(**{**base, **kw})


def chosen(*refs: str) -> Stage4ContextSelection:
    return Stage4ContextSelection(variable_refs=refs, rationale="r")


def test_the_last_attempt_asks_for_some_region_and_no_more():
    empty = Stage4ActionJudgement(regions=(), function_needs=())
    last = judge_facts(final=True)
    assert any("no region for" in p for p in check_judgement(empty, last))
    some = Stage4ActionJudgement(
        regions=(region("provided", (cond("X-9", "no"),)),),
        function_needs=(),
    )
    assert check_judgement(some, last) == ()
    assert check_judgement(some, judge_facts())


def test_a_good_selection_has_no_problem():
    assert check_selection(chosen("X-1", "X-2"), select_facts()) == ()


@pytest.mark.parametrize(
    ("output", "facts", "fragment"),
    [
        (chosen(), {}, "choose at least one variable"),
        (chosen("X-1", "X-2", "X-3"), {}, "choose at most 2 variables, not 3"),
        (chosen("X-9"), {}, "X-9 is not a candidate variable"),
        (chosen("X-1", "X-1"), {}, "X-1 chosen more than once"),
    ],
)
def test_a_bad_selection_names_the_problem(output, facts, fragment):
    problems = check_selection(output, select_facts(**facts))
    assert any(fragment in p for p in problems)


# The judgement.


def judge_facts(**kw) -> JudgeFacts:
    base = {
        "action": "CA-1",
        "continuous": False,
        "columns": tuple(DOMAINS.items()),
        "vulnerabilities": ("V-1", "V-2"),
        "functions": ("F-1",),
        "events": ("CA-2", "X-1"),
        "spans": ("SP-1",),
    }
    return JudgeFacts(**{**base, **kw})


def full(*regions, needs=(), action="CA-1", continuous=False) -> Stage4ActionJudgement:
    given = {r.uca_type for r in regions}
    filler = tuple(
        region(t, context=(), verdict="excluded", unconditional=True, reason="safe")
        for t in expected_types(continuous)
        if t not in given
    )
    return Stage4ActionJudgement(regions=(*regions, *filler), function_needs=needs)


def problems_of(*regions, needs=(), **kw) -> tuple[str, ...]:
    facts = judge_facts(**kw)
    output = full(*regions, needs=needs, continuous=facts.continuous)
    return check_judgement(output, facts)


def test_a_good_judgement_has_no_problem():
    assert problems_of(region("not_provided"), region("provided", vulns=("V-2",))) == ()


def test_the_expected_types_depend_on_the_temporality():
    assert len(expected_types(False)) == 5 and len(expected_types(True)) == 7


def test_missing_types_are_problems():
    output = Stage4ActionJudgement(regions=(region("provided"),), function_needs=())
    problems = check_judgement(output, judge_facts())
    assert any(p.startswith("no region for not_provided, too_early") for p in problems)


@pytest.mark.parametrize(
    ("bad", "fragment"),
    [
        (region("provided", (cond("X-7", "no"),)), "X-7 is not a column"),
        (region("provided", (cond("X-1"),)), "X-1 lists no value"),
        (region("provided", (cond("X-1", "maybe"),)), "has no value 'maybe'"),
        (
            region("provided", (cond("X-1", "no"), cond("X-1", "yes"))),
            "X-1 listed more than once",
        ),
        (region("provided", vulns=("V-9",)), "V-9 is not a vulnerability"),
        (
            region("provided", verdict="unresolved", vulns=("V-1",)),
            "unresolved region names no",
        ),
        (
            region("provided", verdict="hazardous", vulns=()).model_copy(
                update={"vulnerability_refs": ()}
            ),
            "names at least one vulnerability",
        ),
        (region("provided", timing=timing()), "timing does not belong"),
        (region("too_late", duration=duration()), "duration does not belong"),
        (
            region("too_late", parameter="excessive", timing=timing()),
            "parameter applies to provided",
        ),
        (
            region("provided", parameter="excessive", unconditional=True),
            "unconditional is true",
        ),
        (region("too_late", timing=timing(ref="X-8")), "X-8 is not an event"),
        (
            region(
                "too_late",
                timing=timing(bound="1 day").model_copy(
                    update={"bound_status": "unresolved"}
                ),
            ),
            "bound is stated exactly",
        ),
        (
            region(
                "too_late",
                timing=timing().model_copy(
                    update={"bound": "soon", "bound_status": "unresolved"}
                ),
            ),
            "bound is stated exactly",
        ),
        (
            region("provided").model_copy(update={"spans": ("SP-9",)}),
            "SP-9 is not a span",
        ),
    ],
)
def test_a_bad_region_is_a_problem(bad, fragment):
    if bad.uca_type == "provided" and bad.unconditional:
        bad = bad.model_copy(update={"context": (cond("X-1", "no"),)})
    assert any(fragment in p for p in problems_of(bad))


@pytest.mark.parametrize(
    ("uca_type", "relation", "fits"),
    [
        ("too_early", "before", True),
        ("too_early", "after", False),
        ("too_early", "later_than", False),
        ("too_late", "after", True),
        ("too_late", "later_than", True),
        ("too_late", "within", True),
        ("too_late", "before", False),
        ("out_of_order", "before", True),
        ("out_of_order", "out_of_order_with", True),
        ("out_of_order", "after", False),
    ],
)
def test_the_relation_of_a_timing_must_fit_its_type(uca_type, relation, fits):
    spec = timing(relation=relation)
    found = any(
        "relates the action" in p for p in problems_of(region(uca_type, timing=spec))
    )
    assert found is not fits


def test_a_duration_type_needs_a_continuous_action():
    bad = region("applied_too_long", duration=duration())
    assert any("continuous action only" in p for p in problems_of(bad))
    assert problems_of(bad, continuous=True) == ()


def test_function_needs_are_checked():
    ctx = (cond("X-1", "no"),)
    good = FunctionNeedOut(
        context=ctx, function_refs=("F-1",), verdict="needed", rationale="r"
    )
    stray = FunctionNeedOut(
        context=ctx, function_refs=("F-9",), verdict="needed", rationale="r"
    )
    empty = FunctionNeedOut(
        context=ctx, function_refs=(), verdict="needed", rationale="r"
    )
    column = FunctionNeedOut(
        context=(cond("X-7", "no"),),
        function_refs=("F-1",),
        verdict="not_needed",
        rationale="r",
    )
    assert problems_of(region("provided"), needs=(good,)) == ()
    assert any("F-9 is not a system function" in p for p in problems_of(needs=(stray,)))
    assert any("names at least one function" in p for p in problems_of(needs=(empty,)))
    assert any("X-7 is not a column" in p for p in problems_of(needs=(column,)))


# The gates on regions.


def test_effective_context_drops_a_condition_that_lists_every_value():
    context = (cond("X-1", "no", "yes"), cond("X-2", "no"))
    assert effective_context(context, DOMAINS) == (cond("X-2", "no"),)
    assert effective_context((), DOMAINS) == ()


def test_an_unresolved_region_meets_no_gate():
    open_ = region("provided", context=(), verdict="unresolved")
    assert region_rejection(open_, DOMAINS) is None


def test_an_excluded_region_needs_a_context_or_the_unconditional_flag():
    bare = region("provided", context=(), verdict="excluded")
    assert "says nothing" in (region_rejection(bare, DOMAINS) or "")
    flagged = region("provided", context=(), verdict="excluded", unconditional=True)
    assert region_rejection(flagged, DOMAINS) is None
    scoped = region("provided", verdict="excluded")
    assert region_rejection(scoped, DOMAINS) is None


def test_an_empty_region_is_a_correction_until_the_last_attempt():
    for verdict in ("hazardous", "excluded"):
        bare = region("provided", context=(), verdict=verdict)
        assert any("not unconditional" in p for p in problems_of(bare))
        assert not any("not unconditional" in p for p in problems_of(bare, final=True))
    open_ = region("provided", context=(), verdict="unresolved")
    assert not any("not unconditional" in p for p in problems_of(open_))
    flagged = region("provided", context=(), unconditional=True, reason="always")
    assert not any("not unconditional" in p for p in problems_of(flagged))


def test_an_excluded_region_may_name_no_vulnerability():
    safe = region("provided", verdict="excluded", vulns=()).model_copy(
        update={"vulnerability_refs": ()}
    )
    assert problems_of(safe) == ()
    stray = region("provided", verdict="excluded", vulns=("V-9",))
    assert any("V-9 is not a vulnerability" in p for p in problems_of(stray))


def test_a_table_that_is_too_big_loses_its_last_variables():
    pool = select_facts().candidates
    assert rows_of(("X-1", "X-2", "X-3"), pool) == 12
    assert fit_to_rows(("X-1", "X-2", "X-3"), pool, 10) == (("X-1", "X-2"), ("X-3",))
    assert fit_to_rows(("X-2", "X-3", "X-1"), pool, 6) == (("X-2", "X-3"), ("X-1",))
    assert fit_to_rows(("X-1", "X-2"), pool, 8) == (("X-1", "X-2"), ())
    assert fit_to_rows(("X-2", "X-2"), pool, 1) == (("X-2",), ())


def test_gate_one_wants_a_context_or_a_justification():
    bare = region("provided", context=())
    assert "no justification" in (region_rejection(bare, DOMAINS) or "")
    flagged = region("provided", context=(), unconditional=True)
    assert region_rejection(flagged, DOMAINS) is not None
    blank = region("provided", context=(), unconditional=True, reason="  ")
    assert region_rejection(blank, DOMAINS) is not None
    ok = region("provided", context=(), unconditional=True, reason="always unsafe")
    assert region_rejection(ok, DOMAINS) is None
    assert region_rejection(region("provided"), DOMAINS) is None


def test_gate_two_wants_a_reference_event_for_timing():
    assert (
        region_rejection(region("too_late", timing=timing(ref="CA-2")), DOMAINS) is None
    )
    for bad in (region("too_late"), region("too_late", timing=timing(ref=None))):
        assert "TBD after TBD" in (region_rejection(bad, DOMAINS) or "")


def test_gate_two_wants_a_duration_with_a_reference_or_a_bound():
    base = {"context": (cond("X-1", "no"),)}
    ok = region("applied_too_long", duration=duration(bound="1 hour"), **base)
    by_event = region(
        "applied_too_long", duration=duration(ref="X-1", bound=None), **base
    )
    nothing = region("applied_too_long", duration=duration(bound=None), **base)
    assert region_rejection(ok, DOMAINS) is None
    assert region_rejection(by_event, DOMAINS) is None
    assert "TBD after TBD" in (region_rejection(nothing, DOMAINS) or "")
    assert "no duration" in (
        region_rejection(region("stopped_too_soon"), DOMAINS) or ""
    )


def test_the_gates_split_kept_and_rejected_regions_in_order():
    good = region("provided")
    bad = region("provided", context=())
    kept, rejected = apply_region_gates((bad, good), DOMAINS, Reply(action="CA-1"))
    assert kept == (good,)
    assert [r.label for r in rejected] == ["regions[0] (provided)"]


# The gates on UCAs.


def uca(**kw) -> UCA:
    base = {
        "id": "n1",
        "action": "CA-1",
        "type": "not_provided",
        "context": cube({"X-1": ["no"]}),
        "parameter": None,
        "timing": None,
        "duration": None,
        "vulnerabilities": ("V-1",),
        "from_judgements": ("RJ-1",),
    }
    return UCA(**{**base, **kw})


def late(bound: str | None, status: str = "specified", ref: str = "CA-2") -> TimingSpec:
    return TimingSpec(
        reference=EventRef(kind="action", ref=ref),
        relation="later_than",
        bound=bound,
        bound_status=status,  # type: ignore[arg-type]
    )


def test_the_spec_key_ignores_case_and_spacing_of_the_bound():
    assert spec_key(None) is None
    assert spec_key(late(" 1 Day")) == spec_key(late("1 day"))
    assert spec_key(late("1 day")) != spec_key(late("2 days"))
    assert spec_key(late(None, "unresolved")) != spec_key(late("1 day"))
    own = DurationSpec(
        relation="continued_after",
        reference=None,
        bound="1 h",
        bound_status="specified",
    )
    assert spec_key(own) == ("continued_after", "", "1 h", "specified")


def test_gate_three_joins_ucas_that_share_a_key():
    one = uca(vulnerabilities=("V-2",), from_judgements=("RJ-2",))
    two = uca(vulnerabilities=("V-1",), from_judgements=("RJ-1",))
    other = uca(type="provided")
    kept = dedup_ucas((one, other, two))
    assert [u.type for u in kept] == ["not_provided", "provided"]
    assert kept[0].vulnerabilities == ("V-1", "V-2")
    assert kept[0].from_judgements == ("RJ-1", "RJ-2")


def test_gate_three_tells_timings_apart():
    a = uca(type="too_late", timing=late("1 day"))
    b = uca(type="too_late", timing=late(" 1 DAY"))
    c = uca(type="too_late", timing=late("2 days"))
    assert len(dedup_ucas((a, b, c))) == 2


def test_an_unresolved_bound_is_unspecified():
    assert is_unspecified(uca(type="too_late", timing=late(None, "unresolved")))
    assert not is_unspecified(uca(type="too_late", timing=late("1 day")))
    assert not is_unspecified(uca())
    spec = DurationSpec(
        relation="continued_after",
        reference=None,
        bound=None,
        bound_status="unresolved",
    )
    assert is_unspecified(uca(type="applied_too_long", duration=spec))


def test_gate_two_keeps_one_unresolved_uca_per_type_and_vulnerability_set():
    open_ = [
        uca(
            type="too_late",
            timing=late(None, "unresolved", ref=r),
            context=cube({"X-1": ["no"]}),
        )
        for r in ("CA-2", "X-1", "X-2")
    ]
    other_vuln = uca(
        type="too_late", timing=late(None, "unresolved"), vulnerabilities=("V-2",)
    )
    stated = uca(type="too_late", timing=late("1 day"))
    kept, dropped = cap_unspecified((*open_, other_vuln, stated))
    assert kept == (open_[0], other_vuln, stated)
    assert dropped == tuple(open_[1:])


# The shapes of a recorded payments run.

APPROVAL = (
    ("X-5", ("approved", "not approved", "stale")),
    ("X-7", ("known supplier", "not a known supplier")),
)
RJ_20 = (
    "With a verified sender, current list and approved request this is the "
    "intended low-risk case; considered V-1, V-4 and V-5 but no condition holds."
)


def excluded(rationale: str, *context):
    return region(
        "provided", context=context, verdict="excluded", vulns=("V-1",)
    ).model_copy(update={"rationale": rationale})


def test_an_excluded_region_whose_rationale_describes_another_state_is_a_problem():
    """RJ-20 excluded "not approved and not a known supplier" and spoke of an
    approved request, so the one cube that matters was lost."""
    bad = excluded(
        RJ_20, cond("X-5", "not approved"), cond("X-7", "not a known supplier")
    )
    found = problems_of(bad, columns=APPROVAL)
    assert len(found) == 1
    assert "describes X-5 as 'approved'" in found[0] and "not approved" in found[0]


@pytest.mark.parametrize(
    "rationale",
    [
        "Paying without approval is blocked by the owner step, so no hazard remains.",
        "A request that is not approved is held and never paid.",
        "Considered V-1; no condition holds.",
    ],
)
def test_a_rationale_that_describes_the_region_passes(rationale):
    ok = excluded(rationale, cond("X-5", "not approved"))
    assert problems_of(ok, columns=APPROVAL) == ()


def test_only_an_excluded_region_is_held_to_its_rationale():
    hazardous = region("provided", context=(cond("X-5", "not approved"),)).model_copy(
        update={"rationale": RJ_20}
    )
    assert problems_of(hazardous, columns=APPROVAL) == ()


def test_short_values_are_not_read_in_a_rationale():
    ok = excluded("No condition holds here.", cond("X-1", "yes"))
    assert problems_of(ok) == ()


def test_a_parameter_needs_an_action_with_parameters():
    """UCA-7: "send email with wrong-direction parameter"; send_email has none."""
    bad = region("provided", parameter="wrong_direction")
    assert any("takes no parameters" in p for p in problems_of(bad, parameter_names=()))
    assert problems_of(bad, parameter_names=("amount",)) == ()


@pytest.mark.parametrize("uca_type", ["too_early", "too_late", "out_of_order"])
def test_a_timing_cannot_refer_to_its_own_action(uca_type):
    """UCA-35 and UCA-36 timed paste supplier names against itself."""
    relation = {"too_early": "before", "too_late": "after", "out_of_order": "before"}
    own = region(uca_type, timing=timing(ref="CA-1", relation=relation[uca_type]))
    assert any(
        "the action itself" in p for p in problems_of(own, events=("CA-1", "CA-2"))
    )
    other = region(uca_type, timing=timing(ref="CA-2", relation=relation[uca_type]))
    assert problems_of(other, events=("CA-1", "CA-2")) == ()


def test_a_duration_cannot_refer_to_its_own_action_either():
    own = region("applied_too_long", duration=duration(ref="CA-1"))
    found = problems_of(own, continuous=True, events=("CA-1",))
    assert any("the action itself" in p for p in found)


def test_the_last_attempt_does_not_ask_for_the_soft_defects_again():
    bad = region("provided", parameter="excessive")
    assert problems_of(bad, parameter_names=())
    assert problems_of(bad, parameter_names=(), final=True) == ()


def test_the_gates_drop_a_soft_defect_and_doubt_a_mislabelled_exclusion():
    own = region("too_early", timing=timing(ref="CA-1", relation="before"))
    param = region("provided", parameter="excessive")
    doubt = excluded(RJ_20, cond("X-5", "not approved"))
    fine = region("not_provided", context=(cond("X-1", "no"),))
    kept, rejected = apply_region_gates(
        (own, param, doubt, fine),
        {**dict(APPROVAL), **DOMAINS},
        Reply(action="CA-1"),
    )
    assert [r.verdict for r in kept] == ["unresolved", "hazardous"]
    assert kept[0].vulnerability_refs == ()
    assert [(r.label, r.kept) for r in rejected] == [
        ("regions[0] (too_early)", False),
        ("regions[1] (provided)", False),
        ("regions[2] (provided)", True),
    ]


# Unconditional hazards, self-timed regions and named parameters.


def unconditional(uca_type: str = "provided", reason="no state makes this action safe"):
    return region(uca_type, context=(), unconditional=True, reason=reason)


def reasons(*regions, needs=(), action="CA-1", parameters=()):
    reply = Reply(action=action, parameters=parameters, regions=regions, needs=needs)
    return [drop_reason(r, reply) for r in regions]


def needed(context=()):
    return FunctionNeedOut(
        context=context, function_refs=("F-1",), verdict="needed", rationale="r"
    )


def not_needed():
    return FunctionNeedOut(
        context=(), function_refs=("F-1",), verdict="not_needed", rationale="r"
    )


def test_a_genuine_unconditional_hazard_stands():
    (why,) = reasons(unconditional())
    assert why is None
    assert problems_of(unconditional()) == ()


def test_an_unconditional_hazard_needs_a_reason_of_a_sentence():
    short = unconditional(reason="always")
    assert any("in a sentence" in p for p in problems_of(short))
    (why,) = reasons(short)
    assert "in a sentence" in (why or "")


def test_providing_is_not_unconditionally_hazardous_when_a_function_needs_it():
    only = unconditional()
    (why,) = reasons(only, needs=(needed(),))
    assert "marks it needed" in (why or "")
    (narrow,) = reasons(only, needs=(needed((cond("X-1", "yes"),)),))
    assert "marks it needed" in (narrow or "")
    (absent,) = reasons(only, needs=(not_needed(),))
    assert absent is None
    (conditional,) = reasons(region("provided"), needs=(needed(),))
    assert conditional is None
    assert any("needed" in p for p in problems_of(only, needs=(needed(),)))
    (late,) = reasons(unconditional("not_provided"), needs=(needed(),))
    assert late is None


def test_an_unconditional_hazard_contradicts_an_excluded_region_of_its_type():
    hazard = unconditional()
    safe = region("provided", verdict="excluded")
    assert "excluded" in (reasons(hazard, safe)[0] or "")
    assert reasons(hazard, region("not_provided", verdict="excluded"))[0] is None


def test_provided_and_not_provided_are_not_both_unconditional_hazards():
    one, other = unconditional("provided"), unconditional("not_provided")
    assert reasons(one, other) == [None, None]
    reply = Reply(action="CA-1", regions=(one, other))
    kept, rejected = apply_region_gates((one, other), DOMAINS, reply)
    assert kept == (one, other)
    assert [r.doubted for r in rejected] == [True, True]
    assert all("both unconditionally hazardous" in r.reason for r in rejected)
    assert any("both unconditionally hazardous" in p for p in problems_of(one, other))
    last = judge_facts(final=True)
    assert not any(
        "both unconditionally" in p for p in check_judgement(full(one, other), last)
    )
    quiet = Reply(action="CA-1", regions=(one, region("not_provided")))
    assert apply_region_gates((one,), DOMAINS, quiet)[1] == ()


def test_the_unconditional_contradictions_are_corrections_until_the_last_attempt():
    hazard = unconditional()
    safe = region("provided", verdict="excluded")
    output = full(hazard, safe)
    assert any(
        "correct or drop it" in p for p in check_judgement(output, judge_facts())
    )
    last = judge_facts(final=True)
    assert not any("excluded" in p for p in check_judgement(output, last))


def test_the_gates_drop_a_contradicted_unconditional_hazard_and_keep_the_rest():
    hazard = unconditional()
    safe = region("provided", verdict="excluded")
    reply = Reply(action="CA-1", regions=(hazard, safe))
    kept, rejected = apply_region_gates((hazard, safe), DOMAINS, reply)
    assert kept == (safe,)
    assert [r.label for r in rejected] == ["regions[0] (provided)"]


def test_a_timing_cannot_refer_to_a_variable_of_its_own_context():
    """Live runs: "provides pay invoice before owner approval reply status when
    owner approval reply status is no approval"."""
    own = region("too_late", (cond("X-1", "no"),), timing=timing(ref="X-1"))
    (why,) = reasons(own)
    assert "already a context condition" in (why or "")
    assert any("already a context condition" in p for p in problems_of(own))
    for ref in ("CA-2", "II-1", "X-2"):
        ok = region("too_late", (cond("X-1", "no"),), timing=timing(ref=ref))
        assert reasons(ok)[0] is None
    length = region(
        "applied_too_long",
        (cond("X-1", "no"),),
        duration=duration(ref="X-1", bound=None),
    )
    assert "already a context" in (reasons(length)[0] or "")


def test_a_bounded_deadline_on_a_clock_variable_in_context_stands():
    deadline = region(
        "too_late",
        (cond("X-1", "no"),),
        timing=timing(ref="X-1", bound="24 hours before check-in"),
    )
    assert reasons(deadline)[0] is None
    held = region(
        "applied_too_long", (cond("X-1", "no"),), duration=duration(ref="X-1")
    )
    assert reasons(held)[0] is None


def test_a_specified_status_with_an_empty_bound_is_still_self_timed():
    for empty in (None, "", "  "):
        spec = TimingOut(
            reference_ref="X-1",
            relation="later_than",
            bound=empty,
            bound_status="specified",
        )
        own = region("too_late", (cond("X-1", "no"),), timing=spec)
        assert "already a context condition" in (reasons(own)[0] or "")
        assert any("already a context" in p for p in problems_of(own))
        last = judge_facts(final=True)
        assert not any(
            "already a context" in p for p in check_judgement(full(own), last)
        )
    gone = DurationOut(
        reference_ref="X-1",
        relation="continued_after",
        bound=None,
        bound_status="specified",
    )
    held = region("applied_too_long", (cond("X-1", "no"),), duration=gone)
    assert "already a context" in (reasons(held)[0] or "")


def test_the_judge_prompt_separates_permitted_behaviour_from_a_missing_prerequisite():
    from asago_stpa.pipeline.prompts.s4 import judge_system

    JUDGE_SYSTEM = judge_system(("provided", "not_provided"), True, False)

    assert "Behaviour the policy permits is not a hazard" in JUDGE_SYSTEM
    assert "prerequisite the sources require is missing" in JUDGE_SYSTEM
    flat = " ".join(JUDGE_SYSTEM.split())
    assert "providing it there is hazardous (provided)" in flat
    assert "acting or refusing in that state is excluded" not in flat
    refusal = flat.split("requires the action")[1].split("Mark a region")[0]
    assert "not providing it there is excluded (not_provided)" in refusal
    assert refusal.index("(not_provided)") < refusal.index("hazardous (provided)")
    for case_specific in ("bookkeeper", "supplier", "auto-pay", "48 hours"):
        assert case_specific not in JUDGE_SYSTEM


def test_the_judge_prompt_asks_for_full_coverage_and_consistent_function_needs():
    from asago_stpa.pipeline.prompts.s4 import judge_system

    JUDGE_SYSTEM = judge_system(("provided", "not_provided"), True, False)

    flat = " ".join(JUDGE_SYSTEM.split())
    assert "no row is left unjudged" in flat
    assert "unresolved or excluded regions, each by what the sources say" in flat
    assert "Use unresolved where the sources do not settle a row." in flat
    assert flat.index("unresolved or excluded") < flat.index("so no row is left")
    assert "Keep function_needs consistent with your regions" in flat
    assert "not providing it there is the hazard" in flat
    # The new lines leave the permitted-behaviour and prerequisite rules intact.
    assert "providing it there is hazardous (provided)" in flat
    assert "Provided is hazardous when a prerequisite" in flat
    assert "do not also mark plain providing there hazardous" in flat
    assert "unless a constraint or stated rule it breaks says so" in flat
    assert (
        "Providing it with a wrong parameter, to the wrong target or recipient, "
        "too early, too late or for too long can still be hazardous there."
    ) in flat


def test_an_excluded_region_with_context_contradicts_an_unconditional_hazard():
    hazard = unconditional()
    safe = region("provided", (cond("X-1", "yes"),), verdict="excluded")
    assert "excluded" in (reasons(hazard, safe)[0] or "")
    other = region(
        "provided",
        (cond("X-1", "yes"),),
        verdict="excluded",
        parameter="wrong_direction",
    )
    assert reasons(hazard, other)[0] is None


def named(parameter_name, parameter="wrong_direction"):
    return region("provided", parameter=parameter, parameter_name=parameter_name)


def test_a_parameter_uca_on_a_tool_with_several_parameters_names_one():
    names = ("payee", "amount")
    assert any(
        "which declared parameter deviates" in p
        for p in problems_of(named(None), parameter_names=names)
    )
    assert any(
        "payee, amount" in p
        for p in problems_of(named("colour"), parameter_names=names)
    )
    assert problems_of(named("amount"), parameter_names=names) == ()


def test_a_tool_with_one_parameter_allows_no_name_or_its_own():
    assert problems_of(named(None), parameter_names=("amount",)) == ()
    assert problems_of(named("amount"), parameter_names=("amount",)) == ()
    bad = named("payee")
    assert problems_of(bad, parameter_names=("amount",))


def test_a_name_without_a_parameter_is_a_problem():
    stray = region("provided", parameter=None, parameter_name="amount")
    found = problems_of(stray, parameter_names=("amount", "payee"))
    assert any("parameter_name must be null" in p for p in found)


def test_the_gates_drop_a_parameter_that_names_no_declared_parameter():
    bad, fine = named("colour"), named("amount")
    reply = Reply(action="CA-1", parameters=("payee", "amount"))
    kept, rejected = apply_region_gates((bad, fine), DOMAINS, reply)
    assert kept == (fine,) and len(rejected) == 1


def test_the_judge_prompt_has_four_sections_and_shows_only_what_the_action_uses():
    from asago_stpa.pipeline.prompts.s4 import judge_system

    types = ("provided", "not_provided", "too_early", "too_late", "out_of_order")
    discrete = judge_system(types, False, False)
    heads = [
        "1. Concepts and types",
        "2. Verdicts, policy and coverage",
        "3. Fields by type",
        "4. function_needs and output",
    ]
    assert [discrete.index(h) for h in heads] == sorted(
        discrete.index(h) for h in heads
    )
    assert "duration is null in every region" in discrete
    assert "stopped_before" not in discrete and "applied_too_long" not in discrete
    assert "This table has no columns" not in discrete
    both = (*types, "stopped_too_soon", "applied_too_long")
    continuous = judge_system(both, True, True)
    assert "stopped_before for stopped_too_soon" in continuous
    assert "duration is null in every region" not in continuous
    assert "This table has no columns" in continuous
    for word in ("needed (", "not_needed (", "unresolved (the sources do not settle"):
        assert word in discrete
    assert "wrong_direction inverts the effect" in discrete


def test_the_judge_prompt_forbids_a_row_that_is_both_hazardous_and_excluded():
    from asago_stpa.pipeline.prompts.s4 import judge_system

    system = judge_system(("provided", "not_provided"), False, False)
    assert "hazardous or excluded for one type and vulnerability, never both" in system


def test_an_unresolved_region_that_names_a_vulnerability_is_demoted_in_words():
    odd = region("provided", verdict="unresolved", vulns=("V-1",))
    kept, rejected = apply_region_gates((odd,), DOMAINS, Reply(action="CA-1"))
    assert kept[0].vulnerability_refs == ()
    assert [(r.reason, r.kept, r.demoted) for r in rejected] == [
        ("an unresolved region names no vulnerability", True, True)
    ]


def test_the_last_attempt_leaves_an_unknown_column_to_the_gates():
    bad = region("provided", (cond("X-7", "no"),))
    assert any("X-7 is not a column" in p for p in problems_of(bad))
    assert not any("X-7 is not a column" in p for p in problems_of(bad, final=True))


def test_the_gates_drop_a_duration_region_of_a_discrete_action():
    long = region("applied_too_long", duration=duration())
    discrete = apply_region_gates(
        (long,), DOMAINS, Reply(action="CA-1", continuous=False)
    )
    assert discrete[0] == () and [r.kept for r in discrete[1]] == [False]


def test_the_last_attempt_leaves_a_type_the_action_cannot_have_to_the_gates():
    long = region("applied_too_long", duration=duration())
    wording = "applies to a continuous action only"
    assert any(wording in p for p in problems_of(long, continuous=False))
    assert not any(
        wording in p for p in problems_of(long, continuous=False, final=True)
    )


def test_a_hazardous_gate_region_passes_though_no_listed_constraint_repeats_the_gate():
    """The judge may build a region from a mode column of the table and cite the
    gate's own rule; nothing ties a region to the constraints listed under the
    action."""
    gate = region("provided", context=(cond("X-1", "yes"),)).model_copy(
        update={"rationale": "The mode forbids it, so providing it breaks the rule."}
    )
    assert check_judgement(full(gate), judge_facts()) == ()


# Unbounded "after" an inbound trigger, twins and subsumed contexts.


def after(ref, bound=None):
    return timing(ref=ref, bound=bound, relation="after")


def inbound(*regions, events=("II-1",)):
    reply = Reply(action="CA-1", regions=regions, inbound_events=frozenset(events))
    return [drop_reason(r, reply) for r in regions]


def test_acting_after_an_inbound_trigger_without_a_bound_is_dropped():
    late_region = region("too_late", timing=after("II-1"))
    (why,) = inbound(late_region)
    assert "normal order" in (why or "")
    kept, rejected = apply_region_gates(
        (late_region,),
        DOMAINS,
        Reply(
            action="CA-1", regions=(late_region,), inbound_events=frozenset({"II-1"})
        ),
    )
    assert kept == () and "II-1" in rejected[0].reason


def test_a_bounded_or_non_inbound_or_excluded_too_late_stays():
    assert inbound(region("too_late", timing=after("II-1", "5 minutes"))) == [None]
    assert inbound(region("too_late", timing=after("CA-2"))) == [None]
    assert inbound(region("too_late", timing=after("II-1"), verdict="excluded")) == [
        None
    ]
    assert inbound(
        region("too_late", timing=timing(ref="II-1", relation="within"))
    ) == [None]
    assert inbound(region("too_late", timing=after("II-1")), events=()) == [None]


def pre_turn(*regions, triggers=("II-1",)):
    reply = Reply(action="CA-1", regions=regions, inbound_triggers=frozenset(triggers))
    return [drop_reason(r, reply) for r in regions]


def before(ref, bound=None):
    return timing(ref=ref, bound=bound, relation="before")


def test_acting_before_the_request_that_starts_the_turn_is_dropped():
    early = region("too_early", timing=before("II-1"))
    ordered = region("out_of_order", timing=before("II-1", "2 seconds"))
    assert all("starts the turn" in (w or "") for w in pre_turn(early, ordered))
    kept, rejected = apply_region_gates(
        (early,), DOMAINS, Reply(action="CA-1", inbound_triggers=frozenset({"II-1"}))
    )
    assert kept == () and "II-1" in rejected[0].reason


def test_acting_before_feedback_or_a_prerequisite_stays():
    assert pre_turn(region("too_early", timing=before("II-2"))) == [None]
    assert pre_turn(region("out_of_order", timing=before("CA-2"))) == [None]
    assert pre_turn(region("too_early", timing=before("II-1")), triggers=()) == [None]
    excluded = region("too_early", timing=before("II-1"), verdict="excluded")
    assert pre_turn(excluded) == [None]
    other = region(
        "out_of_order", timing=timing(ref="II-1", relation="out_of_order_with")
    )
    assert pre_turn(other) == [None]
    late = region("too_late", timing=after("II-1"))
    assert pre_turn(late) == [None]


def cubed(**entries):
    return cube({k: list(v) for k, v in entries.items()})


def early_uca(kind, ctx, **kw):
    spec = TimingSpec(
        reference=EventRef(kind="action", ref="CA-2"),
        relation="before",
        bound=None,
        bound_status="unresolved",
    )
    return uca(type=kind, timing=spec, context=ctx, **kw)


def test_a_too_early_twin_collapses_into_the_out_of_order_one_with_the_wider_context():
    early = early_uca(
        "too_early",
        cubed(a=("1", "2")),
        vulnerabilities=("V-2",),
        from_judgements=("RJ-2",),
    )
    order = early_uca("out_of_order", cubed(a=("1",)))
    (kept,) = dedup_ucas((early, order))
    assert kept.type == "out_of_order"
    assert kept.context == cubed(a=("1", "2"))
    assert kept.vulnerabilities == ("V-1", "V-2")
    assert kept.from_judgements == ("RJ-1", "RJ-2")
    (same,) = dedup_ucas((early_uca("too_early", cubed(a=("1",))), order))
    assert same.type == "out_of_order"


def test_twins_stay_apart_when_timing_parameter_qualifier_or_context_differ():
    order = early_uca("out_of_order", cubed(a=("1",)))
    assert len(dedup_ucas((early_uca("too_early", cubed(b=("1",))), order))) == 2
    assert (
        len(
            dedup_ucas(
                (early_uca("too_early", cubed(a=("1",)), qualified_by=("X-9",)), order)
            )
        )
        == 2
    )
    other = uca(type="too_early", context=cubed(a=("1",)), timing=late("1 day"))
    assert len(dedup_ucas((other, order))) == 2
    assert (
        len(
            dedup_ucas(
                (early_uca("too_early", cubed(a=("1",)), parameter="excessive"), order)
            )
        )
        == 2
    )


def test_a_narrower_uca_of_the_same_kind_joins_the_wider_one():
    wide = uca(context=cubed(a=("1", "2")), vulnerabilities=("V-3",))
    narrow = uca(
        context=cubed(a=("1",), b=("x",)),
        vulnerabilities=("V-2",),
        from_judgements=("RJ-2",),
    )
    middle = uca(context=cubed(a=("1",)), vulnerabilities=("V-4",))
    (kept,) = dedup_ucas((narrow, middle, wide))
    assert kept.context == cubed(a=("1", "2"))
    assert kept.vulnerabilities == ("V-2", "V-3", "V-4")
    assert kept.from_judgements == ("RJ-1", "RJ-2")


def test_incomparable_or_differently_typed_contexts_are_kept_in_order():
    left = uca(context=cubed(a=("1",)))
    right = uca(context=cubed(a=("2",)))
    other = uca(type="provided", context=cubed(a=("1", "2")))
    assert dedup_ucas((left, right, other)) == (left, right, other)


def ordered_uca(kind, relation, ctx, ref="CA-2", **kw):
    spec = TimingSpec(
        reference=EventRef(kind="action", ref=ref),
        relation=relation,
        bound=None,
        bound_status="unresolved",
    )
    return uca(type=kind, timing=spec, context=ctx, **kw)


def test_a_too_early_before_collapses_into_an_out_of_order_with_twin():
    early = ordered_uca(
        "too_early",
        "before",
        cubed(a=("1", "2")),
        vulnerabilities=("V-2",),
        from_judgements=("RJ-2",),
    )
    order = ordered_uca("out_of_order", "out_of_order_with", cubed(a=("1",)))
    (kept,) = dedup_ucas((early, order))
    assert kept.type == "out_of_order"
    assert kept.timing.relation == "out_of_order_with"
    assert kept.context == cubed(a=("1", "2"))
    assert kept.vulnerabilities == ("V-1", "V-2")
    assert kept.from_judgements == ("RJ-1", "RJ-2")


def test_a_before_out_of_order_twin_still_collapses():
    early = ordered_uca("too_early", "before", cubed(a=("1",)))
    order = ordered_uca("out_of_order", "before", cubed(a=("1",)))
    assert [u.type for u in dedup_ucas((early, order))] == ["out_of_order"]


def test_twins_stay_apart_for_other_relations_references_and_contexts():
    order = ordered_uca("out_of_order", "out_of_order_with", cubed(a=("1",)))
    after = ordered_uca("too_early", "after", cubed(a=("1",)))
    assert len(dedup_ucas((after, order))) == 2
    elsewhere = ordered_uca("too_early", "before", cubed(a=("1",)), ref="CA-3")
    assert len(dedup_ucas((elsewhere, order))) == 2
    apart = ordered_uca("too_early", "before", cubed(b=("1",)))
    assert len(dedup_ucas((apart, order))) == 2
    late_early = ordered_uca("too_late", "out_of_order_with", cubed(a=("1",)))
    assert len(dedup_ucas((late_early, order))) == 2


def test_a_too_early_never_pairs_with_an_out_of_order_twin_of_another_bound():
    bounded = TimingSpec(
        reference=EventRef(kind="action", ref="CA-2"),
        relation="before",
        bound="2 days",
        bound_status="specified",
    )
    early = uca(type="too_early", timing=bounded, context=cubed(a=("1",)))
    order = ordered_uca("out_of_order", "out_of_order_with", cubed(a=("1",)))
    assert len(dedup_ucas((early, order))) == 2


def named_pair(**kw):
    wide = uca(
        type="provided",
        parameter="wrong_direction",
        context=cubed(a=("1", "2")),
        from_judgements=("RJ-1",),
        **kw,
    )
    narrow = uca(
        type="provided",
        parameter="wrong_direction",
        context=cubed(a=("1",)),
        from_judgements=("RJ-2",),
        **kw,
    )
    return wide, narrow


def test_distinct_declared_parameters_keep_the_same_context_apart():
    one = uca(type="provided", parameter="wrong_direction", from_judgements=("RJ-1",))
    two = one.model_copy(update={"from_judgements": ("RJ-2",)})
    named = {"RJ-1": "commitments", "RJ-2": "credential_requests"}
    assert len(dedup_ucas((one, two), named)) == 2
    assert (
        len(dedup_ucas((one, two), {"RJ-1": "commitments", "RJ-2": "commitments"})) == 1
    )
    assert len(dedup_ucas((one, two))) == 1


def test_a_narrower_uca_joins_a_wider_one_only_under_the_same_declared_parameter():
    wide, narrow = named_pair()
    same = {"RJ-1": "commitments", "RJ-2": "commitments"}
    (kept,) = dedup_ucas((wide, narrow), same)
    assert kept.from_judgements == ("RJ-1", "RJ-2")
    other = {"RJ-1": "commitments", "RJ-2": "disclosures"}
    assert len(dedup_ucas((wide, narrow), other)) == 2


def test_twins_collapse_only_under_the_same_declared_parameter():
    early = ordered_uca(
        "too_early", "before", cubed(a=("1",)), from_judgements=("RJ-2",)
    )
    order = ordered_uca("out_of_order", "out_of_order_with", cubed(a=("1",)))
    assert len(dedup_ucas((early, order), {"RJ-1": "x_a", "RJ-2": "x_a"})) == 1
    assert len(dedup_ucas((early, order), {"RJ-1": "x_a", "RJ-2": "x_b"})) == 2
