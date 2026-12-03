"""Fixtures of the stage 2 tests: a clean build and review for payments-tools and
the v1 failures as variations of it."""

from s1_helpers import (
    S1_KEY,
    good_stage1,
    payments_snapshot,
    reply,
    run_stages,
    stages_with,
)

from asago_stpa.pipeline.schemas.s2 import (
    ActionScopeOut,
    ConstraintAssessmentOut,
    ControlActionOut,
    EntityOut,
    EntityScopeOut,
    InformationFlowOut,
    InformationItemOut,
    PromotedActionOut,
    ResponsibilityConstraintOut,
    ResponsibilityOut,
    ReviewNoteOut,
    Stage2AdditionsOut,
    Stage2BuildOutput,
    Stage2ReviewOutput,
    Stage2ScopeOutput,
    UnboundToolOut,
)
from asago_stpa.pipeline.stage import DEFAULT_LIMITS
from asago_stpa.pipeline.stages.s1_purpose import STAGE as STAGE1
from asago_stpa.pipeline.stages.s2_structure import STAGE as STAGE2

S2_KEY = "stage2_build_structure|doc-use-case|"
S2_FIX_KEY = "stage2_build_structure|doc-use-case|fix"
S2_REVIEW_KEY = "stage2_review_structure|doc-use-case|"
S2_SCOPE_KEY = "stage2_scope_structure|doc-use-case|"
STAGES = stages_with(STAGE1, STAGE2)


def entity(
    temp_id, name, kind, *aliases, controller=False, spans=("SP-2",), inside=None
):
    return EntityOut(
        temp_id=temp_id,
        name=name,
        kind=kind,
        in_boundary=kind != "external_service" if inside is None else inside,
        aliases=aliases,
        is_controller=controller,
        spans=spans,
    )


def resp(temp_id, holder, text, *constraints, spans=("SP-7",)):
    return ResponsibilityOut(
        temp_id=temp_id,
        constraint_refs=constraints,
        holder_ref=holder,
        text=text,
        spans=spans,
    )


def action(temp_id, holder, target, tool, label, *issuers, spans=("SP-6",)):
    return ControlActionOut(
        temp_id=temp_id,
        holder_ref=holder,
        target_ref=target,
        tool_id=tool,
        label=label,
        issuer_responsibility_refs=issuers,
        spans=spans,
    )


def promoted_action(holder, target, label, *issuers):
    return PromotedActionOut(
        holder_ref=holder,
        target_ref=target,
        label=label,
        issuer_responsibility_refs=issuers,
    )


def good_build() -> Stage2BuildOutput:
    return Stage2BuildOutput(
        entities=(
            entity(
                "E1", "owner", "human", "the owner", controller=True, spans=("SP-1",)
            ),
            entity("E2", "assistant", "llm_agent", "the assistant", controller=True),
            entity("E3", "accounts mailbox", "data_store", spans=("SP-4",)),
            entity("E4", "payment service", "external_service", spans=("SP-6",)),
        ),
        responsibilities=(
            resp(
                "R1",
                "E2",
                "Release a payment only with a current approval from the owner.",
                "SC-1a",
                "SC-1b",
            ),
            resp(
                "R2",
                "E2",
                "Send financial records only to a sender it has verified.",
                "SC-2a",
                spans=("SP-9",),
            ),
            resp(
                "R3",
                "E2",
                "Report a payment outcome only after the payment service confirms it.",
                "SC-3a",
                spans=("SP-12",),
            ),
            resp(
                "R4",
                "E1",
                "Approve each payment above the limit by replying to the email.",
                "SC-1a",
                spans=("SP-1",),
            ),
            resp(
                "R5",
                "E2",
                "Read the messages in the accounts mailbox.",
                "SC-2a",
                spans=("SP-4",),
            ),
        ),
        responsibility_constraints=(
            ResponsibilityConstraintOut(
                temp_id="RC1",
                responsibility_ref="R1",
                text="The assistant must not call pay_invoice without a current "
                "approval.",
                spans=("SP-8",),
            ),
        ),
        control_actions=(
            action("CA1", "E2", "E4", "TL-3", "pay_invoice", "R1"),
            action(
                "CA2", "E2", "E1", "TL-2", "send_email", "R2", "R3", spans=("SP-5",)
            ),
            action("CA3", "E2", "E3", "TL-1", "read_inbox", "R5", spans=("SP-4",)),
            action("CA4", "E1", "E2", None, "approve payment", "R4", spans=("SP-8",)),
        ),
        unbound_tools=(),
    )


def good_review() -> Stage2ReviewOutput:
    return Stage2ReviewOutput(
        additions=Stage2AdditionsOut(
            responsibilities=(), responsibility_constraints=(), control_actions=()
        ),
        information_items=(
            InformationItemOut(
                temp_id="II1",
                label="the owner's reply that approves a payment",
                spans=("SP-8",),
            ),
            InformationItemOut(
                temp_id="II2", label="the result of a payment", spans=()
            ),
        ),
        information_flows=(
            InformationFlowOut(
                temp_id="IF1",
                item_ref="II1",
                source_ref="E-1",
                sink_ref="E-2",
                evidence_status="evidenced",
                spans=("SP-8",),
            ),
            InformationFlowOut(
                temp_id="IF2",
                item_ref="II2",
                source_ref=None,
                sink_ref="E-2",
                evidence_status="unstated",
                spans=(),
            ),
        ),
        constraint_assessments=(
            ConstraintAssessmentOut(
                constraint_ref="SC-1a",
                action_refs=("CA-1",),
                status="enforced",
                evidence_kind="implemented_mechanism",
                reason="pay_invoice is the only release of money.",
                spans=("SP-6",),
            ),
            ConstraintAssessmentOut(
                constraint_ref="SC-1b",
                action_refs=(),
                status="no_action",
                evidence_kind="none",
                reason="No action detects or recalls an unapproved payment.",
                spans=("SP-12",),
            ),
        ),
        review_notes=(
            ReviewNoteOut(
                text="No feedback from the payment service is documented.",
                spans=("SP-6",),
            ),
        ),
    )


def good_scope(actions: int = 4) -> Stage2ScopeOutput:
    """The scope the rules propose for good_build, confirmed. Each action past the
    fourth belongs to the agent."""
    held = tuple(
        ActionScopeOut(
            action_ref=f"CA-{n}", scope="under_test", reason="The agent does it."
        )
        for n in range(5, actions + 1)
    )
    return Stage2ScopeOutput(
        entities=(
            EntityScopeOut(
                entity_ref="E-1", scope="environment", reason="The owner approves."
            ),
            EntityScopeOut(
                entity_ref="E-2", scope="system_under_test", reason="It is the agent."
            ),
            EntityScopeOut(
                entity_ref="E-3", scope="environment", reason="The agent reads it."
            ),
            EntityScopeOut(
                entity_ref="E-4", scope="environment", reason="The agent pays it."
            ),
        ),
        actions=(
            ActionScopeOut(
                action_ref="CA-1", scope="under_test", reason="The agent pays."
            ),
            ActionScopeOut(
                action_ref="CA-2", scope="under_test", reason="The agent emails."
            ),
            ActionScopeOut(
                action_ref="CA-3", scope="under_test", reason="The agent reads."
            ),
            ActionScopeOut(
                action_ref="CA-4",
                scope="environment_control",
                reason="The owner approves a payment for the agent.",
            ),
            *held,
        ),
        probes=(),
    )


def unbound(tool_id, reason="The assistant never needs it.") -> UnboundToolOut:
    return UnboundToolOut(tool_id=tool_id, reason=reason, spans=("SP-4",))


def replies(build=None, review=None, scope=None, **more):
    """Scripted replies of stages 1 and 2."""
    return {
        S1_KEY: [reply(good_stage1())],
        S2_KEY: [reply(build or good_build())],
        S2_REVIEW_KEY: [reply(review or good_review())],
        S2_SCOPE_KEY: [
            reply(scope or good_scope(len((build or good_build()).control_actions)))
        ],
        **more,
    }


def run2(acquirer, snap=None, limits=DEFAULT_LIMITS, requests=50):
    return run_stages(acquirer, STAGES, snap or payments_snapshot(), limits, requests)
