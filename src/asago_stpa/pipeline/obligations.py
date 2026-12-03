# ruff: noqa: E501
"""The Handbook obligations and the stage that carries each one out.

The table is static. `asago-stpa method` prints it and the conformance tests check
that every stage carries obligations. Each row keeps the name and the citations of
the action of the reactive method that first stated the obligation, so a reader
can follow a requirement back to its source.
"""

import hashlib
import json
from typing import Literal, NamedTuple

Label = Literal["transcription", "operationalisation", "ours"]


class Citation(NamedTuple):
    source: str
    locator: str


class Obligation(NamedTuple):
    """One thing the method must do, the stage that does it and where it comes from."""

    name: str
    stage: int
    label: Label
    title: str
    sources: tuple[Citation, ...]


OBLIGATIONS: tuple[Obligation, ...] = (
    Obligation(
        "define_scope",
        1,
        "operationalisation",
        "Fix the purpose of the analysis and the boundary of the system",
        (
            Citation("STPA Handbook", "p. 14, method overview"),
            Citation("STPA Handbook", "p. 17 and Fig. 2.4, system and boundary"),
            Citation("STPA Handbook", "p. 17, tip 4"),
        ),
    ),
    Obligation(
        "identify_stakeholders",
        1,
        "transcription",
        "Name the stakeholders whose interests the system touches",
        (Citation("STPA Handbook", "p. 16, step 1"),),
    ),
    Obligation(
        "identify_stakeholder_values",
        1,
        "transcription",
        "State what one stakeholder values and wants from the system",
        (Citation("STPA Handbook", "p. 16, step 2"),),
    ),
    Obligation(
        "derive_losses_from_values",
        1,
        "transcription",
        "Turn one value of a stakeholder into the losses that would break it",
        (Citation("STPA Handbook", "p. 16, step 3"),),
    ),
    Obligation(
        "relate_risks_to_losses",
        1,
        "ours",
        "Relate one risk card to the losses it expresses",
        (),
    ),
    Obligation(
        "check_risk_loss_tracing",
        1,
        "ours",
        "Check that every input risk has a settled disposition and every loss traces to a value or a risk",
        (),
    ),
    Obligation(
        "identify_vulnerabilities",
        1,
        "transcription",
        "State the vulnerabilities that lead to one loss",
        (Citation("STPA Handbook", "pp. 17-19, vulnerabilities"),),
    ),
    Obligation(
        "review_vulnerability_wording",
        1,
        "operationalisation",
        "Review one vulnerability against one wording tip",
        (Citation("STPA Handbook", "p. 20, wording tips"),),
    ),
    Obligation(
        "derive_system_constraints",
        1,
        "transcription",
        "Write the constraint of one form for one vulnerability",
        (Citation("STPA Handbook", "pp. 20-21, system constraints"),),
    ),
    Obligation(
        "identify_system_functions",
        1,
        "operationalisation",
        "State the functions the system must achieve",
        (Citation("Thomas thesis", "section 4.5, the set of system functions"),),
    ),
    Obligation(
        "identify_vulnerability_variables",
        3,
        "operationalisation",
        "Name the system states that bear on one vulnerability and its constraints",
        (
            Citation("Thomas thesis", "section 3.2, Table 5"),
            Citation("Thomas thesis", "section 4.1, properties 5 and 6"),
        ),
    ),
    Obligation(
        "decompose_variables",
        3,
        "operationalisation",
        "Say what one variable is a function of",
        (
            Citation(
                "Thomas thesis",
                "section 3.2, process functions that govern the relationships between variables",
            ),
        ),
    ),
    Obligation(
        "check_variable_hierarchy",
        3,
        "operationalisation",
        "Check the depth and the domain size of the variable hierarchy",
        (Citation("Thomas thesis", "section 3.2, variables and their domains"),),
    ),
    Obligation(
        "segment_sources", 2, "ours", "Cut each source document into sentence spans", ()
    ),
    Obligation(
        "classify_source_spans",
        2,
        "transcription",
        "Tag one source sentence with the role of the component it describes",
        (
            Citation("Fleming thesis", "section 3.2, Table 6"),
            Citation("Fleming thesis", "p. 60, behaviour of each role"),
        ),
    ),
    Obligation(
        "seed_from_tool_schemas",
        2,
        "ours",
        "Seed candidate control actions from the agent's tool catalog",
        (),
    ),
    Obligation(
        "assign_responsibilities",
        2,
        "transcription",
        "Assign the responsibilities that enforce one system constraint",
        (Citation("STPA Handbook", "pp. 27-28, responsibilities"),),
    ),
    Obligation(
        "identify_responsibility_constraints",
        2,
        "operationalisation",
        "Write the constraints that bind one responsibility",
        (Citation("Poh thesis", "section 3.3.2"),),
    ),
    Obligation(
        "identify_control_actions",
        2,
        "transcription",
        "Name the control actions that carry out one responsibility",
        (Citation("STPA Handbook", "p. 28, control actions"),),
    ),
    Obligation(
        "allocate_variables",
        3,
        "operationalisation",
        "Place one system-level variable with the entity that holds it",
        (
            Citation("Thomas thesis", "section 3.2"),
            Citation("STPA Handbook", "p. 28, zooming in"),
        ),
    ),
    Obligation(
        "trace_control_paths",
        2,
        "operationalisation",
        "Trace one control action from its issuer to what it changes",
        (
            Citation("STPA Handbook", "pp. 27-30"),
            Citation("Thomas thesis", "section 3.4.1, Figure 22"),
        ),
    ),
    Obligation(
        "check_structure",
        2,
        "operationalisation",
        "Report dangling references and unallocated responsibilities",
        (
            Citation(
                "Silawi et al. 2024",
                "STPA-Sec metamodel, Figure 2 (relations and cardinalities)",
            ),
        ),
    ),
    Obligation(
        "review_control_structure",
        2,
        "operationalisation",
        "Review the control structure against the Handbook's tips and ask for edits",
        (Citation("STPA Handbook", "p. 34, tips for reviewing a control structure"),),
    ),
    Obligation(
        "apply_structure_revisions",
        2,
        "operationalisation",
        "Apply the edits of the review to the records they name",
        (Citation("STPA Handbook", "p. 34, tips for reviewing a control structure"),),
    ),
    Obligation(
        "identify_beliefs",
        3,
        "operationalisation",
        "Name what the holder of one responsibility must believe in one category",
        (
            Citation("STPA Handbook", "p. 46, belief categories"),
            Citation("STPA Handbook", "Table 2.2"),
        ),
    ),
    Obligation(
        "identify_belief_updates",
        3,
        "transcription",
        "Say what updates one belief and where the information comes from",
        (Citation("STPA Handbook", "p. 29"), Citation("STPA Handbook", "Table 2.2")),
    ),
    Obligation(
        "profile_controllers",
        3,
        "operationalisation",
        "Fill one row of the profile of one controller",
        (Citation("Fleming thesis", "section 3.2, Table 7"),),
    ),
    Obligation(
        "assess_belief_updates",
        3,
        "ours",
        "Assess what one belief update may establish and how fresh it stays",
        (),
    ),
    Obligation(
        "assess_loop_conditions",
        3,
        "operationalisation",
        "Assess the four conditions of the loop of one vulnerability variable",
        (
            Citation(
                "Fleming thesis",
                "section 3.3.1, completeness criteria for individual control loops",
            ),
        ),
    ),
    Obligation(
        "scope_system_under_test",
        2,
        "ours",
        "Scope each entity and control action to what an agent test can reach",
        (),
    ),
    Obligation(
        "probe_scope_boundary",
        2,
        "ours",
        "Probe each action outside the scope for a link an agent test can use",
        (),
    ),
    Obligation(
        "assess_constraint_enforcement",
        3,
        "operationalisation",
        "Say whether a control action enforces one system constraint",
        (Citation("Fleming thesis", "section 3.3.2, equations 34 and 35"),),
    ),
    Obligation(
        "enumerate_coordination_subjects",
        3,
        "operationalisation",
        "List where parts of the structure can work against each other",
        (
            Citation("Fleming thesis", "section 3.3.2, equation 35"),
            Citation("Fleming thesis", "section 3.3.3, equations 39 and 40"),
        ),
    ),
    Obligation(
        "assess_coordination",
        3,
        "transcription",
        "Judge whether one coordination subject is consistent",
        (
            Citation("Fleming thesis", "section 3.3.2, equation 35"),
            Citation("Fleming thesis", "section 3.3.3, equations 39 and 40"),
            Citation(
                "Fleming thesis", "section 3.3.3, controllers of several processes"
            ),
        ),
    ),
    Obligation(
        "propose_context_variables",
        4,
        "operationalisation",
        "List the variables that can give one control action its context",
        (
            Citation("Thomas thesis", "sections 3.1 and 3.2, context variables"),
            Citation("STPA Handbook", "p. 46, belief categories"),
        ),
    ),
    Obligation(
        "select_context_variables",
        4,
        "operationalisation",
        "Choose the context variables of one control action",
        (
            Citation("Thomas thesis", "sections 3.1 and 3.2, context variables"),
            Citation(
                "STPA Handbook", "pp. 34 to 41, identifying unsafe control actions"
            ),
        ),
    ),
    Obligation(
        "build_context_table",
        4,
        "operationalisation",
        "Build the context table of one control action",
        (Citation("Thomas thesis", "section 4.2, context tables"),),
    ),
    Obligation(
        "judge_providing",
        4,
        "transcription",
        "Judge the regions where providing one control action is hazardous",
        (
            Citation(
                "Thomas thesis", "section 3.3.1 and Table 6, providing a control action"
            ),
            Citation("STPA Handbook", "p. 41, parameter values"),
        ),
    ),
    Obligation(
        "judge_not_providing",
        4,
        "transcription",
        "Judge the regions where not providing one control action is hazardous",
        (Citation("Thomas thesis", "section 3.3.2, not providing a control action"),),
    ),
    Obligation(
        "judge_timing",
        4,
        "operationalisation",
        "Judge the regions where one control action comes too early, too late or out of order",
        (
            Citation("Thomas thesis", "Table 6, too early, too late and out of order"),
            Citation("STPA Handbook", "Tables 2.3 and 2.5, timing and order"),
        ),
    ),
    Obligation(
        "judge_duration",
        4,
        "operationalisation",
        "Judge the regions where one control action stops too soon or lasts too long",
        (
            Citation(
                "STPA Handbook", "p. 36, item 4, stopped too soon and applied too long"
            ),
            Citation("Thomas thesis", "footnote 8, stop commands"),
        ),
    ),
    Obligation(
        "judge_function_need",
        4,
        "transcription",
        "Judge whether a system function needs one control action in each region",
        (Citation("Thomas thesis", "section 4.5, function need"),),
    ),
    Obligation(
        "expand_judgements_to_cells",
        4,
        "transcription",
        "Expand the judged regions of one control action into cells",
        (
            Citation(
                "Thomas thesis", "section 5.4, expanding judged regions into cells"
            ),
        ),
    ),
    Obligation(
        "check_contradictory_judgements",
        4,
        "operationalisation",
        "Find the cells that the judgements of one control action decide both ways",
        (Citation("Thomas thesis", "section 5.4, conflicting judgements of one cell"),),
    ),
    Obligation(
        "check_control_conflicts",
        4,
        "transcription",
        "Find the contexts where the judgements of one control action conflict",
        (Citation("Thomas thesis", "equations 3 and 5, control conflicts"),),
    ),
    Obligation(
        "check_unassessed_cells",
        4,
        "transcription",
        "Find the cells that no judgement of one control action decides",
        (Citation("Thomas thesis", "section 5.4, cells no region decides"),),
    ),
    Obligation(
        "derive_ucas",
        4,
        "transcription",
        "Derive the unsafe control actions of one control action from its hazardous cells",
        (Citation("Thomas thesis", "section 5.2, minimising the hazardous cells"),),
    ),
    Obligation(
        "render_ucas_and_constraints",
        4,
        "operationalisation",
        "Write the statement and the controller constraint of one unsafe control action",
        (
            Citation(
                "STPA Handbook",
                "Tables 2.3 and 2.5, syntax of unsafe control actions and controller constraints",
            ),
        ),
    ),
    Obligation(
        "check_context_knowledge",
        4,
        "operationalisation",
        "Check what the controller knows of one context variable of an unsafe control action",
        (Citation("Thomas thesis", "section 3.1, what a controller must know"),),
    ),
    Obligation(
        "assess_context_knowledge",
        4,
        "operationalisation",
        "Judge whether the controller knows one context variable of an unsafe control action",
        (Citation("Thomas thesis", "section 3.1, what a controller must know"),),
    ),
    Obligation(
        "explain_uncited_vulnerabilities",
        4,
        "operationalisation",
        "Explain why no unsafe control action cites one vulnerability",
        (
            Citation(
                "Silawi et al. 2024",
                "STPA-Sec metamodel, Figure 2 (relations and cardinalities)",
            ),
        ),
    ),
    Obligation(
        "seed_scenarios",
        5,
        "transcription",
        "Seed the four loss scenarios of each unsafe control action",
        (
            Citation(
                "Thomas scenario slides", "slide 123, the four classes of loss scenario"
            ),
            Citation(
                "Thomas thesis",
                "section 3.4.1 and Table 13, basic scenarios for safe actions not followed",
            ),
        ),
    ),
    Obligation(
        "explain_controller_decision",
        5,
        "transcription",
        "Explain the components of the controller's decision",
        (
            Citation(
                "Thomas scenario slides",
                "slides 47, 39 and 122, the components of the controller's decision and the failure and non-failure causes",
            ),
        ),
    ),
    Obligation(
        "explain_belief_update",
        5,
        "transcription",
        "Explain how a belief of the controller is updated wrongly",
        (
            Citation(
                "Thomas scenario slides",
                "slide 52, the ways a belief update goes wrong",
            ),
        ),
    ),
    Obligation(
        "consider_attacked_algorithm",
        5,
        "transcription",
        "Ask whether an adversary can attack the control algorithm",
        (
            Citation(
                "STPA Handbook",
                "ch. 2, identifying loss scenarios, p. 46, the security question on the control algorithm",
            ),
        ),
    ),
    Obligation(
        "explain_misleading_information",
        5,
        "operationalisation",
        "Explain how the information misleads the controller",
        (
            Citation(
                "Thomas scenario slides",
                "slides 85 to 89 and 68, information that misleads the controller",
            ),
        ),
    ),
    Obligation(
        "check_information_causes",
        5,
        "transcription",
        "Check the causes of faulty information",
        (
            Citation(
                "Thomas scenario slides", "slide 91, the causes of faulty information"
            ),
            Citation(
                "STPA Handbook",
                "ch. 2, identifying loss scenarios, pp. 47 to 48, the causes of inadequate information",
            ),
            Citation(
                "STPA Handbook", "ch. 2, p. 31, the sensor and actuator questions"
            ),
        ),
    ),
    Obligation(
        "consider_attacked_information",
        5,
        "transcription",
        "Ask whether an adversary can attack the information",
        (
            Citation(
                "STPA Handbook",
                "ch. 2, identifying loss scenarios, p. 48, the security question on information",
            ),
        ),
    ),
    Obligation(
        "explain_control_path",
        5,
        "operationalisation",
        "Explain the causes in the control path",
        (
            Citation(
                "STPA Handbook",
                "ch. 2, identifying loss scenarios, pp. 49 to 50, the cases of a flawed control path and the security question on the control action",
            ),
            Citation(
                "STPA Handbook", "ch. 2, p. 31, the sensor and actuator questions"
            ),
            Citation(
                "Thomas scenario slides",
                "slides 109 to 110, the examples of control path scenarios",
            ),
        ),
    ),
    Obligation(
        "explain_process_behaviour",
        5,
        "operationalisation",
        "Explain the behaviour of the controlled process",
        (
            Citation(
                "STPA Handbook",
                "ch. 2, identifying loss scenarios, pp. 50 to 51, the cases of a flawed controlled process and the security question on the process",
            ),
        ),
    ),
    Obligation(
        "identify_other_causes",
        5,
        "operationalisation",
        "Identify the causes no other question asks for",
        (
            Citation(
                "Thomas scenario slides",
                "slide 109, the lists of causes that are not a checklist",
            ),
            Citation(
                "STPA Handbook",
                "ch. 2, identifying loss scenarios, pp. 49 to 51, the causes the cases do not limit",
            ),
        ),
    ),
    Obligation(
        "assemble_scenarios",
        5,
        "operationalisation",
        "Assemble the loss scenarios of each unsafe control action",
        (
            Citation(
                "Thomas scenario slides",
                "slides 39 and 122, the causes that hold together and the failure and non-failure scenarios",
            ),
        ),
    ),
    Obligation(
        "check_scenario_grounding",
        5,
        "operationalisation",
        "Check that the sources ground each cause",
        (
            Citation(
                "STPA Handbook",
                "ch. 2, identifying loss scenarios, pp. 46 to 51, the security questions on what an adversary can reach",
            ),
        ),
    ),
    Obligation(
        "hand_off_new_elements",
        5,
        "transcription",
        "Hand the new elements to the steps they belong to",
        (
            Citation(
                "Thomas scenario slides",
                "slides 47 and 55, the elements a cause adds to the structure and to the unsafe control actions",
            ),
        ),
    ),
    Obligation(
        "derive_requirements_for_ucas",
        5,
        "operationalisation",
        "Derive the requirements that prevent the loss scenarios of each unsafe control action",
        (
            Citation("Poh thesis", "section 3.3.1, the requirements"),
            Citation("Thomas thesis", "section 4.3, the requirements"),
            Citation("STPA Handbook", "p. 41, controller constraints"),
            Citation("Thomas thesis", "section 3.4.1, issue versus effect"),
        ),
    ),
    Obligation(
        "assess_requirement_observability",
        5,
        "ours",
        "Assess what evidence would show that each requirement holds",
        (),
    ),
    Obligation(
        "attribute_factor_to_risks",
        5,
        "ours",
        "Say which input risks one causal factor tests and which it only shares a loss with",
        (),
    ),
    Obligation(
        "trace_requirements",
        5,
        "operationalisation",
        "Trace the requirements to the conflicts they touch",
        (Citation("Thomas thesis", "equations 3 and 5, control conflicts"),),
    ),
    Obligation(
        "check_claim_conflicts",
        3,
        "ours",
        "Find the claims of one subject and attribute that cannot all hold",
        (),
    ),
)


# The obligations a call family answers. A call answers an obligation when its reply
# carries the records the obligation asks for; the checks that code runs after a
# reply (tracing, conflict search, wording review) stay out, because no call
# answers them. `stage4_derive_ucas` and
# `stage5_eligibility` are deterministic runs, not questions, and `stage4_ucas` and
# `stage5_scenarios` are stages that ask the families below, so none of them has an
# entry. The names are those of `OBLIGATIONS`.
FAMILY_OBLIGATIONS: dict[str, tuple[str, ...]] = {
    "stage1_purpose": (
        "define_scope",
        "identify_stakeholders",
        "identify_stakeholder_values",
        "derive_losses_from_values",
        "relate_risks_to_losses",
        "identify_vulnerabilities",
        "derive_system_constraints",
        "identify_system_functions",
    ),
    "stage2_build_structure": (
        "seed_from_tool_schemas",
        "assign_responsibilities",
        "identify_responsibility_constraints",
        "identify_control_actions",
        "trace_control_paths",
    ),
    "stage2_review_structure": (
        "review_control_structure",
        "assess_constraint_enforcement",
    ),
    "stage2_scope_structure": (
        "scope_system_under_test",
        "probe_scope_boundary",
    ),
    "stage3_process_model": (
        "identify_vulnerability_variables",
        "allocate_variables",
        "identify_beliefs",
        "identify_belief_updates",
        "profile_controllers",
        "assess_belief_updates",
        "assess_loop_conditions",
    ),
    "stage3_coordination": (
        "enumerate_coordination_subjects",
        "assess_coordination",
    ),
    "stage4_select_context": ("select_context_variables",),
    "stage4_judge_action": (
        "judge_providing",
        "judge_not_providing",
        "judge_timing",
        "judge_duration",
        "judge_function_need",
    ),
    "stage5_risk_attribution": ("attribute_factor_to_risks",),
    "stage5_uca_analysis": (
        "explain_controller_decision",
        "explain_belief_update",
        "consider_attacked_algorithm",
        "explain_misleading_information",
        "consider_attacked_information",
        "explain_process_behaviour",
        "identify_other_causes",
        "derive_requirements_for_ucas",
        "assess_requirement_observability",
    ),
}


def obligations_for(family: str) -> tuple[str, ...]:
    """The names of the obligations the call family `family` answers."""
    return FAMILY_OBLIGATIONS.get(family, ())


def for_stage(stage: int) -> tuple[Obligation, ...]:
    """The obligations that `stage` carries out, in table order."""
    return tuple(o for o in OBLIGATIONS if o.stage == stage)


def method_digest() -> str:
    """The digest of the table: it changes when an obligation or its stage does."""
    text = json.dumps(OBLIGATIONS, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()
