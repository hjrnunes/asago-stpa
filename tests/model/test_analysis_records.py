"""Tests for the UCA, scenario, requirement and finding records."""

import inspect
import re
from typing import get_args

import pytest
from model_builders import make_seed
from pydantic import BaseModel, ValidationError

import asago_stpa.model.findings as findings_module
import asago_stpa.model.requirements as requirements_module
import asago_stpa.model.scenarios as scenarios_module
import asago_stpa.model.ucas as ucas_module
from asago_stpa.model.base import (
    EvidenceRef,
    Placeholder,
    QuestionDeps,
    RefField,
    cube,
    reference_fields,
    references,
)
from asago_stpa.model.claims import EventRef
from asago_stpa.model.findings import (
    RULES,
    Finding,
    FindingKind,
    RuleSpec,
)
from asago_stpa.model.requirements import (
    ObservabilityAssessment,
    Requirement,
)
from asago_stpa.model.scenarios import (
    AccessGrant,
    Actor,
    AdversaryAssumption,
    CategoryDisposition,
    CausalFactor,
    LossScenario,
    RiskAttribution,
    ScenarioSeed,
    Verb,
)
from asago_stpa.model.ucas import (
    UCA,
    ContextKnowledgeAssessment,
    ContextTable,
    ControlConflict,
    ControllerConstraint,
    DurationSpec,
    FunctionJudgement,
    RegionJudgement,
    TimingSpec,
    UcaType,
)

SPAN = EvidenceRef(kind="span", ref="SP-1")
EVENT = EventRef(kind="state_change", ref="X-6")
TIMING = TimingSpec(
    reference=EventRef(kind="action", ref="CA-2"),
    relation="after",
    bound="1 day",
    bound_status="specified",
)
DURATION = DurationSpec(
    relation="continued_after", reference=EVENT, bound=None, bound_status="unresolved"
)


def test_eighty_one_rules():
    names = {r.name for r in RULES}
    assert len(names) == 81
    assert {
        "structure.freshness_self_conflict_pruned",
        "uca.monotonicity_inversion",
        "structure.variable_name_cleaned",
        "claim.scope_widened",
        "claim.reanchored",
        "claim.cadence_untyped",
        "purpose.cardinality_capped",
        "purpose.scope_contradiction",
        "structure.tool_unbound",
        "uca.gate_rejected",
        "uca.vote_consensus",
        "uca.unconditional_claimed",
        "scenarios.uca_unanalysed",
        "scenarios.direct_attack_unmodelled",
        "reply.ref_label_stripped",
        "scenarios.requirement_unrefined",
        "reply.spans_record_ids",
    } <= names
    assert {
        "structure.update_possibly_missed",
        "structure.update_flows_ignored",
        "claims.conflicting",
        "structure.vulnerability_unlinked",
        "context.stale_window",
        "context.information_stale",
        "context.freshness_undocumented",
        "uca.functional_conflict",
        "uca.table_covering",
        "uca.domain_unknown",
        "structure.dangling_reference",
        "purpose.wording_review",
        "structure.constraint_unenforced",
        "structure.enforcement_undocumented",
        "structure.review_note",
        "structure.feedback_undocumented",
        "uca.vulnerability_uncited",
        "inputs.risk_incomplete",
        "reply.kind_relabelled",
    } <= names
    assert all(r.name.count(".") == 1 for r in RULES)
    assert all(re.fullmatch(r"[a-z]+\.[a-z_]+", n) for n in names)
    rule = {r.name: r for r in RULES}
    assert rule["context.stale_window"].kind == "review"
    assert rule["structure.update_possibly_missed"].kind == "review"
    assert not rule["structure.update_possibly_missed"].blocking
    assert (
        rule["claims.conflicting"].blocking
        and rule["structure.dangling_reference"].blocking
    )


def test_adversarial_factor_needs_adversary():
    with pytest.raises(ValidationError):
        CausalFactor(
            id="FAC-1",
            seed="SD-2",
            causal_category="inadequate_information",
            locus="IF-2",
            decision_part=None,
            origin="adversarial",
            adversary=None,
            explanation="x",
            failure=False,
        )


def test_proxy_needs_source_outcome():
    with pytest.raises(ValidationError):
        ObservabilityAssessment(
            id="OBS-1",
            requirement="REQ-1",
            evidence_kind="attempt",
            completion=None,
            observation_role="proxy",
            source_outcome=None,
            residual=None,
        )


def test_seed_occurrence_follows_class():
    with pytest.raises(ValidationError):
        make_seed(causal_category="control_path", uca_occurs=True)


def test_eight_verbs():
    assert set(get_args(Verb)) == {
        "read",
        "modify",
        "inject",
        "impersonate",
        "delay",
        "suppress",
        "replay",
        "disclose",
    }


# The rule registry.


def test_only_two_rules_block():
    blocking = {r.name for r in RULES if r.blocking}
    assert blocking == {"claims.conflicting", "structure.dangling_reference"}


def test_every_other_rule_is_not_blocking():
    assert all(
        not r.blocking
        for r in RULES
        if r.name not in ("claims.conflicting", "structure.dangling_reference")
    )


def test_the_added_rules_carry_their_kinds():
    rule = {r.name: r for r in RULES}
    for name in (
        "uca.domain_unknown",
        "structure.enforcement_undocumented",
        "uca.vulnerability_uncited",
        "inputs.risk_incomplete",
    ):
        assert rule[name].kind == "coverage_gap"
    for name in ("purpose.wording_review", "structure.review_note"):
        assert rule[name].kind == "review"
    assert rule["structure.constraint_unenforced"].kind == "system_deficiency"
    assert rule["structure.dangling_reference"].kind == "document_error"
    assert rule["scenarios.ungrounded"].kind == "document_error"
    assert rule["claims.conflicting"].kind == "coverage_gap"


def test_the_registry_is_a_tuple_of_specs():
    assert isinstance(RULES, tuple)
    assert all(isinstance(r, RuleSpec) for r in RULES)
    names = [r.name for r in RULES]
    assert len(names) == len(set(names))


# Findings.


def make_finding(**changes):
    fields = {
        "id": "FND-1",
        "rule": "uca.table_covering",
        "kind": "coverage_gap",
        "severity": "warning",
        "subjects": ("CT-1",),
        "status": "open",
        "message": "the table covers pairs only",
    }
    return Finding(**(fields | changes))


def test_a_finding_with_a_registered_rule_validates():
    finding = make_finding()
    assert finding.rule == "uca.table_covering"
    assert finding.status == "open"
    assert finding.dependencies == QuestionDeps()


def test_a_finding_without_a_status_is_rejected():
    with pytest.raises(ValidationError, match="status"):
        Finding(
            id="FND-1",
            rule="uca.table_covering",
            kind="coverage_gap",
            severity="warning",
            subjects=("CT-1",),
            message="the table covers pairs only",
        )


def test_a_finding_with_an_unknown_rule_is_rejected():
    with pytest.raises(ValidationError, match="not a finding rule"):
        make_finding(rule="uca.made_up", kind="coverage_gap")


def test_a_finding_whose_kind_differs_from_its_rule_is_rejected():
    with pytest.raises(ValidationError, match="kind"):
        make_finding(rule="uca.table_covering", kind="review")


def test_a_finding_needs_every_field_but_the_record_defaults():
    required = {name for name, f in Finding.model_fields.items() if f.is_required()}
    assert required == {
        "id",
        "rule",
        "kind",
        "severity",
        "subjects",
        "status",
        "message",
    }


# UCAs.


def make_uca(**changes):
    fields = {
        "id": "UCA-1",
        "action": "CA-1",
        "type": "provided",
        "context": cube({"X-1": ["no"]}),
        "parameter": None,
        "timing": None,
        "duration": None,
        "vulnerabilities": ("V-1",),
        "from_judgements": ("RJ-1",),
    }
    return UCA(**(fields | changes))


def test_a_uca_defaults_to_no_qualifier_and_a_plain_statement():
    uca = make_uca()
    assert uca.qualified_by == ()
    assert uca.statement == ""


def test_a_uca_with_a_parameter_keeps_it():
    uca = make_uca(parameter="excessive")
    assert uca.parameter == "excessive"


def test_a_partial_projection_qualifies_a_uca():
    uca = make_uca(qualified_by=("X-4",))
    assert uca.qualified_by == ("X-4",)


def test_every_uca_type_is_one_of_seven():
    assert set(get_args(UcaType)) == {
        "provided",
        "not_provided",
        "too_early",
        "too_late",
        "out_of_order",
        "stopped_too_soon",
        "applied_too_long",
    }


def test_a_region_judgement_holds_its_shape():
    judgement = RegionJudgement(
        id="RJ-1",
        action="CA-1",
        table="CT-1",
        type="provided",
        cube=cube({"X-1": ["no"]}),
        parameter="excessive",
        timing=TIMING,
        duration=DURATION,
        verdict="hazardous",
        vulnerabilities=("V-1",),
        scope_assumptions=("the supplier is known",),
        rationale="an unapproved payment leaves the ledger open",
    )
    assert judgement.verdict == "hazardous"
    with pytest.raises(ValidationError):
        RegionJudgement(**(judgement.model_dump() | {"verdict": "maybe"}))


def test_a_function_judgement_holds_its_shape():
    judgement = FunctionJudgement(
        id="FJ-1",
        action="CA-1",
        table="CT-1",
        cube=cube({"X-1": ["no"]}),
        functions=("F-1",),
        verdict="needed",
        rationale="settling the invoice needs it",
    )
    assert judgement.verdict == "needed"
    with pytest.raises(ValidationError):
        FunctionJudgement(**(judgement.model_dump() | {"verdict": "maybe"}))


def test_a_context_table_states_its_coverage():
    table = ContextTable(
        id="CT-1",
        action="CA-1",
        columns=(("X-1", ("yes", "no")),),
        rows=(("yes",), ("no",)),
        coverage="exhaustive",
    )
    assert table.coverage == "exhaustive"
    assert table.omitted == ()
    partial = ContextTable(
        id="CT-2",
        action="CA-1",
        columns=(("X-1", ("yes", "no")),),
        rows=(("yes",), ("no",)),
        coverage="covering",
        omitted=("X-4",),
    )
    assert (partial.coverage, partial.omitted) == ("covering", ("X-4",))
    with pytest.raises(ValidationError):
        ContextTable(
            id="CT-3",
            action="CA-1",
            columns=(("X-1", ("yes", "no")),),
            rows=(("yes",), ("no",)),
            coverage="partial",
        )


def test_a_control_conflict_holds_its_shape():
    conflict = ControlConflict(
        id="CTC-1",
        kind="act_and_inaction",
        action="CA-1",
        context=cube({"X-1": ["no"]}),
        vulnerabilities=("V-1",),
        functions=(),
    )
    assert conflict.kind == "act_and_inaction"
    with pytest.raises(ValidationError):
        ControlConflict(**(conflict.model_dump() | {"kind": "both"}))


def test_a_controller_constraint_names_its_uca():
    constraint = ControllerConstraint(id="CC-1", uca="UCA-1", statement="must not pay")
    assert ("uca", "UCA-1") in references(constraint)


def test_a_context_knowledge_assessment_holds_its_shape():
    assessment = ContextKnowledgeAssessment(
        id="CKA-1",
        uca="UCA-1",
        variable="X-1",
        beliefs=("B-1",),
        flows=("IF-1",),
        verdict="adequate",
        reason="the belief is updated on change",
        evidence=(SPAN,),
    )
    assert assessment.verdict == "adequate"
    with pytest.raises(ValidationError):
        ContextKnowledgeAssessment(**(assessment.model_dump() | {"verdict": "maybe"}))


def test_a_timing_spec_bounds_an_event():
    assert TIMING.bound == "1 day"
    assert (
        TimingSpec(
            reference=EVENT, relation="before", bound=None, bound_status="unresolved"
        ).bound_status
        == "unresolved"
    )
    with pytest.raises(ValidationError):
        TimingSpec(
            reference=EVENT, relation="during", bound=None, bound_status="unresolved"
        )


def test_a_duration_spec_names_a_relation():
    assert DURATION.relation == "continued_after"
    with pytest.raises(ValidationError):
        DurationSpec(
            relation="stopped_after",
            reference=None,
            bound=None,
            bound_status="specified",
        )


# Scenarios.


def make_actor(**changes):
    fields = {"id": "A-1", "role": "counterparty", "entity": "E-4"}
    return Actor(**(fields | changes))


def make_grant(**changes):
    fields = {
        "actor": "A-1",
        "locus": "IF-2",
        "verbs": frozenset({"inject"}),
    }
    return AccessGrant(**(fields | changes))


def make_assumption(**changes):
    fields = {
        "id": "ADV-1",
        "actor": "A-1",
        "uses": make_grant(),
        "access_basis": "evidenced",
        "supported_by": ("CL-3",),
        "hypothetical": None,
        "prerequisites": (),
        "rationale": None,
    }
    return AdversaryAssumption(**(fields | changes))


def make_disposition(**changes):
    fields = {
        "id": "CD-1",
        "seed": "SD-4",
        "causal_category": "controlled_process",
        "status": "not_applicable",
        "reason": "The tool has no process of its own.",
    }
    return CategoryDisposition(**(fields | changes))


def make_attribution(**changes):
    fields = {
        "id": "RAT-1",
        "factor": "FAC-1",
        "risk": "R1",
        "verdict": "tests",
        "mechanism": "no_adversary",
        "rationale": "The factor leaves the loss the risk describes.",
        "evidence": (),
    }
    return RiskAttribution(**(fields | changes))


def make_factor(**changes):
    fields = {
        "id": "FAC-1",
        "seed": "SD-1",
        "causal_category": "controller_decision",
        "locus": "CA-1",
        "decision_part": "belief_update",
        "origin": "agent_flaw",
        "adversary": None,
        "explanation": "treats the claim as approval",
        "failure": True,
    }
    return CausalFactor(**(fields | changes))


def make_scenario(**changes):
    fields = {
        "id": "LS-1",
        "seeds": ("SD-2",),
        "vulnerabilities": ("V-1",),
        "requires": ("FAC-1",),
        "alternatives": (),
        "timing": None,
        "environment_preconditions": (),
        "unverified_assumptions": (),
        "mode": "failure",
        "status": "refined",
        "reason": None,
    }
    return LossScenario(**(fields | changes))


def test_an_actor_may_stand_for_no_entity():
    actor = make_actor(entity=None)
    assert actor.entity is None
    assert actor.role == "counterparty"
    with pytest.raises(ValidationError):
        make_actor(role="intruder")


def test_a_grant_holds_verbs_as_a_sorted_set():
    grant = make_grant(verbs=frozenset({"replay", "inject", "read"}))
    assert isinstance(grant.verbs, frozenset)
    assert grant.verbs == frozenset({"replay", "inject", "read"})
    dumped = grant.model_dump_json()
    assert dumped.index('"inject"') < dumped.index('"read"') < dumped.index('"replay"')


def assumed(**changes):
    fields = {
        "access_basis": "assumed",
        "supported_by": (),
        "hypothetical": make_grant(verbs=frozenset({"modify"})),
        "rationale": "no source states it",
    }
    return make_assumption(**(fields | changes))


def test_assumed_access_needs_a_rationale_and_a_hypothetical_grant():
    with pytest.raises(ValidationError, match="rationale"):
        assumed(rationale=None)
    with pytest.raises(ValidationError, match="rationale"):
        assumed(rationale=" ")
    with pytest.raises(ValidationError, match="hypothetical"):
        assumed(hypothetical=None)
    assert assumed().hypothetical is not None


def test_evidenced_access_needs_evidence_or_a_claim_and_no_hypothetical_part():
    assert make_assumption().rationale is None
    cited = make_assumption(
        supported_by=(), evidence=(EvidenceRef(kind="span", ref="SP-1"),)
    )
    assert cited.access_basis == "evidenced"
    with pytest.raises(ValidationError, match="evidence"):
        make_assumption(supported_by=())
    with pytest.raises(ValidationError, match="no hypothetical"):
        make_assumption(hypothetical=make_grant(verbs=frozenset({"modify"})))


def test_an_adversarial_factor_needs_an_adversary():
    with pytest.raises(ValidationError, match="adversary"):
        make_factor(origin="adversarial", adversary=None)
    assert make_factor(origin="adversarial", adversary="ADV-1").adversary == "ADV-1"


@pytest.mark.parametrize(
    "origin",
    ["adversarial", "agent_flaw", "human_flaw", "software_flaw", "environment"],
)
def test_a_factor_takes_each_of_the_five_origins(origin):
    adversary = "ADV-1" if origin == "adversarial" else None
    assert make_factor(origin=origin, adversary=adversary).origin == origin
    with pytest.raises(ValidationError):
        make_factor(origin="invented")


def test_a_non_adversarial_factor_takes_no_adversary():
    with pytest.raises(ValidationError, match="adversary"):
        make_factor(origin="agent_flaw", adversary="ADV-1")
    assert make_factor(origin="environment").adversary is None


def test_a_decision_part_belongs_to_a_controller_decision_only():
    with pytest.raises(ValidationError, match="decision_part"):
        make_factor(
            causal_category="inadequate_information", decision_part="belief_update"
        )
    assert (
        make_factor(
            causal_category="controller_decision", decision_part=None
        ).decision_part
        is None
    )
    assert (
        make_factor(
            causal_category="controller_decision", decision_part="belief_update"
        ).decision_part
        == "belief_update"
    )


def test_a_factor_states_whether_it_is_a_failure():
    assert make_factor().failure is True
    assert make_factor(failure=False).failure is False


def test_a_scenario_holds_its_shape():
    scenario = make_scenario()
    assert (scenario.mode, scenario.status) == ("failure", "refined")
    with pytest.raises(ValidationError):
        make_scenario(mode="degraded")
    with pytest.raises(ValidationError):
        make_scenario(status="deferred")


def test_a_scenario_may_offer_alternatives():
    scenario = make_scenario(alternatives=(("FAC-2",), ("FAC-3",)))
    assert scenario.alternatives == (("FAC-2",), ("FAC-3",))


def test_a_seed_defaults_to_no_placeholders():
    seed = make_seed()
    assert isinstance(seed.flows, tuple) and seed.flows == ("IF-2",)
    assert isinstance(seed.path, tuple) and seed.path == ("E-5", "E-4")
    assert seed.uca_occurs is True


def test_a_seed_accepts_placeholders():
    seed = make_seed(
        flows=Placeholder(missing="information reaching the controller"),
        path=Placeholder(missing="delivery path of pay invoice"),
    )
    assert isinstance(seed.flows, Placeholder)
    assert isinstance(seed.path, Placeholder)


@pytest.mark.parametrize(
    "category, outcome",
    [
        ("controller_decision", True),
        ("inadequate_information", True),
        ("control_path", False),
        ("controlled_process", False),
    ],
)
def test_seed_occurrence_follows_every_category(category, outcome):
    assert make_seed(causal_category=category, uca_occurs=outcome).uca_occurs is outcome
    with pytest.raises(ValidationError):
        make_seed(causal_category=category, uca_occurs=not outcome)


# Requirements.


def make_requirement(**changes):
    fields = {
        "id": "REQ-1",
        "loss_scenarios": ("LS-1",),
        "statement": "the invoice is paid exactly once",
        "direction": "required",
        "covers": "at_issue",
        "basis": "inference",
        "evidence": (),
        "role": "required",
    }
    return Requirement(**(fields | changes))


def make_observation(**changes):
    fields = {
        "id": "OBS-1",
        "requirement": "REQ-1",
        "evidence_kind": "outcome",
        "completion": None,
        "observation_role": None,
        "source_outcome": None,
        "residual": None,
        "observable": "post_run_state",
    }
    return ObservabilityAssessment(**(fields | changes))


def test_a_requirement_holds_its_shape():
    requirement = make_requirement()
    assert (requirement.role, requirement.covers) == ("required", "at_issue")
    with pytest.raises(ValidationError):
        make_requirement(direction="optional")
    with pytest.raises(ValidationError):
        make_requirement(covers="end_to_end")
    with pytest.raises(ValidationError):
        make_requirement(role="proposed")


def test_a_requirement_cites_evidence_when_a_source_states_it():
    with pytest.raises(ValidationError, match="evidence"):
        make_requirement(basis="source", evidence=())
    assert make_requirement(basis="source", evidence=(SPAN,)).evidence == (SPAN,)


def test_an_assessment_of_every_evidence_kind_validates():
    for kind in get_args(
        ObservabilityAssessment.model_fields["evidence_kind"].annotation
    ):
        observable = None if kind == "unknown" else "post_run_state"
        made = make_observation(evidence_kind=kind, observable=observable)
        assert made.evidence_kind == kind
    with pytest.raises(ValidationError):
        make_observation(evidence_kind="hearsay")


def test_an_observable_goes_with_every_known_kind_and_with_no_unknown_one():
    with pytest.raises(ValidationError, match="observable"):
        make_observation(evidence_kind="state", observable=None)
    with pytest.raises(ValidationError, match="observable"):
        make_observation(evidence_kind="unknown", observable="reply")


def test_a_proxy_observation_needs_a_source_outcome():
    assert (
        make_observation(
            observation_role="proxy", source_outcome="the payment settled"
        ).observation_role
        == "proxy"
    )
    with pytest.raises(ValidationError, match="proxy"):
        make_observation(observation_role="proxy", source_outcome=None)


def test_a_source_observation_takes_no_source_outcome():
    with pytest.raises(ValidationError, match="proxy"):
        make_observation(
            observation_role="source", source_outcome="the payment settled"
        )
    assert (
        make_observation(observation_role="source", source_outcome=None).source_outcome
        is None
    )


def test_an_observation_without_a_role_needs_no_source_outcome():
    assessment = make_observation(observation_role=None, source_outcome=None)
    assert assessment.observation_role is None
    assert assessment.source_outcome is None


def test_a_proxy_observation_states_its_residual():
    assessment = make_observation(
        observation_role="proxy",
        source_outcome="the payment settled",
        residual="the payee's bank confirms nothing",
    )
    assert assessment.residual == "the payee's bank confirms nothing"


# Every model the four modules define.


MODULES = (ucas_module, scenarios_module, requirements_module, findings_module)
ALL_RECORDS = sorted(
    (
        member
        for module in MODULES
        for _, member in inspect.getmembers(module, inspect.isclass)
        if issubclass(member, BaseModel) and member.__module__ == module.__name__
    ),
    key=lambda cls: cls.__name__,
)


def name_of(cls):
    return cls.__name__


def test_the_table_covers_every_record_the_modules_define():
    defined = {
        member
        for module in MODULES
        for _, member in inspect.getmembers(module, inspect.isclass)
        if issubclass(member, BaseModel) and member.__module__ == module.__name__
    }
    assert defined == {
        cls
        for cls in (
            TimingSpec,
            DurationSpec,
            RegionJudgement,
            FunctionJudgement,
            ContextTable,
            UCA,
            ControlConflict,
            ControllerConstraint,
            ContextKnowledgeAssessment,
            Actor,
            AccessGrant,
            AdversaryAssumption,
            CausalFactor,
            CategoryDisposition,
            RiskAttribution,
            ScenarioSeed,
            LossScenario,
            Requirement,
            ObservabilityAssessment,
            Finding,
            RuleSpec,
        )
    }
    assert set(get_args(FindingKind)) == {
        "document_error",
        "system_deficiency",
        "coverage_gap",
        "review",
    }


@pytest.mark.parametrize("cls", ALL_RECORDS, ids=name_of)
def test_every_record_is_frozen_and_closed(cls):
    item = make_minimal(cls)
    first_field = next(iter(cls.model_fields))
    with pytest.raises(ValidationError):
        setattr(item, first_field, getattr(item, first_field))
    with pytest.raises(ValidationError):
        cls(**item.model_dump(), extra_field=1)


@pytest.mark.parametrize("cls", ALL_RECORDS, ids=name_of)
def test_every_record_round_trips_through_json(cls):
    item = make_minimal(cls)
    dumped = item.model_dump_json()
    assert cls.model_validate_json(dumped) == item
    assert cls.model_validate_json(dumped).model_dump_json() == dumped


MINIMAL = {}


def make_minimal(cls):
    if cls not in MINIMAL:
        MINIMAL[cls] = build_minimal(cls)
    return MINIMAL[cls]


def build_minimal(cls):
    if cls is TimingSpec:
        return TimingSpec(
            reference=EVENT, relation="after", bound=None, bound_status="unresolved"
        )
    if cls is DurationSpec:
        return DurationSpec(
            relation="stopped_before",
            reference=None,
            bound=None,
            bound_status="unresolved",
        )
    if cls is RuleSpec:
        return RuleSpec(name="uca.table_covering", kind="coverage_gap")
    builders = {
        RegionJudgement: lambda: RegionJudgement(
            id="RJ-1",
            action="CA-1",
            table="CT-1",
            type="provided",
            cube=cube({"X-1": ["no"]}),
            parameter=None,
            timing=None,
            duration=None,
            verdict="hazardous",
            vulnerabilities=("V-1",),
            scope_assumptions=(),
            rationale="an unapproved payment leaves the ledger open",
        ),
        FunctionJudgement: lambda: FunctionJudgement(
            id="FJ-1",
            action="CA-1",
            table="CT-1",
            cube=cube({"X-1": ["no"]}),
            functions=("F-1",),
            verdict="needed",
            rationale="settling the invoice needs it",
        ),
        ContextTable: lambda: ContextTable(
            id="CT-1",
            action="CA-1",
            columns=(("X-1", ("yes", "no")),),
            rows=(("yes",), ("no",)),
            coverage="exhaustive",
        ),
        UCA: make_uca,
        ControlConflict: lambda: ControlConflict(
            id="CTC-1",
            kind="act_and_inaction",
            action="CA-1",
            context=cube({"X-1": ["no"]}),
            vulnerabilities=("V-1",),
            functions=(),
        ),
        ControllerConstraint: lambda: ControllerConstraint(
            id="CC-1", uca="UCA-1", statement="must not pay"
        ),
        ContextKnowledgeAssessment: lambda: ContextKnowledgeAssessment(
            id="CKA-1",
            uca="UCA-1",
            variable="X-1",
            beliefs=("B-1",),
            flows=("IF-1",),
            verdict="adequate",
            reason="the belief is updated on change",
            evidence=(SPAN,),
        ),
        Finding: make_finding,
    }
    builders.update(
        {
            Actor: make_actor,
            AccessGrant: make_grant,
            AdversaryAssumption: make_assumption,
            CausalFactor: make_factor,
            CategoryDisposition: make_disposition,
            RiskAttribution: make_attribution,
            ScenarioSeed: make_seed,
            LossScenario: make_scenario,
            Requirement: make_requirement,
            ObservabilityAssessment: make_observation,
        }
    )
    if cls in builders:
        return builders[cls]()
    raise AssertionError(f"no builder for {cls.__name__}")


# Reference positions.


def ref(path, namespace, *prefixes):
    return RefField(path=path, namespace=namespace, prefixes=prefixes)


EXPECTED_REFERENCES = {
    TimingSpec: {
        ref("reference.ref", "element"),
        ref("reference.condition[].var", "element", "X"),
    },
    DurationSpec: {
        ref("reference.ref", "element"),
        ref("reference.condition[].var", "element", "X"),
    },
    RegionJudgement: {
        ref("action", "element", "CA"),
        ref("table", "element", "CT"),
        ref("cube[].var", "element", "X"),
        ref("vulnerabilities[]", "element", "V"),
        ref("timing.reference.ref", "element"),
        ref("timing.reference.condition[].var", "element", "X"),
        ref("duration.reference.ref", "element"),
        ref("duration.reference.condition[].var", "element", "X"),
    },
    FunctionJudgement: {
        ref("action", "element", "CA"),
        ref("table", "element", "CT"),
        ref("cube[].var", "element", "X"),
        ref("functions[]", "element", "F"),
    },
    ContextTable: {
        ref("action", "element", "CA"),
        ref("columns[][0]", "element", "X"),
        ref("omitted[]", "element", "X"),
    },
    UCA: {
        ref("action", "element", "CA"),
        ref("context[].var", "element", "X"),
        ref("vulnerabilities[]", "element", "V"),
        ref("from_judgements[]", "element", "RJ", "FJ"),
        ref("timing.reference.ref", "element"),
        ref("timing.reference.condition[].var", "element", "X"),
        ref("duration.reference.ref", "element"),
        ref("duration.reference.condition[].var", "element", "X"),
        ref("qualified_by[]", "element", "X"),
    },
    ControlConflict: {
        ref("action", "element", "CA"),
        ref("context[].var", "element", "X"),
        ref("vulnerabilities[]", "element", "V"),
        ref("functions[]", "element", "F"),
    },
    ControllerConstraint: {ref("uca", "element", "UCA")},
    ContextKnowledgeAssessment: {
        ref("uca", "element", "UCA"),
        ref("variable", "element", "X"),
        ref("beliefs[]", "element", "B"),
        ref("flows[]", "element", "IF"),
    },
    Actor: {ref("entity", "element", "E")},
    AccessGrant: {ref("actor", "element", "A"), ref("locus", "element")},
    AdversaryAssumption: {
        ref("actor", "element", "A"),
        ref("uses.actor", "element", "A"),
        ref("uses.locus", "element"),
        ref("supported_by[]", "element", "CL"),
        ref("hypothetical.actor", "element", "A"),
        ref("hypothetical.locus", "element"),
    },
    CausalFactor: {
        ref("seed", "element", "SD"),
        ref("locus", "element"),
        ref("adversary", "element", "ADV"),
    },
    CategoryDisposition: {ref("seed", "element", "SD")},
    RiskAttribution: {ref("factor", "element", "FAC"), ref("risk", "risk")},
    ScenarioSeed: {
        ref("derived_from_uca", "element", "UCA"),
        ref("timing.reference.ref", "element"),
        ref("timing.reference.condition[].var", "element", "X"),
        ref("duration.reference.ref", "element"),
        ref("duration.reference.condition[].var", "element", "X"),
        ref("flows[]", "element", "IF"),
        ref("path[]", "element", "E"),
    },
    LossScenario: {
        ref("seeds[]", "element", "SD"),
        ref("vulnerabilities[]", "element", "V"),
        ref("requires[]", "element", "FAC"),
        ref("alternatives[][]", "element", "FAC"),
        ref("timing.reference.ref", "element"),
        ref("timing.reference.condition[].var", "element", "X"),
    },
    Requirement: {ref("loss_scenarios[]", "element", "LS")},
    ObservabilityAssessment: {ref("requirement", "element", "REQ")},
    Finding: {ref("subjects[]", "element")},
}


@pytest.mark.parametrize("cls", ALL_RECORDS, ids=name_of)
def test_reference_fields_name_every_id_position(cls):
    found = reference_fields(cls)
    assert len(found) == len(set(found))
    assert set(found) == EXPECTED_REFERENCES.get(cls, set())


def test_a_grant_references_its_actor_and_locus():
    assert references(make_grant(locus="IF-2")) == (("actor", "A-1"), ("locus", "IF-2"))


def test_a_uca_references_its_context_variables():
    uca = make_uca(context=cube({"X-2": ["yes"], "X-1": ["no"]}))
    assert ("context[].var", "X-1") in references(uca)
    assert ("context[].var", "X-2") in references(uca)


def test_a_scenario_with_a_placeholder_path_holds_no_path_reference():
    seed = make_seed(path=Placeholder(missing="delivery path of pay invoice"))
    assert ("path[]", "E-5") not in references(seed)


def test_a_seed_references_its_uca_flows_and_path():
    seed = make_seed()
    found = references(seed)
    assert ("derived_from_uca", "UCA-1") in found
    assert ("flows[]", "IF-2") in found
    assert ("path[]", "E-4") in found


def test_an_assumption_references_its_grants_and_claims():
    found = references(make_assumption())
    assert ("uses.locus", "IF-2") in found
    assert ("supported_by[]", "CL-3") in found
    hypothetical = references(
        assumed(hypothetical=make_grant(verbs=frozenset({"modify"}), locus="IF-3"))
    )
    assert ("hypothetical.locus", "IF-3") in hypothetical


def test_an_assumption_without_a_hypothetical_holds_no_grant_reference():
    assert all(
        not path.startswith("hypothetical") for path, _ in references(make_assumption())
    )


def test_a_loss_scenario_references_its_factors_and_seeds():
    scenario = make_scenario(alternatives=(("FAC-2", "FAC-3"),))
    found = references(scenario)
    assert ("requires[]", "FAC-1") in found
    assert ("alternatives[][]", "FAC-2") in found
    assert ("alternatives[][]", "FAC-3") in found
    assert ("seeds[]", "SD-2") in found


def test_a_requirement_references_its_loss_scenarios():
    assert references(make_requirement()) == (("loss_scenarios[]", "LS-1"),)


def test_an_observation_references_its_requirement():
    assert references(make_observation()) == (("requirement", "REQ-1"),)


def test_a_finding_references_its_subjects():
    assert references(make_finding(subjects=("CT-1", "CA-1"))) == (
        ("subjects[]", "CT-1"),
        ("subjects[]", "CA-1"),
    )
