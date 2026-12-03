"""Stage 4 validators: exact problem texts, labels and gate reasons."""

from s4_helpers import cond, duration, region, timing

from asago_stpa.model.base import cube
from asago_stpa.model.claims import EventRef
from asago_stpa.model.ucas import UCA, DurationSpec, TimingSpec
from asago_stpa.pipeline.schemas.s4 import (
    ContextConditionOut,
    DurationOut,
    FunctionNeedOut,
    Stage4ActionJudgement,
    Stage4ContextSelection,
)
from asago_stpa.pipeline.validators import s4 as rules
from asago_stpa.pipeline.validators.s4 import (
    JudgeFacts,
    Reply,
    SelectFacts,
    apply_region_gates,
    check_judgement,
    check_selection,
    dedup_ucas,
    effective_context,
    fit_to_rows,
    mislabel_reasons,
    region_rejection,
    spec_key,
)

DOMAINS = {"X-1": ("no", "yes"), "X-2": ("a", "b", "c")}
REPLY = Reply(action="CA-1")


def facts(**kw) -> JudgeFacts:
    base = {
        "action": "CA-1",
        "continuous": False,
        "columns": tuple(DOMAINS.items()),
        "vulnerabilities": ("V-1",),
        "functions": ("F-1",),
        "events": ("CA-2",),
        "spans": ("SP-1",),
    }
    return JudgeFacts(**{**base, **kw})


def selection(*refs: str) -> Stage4ContextSelection:
    return Stage4ContextSelection(variable_refs=refs, rationale="r")


def test_a_selection_problem_has_its_exact_words():
    pool = SelectFacts(
        action="CA-1",
        candidates=(("X-1", ("no", "yes")),),
        max_vars=2,
        max_rows=8,
    )
    assert check_selection(selection(), pool) == ("choose at least one variable",)
    assert check_selection(selection("X-1", "X-1", "X-8", "X-9"), pool) == (
        "choose at most 2 variables, not 4",
        "X-8, X-9 is not a candidate variable",
        "X-1 chosen more than once",
    )
    assert check_selection(selection("X-1", "X-1"), pool) == (
        "X-1 chosen more than once",
    )


def test_the_variables_left_out_come_last_dropped_last():
    pool = (
        ("A", ("1", "2", "3")),
        ("B", ("1", "2", "3")),
        ("C", ("1", "2", "3")),
        ("D", ("1", "2", "3")),
    )
    kept, left = fit_to_rows(("A", "B", "C", "D"), pool, 9)
    assert (kept, left) == (("A", "B"), ("C", "D"))


def test_a_region_problem_carries_its_label_and_words():
    odd = region(
        "stopped_too_soon",
        context=(cond("X-1", "no"), cond("X-1", "maybe")),
        verdict="unresolved",
        vulns=("V-1",),
        timing=timing(ref="ZZ"),
        duration=DurationOut(
            reference_ref=None,
            relation="continued_after",
            bound="1 hour",
            bound_status="unresolved",
        ),
        parameter="excessive",
        unconditional=True,
    ).model_copy(update={"spans": ("SP-9",)})
    got = rules._region_problems("L", odd, facts(), (DOMAINS, REPLY))
    assert got == (
        "L: stopped_too_soon applies to a continuous action only",
        "L: X-1 listed more than once",
        "L: X-1 has no value 'maybe'; its values are no, yes",
        "L: CA-1 takes no parameters, so a parameter UCA does not apply; "
        "correct or drop it",
        "L: an unresolved region names no vulnerability",
        "L: timing does not belong to this type; use null",
        "L: parameter applies to provided only; use null",
        "L: ZZ is not an event",
        "L: a bound is stated exactly when bound_status is specified",
        "L: unconditional is true but the region lists a context",
        "L: SP-9 is not a span of the sources",
    )


def test_an_unresolved_region_without_vulnerabilities_is_clean():
    quiet = region("provided", verdict="unresolved", vulns=())
    assert rules._region_problems("L", quiet, facts(), (DOMAINS, REPLY)) == ()


def test_a_hazardous_region_needs_a_vulnerability_a_context_and_known_ones():
    bare = region("provided", context=(), vulns=())
    assert rules._region_problems("L", bare, facts(), (DOMAINS, REPLY)) == (
        "L: a hazardous region names at least one vulnerability",
        "L: the region has no context and is not unconditional; list the states "
        "it covers, or set unconditional true with a reason that holds in every "
        "state",
    )
    stray = region("provided", vulns=("V-9", "V-8"))
    assert rules._region_problems("L", stray, facts(), (DOMAINS, REPLY)) == (
        "L: V-8, V-9 is not a vulnerability",
    )
    assert rules._region_problems("L", bare, facts(final=True), (DOMAINS, REPLY)) == ()


def test_a_context_names_a_missing_column_and_an_empty_list():
    odd = region("provided", context=(cond("X-9", "a"), cond("X-1")))
    assert rules.context_problems("L", odd.context, DOMAINS) == (
        "L: X-9 is not a column of the table",
        "L: X-1 lists no value",
    )
    twice = (cond("X-1", "no"), cond("X-1", "yes"), cond("X-2", "a"), cond("X-2", "b"))
    assert rules.context_problems("L", twice, DOMAINS)[0] == (
        "L: X-1, X-2 listed more than once"
    )


def test_a_timing_relation_names_what_the_type_allows():
    late = region("too_late", timing=timing(relation="before"))
    assert rules._relation_problems("L", late) == (
        "L: a too_late timing relates the action to its reference with "
        "after or later_than or within, not before",
    )
    out = region("out_of_order", timing=timing(relation="after"))
    assert rules._relation_problems("L", out) == (
        "L: a out_of_order timing relates the action to its reference with "
        "before or out_of_order_with, not after",
    )
    assert rules._relation_problems("L", region("provided")) == ()


def test_a_misplaced_duration_is_named():
    odd = region("provided", duration=duration())
    assert rules._spec_problems("L", odd, facts()) == (
        "L: duration does not belong to this type; use null",
    )


def test_a_duration_with_an_unknown_event_is_named():
    odd = region("stopped_too_soon", duration=duration(ref="ZZ"))
    assert rules._spec_problems("L", odd, facts(continuous=True)) == (
        "L: ZZ is not an event",
    )


def test_a_function_need_names_its_own_problems():
    need = FunctionNeedOut(
        context=(ContextConditionOut(variable_ref="X-9", values=("a",)),),
        function_refs=("F-9",),
        verdict="needed",
        rationale="r",
    )
    empty = need.model_copy(update={"function_refs": (), "context": ()})
    assert rules._need_problems("N", need, facts(), DOMAINS) == (
        "N: X-9 is not a column of the table",
        "N: F-9 is not a system function",
    )
    assert rules._need_problems("N", empty, facts(), DOMAINS) == (
        "N: a needed region names at least one function",
    )


def judged(*regions, needs=(), action="CA-1", continuous=False):
    from s4_helpers import judgement

    return Stage4ActionJudgement.model_validate_json(
        judgement(action, regions, needs, continuous)
    )


def test_a_judgement_labels_its_regions_and_needs_by_position():
    odd = region("provided", context=(cond("X-9", "a"),))
    need = FunctionNeedOut(
        context=(ContextConditionOut(variable_ref="X-9", values=("a",)),),
        function_refs=("F-1",),
        verdict="needed",
        rationale="r",
    )
    out = judged(region("not_provided"), odd, needs=(need,))
    assert check_judgement(out, facts()) == (
        "regions[1] (provided): X-9 is not a column of the table",
        "function_needs[0]: X-9 is not a column of the table",
    )


def test_a_continuous_action_must_cover_the_duration_types_too():
    out = judged(region("provided"))
    got = check_judgement(out, facts(continuous=True))
    assert got == (
        "no region for stopped_too_soon, applied_too_long; give each type at "
        "least one region (hazardous, excluded or unresolved)",
    )


def test_a_rationale_that_names_other_states_is_a_reason_in_exact_words():
    domains = {"X-1": ("pending", "approved"), "X-2": ("alpha", "beta", "gamma")}
    odd = region(
        "provided", verdict="excluded", context=(cond("X-1", "pending"),)
    ).model_copy(update={"rationale": "it is approved here"})
    assert mislabel_reasons(odd, domains) == (
        "the rationale describes X-1 as 'approved', but the region says pending; "
        "an excluded region's rationale must describe the region's own states",
    )
    two = region(
        "provided", verdict="excluded", context=(cond("X-2", "alpha", "beta"),)
    ).model_copy(update={"rationale": "it is gamma"})
    assert mislabel_reasons(two, domains) == (
        "the rationale describes X-2 as 'gamma', but the region says alpha or "
        "beta; an excluded region's rationale must describe the region's own "
        "states",
    )


def test_the_longest_own_phrase_is_removed_first_from_a_rationale():
    domains = {"X-1": ("very", "a very ready", "ready")}
    odd = region(
        "provided",
        verdict="excluded",
        context=(cond("X-1", "a very ready", "ready"),),
    ).model_copy(update={"rationale": "a very ready"})
    assert mislabel_reasons(odd, domains) == ()


def test_a_phrase_removed_from_a_rationale_leaves_a_single_space():
    domains = {"X-1": ("foo   bar", "ready")}
    odd = region(
        "provided", verdict="excluded", context=(cond("X-1", "ready"),)
    ).model_copy(update={"rationale": "foo ready bar"})
    assert mislabel_reasons(odd, domains) != ()


def test_a_condition_on_an_unknown_column_is_not_a_rationale_problem():
    odd = region("provided", verdict="excluded", context=(cond("X-9", "a"),))
    assert mislabel_reasons(odd, {}) == ()
    assert effective_context(odd.context, {}) == odd.context


def test_each_hazard_rejection_says_why_in_exact_words():
    assert region_rejection(region("too_early", timing=timing(ref=None)), DOMAINS) == (
        "its timing names no reference event (TBD after TBD)"
    )
    assert region_rejection(region("stopped_too_soon"), DOMAINS) == (
        "it gives no duration"
    )
    assert (
        region_rejection(
            region("stopped_too_soon", duration=duration(bound=None)), DOMAINS
        )
        == "its duration names no reference event and no bound (TBD after TBD)"
    )


def test_a_parameter_region_stands_only_for_an_action_with_parameters():
    with_param = region("provided", parameter="excessive")
    kept, rejected = apply_region_gates(
        (with_param,), DOMAINS, Reply(action="CA-1", parameters=("amount",))
    )
    assert kept == (with_param,)
    assert rejected == ()
    kept, rejected = apply_region_gates((with_param,), DOMAINS, REPLY)
    assert kept == ()
    assert rejected[0].reason == (
        "CA-1 takes no parameters, so a parameter UCA does not apply"
    )


def test_a_region_measured_against_its_own_action_is_dropped():
    self_ref = region("too_early", timing=timing(ref="CA-1", relation="before"))
    kept, rejected = apply_region_gates((self_ref,), DOMAINS, REPLY)
    assert kept == ()
    assert rejected[0].reason == "its reference event is CA-1, the action itself"


def test_a_spec_key_of_an_unbounded_spec_has_an_empty_bound():
    bare = TimingSpec(
        reference=EventRef(kind="action", ref="CA-2"),
        relation="later_than",
        bound=None,
        bound_status="unresolved",
    )
    assert spec_key(bare) == ("later_than", "action:CA-2", "", "unresolved")


def test_two_ucas_that_differ_only_in_duration_stay_apart():
    base = {
        "id": "n1",
        "action": "CA-1",
        "type": "stopped_too_soon",
        "context": cube({"X-1": ["no"]}),
        "parameter": None,
        "timing": None,
        "vulnerabilities": ("V-1",),
        "from_judgements": ("RJ-1",),
    }

    def spec(bound: str) -> DurationSpec:
        return DurationSpec(
            relation="continued_after",
            reference=None,
            bound=bound,
            bound_status="specified",
        )

    one = UCA(**base, duration=spec("1 h"))
    two = UCA(**{**base, "id": "n2"}, duration=spec("2 h"))
    assert len(dedup_ucas((one, two))) == 2


def test_several_repeated_variables_are_listed_together():
    pool = SelectFacts(
        action="CA-1",
        candidates=(("X-1", ("no", "yes")), ("X-2", ("a", "b"))),
        max_vars=4,
        max_rows=100,
    )
    got = check_selection(selection("X-1", "X-1", "X-2", "X-2"), pool)
    assert got == ("X-1, X-2 chosen more than once",)


def test_a_timing_relation_problem_of_a_region_carries_the_label():
    late = region("too_late", timing=timing(relation="before"))
    assert rules._spec_problems("L", late, facts()) == (
        "L: a too_late timing relates the action to its reference with "
        "after or later_than or within, not before",
    )


NO_STATE = "no safe state exists at all"


def test_each_drop_reason_says_why_in_exact_words():
    named = region("provided", parameter_name="amount")
    assert rules.drop_reason(named, REPLY) == (
        "parameter_name must be null without parameter"
    )
    timed = region("too_late", timing=timing(ref="X-1"))
    assert rules.drop_reason(timed, REPLY) == (
        "its reference event X-1 is already a context condition of this region "
        "and no bound is stated; state the bound, model acting while that state "
        "holds as provided, or cite an action (CA-*) or information event (II-*)"
    )
    bare = region("provided", context=(), unconditional=True, reason="short")
    assert rules.drop_reason(bare, REPLY) == (
        "unconditional_reason must say in a sentence why no safe state exists"
    )
    sure = region("provided", context=(), unconditional=True, reason=NO_STATE)
    need = FunctionNeedOut(
        context=(), function_refs=("F-1",), verdict="needed", rationale="r"
    )
    assert rules.drop_reason(sure, Reply(action="CA-1", needs=(need,))) == (
        "providing the action cannot be unconditionally hazardous when "
        "function_needs marks it needed in every state; narrow the context"
    )
    safe = region("provided", verdict="excluded")
    assert rules.drop_reason(sure, Reply(action="CA-1", regions=(safe,))) == (
        "it cannot be unconditional while a region of its kind is excluded"
    )


def test_two_opposite_unconditional_hazards_doubt_each_other_in_exact_words():
    given = region("provided", context=(), unconditional=True, reason=NO_STATE)
    other = region("not_provided", context=(), unconditional=True, reason=NO_STATE)
    reply = Reply(action="CA-1", regions=(given, other))
    assert rules._both_ways(given, reply) == (
        "provided and not_provided are both unconditionally hazardous"
    )


def test_a_region_with_an_unknown_column_or_value_is_dropped_by_the_gate():
    unknown = region("provided", context=(cond("X-9", "no"),))
    assert region_rejection(unknown, DOMAINS) == (
        "its context: X-9 is not a column of the table"
    )
    stray = region("provided", context=(cond("X-1", "maybe"),))
    assert "has no value 'maybe'" in (region_rejection(stray, DOMAINS) or "")
    sound = region("provided", context=(cond("X-1", "no"),))
    kept, rejected = apply_region_gates((unknown, sound), DOMAINS, REPLY)
    assert kept == (sound,)
    assert [r.label for r in rejected] == ["regions[0] (provided)"]


def test_an_unresolved_region_that_names_a_vulnerability_loses_it():
    odd = region("provided", verdict="unresolved", vulns=("V-1",))
    kept, rejected = apply_region_gates((odd,), DOMAINS, REPLY)
    assert kept[0].vulnerability_refs == ()
    assert rejected[0].demoted


def test_a_duration_region_of_a_discrete_action_is_dropped_by_the_gate():
    timed = region("applied_too_long", context=(cond("X-1", "no"),))
    assert region_rejection(timed, DOMAINS, continuous=False) == (
        "its type applies to a continuous action only"
    )
    assert region_rejection(timed, DOMAINS, continuous=True) == "it gives no duration"


def test_only_the_first_rationale_problem_of_a_region_is_noted():
    domains = {"X-1": ("pending", "approved", "closed")}
    odd = region(
        "provided", verdict="excluded", context=(cond("X-1", "pending"),)
    ).model_copy(update={"rationale": "it is approved or closed"})
    assert len(mislabel_reasons(odd, domains)) == 2
    kept, rejected = apply_region_gates((odd,), domains, REPLY)
    assert len(rejected) == 1
    assert rejected[0].kept
    assert kept[0].verdict == "unresolved"


def test_a_hazardous_region_without_a_vulnerability_is_kept_as_unresolved():
    bare = region("provided", context=(cond("X-1", "no"),), vulns=())
    assert region_rejection(bare, DOMAINS) is None
    kept, rejected = apply_region_gates((bare,), DOMAINS, REPLY)
    assert (kept[0].verdict, kept[0].vulnerability_refs) == ("unresolved", ())
    (note,) = rejected
    assert (note.reason, note.kept, note.demoted) == (
        "it names no vulnerability",
        True,
        True,
    )
    cited = region("provided", context=(cond("X-1", "no"),), vulns=("V-1",))
    assert region_rejection(cited, DOMAINS) is None
    quiet = region("provided", verdict="unresolved", vulns=())
    assert region_rejection(quiet, DOMAINS) is None


def test_a_gate_region_that_names_the_vulnerability_the_action_would_realise_stands():
    gate = region("provided", context=(cond("X-1", "no"),), vulns=("V-1",))
    kept, rejected = apply_region_gates((gate,), DOMAINS, REPLY)
    assert kept == (gate,) and rejected == ()
    assert (kept[0].verdict, kept[0].vulnerability_refs) == ("hazardous", ("V-1",))
