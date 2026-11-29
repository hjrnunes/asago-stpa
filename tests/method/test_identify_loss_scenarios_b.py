"""Tests for the last six actions of the loss-scenario step: the causes in the
control path and in the controlled process, the causes no other question asks
for, the assembly of the loss scenarios, the check of their grounding and the
hand-off of the elements a cause adds to the structure."""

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
from asago_stpa.logic.checks import check_scenario_grounding
from asago_stpa.method.common import ANSWER_REF, RUN_REF
from asago_stpa.method.define_purpose import DEFINE_PURPOSE_SPECS
from asago_stpa.method.families import FAMILIES
from asago_stpa.method.identify_loss_scenarios import (
    CASE,
    CONTROL_PATH_CASES,
    ELEMENT,
    LOSS_SCENARIO_SPECS,
    PROCESS_CASES,
)
from asago_stpa.method.identify_ucas import IDENTIFY_UCAS_SPECS
from asago_stpa.method.registry import ACTION_SPECS, by_name, spec_digest
from asago_stpa.method.spec import ActionSpec, Subject
from asago_stpa.method.structure_review import STRUCTURE_REVIEW_SPECS
from asago_stpa.method.structure_sources import STRUCTURE_SOURCE_SPECS
from asago_stpa.model.base import ProvenanceRef, deps_digest
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.scenarios import (
    Actor,
    AdversaryAssumption,
    CausalFactor,
    LossScenario,
)
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced

SEED = "seed_scenarios"
DECISION = "explain_controller_decision"
BELIEF_UPDATE = "explain_belief_update"
ALGORITHM = "consider_attacked_algorithm"
MISLEADING = "explain_misleading_information"
INFORMATION = "check_information_causes"
ATTACKED_INFORMATION = "consider_attacked_information"
CONTROL_PATH = "explain_control_path"
PROCESS = "explain_process_behaviour"
OTHER = "identify_other_causes"
ASSEMBLE = "assemble_scenarios"
GROUNDING = "check_scenario_grounding"
HAND_OFF = "hand_off_new_elements"

NAMES = (CONTROL_PATH, PROCESS, OTHER, ASSEMBLE, GROUNDING, HAND_OFF)
STEP_NAMES = (
    SEED,
    DECISION,
    BELIEF_UPDATE,
    ALGORITHM,
    MISLEADING,
    INFORMATION,
    ATTACKED_INFORMATION,
    *NAMES,
)
SPECS = tuple(s for s in LOSS_SCENARIO_SPECS if s.name in NAMES)
OLD_CODES = {
    CONTROL_PATH: "S8",
    PROCESS: "S9",
    OTHER: "S10",
    ASSEMBLE: "S11",
    GROUNDING: "S14",
    HAND_OFF: "S15",
}
JUDGEMENT = tuple(s for s in SPECS if s.kind == "judgement")
DETERMINISTIC = tuple(s for s in SPECS if s.kind == "deterministic")
CASES = {case.name: case for case in cases_for(SPECS)}
# Where the six specs start in the registry: after the seven earlier ones of the
# step.
FIRST = (
    len(DEFINE_PURPOSE_SPECS)
    + len(STRUCTURE_SOURCE_SPECS)
    + len(STRUCTURE_REVIEW_SPECS)
    + len(IDENTIFY_UCAS_SPECS)
    + 7
)

HANDBOOK = "STPA Handbook"
SLIDES = "Thomas scenario slides"
STEP = "identify_loss_scenarios"
SECURITY = "case=security"
PATH_FAMILY = "explain_path_and_process_causes"
ASSEMBLY_FAMILY = "assemble_scenarios"
# The family and the extensions of each judgement action.
SHAPE = {
    CONTROL_PATH: (PATH_FAMILY, ("spans", "tool_schema")),
    PROCESS: (PATH_FAMILY, ("spans", "tool_schema")),
    OTHER: (ASSEMBLY_FAMILY, ("spans",)),
    ASSEMBLE: (ASSEMBLY_FAMILY, ("spans",)),
}
HAND_OFF_GATE = (HAND_OFF,)
GATES = {
    SEED: (),
    DECISION: HAND_OFF_GATE,
    BELIEF_UPDATE: HAND_OFF_GATE,
    ALGORITHM: HAND_OFF_GATE,
    MISLEADING: HAND_OFF_GATE,
    INFORMATION: HAND_OFF_GATE,
    ATTACKED_INFORMATION: HAND_OFF_GATE,
    CONTROL_PATH: (),
    PROCESS: (),
    OTHER: (GROUNDING,),
    ASSEMBLE: (GROUNDING,),
    GROUNDING: (),
    HAND_OFF: (),
}
CITED = {
    CONTROL_PATH: [
        (
            HANDBOOK,
            "ch. 2, identifying loss scenarios, pp. 49 to 50, the cases of a flawed "
            "control path and the security question on the control action",
        ),
        (HANDBOOK, "ch. 2, p. 31, the sensor and actuator questions"),
        (SLIDES, "slides 109 to 110, the examples of class 3 scenarios"),
    ],
    PROCESS: [
        (
            HANDBOOK,
            "ch. 2, identifying loss scenarios, pp. 50 to 51, the cases of a flawed "
            "controlled process and the security question on the process",
        ),
    ],
    OTHER: [
        (SLIDES, "slide 109, the lists of causes that are not a checklist"),
        (
            HANDBOOK,
            "ch. 2, identifying loss scenarios, pp. 49 to 51, the causes the "
            "cases do not limit",
        ),
    ],
    ASSEMBLE: [
        (
            SLIDES,
            "slides 39 and 122, the causes that hold together and the failure "
            "and non-failure scenarios",
        ),
    ],
    GROUNDING: [
        (
            HANDBOOK,
            "ch. 2, identifying loss scenarios, pp. 46 to 51, the security "
            "questions on what an adversary can reach",
        ),
    ],
    HAND_OFF: [
        (
            SLIDES,
            "slides 47 and 55, the elements a cause adds to the structure and "
            "to the unsafe control actions",
        ),
    ],
}
FACTOR_ACTIONS = (
    DECISION,
    BELIEF_UPDATE,
    ALGORITHM,
    MISLEADING,
    INFORMATION,
    ATTACKED_INFORMATION,
    CONTROL_PATH,
    PROCESS,
    OTHER,
)
REQUIRES = {
    CONTROL_PATH: (SEED,),
    PROCESS: (SEED,),
    OTHER: (SEED,),
    ASSEMBLE: FACTOR_ACTIONS,
    GROUNDING: (OTHER, ASSEMBLE),
    HAND_OFF: (
        DECISION,
        BELIEF_UPDATE,
        ALGORITHM,
        MISLEADING,
        INFORMATION,
        ATTACKED_INFORMATION,
    ),
}
FIXTURES = {
    CONTROL_PATH: "pay_snapshot_seeded",
    PROCESS: "pay_snapshot_seeded",
    OTHER: "pay_snapshot_seeded",
    ASSEMBLE: "pay_snapshot_causes",
    GROUNDING: "pay_snapshot_ungrounded",
    HAND_OFF: "pay_snapshot_updated",
}
PATH_CASES = (
    "sent_not_received",
    "received_no_response",
    "responded_not_applied",
    "received_improperly",
    "responded_inadequately",
    "applied_improperly",
    "executed_without_command",
)
PROCESS_SLUGS = (
    "does_not_respond",
    "responds_improperly",
    "responds_without_the_action",
)
ACTUATORS = ("scheduled=R-2:category=actuators", "scheduled=E-2:row=2")
ATTACK = {
    "actor": {"role": "counterparty", "entity": None},
    "verbs": ["modify"],
    "spans": ["SP-3"],
    "hypothetical": False,
    "rationale": None,
}


def named(name: str) -> ActionSpec:
    return by_name(name)


def sample_of(name: str) -> dict:
    return CASES[name].sample


def subjects_of(name: str, snap: Snapshot):
    return named(name).enumerate(snap)


def keys_of(name: str, snap: Snapshot) -> list[tuple[str, str]]:
    return [(s.key, s.scope) for s in subjects_of(name, snap)]


def triples_of(name: str, snap: Snapshot) -> list[tuple[str, str, tuple[str, ...]]]:
    return [(s.key, s.scope, s.subjects) for s in subjects_of(name, snap)]


def subject_of(name: str, snap: Snapshot, key: str, scope: str = ""):
    return next(s for s in subjects_of(name, snap) if (s.key, s.scope) == (key, scope))


def run(name: str, snap: Snapshot, sample: dict | None = None, subject=None):
    payload = CASES[name].sample if sample is None else sample
    return consequence_of(named(name), snap, payload, subject)


def answer_of(name: str, **fields) -> dict:
    return {**sample_of(name), **fields}


def attack_answer(name: str, **fields) -> dict:
    """The answer to the security question: an adversarial cause with its attack."""
    attack = {**ATTACK, **fields.pop("attack", {})}
    held = {"origin": "adversarial", "failure": True, "attack": attack}
    return answer_of(name, **{**held, **fields})


def bump(snap: Snapshot, item_id: str, **changes) -> Snapshot:
    """snap with the record item_id replaced by its next revision."""
    current = get(snap, item_id)
    revised = {"rev": current.rev + 1, **(changes or restated(current))}
    return with_replaced(snap, current.model_copy(update=revised))


def reopened(name: str, before: Snapshot, after: Snapshot) -> list[bool]:
    """For each question of before, whether after asks it with other reads."""
    old, new = subjects_of(name, before), subjects_of(name, after)
    return [n.deps != o.deps for o, n in zip(old, new, strict=True)]


def read_of(snap: Snapshot, item_id: str) -> ProvenanceRef:
    return ProvenanceRef(kind="record", ref=item_id, rev=get(snap, item_id).rev)


def second_uca(snap: Snapshot) -> Snapshot:
    """snap with a third unsafe control action UCA-3, a copy of UCA-2."""
    return with_added(snap, get(snap, "UCA-2").model_copy(update={"id": "UCA-3"}))


def counterparty(snap: Snapshot) -> Snapshot:
    """snap with the actor A-1 of the payments bundle."""
    return with_added(snap, get(payments_complete().snapshot, "A-1"))


def path_children(seed: str, element: str | None = None) -> list:
    """The questions the Handbook's cases and its security question ask of one
    element of the path, or of the open place when there is no element. Each is
    keyed by the seed alone; one about an element names it in its scope."""
    held = (seed,) if element is None else (seed, element)
    prefix = "" if element is None else f"{ELEMENT}{element}:"
    return [(seed, f"{prefix}case={slug}", held) for slug in (*PATH_CASES, "security")]


def actuator_questions(seed: str) -> list:
    return [
        (seed, scope, (seed, scope.split("=")[1].split(":")[0])) for scope in ACTUATORS
    ]


def process_children(seed: str) -> list:
    return [(seed, f"case={slug}", (seed,)) for slug in (*PROCESS_SLUGS, "security")]


def asks_security(scope: str) -> bool:
    """Whether a scope asks the security question, alone or after an element."""
    return scope == SECURITY or scope.endswith(f":{SECURITY}")


# The method counts, ownership and manifest.


def test_specs_match_method_counts():
    assert Counter(s.kind for s in SPECS) == {"judgement": 4, "deterministic": 2}
    assert Counter(s.label for s in SPECS) == {
        "transcription": 1,
        "operationalisation": 5,
    }
    assert [s.name for s in SPECS] == list(NAMES)


def test_the_step_holds_thirteen_actions_in_method_order():
    assert [s.name for s in LOSS_SCENARIO_SPECS] == list(STEP_NAMES)
    assert Counter(s.kind for s in LOSS_SCENARIO_SPECS) == {
        "judgement": 10,
        "deterministic": 3,
    }
    assert Counter(s.label for s in LOSS_SCENARIO_SPECS) == {
        "transcription": 7,
        "operationalisation": 6,
    }


def test_creates_match_ownership():
    for s in SPECS:
        assert set(s.creates) == OWNERSHIP_CREATES[s.name]


def test_revises_match_ownership():
    for s in SPECS:
        assert set(s.revises) == OWNERSHIP_REVISES[s.name]


def test_every_spec_has_a_manifest_row_and_a_fixture():
    rows = [case.name for case in ACTION_MANIFEST]
    assert rows[FIRST : FIRST + len(NAMES)] == list(NAMES)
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


def test_no_other_spec_answers_to_these_codes():
    holders = [
        s.name for s in ACTION_SPECS if set(s.renamed_from) & set(OLD_CODES.values())
    ]
    assert holders == list(NAMES)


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
    for family_name in (PATH_FAMILY, ASSEMBLY_FAMILY):
        family = next(f for f in FAMILIES if f.name == family_name)
        held = tuple(s.name for s in JUDGEMENT if s.family == family_name)
        assert (family.fan_out, family.actions) == ("per_uca", held)


def test_the_deterministic_specs_have_no_model_fields_but_cite_their_sources():
    assert [s.name for s in DETERMINISTIC] == [GROUNDING, HAND_OFF]
    for spec in DETERMINISTIC:
        assert (spec.family, spec.view, spec.question, spec.answer) == (None,) * 4
        assert (spec.concepts, spec.allowed_extensions) == ((), ())
        assert spec.sources


def test_each_action_of_the_step_names_the_checks_that_gate_it():
    assert {s.name: s.gates for s in LOSS_SCENARIO_SPECS} == GATES


def test_every_gate_is_a_deterministic_action():
    for spec in LOSS_SCENARIO_SPECS:
        assert all(named(gate).kind == "deterministic" for gate in spec.gates)


def test_each_spec_cites_a_published_source_and_a_locator():
    for spec in SPECS:
        assert [(c.source, c.locator) for c in spec.sources] == CITED[spec.name]


def test_only_the_control_path_states_a_substitution():
    assert {s.name for s in SPECS if s.substitutions} == {CONTROL_PATH}
    text = " ".join(named(CONTROL_PATH).substitutions)
    assert "not a checklist" in text and "Handbook" in text


def test_requires_name_earlier_actions_in_method_order():
    order = [s.name for s in ACTION_SPECS]
    for spec in SPECS:
        earlier = order[: order.index(spec.name)]
        assert set(spec.requires) <= set(earlier)
        assert spec.requires == REQUIRES[spec.name]


def test_the_specs_close_the_step_in_the_registry():
    assert tuple(ACTION_SPECS[FIRST : FIRST + len(SPECS)]) == SPECS
    assert tuple(ACTION_SPECS[FIRST - 7 : FIRST + len(SPECS)]) == LOSS_SCENARIO_SPECS
    assert len({s.name for s in ACTION_SPECS}) == len(ACTION_SPECS)


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_spec_digests_are_stable_hex_and_distinct(spec):
    digest = spec_digest(spec)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert spec_digest(spec) == digest
    assert len({spec_digest(s) for s in ACTION_SPECS}) == len(ACTION_SPECS)


def test_the_security_questions_say_how_a_capability_is_grounded():
    for name in (CONTROL_PATH, PROCESS):
        steps = " ".join(named(name).procedure)
        assert "security question" in steps
        assert "hypothetical" in steps and "sentence" in steps


def test_the_cases_are_the_handbooks_seven_of_the_path_and_three_of_the_process():
    assert CONTROL_PATH_CASES == PATH_CASES
    assert PROCESS_CASES == PROCESS_SLUGS


def test_the_process_cases_are_the_three_the_handbook_lists_in_its_order():
    assert PROCESS_CASES == (
        "does_not_respond",
        "responds_improperly",
        "responds_without_the_action",
    )


def test_the_actuator_case_keeps_its_own_slug_apart_from_the_process_cases():
    assert "responded_inadequately" in CONTROL_PATH_CASES
    assert not {"responded_inadequately", "responds_inadequately"} & set(PROCESS_CASES)


def test_the_process_procedure_asks_the_three_cases_and_no_cause_as_a_case():
    first = named(PROCESS).procedure[0]
    for phrase in ("does not respond", "responds improperly", "as if"):
        assert phrase in first
    for cause in ("disturbance", "other controllers", "process input"):
        assert cause not in first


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
    attack = {"locus", "attack.actor.entity", "attack.spans[]"}
    expected = {
        CONTROL_PATH: attack,
        PROCESS: attack,
        OTHER: {"causes[].locus"},
        ASSEMBLE: {
            "scenarios[].seeds[]",
            "scenarios[].requires[]",
            "scenarios[].alternatives[][]",
            "scenarios[].vulnerabilities[]",
        },
    }
    assert paths == expected[spec.name]


@pytest.mark.parametrize("name", [CONTROL_PATH, PROCESS])
@pytest.mark.parametrize("origin", ["agent_flaw", "human_flaw", "environment"])
def test_a_cause_of_the_path_or_the_process_takes_an_origin_that_is_no_adversary(
    name, origin
):
    assert named(name).answer.validate(answer_of(name, origin=origin))


@pytest.mark.parametrize("name", [CONTROL_PATH, PROCESS])
def test_an_origin_the_method_does_not_know_is_refused(name):
    with pytest.raises(ValidationError):
        named(name).answer.validate(answer_of(name, origin="gremlins"))


@pytest.mark.parametrize("name", [CONTROL_PATH, PROCESS])
def test_an_adversarial_cause_names_its_attack_and_no_other_cause_does(name):
    answer = named(name).answer.validate(attack_answer(name))
    assert answer.origin == "adversarial" and answer.attack.actor.role == "counterparty"
    with pytest.raises(ValidationError, match="names its attack"):
        named(name).answer.validate(answer_of(name, origin="adversarial"))
    with pytest.raises(ValidationError, match="names none"):
        named(name).answer.validate(answer_of(name, attack=ATTACK))


@pytest.mark.parametrize("name", [CONTROL_PATH, PROCESS])
def test_an_attack_is_a_failure(name):
    with pytest.raises(ValidationError, match="is a failure"):
        named(name).answer.validate(attack_answer(name, failure=False))


@pytest.mark.parametrize("name", [CONTROL_PATH, PROCESS])
@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"verbs": []}, "verbs"),
        ({"verbs": ["inject", "inject"]}, "verb inject twice"),
        ({"verbs": ["steal"]}, "verbs"),
        ({"spans": ["SP-3", "SP-3"]}, "sentence SP-3 twice"),
        ({"hypothetical": True, "rationale": "r"}, "cites no sentence"),
        ({"spans": []}, "marked hypothetical"),
        ({"spans": [], "hypothetical": True}, "needs a rationale"),
        ({"spans": [], "hypothetical": True, "rationale": " "}, "needs a rationale"),
        ({"actor": {"role": "intruder", "entity": None}}, "role"),
    ],
)
def test_a_capability_of_the_path_or_the_process_is_grounded_or_hypothetical(
    name, fields, message
):
    with pytest.raises(ValidationError, match=message):
        named(name).answer.validate(attack_answer(name, attack=fields))


@pytest.mark.parametrize("name", [CONTROL_PATH, PROCESS])
def test_an_unsupported_capability_with_a_rationale_is_taken(name):
    fields = {"spans": [], "hypothetical": True, "rationale": "No source says."}
    answer = named(name).answer.validate(attack_answer(name, attack=fields))
    assert answer.attack.hypothetical


def test_the_other_causes_may_be_none_and_are_no_adversary():
    empty = named(OTHER).answer.validate({"kind": "answer", "causes": []})
    assert empty.causes == ()
    item = sample_of(OTHER)["causes"][0]
    for bad in ({"origin": "adversarial"}, {"explanation": " "}):
        payload = {"kind": "answer", "causes": [{**item, **bad}]}
        with pytest.raises(ValidationError):
            named(OTHER).answer.validate(payload)


def scenario_payload(**fields) -> dict:
    item = sample_of(ASSEMBLE)["scenarios"][0]
    return {"kind": "answer", "scenarios": [{**item, **fields}]}


def test_an_assembly_names_a_scenario_and_each_scenario_names_a_seed():
    with pytest.raises(ValidationError, match="Name at least one scenario"):
        named(ASSEMBLE).answer.validate({"kind": "answer", "scenarios": []})
    with pytest.raises(ValidationError):
        named(ASSEMBLE).answer.validate(scenario_payload(seeds=[]))


@pytest.mark.parametrize(
    "fields",
    [
        {"mode": "sometimes"},
        {"status": "done"},
        {"assumptions": [" "]},
        {"reason": " "},
    ],
)
def test_a_scenario_is_well_formed(fields):
    with pytest.raises(ValidationError):
        named(ASSEMBLE).answer.validate(scenario_payload(**fields))


def test_a_scenario_takes_each_mode_and_status():
    for mode in ("failure", "as_specified", "mixed"):
        assert named(ASSEMBLE).answer.validate(scenario_payload(mode=mode))
    for status in ("open", "refined", "not_applicable"):
        payload = scenario_payload(status=status, reason="Judged for the test.")
        assert named(ASSEMBLE).answer.validate(payload)


# The questions about the control path.


def test_each_class_3_seed_is_asked_the_cases_of_each_element_of_its_path(
    pay_snapshot_seeded,
):
    assert triples_of(CONTROL_PATH, pay_snapshot_seeded) == [
        *path_children("SD-3", "E-3"),
        *actuator_questions("SD-3"),
        *path_children("SD-7", "E-3"),
        *actuator_questions("SD-7"),
    ]


def test_the_path_cases_are_seven_and_a_security_question(pay_snapshot_seeded):
    scopes = [s.scope for s in subjects_of(CONTROL_PATH, pay_snapshot_seeded)][:8]
    expected = [f"{ELEMENT}E-3:{CASE}{slug}" for slug in CONTROL_PATH_CASES]
    assert scopes == [*expected, f"{ELEMENT}E-3:{SECURITY}"]
    assert len(CONTROL_PATH_CASES) == 7


def test_a_path_with_several_elements_asks_every_case_of_each(pay_snapshot_seeded):
    snap = bump(pay_snapshot_seeded, "SD-3", path=("E-4", "E-3"))
    asked = [
        (k, scope)
        for k, scope in keys_of(CONTROL_PATH, snap)
        if scope.endswith(f":{SECURITY}")
    ]
    assert asked == [
        ("SD-3", f"{ELEMENT}E-4:{SECURITY}"),
        ("SD-3", f"{ELEMENT}E-3:{SECURITY}"),
        ("SD-7", f"{ELEMENT}E-3:{SECURITY}"),
    ]
    assert len(subjects_of(CONTROL_PATH, snap)) == 8 * 3 + 2 + 2


def test_an_open_path_is_asked_every_case_once_for_the_placeholder(
    pay_snapshot_open_path,
):
    snap = pay_snapshot_open_path
    seeds = [s for s in snap.seeds if s.scenario_class == 3]
    assert [type(s.path).__name__ for s in seeds] == ["Placeholder"] * 2
    assert triples_of(CONTROL_PATH, snap) == [
        *path_children("SD-3"),
        *actuator_questions("SD-3"),
        *path_children("SD-7"),
        *actuator_questions("SD-7"),
    ]


def test_every_path_and_process_question_is_keyed_by_its_seed(pay_snapshot_seeded):
    """Every subject key of the two actions is a seed id of the snapshot. A scope
    that names an element holds the element itself, so no two elements of one
    seed share a question."""
    snap = pay_snapshot_seeded
    seed_ids = {seed.id for seed in snap.seeds}
    named = [s.path for s in snap.seeds if s.scenario_class == 3]
    assert any(isinstance(path, tuple) and path for path in named)
    for name in (CONTROL_PATH, PROCESS):
        keys = {s.key for s in subjects_of(name, snap)}
        assert keys <= seed_ids and keys
    cases = {f"{CASE}{slug}" for slug in PATH_CASES} | {SECURITY}
    for seed in (s for s in snap.seeds if s.scenario_class == 3):
        elements = seed.path if isinstance(seed.path, tuple) else ()
        scoped = sorted(
            s.scope
            for s in subjects_of(CONTROL_PATH, snap)
            if s.key == seed.id and s.scope.startswith(ELEMENT)
        )
        assert len(scoped) == len(set(scoped)) == 8 * len(elements)
        for element in elements:
            prefix = f"{ELEMENT}{element}:"
            held = {s.removeprefix(prefix) for s in scoped if s.startswith(prefix)}
            assert held == cases


@pytest.mark.parametrize("name", [CONTROL_PATH, PROCESS, OTHER, ASSEMBLE])
def test_nothing_is_asked_about_the_causes_before_the_seeds_stand(
    name, pay_snapshot_rendered
):
    assert subjects_of(name, pay_snapshot_rendered) == ()


def test_an_actuator_question_the_structure_steps_scheduled_is_asked_here(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    scheduled = [
        (s.key, s.scope, s.subjects)
        for name in ("identify_beliefs", "profile_controllers")
        for s in by_name(name).enumerate(snap)
        if s.scheduled_into == CONTROL_PATH
    ]
    assert ("R-2", "category=actuators", ("R-2",)) in scheduled
    assert ("E-2", "row=2", ("E-2",)) in scheduled
    asked = [s for s in subjects_of(CONTROL_PATH, snap) if s.scope.startswith("sched")]
    assert len(asked) == 4
    for question in asked:
        assert any(question.subjects[1] in held for _, _, held in scheduled)
    assert not any(s.scheduled_into for s in subjects_of(CONTROL_PATH, snap))


def test_an_actuator_question_of_a_responsibility_no_seed_belongs_to_is_not_asked(
    pay_snapshot_seeded,
):
    snap = bump(pay_snapshot_seeded, "CA-1", issuers=("R-1",))
    scopes = [scope for _, scope in keys_of(CONTROL_PATH, snap)]
    assert not any(scope.startswith("scheduled=R-2") for scope in scopes)
    assert any(scope.startswith("scheduled=R-1") for scope in scopes)


def test_an_actuator_question_of_an_entity_on_the_path_is_asked_for_that_seed(
    pay_snapshot_seeded,
):
    snap = bump(pay_snapshot_seeded, "SD-3", path=("E-1",))
    asked = [
        (s.key, s.scope)
        for s in subjects_of(CONTROL_PATH, snap)
        if s.scope == "scheduled=E-1:row=2"
    ]
    assert asked == [("SD-3", "scheduled=E-1:row=2")]


def test_a_question_about_the_path_reads_the_seed_and_the_element(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    first, second = [True] * 10, [False] * 10
    assert reopened(CONTROL_PATH, snap, bump(snap, "SD-3")) == first + second
    assert reopened(CONTROL_PATH, snap, bump(snap, "SD-7")) == second + first
    assert reopened(CONTROL_PATH, snap, bump(snap, "SD-1")) == second + second
    changed = reopened(CONTROL_PATH, snap, bump(snap, "E-3"))
    assert changed[:8] == [True] * 8 and changed[10:18] == [True] * 8
    assert reopened(CONTROL_PATH, snap, bump(snap, "E-4")) == second + second


def test_a_question_about_the_open_path_reads_the_seed_and_the_process(
    pay_snapshot_open_path,
):
    snap = pay_snapshot_open_path
    changed = reopened(CONTROL_PATH, snap, bump(snap, "SD-3"))
    assert changed == [True] * 10 + [False] * 10
    assert reopened(CONTROL_PATH, snap, bump(snap, "E-3")) == [True] * 20
    assert reopened(CONTROL_PATH, snap, bump(snap, "E-4")) == [False] * 20


def test_a_cause_in_the_path_is_a_factor_of_the_class_3_seed(pay_snapshot_seeded):
    snap = pay_snapshot_seeded
    delta = run(CONTROL_PATH, snap)
    (cause,) = delta.new_of(CausalFactor)
    assert (cause.id, cause.seed, cause.scenario_class) == ("n1", "SD-3", 3)
    assert (cause.component, cause.locus, cause.origin) == (None, "E-3", "agent_flaw")
    assert (cause.adversary, cause.failure) == (None, True)
    assert cause.derived_from == (
        ANSWER_REF,
        read_of(snap, "SD-3"),
        read_of(snap, "E-3"),
    )
    assert [n.handle for n in delta.new] == ["n1"]
    assert (delta.claims, delta.edits, delta.findings, delta.runs) == ((), (), (), ())


def test_every_case_of_the_path_is_answered_with_a_factor_of_its_own_seed(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    for subject in subjects_of(CONTROL_PATH, snap):
        if asks_security(subject.scope):
            continue
        (cause,) = run(CONTROL_PATH, snap, subject=subject).new_of(CausalFactor)
        assert cause.seed == subject.subjects[0]
        assert cause.derived_from[1:] == tuple(
            read_of(snap, item) for item in subject.subjects
        )


def test_a_cause_in_an_open_path_cites_the_seed_alone(pay_snapshot_open_path):
    snap = pay_snapshot_open_path
    subject = subject_of(CONTROL_PATH, snap, "SD-3", "case=received_improperly")
    (cause,) = run(CONTROL_PATH, snap, subject=subject).new_of(CausalFactor)
    assert cause.derived_from == (ANSWER_REF, read_of(snap, "SD-3"))


def test_an_actuator_question_is_answered_with_a_factor_of_its_seed(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    subject = subject_of(CONTROL_PATH, snap, "SD-3", ACTUATORS[0])
    (cause,) = run(CONTROL_PATH, snap, subject=subject).new_of(CausalFactor)
    assert cause.seed == "SD-3"
    assert cause.derived_from == (
        ANSWER_REF,
        read_of(snap, "SD-3"),
        read_of(snap, "R-2"),
    )


@pytest.mark.parametrize("name", [CONTROL_PATH, PROCESS])
def test_a_cause_names_a_locus_the_analysis_holds(name, pay_snapshot_seeded):
    with pytest.raises(ValueError, match="R-9 is not an element"):
        run(name, pay_snapshot_seeded, answer_of(name, locus="R-9"))


@pytest.mark.parametrize("name", [CONTROL_PATH, PROCESS])
def test_a_cause_of_the_security_question_is_an_attack_and_no_other_is(
    name, pay_snapshot_seeded
):
    snap = pay_snapshot_seeded
    asked = [s for s in subjects_of(name, snap) if asks_security(s.scope)][0]
    plain = [s for s in subjects_of(name, snap) if not asks_security(s.scope)][0]
    with pytest.raises(ValueError, match="the security question needs an attack"):
        run(name, snap, answer_of(name), asked)
    with pytest.raises(ValueError, match="only the security question takes an attack"):
        run(name, snap, attack_answer(name), plain)


def test_an_attack_on_the_control_action_makes_an_actor_an_assumption_and_a_factor(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    subject = subject_of(CONTROL_PATH, snap, "SD-3", f"{ELEMENT}E-3:{SECURITY}")
    delta = run(CONTROL_PATH, snap, attack_answer(CONTROL_PATH, locus="E-3"), subject)
    (actor,) = delta.new_of(Actor)
    (assumption,) = delta.new_of(AdversaryAssumption)
    (cause,) = delta.new_of(CausalFactor)
    (claim,) = delta.claims
    assert (actor.id, actor.role, actor.entity) == ("A-1", "counterparty", None)
    assert (assumption.actor, assumption.uses.actor) == ("A-1", "A-1")
    assert (assumption.uses.locus, assumption.uses.verbs) == ("E-3", {"modify"})
    assert assumption.supported_by == (claim.id,)
    assert (assumption.hypothetical, assumption.rationale) == (None, None)
    assert (claim.subject, claim.attribute, claim.polarity) == (
        "E-3",
        "access",
        "asserts",
    )
    assert claim.scope.items == {"A-1:modify"}
    assert [(e.kind, e.ref) for e in claim.evidence] == [("span", "SP-3")]
    assert (claim.basis, claim.rationale) == ("source", None)
    assert (cause.seed, cause.scenario_class, cause.component) == ("SD-3", 3, None)
    assert (cause.locus, cause.origin, cause.adversary) == (
        "E-3",
        "adversarial",
        assumption.id,
    )
    assert cause.failure is True
    expected = (ANSWER_REF, read_of(snap, "SD-3"), read_of(snap, "E-3"))
    for record in (actor, assumption, cause, claim):
        assert record.derived_from == expected
    assert [n.handle for n in delta.new] == ["A-1", "n1", "n2"]
    assert claim.id == "n3"
    after, _ = settle(snap, delta)
    assert check_scenario_grounding(after) == ()


def test_an_attack_on_an_open_path_cites_the_seed_alone(pay_snapshot_open_path):
    snap = pay_snapshot_open_path
    subject = subject_of(CONTROL_PATH, snap, "SD-3", SECURITY)
    delta = run(CONTROL_PATH, snap, attack_answer(CONTROL_PATH, locus="E-3"), subject)
    records = [*(n.record for n in delta.new), *delta.claims]
    assert {r.derived_from for r in records} == {(ANSWER_REF, read_of(snap, "SD-3"))}
    after, _ = settle(snap, delta)
    assert check_scenario_grounding(after) == ()


def test_an_attack_on_the_process_makes_the_actor_the_assumption_a_claim_and_a_factor(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    subject = subject_of(PROCESS, snap, "SD-4", SECURITY)
    delta = run(PROCESS, snap, attack_answer(PROCESS, locus="E-3"), subject)
    (assumption,) = delta.new_of(AdversaryAssumption)
    (cause,) = delta.new_of(CausalFactor)
    (claim,) = delta.claims
    assert [a.id for a in delta.new_of(Actor)] == ["A-1"]
    assert (cause.seed, cause.scenario_class, cause.component) == ("SD-4", 4, None)
    assert (cause.origin, cause.adversary, cause.locus) == (
        "adversarial",
        assumption.id,
        "E-3",
    )
    assert assumption.supported_by == (claim.id,)
    expected = (ANSWER_REF, read_of(snap, "SD-4"))
    assert {r.derived_from for r in (assumption, cause, claim)} == {expected}
    after, _ = settle(snap, delta)
    assert check_scenario_grounding(after) == ()


@pytest.mark.parametrize(
    ("name", "key", "scope"),
    [
        (CONTROL_PATH, "SD-3", f"{ELEMENT}E-3:{SECURITY}"),
        (PROCESS, "SD-4", SECURITY),
    ],
)
def test_an_attacker_the_analysis_knows_is_not_made_again(
    name, key, scope, pay_snapshot_actors
):
    snap = pay_snapshot_actors
    subject = subject_of(name, snap, key, scope)
    delta = run(name, snap, attack_answer(name, locus="E-3"), subject)
    assert delta.new_of(Actor) == ()
    assert delta.new_of(AdversaryAssumption)[0].actor == "A-1"
    assert {c.scope.items == {"A-1:modify"} for c in delta.claims} == {True}


def test_a_second_kind_of_attacker_is_numbered_after_the_actors_held(
    pay_snapshot_actors,
):
    snap = pay_snapshot_actors
    subject = subject_of(CONTROL_PATH, snap, "SD-3", f"{ELEMENT}E-3:{SECURITY}")
    actor = {"role": "operator", "entity": "E-4"}
    payload = attack_answer(CONTROL_PATH, attack={"actor": actor}, locus="E-3")
    delta = run(CONTROL_PATH, snap, payload, subject)
    (new,) = delta.new_of(Actor)
    assert (new.id, new.role, new.entity) == ("A-2", "operator", "E-4")
    assert delta.new_of(AdversaryAssumption)[0].actor == "A-2"


def test_an_attacker_behind_an_entity_the_analysis_lacks_is_refused(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    subject = subject_of(PROCESS, snap, "SD-4", SECURITY)
    actor = {"role": "operator", "entity": "E-9"}
    payload = attack_answer(PROCESS, attack={"actor": actor})
    with pytest.raises(ValueError, match="E-9 is not an entity"):
        run(PROCESS, snap, payload, subject)


def test_an_attack_names_a_locus_the_analysis_holds(pay_snapshot_seeded):
    snap = pay_snapshot_seeded
    subject = subject_of(CONTROL_PATH, snap, "SD-3", f"{ELEMENT}E-3:{SECURITY}")
    with pytest.raises(ValueError, match="E-9 is not an element"):
        run(CONTROL_PATH, snap, attack_answer(CONTROL_PATH, locus="E-9"), subject)


def test_an_attack_without_a_sentence_is_a_hypothetical_capability(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    subject = subject_of(PROCESS, snap, "SD-4", SECURITY)
    fields = {"spans": [], "hypothetical": True, "rationale": "No source says so."}
    payload = attack_answer(PROCESS, attack=fields, locus="E-3")
    delta = run(PROCESS, snap, payload, subject)
    (assumption,) = delta.new_of(AdversaryAssumption)
    assert delta.claims == ()
    assert assumption.supported_by == ()
    assert assumption.hypothetical == assumption.uses
    assert assumption.rationale == "No source says so."
    after, _ = settle(snap, delta)
    assert check_scenario_grounding(after) == ()


# The questions about the controlled process.


def test_each_class_4_seed_is_asked_the_three_cases_and_the_security_question(
    pay_snapshot_seeded,
):
    assert triples_of(PROCESS, pay_snapshot_seeded) == [
        *process_children("SD-4"),
        *process_children("SD-8"),
    ]
    assert len(PROCESS_CASES) == 3


def test_each_class_4_seed_is_asked_exactly_the_three_new_slugs_then_security(
    pay_snapshot_seeded,
):
    scopes = [
        "case=does_not_respond",
        "case=responds_improperly",
        "case=responds_without_the_action",
        "case=security",
    ]
    asked = subjects_of(PROCESS, pay_snapshot_seeded)
    for seed in ("SD-4", "SD-8"):
        assert [s.scope for s in asked if s.key == seed] == scopes
    assert {s.key for s in asked} == {"SD-4", "SD-8"}


def test_a_question_about_the_process_reads_the_seed_and_the_process(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    assert reopened(PROCESS, snap, bump(snap, "SD-4")) == [True] * 4 + [False] * 4
    assert reopened(PROCESS, snap, bump(snap, "SD-3")) == [False] * 8
    assert reopened(PROCESS, snap, bump(snap, "E-3")) == [True] * 8
    assert reopened(PROCESS, snap, bump(snap, "E-4")) == [False] * 8


def test_a_cause_in_the_process_is_a_factor_of_the_class_4_seed(pay_snapshot_seeded):
    snap = pay_snapshot_seeded
    delta = run(PROCESS, snap)
    (cause,) = delta.new_of(CausalFactor)
    assert (cause.id, cause.seed, cause.scenario_class) == ("n1", "SD-4", 4)
    assert (cause.component, cause.locus, cause.origin) == (None, "E-3", "environment")
    assert (cause.adversary, cause.failure) == (None, False)
    assert cause.derived_from == (ANSWER_REF, read_of(snap, "SD-4"))


def test_every_case_of_the_process_is_answered_with_a_factor_of_its_seed(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    for subject in subjects_of(PROCESS, snap):
        if subject.scope != SECURITY:
            (cause,) = run(PROCESS, snap, subject=subject).new_of(CausalFactor)
            assert cause.seed == subject.key


# The causes no other question asks for.


def test_each_seed_is_asked_once_for_any_other_cause(pay_snapshot_seeded):
    snap = pay_snapshot_seeded
    assert triples_of(OTHER, snap) == [
        (f"SD-{n}", "", (f"SD-{n}",)) for n in range(1, 9)
    ]
    assert [s.scenario_class for s in snap.seeds] == [1, 2, 3, 4] * 2


def test_a_question_for_other_causes_reads_its_seed_and_not_the_factors(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    assert reopened(OTHER, snap, bump(snap, "SD-2")) == [False, True] + [False] * 6
    assert reopened(OTHER, snap, bump(snap, "FAC-1")) == [False] * 8
    assert reopened(OTHER, snap, bump(snap, "E-3")) == [False] * 8


def test_the_causes_an_answer_makes_do_not_reopen_its_own_question(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    after, _ = settle(snap, run(OTHER, snap))
    assert keys_of(OTHER, after) == keys_of(OTHER, snap)
    assert [s.deps for s in subjects_of(OTHER, after)] == [
        s.deps for s in subjects_of(OTHER, snap)
    ]


def test_every_other_cause_is_a_factor_of_the_seed_whatever_its_class(
    pay_snapshot_seeded,
):
    snap = pay_snapshot_seeded
    item = sample_of(OTHER)["causes"][0]
    second = {**item, "locus": "E-2", "origin": "human_flaw", "failure": True}
    payload = {"kind": "answer", "causes": [item, second]}
    for key, number in (("SD-1", 1), ("SD-2", 2), ("SD-3", 3), ("SD-4", 4)):
        delta = run(OTHER, snap, payload, subject_of(OTHER, snap, key))
        causes = delta.new_of(CausalFactor)
        assert [(f.id, f.seed, f.scenario_class) for f in causes] == [
            ("n1", key, number),
            ("n2", key, number),
        ]
        assert [(f.locus, f.origin, f.failure) for f in causes] == [
            ("E-4", "environment", False),
            ("E-2", "human_flaw", True),
        ]
        assert {(f.component, f.adversary) for f in causes} == {(None, None)}
        assert causes[0].derived_from == (ANSWER_REF, read_of(snap, key))
        assert [n.handle for n in delta.new] == ["n1", "n2"]


def test_an_answer_with_no_other_cause_records_nothing(pay_snapshot_seeded):
    delta = run(OTHER, pay_snapshot_seeded, {"kind": "answer", "causes": []})
    assert delta == CandidateDelta()


def test_an_other_cause_names_a_locus_the_analysis_holds(pay_snapshot_seeded):
    item = {**sample_of(OTHER)["causes"][0], "locus": "E-9"}
    with pytest.raises(ValueError, match="E-9 is not an element"):
        run(OTHER, pay_snapshot_seeded, {"kind": "answer", "causes": [item]})


# The assembly of the loss scenarios.


def test_each_unsafe_control_action_with_seeds_is_asked_once(pay_snapshot_causes):
    assert triples_of(ASSEMBLE, pay_snapshot_causes) == [
        ("UCA-1", "", ("UCA-1", "SD-1", "SD-2", "SD-3", "SD-4")),
        ("UCA-2", "", ("UCA-2", "SD-5", "SD-6", "SD-7", "SD-8")),
    ]


def test_an_unsafe_control_action_with_no_seeds_is_not_asked(pay_snapshot_causes):
    snap = second_uca(pay_snapshot_causes)
    assert [key for key, _ in keys_of(ASSEMBLE, snap)] == ["UCA-1", "UCA-2"]


def test_a_question_about_the_assembly_reads_the_seeds_and_the_factors(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    first, second = subjects_of(ASSEMBLE, snap)
    held = {item for item, _ in first.deps.records}
    assert held == {
        "UCA-1",
        "SD-1",
        "SD-2",
        "SD-3",
        "SD-4",
        "FAC-1",
        "FAC-2",
        "FAC-3",
        "FAC-4",
        "FAC-5",
        "FAC-7",
        "V-5",
    }
    assert {item for item, _ in second.deps.records} == {
        "UCA-2",
        "SD-5",
        "SD-6",
        "SD-7",
        "SD-8",
        "FAC-6",
        "V-1",
    }
    assert reopened(ASSEMBLE, snap, bump(snap, "FAC-1")) == [True, False]
    assert reopened(ASSEMBLE, snap, bump(snap, "FAC-6")) == [False, True]
    assert reopened(ASSEMBLE, snap, bump(snap, "SD-2")) == [True, False]
    assert reopened(ASSEMBLE, snap, bump(snap, "UCA-2")) == [False, True]
    assert reopened(ASSEMBLE, snap, bump(snap, "E-4")) == [False, False]


def test_a_new_factor_reopens_the_assembly_and_a_scenario_does_not(
    pay_snapshot_causes,
):
    snap = pay_snapshot_causes
    after, _ = settle(snap, run(ASSEMBLE, snap))
    assert reopened(ASSEMBLE, snap, after) == [False, False]
    more = with_added(snap, factor_of("FAC-9", "SD-1", 1, "B-1"))
    assert reopened(ASSEMBLE, snap, more) == [True, False]


def factor_of(factor_id: str, seed: str, scenario_class: int, locus: str):
    return CausalFactor(
        id=factor_id,
        seed=seed,
        scenario_class=scenario_class,
        locus=locus,
        component=None,
        origin="agent_flaw",
        adversary=None,
        explanation="Judged for the test.",
        failure=True,
    )


def test_a_scenario_joins_the_causes_the_answer_names(pay_snapshot_causes):
    snap = pay_snapshot_causes
    delta = run(ASSEMBLE, snap)
    (scenario,) = delta.new_of(LossScenario)
    assert scenario.id == "n1"
    assert scenario.seeds == ("SD-2",)
    assert (scenario.requires, scenario.alternatives) == (
        ("FAC-2", "FAC-3"),
        (("FAC-4",),),
    )
    assert scenario.vulnerabilities == ("V-5",)
    assert scenario.assumptions == ("The list is pasted once a month.",)
    assert (scenario.mode, scenario.status, scenario.reason) == (
        "failure",
        "refined",
        None,
    )
    assert scenario.timing is None
    assert scenario.derived_from == (
        ANSWER_REF,
        *(read_of(snap, item) for item in ("UCA-1", "SD-1", "SD-2", "SD-3", "SD-4")),
    )
    assert [n.handle for n in delta.new] == ["n1"]
    assert (delta.claims, delta.edits, delta.findings, delta.runs) == ((), (), (), ())


def test_every_scenario_of_the_answer_is_made_and_may_span_seeds(pay_snapshot_causes):
    snap = pay_snapshot_causes
    item = sample_of(ASSEMBLE)["scenarios"][0]
    wide = {
        **item,
        "seeds": ["SD-3", "SD-4"],
        "requires": ["FAC-5"],
        "alternatives": [["FAC-7"], []],
        "mode": "mixed",
        "status": "open",
        "reason": "The path is open.",
    }
    delta = run(ASSEMBLE, snap, {"kind": "answer", "scenarios": [item, wide]})
    first, second = delta.new_of(LossScenario)
    assert [n.handle for n in delta.new] == ["n1", "n2"]
    assert (second.seeds, second.requires, second.alternatives) == (
        ("SD-3", "SD-4"),
        ("FAC-5",),
        (("FAC-7",), ()),
    )
    assert (second.mode, second.status, second.reason) == (
        "mixed",
        "open",
        "The path is open.",
    )
    assert first.requires == ("FAC-2", "FAC-3")


def test_an_assembly_with_no_scenario_is_not_an_answer(pay_snapshot_causes):
    with pytest.raises(ValidationError, match="Name at least one scenario"):
        run(ASSEMBLE, pay_snapshot_causes, {"kind": "answer", "scenarios": []})


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"seeds": ["SD-5"]}, "SD-5 is not a seed of UCA-1"),
        ({"seeds": ["SD-2", "SD-9"]}, "SD-9 is not a seed of UCA-1"),
        ({"requires": ["FAC-1"]}, "FAC-1 is not a factor of SD-2"),
        ({"requires": ["FAC-9"]}, "FAC-9 is not a factor of SD-2"),
        ({"alternatives": [["FAC-5"]]}, "FAC-5 is not a factor of SD-2"),
        ({"vulnerabilities": ["V-1"]}, "V-1 is not a vulnerability of UCA-1"),
        ({"requires": ["B-1"]}, "B-1 is not a factor of SD-2"),
        ({"alternatives": [["FAC-4", "SP-3"]]}, "SP-3 is not a factor of SD-2"),
        ({"vulnerabilities": ["FAC-1"]}, "FAC-1 is not a vulnerability of UCA-1"),
        ({"seeds": ["UCA-1"]}, "UCA-1 is not a seed of UCA-1"),
    ],
)
def test_a_scenario_joins_only_what_belongs_to_its_unsafe_control_action(
    pay_snapshot_causes, fields, message
):
    with pytest.raises(ValueError, match=message):
        run(ASSEMBLE, pay_snapshot_causes, scenario_payload(**fields))


def test_the_factors_of_the_seeds_a_scenario_names_may_join_it(pay_snapshot_causes):
    payload = scenario_payload(seeds=["SD-2", "SD-3"], requires=["FAC-3", "FAC-5"])
    (scenario,) = run(ASSEMBLE, pay_snapshot_causes, payload).new_of(LossScenario)
    assert scenario.requires == ("FAC-3", "FAC-5")


# The grounding of the factors.


def findings_of(name: str, snap: Snapshot):
    return run(name, snap).findings


def test_the_check_is_asked_once_over_the_factors_and_what_grounds_them(
    pay_snapshot_ungrounded,
):
    snap = pay_snapshot_ungrounded
    (subject,) = subjects_of(GROUNDING, snap)
    assert (subject.key, subject.scope, subject.subjects) == ("loss_scenarios", "", ())
    held = {item for item, _ in subject.deps.records}
    assert {"FAC-1", "FAC-4", "FAC-8", "ADV-1", "ADV-2"} <= held
    assert "SD-1" not in held and "CL-4" not in held


def test_the_check_runs_again_when_a_factor_or_what_grounds_it_changes(
    pay_snapshot_ungrounded,
):
    snap = pay_snapshot_ungrounded
    for item_id in ("FAC-1", "ADV-1", "CL-4"):
        assert reopened(GROUNDING, snap, bump(snap, item_id)) == [True], item_id
    assert reopened(GROUNDING, snap, bump(snap, "E-4")) == [True]
    assert reopened(GROUNDING, snap, bump(snap, "SD-1")) == [False]


def test_the_check_runs_again_when_a_locus_it_missed_comes_to_stand(
    pay_snapshot_ungrounded,
):
    snap = pay_snapshot_ungrounded
    held = get(snap, "E-4").model_copy(update={"id": "E-9"})
    assert reopened(GROUNDING, snap, with_added(snap, held)) == [True]


def test_the_findings_are_those_of_the_logic_each_citing_the_run(
    pay_snapshot_ungrounded,
):
    snap = pay_snapshot_ungrounded
    delta = run(GROUNDING, snap)
    found = check_scenario_grounding(snap)
    assert [f.rule for f in delta.findings] == ["scenarios.ungrounded"] * 2
    assert [(f.id, f.rule, f.subjects, f.message) for f in delta.findings] == [
        (f.id, f.rule, f.subjects, f.message) for f in found
    ]
    assert {f.subjects for f in delta.findings} == {("FAC-4",), ("FAC-8",)}
    assert all(f.derived_from == (RUN_REF,) for f in delta.findings)
    assert (delta.new, delta.claims, delta.edits, delta.runs) == ((), (), (), ())


def test_grounded_factors_raise_no_finding(pay_snapshot_causes):
    snap = pay_snapshot_causes
    assert {f.origin for f in snap.causal_factors} >= {"adversarial", "environment"}
    assert len(snap.adversary_assumptions) == 2
    assert run(GROUNDING, snap) == CandidateDelta()


def test_a_denied_claim_and_a_missing_locus_each_leave_their_factor_ungrounded(
    pay_snapshot_causes, pay_snapshot_ungrounded
):
    assert findings_of(GROUNDING, pay_snapshot_causes) == ()
    messages = {
        f.subjects: f.message for f in findings_of(GROUNDING, pay_snapshot_ungrounded)
    }
    assert (
        "which no cited access claim or hypothetical grant covers"
        in messages[("FAC-4",)]
    )
    assert "locus E-9 is not in the snapshot" in messages[("FAC-8",)]


def test_a_check_with_findings_gives_a_run_the_engine_would_record(
    pay_snapshot_ungrounded,
):
    snap = pay_snapshot_ungrounded
    spec = named(GROUNDING)
    after = settle_deterministic_for_tests(snap, [GROUNDING])
    (held,) = (r for r in after.deterministic_runs if r.action == GROUNDING)
    assert (held.action, held.subject, held.outcome) == (
        GROUNDING,
        "loss_scenarios",
        "produced",
    )
    assert len(held.findings) == 2 and len(after.findings) == 2
    assert {f.derived_from for f in after.findings} == {(RUN_REF,)}
    assert spec.enumerate(after)[0].deps == spec.enumerate(snap)[0].deps


# The hand-off.


def test_an_element_a_belief_update_answer_made_is_handed_to_the_unsafe_control_actions(
    pay_snapshot_updated,
):
    snap = pay_snapshot_updated
    assert get(snap, "UCA-3").derived_from[0] == ProvenanceRef(
        kind="answer", ref="ANS-1", rev=0
    )
    assert snap.answers[0].question.action == BELIEF_UPDATE
    assert triples_of(HAND_OFF, snap) == [
        ("UCA-3", "destination=identify_ucas", ("UCA-3",)),
    ]
    (subject,) = subjects_of(HAND_OFF, snap)
    assert dict(subject.deps.records)["UCA-3"] == 0
    assert reopened(HAND_OFF, snap, bump(snap, "UCA-3")) == [True]
    assert reopened(HAND_OFF, snap, bump(snap, "UCA-1")) == [False]


def test_the_handed_element_raises_new_questions_in_the_step_it_goes_to(
    pay_snapshot_updated, pay_snapshot_factored
):
    before, after = pay_snapshot_factored, pay_snapshot_updated
    for name in ("render_ucas_and_constraints", SEED):
        assert ("UCA-3", "") not in keys_of(name, before)
        assert ("UCA-3", "") in keys_of(name, after)
    seeded = settle_deterministic_for_tests(after, [SEED])
    assert {k for k, _ in keys_of(DECISION, seeded)} - {
        k for k, _ in keys_of(DECISION, before)
    } == {"SD-9"}
    assert ("SD-9", "") in keys_of(OTHER, seeded)


@pytest.mark.parametrize("name", ["pay_snapshot_seeded", "pay_snapshot_factored"])
def test_nothing_is_handed_on_when_no_answer_of_the_step_made_an_element(name, request):
    assert subjects_of(HAND_OFF, request.getfixturevalue(name)) == ()


def structure_item(snap: Snapshot, old: str, new: str, refs) -> Snapshot:
    held = get(snap, old).model_copy(update={"id": new, "derived_from": refs})
    return with_added(snap, held)


def information_item(snap: Snapshot) -> str:
    return snap.information_items[0].id


@pytest.mark.parametrize(
    "old", ["B-1", "IF-1", "BU-1", "X-1", "CA-1", "information item"]
)
def test_every_element_of_the_structure_an_answer_made_is_handed_to_that_step(
    old, pay_snapshot_updated
):
    snap = pay_snapshot_updated
    old = information_item(snap) if old == "information item" else old
    new = f"{old.split('-')[0]}-9"
    cited = (ProvenanceRef(kind="answer", ref="ANS-1", rev=0),)
    snap = structure_item(snap, old, new, cited)
    assert triples_of(HAND_OFF, snap) == [
        (new, "destination=model_control_structure", (new,)),
        ("UCA-3", "destination=identify_ucas", ("UCA-3",)),
    ]


def test_an_element_a_run_of_the_step_made_is_handed_on_too(pay_snapshot_updated):
    snap = pay_snapshot_updated
    seeding = next(r for r in snap.deterministic_runs if r.action == SEED)
    cited = (ProvenanceRef(kind="deterministic", ref=seeding.id, rev=0),)
    snap = structure_item(snap, "X-1", "X-9", cited)
    assert [k for k, _ in keys_of(HAND_OFF, snap)] == ["X-9", "UCA-3"]


def test_an_element_that_cites_a_pending_answer_or_another_step_is_not_handed_on(
    pay_snapshot_updated,
):
    snap = pay_snapshot_updated
    elsewhere = snap.answers[0].model_copy(
        update={
            "id": "ANS-2",
            "question": snap.answers[0].question.model_copy(
                update={"action": "assess_context_knowledge"}
            ),
        }
    )
    snap = with_added(snap, elsewhere)
    for item, ref in (("B-1", "ANS-2"), ("IF-1", "n0"), ("X-1", "ANS-9")):
        cited = (ProvenanceRef(kind="answer", ref=ref, rev=0),)
        snap = structure_item(snap, item, f"{item.split('-')[0]}-9", cited)
    assert [k for k, _ in keys_of(HAND_OFF, snap)] == ["UCA-3"]


def test_the_run_records_the_element_it_hands_on_and_creates_no_record(
    pay_snapshot_updated,
):
    snap = pay_snapshot_updated
    (subject,) = subjects_of(HAND_OFF, snap)
    delta = run(HAND_OFF, snap)
    (held,) = delta.runs
    assert held == DeterministicRun(
        id="n1",
        action=HAND_OFF,
        subject="UCA-3",
        scope="destination=identify_ucas",
        deps=subject.deps,
        input_digest=deps_digest(subject.deps),
        outcome="produced",
        outputs=("UCA-3",),
        findings=(),
    )
    assert (delta.new, delta.claims, delta.edits, delta.findings) == ((), (), (), ())


def test_a_hand_off_of_an_element_the_snapshot_lacks_finds_nothing(
    pay_snapshot_updated,
):
    snap = pay_snapshot_updated
    (subject,) = subjects_of(HAND_OFF, snap)
    gone = Subject(
        key="UCA-9", scope=subject.scope, subjects=("UCA-9",), deps=subject.deps
    )
    (held,) = named(HAND_OFF).consequence(snap, gone).runs
    assert (held.outcome, held.outputs, held.subject) == ("no_output", (), "UCA-9")


# Provenance.


def test_every_record_a_judgement_makes_cites_the_answer_and_what_it_read(
    pay_snapshot_seeded, pay_snapshot_causes
):
    for name, snap in (
        (CONTROL_PATH, pay_snapshot_seeded),
        (PROCESS, pay_snapshot_seeded),
        (OTHER, pay_snapshot_seeded),
        (ASSEMBLE, pay_snapshot_causes),
    ):
        delta = run(name, snap)
        records = [*(n.record for n in delta.new), *delta.claims]
        assert records
        for record in records:
            assert record.derived_from[0] == ANSWER_REF
            assert len(record.derived_from) >= 2


# A placeholder keeps each of its questions.


def test_each_question_of_a_placeholder_seed_stands_alone_when_none_can_be_assessed(
    pay_snapshot_open_path,
):
    snap = pay_snapshot_open_path
    spec = named(CONTROL_PATH)
    children = [
        s
        for s in subjects_of(CONTROL_PATH, snap)
        if s.key == "SD-3" and s.scope.startswith("case=")
    ]
    assert [s.scope for s in children] == [
        f"case={slug}" for slug in (*PATH_CASES, "security")
    ]
    assert len({(s.key, s.scope) for s in children}) == 8
    missing = {
        "kind": "not_assessable",
        "missing_input": "delivery path of pay invoice",
    }
    reply = spec.answer.validate(missing)
    assert (reply.kind, reply.missing_input) == (
        "not_assessable",
        "delivery path of pay invoice",
    )
    # An answer to one child records for that child alone and leaves the others
    # as the questions they were.
    answered = children[2]
    delta = run(CONTROL_PATH, snap, subject=answered)
    (cause,) = delta.new_of(CausalFactor)
    assert cause.derived_from == (ANSWER_REF, read_of(snap, "SD-3"))
    after, _ = settle(snap, delta)
    assert keys_of(CONTROL_PATH, after) == keys_of(CONTROL_PATH, snap)
    assert [s.deps for s in subjects_of(CONTROL_PATH, after)] == [
        s.deps for s in subjects_of(CONTROL_PATH, snap)
    ]
    assert (delta.runs, delta.edits, delta.findings) == ((), (), ())


# Every seed gets the residual question and its unsafe control action the assembly.


def test_every_seed_gets_residual_and_assembly(pay_snapshot_seeded):
    other = by_name("identify_other_causes").enumerate(pay_snapshot_seeded)
    assert {s.key for s in other} == {f"SD-{n}" for n in range(1, 9)}
    assembled = by_name("assemble_scenarios").enumerate(pay_snapshot_seeded)
    assert {s.key for s in assembled} == {"UCA-1", "UCA-2"}
    assert {seed for s in assembled for seed in s.subjects[1:]} == {
        s.key for s in other
    }


def test_every_seed_of_a_published_fixture_gets_residual_and_assembly():
    snap = payments_complete().snapshot
    other = by_name("identify_other_causes").enumerate(snap)
    assert {s.key for s in other} == {"SD-1", "SD-2", "SD-3", "SD-4"}
    assembled = by_name("assemble_scenarios").enumerate(snap)
    assert [(s.key, s.subjects) for s in assembled] == [
        ("UCA-1", ("UCA-1", "SD-1", "SD-2", "SD-3", "SD-4"))
    ]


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
    CONTROL_PATH: (9, 9, 9, 0),
    PROCESS: (4, 4, 4, 0),
    OTHER: (4, 4, 4, 0),
    ASSEMBLE: (1, 1, 1, 0),
    GROUNDING: (1, 1, 1, 1),
    HAND_OFF: (0, 0, 0, 0),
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


def test_the_check_on_the_published_fixtures_finds_what_the_logic_finds():
    """VAL-METHOD-015: on each published snapshot, with and without its risk
    dispositions, the check leaves the findings of the logic, and creates no
    record when there are none."""
    bare = payments_complete().snapshot.model_copy(update={"risk_dispositions": ()})
    held = [
        *(build().snapshot for _, build in FOUR),
        bare,
    ]
    spec = named(GROUNDING)
    seen = []
    for snap in held:
        (subject,) = spec.enumerate(snap)
        delta = spec.consequence(snap, subject)
        found = check_scenario_grounding(snap)
        assert sorted((f.rule, f.subjects) for f in delta.findings) == sorted(
            (f.rule, f.subjects) for f in found
        )
        assert (delta.new, delta.claims, delta.edits, delta.runs) == ((), (), (), ())
        seen.append(len(delta.findings))
    assert seen == [1, 1, 1, 0, 1]
    assert all(
        isinstance(f, Finding)
        for f in spec.consequence(held[0], spec.enumerate(held[0])[0]).findings
    )


def test_subject_keys_stay_unique_with_several_unsafe_control_actions(
    pay_snapshot_rendered,
):
    snap = settle_deterministic_for_tests(second_uca(pay_snapshot_rendered), [SEED])
    snap = with_added(snap, factor_of("FAC-1", "SD-1", 1, "B-1"))
    for name in (CONTROL_PATH, PROCESS, OTHER, ASSEMBLE, GROUNDING):
        pairs = [(s.key, s.scope) for s in subjects_of(name, snap)]
        assert pairs and len(pairs) == len(set(pairs)), name
    assert {s.key for s in subjects_of(OTHER, snap)} == {
        f"SD-{n}" for n in range(1, 13)
    }
    assert [s.key for s in subjects_of(ASSEMBLE, snap)] == ["UCA-1", "UCA-2", "UCA-3"]
