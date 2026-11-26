"""Tests for the first seven actions of the loss-scenario step: the seeds of each
unsafe control action, the causes of the controller's decision (its components,
the update of a belief, an attacked algorithm) and the causes of the information
it holds (information that misleads, the faults of information, attacked
information)."""

import re
from collections import Counter

import pytest
from contract.builders import (
    empty_complete,
    payments_blocked,
    payments_complete,
    payments_partial,
)
from manifest import ACTION_MANIFEST, cases_for
from method_helpers import (
    apply_one,
    consequence_of,
    restated,
    settle,
    settle_deterministic_for_tests,
)
from ownership import OWNERSHIP_CREATES, OWNERSHIP_REVISES
from pydantic import ValidationError

from asago_stpa.delta import CandidateDelta
from asago_stpa.ids import next_ids
from asago_stpa.logic.checks import check_scenario_grounding
from asago_stpa.method.common import ANSWER_REF, RUN_REF
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.identify_loss_scenarios import LOSS_SCENARIO_SPECS
from asago_stpa.method.identify_ucas import IDENTIFY_UCAS_SPECS
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec
from asago_stpa.method.structure_review import STRUCTURE_REVIEW_SPECS
from asago_stpa.method.structure_sources import STRUCTURE_SOURCE_SPECS
from asago_stpa.model.base import Placeholder, ProvenanceRef
from asago_stpa.model.claims import EventRef
from asago_stpa.model.scenarios import (
    Actor,
    AdversaryAssumption,
    CausalFactor,
    ScenarioSeed,
)
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced
from asago_stpa.model.structure import Belief, BeliefUpdate
from asago_stpa.model.ucas import UCA, DurationSpec, TimingSpec

SEED = "seed_scenarios"
DECISION = "explain_controller_decision"
BELIEF_UPDATE = "explain_belief_update"
ALGORITHM = "consider_attacked_algorithm"
MISLEADING = "explain_misleading_information"
INFORMATION = "check_information_causes"
ATTACKED_INFORMATION = "consider_attacked_information"

NAMES = (
    SEED,
    DECISION,
    BELIEF_UPDATE,
    ALGORITHM,
    MISLEADING,
    INFORMATION,
    ATTACKED_INFORMATION,
)
SPECS = tuple(s for s in LOSS_SCENARIO_SPECS if s.name in NAMES)
OLD_CODES = {name: f"S{code}" for code, name in enumerate(NAMES, 1)}
JUDGEMENT = tuple(s for s in SPECS if s.kind == "judgement")
DETERMINISTIC = tuple(s for s in SPECS if s.kind == "deterministic")
CASES = {case.name: case for case in cases_for(SPECS)}

HANDBOOK = "STPA Handbook"
THESIS = "Thomas thesis"
SLIDES = "Thomas scenario slides"
STEP = "identify_loss_scenarios"
RENDER = "render_ucas_and_constraints"

CONTROLLER_FAMILY = "explain_controller_causes"
INFORMATION_FAMILY = "explain_information_causes"
# The family and the extensions of each judgement action.
SHAPE = {
    DECISION: (CONTROLLER_FAMILY, ("spans",)),
    BELIEF_UPDATE: (CONTROLLER_FAMILY, ("spans",)),
    ALGORITHM: (CONTROLLER_FAMILY, ("spans",)),
    MISLEADING: (INFORMATION_FAMILY, ("spans", "access_evidence")),
    INFORMATION: (INFORMATION_FAMILY, ("spans", "access_evidence")),
    ATTACKED_INFORMATION: (INFORMATION_FAMILY, ("spans", "access_evidence")),
}
CITED = {
    SEED: [
        (SLIDES, "slide 123, the four classes of loss scenario"),
        (
            THESIS,
            "section 3.4.1 and Table 13, basic scenarios for safe actions not followed",
        ),
    ],
    DECISION: [
        (
            SLIDES,
            "slides 47, 39 and 122, the components of the controller's decision "
            "and the failure and non-failure causes",
        ),
    ],
    BELIEF_UPDATE: [(SLIDES, "slide 52, the ways a belief update goes wrong")],
    ALGORITHM: [
        (
            HANDBOOK,
            "ch. 2, identifying loss scenarios, p. 46, the security question on "
            "the control algorithm",
        ),
    ],
    MISLEADING: [
        (SLIDES, "slides 85 to 89 and 68, information that misleads the controller"),
    ],
    INFORMATION: [
        (SLIDES, "slide 91, the causes of faulty information"),
        (
            HANDBOOK,
            "ch. 2, identifying loss scenarios, pp. 47 to 48, the causes of "
            "inadequate information",
        ),
        (HANDBOOK, "ch. 2, p. 31, the sensor and actuator questions"),
    ],
    ATTACKED_INFORMATION: [
        (
            HANDBOOK,
            "ch. 2, identifying loss scenarios, p. 48, the security question on "
            "information",
        ),
    ],
}
REQUIRES = {
    SEED: (RENDER,),
    DECISION: (SEED,),
    BELIEF_UPDATE: (DECISION,),
    ALGORITHM: (SEED,),
    MISLEADING: (SEED,),
    INFORMATION: (SEED,),
    ATTACKED_INFORMATION: (SEED,),
}
FIXTURES = {
    SEED: "pay_snapshot_rendered",
    DECISION: "pay_snapshot_seeded",
    BELIEF_UPDATE: "pay_snapshot_factored",
    ALGORITHM: "pay_snapshot_seeded",
    MISLEADING: "pay_snapshot_seeded",
    INFORMATION: "pay_snapshot_seeded",
    ATTACKED_INFORMATION: "pay_snapshot_actors",
}
COMPONENTS = "ABCDEF"
GUIDEWORDS = (
    "not_updated",
    "updated_incorrectly",
    "too_early_or_late",
    "stops_too_soon_or_continues_too_long",
)
CAUSES = (
    "missing_from_the_design",
    "not_provided",
    "conflicting",
    "incorrect",
    "too_early_or_too_late",
    "unusable_form",
    "overloaded",
)
SENSORS = ("scheduled=R-2:category=sensors", "scheduled=E-2:row=4")


def named(name: str) -> ActionSpec:
    return by_name(name)


def sample_of(name: str) -> dict:
    return CASES[name].sample


def subjects_of(name: str, snap: Snapshot):
    return named(name).enumerate(snap)


def keys_of(name: str, snap: Snapshot) -> list[tuple[str, str]]:
    return [(s.key, s.scope) for s in subjects_of(name, snap)]


def subject_of(name: str, snap: Snapshot, key: str, scope: str = ""):
    return next(s for s in subjects_of(name, snap) if (s.key, s.scope) == (key, scope))


def run(name: str, snap: Snapshot, sample: dict | None = None, subject=None):
    payload = CASES[name].sample if sample is None else sample
    return consequence_of(named(name), snap, payload, subject)


def answer_of(name: str, **fields) -> dict:
    return {**sample_of(name), **fields}


def attack_item(**fields) -> dict:
    return {**sample_of(ATTACKED_INFORMATION)["assumptions"][0], **fields}


def attack_answer(**fields) -> dict:
    return {"kind": "answer", "assumptions": [attack_item(**fields)]}


def bump(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    """`snap` with the record `item_id` replaced by its next revision."""
    current = get(snap, item_id)
    revised = {"rev": current.rev + 1, **(changes or restated(current))}
    return with_replaced(snap, current.model_copy(update=revised))


def reopened(name: str, before: Snapshot, after: Snapshot) -> list[bool]:
    """For each question of `before`, whether `after` asks it with other reads."""
    old, new = subjects_of(name, before), subjects_of(name, after)
    return [n.deps != o.deps for o, n in zip(old, new, strict=True)]


def read_of(snap: Snapshot, item_id: str) -> ProvenanceRef:
    return ProvenanceRef(kind="record", ref=item_id, rev=get(snap, item_id).rev)


def seeds_of(snap: Snapshot, uca_id: str = "UCA-1") -> tuple[ScenarioSeed, ...]:
    return tuple(s for s in snap.seeds if s.derived_from_uca == uca_id)


def second_uca(snap: Snapshot) -> Snapshot:
    """`snap` with a third unsafe control action `UCA-3`, a copy of `UCA-2`."""
    return with_added(snap, get(snap, "UCA-2").model_copy(update={"id": "UCA-3"}))


def counterparty(snap: Snapshot) -> Snapshot:
    """`snap` with the actor `A-1` of the payments bundle."""
    return with_added(snap, get(payments_complete().snapshot, "A-1"))


def factor(factor_id: str, **fields) -> CausalFactor:
    held = {
        "id": factor_id,
        "seed": "SD-1",
        "scenario_class": 1,
        "locus": "B-1",
        "component": "C",
        "origin": "agent_flaw",
        "adversary": None,
        "explanation": "Judged for the test.",
        "failure": True,
    }
    return CausalFactor(**{**held, **fields})


# The method counts, ownership and manifest.


def test_specs_match_method_counts():
    assert Counter(s.kind for s in SPECS) == {"judgement": 6, "deterministic": 1}
    assert Counter(s.label for s in SPECS) == {
        "transcription": 6,
        "operationalisation": 1,
    }
    assert [s.name for s in SPECS] == list(NAMES)


def test_creates_match_ownership():
    for s in SPECS:
        assert set(s.creates) == OWNERSHIP_CREATES[s.name]


def test_revises_match_ownership():
    for s in SPECS:
        assert set(s.revises) == OWNERSHIP_REVISES[s.name]


def test_every_spec_has_a_manifest_row_and_a_fixture():
    rows = [case.name for case in ACTION_MANIFEST]
    first = (
        len(DEFINE_PURPOSE_SPECS)
        + len(STRUCTURE_SOURCE_SPECS)
        + len(STRUCTURE_REVIEW_SPECS)
        + len(IDENTIFY_UCAS_SPECS)
    )
    assert rows[first : first + len(NAMES)] == list(NAMES)
    assert all(CASES[s.name].sample for s in JUDGEMENT)
    assert all(CASES[s.name].sample is None for s in DETERMINISTIC)
    assert {n: c.snapshot_fixture for n, c in CASES.items()} == FIXTURES


@pytest.mark.parametrize("case", cases_for(SPECS), ids=lambda c: c.name)
def test_manifest(case, request):
    spec = by_name(case.name)
    answer_fields = (
        set(spec.answer.content.model_fields) - {"kind"} if spec.answer else set()
    )
    assert answer_fields == set(case.answer_fields)
    snap = request.getfixturevalue(case.snapshot_fixture)
    assert case.consequence(apply_one(spec, snap, case))


# The shape of each spec.


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_each_spec_names_its_step_and_old_code(spec):
    assert spec.step == STEP
    assert spec.renamed_from == (OLD_CODES[spec.name],)
    assert by_name(OLD_CODES[spec.name]) is spec
    assert spec.title and spec.stop_when
    assert all(spec.procedure)


def test_titles_are_distinct_and_end_without_a_period():
    titles = [s.title for s in ACTION_SPECS]
    assert len(set(titles)) == len(titles)
    assert not any(title.endswith(".") for title in titles)


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_judgement_specs_belong_to_their_family(spec):
    family_name, extensions = SHAPE[spec.name]
    family = next(f for f in FAMILIES if f.name == family_name)
    assert spec.name in family.actions
    assert spec.family == spec.view == family_name
    assert spec.question == f"prompts/templates/questions/{spec.name}.j2"
    assert spec.allowed_extensions == extensions
    assert spec.concepts


def test_the_families_hold_the_judgement_actions_in_method_order():
    for family_name, fan_out in (
        (CONTROLLER_FAMILY, "per_class1_seed"),
        (INFORMATION_FAMILY, "per_class2_seed"),
    ):
        family = next(f for f in FAMILIES if f.name == family_name)
        held = tuple(s.name for s in JUDGEMENT if s.family == family_name)
        assert (family.fan_out, family.actions) == (fan_out, held)


def test_the_deterministic_spec_has_no_model_fields_but_cites_its_sources():
    (spec,) = DETERMINISTIC
    assert (spec.family, spec.view, spec.question, spec.answer) == (None,) * 4
    assert (spec.concepts, spec.allowed_extensions, spec.gates) == ((), (), ())
    assert spec.sources


def test_every_gate_is_a_deterministic_action():
    for spec in SPECS:
        assert all(named(gate).kind == "deterministic" for gate in spec.gates)


def test_each_spec_cites_a_published_source_and_a_locator():
    for spec in SPECS:
        assert [(c.source, c.locator) for c in spec.sources] == CITED[spec.name]


def test_only_the_operationalisation_states_a_substitution():
    assert {s.name for s in SPECS if s.substitutions} == {MISLEADING}
    assert named(MISLEADING).label == "operationalisation"
    assert "binary output" in " ".join(named(MISLEADING).substitutions)


def test_requires_name_earlier_actions_in_method_order():
    order = [s.name for s in ACTION_SPECS]
    for spec in SPECS:
        earlier = order[: order.index(spec.name)]
        assert set(spec.requires) <= set(earlier)
        assert spec.requires == REQUIRES[spec.name]


def test_the_specs_follow_the_unsafe_control_action_specs_in_the_registry():
    first = (
        len(DEFINE_PURPOSE_SPECS)
        + len(STRUCTURE_SOURCE_SPECS)
        + len(STRUCTURE_REVIEW_SPECS)
        + len(IDENTIFY_UCAS_SPECS)
    )
    assert tuple(ACTION_SPECS[first : first + len(SPECS)]) == SPECS
    assert len({s.name for s in ACTION_SPECS}) == len(ACTION_SPECS)


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_spec_digests_are_stable_hex_and_distinct(spec):
    digest = spec_digest(spec)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert spec_digest(spec) == digest
    assert len({spec_digest(s) for s in ACTION_SPECS}) == len(ACTION_SPECS)


def test_the_security_questions_say_how_a_capability_is_grounded():
    for name in (ALGORITHM, ATTACKED_INFORMATION):
        steps = " ".join(named(name).procedure)
        assert "hypothetical" in steps and "sentence" in steps


# The answers.


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_answers_admit_the_non_answers(spec):
    for payload in (
        {"kind": "not_applicable", "reason": "r"},
        {"kind": "unknown", "note": "n"},
        {"kind": "not_assessable", "missing_input": "m"},
        {"kind": "missing_context", "needs": "spans"},
    ):
        assert spec.answer.validate(payload).kind == payload["kind"]


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_answers_reject_an_extra_field_and_a_missing_one(spec):
    sample = sample_of(spec.name)
    with pytest.raises(ValidationError):
        spec.answer.validate({**sample, "extra": 1})
    for field in set(sample) - {"kind"}:
        with pytest.raises(ValidationError):
            spec.answer.validate({k: v for k, v in sample.items() if k != field})


@pytest.mark.parametrize("spec", JUDGEMENT, ids=lambda s: s.name)
def test_answer_references_are_the_id_fields(spec):
    paths = {ref.path for ref in spec.answer.references()}
    expected = {
        DECISION: {"components[].locus"},
        BELIEF_UPDATE: {
            "locus",
            "implicated_input",
            "other_uca.controller",
            "other_uca.action",
            "other_uca.context[].var",
        },
        ALGORITHM: {"actor.entity", "locus", "spans[]"},
        MISLEADING: {"conjuncts[].causes[].locus"},
        INFORMATION: {"locus"},
        ATTACKED_INFORMATION: {
            "assumptions[].actor",
            "assumptions[].locus",
            "assumptions[].spans[]",
        },
    }
    assert paths == expected[spec.name]


def test_a_decision_answer_may_name_no_cause_and_names_a_component_of_the_deck():
    empty = named(DECISION).answer.validate({"kind": "answer", "components": []})
    assert empty.components == ()
    item = sample_of(DECISION)["components"][0]
    for bad in ({"component": "G"}, {"component": "a"}, {"explanation": " "}):
        payload = {"kind": "answer", "components": [{**item, **bad}]}
        with pytest.raises(ValidationError):
            named(DECISION).answer.validate(payload)


@pytest.mark.parametrize(
    "fields",
    [
        {"type": "sideways"},
        {"context": [{"var": "X-1", "values": []}]},
        {
            "context": [
                {"var": "X-1", "values": ["a"]},
                {"var": "X-1", "values": ["b"]},
            ]
        },
    ],
)
def test_the_other_unsafe_control_action_is_a_well_formed_one(fields):
    other = sample_of(BELIEF_UPDATE)["other_uca"]
    payload = answer_of(BELIEF_UPDATE, other_uca={**other, **fields})
    with pytest.raises(ValidationError):
        named(BELIEF_UPDATE).answer.validate(payload)


def test_a_belief_update_answer_may_name_no_input_and_no_other_action():
    payload = answer_of(BELIEF_UPDATE, implicated_input=None, other_uca=None)
    answer = named(BELIEF_UPDATE).answer.validate(payload)
    assert (answer.implicated_input, answer.other_uca) == (None, None)
    with pytest.raises(ValidationError):
        named(BELIEF_UPDATE).answer.validate(answer_of(BELIEF_UPDATE, explanation=" "))


NO_ATTACK = {
    "attacked": False,
    "actor": None,
    "verbs": [],
    "locus": None,
    "spans": [],
    "hypothetical": False,
    "rationale": None,
    "explanation": None,
}


def algorithm_answer(**fields) -> dict:
    return answer_of(ALGORITHM, **fields)


def test_an_algorithm_answer_may_find_no_attack():
    answer = named(ALGORITHM).answer.validate(algorithm_answer(**NO_ATTACK))
    assert answer.attacked is False


@pytest.mark.parametrize(
    "fields",
    [
        {"actor": {"role": "user", "entity": None}},
        {"verbs": ["read"]},
        {"locus": "E-2"},
        {"spans": ["SP-3"]},
        {"hypothetical": True},
        {"rationale": "r"},
        {"explanation": "e"},
    ],
)
def test_an_algorithm_answer_that_finds_no_attack_names_nothing(fields):
    with pytest.raises(ValidationError, match="finds no attack"):
        named(ALGORITHM).answer.validate(algorithm_answer(**{**NO_ATTACK, **fields}))


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"actor": None}, "needs an actor"),
        ({"locus": None}, "needs a locus"),
        ({"explanation": None}, "needs an explanation"),
        ({"verbs": []}, "needs a verb"),
    ],
)
def test_an_algorithm_answer_that_finds_an_attack_names_its_parts(fields, message):
    with pytest.raises(ValidationError, match=message):
        named(ALGORITHM).answer.validate(algorithm_answer(**fields))


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"verbs": ["inject", "inject"]}, "verb twice"),
        ({"verbs": ["steal"]}, "verbs"),
        ({"spans": ["SP-3", "SP-3"]}, "sentence twice"),
        ({"hypothetical": True, "rationale": "r"}, "cites no sentence"),
        ({"spans": []}, "marked hypothetical"),
        ({"spans": [], "hypothetical": True}, "needs a rationale"),
        ({"spans": [], "hypothetical": True, "rationale": " "}, "needs a rationale"),
    ],
)
def test_a_capability_is_grounded_in_sentences_or_marked_hypothetical(fields, message):
    with pytest.raises(ValidationError, match=message):
        named(ALGORITHM).answer.validate(algorithm_answer(**fields))
    with pytest.raises(ValidationError, match=message):
        named(ATTACKED_INFORMATION).answer.validate(attack_answer(**fields))


def test_an_unsupported_capability_with_a_rationale_is_taken():
    fields = {"spans": [], "hypothetical": True, "rationale": "No source says."}
    assert named(ALGORITHM).answer.validate(algorithm_answer(**fields)).hypothetical
    answer = named(ATTACKED_INFORMATION).answer.validate(attack_answer(**fields))
    assert answer.assumptions[0].hypothetical


def test_an_information_attack_answer_may_name_no_assumption():
    answer = named(ATTACKED_INFORMATION).answer.validate(
        {"kind": "answer", "assumptions": []}
    )
    assert answer.assumptions == ()


def misleading_payload(**cause) -> dict:
    held = sample_of(MISLEADING)["conjuncts"][0]
    return {
        "kind": "answer",
        "conjuncts": [{**held, "causes": [{**held["causes"][0], **cause}]}],
    }


@pytest.mark.parametrize("origin", ["agent_flaw", "human_flaw", "environment"])
def test_a_cause_takes_an_origin_that_is_no_adversary(origin):
    assert named(MISLEADING).answer.validate(misleading_payload(origin=origin))
    assert named(INFORMATION).answer.validate(answer_of(INFORMATION, origin=origin))


def test_a_cause_that_is_adversarial_belongs_to_the_attack_questions():
    with pytest.raises(ValidationError):
        named(MISLEADING).answer.validate(misleading_payload(origin="adversarial"))
    with pytest.raises(ValidationError):
        named(INFORMATION).answer.validate(answer_of(INFORMATION, origin="adversarial"))


@pytest.mark.parametrize(
    "conjuncts",
    [[], [{"statement": "s", "causes": []}], [{"statement": " ", "causes": []}]],
)
def test_a_misleading_answer_names_a_conjunct_with_a_cause(conjuncts):
    with pytest.raises(ValidationError):
        named(MISLEADING).answer.validate({"kind": "answer", "conjuncts": conjuncts})


# The seeds.


def test_each_uca_is_asked_once_with_the_records_its_words_come_from(
    pay_snapshot_rendered,
):
    subjects = subjects_of(SEED, pay_snapshot_rendered)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [
        ("UCA-1", "", ("UCA-1", "CA-1")),
        ("UCA-2", "", ("UCA-2", "CA-1")),
    ]
    assert {item for item, _ in subjects[0].deps.records} >= {"UCA-1", "CA-1", "E-2"}


def test_nothing_is_seeded_before_an_unsafe_control_action_stands(
    pay_snapshot_judged,
):
    assert subjects_of(SEED, pay_snapshot_judged) == ()


def test_the_four_seeds_of_a_uca_follow_the_logic_in_the_four_classes(
    pay_snapshot_rendered,
):
    subject = subject_of(SEED, pay_snapshot_rendered, "UCA-2")
    delta = run(SEED, pay_snapshot_rendered, subject=subject)
    seeds = delta.new_of(ScenarioSeed)
    assert [(s.id, s.scenario_class, s.uca_occurs) for s in seeds] == [
        ("SD-1", 1, True),
        ("SD-2", 2, True),
        ("SD-3", 3, False),
        ("SD-4", 4, False),
    ]
    assert {s.derived_from_uca for s in seeds} == {"UCA-2"}
    assert {s.uca_type for s in seeds} == {"provided"}
    assert [n.handle for n in delta.new] == [s.id for s in seeds]
    assert all(s.derived_from == (RUN_REF,) for s in seeds)
    assert (delta.claims, delta.edits, delta.findings) == ((), (), ())


def test_the_skeletons_name_the_controller_the_action_and_the_context(
    pay_snapshot_rendered,
):
    subject = subject_of(SEED, pay_snapshot_rendered, "UCA-2")
    seeds = run(SEED, pay_snapshot_rendered, subject=subject).new_of(ScenarioSeed)
    first, second, third, fourth = (s.skeleton for s in seeds)
    assert first.startswith("The assistant provides pay invoice when delegation")
    assert "delegation state is revoked" in second
    assert third.startswith("The assistant does not provide pay invoice")
    assert fourth.startswith("The control action pay invoice")


def _event(kind: str, ref: str) -> EventRef:
    return EventRef(kind=kind, ref=ref, condition=None)


def _timing(event: EventRef) -> dict:
    spec = TimingSpec(
        reference=event, relation="later_than", bound="1 day", bound_status="specified"
    )
    return {"type": "too_late", "timing": spec}


def _duration(event: EventRef | None) -> dict:
    spec = DurationSpec(
        relation="stopped_before",
        reference=event,
        bound=None,
        bound_status="unresolved",
    )
    return {"type": "stopped_too_soon", "duration": spec}


@pytest.mark.parametrize(
    ("changes", "named"),
    [
        (_timing(_event("state_change", "X-4")), "later than payment settled"),
        (_timing(_event("action", "CA-1")), "later than pay invoice"),
        (_timing(_event("action", "CA-7")), "later than CA-7"),
        (_duration(_event("state_change", "X-4")), "stopped before payment settled"),
        (_duration(None), "stopped before TBD"),
    ],
    ids=["variable", "action", "unknown", "duration", "no event"],
)
def test_a_timing_or_duration_names_the_event_it_refers_to(
    pay_snapshot_rendered, changes, named
):
    snap = bump(pay_snapshot_rendered, "UCA-2", **changes)
    subject = subject_of(SEED, snap, "UCA-2")
    first = run(SEED, snap, subject=subject).new_of(ScenarioSeed)[0]
    assert named in first.skeleton


def test_a_class_2_seed_names_the_flows_that_feed_the_beliefs_of_the_issuer(
    pay_snapshot_rendered,
):
    seeds = run(SEED, pay_snapshot_rendered).new_of(ScenarioSeed)
    assert [s.flows for s in seeds] == [(), ("IF-1",), (), ()]


def test_the_flows_follow_the_updates_of_every_belief_the_issuer_holds(
    pay_snapshot_rendered,
):
    more = (
        Belief(
            id="B-3",
            holder="R-2",
            represents=("X-3",),
            category="current_states_and_modes",
            basis="inference",
        ),
        BeliefUpdate(id="BU-3", flow="IF-2", belief="B-3"),
        BeliefUpdate(id="BU-4", flow="IF-1", belief="B-3"),
    )
    snap = with_added(pay_snapshot_rendered, *more)
    assert run(SEED, snap).new_of(ScenarioSeed)[1].flows == ("IF-1", "IF-2")


def test_a_class_3_seed_names_the_path_of_the_action(pay_snapshot_rendered):
    seeds = run(SEED, pay_snapshot_rendered).new_of(ScenarioSeed)
    assert [s.path for s in seeds] == [(), (), ("E-3",), ()]


def test_a_path_lists_the_hops_and_then_the_recipient_once(pay_snapshot_rendered):
    snap = bump(pay_snapshot_rendered, "CF-1", via=("E-4", "E-3"))
    assert run(SEED, snap).new_of(ScenarioSeed)[2].path == ("E-4", "E-3")
    snap = bump(pay_snapshot_rendered, "CF-1", via=("E-4",))
    assert run(SEED, snap).new_of(ScenarioSeed)[2].path == ("E-4", "E-3")
    snap = bump(pay_snapshot_rendered, "CF-1", via=())
    assert run(SEED, snap).new_of(ScenarioSeed)[2].path == ("E-3",)


def test_an_unknown_flow_list_and_an_unknown_path_hold_placeholders(
    pay_snapshot_rendered,
):
    bare = pay_snapshot_rendered.model_copy(update={"belief_updates": ()})
    assert isinstance(run(SEED, bare).new_of(ScenarioSeed)[1].flows, Placeholder)
    unknown = Placeholder(missing="the hops of CF-1")
    for change in ({"via": unknown}, {"recipient": unknown}):
        snap = bump(pay_snapshot_rendered, "CF-1", **change)
        assert isinstance(run(SEED, snap).new_of(ScenarioSeed)[2].path, Placeholder)
    none_at_all = pay_snapshot_rendered.model_copy(update={"control_flows": ()})
    assert isinstance(run(SEED, none_at_all).new_of(ScenarioSeed)[2].path, Placeholder)


def test_a_uca_with_seeds_gets_no_more(pay_snapshot_seeded):
    subjects = subjects_of(SEED, pay_snapshot_seeded)
    assert [s.key for s in subjects] == ["UCA-1", "UCA-2"]
    for subject in subjects:
        assert run(SEED, pay_snapshot_seeded, subject=subject) == CandidateDelta()


def test_a_second_uca_continues_the_numbering(pay_snapshot_rendered):
    snap = settle_deterministic_for_tests(second_uca(pay_snapshot_rendered), [SEED])
    assert [(s.id, s.derived_from_uca) for s in snap.seeds] == [
        (f"SD-{n}", f"UCA-{(n - 1) // 4 + 1}") for n in range(1, 13)
    ]
    assert [s.scenario_class for s in snap.seeds] == [1, 2, 3, 4] * 3


def test_the_numbering_follows_the_seed_ids_the_snapshot_holds(pay_snapshot_rendered):
    held = ScenarioSeed(
        id="SD-7",
        derived_from_uca="UCA-9",
        uca_type="provided",
        scenario_class=1,
        uca_occurs=True,
        skeleton="Held for the test.",
        timing=None,
        duration=None,
        flows=(),
        path=(),
    )
    snap = with_added(pay_snapshot_rendered, held)
    ids = [s.id for s in run(SEED, snap).new_of(ScenarioSeed)]
    assert ids == list(next_ids(["SD-7"], "SD", 4))
    assert ids == ["SD-8", "SD-9", "SD-10", "SD-11"]


def test_a_revised_uca_reopens_the_seeding_and_an_unrelated_record_does_not(
    pay_snapshot_rendered,
):
    snap = pay_snapshot_rendered
    assert reopened(SEED, snap, bump(snap, "UCA-1")) == [True, False]
    assert reopened(SEED, snap, bump(snap, "CF-1")) == [True, True]
    assert reopened(SEED, snap, bump(snap, "E-4")) == [False, False]


def test_every_uca_gets_four_seeds_with_the_next_ids():
    """A published fixture without its seeds gets four per unsafe control action,
    in the four classes, numbered from `SD-1`."""
    stripped = payments_complete().snapshot.model_copy(update={"seeds": ()})
    spec = named(SEED)
    subjects = spec.enumerate(stripped)
    assert [s.key for s in subjects] == ["UCA-1"]
    snap = stripped
    for subject in subjects:
        snap, _ = settle(snap, spec.consequence(snap, subject))
    for uca in stripped.ucas:
        mine = seeds_of(snap, uca.id)
        assert [s.scenario_class for s in mine] == [1, 2, 3, 4]
        assert [s.uca_occurs for s in mine] == [True, True, False, False]
        assert {s.uca_type for s in mine} == {uca.type}
    assert [s.id for s in snap.seeds] == list(next_ids((), "SD", 4))
    assert [s.id for s in snap.seeds] == ["SD-1", "SD-2", "SD-3", "SD-4"]


# The questions about the controller's decision.


def test_each_class_1_seed_is_asked_every_component(pay_snapshot_seeded):
    subjects = subjects_of(DECISION, pay_snapshot_seeded)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [
        (seed, f"component={letter}", (seed, uca))
        for seed, uca in (("SD-1", "UCA-1"), ("SD-5", "UCA-2"))
        for letter in COMPONENTS
    ]


@pytest.mark.parametrize("name", [DECISION, BELIEF_UPDATE, ALGORITHM])
def test_nothing_is_asked_about_a_decision_before_the_seeds_stand(
    name, pay_snapshot_rendered
):
    assert subjects_of(name, pay_snapshot_rendered) == ()


def test_a_third_uca_is_asked_in_its_own_right(pay_snapshot_rendered):
    snap = settle_deterministic_for_tests(second_uca(pay_snapshot_rendered), [SEED])
    assert {key for key, _ in keys_of(DECISION, snap)} == {"SD-1", "SD-5", "SD-9"}
    assert {key for key, _ in keys_of(ALGORITHM, snap)} == {"SD-1", "SD-5", "SD-9"}


def test_a_question_about_a_decision_reads_the_seed_and_its_unsafe_control_action(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    assert reopened(DECISION, snap, bump(snap, "SD-1")) == [True] * 6 + [False] * 6
    assert reopened(DECISION, snap, bump(snap, "UCA-1")) == [True] * 6 + [False] * 6
    assert reopened(DECISION, snap, bump(snap, "SD-2")) == [False] * 12


def test_a_cause_in_a_component_is_a_factor_of_the_seed(pay_snapshot_seeded):
    snap = pay_snapshot_seeded
    subject = subject_of(DECISION, snap, "SD-1", "component=A")
    delta = run(DECISION, snap, subject=subject)
    (cause,) = delta.new_of(CausalFactor)
    assert (cause.id, cause.seed, cause.scenario_class) == ("n1", "SD-1", 1)
    assert (cause.component, cause.locus, cause.failure) == ("A", "R-2", True)
    assert (cause.origin, cause.adversary) == ("agent_flaw", None)
    assert cause.derived_from == (
        ANSWER_REF,
        read_of(snap, "SD-1"),
        read_of(snap, "UCA-1"),
    )
    assert [n.handle for n in delta.new] == ["n1"]


def test_every_cause_of_a_component_is_a_factor(pay_snapshot_seeded):
    item = sample_of(DECISION)["components"][0]
    second = {**item, "locus": "B-1", "failure": False}
    payload = {"kind": "answer", "components": [item, second]}
    delta = run(DECISION, pay_snapshot_seeded, payload)
    assert [(f.id, f.locus, f.failure) for f in delta.new_of(CausalFactor)] == [
        ("n1", "R-2", True),
        ("n2", "B-1", False),
    ]


def test_a_component_with_no_cause_records_nothing(pay_snapshot_seeded):
    delta = run(DECISION, pay_snapshot_seeded, {"kind": "answer", "components": []})
    assert delta == CandidateDelta()


def test_a_cause_names_the_component_that_was_asked(pay_snapshot_seeded):
    subject = subject_of(DECISION, pay_snapshot_seeded, "SD-1", "component=B")
    with pytest.raises(ValueError, match="not the component asked"):
        run(DECISION, pay_snapshot_seeded, subject=subject)


def test_a_cause_names_a_locus_the_analysis_holds(pay_snapshot_seeded):
    item = {**sample_of(DECISION)["components"][0], "locus": "R-9"}
    with pytest.raises(ValueError, match="R-9 is not an element"):
        run(DECISION, pay_snapshot_seeded, {"kind": "answer", "components": [item]})


@pytest.mark.parametrize(
    ("locus", "human", "origin"),
    [
        ("E-1", None, "human_flaw"),
        ("E-2", None, "agent_flaw"),
        ("E-3", None, "agent_flaw"),
        ("E-4", None, "agent_flaw"),
        ("R-1", None, "human_flaw"),
        ("R-2", None, "agent_flaw"),
        ("R-2", "E-2", "human_flaw"),
        ("B-1", None, "agent_flaw"),
        ("B-1", "E-2", "human_flaw"),
        ("X-1", None, "agent_flaw"),
        ("X-1", "E-2", "human_flaw"),
        ("IF-1", None, "agent_flaw"),
        ("IF-1", "E-2", "agent_flaw"),
    ],
)
def test_the_origin_follows_the_kind_of_the_entity_the_locus_belongs_to(
    pay_snapshot_seeded, locus, human, origin
):
    snap = pay_snapshot_seeded
    if human is not None:
        snap = bump(snap, human, kind="human")
    item = {**sample_of(DECISION)["components"][0], "locus": locus}
    subject = subject_of(DECISION, snap, "SD-1", "component=A")
    payload = {"kind": "answer", "components": [item]}
    delta = run(DECISION, snap, payload, subject)
    assert delta.new_of(CausalFactor)[0].origin == origin


def test_a_variable_of_the_system_belongs_to_no_entity(pay_snapshot_seeded):
    snap = bump(pay_snapshot_seeded, "X-1", subject="system")
    item = {**sample_of(DECISION)["components"][0], "locus": "X-1"}
    payload = {"kind": "answer", "components": [item]}
    delta = run(DECISION, snap, payload)
    assert delta.new_of(CausalFactor)[0].origin == "agent_flaw"


def test_a_responsibility_nobody_holds_belongs_to_no_entity(pay_snapshot_seeded):
    snap = pay_snapshot_seeded.model_copy(update={"allocations": ()})
    item = {**sample_of(DECISION)["components"][0], "locus": "R-1"}
    payload = {"kind": "answer", "components": [item]}
    assert run(DECISION, snap, payload).new_of(CausalFactor)[0].origin == "agent_flaw"


# The belief updates.


def test_nothing_is_asked_of_a_belief_no_factor_implicates(pay_snapshot_seeded):
    assert subjects_of(BELIEF_UPDATE, pay_snapshot_seeded) == ()


def test_a_belief_a_factor_of_component_c_names_is_asked_four_ways(
    pay_snapshot_factored,
):
    subjects = subjects_of(BELIEF_UPDATE, pay_snapshot_factored)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [
        ("SD-1+B-1", f"update={word}", ("SD-1", "B-1")) for word in GUIDEWORDS
    ]


@pytest.mark.parametrize(
    ("fields", "asked"),
    [
        ({"component": "D"}, True),
        ({"component": "C", "locus": "BU-1"}, True),
        ({"component": "B"}, False),
        ({"component": None}, False),
        ({"component": "C", "locus": "X-1"}, False),
        ({"component": "C", "locus": "E-2"}, False),
    ],
)
def test_only_c_and_d_factors_that_name_a_belief_or_its_update_implicate_it(
    pay_snapshot_seeded, fields, asked
):
    snap = with_added(pay_snapshot_seeded, factor("FAC-1", **fields))
    assert bool(subjects_of(BELIEF_UPDATE, snap)) is asked


def test_a_belief_two_factors_implicate_is_asked_once_and_another_seed_is_not(
    pay_snapshot_factored,
):
    more = (
        factor("FAC-2", component="D", locus="BU-1"),
        factor("FAC-3", seed="SD-2", scenario_class=2, component=None, locus="B-1"),
    )
    snap = with_added(pay_snapshot_factored, *more)
    assert keys_of(BELIEF_UPDATE, snap) == [
        ("SD-1+B-1", f"update={word}") for word in GUIDEWORDS
    ]


def test_each_belief_is_asked_in_the_order_of_the_factors(pay_snapshot_factored):
    other = Belief(
        id="B-3",
        holder="R-2",
        represents=("X-2",),
        category="current_states_and_modes",
        basis="inference",
    )
    snap = with_added(pay_snapshot_factored, other, factor("FAC-2", locus="B-3"))
    assert [key for key, _ in keys_of(BELIEF_UPDATE, snap)][::4] == [
        "SD-1+B-1",
        "SD-1+B-3",
    ]


def test_a_question_about_a_belief_update_reads_the_seed_the_belief_and_the_factors(
    pay_snapshot_factored,
):
    snap = pay_snapshot_factored
    subjects = subjects_of(BELIEF_UPDATE, snap)
    assert {item for item, _ in subjects[0].deps.records} >= {"SD-1", "B-1", "FAC-1"}
    assert reopened(BELIEF_UPDATE, snap, bump(snap, "FAC-1")) == [True] * 4
    assert reopened(BELIEF_UPDATE, snap, bump(snap, "B-1")) == [True] * 4
    assert reopened(BELIEF_UPDATE, snap, bump(snap, "E-4")) == [False] * 4


def test_the_factors_an_answer_makes_do_not_reopen_its_own_question(
    pay_snapshot_factored,
):
    snap = pay_snapshot_factored
    after, _ = settle(snap, run(BELIEF_UPDATE, snap))
    assert keys_of(BELIEF_UPDATE, after) == keys_of(BELIEF_UPDATE, snap)
    assert [s.deps for s in subjects_of(BELIEF_UPDATE, after)] == [
        s.deps for s in subjects_of(BELIEF_UPDATE, snap)
    ]


def test_a_cause_in_a_belief_update_is_a_component_d_factor_and_may_make_a_uca(
    pay_snapshot_factored,
):
    snap = pay_snapshot_factored
    delta = run(BELIEF_UPDATE, snap)
    (cause,) = delta.new_of(CausalFactor)
    (other,) = delta.new_of(UCA)
    assert (cause.id, cause.seed, cause.scenario_class) == ("n1", "SD-1", 1)
    assert (cause.component, cause.locus, cause.origin) == ("D", "BU-1", "agent_flaw")
    assert (other.id, other.action, other.type) == ("n2", "CA-2", "not_provided")
    assert [(e.var, set(e.values)) for e in other.context] == [("X-3", {"received"})]
    assert (other.parameter, other.timing, other.duration) == (None, None, None)
    assert (other.vulnerabilities, other.from_judgements, other.statement) == (
        get(snap, "UCA-1").vulnerabilities,
        (),
        "",
    )
    expected = (
        ANSWER_REF,
        read_of(snap, "SD-1"),
        read_of(snap, "B-1"),
        read_of(snap, "IF-1"),
    )
    assert cause.derived_from == other.derived_from == expected
    assert [n.handle for n in delta.new] == ["n1", "n2"]


def test_a_belief_update_answer_without_a_second_action_makes_one_factor(
    pay_snapshot_factored,
):
    payload = answer_of(BELIEF_UPDATE, other_uca=None, implicated_input=None)
    delta = run(BELIEF_UPDATE, pay_snapshot_factored, payload)
    assert [type(n.record).__name__ for n in delta.new] == ["CausalFactor"]
    assert delta.new_of(CausalFactor)[0].derived_from[-1] == read_of(
        pay_snapshot_factored, "B-1"
    )


def test_the_locus_of_a_belief_update_cause_is_the_belief_or_one_of_its_updates(
    pay_snapshot_factored,
):
    other = answer_of(BELIEF_UPDATE, locus="B-1")
    assert run(BELIEF_UPDATE, pay_snapshot_factored, other)
    for stray in ("E-2", "R-2", "IF-1"):
        with pytest.raises(ValueError, match="neither B-1 nor one of its updates"):
            run(
                BELIEF_UPDATE,
                pay_snapshot_factored,
                answer_of(BELIEF_UPDATE, locus=stray),
            )
    with pytest.raises(ValueError, match="R-9 is not an element"):
        run(BELIEF_UPDATE, pay_snapshot_factored, answer_of(BELIEF_UPDATE, locus="R-9"))


def test_the_implicated_input_feeds_the_belief(pay_snapshot_factored):
    payload = answer_of(BELIEF_UPDATE, implicated_input="IF-2")
    with pytest.raises(ValueError, match="IF-2 does not feed B-1"):
        run(BELIEF_UPDATE, pay_snapshot_factored, payload)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"action": "CA-9"}, "CA-9 is not a control action"),
        ({"action": "CA-1"}, "E-1 does not hold the responsibility that issues CA-1"),
        (
            {"controller": "E-4"},
            "E-4 does not hold the responsibility that issues CA-2",
        ),
        (
            {"controller": "E-2", "action": "CA-1"},
            "E-2 is the controller of SD-1",
        ),
        ({"context": [{"var": "E-1", "values": ["a"]}]}, "E-1 is not a variable"),
        ({"context": [{"var": "X-9", "values": ["a"]}]}, "X-9 is not a variable"),
    ],
)
def test_the_other_unsafe_control_action_belongs_to_another_controller(
    pay_snapshot_factored, fields, message
):
    other = {**sample_of(BELIEF_UPDATE)["other_uca"], **fields}
    payload = answer_of(BELIEF_UPDATE, other_uca=other)
    with pytest.raises(ValueError, match=message):
        run(BELIEF_UPDATE, pay_snapshot_factored, payload)


# The attacked algorithm.


def test_each_class_1_seed_is_asked_once_whether_its_algorithm_can_be_attacked(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    subjects = subjects_of(ALGORITHM, snap)
    assert [(s.key, s.scope, s.subjects) for s in subjects] == [
        ("SD-1", "", ("SD-1", "UCA-1")),
        ("SD-5", "", ("SD-5", "UCA-2")),
    ]
    assert reopened(ALGORITHM, snap, bump(snap, "UCA-1")) == [True, False]


def test_an_attacked_algorithm_makes_the_actor_the_assumption_a_claim_and_a_factor(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    delta = run(ALGORITHM, snap)
    (actor,) = delta.new_of(Actor)
    (assumption,) = delta.new_of(AdversaryAssumption)
    (cause,) = delta.new_of(CausalFactor)
    (claim,) = delta.claims
    assert (actor.id, actor.role, actor.entity) == ("A-1", "counterparty", None)
    assert (assumption.actor, assumption.uses.actor) == ("A-1", "A-1")
    assert (assumption.uses.locus, assumption.uses.verbs) == ("E-2", {"inject"})
    assert assumption.supported_by == (claim.id,)
    assert (assumption.hypothetical, assumption.rationale) == (None, None)
    assert (claim.subject, claim.attribute, claim.polarity) == (
        "E-2",
        "access",
        "asserts",
    )
    assert claim.scope.items == {"A-1:inject"}
    assert claim.value.actor == "A-1"
    assert [(e.kind, e.ref) for e in claim.evidence] == [("span", "SP-3")]
    assert (claim.basis, claim.rationale) == ("source", None)
    assert (cause.seed, cause.scenario_class, cause.component) == ("SD-1", 1, "B")
    assert (cause.locus, cause.origin, cause.adversary) == (
        "E-2",
        "adversarial",
        assumption.id,
    )
    assert cause.failure is True
    expected = (ANSWER_REF, read_of(snap, "SD-1"), read_of(snap, "UCA-1"))
    for record in (actor, assumption, cause, claim):
        assert record.derived_from == expected
    after, _ = settle(snap, delta)
    assert check_scenario_grounding(after) == ()


def test_an_attacker_the_analysis_knows_is_not_made_again(pay_snapshot_actors):
    delta = run(ALGORITHM, pay_snapshot_actors)
    assert delta.new_of(Actor) == ()
    assert delta.new_of(AdversaryAssumption)[0].actor == "A-1"
    assert {c.scope.items == {"A-1:inject"} for c in delta.claims} == {True}


def test_a_second_kind_of_attacker_is_numbered_after_the_actors_held(
    pay_snapshot_actors,
):
    actor = {"role": "operator", "entity": "E-4"}
    delta = run(ALGORITHM, pay_snapshot_actors, algorithm_answer(actor=actor))
    (new,) = delta.new_of(Actor)
    assert (new.id, new.role, new.entity) == ("A-2", "operator", "E-4")
    assert delta.new_of(AdversaryAssumption)[0].actor == "A-2"


def test_an_attacker_behind_an_entity_the_analysis_lacks_is_refused(
    pay_snapshot_seeded,
):
    actor = {"role": "operator", "entity": "E-9"}
    with pytest.raises(ValueError, match="E-9 is not an entity"):
        run(ALGORITHM, pay_snapshot_seeded, algorithm_answer(actor=actor))


def test_an_algorithm_attack_names_a_locus_the_analysis_holds(pay_snapshot_seeded):
    with pytest.raises(ValueError, match="E-9 is not an element"):
        run(ALGORITHM, pay_snapshot_seeded, algorithm_answer(locus="E-9"))


def test_a_finding_of_no_attack_records_nothing(pay_snapshot_seeded):
    delta = run(ALGORITHM, pay_snapshot_seeded, algorithm_answer(**NO_ATTACK))
    assert delta == CandidateDelta()


def test_an_algorithm_attack_without_a_sentence_is_a_hypothetical_capability(
    pay_snapshot_seeded,
):
    fields = {"spans": [], "hypothetical": True, "rationale": "No source says so."}
    snap = pay_snapshot_seeded
    delta = run(ALGORITHM, snap, algorithm_answer(**fields))
    (assumption,) = delta.new_of(AdversaryAssumption)
    assert delta.claims == ()
    assert assumption.supported_by == ()
    assert assumption.hypothetical == assumption.uses
    assert assumption.rationale == "No source says so."
    after, _ = settle(snap, delta)
    assert check_scenario_grounding(after) == ()


# The information the controller holds.


def test_each_class_2_seed_is_asked_about_each_flow_that_feeds_it(
    pay_snapshot_seeded,
):
    for name in (MISLEADING, ATTACKED_INFORMATION):
        subjects = subjects_of(name, pay_snapshot_seeded)
        assert [(s.key, s.scope, s.subjects) for s in subjects] == [
            ("SD-2", "flow=IF-1", ("SD-2", "IF-1")),
            ("SD-6", "flow=IF-1", ("SD-6", "IF-1")),
        ]


def test_a_seed_that_names_no_flow_is_asked_once_about_the_placeholder(
    pay_snapshot_rendered,
):
    bare = pay_snapshot_rendered.model_copy(update={"belief_updates": ()})
    snap = settle_deterministic_for_tests(bare, [SEED])
    for name in (MISLEADING, ATTACKED_INFORMATION):
        subjects = subjects_of(name, snap)
        assert [(s.key, s.scope, s.subjects) for s in subjects] == [
            ("SD-2", "flow=none", ("SD-2",)),
            ("SD-6", "flow=none", ("SD-6",)),
        ]


def test_the_questions_about_the_information_read_the_seed_and_the_flow(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    for name in (MISLEADING, ATTACKED_INFORMATION):
        assert reopened(name, snap, bump(snap, "SD-2")) == [True, False]
        assert reopened(name, snap, bump(snap, "IF-1")) == [True, True]
        assert reopened(name, snap, bump(snap, "SD-1")) == [False, False]


def test_nothing_is_asked_about_the_information_before_the_seeds_stand(
    pay_snapshot_rendered,
):
    for name in (MISLEADING, INFORMATION, ATTACKED_INFORMATION):
        assert subjects_of(name, pay_snapshot_rendered) == ()


def test_each_cause_of_misleading_information_is_a_factor_of_the_class_2_seed(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    delta = run(MISLEADING, snap)
    causes = delta.new_of(CausalFactor)
    assert [(f.id, f.seed, f.scenario_class, f.component) for f in causes] == [
        ("n1", "SD-2", 2, None),
        ("n2", "SD-2", 2, None),
    ]
    assert [(f.locus, f.origin, f.failure) for f in causes] == [
        ("IF-1", "environment", False),
        ("E-2", "agent_flaw", True),
    ]
    statement = sample_of(MISLEADING)["conjuncts"][0]["statement"]
    assert all(f.explanation.startswith(f"{statement}: ") for f in causes)
    assert all(f.adversary is None for f in causes)
    assert causes[0].derived_from == (
        ANSWER_REF,
        read_of(snap, "SD-2"),
        read_of(snap, "IF-1"),
    )


def test_every_conjunct_of_the_misleading_answer_gives_its_causes(pay_snapshot_seeded):
    held = sample_of(MISLEADING)["conjuncts"][0]
    other = {"statement": "The reply is old.", "causes": held["causes"][:1]}
    payload = {"kind": "answer", "conjuncts": [held, other]}
    delta = run(MISLEADING, pay_snapshot_seeded, payload)
    assert len(delta.new_of(CausalFactor)) == 3


def test_a_cause_of_misleading_information_names_a_locus_the_analysis_holds(
    pay_snapshot_seeded,
):
    payload = misleading_payload(locus="IF-9")
    with pytest.raises(ValueError, match="IF-9 is not an element"):
        run(MISLEADING, pay_snapshot_seeded, payload)


def test_each_class_2_seed_is_asked_each_cause_of_faulty_information_and_the_sensors(
    pay_snapshot_seeded,
):
    subjects = subjects_of(INFORMATION, pay_snapshot_seeded)
    assert [(s.key, s.scope) for s in subjects] == [
        *(
            (seed, scope)
            for seed in ("SD-2", "SD-6")
            for scope in (*(f"cause={cause}" for cause in CAUSES), *SENSORS)
        )
    ]
    for seed, held in (("SD-2", subjects[:9]), ("SD-6", subjects[9:])):
        assert [s.subjects for s in held[:7]] == [(seed,)] * 7
        assert [s.subjects for s in held[7:]] == [(seed, "R-2"), (seed, "E-2")]


def test_a_sensor_question_the_structure_steps_scheduled_is_asked_here(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    scheduled = [
        (s.key, s.scope, s.subjects)
        for name in ("identify_beliefs", "profile_controllers")
        for s in by_name(name).enumerate(snap)
        if s.scheduled_into == INFORMATION
    ]
    assert ("R-2", "category=sensors", ("R-2",)) in scheduled
    assert ("E-2", "row=4", ("E-2",)) in scheduled
    asked = [s for s in subjects_of(INFORMATION, snap) if len(s.subjects) > 1]
    assert len(asked) == 4
    for question in asked:
        assert any(question.subjects[1] in held for _, _, held in scheduled)
    assert not any(s.scheduled_into for s in subjects_of(INFORMATION, snap))


def test_a_sensor_question_of_a_responsibility_no_seed_belongs_to_is_not_asked(
    pay_snapshot_seeded,
):
    snap = bump(pay_snapshot_seeded, "CA-1", issuer="R-1")
    scopes = [scope for _, scope in keys_of(INFORMATION, snap)]
    assert not any(scope.startswith("scheduled=R-2") for scope in scopes)
    assert any(scope.startswith("scheduled=R-1") for scope in scopes)


def test_a_question_about_faulty_information_reads_the_seed(pay_snapshot_seeded):
    snap = pay_snapshot_seeded
    assert reopened(INFORMATION, snap, bump(snap, "SD-2")) == [True] * 9 + [False] * 9
    assert reopened(INFORMATION, snap, bump(snap, "SD-1")) == [False] * 18


def test_a_cause_of_faulty_information_is_a_factor_of_the_class_2_seed(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    delta = run(INFORMATION, snap)
    (cause,) = delta.new_of(CausalFactor)
    assert (cause.id, cause.seed, cause.scenario_class) == ("n1", "SD-2", 2)
    assert (cause.component, cause.locus, cause.origin) == (None, "IF-2", "agent_flaw")
    assert (cause.adversary, cause.failure) == (None, True)
    assert cause.derived_from == (ANSWER_REF, read_of(snap, "SD-2"))


def test_a_sensor_question_is_answered_with_a_factor_of_its_seed(pay_snapshot_seeded):
    snap = pay_snapshot_seeded
    subject = subject_of(INFORMATION, snap, "SD-2", SENSORS[0])
    (cause,) = run(INFORMATION, snap, subject=subject).new_of(CausalFactor)
    assert cause.seed == "SD-2"
    assert cause.derived_from == (
        ANSWER_REF,
        read_of(snap, "SD-2"),
        read_of(snap, "R-2"),
    )


def test_a_cause_of_faulty_information_names_a_locus_the_analysis_holds(
    pay_snapshot_seeded,
):
    with pytest.raises(ValueError, match="IF-9 is not an element"):
        run(INFORMATION, pay_snapshot_seeded, answer_of(INFORMATION, locus="IF-9"))


# The attacked information.


def test_an_attacked_flow_makes_the_assumption_a_claim_and_a_factor(
    pay_snapshot_actors,
):
    snap = pay_snapshot_actors
    delta = run(ATTACKED_INFORMATION, snap)
    (assumption,) = delta.new_of(AdversaryAssumption)
    (cause,) = delta.new_of(CausalFactor)
    (claim,) = delta.claims
    assert delta.new_of(Actor) == ()
    assert (assumption.actor, assumption.uses.verbs) == ("A-1", {"impersonate"})
    assert assumption.uses.locus == "IF-1"
    assert (assumption.supported_by, assumption.hypothetical) == ((claim.id,), None)
    assert claim.scope.items == {"A-1:impersonate"}
    assert (cause.seed, cause.scenario_class, cause.component) == ("SD-2", 2, None)
    assert (cause.locus, cause.origin, cause.adversary) == (
        "IF-1",
        "adversarial",
        assumption.id,
    )
    expected = (ANSWER_REF, read_of(snap, "SD-2"), read_of(snap, "IF-1"))
    for record in (assumption, cause, claim):
        assert record.derived_from == expected
    after, _ = settle(snap, delta)
    assert check_scenario_grounding(after) == ()


def test_every_assumption_of_the_answer_is_made(pay_snapshot_actors):
    second = attack_item(verbs=["modify"], locus="IF-2", spans=["SP-3"])
    payload = {"kind": "answer", "assumptions": [attack_item(), second]}
    delta = run(ATTACKED_INFORMATION, pay_snapshot_actors, payload)
    assert [type(n.record).__name__ for n in delta.new] == [
        "AdversaryAssumption",
        "CausalFactor",
        "AdversaryAssumption",
        "CausalFactor",
    ]
    assert [n.handle for n in delta.new] == ["n1", "n2", "n4", "n5"]
    assert [c.id for c in delta.claims] == ["n3", "n6"]
    after, _ = settle(pay_snapshot_actors, delta)
    assert check_scenario_grounding(after) == ()


def test_an_answer_that_finds_no_assumption_records_nothing(pay_snapshot_actors):
    payload = {"kind": "answer", "assumptions": []}
    assert run(ATTACKED_INFORMATION, pay_snapshot_actors, payload) == CandidateDelta()


def test_an_attack_on_information_names_an_actor_and_a_locus_the_analysis_holds(
    pay_snapshot_actors,
):
    with pytest.raises(ValueError, match="A-9 is not an actor"):
        payload = attack_answer(actor="A-9")
        run(ATTACKED_INFORMATION, pay_snapshot_actors, payload)
    with pytest.raises(ValueError, match="IF-9 is not an element"):
        payload = attack_answer(locus="IF-9")
        run(ATTACKED_INFORMATION, pay_snapshot_actors, payload)


def test_spoofed_invoice_needs_access_claim(pay_snapshot_seeded):
    snap = counterparty(pay_snapshot_seeded)
    payload = attack_answer(verbs=["impersonate"], spans=["SP-3"], locus="IF-2")
    delta = run(ATTACKED_INFORMATION, snap, payload)
    (adv,) = delta.new_of(AdversaryAssumption)
    assert adv.supported_by and adv.hypothetical is None
    assert {c.attribute for c in delta.claims} == {"access"}
    after, _ = settle(snap, delta)
    assert check_scenario_grounding(after) == ()
    bare = with_replaced(
        after,
        *(
            c.model_copy(update={"rev": c.rev + 1, "polarity": "denies"})
            for c in after.claims
            if c.attribute == "access"
        ),
    )
    assert [f.rule for f in check_scenario_grounding(bare)] == ["scenarios.ungrounded"]


def test_unsupported_access_is_hypothetical(pay_snapshot_seeded):
    snap = counterparty(pay_snapshot_seeded)
    payload = attack_answer(
        verbs=["modify"],
        spans=[],
        hypothetical=True,
        rationale="The sources do not say who can edit the list.",
    )
    delta = run(ATTACKED_INFORMATION, snap, payload)
    (adv,) = delta.new_of(AdversaryAssumption)
    assert adv.hypothetical is not None and delta.claims == ()
    assert adv.supported_by == ()
    after, _ = settle(snap, delta)
    assert check_scenario_grounding(after) == ()


# Provenance.


def test_every_record_a_judgement_makes_cites_the_answer_and_what_it_read(
    pay_snapshot_seeded, pay_snapshot_factored, pay_snapshot_actors
):
    for name, snap in (
        (DECISION, pay_snapshot_seeded),
        (BELIEF_UPDATE, pay_snapshot_factored),
        (ALGORITHM, pay_snapshot_seeded),
        (MISLEADING, pay_snapshot_seeded),
        (INFORMATION, pay_snapshot_seeded),
        (ATTACKED_INFORMATION, pay_snapshot_actors),
    ):
        delta = run(name, snap)
        records = [*(n.record for n in delta.new), *delta.claims]
        assert records
        for record in records:
            assert record.derived_from[0] == ANSWER_REF
            assert len(record.derived_from) >= 2


# The enumerators stay pure.


@pytest.mark.parametrize("name", NAMES)
def test_an_enumerator_is_pure_and_its_deps_are_stable(name, request):
    snap = request.getfixturevalue(FIXTURES[name])
    first, second = subjects_of(name, snap), subjects_of(name, snap)
    assert first == second
    assert all(s.deps == t.deps for s, t in zip(first, second, strict=True))
    assert first


# One count per enumerator on the four published fixtures.

FOUR = (
    ("payments_complete", payments_complete),
    ("payments_partial", payments_partial),
    ("payments_blocked", payments_blocked),
    ("empty_complete", empty_complete),
)
# The subjects of each enumerator on those fixtures, in that order.
COUNTS = {
    SEED: (1, 1, 1, 0),
    DECISION: (6, 6, 6, 0),
    BELIEF_UPDATE: (0, 0, 0, 0),
    ALGORITHM: (1, 1, 1, 0),
    MISLEADING: (1, 1, 1, 0),
    INFORMATION: (8, 8, 8, 0),
    ATTACKED_INFORMATION: (1, 1, 1, 0),
}


@pytest.mark.parametrize("name", NAMES)
def test_every_enumerator_runs_on_the_four_published_fixtures(name):
    spec = named(name)
    counts = []
    for _, build in FOUR:
        subjects = spec.enumerate(build().snapshot)
        pairs = [(s.key, s.scope) for s in subjects]
        assert len(pairs) == len(set(pairs))
        counts.append(len(subjects))
    assert tuple(counts) == COUNTS[name]


def test_subject_keys_stay_unique_with_several_unsafe_control_actions(
    pay_snapshot_rendered,
):
    snap = settle_deterministic_for_tests(second_uca(pay_snapshot_rendered), [SEED])
    snap = with_added(snap, factor("FAC-1"), factor("FAC-2", seed="SD-9"))
    for name in NAMES:
        pairs = [(s.key, s.scope) for s in subjects_of(name, snap)]
        assert pairs and len(pairs) == len(set(pairs)), name
