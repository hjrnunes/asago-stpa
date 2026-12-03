"""Plain-language text for report.md: the preface, a guide for each section, the
meaning of each finding rule and the words for unsafe control action types and
unanswered questions.

The text states method only as the STPA Handbook (Leveson and Thomas, 2018) does.
Everything here is fixed prose keyed by structured fields (a section title, a
rule name, a type, a status, a call family); nothing reads record text.
"""

from typing import Literal, NamedTuple

from asago_stpa.model.ledger import IDENTICAL_FAILURE, INVALID_AFTER_CORRECTIONS

Advice = Literal["act", "look", "skip"]

ADVICE_TEXT: dict[str, str] = {
    "act": "Act on it: a person should decide or fix this.",
    "look": "Worth a look: check it against what you know of the system.",
    "skip": "Usually safe to skip: the pipeline already handled it.",
}

PREFACE: tuple[str, ...] = (
    "## How to read this report",
    "",
    "This report lists what an STPA-Sec analysis found about one system. STPA-Sec "
    "is a method that looks for the ways a system can go wrong through its control "
    "structure. A model answered each question and code checked the answers. You "
    "do not need to know STPA to review it. These terms follow the STPA Handbook "
    "(Leveson and Thomas, 2018):",
    "",
    "- **Loss**: something stakeholders value and do not want to lose.",
    "- **Vulnerability**: a condition of the system that, in the worst case, can "
    "lead to a loss.",
    "- **Control action**: a command that a controller (a person, a program or an "
    "assistant) sends to what it controls, such as calling a tool.",
    "- **UCA** (unsafe control action): a control action that, in a particular "
    "context, leads to a vulnerability. It is unsafe when it is given, not given, "
    "or given with the wrong timing, order, duration or value.",
    "- **Process model** and **context**: the controller's beliefs about the "
    "thing it controls. The context of a UCA is the values of those beliefs "
    "(variables) under which the action is unsafe.",
    "- **Loss scenario**: an explanation of why a UCA could happen, or why it "
    "leads to a loss.",
    "",
    "Each section opens with a short guide in italics. Items marked *unknown* or "
    "*review* need a person; the guides say which.",
    "",
)

SECTION_GUIDES: dict[str, str] = {
    "Status": (
        "This section says how far the analysis got and whether it finished. "
        "Read the run status first: `closed` means every question was settled, "
        "`closed_with_unknowns` means some stayed unanswered, and `incomplete` "
        "means work is left. If the handoff offers nothing, read the lines below "
        "to see where the analysis stopped."
    ),
    "Scope audit": (
        "This section shows what the analysis kept for an agent test and why. "
        "An entity or action marked outside the scope, or only an environment "
        "state, is not tested directly. Check that nothing the agent does is "
        "outside the scope, and read the reason beside each entry."
    ),
    "Input risks": (
        "This section shows, for each input risk, the causal factors that test it "
        "and those that only share a loss with it. A risk that no factor tests "
        "has no test that follows from it yet."
    ),
    "Scope": (
        "This section names the system under analysis, the properties to protect, "
        "and what is inside, outside and excluded. Check that it describes the "
        "system you meant. If it does not, the rest of the report rests on the "
        "wrong frame."
    ),
    "Losses": (
        "Losses are the outcomes the stakeholders want to avoid. Check that each "
        "one matters to you and that none is missing. A missing loss means the "
        "analysis never looked for the ways to reach it."
    ),
    "Vulnerabilities": (
        "Each vulnerability is a condition that can lead to the losses named in "
        "brackets. Check that the wording is true of your system. Each UCA below "
        "is traced back to one of these."
    ),
    "System constraints": (
        "A system constraint is a rule the system must keep to avoid a "
        "vulnerability. Read them as the requirements at the top level. Check that "
        "each one is something you can enforce."
    ),
    "Control structure": (
        "The diagram shows who controls what. Solid arrows are commands labelled "
        "with the control action; dashed arrows are information flowing back. "
        "Grey boxes are ends the analysis could not match to a known part; boxes "
        "with a dashed outline are required parts whose implementation is unknown. "
        "Check that the arrows match how the system works."
    ),
    "UCAs per control action": (
        "The grid shows, for each control action, which UCAs were found and in "
        "which column of the Handbook table they sit. The list under it gives each "
        "UCA in plain words: what kind of failure it is, the action, the "
        "situation in which it is unsafe and the formal statement. Check that each "
        "situation is really unsafe and look for actions that have no UCA."
    ),
    "Controller constraints": (
        "A controller constraint turns one UCA into a rule for the controller. "
        "Read it as what the controller must do or must not do. Check that you can "
        "build and test each rule."
    ),
    "Loss scenarios by causal category": (
        "A loss scenario explains why a UCA could happen. Scenarios are grouped by "
        "which part of the control loop goes wrong: the controller's decision, the "
        "information it receives, the control path, or the controlled process. "
        "Check that each cause is plausible and that you can act on it."
    ),
    "Requirements and observability": (
        "Requirements say what must hold to stop a loss scenario. Under each one, "
        "the observability lines say how you could tell the requirement is met. "
        "Take these as the candidate requirements to review. Check that each is "
        "specific and that you could observe it."
    ),
    "Conflicts and blocked work": (
        "This section lists what stopped work or needs a decision: claims that "
        "disagree, judgements that contradict each other, questions still open and "
        "items held back from the handoff. If a list here is not empty, someone "
        "should settle it before relying on what it blocks."
    ),
    "Questions to resolve": (
        "Each line is a question the model was asked and did not answer in a "
        "usable way. The line says what was asked, why it ended unknown and what "
        "is missing from the analysis as a result. Re-run the analysis or answer "
        "the question yourself for the ones whose effect matters to you."
    ),
    "Assumptions": (
        "These items were recorded because the inputs did not settle them, so the "
        "analysis assumed them. Check each one. A wrong assumption can change the "
        "findings that depend on it."
    ),
    "Findings by rule": (
        "A finding is a problem that a check found in the inputs or in the "
        "analysis. Findings are grouped by the rule that raised them. Each group "
        "says what the rule means and whether it usually needs action. The rule "
        "name stays visible so you can search for it."
    ),
    "Candidates": (
        "Candidates are parts and actions the analysis saw but did not confirm, "
        "such as a tool that no one is known to call. Confirm the ones that are "
        "real; they are not in the analysis until you do."
    ),
    "Out of scope": (
        "These are the things this analysis does not claim to cover. Read them "
        "before you rely on the report."
    ),
    "Human review": (
        "This section records the decisions people made on disputed claims. "
        "Check that each decision has a reason you accept."
    ),
}


class RulePlain(NamedTuple):
    rule: str
    meaning: str
    advice: Advice


RULE_PLAIN: tuple[RulePlain, ...] = (
    RulePlain(
        "structure.responsibility_unallocated",
        "A duty has no entity assigned to carry it out.",
        "act",
    ),
    RulePlain(
        "structure.cap_reached",
        "The analysis reached a size limit and left some elements out.",
        "look",
    ),
    RulePlain(
        "structure.vulnerability_unlinked",
        "A vulnerability is not tied to any constraint or control action.",
        "look",
    ),
    RulePlain(
        "structure.dangling_reference",
        "A record points to an id that does not exist. This blocks the run.",
        "act",
    ),
    RulePlain(
        "structure.constraint_unenforced",
        "No control action enforces a system constraint, so nothing in the system "
        "keeps it true.",
        "act",
    ),
    RulePlain(
        "structure.enforcement_undocumented",
        "The inputs do not say how a system constraint is enforced, so the "
        "analysis could not tell.",
        "look",
    ),
    RulePlain(
        "structure.feedback_undocumented",
        "The inputs do not show how a controller learns something it needs to know.",
        "look",
    ),
    RulePlain(
        "structure.review_note",
        "The model flagged a point about the structure for a person to check, "
        "such as a tool tied to no action or a correction step with no owner.",
        "look",
    ),
    RulePlain(
        "structure.update_possibly_missed",
        "The model could not assess a belief update, but a flow that reaches the "
        "controller may carry it.",
        "look",
    ),
    RulePlain(
        "structure.update_flows_ignored",
        "Flows the model named for a belief update were not used in the check.",
        "look",
    ),
    RulePlain(
        "coordination.models_inconsistent",
        "Two controllers hold beliefs about the same thing that cannot both be right.",
        "act",
    ),
    RulePlain(
        "coordination.assessment_dropped",
        "A check on how controllers coordinate was left out because it did not "
        "match the records.",
        "look",
    ),
    RulePlain(
        "uca.contradictory_judgements",
        "The model judged the same situation both hazardous and safe.",
        "act",
    ),
    RulePlain(
        "uca.control_conflict",
        "An action would have to be both provided and not provided in the same "
        "situation.",
        "act",
    ),
    RulePlain(
        "uca.functional_conflict",
        "Providing an action is unsafe in a situation where the system needs the "
        "action for one of its functions.",
        "act",
    ),
    RulePlain(
        "uca.unassessed_cells",
        "Some situations in a context table were never judged hazardous or safe.",
        "look",
    ),
    RulePlain(
        "uca.table_covering",
        "A context table samples the combinations of values instead of listing "
        "all of them.",
        "look",
    ),
    RulePlain(
        "uca.domain_unknown",
        "A variable the controller uses is missing from a context table because "
        "its possible values are unknown.",
        "look",
    ),
    RulePlain(
        "uca.vulnerability_uncited",
        "A UCA names no vulnerability it could lead to.",
        "look",
    ),
    RulePlain(
        "context.knowledge_undocumented",
        "The inputs do not say whether the controller knows a variable that a "
        "UCA depends on.",
        "look",
    ),
    RulePlain(
        "context.knowledge_absent",
        "The controller holds no belief about a variable that a UCA depends on.",
        "act",
    ),
    RulePlain(
        "context.knowledge_inadequate",
        "A reviewer judged the controller's knowledge of a variable too weak "
        "for a UCA that depends on it.",
        "act",
    ),
    RulePlain(
        "context.source_undocumented",
        "The inputs do not say how the controller learns a variable that a UCA "
        "depends on.",
        "look",
    ),
    RulePlain(
        "context.source_absent",
        "Nothing tells the controller about a variable that a UCA depends on, or "
        "the way it is told is inadequate.",
        "act",
    ),
    RulePlain(
        "context.source_not_authoritative",
        "The controller learns a variable from a source that is not authoritative.",
        "act",
    ),
    RulePlain(
        "context.decision_rule_undocumented",
        "The inputs do not document the rule by which the controller decides to "
        "issue the action.",
        "look",
    ),
    RulePlain(
        "context.stale_window",
        "Information may go out of date between the moment it is observed and the "
        "moment the controller acts on it.",
        "look",
    ),
    RulePlain(
        "context.information_stale",
        "The information the controller relies on goes out of date before it acts.",
        "act",
    ),
    RulePlain(
        "context.freshness_undocumented",
        "The inputs do not say how fresh a piece of information must be.",
        "look",
    ),
    RulePlain(
        "claims.conflicting",
        "Two claims about the same thing cannot both hold. This blocks the run "
        "until someone settles it.",
        "act",
    ),
    RulePlain(
        "risks.untraced",
        "An input risk has no settled place in the analysis.",
        "look",
    ),
    RulePlain(
        "scenarios.ungrounded",
        "A loss scenario is not grounded in the records it cites.",
        "act",
    ),
    RulePlain(
        "purpose.wording_review",
        "A count or wording in the purpose step differs from the Handbook's advice.",
        "skip",
    ),
    RulePlain(
        "inputs.risk_incomplete",
        "An input risk card lacks something the analysis needs.",
        "look",
    ),
    RulePlain(
        "reply.kind_relabelled",
        "The pipeline changed the kind label the model gave a record.",
        "skip",
    ),
    RulePlain(
        "purpose.cardinality_capped",
        "The pipeline cut a list of losses or vulnerabilities to its size limit.",
        "look",
    ),
    RulePlain(
        "purpose.scope_contradiction",
        "The scope excludes a risk, but the losses or vulnerabilities still use it.",
        "act",
    ),
    RulePlain(
        "scope.unresolved",
        "An action was left outside the scope of an agent test because the "
        "sources do not settle whether a test could use it.",
        "look",
    ),
    RulePlain(
        "scope.probe_dropped",
        "The scope review probed an action it did not leave outside the scope. "
        "The probe was dropped and the action keeps its scope.",
        "look",
    ),
    RulePlain(
        "scope.no_system_under_test",
        "No entity is the AI agent under test, so the run stops and no agent "
        "test can be derived.",
        "act",
    ),
    RulePlain(
        "scope.no_actions_under_test",
        "The AI agent under test issues no control action, so the run stops and "
        "there is nothing for an agent test to exercise.",
        "act",
    ),
    RulePlain(
        "structure.tool_unbound",
        "A tool is tied to no control action with an issuer, and the model gave "
        "no reason.",
        "act",
    ),
    RulePlain(
        "uca.gate_rejected",
        "The pipeline dropped or trimmed part of a model reply in a context-table "
        "step.",
        "skip",
    ),
    RulePlain(
        "uca.unconditional_claimed",
        "The model claims that a UCA holds in every context, so it left the "
        "context empty.",
        "look",
    ),
    RulePlain(
        "scenarios.uca_unanalysed",
        "A UCA has no loss scenarios or requirements because its analysis did "
        "not finish.",
        "act",
    ),
    RulePlain(
        "claim.reanchored",
        "The pipeline moved a claim to the subject where related claims are compared.",
        "skip",
    ),
    RulePlain(
        "claim.scope_widened",
        "The pipeline widened the scope that a claim covers.",
        "skip",
    ),
    RulePlain(
        "claim.folded",
        "The pipeline folded similar claims into one.",
        "skip",
    ),
    RulePlain(
        "structure.variable_name_cleaned",
        "The pipeline tidied the name of a variable.",
        "skip",
    ),
    RulePlain(
        "structure.process_model_missing",
        "The process model of an AI agent under test was not obtained, so its "
        "unsafe control actions cannot be judged against what it knows. The run "
        "hands nothing off until the agent is modelled.",
        "act",
    ),
    RulePlain(
        "structure.update_unbacked",
        "The process model gave no information flow for how the agent learns a "
        "fact, so the fact is recorded as having no documented way to be updated.",
        "look",
    ),
    RulePlain(
        "claim.cadence_untyped",
        "A claim about how often information updates does not say what kind of "
        "schedule it is.",
        "look",
    ),
    RulePlain(
        "reply.ref_label_stripped",
        "The pipeline read a label that the model wrote as the id it stands for.",
        "skip",
    ),
    RulePlain(
        "scenarios.requirement_unrefined",
        "A requirement cited a loss scenario that does not stand, so the pipeline "
        "removed that reference.",
        "look",
    ),
    RulePlain(
        "scenarios.injection_unmodelled",
        "A scenario describes an attack by injected input without the "
        "assumption that makes it possible.",
        "look",
    ),
    RulePlain(
        "scenarios.factor_degenerate",
        "A cause only restates the UCA instead of explaining how it arises.",
        "look",
    ),
    RulePlain(
        "scenarios.requirement_dangling",
        "A requirement named a loss scenario that is not in the reply, so the "
        "pipeline left the reference out.",
        "skip",
    ),
    RulePlain(
        "scenarios.vulnerabilities_defaulted",
        "A scenario named no vulnerability, so it took all those of its UCA.",
        "look",
    ),
    RulePlain(
        "scenarios.seed_unaccounted",
        "A cause category ended with neither a cause nor a stated reason, so the "
        "analysis recorded that none survived.",
        "look",
    ),
    RulePlain(
        "scenarios.disposition_contradicted",
        "A category was called not applicable and also given a cause, so the "
        "statement of its inapplicability was dropped.",
        "look",
    ),
    RulePlain(
        "scenarios.observability_incomplete",
        "A requirement says only in part how it would be observed, for example "
        "with TBD.",
        "look",
    ),
    RulePlain(
        "attribution.unattributed",
        "The causes of one UCA were not matched to the input risks, so the "
        "analysis cannot say which risks they test.",
        "look",
    ),
    RulePlain(
        "attribution.verdict_repaired",
        "A verdict on which risk a cause tests was missing or contradicted the "
        "cause's origin, so the analysis set it to unresolved.",
        "look",
    ),
    RulePlain(
        "attribution.risk_untested",
        "No cause in the analysis tests this input risk, so no test follows from "
        "it yet.",
        "look",
    ),
    RulePlain(
        "reply.spans_record_ids",
        "The model cited record ids where source text spans belong.",
        "skip",
    ),
)

RULE_BY_NAME: dict[str, RulePlain] = {r.rule: r for r in RULE_PLAIN}

UCA_TYPE_WORDS: dict[str, str] = {
    "not_provided": "unsafe if not done",
    "provided": "unsafe if done",
    "too_early": "too early",
    "too_late": "too late",
    "out_of_order": "out of order",
    "stopped_too_soon": "stopped too soon",
    "applied_too_long": "applied too long",
}
# The word for a provided action that has a parameter: it is unsafe because of
# the value.
VALUE_TYPE_WORD = "unsafe with a wrong value"

# Phrases for a parameter deviation, formatted with the parameter's name.
PARAMETER_PHRASES: dict[str, str] = {
    "wrong_direction": "with the wrong {param}",
    "excessive": "with {param} too large",
    "insufficient": "with {param} too small",
}

STATUS_WORDS: dict[str, str] = {
    "unknown": "unknown",
    "not_assessable": "not assessable",
}

STATUS_WHY: dict[str, str] = {
    "unknown": "no usable answer was recorded",
    "not_assessable": "the sources do not give enough to judge",
}

REASON_WORDS: dict[str, str] = {
    INVALID_AFTER_CORRECTIONS: "the model's reply stayed invalid after corrections",
    IDENTICAL_FAILURE: "the model repeated the same invalid reply",
}


class Task(NamedTuple):
    """What a call family asks and what is missing when it ends unknown."""

    asked: str
    effect: str


# One entry per call family of STAGE_SCHEMAS. {subject} is the question subject.
TASKS: dict[str, Task] = {
    "stage1_purpose": Task(
        "to set the purpose (losses, vulnerabilities and constraints) for {subject}",
        "the analysis has no losses, vulnerabilities or constraints from {subject}",
    ),
    "stage2_build_structure": Task(
        "to build the control structure for {subject}",
        "the control structure is missing or partial",
    ),
    "stage2_review_structure": Task(
        "to review the control structure for {subject}",
        "the control structure was not reviewed",
    ),
    "stage2_scope_structure": Task(
        "to scope the control structure to what an agent test can reach for {subject}",
        "the scope of the control structure rests on the rules alone, so the "
        "agent under test is not confirmed",
    ),
    "stage3_process_model": Task(
        "to describe what the controller believes about {subject}",
        "the controller's beliefs about {subject} are not recorded",
    ),
    "stage3_coordination": Task(
        "to check how controllers coordinate over {subject}",
        "the coordination check for {subject} is missing",
    ),
    "stage4_select_context": Task(
        "to choose the context variables for {subject}",
        "the context table of {subject} uses a default choice of variables",
    ),
    "stage4_judge_action": Task(
        "to judge when {subject} is unsafe",
        "{subject} has no UCAs from this judgement",
    ),
    "stage5_risk_attribution": Task(
        "to say which input risks the causes of {subject} test",
        "the causes of {subject} are not matched to the input risks",
    ),
    "stage5_uca_analysis": Task(
        "to explain why {subject} could happen and to derive requirements",
        "{subject} has no loss scenarios or requirements",
    ),
}
