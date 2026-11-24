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
}

OWNERSHIP_REVISES: dict[str, frozenset[str]] = {
    "define_scope": frozenset({"Scope"}),
    "identify_stakeholders": frozenset(),
    "identify_stakeholder_values": frozenset(),
    "derive_losses_from_values": frozenset(),
    "relate_risks_to_losses": frozenset({"Loss"}),
    "check_risk_loss_tracing": frozenset(),
}
