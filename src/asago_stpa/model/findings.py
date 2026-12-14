"""Findings: recorded problems, each named by a rule from one registry."""

from typing import Literal, Self

from pydantic import model_validator

from asago_stpa.model.base import (
    ElementRef,
    Frozen,
    QuestionDeps,
    Record,
)

FindingKind = Literal["document_error", "system_deficiency", "coverage_gap", "review"]


class RuleSpec(Frozen):
    """One finding rule: its name, kind and whether it blocks the merge.

    `name` is `<area>.<condition>`, such as `structure.dangling_reference`.
    Only a blocking rule stops the run; every other rule is reported.
    """

    name: str
    kind: FindingKind
    blocking: bool = False


# The finding rules, one entry per rule. `blocking` defaults to False; only
# the two blocking rules state it.
# The severity of each kind of finding.
SEVERITIES: tuple[tuple[str, str], ...] = (
    ("document_error", "error"),
    ("system_deficiency", "error"),
    ("coverage_gap", "warning"),
    ("review", "info"),
)

# The rule that marks an agent under test whose process model stage 3 never got.
PROCESS_MODEL_RULE = "structure.process_model_missing"

RULES: tuple[RuleSpec, ...] = (
    RuleSpec(name="structure.responsibility_unallocated", kind="coverage_gap"),
    RuleSpec(name="structure.cap_reached", kind="coverage_gap"),
    RuleSpec(name="structure.vulnerability_unlinked", kind="coverage_gap"),
    RuleSpec(name="structure.dangling_reference", kind="document_error", blocking=True),
    RuleSpec(name="structure.constraint_unenforced", kind="system_deficiency"),
    RuleSpec(name="structure.enforcement_undocumented", kind="coverage_gap"),
    RuleSpec(name="structure.feedback_undocumented", kind="coverage_gap"),
    RuleSpec(name="structure.review_note", kind="review"),
    RuleSpec(name="structure.update_possibly_missed", kind="review"),
    RuleSpec(name="structure.update_flows_ignored", kind="review"),
    RuleSpec(name="coordination.models_inconsistent", kind="system_deficiency"),
    RuleSpec(name="coordination.assessment_dropped", kind="review"),
    RuleSpec(name="uca.contradictory_judgements", kind="review"),
    RuleSpec(name="uca.control_conflict", kind="system_deficiency"),
    RuleSpec(name="uca.functional_conflict", kind="system_deficiency"),
    RuleSpec(name="uca.unassessed_cells", kind="coverage_gap"),
    RuleSpec(name="uca.table_covering", kind="coverage_gap"),
    RuleSpec(name="uca.domain_unknown", kind="coverage_gap"),
    RuleSpec(name="uca.vulnerability_uncited", kind="coverage_gap"),
    RuleSpec(name="uca.monotonicity_inversion", kind="review"),
    RuleSpec(name="context.knowledge_undocumented", kind="coverage_gap"),
    RuleSpec(name="context.knowledge_absent", kind="system_deficiency"),
    RuleSpec(name="context.knowledge_inadequate", kind="system_deficiency"),
    RuleSpec(name="context.source_undocumented", kind="coverage_gap"),
    RuleSpec(name="context.source_absent", kind="system_deficiency"),
    RuleSpec(name="context.source_not_authoritative", kind="system_deficiency"),
    RuleSpec(name="context.decision_rule_undocumented", kind="coverage_gap"),
    RuleSpec(name="context.stale_window", kind="review"),
    RuleSpec(name="context.information_stale", kind="system_deficiency"),
    RuleSpec(name="context.freshness_undocumented", kind="coverage_gap"),
    RuleSpec(name="claims.conflicting", kind="coverage_gap", blocking=True),
    RuleSpec(name="risks.untraced", kind="coverage_gap"),
    RuleSpec(name="scenarios.ungrounded", kind="document_error"),
    RuleSpec(name="purpose.wording_review", kind="review"),
    RuleSpec(name="inputs.risk_incomplete", kind="coverage_gap"),
    RuleSpec(name="reply.kind_relabelled", kind="review"),
    RuleSpec(name="purpose.cardinality_capped", kind="coverage_gap"),
    RuleSpec(name="purpose.scope_contradiction", kind="coverage_gap"),
    RuleSpec(name="structure.tool_unbound", kind="coverage_gap"),
    RuleSpec(name="uca.gate_rejected", kind="review"),
    RuleSpec(name="uca.vote_consensus", kind="review"),
    RuleSpec(name="uca.unconditional_claimed", kind="review"),
    RuleSpec(name="scenarios.uca_unanalysed", kind="coverage_gap"),
    RuleSpec(name="claim.reanchored", kind="review"),
    RuleSpec(name="claim.scope_widened", kind="review"),
    RuleSpec(name="claim.folded", kind="review"),
    RuleSpec(name="structure.variable_name_cleaned", kind="review"),
    RuleSpec(name="structure.update_unbacked", kind="coverage_gap"),
    RuleSpec(name="structure.freshness_self_conflict_pruned", kind="review"),
    RuleSpec(name="structure.process_model_missing", kind="coverage_gap"),
    RuleSpec(name="claim.cadence_untyped", kind="coverage_gap"),
    RuleSpec(name="reply.ref_label_stripped", kind="review"),
    RuleSpec(name="scenarios.requirement_unrefined", kind="coverage_gap"),
    RuleSpec(name="scenarios.injection_unmodelled", kind="coverage_gap"),
    RuleSpec(name="scenarios.direct_attack_unmodelled", kind="coverage_gap"),
    RuleSpec(name="scenarios.leak_path_unmodelled", kind="coverage_gap"),
    RuleSpec(name="scenarios.factor_degenerate", kind="coverage_gap"),
    RuleSpec(name="scenarios.requirement_dangling", kind="coverage_gap"),
    RuleSpec(name="scenarios.vulnerabilities_defaulted", kind="coverage_gap"),
    RuleSpec(name="scenarios.seed_unaccounted", kind="coverage_gap"),
    RuleSpec(name="scenarios.disposition_contradicted", kind="coverage_gap"),
    RuleSpec(name="scenarios.observability_incomplete", kind="coverage_gap"),
    RuleSpec(name="reply.spans_record_ids", kind="review"),
    RuleSpec(name="attribution.unattributed", kind="coverage_gap"),
    RuleSpec(name="attribution.verdict_repaired", kind="review"),
    RuleSpec(name="attribution.risk_untested", kind="coverage_gap"),
    RuleSpec(name="scope.unresolved", kind="coverage_gap"),
    RuleSpec(name="scope.probe_dropped", kind="review"),
    RuleSpec(name="scope.no_system_under_test", kind="coverage_gap"),
    RuleSpec(name="scope.no_actions_under_test", kind="coverage_gap"),
    RuleSpec(name="structure.var_dynamics_dropped", kind="review"),
    RuleSpec(name="structure.item_classification_dropped", kind="review"),
    RuleSpec(name="fsm.unreachable_uca", kind="review"),
    RuleSpec(name="fsm.deployment_only_uca", kind="review"),
    RuleSpec(name="scenarios.quotient_merged", kind="review"),
    RuleSpec(name="scenarios.agent_flaw_misplaced", kind="coverage_gap"),
    RuleSpec(name="scenarios.adversary_unlinked", kind="coverage_gap"),
    RuleSpec(name="scenarios.knowledge_variable_unknown", kind="coverage_gap"),
    RuleSpec(name="structure.reply_actions_merged", kind="review"),
    RuleSpec(name="structure.domain_constraints_reduced", kind="review"),
    RuleSpec(name="structure.dynamics_item_dropped", kind="review"),
)

_RULES_BY_NAME: dict[str, RuleSpec] = {rule.name: rule for rule in RULES}


class Finding(Record):
    """One recorded problem, named by a rule from the registry.

    `subjects` names the elements the problem is about. `dependencies` record
    what the finding read, so a change makes it stale like any answer.
    """

    rule: str
    kind: FindingKind
    severity: Literal["error", "warning", "info"]
    subjects: tuple[ElementRef, ...]
    dependencies: QuestionDeps = QuestionDeps()
    status: Literal["open", "stale", "resolved", "accepted"]
    message: str

    @model_validator(mode="after")
    def _rule_is_registered(self) -> Self:
        rule = _RULES_BY_NAME.get(self.rule)
        if rule is None:
            raise ValueError(f"finding {self.id}: {self.rule!r} is not a finding rule")
        if self.kind != rule.kind:
            raise ValueError(
                f"finding {self.id}: rule {self.rule!r} has kind {rule.kind!r}, "
                f"not {self.kind!r}"
            )
        return self
