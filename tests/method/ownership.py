"""The method's record-ownership table: what each action creates and revises.

Each step's tests append the rows of their own actions. A row holds record
type names, as the classes are called.
"""

OWNERSHIP_CREATES: dict[str, frozenset[str]] = {
    "define_scope": frozenset({"Scope"}),
    "identify_stakeholders": frozenset({"Stakeholder"}),
    "identify_stakeholder_values": frozenset({"Value"}),
    "derive_losses_from_values": frozenset({"Loss"}),
    "relate_risks_to_losses": frozenset({"Loss", "RiskDisposition"}),
    "check_risk_loss_tracing": frozenset({"Finding"}),
    "identify_vulnerabilities": frozenset({"Vulnerability"}),
    "review_vulnerability_wording": frozenset({"Finding"}),
    "derive_system_constraints": frozenset({"SystemConstraint"}),
    "identify_system_functions": frozenset({"SystemFunction"}),
    "identify_vulnerability_variables": frozenset({"Variable", "Claim"}),
    "decompose_variables": frozenset({"Variable"}),
    "check_variable_hierarchy": frozenset({"Finding"}),
    "segment_sources": frozenset({"Span"}),
    "classify_source_spans": frozenset({"Entity"}),
    "seed_from_tool_schemas": frozenset({"ToolElement", "ControlAction", "Claim"}),
    "assign_responsibilities": frozenset(
        {"Responsibility", "ResponsibilityAllocation", "Entity"}
    ),
    "identify_responsibility_constraints": frozenset({"ResponsibilityConstraint"}),
    "identify_control_actions": frozenset({"ControlAction"}),
    "allocate_variables": frozenset(),
    "identify_beliefs": frozenset({"Belief"}),
    "identify_belief_updates": frozenset(
        {"InformationItem", "InformationFlow", "BeliefUpdate", "Claim", "Finding"}
    ),
    "trace_control_paths": frozenset(
        {"ControlFlow", "Claim", "InformationItem", "InformationFlow"}
    ),
    "profile_controllers": frozenset({"Claim"}),
    "assess_belief_updates": frozenset({"Claim"}),
    "assess_loop_conditions": frozenset({"LoopConditionAssessment"}),
    "assess_constraint_enforcement": frozenset(
        {"ConstraintActionAssessment", "Finding"}
    ),
    "enumerate_coordination_subjects": frozenset(),
    "assess_coordination": frozenset({"CoordinationAssessment", "Finding"}),
    "check_structure": frozenset({"Finding"}),
    "review_control_structure": frozenset({"Finding"}),
    "apply_structure_revisions": frozenset({"Finding"}),
    "propose_context_variables": frozenset(),
    "select_context_variables": frozenset({"ContextSelection", "Variable", "Claim"}),
    "build_context_table": frozenset({"ContextTable", "Finding"}),
    "judge_providing": frozenset({"RegionJudgement"}),
    "judge_not_providing": frozenset({"RegionJudgement"}),
    "judge_timing": frozenset({"RegionJudgement"}),
    "judge_duration": frozenset({"RegionJudgement"}),
    "judge_function_need": frozenset({"FunctionJudgement"}),
    "expand_judgements_to_cells": frozenset({"CellAssessment"}),
    "check_contradictory_judgements": frozenset({"Finding"}),
    "check_control_conflicts": frozenset({"ControlConflict", "Finding"}),
    "check_unassessed_cells": frozenset({"Finding"}),
    "derive_ucas": frozenset({"UCA"}),
    "render_ucas_and_constraints": frozenset({"ControllerConstraint"}),
    "check_context_knowledge": frozenset({"Finding"}),
    "assess_context_knowledge": frozenset({"ContextKnowledgeAssessment"}),
    "explain_uncited_vulnerabilities": frozenset({"Finding"}),
    "seed_scenarios": frozenset({"ScenarioSeed"}),
    "explain_controller_decision": frozenset({"CausalFactor"}),
    "explain_belief_update": frozenset({"CausalFactor", "UCA"}),
    "consider_attacked_algorithm": frozenset(
        {"Actor", "AdversaryAssumption", "Claim", "CausalFactor"}
    ),
    "explain_misleading_information": frozenset({"CausalFactor"}),
    "check_information_causes": frozenset({"CausalFactor"}),
    "consider_attacked_information": frozenset(
        {"AdversaryAssumption", "Claim", "CausalFactor"}
    ),
    "explain_control_path": frozenset(
        {"Actor", "AdversaryAssumption", "Claim", "CausalFactor"}
    ),
    "explain_process_behaviour": frozenset(
        {"Actor", "AdversaryAssumption", "Claim", "CausalFactor"}
    ),
    "identify_other_causes": frozenset({"CausalFactor"}),
    "assemble_scenarios": frozenset({"LossScenario"}),
    "check_scenario_grounding": frozenset({"Finding"}),
    # The run records the elements it hands on and creates no record: the
    # questions they raise come from the enumerators of the later actions.
    "hand_off_new_elements": frozenset(),
    "derive_requirements_for_ucas": frozenset({"Requirement"}),
    "assess_requirement_observability": frozenset({"ObservabilityAssessment"}),
    # The run records the requirements it traced and creates no record.
    "trace_requirements": frozenset(),
    "check_claim_conflicts": frozenset({"ClaimConflict", "Finding"}),
}

OWNERSHIP_REVISES: dict[str, frozenset[str]] = {
    "define_scope": frozenset({"Scope"}),
    "identify_stakeholders": frozenset(),
    "identify_stakeholder_values": frozenset(),
    "derive_losses_from_values": frozenset(),
    "relate_risks_to_losses": frozenset({"Loss"}),
    "check_risk_loss_tracing": frozenset(),
    "identify_vulnerabilities": frozenset(),
    "review_vulnerability_wording": frozenset({"Vulnerability"}),
    "derive_system_constraints": frozenset({"SystemConstraint"}),
    "identify_system_functions": frozenset(),
    "identify_vulnerability_variables": frozenset(
        {"Vulnerability", "Variable", "Claim"}
    ),
    "decompose_variables": frozenset({"Variable"}),
    "check_variable_hierarchy": frozenset(),
    "segment_sources": frozenset(),
    "classify_source_spans": frozenset(),
    "seed_from_tool_schemas": frozenset(),
    "assign_responsibilities": frozenset({"Entity"}),
    "identify_responsibility_constraints": frozenset(),
    "identify_control_actions": frozenset({"ControlAction"}),
    "allocate_variables": frozenset({"Variable"}),
    "identify_beliefs": frozenset(),
    "identify_belief_updates": frozenset(
        {"InformationItem", "InformationFlow", "BeliefUpdate"}
    ),
    "trace_control_paths": frozenset(),
    "profile_controllers": frozenset(),
    "assess_belief_updates": frozenset(),
    "assess_loop_conditions": frozenset(),
    "assess_constraint_enforcement": frozenset(),
    "enumerate_coordination_subjects": frozenset(),
    "assess_coordination": frozenset(),
    "check_structure": frozenset(),
    "review_control_structure": frozenset(),
    "apply_structure_revisions": frozenset(
        {
            "Entity",
            "Responsibility",
            "ResponsibilityAllocation",
            "ResponsibilityConstraint",
            "ControlAction",
            "ControlFlow",
        }
    ),
    "propose_context_variables": frozenset(),
    "select_context_variables": frozenset(),
    "build_context_table": frozenset(),
    "judge_providing": frozenset(),
    "judge_not_providing": frozenset(),
    "judge_timing": frozenset(),
    "judge_duration": frozenset(),
    "judge_function_need": frozenset(),
    "expand_judgements_to_cells": frozenset(),
    "check_contradictory_judgements": frozenset(),
    "check_control_conflicts": frozenset(),
    "check_unassessed_cells": frozenset(),
    "derive_ucas": frozenset(),
    "render_ucas_and_constraints": frozenset({"UCA"}),
    "check_context_knowledge": frozenset(),
    "assess_context_knowledge": frozenset(),
    "explain_uncited_vulnerabilities": frozenset(),
    "seed_scenarios": frozenset(),
    "explain_controller_decision": frozenset(),
    "explain_belief_update": frozenset(),
    "consider_attacked_algorithm": frozenset(),
    "explain_misleading_information": frozenset(),
    "check_information_causes": frozenset(),
    "consider_attacked_information": frozenset(),
    "explain_control_path": frozenset(),
    "explain_process_behaviour": frozenset(),
    "identify_other_causes": frozenset(),
    "assemble_scenarios": frozenset(),
    "check_scenario_grounding": frozenset(),
    "hand_off_new_elements": frozenset(),
    "derive_requirements_for_ucas": frozenset(),
    "assess_requirement_observability": frozenset(),
    "trace_requirements": frozenset(),
    "check_claim_conflicts": frozenset(),
}
