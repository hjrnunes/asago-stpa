"""The wire schemas of the stage calls, one module per stage.

A model replies with one nested object per call. Every schema is frozen, closed
(`extra="forbid"`) and has no field with a default, so a strict structured-output
mode accepts it.
"""

from asago_stpa.pipeline.schemas.common import output_schema, schema_digest
from asago_stpa.pipeline.schemas.s1 import Stage1Output
from asago_stpa.pipeline.schemas.s2 import (
    Stage2BuildOutput,
    Stage2ReviewOutput,
    Stage2ScopeOutput,
)
from asago_stpa.pipeline.schemas.s3 import (
    Stage3CoordinationOutput,
    Stage3DynamicsOutput,
    Stage3ProcessModelOutput,
)
from asago_stpa.pipeline.schemas.s4 import Stage4ActionJudgement, Stage4ContextSelection
from asago_stpa.pipeline.schemas.s5 import Stage5RiskOutput, Stage5UcaOutput

# One entry per call family, in stage order. The family is the first part of the
# question key of the call (`stage1_purpose|doc-use-case|`).
STAGE_SCHEMAS = (
    ("stage1_purpose", Stage1Output),
    ("stage2_build_structure", Stage2BuildOutput),
    ("stage2_review_structure", Stage2ReviewOutput),
    ("stage2_scope_structure", Stage2ScopeOutput),
    ("stage3_process_model", Stage3ProcessModelOutput),
    ("stage3_process_dynamics", Stage3DynamicsOutput),
    ("stage3_coordination", Stage3CoordinationOutput),
    ("stage4_select_context", Stage4ContextSelection),
    ("stage4_judge_action", Stage4ActionJudgement),
    ("stage5_uca_analysis", Stage5UcaOutput),
    ("stage5_risk_attribution", Stage5RiskOutput),
)

__all__ = [
    "STAGE_SCHEMAS",
    "Stage1Output",
    "Stage2BuildOutput",
    "Stage2ReviewOutput",
    "Stage2ScopeOutput",
    "Stage3CoordinationOutput",
    "Stage3DynamicsOutput",
    "Stage3ProcessModelOutput",
    "Stage4ActionJudgement",
    "Stage4ContextSelection",
    "Stage5RiskOutput",
    "Stage5UcaOutput",
    "output_schema",
    "schema_digest",
]
