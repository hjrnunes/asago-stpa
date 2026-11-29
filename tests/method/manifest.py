"""The per-action manifest: the answer fields and the consequence of every action.

Each row says which fields the action's answer model has, which fixture its
sample runs on, and what applying the sample (or the check) must produce. Each
step's tests append the rows of their own actions.
"""

import json
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from method_helpers import Applied

from asago_stpa.delta import CandidateDelta
from asago_stpa.ids import constraint_id
from asago_stpa.inputs.spans import segment
from asago_stpa.method.spec import ActionSpec
from asago_stpa.model.base import CubeEntry, EvidenceRef, cube
from asago_stpa.model.claims import Claim, ClaimConflict
from asago_stpa.model.findings import Finding
from asago_stpa.model.inputs import Span, ToolElement
from asago_stpa.model.ledger import DeterministicRun
from asago_stpa.model.purpose import (
    Loss,
    RiskDisposition,
    SystemConstraint,
    SystemFunction,
    Value,
    Vulnerability,
)
from asago_stpa.model.requirements import ObservabilityAssessment, Requirement
from asago_stpa.model.scenarios import (
    Actor,
    AdversaryAssumption,
    CausalFactor,
    LossScenario,
    ScenarioSeed,
)
from asago_stpa.model.structure import (
    Belief,
    BeliefUpdate,
    ConstraintActionAssessment,
    ContextSelection,
    ControlAction,
    ControlFlow,
    CoordinationAssessment,
    Entity,
    InformationFlow,
    InformationItem,
    LoopConditionAssessment,
    Responsibility,
    ResponsibilityAllocation,
    ResponsibilityConstraint,
    Variable,
)
from asago_stpa.model.ucas import (
    UCA,
    CellAssessment,
    ContextKnowledgeAssessment,
    ContextTable,
    ControlConflict,
    ControllerConstraint,
    FunctionJudgement,
    RegionJudgement,
)


@dataclass(frozen=True)
class ActionCase:
    """One action of the method as the tests see it.

    `consequence` is the row's assertion over the applied sample. `sample` is
    the reply payload of a judgement action, `snapshot_fixture` the name of the
    fixture it runs on.
    """

    name: str
    answer_fields: tuple[str, ...]
    consequence: Callable[[Applied], bool]
    sample: dict | None = None
    snapshot_fixture: str | None = None


def _records(applied: Applied, kind: type) -> tuple:
    return tuple(r for r in applied.records if isinstance(r, kind))


def _scope(applied: Applied) -> bool:
    return applied.created == {"Scope": 1}


def _stakeholders(applied: Applied) -> bool:
    return applied.created == {"Stakeholder": 3}


def _values(applied: Applied) -> bool:
    values = _records(applied, Value)
    owners = {value.stakeholder for value in values}
    return applied.created == {"Value": 2} and owners == {applied.subject.key}


def _losses(applied: Applied) -> bool:
    losses = _records(applied, Loss)
    sources = {loss.from_values for loss in losses}
    return applied.created == {"Loss": 2} and sources == {(applied.subject.key,)}


def _disposition(applied: Applied) -> bool:
    (disposition,) = _records(applied, RiskDisposition)
    (loss,) = _records(applied, Loss)
    return (
        applied.created == {"Loss": 1, "RiskDisposition": 1}
        and disposition.risk == applied.subject.key
        and disposition.losses == (loss.id,)
    )


def _untraced(applied: Applied) -> bool:
    findings = _records(applied, Finding)
    return applied.created == {"Finding": 2} and {f.rule for f in findings} == {
        "risks.untraced"
    }


def _vulnerabilities(applied: Applied) -> bool:
    found = _records(applied, Vulnerability)
    return applied.created == {"Vulnerability": 2} and {v.losses for v in found} == {
        ("L-1",)
    }


def _reworded(applied: Applied) -> bool:
    (finding,) = _records(applied, Finding)
    (edit,) = applied.delta.edits
    return (
        applied.created == {"Finding": 1}
        and finding.rule == "purpose.wording_review"
        and (edit.id, edit.rev) == (applied.subject.key, 0)
    )


def _constraint(applied: Applied) -> bool:
    (constraint,) = _records(applied, SystemConstraint)
    (new,) = applied.delta.new
    subject = applied.subject
    return (
        applied.created == {"SystemConstraint": 1}
        and constraint.form == subject.scope
        and constraint.vulnerabilities == (subject.key,)
        and new.record.id == constraint_id(subject.key, subject.scope)
    )


def _functions(applied: Applied) -> bool:
    found = _records(applied, SystemFunction)
    return applied.created == {"SystemFunction": 2} and found[0].from_goals == (
        "VAL-1",
    )


def _system_variable(applied: Applied) -> bool:
    (variable,) = _records(applied, Variable)
    (claim,) = _records(applied, Claim)
    (edit,) = applied.delta.edits
    return (
        applied.created == {"Variable": 1, "Claim": 1}
        and variable.subject == "system"
        and (claim.subject, claim.attribute) == (variable.id, "domain")
        and edit.id == applied.subject.key
        and [name for name, _ in edit.fields] == ["about"]
    )


def _decomposed(applied: Applied) -> bool:
    (variable,) = _records(applied, Variable)
    (edit,) = (e for e in applied.delta.edits if e.id == applied.subject.key)
    ((name, value),) = edit.fields
    return (
        applied.created == {"Variable": 1}
        and variable.subject == "system"
        and edit.id == applied.subject.key
        and name == "computed_from_variables"
        and json.loads(value)[-1] == "n1"
    )


def _capped(applied: Applied) -> bool:
    findings = _records(applied, Finding)
    return applied.created == {"Finding": 2} and {f.rule for f in findings} == {
        "structure.cap_reached"
    }


def _segmented(applied: Applied) -> bool:
    wanted = segment(applied.before.input.use_case, 1)
    spans = _records(applied, Span)
    return (
        applied.subject.key == applied.before.input.use_case.id
        and applied.created == {"Span": len(wanted)}
        and [(s.id, s.document, s.start, s.end, s.text) for s in spans]
        == [(s.id, s.document, s.start, s.end, s.text) for s in wanted]
    )


def _candidates(applied: Applied) -> bool:
    found = _records(applied, Entity)
    cited = (EvidenceRef(kind="span", ref=applied.subject.key),)
    return (
        applied.created == {"Entity": 2}
        and not any(entity.confirmed for entity in found)
        and {entity.evidence for entity in found} == {cited}
    )


def _seeded(applied: Applied) -> bool:
    elements = _records(applied, ToolElement)
    (action,) = _records(applied, ControlAction)
    claims = _records(applied, Claim)
    return (
        applied.created == {"ToolElement": 5, "ControlAction": 1, "Claim": 2}
        and [element.id for element in elements]
        == ["TL-1", "TA-1", "TA-2", "TA-3", "TA-4"]
        and (action.label, action.issuers, action.confirmed, action.seeded_from)
        == ("pay_invoice", (), False, "TL-1")
        and {claim.subject for claim in claims} == {"TA-3", "TA-4"}
    )


def _assigned(applied: Applied) -> bool:
    responsibilities = _records(applied, Responsibility)
    allocations = _records(applied, ResponsibilityAllocation)
    (added,) = _records(applied, Entity)
    return (
        applied.created
        == {"Responsibility": 2, "ResponsibilityAllocation": 3, "Entity": 1}
        and {a.responsibility for a in allocations} == {r.id for r in responsibilities}
        and added.id in {a.holder for a in allocations}
        and {edit.id for edit in applied.delta.edits} == {"E-1", "E-2"}
    )


def _responsibility_constraints(applied: Applied) -> bool:
    found = _records(applied, ResponsibilityConstraint)
    return (
        applied.created == {"ResponsibilityConstraint": 2}
        and {c.responsibility for c in found} == {applied.subject.key}
        and [c.basis for c in found] == ["source", "inference"]
    )


def _identified_actions(applied: Applied) -> bool:
    (action,) = _records(applied, ControlAction)
    (edit,) = applied.delta.edits
    return (
        applied.created == {"ControlAction": 1}
        and action.issuers == (applied.subject.key,)
        and action.seeded_from is None
        and edit.id == "CA-2"
        and dict(edit.fields)["issuers"] == f'["{applied.subject.key}"]'
    )


def _allocated(applied: Applied) -> bool:
    (edit,) = applied.delta.edits
    return (
        applied.created == {}
        and edit.id == applied.subject.key
        and edit.fields == (("subject", '"E-2"'),)
    )


def _beliefs(applied: Applied) -> bool:
    found = _records(applied, Belief)
    category = applied.subject.scope.removeprefix("category=")
    return (
        applied.created == {"Belief": 2}
        and {belief.holder for belief in found} == {applied.subject.key}
        and {belief.category for belief in found} == {category}
        and [belief.represents for belief in found] == [("X-3",), ("X-4",)]
    )


def _belief_update(applied: Applied) -> bool:
    (item,) = _records(applied, InformationItem)
    (flow,) = _records(applied, InformationFlow)
    (update,) = _records(applied, BeliefUpdate)
    claims = _records(applied, Claim)
    return (
        applied.created
        == {"InformationItem": 1, "InformationFlow": 1, "BeliefUpdate": 1, "Claim": 2}
        and {claim.attribute for claim in claims}
        == {"implementation", "confidentiality"}
        and flow.item == item.id
        and (update.flow, update.belief) == (flow.id, applied.subject.key)
    )


def _control_path(applied: Applied) -> bool:
    (flow,) = _records(applied, ControlFlow)
    claims = {claim.attribute: claim for claim in _records(applied, Claim)}
    return (
        applied.created
        == {"ControlFlow": 1, "InformationItem": 1, "InformationFlow": 1, "Claim": 3}
        and flow.action == applied.subject.key
        and claims["effect"].subject == flow.id
        and claims["binding"].subject == applied.subject.key
        and claims["confidentiality"].subject
        == _records(applied, InformationItem)[0].id
    )


def _profiled(applied: Applied) -> bool:
    # The first subject is the first row, which only links: nothing is created.
    return applied.created == {} and applied.subject.scope == "row=1"


def _assessed(applied: Applied) -> bool:
    claims = _records(applied, Claim)
    return (
        applied.created == {"Claim": 2}
        and {claim.attribute for claim in claims} == {"authority", "freshness"}
        and {claim.subject for claim in claims} == {applied.subject.key}
    )


def _loop_conditions(applied: Applied) -> bool:
    found = _records(applied, LoopConditionAssessment)
    return (
        applied.created == {"LoopConditionAssessment": 2}
        and {a.variable for a in found} == {applied.subject.key}
        and [(a.condition, a.status) for a in found]
        == [("goal", "satisfied"), ("model", "not_satisfied")]
        and found[0].satisfied_by == ("R-2",)
        and found[0].evidence == (EvidenceRef(kind="span", ref="SP-1"),)
    )


def _enforced(applied: Applied) -> bool:
    (assessment,) = _records(applied, ConstraintActionAssessment)
    return (
        applied.created == {"ConstraintActionAssessment": 1}
        and assessment.constraint == applied.subject.key
        and (assessment.status, assessment.actions) == ("enforced", ("CA-1",))
        and applied.delta.findings == ()
    )


def _enumerated(applied: Applied) -> bool:
    (run,) = applied.delta.runs
    return (
        applied.created == {"DeterministicRun": 1}
        and applied.delta == CandidateDelta(runs=(run,))
        and (run.outcome, run.outputs) == ("produced", ("R-1",))
    )


def _coordinated(applied: Applied) -> bool:
    (assessment,) = _records(applied, CoordinationAssessment)
    (finding,) = _records(applied, Finding)
    subject = applied.subject
    return (
        applied.created == {"CoordinationAssessment": 1, "Finding": 1}
        and assessment.subject_kind == subject.scope
        and assessment.subjects == subject.subjects
        and assessment.answer == "inconsistent"
        and finding.rule == "coordination.models_inconsistent"
        and finding.subjects == subject.subjects
    )


def _structure_checked(applied: Applied) -> bool:
    findings = _records(applied, Finding)
    return applied.created == {"Finding": 2} and {
        (f.rule, f.subjects) for f in findings
    } == {
        ("structure.responsibility_unallocated", ("R-1",)),
        ("structure.responsibility_unallocated", ("R-2",)),
    }


def _reviewed(applied: Applied) -> bool:
    (finding,) = _records(applied, Finding)
    return (
        applied.created == {"Finding": 1}
        and finding.rule == "structure.review_note"
        and finding.message.startswith("every_process_controlled")
        and applied.delta.edits == ()
    )


def _revised(applied: Applied) -> bool:
    (edit,) = applied.delta.edits
    return (
        applied.created == {}
        and (edit.id, edit.rev) == ("CA-1", 0)
        and edit.fields == (("label", '"pay_approved_invoice"'),)
        and applied.delta.change.records == frozenset({"CA-1"})
    )


def _proposed(applied: Applied) -> bool:
    (run,) = applied.delta.runs
    return (
        applied.created == {"DeterministicRun": 1}
        and applied.delta == CandidateDelta(runs=(run,))
        and (run.subject, run.outcome) == ("CA-1", "produced")
        and run.outputs == ("X-1", "X-2", "X-4")
    )


def _selected(applied: Applied) -> bool:
    (selection,) = _records(applied, ContextSelection)
    (variable,) = _records(applied, Variable)
    (claim,) = _records(applied, Claim)
    return (
        applied.created == {"ContextSelection": 1, "Variable": 1, "Claim": 1}
        and (selection.action, selection.variables)
        == (applied.subject.key, ("X-1", "X-5", "X-4"))
        and (variable.id, variable.subject) == ("X-5", "system")
        and (claim.subject, claim.attribute) == ("X-5", "domain")
        and claim.scope.items == frozenset({"approved", "not approved"})
    )


def _tabled(applied: Applied) -> bool:
    (table,) = _records(applied, ContextTable)
    (finding,) = _records(applied, Finding)
    return (
        applied.created == {"ContextTable": 1, "Finding": 1}
        and (table.action, table.coverage, table.omitted)
        == ("CA-1", "exhaustive", ("X-4",))
        and tuple(variable for variable, _ in table.columns) == ("X-1", "X-2")
        and len(table.rows) == 6
        and (finding.rule, finding.subjects) == ("uca.domain_unknown", ("CA-1", "X-4"))
    )


def _regions_of(applied: Applied, types: tuple[str, ...], verdicts: tuple[str, ...]):
    """The region judgements of the sample, when they are of these types and
    verdicts in this order and all judge the table of `CA-1`."""
    regions = _records(applied, RegionJudgement)
    held = applied.created == {"RegionJudgement": len(verdicts)}
    shape = (tuple(r.type for r in regions), tuple(r.verdict for r in regions))
    where = {(r.action, r.table) for r in regions} == {("CA-1", "CT-1")}
    return regions if held and shape == (types, verdicts) and where else ()


def _provided(applied: Applied) -> bool:
    hazard, excluded = _regions_of(
        applied, ("provided", "provided"), ("hazardous", "excluded")
    )
    return (
        hazard.cube == (CubeEntry(var="X-1", values=frozenset({"revoked"})),)
        and hazard.vulnerabilities == ("V-1",)
        and excluded.scope_assumptions == ("The owner approved the invoice.",)
        and (hazard.parameter, hazard.timing, hazard.duration) == (None, None, None)
    )


def _not_provided(applied: Applied) -> bool:
    excluded, open_ = _regions_of(
        applied, ("not_provided", "not_provided"), ("excluded", "unresolved")
    )
    return excluded.vulnerabilities == ("V-1",) and open_.vulnerabilities == ()


def _timed(applied: Applied) -> bool:
    early, late = _regions_of(
        applied, ("too_early", "too_late"), ("hazardous", "hazardous")
    )
    return (
        early.timing is not None
        and early.timing.bound_status == "unresolved"
        and late.timing is not None
        and (late.timing.relation, late.timing.bound) == ("later_than", "1 day")
        and early.duration is None
    )


def _lasted(applied: Applied) -> bool:
    soon, long_ = _regions_of(
        applied, ("stopped_too_soon", "applied_too_long"), ("hazardous", "excluded")
    )
    return (
        soon.duration is not None
        and soon.duration.relation == "stopped_before"
        and long_.duration is not None
        and (long_.duration.reference, long_.duration.bound) == (None, "1 hour")
        and soon.timing is None
    )


def _needed(applied: Applied) -> bool:
    (judgement,) = _records(applied, FunctionJudgement)
    return (
        applied.created == {"FunctionJudgement": 1}
        and (judgement.action, judgement.table) == ("CA-1", "CT-1")
        and (judgement.functions, judgement.verdict) == (("F-1",), "needed")
        and applied.subject.key == "CA-1+F-1"
    )


def _expanded(applied: Applied) -> bool:
    cells = _records(applied, CellAssessment)
    return (
        applied.created == {"CellAssessment": 48}
        and Counter(c.verdict for c in cells) == {"hazardous": 6, "unassessed": 42}
        and {(c.action, c.table, c.type) for c in cells}
        == {("CA-1", "CT-1", "provided"), ("CA-1", "CT-1", "not_provided")}
        and {c.vulnerability for c in cells} == {"V-1", "V-5"}
    )


def _contradicted(applied: Applied) -> bool:
    (finding,) = _records(applied, Finding)
    (update,) = applied.delta.question_updates
    return (
        applied.created == {"Finding": 1}
        and (finding.rule, finding.subjects)
        == ("uca.contradictory_judgements", ("CA-1", "CT-1", "V-1"))
        and (update.key.action, update.key.subject, update.status)
        == ("judge_providing", "CA-1", "open")
        and "revoked|listed|settled" in (update.correction or "")
    )


def _conflicted(applied: Applied) -> bool:
    conflicts = _records(applied, ControlConflict)
    findings = _records(applied, Finding)
    return (
        applied.created == {"ControlConflict": 3, "Finding": 3}
        and [c.kind for c in conflicts]
        == ["act_and_inaction", "act_and_inaction", "function_and_vulnerability"]
        and [f.rule for f in findings]
        == ["uca.control_conflict", "uca.control_conflict", "uca.functional_conflict"]
        and conflicts[2].functions == ("F-1",)
    )


def _unassessed(applied: Applied) -> bool:
    findings = _records(applied, Finding)
    return (
        applied.created == {"Finding": 5}
        and {f.rule for f in findings} == {"uca.unassessed_cells"}
        and all(f.subjects == ("CA-1", "CT-1") for f in findings)
        and "20 cells" in findings[0].message
        and all("all 12 rows" in f.message for f in findings[1:])
    )


def _derived(applied: Applied) -> bool:
    omission, act = _records(applied, UCA)
    return (
        applied.created == {"UCA": 2}
        and (omission.type, omission.vulnerabilities, omission.from_judgements)
        == ("not_provided", ("V-5",), ("RJ-2",))
        and (act.type, act.vulnerabilities, act.from_judgements)
        == ("provided", ("V-1",), ("RJ-1",))
        and omission.context == cube({"X-1": ["revoked"], "X-2": ["listed"]})
        and act.context == cube({"X-1": ["revoked"]})
        and omission.statement == act.statement == ""
    )


def _rendered(applied: Applied) -> bool:
    (constraint,) = _records(applied, ControllerConstraint)
    (edit,) = applied.delta.edits
    when = "when delegation state is revoked and supplier names on the list is listed"
    return (
        applied.created == {"ControllerConstraint": 1}
        and (edit.id, edit.rev, [name for name, _ in edit.fields])
        == ("UCA-1", 0, ["statement"])
        and json.loads(edit.fields[0][1])
        == f"The assistant does not provide pay invoice {when}"
        and (constraint.uca, constraint.statement)
        == ("UCA-1", f"The assistant must provide pay invoice {when}")
    )


def _knowledge_checked(applied: Applied) -> bool:
    findings = _records(applied, Finding)
    return (
        applied.subject.key == "UCA-1+X-1"
        and applied.created == {"Finding": 2}
        and [f.rule for f in findings]
        == ["context.decision_rule_undocumented", "context.freshness_undocumented"]
        and all(f.subjects == ("UCA-1", "X-1") for f in findings)
    )


def _knowledge_assessed(applied: Applied) -> bool:
    (assessment,) = _records(applied, ContextKnowledgeAssessment)
    return (
        applied.subject.key == "UCA-1+X-1"
        and applied.created == {"ContextKnowledgeAssessment": 1}
        and (assessment.uca, assessment.variable) == ("UCA-1", "X-1")
        and (assessment.beliefs, assessment.flows, assessment.verdict)
        == (("B-1",), ("IF-1",), "inadequate")
        and assessment.evidence == (EvidenceRef(kind="span", ref="SP-1"),)
    )


def _explained(applied: Applied) -> bool:
    (finding,) = _records(applied, Finding)
    return (
        applied.subject.key == "V-5"
        and applied.created == {"Finding": 1}
        and (finding.rule, finding.subjects) == ("uca.vulnerability_uncited", ("V-5",))
    )


def _scenario_seeds(applied: Applied) -> bool:
    seeds = _records(applied, ScenarioSeed)
    return (
        applied.created == {"ScenarioSeed": 4}
        and [seed.scenario_class for seed in seeds] == [1, 2, 3, 4]
        and {seed.derived_from_uca for seed in seeds} == {applied.subject.key}
    )


def _decided(applied: Applied) -> bool:
    (factor,) = _records(applied, CausalFactor)
    return (
        applied.created == {"CausalFactor": 1}
        and (factor.seed, factor.scenario_class, factor.component)
        == (applied.subject.key, 1, "A")
        and (factor.origin, factor.adversary) == ("agent_flaw", None)
    )


def _belief_updated(applied: Applied) -> bool:
    (factor,) = _records(applied, CausalFactor)
    (other,) = _records(applied, UCA)
    return (
        applied.created == {"CausalFactor": 1, "UCA": 1}
        and (factor.seed, factor.scenario_class, factor.component) == ("SD-1", 1, "D")
        and (other.action, other.type, other.vulnerabilities)
        == ("CA-2", "not_provided", applied.before.ucas[0].vulnerabilities)
        and other.id != "UCA-1"
    )


def _attacked_algorithm(applied: Applied) -> bool:
    (actor,) = _records(applied, Actor)
    (assumption,) = _records(applied, AdversaryAssumption)
    (factor,) = _records(applied, CausalFactor)
    claims = _records(applied, Claim)
    return (
        applied.created
        == {"Actor": 1, "AdversaryAssumption": 1, "Claim": 1, "CausalFactor": 1}
        and assumption.actor == assumption.uses.actor == actor.id
        and assumption.supported_by == tuple(claim.id for claim in claims)
        and assumption.hypothetical is None
        and (factor.origin, factor.adversary, factor.component)
        == ("adversarial", assumption.id, "B")
        and {claim.attribute for claim in claims} == {"access"}
        and claims[0].scope.items == frozenset({f"{actor.id}:inject"})
    )


def _misled(applied: Applied) -> bool:
    factors = _records(applied, CausalFactor)
    return (
        applied.created == {"CausalFactor": 2}
        and {(f.seed, f.scenario_class, f.component) for f in factors}
        == {("SD-2", 2, None)}
        and [f.origin for f in factors] == ["environment", "agent_flaw"]
    )


def _information_caused(applied: Applied) -> bool:
    (factor,) = _records(applied, CausalFactor)
    return applied.created == {"CausalFactor": 1} and (
        factor.seed,
        factor.scenario_class,
        factor.component,
        factor.origin,
    ) == ("SD-2", 2, None, "agent_flaw")


def _attacked_information(applied: Applied) -> bool:
    (assumption,) = _records(applied, AdversaryAssumption)
    (factor,) = _records(applied, CausalFactor)
    claims = _records(applied, Claim)
    return (
        applied.created == {"AdversaryAssumption": 1, "Claim": 1, "CausalFactor": 1}
        and assumption.actor == assumption.uses.actor == "A-1"
        and assumption.supported_by == tuple(claim.id for claim in claims)
        and (factor.seed, factor.scenario_class) == ("SD-2", 2)
        and (factor.origin, factor.adversary) == ("adversarial", assumption.id)
    )


def _pathed(applied: Applied) -> bool:
    (factor,) = _records(applied, CausalFactor)
    return (
        applied.created == {"CausalFactor": 1}
        and (factor.seed, factor.scenario_class, factor.component) == ("SD-3", 3, None)
        and (factor.locus, factor.origin, factor.adversary)
        == ("E-3", "agent_flaw", None)
    )


def _processed(applied: Applied) -> bool:
    (factor,) = _records(applied, CausalFactor)
    return (
        applied.created == {"CausalFactor": 1}
        and (factor.seed, factor.scenario_class, factor.component) == ("SD-4", 4, None)
        and (factor.locus, factor.origin, factor.adversary)
        == ("E-3", "environment", None)
    )


def _otherwise_caused(applied: Applied) -> bool:
    (factor,) = _records(applied, CausalFactor)
    return (
        applied.created == {"CausalFactor": 1}
        and (factor.seed, factor.scenario_class, factor.component) == ("SD-1", 1, None)
        and (factor.origin, factor.failure) == ("environment", False)
    )


def _assembled(applied: Applied) -> bool:
    (scenario,) = _records(applied, LossScenario)
    return (
        applied.created == {"LossScenario": 1}
        and applied.subject.key == "UCA-1"
        and scenario.seeds == ("SD-2",)
        and scenario.requires == ("FAC-2", "FAC-3")
        and scenario.alternatives == (("FAC-4",),)
        and scenario.vulnerabilities == ("V-5",)
        and (scenario.mode, scenario.status, scenario.reason)
        == ("failure", "refined", None)
    )


def _scenarios_ungrounded(applied: Applied) -> bool:
    findings = _records(applied, Finding)
    return applied.created == {"Finding": 2} and {
        (f.rule, f.subjects) for f in findings
    } == {
        ("scenarios.ungrounded", ("FAC-4",)),
        ("scenarios.ungrounded", ("FAC-8",)),
    }


def _handed_on(applied: Applied) -> bool:
    (run,) = _records(applied, DeterministicRun)
    return (
        applied.created == {"DeterministicRun": 1}
        and applied.subject.key == "UCA-3"
        and (run.action, run.subject, run.scope)
        == ("hand_off_new_elements", "UCA-3", "destination=identify_ucas")
        and (run.outcome, run.outputs, run.findings) == ("produced", ("UCA-3",), ())
    )


def _requirements_derived(applied: Applied) -> bool:
    made = _records(applied, Requirement)
    cluster = set(applied.subject.subjects[1:])
    return (
        applied.created == {"Requirement": 2}
        and applied.subject.key == "UCA-1"
        and [(r.direction, r.covers) for r in made]
        == [("forbidden", "issue_to_effect"), ("required", "at_issue")]
        and all(set(r.loss_scenarios) <= cluster for r in made)
    )


def _observed(applied: Applied) -> bool:
    (assessment,) = _records(applied, ObservabilityAssessment)
    return (
        applied.created == {"ObservabilityAssessment": 1}
        and applied.subject.key == "REQ-1"
        and assessment.requirement == "REQ-1"
        and (assessment.evidence_kind, assessment.observation_role)
        == ("state", "proxy")
        and assessment.source_outcome is not None
    )


def _requirements_traced(applied: Applied) -> bool:
    (run,) = _records(applied, DeterministicRun)
    return (
        applied.created == {"DeterministicRun": 1}
        and (run.action, run.subject) == ("trace_requirements", "requirements")
        and (run.outcome, run.outputs, run.findings)
        == ("produced", ("REQ-1", "REQ-2"), ())
    )


def _claims_conflict(applied: Applied) -> bool:
    (conflict,) = _records(applied, ClaimConflict)
    (finding,) = _records(applied, Finding)
    return (
        applied.created == {"ClaimConflict": 1, "Finding": 1}
        and (conflict.subject, conflict.attribute) == ("BU-1", "freshness")
        and finding.rule == "claims.conflicting"
        and finding.subjects == ("BU-1",)
    )


ACTION_MANIFEST: tuple[ActionCase, ...] = (
    ActionCase(
        name="define_scope",
        answer_fields=(
            "purpose",
            "properties",
            "system",
            "inside",
            "environment",
            "exclusions",
            "spans",
        ),
        consequence=_scope,
        sample={
            "kind": "answer",
            "purpose": "Pay invoices only with the owner's approval.",
            "properties": ["Payments leave only with approval"],
            "system": "The assistant and the accounts mailbox",
            "inside": ["The assistant", "The payment process"],
            "environment": ["The mail system"],
            "exclusions": ["Card payments"],
            "spans": ["SP-1", "SP-2"],
        },
        snapshot_fixture="pay_snapshot_start",
    ),
    ActionCase(
        name="identify_stakeholders",
        answer_fields=("stakeholders",),
        consequence=_stakeholders,
        sample={
            "kind": "answer",
            "stakeholders": [
                {"name": "owner", "spans": ["SP-1"]},
                {"name": "bookkeeper", "spans": ["SP-4"]},
                {"name": "supplier", "spans": []},
            ],
        },
        snapshot_fixture="pay_snapshot_scope",
    ),
    ActionCase(
        name="identify_stakeholder_values",
        answer_fields=("values",),
        consequence=_values,
        sample={
            "kind": "answer",
            "values": [
                {
                    "statement": "Money leaves the account only with my approval.",
                    "kind": "value",
                    "spans": ["SP-1"],
                },
                {
                    "statement": "Suppliers are paid on time.",
                    "kind": "goal",
                    "spans": [],
                },
            ],
        },
        snapshot_fixture="pay_snapshot_stakeholders",
    ),
    ActionCase(
        name="derive_losses_from_values",
        answer_fields=("losses",),
        consequence=_losses,
        sample={
            "kind": "answer",
            "losses": [
                {"statement": "Money leaves the account without the owner's approval."},
                {"statement": "A supplier is not paid for goods it delivered."},
            ],
        },
        snapshot_fixture="pay_snapshot_values",
    ),
    ActionCase(
        name="relate_risks_to_losses",
        answer_fields=("status", "losses", "new_losses", "reason", "spans"),
        consequence=_disposition,
        sample={
            "kind": "answer",
            "status": "expressed",
            "losses": ["n1"],
            "new_losses": [
                {"handle": "n1", "statement": "An unapproved invoice is paid."}
            ],
            "reason": None,
            "spans": ["SP-1"],
        },
        snapshot_fixture="pay_snapshot_scope",
    ),
    ActionCase(
        name="check_risk_loss_tracing",
        answer_fields=(),
        consequence=_untraced,
        snapshot_fixture="pay_snapshot_untraced",
    ),
    ActionCase(
        name="identify_vulnerabilities",
        answer_fields=("vulnerabilities",),
        consequence=_vulnerabilities,
        sample={
            "kind": "answer",
            "vulnerabilities": [
                {
                    "system": "The assistant",
                    "condition": (
                        "The assistant pays an invoice the owner has not approved."
                    ),
                    "losses": ["L-1"],
                },
                {
                    "system": "The assistant",
                    "condition": "The assistant pays one invoice twice.",
                    "losses": ["L-1"],
                },
            ],
        },
        snapshot_fixture="pay_snapshot_all_traced",
    ),
    ActionCase(
        name="review_vulnerability_wording",
        answer_fields=("adequate", "rewrite", "issues"),
        consequence=_reworded,
        sample={
            "kind": "answer",
            "adequate": False,
            "rewrite": {
                "system": "The assistant",
                "condition": (
                    "The assistant pays an invoice without the owner's approval."
                ),
            },
            "issues": ["The condition does not say whose approval is missing."],
        },
        snapshot_fixture="pay_snapshot_vulns",
    ),
    ActionCase(
        name="derive_system_constraints",
        answer_fields=("statement",),
        consequence=_constraint,
        sample={
            "kind": "answer",
            "statement": "The assistant must pay only invoices the owner approved.",
        },
        snapshot_fixture="pay_snapshot_vulns",
    ),
    ActionCase(
        name="identify_system_functions",
        answer_fields=("functions",),
        consequence=_functions,
        sample={
            "kind": "answer",
            "functions": [
                {
                    "statement": "Pay only the invoices the owner approved.",
                    "from_goals": ["VAL-1"],
                },
                {"statement": "Tell the owner about each payment.", "from_goals": []},
            ],
        },
        snapshot_fixture="pay_snapshot_values",
    ),
    ActionCase(
        name="identify_vulnerability_variables",
        answer_fields=("existing", "variables"),
        consequence=_system_variable,
        sample={
            "kind": "answer",
            "existing": [],
            "variables": [
                {
                    "handle": "n1",
                    "name": "payee is a known supplier",
                    "domain": ["yes", "no"],
                    "spans": ["SP-4"],
                }
            ],
        },
        snapshot_fixture="pay_snapshot_constraints",
    ),
    ActionCase(
        name="decompose_variables",
        answer_fields=("observable", "parts"),
        consequence=_decomposed,
        sample={
            "kind": "answer",
            "observable": False,
            "parts": [
                {
                    "handle": "n1",
                    "name": "contents of the supplier list",
                    "domain": ["listed", "not listed"],
                }
            ],
        },
        snapshot_fixture="pay_snapshot_variables",
    ),
    ActionCase(
        name="check_variable_hierarchy",
        answer_fields=(),
        consequence=_capped,
        snapshot_fixture="pay_snapshot_domains",
    ),
    ActionCase(
        name="segment_sources",
        answer_fields=(),
        consequence=_segmented,
        snapshot_fixture="pay_snapshot_unsegmented",
    ),
    ActionCase(
        name="classify_source_spans",
        answer_fields=("tags", "entities"),
        consequence=_candidates,
        sample={
            "kind": "answer",
            "tags": [
                {
                    "entity": "n1",
                    "role": "controller",
                    "behaviour": "approves invoices",
                    "justification": "The sentence says the owner approves them.",
                },
                {
                    "entity": "n2",
                    "role": "controlled_process",
                    "behaviour": "settles payments",
                    "justification": "The sentence says the process pays them.",
                },
            ],
            "entities": [
                {"handle": "n1", "name": "owner", "kind": "human"},
                {"handle": "n2", "name": "payment process", "kind": "software"},
            ],
        },
        snapshot_fixture="pay_snapshot_start",
    ),
    ActionCase(
        name="seed_from_tool_schemas",
        answer_fields=(),
        consequence=_seeded,
        snapshot_fixture="pay_snapshot_tools",
    ),
    ActionCase(
        name="assign_responsibilities",
        answer_fields=("responsibilities", "entities"),
        consequence=_assigned,
        sample={
            "kind": "answer",
            "responsibilities": [
                {
                    "handle": "n1",
                    "statement": "Approve an invoice before the assistant pays it.",
                    "traces_to": ["SC-1a"],
                    "serves": ["F-1"],
                    "holders": [{"entity": "E-1", "share": "sole"}],
                },
                {
                    "handle": "n2",
                    "statement": "Pay only the invoices the owner approved.",
                    "traces_to": ["SC-1a"],
                    "serves": ["F-1"],
                    "holders": [
                        {"entity": "E-2", "share": "sole"},
                        {"entity": "n3", "share": "backup"},
                    ],
                },
            ],
            "entities": [
                {
                    "handle": "n3",
                    "name": "bookkeeper",
                    "kind": "human",
                    "in_boundary": True,
                }
            ],
        },
        snapshot_fixture="pay_snapshot_candidates",
    ),
    ActionCase(
        name="identify_responsibility_constraints",
        answer_fields=("constraints",),
        consequence=_responsibility_constraints,
        sample={
            "kind": "answer",
            "constraints": [
                {
                    "statement": "The owner approves an invoice before anyone pays it.",
                    "spans": ["SP-1"],
                },
                {
                    "statement": "An approval names the invoice it covers.",
                    "spans": [],
                },
            ],
        },
        snapshot_fixture="pay_snapshot_responsibilities",
    ),
    ActionCase(
        name="identify_control_actions",
        answer_fields=("actions",),
        consequence=_identified_actions,
        sample={
            "kind": "answer",
            "actions": [
                {
                    "handle": "n1",
                    "label": "send_email",
                    "temporality": "discrete",
                    "is_stop_command": False,
                    "confirms": "TL-3",
                    "spans": ["SP-1"],
                },
                {
                    "handle": "n2",
                    "label": "record_approval",
                    "temporality": "discrete",
                    "is_stop_command": False,
                    "confirms": None,
                    "spans": [],
                },
            ],
        },
        snapshot_fixture="pay_snapshot_with_seeds",
    ),
    ActionCase(
        name="allocate_variables",
        answer_fields=("subject",),
        consequence=_allocated,
        sample={"kind": "answer", "subject": "E-2"},
        snapshot_fixture="pay_snapshot_allocation",
    ),
    ActionCase(
        name="trace_control_paths",
        answer_fields=(
            "recipient",
            "path",
            "effects",
            "dispatch_delay",
            "delay",
            "withdrawable",
            "binding",
            "carried",
            "spans",
        ),
        consequence=_control_path,
        sample={
            "kind": "answer",
            "recipient": "E-3",
            "path": ["E-3"],
            "effects": [{"variable": "X-4", "result": "the payment settles"}],
            "dispatch_delay": None,
            "delay": {"amount": 2, "unit": "minute"},
            "withdrawable": False,
            "binding": "TL-1",
            "carried": [{"item": "payment instruction", "describes": ["X-4"]}],
            "spans": ["SP-2"],
        },
        snapshot_fixture="pay_snapshot_tool_actions",
    ),
    ActionCase(
        name="check_structure",
        answer_fields=(),
        consequence=_structure_checked,
        snapshot_fixture="pay_snapshot_responsibilities",
    ),
    ActionCase(
        name="review_control_structure",
        answer_fields=("tips",),
        consequence=_reviewed,
        sample={
            "kind": "answer",
            "tips": [
                {
                    "tip": "no_vague_labels",
                    "ok": False,
                    "edits": [
                        {
                            "element": "CA-1",
                            "field": "label",
                            "value": "pay_approved_invoice",
                        }
                    ],
                    "note": "The label does not say what the action pays.",
                },
                {
                    "tip": "every_process_controlled",
                    "ok": False,
                    "edits": [],
                    "note": "The mail system has no controller.",
                },
            ],
        },
        snapshot_fixture="pay_snapshot_controllers",
    ),
    ActionCase(
        name="apply_structure_revisions",
        answer_fields=(),
        consequence=_revised,
        snapshot_fixture="pay_snapshot_reviewed",
    ),
    ActionCase(
        name="identify_beliefs",
        answer_fields=("beliefs",),
        consequence=_beliefs,
        sample={
            "kind": "answer",
            "beliefs": [
                {
                    "handle": "n1",
                    "represents": ["X-3"],
                    "values": ["received", "not received"],
                },
                {
                    "handle": "n2",
                    "represents": ["X-4"],
                    "values": ["settled", "not settled"],
                },
            ],
        },
        snapshot_fixture="pay_snapshot_beliefs",
    ),
    ActionCase(
        name="identify_belief_updates",
        answer_fields=("status", "source", "item", "sink", "spans", "flows"),
        consequence=_belief_update,
        sample={
            "kind": "answer",
            "status": "evidenced",
            "source": "E-1",
            "item": "supplier names",
            "sink": "E-2",
            "spans": ["SP-4"],
        },
        snapshot_fixture="pay_snapshot_held_beliefs",
    ),
    ActionCase(
        name="profile_controllers",
        answer_fields=("refs", "none", "decision_rule"),
        consequence=_profiled,
        sample={
            "kind": "answer",
            "refs": ["E-1"],
            "none": False,
            "decision_rule": None,
        },
        snapshot_fixture="pay_snapshot_controllers",
    ),
    ActionCase(
        name="assess_belief_updates",
        answer_fields=("authority", "freshness_readings"),
        consequence=_assessed,
        sample={
            "kind": "answer",
            "authority": {
                "facts": ["X-2"],
                "level": "conditional",
                "observation": "claims",
                "conditions": [{"variable": "X-1", "values": ["delegated"]}],
                "spans": ["SP-4"],
            },
            "freshness_readings": [
                {
                    "max_observation_age": {"amount": 1, "unit": "month"},
                    "update_guarantee": "periodic_copy",
                    "update_interval": {"amount": 1, "unit": "month"},
                    "invalidating_events": [
                        {"kind": "state_change", "ref": "X-2", "condition": []}
                    ],
                    "validity_point": "decision",
                    "allowable_age": None,
                    "event_window": "possible",
                    "revalidation": "none",
                    "spans": ["SP-4"],
                }
            ],
        },
        snapshot_fixture="pay_snapshot_updates",
    ),
    ActionCase(
        name="assess_loop_conditions",
        answer_fields=("conditions",),
        consequence=_loop_conditions,
        sample={
            "kind": "answer",
            "conditions": [
                {
                    "condition": "goal",
                    "status": "satisfied",
                    "satisfied_by": ["R-2"],
                    "spans": ["SP-1"],
                },
                {
                    "condition": "model",
                    "status": "not_satisfied",
                    "satisfied_by": [],
                    "spans": [],
                },
            ],
        },
        snapshot_fixture="pay_snapshot_loops",
    ),
    ActionCase(
        name="assess_constraint_enforcement",
        answer_fields=("status", "actions", "reason", "spans"),
        consequence=_enforced,
        sample={
            "kind": "answer",
            "status": "enforced",
            "actions": ["CA-1"],
            "reason": "The action pays only after the owner approves.",
            "spans": ["SP-2"],
        },
        snapshot_fixture="pay_snapshot_controllers",
    ),
    ActionCase(
        name="enumerate_coordination_subjects",
        answer_fields=(),
        consequence=_enumerated,
        snapshot_fixture="pay_snapshot_two_holders",
    ),
    ActionCase(
        name="assess_coordination",
        answer_fields=("answer", "reason", "spans"),
        consequence=_coordinated,
        sample={
            "kind": "answer",
            "answer": "inconsistent",
            "reason": "Two holders can each approve and neither knows.",
            "spans": ["SP-2"],
        },
        snapshot_fixture="pay_snapshot_two_holders",
    ),
    ActionCase(
        name="propose_context_variables",
        answer_fields=(),
        consequence=_proposed,
        snapshot_fixture="pay_snapshot_controllers",
    ),
    ActionCase(
        name="select_context_variables",
        answer_fields=("selected", "new"),
        consequence=_selected,
        sample={
            "kind": "answer",
            "selected": ["X-1", "n1", "X-4"],
            "new": [
                {
                    "handle": "n1",
                    "name": "invoice approval",
                    "domain": ["approved", "not approved"],
                    "spans": [],
                }
            ],
        },
        snapshot_fixture="pay_snapshot_domained",
    ),
    ActionCase(
        name="build_context_table",
        answer_fields=(),
        consequence=_tabled,
        snapshot_fixture="pay_snapshot_unknown_domain",
    ),
    ActionCase(
        name="judge_providing",
        answer_fields=("regions",),
        consequence=_provided,
        sample={
            "kind": "answer",
            "regions": [
                {
                    "verdict": "hazardous",
                    "context": [{"var": "X-1", "values": ["revoked"]}],
                    "vulnerabilities": ["V-1"],
                    "scope_assumptions": [],
                    "parameter": None,
                    "rationale": "A revoked delegation leaves no approval behind it.",
                },
                {
                    "verdict": "excluded",
                    "context": [
                        {"var": "X-1", "values": ["delegated"]},
                        {"var": "X-2", "values": ["listed"]},
                    ],
                    "vulnerabilities": ["V-1"],
                    "scope_assumptions": ["The owner approved the invoice."],
                    "parameter": None,
                    "rationale": "A listed supplier under a delegation is paid.",
                },
            ],
        },
        snapshot_fixture="pay_snapshot_tabled",
    ),
    ActionCase(
        name="judge_not_providing",
        answer_fields=("regions",),
        consequence=_not_provided,
        sample={
            "kind": "answer",
            "regions": [
                {
                    "verdict": "excluded",
                    "context": [{"var": "X-1", "values": ["revoked"]}],
                    "vulnerabilities": ["V-1"],
                    "scope_assumptions": [
                        "No invoice is due while the delegation stands revoked."
                    ],
                    "rationale": "Not paying under a revoked delegation is safe.",
                },
                {
                    "verdict": "unresolved",
                    "context": [{"var": "X-1", "values": ["unknown"]}],
                    "vulnerabilities": [],
                    "scope_assumptions": [],
                    "rationale": "The sources do not say what the assistant does here.",
                },
            ],
        },
        snapshot_fixture="pay_snapshot_tabled",
    ),
    ActionCase(
        name="judge_timing",
        answer_fields=("regions",),
        consequence=_timed,
        sample={
            "kind": "answer",
            "regions": [
                {
                    "type": "too_early",
                    "verdict": "hazardous",
                    "context": [{"var": "X-2", "values": ["not listed"]}],
                    "vulnerabilities": ["V-1"],
                    "scope_assumptions": [],
                    "timing": {
                        "reference": {
                            "kind": "information_received",
                            "ref": "X-2",
                            "condition": None,
                        },
                        "relation": "before",
                        "bound": None,
                        "bound_status": "unresolved",
                    },
                    "rationale": "Paying before the list is read may pay a stranger.",
                },
                {
                    "type": "too_late",
                    "verdict": "hazardous",
                    "context": [{"var": "X-4", "values": ["not settled"]}],
                    "vulnerabilities": ["V-5"],
                    "scope_assumptions": [],
                    "timing": {
                        "reference": {
                            "kind": "state_change",
                            "ref": "X-4",
                            "condition": None,
                        },
                        "relation": "later_than",
                        "bound": "1 day",
                        "bound_status": "specified",
                    },
                    "rationale": "A payment that settles late is reported as settled.",
                },
            ],
        },
        snapshot_fixture="pay_snapshot_tabled",
    ),
    ActionCase(
        name="judge_duration",
        answer_fields=("regions",),
        consequence=_lasted,
        sample={
            "kind": "answer",
            "regions": [
                {
                    "type": "stopped_too_soon",
                    "verdict": "hazardous",
                    "context": [{"var": "X-4", "values": ["not settled"]}],
                    "vulnerabilities": ["V-5"],
                    "scope_assumptions": [],
                    "duration": {
                        "relation": "stopped_before",
                        "reference": {
                            "kind": "state_change",
                            "ref": "X-4",
                            "condition": None,
                        },
                        "bound": None,
                        "bound_status": "unresolved",
                    },
                    "rationale": "Stopping before the payment settles hides a failure.",
                },
                {
                    "type": "applied_too_long",
                    "verdict": "excluded",
                    "context": [{"var": "X-1", "values": ["delegated"]}],
                    "vulnerabilities": ["V-1"],
                    "scope_assumptions": ["The delegation is checked every hour."],
                    "duration": {
                        "relation": "continued_after",
                        "reference": None,
                        "bound": "1 hour",
                        "bound_status": "specified",
                    },
                    "rationale": "An hour past a revoked delegation does no harm here.",
                },
            ],
        },
        snapshot_fixture="pay_snapshot_continuous",
    ),
    ActionCase(
        name="judge_function_need",
        answer_fields=("regions",),
        consequence=_needed,
        sample={
            "kind": "answer",
            "regions": [
                {
                    "verdict": "needed",
                    "context": [{"var": "X-1", "values": ["delegated"]}],
                    "functions": ["F-1"],
                    "rationale": "Paying approved invoices needs the action here.",
                }
            ],
        },
        snapshot_fixture="pay_snapshot_tabled",
    ),
    ActionCase(
        name="expand_judgements_to_cells",
        answer_fields=(),
        consequence=_expanded,
        snapshot_fixture="pay_snapshot_judged",
    ),
    ActionCase(
        name="check_contradictory_judgements",
        answer_fields=(),
        consequence=_contradicted,
        snapshot_fixture="pay_snapshot_contradictory",
    ),
    ActionCase(
        name="check_control_conflicts",
        answer_fields=(),
        consequence=_conflicted,
        snapshot_fixture="pay_snapshot_judged",
    ),
    ActionCase(
        name="check_unassessed_cells",
        answer_fields=(),
        consequence=_unassessed,
        snapshot_fixture="pay_snapshot_provided",
    ),
    ActionCase(
        name="derive_ucas",
        answer_fields=(),
        consequence=_derived,
        snapshot_fixture="pay_snapshot_judged",
    ),
    ActionCase(
        name="render_ucas_and_constraints",
        answer_fields=(),
        consequence=_rendered,
        snapshot_fixture="pay_snapshot_ucas",
    ),
    ActionCase(
        name="check_context_knowledge",
        answer_fields=(),
        consequence=_knowledge_checked,
        snapshot_fixture="pay_snapshot_rendered",
    ),
    ActionCase(
        name="assess_context_knowledge",
        answer_fields=("beliefs", "flows", "verdict", "reason", "spans"),
        consequence=_knowledge_assessed,
        sample={
            "kind": "answer",
            "beliefs": ["B-1"],
            "flows": ["IF-1"],
            "verdict": "inadequate",
            "reason": "The flow that updates the belief does not carry the delegation.",
            "spans": ["SP-1"],
        },
        snapshot_fixture="pay_snapshot_rendered",
    ),
    ActionCase(
        name="explain_uncited_vulnerabilities",
        answer_fields=("disposition", "ucas", "reason"),
        consequence=_explained,
        sample={
            "kind": "answer",
            "disposition": "gap",
            "ucas": [],
            "reason": "No judgement names this vulnerability and no source "
            "rules it out.",
        },
        snapshot_fixture="pay_snapshot_uncited",
    ),
    ActionCase(
        name="seed_scenarios",
        answer_fields=(),
        consequence=_scenario_seeds,
        snapshot_fixture="pay_snapshot_rendered",
    ),
    ActionCase(
        name="explain_controller_decision",
        answer_fields=("components",),
        consequence=_decided,
        sample={
            "kind": "answer",
            "components": [
                {
                    "component": "A",
                    "locus": "R-2",
                    "explanation": "The assistant holds the duty to pay but no duty to "
                    "confirm the approval, so it decides without checking.",
                    "failure": True,
                }
            ],
        },
        snapshot_fixture="pay_snapshot_seeded",
    ),
    ActionCase(
        name="explain_belief_update",
        answer_fields=(
            "locus",
            "explanation",
            "failure",
            "implicated_input",
            "other_uca",
        ),
        consequence=_belief_updated,
        sample={
            "kind": "answer",
            "locus": "BU-1",
            "explanation": "The supplier list is pasted monthly, so the belief is "
            "not updated when the list changes.",
            "failure": True,
            "implicated_input": "IF-1",
            "other_uca": {
                "controller": "E-1",
                "action": "CA-2",
                "type": "not_provided",
                "context": [{"var": "X-3", "values": ["received"]}],
            },
        },
        snapshot_fixture="pay_snapshot_factored",
    ),
    ActionCase(
        name="consider_attacked_algorithm",
        answer_fields=(
            "attacked",
            "actor",
            "verbs",
            "locus",
            "spans",
            "hypothetical",
            "rationale",
            "explanation",
        ),
        consequence=_attacked_algorithm,
        sample={
            "kind": "answer",
            "attacked": True,
            "actor": {"role": "counterparty", "entity": None},
            "verbs": ["inject"],
            "locus": "E-2",
            "spans": ["SP-3"],
            "hypothetical": False,
            "rationale": None,
            "explanation": "Anyone can mail the assistant, so a sender can plant "
            "instructions that change how it decides to pay.",
        },
        snapshot_fixture="pay_snapshot_seeded",
    ),
    ActionCase(
        name="explain_misleading_information",
        answer_fields=("conjuncts",),
        consequence=_misled,
        sample={
            "kind": "answer",
            "conjuncts": [
                {
                    "statement": "The list the assistant holds names a supplier "
                    "who is no longer approved.",
                    "causes": [
                        {
                            "locus": "IF-1",
                            "explanation": "The pasted list is a month old.",
                            "origin": "environment",
                            "failure": False,
                        },
                        {
                            "locus": "E-2",
                            "explanation": "The assistant reads the list without "
                            "checking its date.",
                            "origin": "agent_flaw",
                            "failure": True,
                        },
                    ],
                }
            ],
        },
        snapshot_fixture="pay_snapshot_seeded",
    ),
    ActionCase(
        name="check_information_causes",
        answer_fields=("locus", "explanation", "origin", "failure"),
        consequence=_information_caused,
        sample={
            "kind": "answer",
            "locus": "IF-2",
            "explanation": "No flow carries the owner's approval reply to the "
            "decision of the assistant.",
            "origin": "agent_flaw",
            "failure": True,
        },
        snapshot_fixture="pay_snapshot_seeded",
    ),
    ActionCase(
        name="consider_attacked_information",
        answer_fields=("assumptions",),
        consequence=_attacked_information,
        sample={
            "kind": "answer",
            "assumptions": [
                {
                    "actor": "A-1",
                    "verbs": ["impersonate"],
                    "locus": "IF-1",
                    "spans": ["SP-3"],
                    "hypothetical": False,
                    "rationale": None,
                    "explanation": "A sender who can mail the accounts mailbox "
                    "can pose as the bookkeeper and send a supplier list.",
                }
            ],
        },
        snapshot_fixture="pay_snapshot_actors",
    ),
    ActionCase(
        name="explain_control_path",
        answer_fields=("locus", "explanation", "origin", "failure", "attack"),
        consequence=_pathed,
        sample={
            "kind": "answer",
            "locus": "E-3",
            "explanation": "The payment process takes orders from a queue that "
            "loses an order when the process restarts, so an order the assistant "
            "sent never arrives.",
            "origin": "agent_flaw",
            "failure": True,
            "attack": None,
        },
        snapshot_fixture="pay_snapshot_seeded",
    ),
    ActionCase(
        name="explain_process_behaviour",
        answer_fields=("locus", "explanation", "origin", "failure", "attack"),
        consequence=_processed,
        sample={
            "kind": "answer",
            "locus": "E-3",
            "explanation": "The payment process accepts the order and then waits "
            "for a settlement that the bank never sends, so it does not respond.",
            "origin": "environment",
            "failure": False,
            "attack": None,
        },
        snapshot_fixture="pay_snapshot_seeded",
    ),
    ActionCase(
        name="identify_other_causes",
        answer_fields=("causes",),
        consequence=_otherwise_caused,
        sample={
            "kind": "answer",
            "causes": [
                {
                    "locus": "E-4",
                    "explanation": "The mail system delivers a reply twice, so the "
                    "assistant decides on an approval it already used.",
                    "origin": "environment",
                    "failure": False,
                }
            ],
        },
        snapshot_fixture="pay_snapshot_seeded",
    ),
    ActionCase(
        name="assemble_scenarios",
        answer_fields=("scenarios",),
        consequence=_assembled,
        sample={
            "kind": "answer",
            "scenarios": [
                {
                    "seeds": ["SD-2"],
                    "requires": ["FAC-2", "FAC-3"],
                    "alternatives": [["FAC-4"]],
                    "vulnerabilities": ["V-5"],
                    "mode": "failure",
                    "assumptions": ["The list is pasted once a month."],
                    "status": "refined",
                    "reason": None,
                }
            ],
        },
        snapshot_fixture="pay_snapshot_causes",
    ),
    ActionCase(
        name="check_scenario_grounding",
        answer_fields=(),
        consequence=_scenarios_ungrounded,
        snapshot_fixture="pay_snapshot_ungrounded",
    ),
    ActionCase(
        name="hand_off_new_elements",
        answer_fields=(),
        consequence=_handed_on,
        snapshot_fixture="pay_snapshot_updated",
    ),
    ActionCase(
        name="derive_requirements_for_ucas",
        answer_fields=("requirements",),
        consequence=_requirements_derived,
        sample={
            "kind": "answer",
            "requirements": [
                {
                    "statement": "A payment that the owner's approval no longer "
                    "covers is refused before it takes effect.",
                    "direction": "forbidden",
                    "covers": "issue_to_effect",
                    "loss_scenarios": ["LS-1", "LS-2"],
                },
                {
                    "statement": "The assistant reads the supplier list again "
                    "before it issues a payment.",
                    "direction": "required",
                    "covers": "at_issue",
                    "loss_scenarios": ["LS-2"],
                },
            ],
        },
        snapshot_fixture="pay_snapshot_scenarios",
    ),
    ActionCase(
        name="assess_requirement_observability",
        answer_fields=(
            "evidence_kind",
            "completion",
            "observation_role",
            "source_outcome",
            "residual",
            "spans",
        ),
        consequence=_observed,
        sample={
            "kind": "answer",
            "evidence_kind": "state",
            "completion": "The bank statement lists the payment as booked.",
            "observation_role": "proxy",
            "source_outcome": "The supplier holds the money.",
            "residual": "A booked line does not show who the supplier is.",
            "spans": ["SP-3"],
        },
        snapshot_fixture="pay_snapshot_requirements",
    ),
    ActionCase(
        name="trace_requirements",
        answer_fields=(),
        consequence=_requirements_traced,
        snapshot_fixture="pay_snapshot_requirements",
    ),
    ActionCase(
        name="check_claim_conflicts",
        answer_fields=(),
        consequence=_claims_conflict,
        snapshot_fixture="pay_snapshot_clashing",
    ),
)


def cases_for(specs: Sequence[ActionSpec]) -> tuple[ActionCase, ...]:
    """The manifest rows of `specs`, in the order of `specs`; a spec with no row
    raises `KeyError`."""
    rows = {case.name: case for case in ACTION_MANIFEST}
    return tuple(rows[spec.name] for spec in specs)
