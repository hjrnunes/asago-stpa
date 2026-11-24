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
}
