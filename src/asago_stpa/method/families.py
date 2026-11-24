"""The request families: which actions share one kind of model request.

Actions that share a view and whose answers are used together form one
family. A deterministic gate or a change of fan-out starts a new one.
"""

from typing import Literal

from asago_stpa.model.base import Frozen


class Family(Frozen):
    """One kind of model request, with the judgement actions it carries.

    `fan_out` says what one request covers: the whole analysis (`one`) or one
    item of the named kind.
    """

    name: str
    fan_out: Literal[
        "one",
        "per_vulnerability_group",
        "per_span_batch",
        "per_responsibility",
        "per_controller",
        "per_subject_batch",
        "per_control_action",
        "per_class1_seed",
        "per_class2_seed",
        "per_uca",
        "per_requirement_cluster",
    ]
    actions: tuple[str, ...]


FAMILIES: tuple[Family, ...] = (
    Family(
        name="define_purpose",
        fan_out="one",
        actions=(
            "define_scope",
            "identify_stakeholders",
            "identify_stakeholder_values",
            "derive_losses_from_values",
            "relate_risks_to_losses",
            "identify_system_functions",
        ),
    ),
    Family(
        name="identify_vulnerabilities",
        fan_out="one",
        actions=(
            "identify_vulnerabilities",
            "review_vulnerability_wording",
            "derive_system_constraints",
        ),
    ),
    Family(
        name="identify_variables",
        fan_out="per_vulnerability_group",
        actions=(
            "identify_vulnerability_variables",
            "decompose_variables",
        ),
    ),
    Family(
        name="read_sources",
        fan_out="per_span_batch",
        actions=("classify_source_spans",),
    ),
    Family(
        name="assign_responsibilities",
        fan_out="one",
        actions=(
            "assign_responsibilities",
            "identify_responsibility_constraints",
            "identify_control_actions",
            "allocate_variables",
        ),
    ),
    Family(
        name="identify_beliefs_and_updates",
        fan_out="per_responsibility",
        actions=(
            "identify_beliefs",
            "identify_belief_updates",
            "trace_control_paths",
            "assess_belief_updates",
        ),
    ),
    Family(
        name="profile_controllers",
        fan_out="per_controller",
        actions=("profile_controllers",),
    ),
    Family(
        name="assess_loop_conditions",
        fan_out="per_vulnerability_group",
        actions=(
            "assess_loop_conditions",
            "assess_constraint_enforcement",
        ),
    ),
    Family(
        name="assess_coordination",
        fan_out="per_subject_batch",
        actions=("assess_coordination",),
    ),
    Family(
        name="review_control_structure",
        fan_out="one",
        actions=("review_control_structure",),
    ),
    Family(
        name="judge_control_actions",
        fan_out="per_control_action",
        actions=(
            "select_context_variables",
            "judge_providing",
            "judge_not_providing",
            "judge_timing",
            "judge_duration",
            "judge_function_need",
        ),
    ),
    Family(
        name="assess_context_knowledge",
        fan_out="per_control_action",
        actions=("assess_context_knowledge",),
    ),
    Family(
        name="explain_uncited_vulnerabilities",
        fan_out="one",
        actions=("explain_uncited_vulnerabilities",),
    ),
    Family(
        name="explain_controller_causes",
        fan_out="per_class1_seed",
        actions=(
            "explain_controller_decision",
            "explain_belief_update",
            "consider_attacked_algorithm",
        ),
    ),
    Family(
        name="explain_information_causes",
        fan_out="per_class2_seed",
        actions=(
            "explain_misleading_information",
            "check_information_causes",
            "consider_attacked_information",
        ),
    ),
    Family(
        name="explain_path_and_process_causes",
        fan_out="per_uca",
        actions=(
            "explain_control_path",
            "explain_process_behaviour",
        ),
    ),
    Family(
        name="assemble_scenarios",
        fan_out="per_uca",
        actions=(
            "identify_other_causes",
            "assemble_scenarios",
        ),
    ),
    Family(
        name="derive_requirements",
        fan_out="per_requirement_cluster",
        actions=(
            "derive_requirements_for_ucas",
            "assess_requirement_observability",
        ),
    ),
)
