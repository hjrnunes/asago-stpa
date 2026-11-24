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
        {"InformationItem", "InformationFlow", "BeliefUpdate", "Claim"}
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
    "derive_system_constraints": frozenset(),
    "identify_system_functions": frozenset(),
    "identify_vulnerability_variables": frozenset({"Vulnerability"}),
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
    "identify_belief_updates": frozenset(),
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
}
